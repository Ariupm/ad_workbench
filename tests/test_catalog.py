"""Offline tests for Lingxing's paginated reports. No advertising requests."""
import unittest
from unittest.mock import patch

import catalog as c


PERIOD = '2026-11-28 - 2026-12-27'
SHOP = dict(profile_id=11, alias='A', country='US')
PORT = dict(profile_id='11', portfolio_id='21', name='示例-测试', store='A',
            country='US', currency='USD')
CAMP = dict(PORT, campaign_id='31', name='搜索词活动', portfolio_name=PORT['name'], type='sp')
COUNTS = dict(impressions=17, clicks=4, orders=1, sales='90.00', spends='1.25')


def detail(**kwargs):
    fields = dict(profile_id=11, portfolio_id=21, campaign_id=31, campaign_name=CAMP['name'],
                  portfolio_name=PORT['name'], sponsored_type='sp', ad_group_id=41,
                  keyword_id=51, query='zebra rug', **COUNTS)
    fields.update(kwargs)
    return fields


class ReportTests(unittest.TestCase):
    def setUp(self):
        reader = patch.object(c.lx, 'read')
        self.read = reader.start()
        self.addCleanup(reader.stop)

    def test_list_all_countries_and_apply_strict_prefix_even_when_no_delivery(self):
        self.read.side_effect = [[SHOP, dict(profile_id='12', alias='B', country='CA')], [
            dict(COUNTS, sales=80, spends=1),  # Converted aggregate in a different currency
            dict(profile_id='12', portfolio_id=22, name='示例-加拿大', **COUNTS),
            dict(profile_id=11, portfolio_id='21', name='示例-测试', serving_status='PORTFOLIO_STATUS_ENABLED'),
            dict(profile_id=11, portfolio_id='23', name='旧-示例'),
        ]]
        result = c.portfolios(PERIOD)
        self.assertEqual(self.read.call_args_list[0].args, ('ad_auth_shops',))
        self.assertEqual(self.read.call_args.kwargs['profile_ids'], ['11', '12'])
        self.assertEqual(self.read.call_args.kwargs['search_text'], '示例')
        self.assertEqual([r['portfolio_id'] for r in result], ['22', '21'])
        self.assertEqual((result[0]['store'], result[0]['currency'], result[0]['spend']), ('B', 'CAD', 1.25))
        self.assertEqual(result[1]['state'], 'enabled')
        self.assertIsNone(result[1]['orders'])
        self.assertIsNone(result[1]['count'])

    def test_campaigns_keep_paused_archived_and_mark_unsupported_types(self):
        base = dict(profile_id='11', portfolio_id=21, portfolio_name=PORT['name'])
        self.read.return_value = [COUNTS,
            dict(base, campaign_id=31, name='一', state='ENABLED', sponsored_type='sp', **COUNTS),
            dict(base, campaign_id=32, name='二', state='paused', sponsored_type='hsa'),
            dict(base, campaign_id=33, name='三', state='ARCHIVED', sponsored_type='sd')]
        rows = c.campaigns(PORT, PERIOD)
        self.assertEqual(self.read.call_args.kwargs['profile_ids'], ['11'])
        self.assertEqual(self.read.call_args.kwargs['portfolio_id'], '21')
        self.assertEqual([(r['campaign_id'], r['type'], r['state'], r['supports_terms']) for r in rows],
                         [('31', 'sp', 'enabled', True), ('32', 'sb', 'paused', True),
                          ('33', 'sd', 'archived', False)])
        with self.assertRaisesRegex(ValueError, 'SP'):
            c.terms(rows[-1], PERIOD)
        self.read.assert_called_once()

    def test_entire_campaign_all_groups_and_repeated_queries_without_totals(self):
        rows = [detail(query='zebra rug', ad_group_id=1000+i) for i in range(201)]
        rows[-1]['st_negative'] = 'existing negative'
        totals = dict(impressions=3417, clicks=804, orders=201, sales='18090', spends='251.25')
        self.read.side_effect = [[totals] + rows[:200], [totals, rows[-1]]]
        result = c.terms(CAMP, PERIOD)
        self.assertEqual(len(result), 201)
        self.assertEqual(result[-1]['st_negative'], 'existing negative')
        self.assertEqual(result[-1]['ad_group_id'], '1200')
        for page, call in enumerate(self.read.call_args_list, start=1):
            self.assertEqual(call.args, ('ad_campaign_search_term_report',))
            self.assertEqual(call.kwargs, dict(profile_ids=['11'], campaign_id='31', report_date=PERIOD,
                                               length=200, page=page, sort_type='desc', sort_field='spends'))

    def test_restart_from_first_page_if_a_spend_tie_causes_duplicates(self):
        self.read.side_effect = [[detail(), detail()], [COUNTS, detail()]]
        self.assertEqual(len(c.terms(CAMP, PERIOD)), 1)
        self.assertEqual([(x.kwargs['length'], x.kwargs['page']) for x in self.read.call_args_list],
                         [(200, 1), (191, 1)])

    def test_reject_incomplete_report_instead_of_returning_partial_analysis(self):
        self.read.return_value = [dict(COUNTS, clicks=5), detail()]
        with self.assertRaisesRegex(ValueError, '汇总'):
            c.terms(CAMP, PERIOD)
        self.assertEqual(self.read.call_count, 3)

    def test_optional_metrics_are_unknown_not_zero(self):
        import engine
        self.read.return_value=[COUNTS,detail(impressions=None,sales="--")]
        rows=c.terms(CAMP,PERIOD)
        totals=engine.analyze(CAMP,rows,PERIOD,statistics_only=True)["stats"]["total"]
        self.assertEqual(totals["clicks"],4)
        self.assertEqual(totals["cpa"],1.25)
        for field in ("impressions","sales","ctr","acos"):
            self.assertIsNone(totals[field])

    def test_reject_mixed_scope_or_invalid_rows(self):
        for bad in [dict(profile_id=12), dict(portfolio_id=22), dict(campaign_id=32),
                    dict(campaign_name='另一活动'), dict(portfolio_name='示例-另一组合'),
                    dict(store_country='CA'), dict(sponsored_type='sb'), dict(query='  '),
                    dict(clicks='1.2'), dict(spends=None), dict(sales='NaN')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.read.return_value = [detail(**bad)]
                c.terms(CAMP, PERIOD)

    def test_empty_report_is_not_failure(self):
        self.read.return_value = []
        self.assertEqual(c.campaigns(PORT, PERIOD), [])
        self.assertEqual(c.terms(CAMP, PERIOD), [])

    def test_reject_bad_scope_and_dates_before_reading(self):
        for period in ('', '2026-02-30 - 2026-03-01', '2026-11-29 - 2026-11-28'):
            with self.assertRaises(ValueError):
                c.portfolios(period)
        with self.assertRaises(ValueError):
            c.campaigns(dict(PORT, name='别人的广告组合'), PERIOD)
        with self.assertRaises(ValueError):
            c.terms(dict(CAMP, campaign_id='31,32'), PERIOD)
        self.read.assert_not_called()

    def test_keep_remote_errors_private(self):
        self.read.side_effect = OSError('sensitive connection details')
        with self.assertRaises(RuntimeError) as caught:
            c.portfolios(PERIOD)
        self.assertNotIn('sensitive', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
