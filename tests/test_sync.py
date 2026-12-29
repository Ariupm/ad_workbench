"""Exercise refreshes and status changes without touching production data."""
from pathlib import Path
import tempfile, importlib.util, shutil, sys, unittest
from unittest.mock import Mock,patch
from types import ModuleType
import fx

class TestLiveDirectory(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f=Path(tmp.name)/'server.py'
        shutil.copyfile(Path(__file__).resolve().parents[1]/'server.py',f)
        spec=importlib.util.spec_from_file_location('sync_test_server',f)
        app=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{spec.name:app,**{k:ModuleType(k) for k in ['catalog','engine','aba','negatives']}}):
            spec.loader.exec_module(app)
        self.addCleanup(app.pool.shutdown)
        self.app=app
        self.period='2026-11-28 - 2026-12-27'
        self.pg=Mock()
        app.backend=Mock(return_value=self.pg)
        self.p=dict(name='示例-测试',profile_id='1',portfolio_id='2',state='enabled')
        self.pg.portfolios.side_effect=lambda period,enabled,labels:labels
        self.pg.unseen_sp.return_value=set()
        self.pg.campaigns.return_value=[]
        self.app.catalog.campaigns=Mock(return_value=[])
        self.c=dict(profile_id='1',portfolio_id='2',campaign_id='31',name='测试活动',state='enabled',type='sp')

    def test_add_rename_and_remove_portfolio(self):
        extra=dict(self.p,portfolio_id='3',name='示例-新')
        other=dict(self.p,portfolio_id='4',name='其他示例')
        self.app.catalog.portfolios=Mock(side_effect=[[self.p],[self.p,extra,other],[dict(extra,name='示例-已改名')]])
        self.assertEqual(len(self.app.portfolios(self.period)['items']),1)
        self.assertEqual(len(self.app.portfolios(self.period,refresh=True)['items']),2)
        self.app.sql('update cache set updated=updated-301')
        self.assertEqual(self.app.portfolios(self.period)['items'][0]['name'],'示例-已改名')
        self.assertEqual(self.app.catalog.portfolios.call_count,3)

    def test_new_identifiers_are_replaced_when_sql_catches_up(self):
        self.app.catalog.campaigns.return_value=[self.c]
        self.pg.unseen_sp.return_value={'31'}
        res=self.app.campaigns(self.p,self.period)
        self.assertEqual(res['pending_count'],1)
        self.assertTrue(res['items'][0]['pending_db'])
        self.pg.campaigns.return_value=[dict(self.c,state='paused')]
        res=self.app.campaigns(self.p,self.period)
        self.assertEqual(res['pending_count'],0)
        self.assertEqual([c['state'] for c in res['items']],['paused'])
        self.pg.campaigns.return_value=[self.c]
        self.assertEqual(self.app.campaigns(self.p,self.period)['items'][0]['state'],'enabled')

    def test_enabled_filter_does_not_add_back_disabled_or_moved(self):
        self.pg.campaigns.return_value=[]
        self.pg.unseen_sp.return_value={'44'}
        self.app.catalog.campaigns.return_value=[self.c,dict(self.c,campaign_id='32'),
            dict(self.c,campaign_id='44'),dict(self.c,campaign_id='50',type='sb'),
            dict(self.c,campaign_id='51',type='sd',state='paused')]
        res=self.app.campaigns(self.p,self.period,enabled=True)
        self.assertEqual([c['campaign_id'] for c in res['items']],['44','50'])
        self.pg.unseen_sp.assert_called_once_with('1',['31','32','44'])

    def test_stale_cannot_create_pending_campaign(self):
        self.app.catalog.campaigns.return_value=[self.c]
        self.app.campaigns(self.p,self.period)
        self.app.catalog.campaigns.side_effect=ValueError()
        later=self.app.campaigns(self.p,self.period,refresh=True)
        self.assertTrue(later['partial'])
        self.assertEqual(later['items'],[])

    def test_database_state_does_not_echo_connection_info(self):
        self.pg.health_check.return_value=dict(connected=True,read_only=True,encrypted=False,secret='hidden')
        result=self.app.connection_info()
        self.assertNotIn('secret',result)
        self.assertEqual(result['state'],'online')
        self.pg.health_check.side_effect=RuntimeError('hidden')
        self.assertEqual(self.app.connection_info()['state'],'offline')
        self.app.backend.return_value=None
        self.assertEqual(self.app.connection_info()['state'],'unconfigured')

    def test_cross_rate_uses_same_month_and_refuses_conflicts(self):
        key='ebay_settlement_currency_options'
        sample=dict(date='2026-12',code='USD',target_code='CNY',is_cny=1,rate_long='7')
        rows=[sample,dict(sample,code='CAD',rate_long='5'),dict(sample,date='2026-11',code='CAD',rate_long='4')]
        def call(*args,**kw):
            if args[0]=='search':return dict(toolType='read',toolId=key)
            return dict(code=1,list=rows,total=len(rows))
        with patch.object(fx.catalog.lx,'call',side_effect=call):
            self.assertAlmostEqual(fx.rate_for_month('CAD','2026-12'),1.4)
            rows.append(dict(sample,code='CAD',rate_long='6'))
            with self.assertRaises(ValueError):fx.rate_for_month('CAD','2026-12')
