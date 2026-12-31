"""Offline coverage for retaining verified reports after a negative lookup fails."""
import unittest
from unittest.mock import patch

import catalog


PERIOD = '2026-01-01 - 2026-01-31'
CAMPAIGN = dict(profile_id='11', portfolio_id='21', campaign_id='31', name='测试活动',
                portfolio_name='示例-组合', store='A', country='US', type='sp')


def detail(query, **changes):
    row = dict(profile_id=11, portfolio_id=21, campaign_id=31, campaign_name=CAMPAIGN['name'],
               portfolio_name=CAMPAIGN['portfolio_name'], ad_group_id=41, sponsored_type='sp',
               query=query, impressions=10, clicks=2, orders=1, sales='25.00', spends='1.50')
    row.update(changes)
    return row


class NegativeRecovery(unittest.TestCase):
    def setUp(self):
        self.entries = [dict(negative_id=str(key), match_type='negativePhrase', ng_level='ad_group')
                        for key in (51, 52)]
        self.rows = [detail('blue print', st_negatives=self.entries), detail('plain')]
        read = patch.object(catalog.lx, 'read', return_value=self.rows)
        self.read = read.start()
        self.addCleanup(read.stop)
        prefix = patch.object(catalog, '_PREFIX', '示例')
        prefix.start()
        self.addCleanup(prefix.stop)

    @patch('negatives._pages')
    def test_partial_lookup_keeps_verified_text_and_all_metrics(self, pages):
        match = dict(keyword_id=51, keyword_text='blue', campaign_id=31, profile_id=11,
                     ad_group_id=41, negative_level='ad_group', match_type='negativePhrase')
        pages.return_value = [match, dict(match, keyword_id=52, campaign_id=39, keyword_text='other')]
        with self.assertRaisesRegex(catalog.NegativeEvidenceError, '查不到') as caught:
            catalog.terms(CAMPAIGN, PERIOD)
        rows = caught.exception.rows
        self.assertEqual([r['query'] for r in rows], ['blue print', 'plain'])
        self.assertEqual([r['spends'] for r in rows], ['1.50', '1.50'])
        self.assertEqual([r['campaign_id'] for r in rows], ['31', '31'])
        entries = rows[0]['st_negatives']
        self.assertEqual(entries[0]['keyword_text'], 'blue')
        self.assertEqual(entries[1], dict(negative_id='52', match_type='negativePhrase', ng_level='ad_group'))

    @patch('negatives._pages', side_effect=RuntimeError('offline'))
    def test_lookup_failure_preserves_exception_chain_and_does_not_guess(self, pages):
        with self.assertRaisesRegex(catalog.NegativeEvidenceError, '读取权限') as caught:
            catalog.terms(CAMPAIGN, PERIOD)
        self.assertIs(caught.exception.__cause__, pages.side_effect)
        self.assertEqual(caught.exception.rows, self.rows)
        self.assertTrue(all('keyword_text' not in entry for entry in self.entries))
        self.assertNotIn('offline', str(caught.exception))

    @patch('catalog._resolve_multi_phrases')
    def test_no_recovery_until_entire_report_is_verified(self, resolve):
        for invalid in (dict(profile_id=12), dict(portfolio_id=22), dict(campaign_id=32),
                        dict(store_country='CA'), dict(campaign_name='其他活动'), dict(clicks=None)):
            self.read.return_value = [self.rows[0], detail('plain', **invalid)]
            with self.subTest(invalid=invalid), self.assertRaises(ValueError) as caught:
                catalog.terms(CAMPAIGN, PERIOD)
            self.assertIsNone(getattr(caught.exception, 'rows', None))
        resolve.assert_not_called()
