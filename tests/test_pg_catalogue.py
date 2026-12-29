"""Offline checks. These tests never open a PostgreSQL connection."""
from datetime import datetime
from decimal import Decimal
import json
import unittest
from unittest.mock import Mock, patch

import pg_catalogue as pg


PARAMS = dict(host='db.invalid', dbname='test', user='readonly', port='5432')
PERIOD = '2026-11-28 - 2026-12-27'
LABEL = dict(profile_id='11', portfolio_id='21', name='示例-测试', state='enabled',
             country='US', currency='USD', store='A', count=None, spend=1010.04)
STAMP = datetime(2026, 12, 27, 20, 30, 22)
ROW = (11, 21, 31, '活动名', 'enabled', STAMP, 812, 71, Decimal('4.30'), 4, Decimal('84.20'))


class PgTest(unittest.TestCase):
    def setUp(self):
        self.db = Mock(closed=False)
        self.db.pgconn.ssl_in_use = True
        self.db.execute.return_value.fetchone.return_value = ('on',)
        self.db.execute.return_value.fetchall.return_value = [
            (*table.split('.'), column, 'text')
            for table, cols in pg._FIELDS.items() for column in cols]
        self.driver = Mock()
        self.driver.connect.return_value = self.db
        self.path = Mock()
        self.driver_patch = patch.object(pg, '_driver', return_value=self.driver)
        self.path_patch = patch.object(pg, '_SCHEMA', self.path)
        self.driver_patch.start()
        self.path_patch.start()
        self.addCleanup(self.driver_patch.stop)
        self.addCleanup(self.path_patch.stop)
        self.addCleanup(pg.disconnect)

    def test_tls_read_only_validate_metadata_and_clear_session(self):
        result = pg.connect('test-password', params=PARAMS)
        self.assertTrue(result['connected'] and result['mapped'] and result['encrypted'])
        kw = self.driver.connect.call_args.kwargs
        self.assertEqual(kw['sslmode'], 'require')
        self.assertIn('default_transaction_read_only=on', kw['options'])
        self.assertTrue(kw['autocommit'])
        self.assertEqual(self.db.execute.call_args_list[0].args[0], 'SHOW transaction_read_only')
        tmp = self.path.with_suffix.return_value
        doc = tmp.write_text.call_args.args[0]
        self.assertEqual(len(json.loads(doc)['tables']), 2)
        for private in ['db.invalid', 'test-password', 'readonly']:
            self.assertNotIn(private, str(result) + doc)
        tmp.replace.assert_called_once_with(self.path)
        self.assertFalse(pg.disconnect()['connected'])
        self.db.close.assert_called_once()

    def test_explicit_plain_opt_in_and_revalidate_on_reconnect(self):
        self.db.pgconn.ssl_in_use = False
        with self.assertRaisesRegex(RuntimeError, 'SSL'):
            pg.connect('secret', params=PARAMS)
        result = pg.connect('secret', True, PARAMS)
        self.assertTrue(result['mapped'])
        self.assertFalse(result['encrypted'])
        self.assertEqual(self.driver.connect.call_args.kwargs['sslmode'], 'disable')
        self.db.execute.return_value.fetchall.return_value = []
        result = pg.connect('secret', True, PARAMS)
        self.assertTrue(result['connected'])
        self.assertFalse(result['mapped'])
        with self.assertRaisesRegex(RuntimeError, '映射'):
            pg.campaigns(LABEL, PERIOD)

    def test_do_not_accept_implicit_config_or_truthy_strings(self):
        with self.assertRaises(ValueError):
            pg.connect('secret')
        with self.assertRaises(ValueError):
            pg.connect('secret', 'false', PARAMS)
        with self.assertRaises(ValueError):
            pg.connect('secret', params=dict(PARAMS, port='x'))
        self.driver.connect.assert_not_called()

    def test_reject_read_write_or_leaking_remote_errors(self):
        self.db.execute.return_value.fetchone.return_value = ('off',)
        with self.assertRaisesRegex(RuntimeError, '只读'):
            pg.connect('secret', params=PARAMS)
        self.assertFalse(pg.status()['connected'])
        self.driver.connect.side_effect = OSError('secret db.invalid')
        with self.assertRaises(RuntimeError) as exc:
            pg.connect('secret', params=PARAMS)
        self.assertNotIn('secret', str(exc.exception))
        self.assertNotIn('db.invalid', str(pg.status()))

    def test_filtered_portfolio_mapping_keeps_zero_counts_and_original_metrics(self):
        pg.connect('secret', params=PARAMS)
        labels = [LABEL, dict(LABEL, name='换组-示例', portfolio_id=22),
                  dict(LABEL, name='示例-另一个', profile_id='12', state='paused')]
        self.db.execute.return_value.fetchall.return_value = [(11, 21, 0, 0, None)]
        ports = pg.portfolios(PERIOD, True, labels)
        self.assertEqual(ports, [dict(LABEL, sp_count=0, sp_enabled=0, db_time=None)])
        sql, args = self.db.execute.call_args.args
        self.assertIn('LEFT JOIN latest', sql)
        self.assertIn('left(name, 2)', sql)
        self.assertIn("lower(state) = 'enabled'", sql)
        self.assertEqual(args[0], [11, 12])
        self.assertEqual(len(json.loads(args[1])), 2)
        self.assertNotIn('换组', args[1])
        self.assertNotIn('spend', args[1])
        self.assertNotIn('示例', sql)
        self.assertTrue(args[-1])

    def test_joined_campaign_period_summary_and_latest_status(self):
        pg.connect('secret', params=PARAMS)
        self.db.execute.return_value.fetchall.return_value = [ROW]
        row = pg.campaigns(LABEL, PERIOD, True)[0]
        self.assertEqual((row['campaign_id'], row['type'], row['spend'], row['clicks']),
                         ('31', 'sp', 4.30, 71))
        self.assertEqual(row['db_time'], STAMP.isoformat())
        sql, args = self.db.execute.call_args.args
        self.assertIn('DISTINCT ON (profile_id, campaign_id)', sql)
        self.assertIn('response_time DESC NULLS LAST', sql)
        self.assertIn("OR state = 'enabled'", sql)
        self.assertIn('LEFT JOIN totals', sql)
        self.assertIn('d.rn = 1', sql)
        self.assertEqual(args, ([11], 11, 21, LABEL['name'], '示例', True, 11, '2026-11-28', '2026-12-27'))

    def test_reject_other_portfolios_and_unexpected_or_duplicate_results(self):
        pg.connect('secret', params=PARAMS)
        with self.assertRaises(ValueError):
            pg.campaigns(dict(LABEL, name='外部组合'), PERIOD)
        with self.assertRaises(ValueError):
            pg.portfolios(PERIOD, False, [LABEL, LABEL])
        for bad in [[ROW, ROW], [(12,) + ROW[1:]], [(11, 22) + ROW[2:]],
                    [ROW[:4] + ('paused',) + ROW[5:]]]:
            with self.subTest(rows=bad), self.assertRaises(ValueError):
                self.db.execute.return_value.fetchall.return_value = bad
                pg.campaigns(LABEL, PERIOD, True)

    def test_health_uses_current_read_only_session_and_server_clock(self):
        pg.connect('secret', params=PARAMS)
        self.db.execute.return_value.fetchone.return_value = (STAMP, 'on')
        info = pg.health_check()
        self.assertTrue(info['read_only'] and info['connected'] and info['mapped'])
        self.assertEqual(info['server_time'], STAMP.isoformat())
        self.assertIn("current_setting('transaction_read_only')", self.db.execute.call_args.args[0])
        self.db.execute.return_value.fetchone.return_value = (STAMP, 'off')
        with self.assertRaisesRegex(RuntimeError, '只读连接'):
            pg.health_check()
        self.assertFalse(pg.status()['connected'])

    def test_health_disconnects_after_failed_probe_without_exposing_credentials(self):
        pg.connect('secret', params=PARAMS)
        self.db.execute.side_effect = OSError('secret db.invalid')
        with self.assertRaises(RuntimeError) as exc:
            pg.health_check()
        self.assertFalse(pg.status()['connected'])
        self.assertNotIn('secret', str(exc.exception))
        self.assertNotIn('db.invalid', str(pg.status()))

    def test_unseen_sp_checks_all_portfolios_and_states_in_profile(self):
        pg.connect('secret', params=PARAMS)
        self.db.execute.return_value.fetchall.return_value = [(11, 31), (11, 32)]
        result = pg.unseen_sp('11', ['31', 32, 33, '33'])
        self.assertEqual(result, {'33'})
        sql, args = self.db.execute.call_args.args
        self.assertEqual(args, (11, [31, 32, 33]))
        self.assertNotIn('portfolio_id', sql)
        self.assertNotIn('state', sql)
        self.assertIn('profile_id = %s', sql)
        self.db.execute.reset_mock()
        self.assertEqual(pg.unseen_sp(11, []), set())
        self.db.execute.assert_not_called()

    def test_unseen_sp_fails_closed_on_wrong_scope_or_errors(self):
        pg.connect('secret', params=PARAMS)
        for rows in [[(12, 31)], [(11, 32)]]:
            self.db.execute.return_value.fetchall.return_value = rows
            with self.assertRaises(ValueError):
                pg.unseen_sp(11, ['31'])
        with self.assertRaises(ValueError):
            pg.unseen_sp(11, ['31,32'])
        self.db.execute.side_effect = OSError('db.invalid')
        with self.assertRaises(RuntimeError):
            pg.unseen_sp('11', [31])

    def test_allow_archived_and_no_report_rows(self):
        pg.connect('secret', params=PARAMS)
        self.db.execute.return_value.fetchall.return_value = [ROW[:4] + ('archived',) + (None,) * 6]
        row = pg.campaigns(LABEL, PERIOD)[0]
        self.assertEqual(row['state'], 'archived')
        self.assertIsNone(row['clicks'])
        self.assertIsNone(row['spend'])
        self.assertIsNone(row['db_time'])


if __name__ == '__main__':
    unittest.main()
