"""Offline route and rule boundary checks. The fake has no credentials or ad tools."""
from datetime import date, timedelta
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import ModuleType
import unittest
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
import engine

class TestReviewFlow(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server=Path(folder.name)/'server.py'
        shutil.copyfile(Path(__file__).resolve().parents[1]/'server.py',server)
        spec=importlib.util.spec_from_file_location('test_review_server',server)
        site=self.site=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{spec.name:site,**{name:ModuleType(name) for name in ('aba','negatives','catalog')}}):
            spec.loader.exec_module(site)
        self.addCleanup(site.pool.shutdown)
        site.negatives.enabled=lambda:False
        site.aba.lookup=lambda *a:dict(month='',note='月度数据缺失',ranks={})
        site.find_port=lambda *a: {}
        site.attach_listing=lambda *a: None
        end=date.today()-timedelta(days=1)
        self.selection=dict(profile_id="11",portfolio_id="12",campaign_id="13",start=str(end-timedelta(days=29)),end=str(end))
        campaign=dict(self.selection,name="单个活动",currency="USD",country="US",type="sp",
                      period=self.selection["start"]+" - "+self.selection["end"],state="enabled")
        site.campaigns=lambda *a,**kw:dict(items=[dict(campaign)])
        site.catalog.terms=lambda *a:[dict(term="cream zebra rugs 5x7",negative="none",clicks=32,
                                         orders=4,spend=24,sales=110,direct_orders=2)]
        self.client=self.enterContext(TestClient(site.app))
        self.client.headers["x-console-key"]=self.client.get('/api/settings').json()["token"]

    def job(self,reviewer):
        with patch.object(engine.analyze.__globals__['_judge'].review.__globals__['_transport'],'request',reviewer):
            response=self.client.post('/api/analyze',json=self.selection)
            self.assertEqual(response.status_code,200)
            jid=response.json()['id']
            for _ in range(150):
                state=self.client.get('/api/jobs/'+jid).json()
                if state["status"]!="running":return jid,state
                time.sleep(.01)
            self.fail('job did not finish')

    def test_prompt_program_and_report_preserve_all_reviewed_orders(self):
        # Test-only decisions, never used to analyze a campaign.
        initial=dict(roots=[],core="rug",phrase=[],exact=[],compare=[],attributes=["zebra","5x7","cream"])
        cases=[["zebra","cream"],["cream","5x7","zebra"]]
        final=dict(roots=[],core="rug",coreReason="核心产品词",phrase=[],exactReview=[],notes=[])
        def respond(prompt,schema):
            fields=schema["required"]
            if fields==["roots"]:return dict(roots=[])
            if "compare" in fields:return initial
            if "frequency" in fields:
                return dict(frequency=[dict(category='属性',terms=initial['attributes'])],
                    sources=[dict(term=t,reason='适用',tier='主推') for t in initial['attributes']],summary='核对已选核心词')
            if "harvestReview" in fields:return dict(harvestReview=[dict(term='cream zebra rug 5x7',status='selected',reason='有依据')])
            if "decisions" in fields:
                candidates=json.loads(prompt.split('DATA_JSON\n',1)[1])['candidates']
                return dict(decisions=[dict(term=x['term'],status='selected',reason='适用') for x in candidates])
            if "suggestions" in fields:
                request=json.loads(prompt.split('DATA_JSON\n',1)[1])
                part=cases[request["size"]-2]
                return dict(suggestions=[dict(orders=[part],why='自然表达',condition='')],
                            summary='按属性数量分阶段设计')
            return final
        check=Mock(side_effect=respond)
        jid,state=self.job(check)
        self.assertEqual(state['status'],'done',state)
        designs=[json.loads(call.args[0].split('DATA_JSON\n',1)[1])
                 for call in check.call_args_list if 'suggestions' in call.args[1]['required']]
        self.assertEqual([d['size'] for d in designs],[2,3])
        self.assertNotIn('pairPlan',designs[0])
        evidence=designs[1]
        self.assertEqual(evidence['pairPlan'],dict(suggestions=[dict(orders=[cases[0]],
                         why='自然表达',condition='')],summary='按属性数量分阶段设计'))
        self.assertEqual(evidence['core'],'rug')
        self.assertNotIn('candidates',evidence)
        self.assertEqual([a[0] for a in evidence['source']],initial['attributes'])
        data=self.client.get('/api/reports/'+jid).json()
        self.assertEqual(data['policy'],engine.POLICY)
        self.assertEqual(data['plan']['review']['provider'],'Codex')
        self.assertEqual(data['plan']['review']['combinationMode'],'pairs-first')
        self.assertEqual(data['plan']['review']['orderCount'],2)
        self.assertCountEqual([r[0] for r in data['plan']['tests']],cases)
        self.assertEqual(data["stats"]["total"]["cpa"],6)

    def test_visible_failure_and_no_ad_or_partial_report(self):
        jid,state=self.job(Mock(side_effect=engine.ReviewError("Codex 连接失败")))
        self.assertEqual(state['status'],'failed')
        self.assertEqual(state['message'],'Codex 连接失败')
        self.assertEqual(self.site.sql('select * from reports'),[])
        self.assertEqual(self.site.sql('select * from events'),[])

    def test_negative_decision_and_csv_are_consistent(self):
        import csv,io
        from test_engine import record,DRAFT,FINAL,choice
        self.site.catalog.terms=lambda *a:[
            record("5ft x 7ft rugs",10,8),record("60in x 84in rug",11,8),
            record("vintage-style rug",24,18),
            record("blue cheap rug",4,5,st_negatives=[
                dict(keyword_text=q,ng_level="campaign",match_type="negativePhrase") for q in ("blue","cheap")])]
        def answer(prompt,schema):
            fields=schema["required"]
            if fields==["roots"]:return dict(roots=[])
            if "compare" in fields:return DRAFT
            if "frequency" in fields:return dict(frequency=[],sources=[],summary="无")
            return dict(FINAL,phrase=[choice("vintage")],exactReview=[
                dict(choice("5x7 rug"),status="selected"),
                dict(choice("vintage-style rug"),status="excluded")])
        jid,state=self.job(Mock(side_effect=answer))
        self.assertEqual(state['status'],'done',state)
        data=self.client.get('/api/reports/'+jid).json()
        self.assertEqual(data["policy"],"dialogue-codex-v10")
        self.assertEqual(len(data["plan"]["review"]["exactReview"]),2)
        self.assertEqual(data["plan"]["phrase"],[])
        self.assertEqual(data['stats']['terms']['5x7 rug']['spend'],16)
        self.assertEqual(data['stats']['negatives']['phrase'],['blue','cheap'])
        raw=self.client.get('/api/export/'+jid+'/csv').content.decode("utf-8-sig")
        lines=list(csv.DictReader(io.StringIO(raw)))
        self.assertEqual(len(lines),4)
        self.assertEqual([e["term"] for e in json.loads(lines[-1]["全部否定关系"])],['blue','cheap'])
        legacy=self.site.raw_csv(dict(data,policy="dialogue-codex-v9")).decode("utf-8-sig")
        self.assertNotIn("全部否定关系",legacy.splitlines()[0])
        self.assertEqual(self.site.sql('select * from events'),[])
