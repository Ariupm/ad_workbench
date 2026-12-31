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

    def test_bad_root_annotations_still_finish_full_review_on_one_click(self):
        from test_engine import DRAFT, FINAL
        calls = []
        def answer(prompt, schema):
            fields = schema["required"]
            calls.append(fields[0])
            if fields == ["roots"]:
                return dict(roots=[dict(category="花型", terms=["zebra", "not in query"]),
                                   dict(category="", terms=["cream"])])
            if "compare" in fields:
                return dict(DRAFT, compare=["zebra", "made up"])
            if "frequency" in fields:
                return dict(frequency=[dict(category="花型", terms=["Zebra", "title only"]),
                                       dict(category="", terms=["cream"])], sources=[], summary="核对完成")
            if "harvestReview" in fields:
                return dict(harvestReview=[dict(term="cream zebra rug 5x7", status="selected", reason="已核对")])
            return FINAL
        jid, state = self.job(answer)
        self.assertEqual(state["status"], "done", state)
        report = self.client.get("/api/reports/" + jid).json()
        self.assertFalse(report.get("statisticsOnly"))
        self.assertEqual(report["plan"]["review"]["provider"], "Codex")
        self.assertEqual(report["plan"]["categories"], {"zebra": "花型","cream":"颜色"})
        self.assertEqual(report["plan"]["harvest"], ["cream zebra rug 5x7"])
        self.assertNotIn("not in query", report["stats"]["roots"])
        self.assertEqual(report["stats"]["raw_total"]["clicks"], 32)
        self.assertEqual(calls.count("roots"), 2)  # one lexical request and one discovery request

    def test_unreadable_optional_reply_does_not_stop_analysis(self):
        from test_engine import FINAL
        def answer(prompt,schema):
            fields=schema["required"]
            if "coreReason" in fields:return FINAL
            if "harvestReview" in fields:
                return {"harvestReview":[dict(term="cream zebra rug 5x7",status="selected",reason="有效")]}
            raise engine.analyze.__globals__["_judge"]._transport.InvalidReply("bad json")
        jid,state=self.job(answer)
        self.assertEqual(state["status"],"done",state)
        r=self.client.get("/api/reports/"+jid).json()
        self.assertEqual(r["plan"]["harvest"],["cream zebra rug 5x7"])
        self.assertNotIn("bad json",json.dumps(r))

    def test_review_failure_keeps_real_statistics_but_no_recommendations(self):
        reviewer = Mock(side_effect=engine.ReviewError("私人错误内容"))
        jid, state = self.job(reviewer)
        self.assertEqual(state["status"], "done", state)
        self.assertEqual(reviewer.call_count, 1)
        r = self.client.get("/api/reports/" + jid).json()
        self.assertTrue(r["statisticsOnly"])
        self.assertTrue(self.client.get("/api/history").json()["items"][0]["statisticsOnly"])
        self.assertEqual(r["plan"]["review"]["mode"], "statistics_only")
        self.assertNotIn("私人错误内容", json.dumps(r,ensure_ascii=False))
        self.assertEqual(r["stats"]["terms"]["cream zebra rug 5x7"]["orders"], 4)
        self.assertEqual(r["stats"]["roots"]["zebra"]["clicks"], 32)
        self.assertEqual(r["stats"]["total"]["cpa"], 6)
        for key in ("phrase","exact","expand","tests","harvest"):
            self.assertEqual(r["plan"][key], [])
        self.assertIn("cream zebra rugs", self.client.get("/api/export/"+jid+"/csv").content.decode("utf8"))
        preview = self.client.post("/api/negatives/preview", json=dict(report=jid,kind="phrase",term="zebra"))
        self.assertEqual(preview.status_code, 400)
        self.assertFalse(self.site.tickets)
        self.assertEqual(self.site.sql("select * from events"), [])

    def test_late_failure_keeps_valid_decisions_without_placeholder_rows(self):
        from test_engine import DRAFT, FINAL, choice
        def answer(prompt, schema):
            if schema["required"] == ["roots"]:
                return {"roots":[]}
            if "compare" in schema["required"]:
                return DRAFT
            if "coreReason" in schema["required"]:
                return dict(FINAL, phrase=[choice("cream")])
            raise engine.ReviewError("临时中断")
        jid, state = self.job(answer)
        self.assertEqual(state["status"], "done", state)
        r = self.client.get("/api/reports/"+jid).json()
        self.assertFalse(r.get("statisticsOnly"))
        self.assertEqual(r["plan"]["phrase"][0][0],"cream")
        self.assertEqual(r["stats"]["negative_impact"]["coverage"], 1)
        self.assertEqual(r["plan"]["harvest"],[])
        self.assertNotIn("unreviewed",json.dumps(r))
        self.assertNotIn("未复核",json.dumps(r,ensure_ascii=False))
        self.assertEqual(r["stats"]["total"]["orders"], 4)

    def test_empty_labels_get_contextual_categories_with_no_second_click(self):
        from test_engine import DRAFT, FINAL, record
        self.site.catalog.terms=lambda *a:[record("sunwashed cream rug",5,4,1)]
        self.site.attach_listing=lambda campaign,period:campaign.update(product_titles=["Sunwashed rug"])
        labels=[]
        def answer(prompt,schema):
            fields=schema["required"]
            if fields==["roots"]:
                return {"roots":[dict(category="",terms=["sunwashed","cream","invented"])]}
            if "compare" in fields:return DRAFT
            if "coreReason" in fields:return FINAL
            if "frequency" in fields:
                return dict(frequency=[dict(category="",terms=["sunwashed","cream"])],sources=[])
            if "label_0" in fields:
                labels.append(json.loads(prompt.split("DATA_JSON\n",1)[1]))
                return {"label_0":"风格","label_9":"错误"}
            return {}
        jid,state=self.job(answer)
        self.assertEqual(state["status"],"done",state)
        self.assertEqual(labels,[dict(roots_and_queries={"label_0":["sunwashed",["sunwashed cream rug"]]},
                                      titles=["sunwashed rug"])])
        plan=self.client.get("/api/reports/"+jid).json()["plan"]
        self.assertEqual(plan["categories"],{"cream":"颜色","sunwashed":"风格"})
        self.assertEqual(plan["review"]["detailCategories"]["sunwashed"],"风格")

    def test_incomplete_advice_keeps_real_matches_once_and_skips_the_rest(self):
        from test_engine import record, choice
        self.site.catalog.terms=lambda *a:[record("blue rug",24,28),record("orange rug",21,19),
                                           record("pink rug",24,22),record("black rug",30,25,4)]
        self.site.aba.lookup=lambda *a:None
        decisions=[]
        def answer(prompt,schema):
            fields=schema["required"]
            if fields==["roots"]:return dict(roots=[])
            if "compare" in fields:return dict(exact=["black rug","foo",None],compare=[None,"pink"])
            if "coreReason" in fields:
                decisions.append(True)
                return dict(core="rug",coreReason="主产品词",roots=[None,dict(term="rug")],
                            phrase=[{},dict(term="foo"),None,choice("pink"),choice("pink")],
                            exactReview=[dict(choice("Blue  rug"),status="selected"),
                                         dict(choice("foo"),status="selected"),None,
                                         dict(choice("orange rug"),status="excluded"),
                                         dict(choice("orange rug"),status="selected")])
            if "harvestReview" in fields:
                return dict(harvestReview=[dict(choice("black rug"),status="selected")])
            return dict(frequency=[],sources=[])
        jid,state=self.job(answer)
        self.assertEqual(state["status"],"done",state)
        self.assertEqual(len(decisions),1)
        r=self.client.get("/api/reports/"+jid).json()
        plan=r["plan"]
        self.assertEqual([x[0] for x in plan["exact"]],["blue rug"])
        self.assertEqual([x[0] for x in plan["phrase"]],["pink"])
        self.assertEqual(plan["harvest"],["black rug"])
        self.assertEqual(plan["coreReason"],"主产品词")
        self.assertEqual([x["term"] for x in plan["review"]["exactReview"]],["blue rug"])
        self.assertNotIn("unreviewed",json.dumps(r))
        self.assertNotIn("未复核",json.dumps(r,ensure_ascii=False))
        self.assertNotIn("incomplete",r)
        self.assertNotIn("incomplete",plan)
        self.assertEqual(r["stats"]["negative_impact"]["coverage"],2)

    def test_missing_negative_phrase_preserves_raw_numbers_and_valid_traffic(self):
        from test_engine import record
        class MissingText(ValueError):pass
        self.site.catalog.NegativeEvidenceError=MissingText
        err=MissingText()
        err.rows=[record("blue rug",12,14,st_negatives=[
            dict(match_type="negativePhrase",ng_level="campaign"),
            dict(match_type="negativePhrase",ng_level="campaign",keyword_text="blue")]),
            record("mint rug",7,5,1)]
        self.site.catalog.terms=Mock(side_effect=err)
        jid,state=self.job(Mock(side_effect=AssertionError("no review expected")))
        self.assertEqual(state["status"],"done",state)
        r=self.client.get("/api/reports/"+jid).json()
        self.assertTrue(r["statisticsOnly"])
        self.assertEqual(r["stats"]["raw_total"]["clicks"],19)
        self.assertEqual(r["stats"]["total"]["clicks"],7)
        self.assertEqual(r["stats"]["negatives"]["phrase"],["blue"])
        self.assertEqual(r["rows"][0]["negative_entries"][0]["term"],"")

    def test_missing_ad_data_still_fails_without_an_empty_report(self):
        self.site.catalog.terms=lambda *a:[]
        jid, state = self.job(Mock(side_effect=AssertionError("no review expected")))
        self.assertEqual(state["status"],"failed")
        self.assertEqual(self.site.sql("select * from reports"),[])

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
        self.assertEqual([q for q,_ in data["plan"]["phrase"]],["vintage"])
        self.assertEqual(data["stats"]["phrase_impact"]["vintage"]["coverage"],0)
        self.assertEqual(data['stats']['terms']['5x7 rug']['spend'],16)
        self.assertEqual(data['stats']['negatives']['phrase'],['blue','cheap'])
        raw=self.client.get('/api/export/'+jid+'/csv').content.decode("utf-8-sig")
        lines=list(csv.DictReader(io.StringIO(raw)))
        self.assertEqual(len(lines),4)
        self.assertEqual([e["term"] for e in json.loads(lines[-1]["全部否定关系"])],['blue','cheap'])
        legacy=self.site.raw_csv(dict(data,policy="dialogue-codex-v9")).decode("utf-8-sig")
        self.assertNotIn("全部否定关系",legacy.splitlines()[0])
        self.assertEqual(self.site.sql('select * from events'),[])
