"""Directory recovery uses only synthetic rows, a temporary database and fake clients."""
import importlib.util
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch


class DirectoryRecovery(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / "server.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "server.py", path)
        spec = importlib.util.spec_from_file_location("directory_fixture", path)
        site = self.site = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(site)
        self.addCleanup(site.pool.shutdown)
        self.period = "2020-01-01 - 2020-01-31"
        self.p = dict(profile_id="1", portfolio_id="2", state="enabled", name="示例-甲")
        self.c = dict(self.p, campaign_id="3", name="广告甲", type="sp", currency="USD")
        site.catalog = Mock()
        site.catalog.portfolios.return_value = [self.p]
        site.catalog.campaigns.return_value = [self.c]
        site.catalog.terms.return_value = [dict(query="sample", clicks=1, orders=0, spends=1)]
        site.pg_settings = Mock(return_value=({}, "fixture", False))
        site.PG_FILE = Mock()
        site.PG_FILE.stat.return_value.st_mtime_ns = 1
        site.importlib = Mock()
        self.pg = site.importlib.import_module.return_value
        self.pg.status.return_value = dict(connected=True, mapped=True)
        self.pg.connect.return_value = self.pg.status.return_value
        self.pg.portfolios.side_effect = lambda period, enabled, labels: labels
        self.pg.campaigns.return_value = []
        self.pg.unseen_sp.return_value = set()

    def test_corrupt_cache_is_a_miss_and_writes_are_optional(self):
        s = self.site
        s.portfolios(self.period)
        for value in ("{", "null", "{}", "[{}]", "[1]"):
            s.sql("update cache set value=?", value)
            with self.subTest(value=value):
                self.assertEqual(s.portfolios(self.period)["items"], [self.p])
        self.assertEqual(s.catalog.portfolios.call_count, 6)
        newer = dict(self.p, name="示例-乙")
        s.catalog.portfolios.return_value = [newer]
        sql = s.sql

        def fail_cache_write(query, *args):
            if query.startswith(("update cache", "insert or replace into cache")):
                raise sqlite3.OperationalError("simulated")
            return sql(query, *args)

        with patch.object(s, "sql", side_effect=fail_cache_write):
            self.assertEqual(s.portfolios(self.period, refresh=True)["items"], [newer])
        with patch.object(s, "sql", side_effect=sqlite3.OperationalError("unavailable")):
            self.assertEqual(s.portfolios(self.period)["items"], [newer])

    def test_disconnected_refreshes_both_directories_and_marks_campaign(self):
        s = self.site
        s.portfolios(self.period)
        s.campaigns(self.p, self.period)
        s.pg_version = None
        self.pg.connect.side_effect = RuntimeError("offline")
        s.catalog.portfolios.return_value = [dict(self.p, name="示例-新"), dict(self.p, name="其他")]
        s.catalog.campaigns.return_value = [dict(self.c, name="广告乙")]
        port = s.find_port("1", "2", self.period)
        fresh = s.campaigns(port, self.period)
        self.assertEqual(port["name"], "示例-新")
        self.assertEqual(s.catalog.portfolios.call_count, 2)
        self.assertEqual(s.catalog.campaigns.call_count, 2)
        self.assertTrue(fresh["directory_fallback"])
        self.assertFalse(fresh["cached"])
        self.assertEqual(fresh["items"][0]["name"], "广告乙")
        self.assertTrue(fresh["items"][0]["directory_fallback"])
        self.assertEqual(fresh["items"][0]["period"], self.period)
        self.assertIn("数据库未核实", fresh["items"][0]["state_source"])

    def test_query_failure_rechecks_identity_and_rejects_stale_or_foreign_rows(self):
        s = self.site
        self.pg.campaigns.side_effect = RuntimeError("unavailable")
        live = s.campaigns(self.p, self.period)
        self.assertTrue(live["directory_fallback"])
        s.catalog.portfolios.assert_called_once_with(self.period)
        s.catalog.campaigns.side_effect = ValueError("offline")
        with self.assertRaises(s.HTTPException):
            s.campaigns(self.p, self.period)
        s.catalog.campaigns.side_effect = None
        for bad in (dict(self.c, profile_id="4"), dict(self.c, portfolio_id="5")):
            s.catalog.campaigns.return_value = [bad]
            with self.assertRaises(s.HTTPException):
                s.campaigns(self.p, self.period)
        s.catalog.campaigns.reset_mock()
        for changed in ([], [dict(self.p, name="其他")], [dict(self.p, profile_id="9")]):
            s.catalog.portfolios.return_value = changed
            with self.assertRaises(s.HTTPException):
                s.campaigns(self.p, self.period)
        s.catalog.campaigns.assert_not_called()

    def test_db_outage_and_unavailable_live_labels_never_use_cached_authority(self):
        s = self.site
        s.portfolios(self.period)
        self.pg.portfolios.side_effect = RuntimeError("offline")
        s.catalog.portfolios.side_effect = ValueError("access not confirmed")
        with self.assertRaises(s.HTTPException):
            s.find_port("1", "2", self.period)
        s.catalog.campaigns.assert_not_called()

    def test_valid_sql_filter_or_failed_validation_never_becomes_live_replacement(self):
        s = self.site
        self.assertEqual(s.campaigns(self.p, self.period, enabled=True)["items"], [])
        self.pg.campaigns.return_value = [dict(self.c, state="paused")]
        self.assertEqual(s.campaigns(self.p, self.period)["items"][0]["state"], "paused")
        self.pg.campaigns.side_effect = ValueError("moved")
        with self.assertRaises(s.HTTPException):
            s.campaigns(self.p, self.period)
        self.pg.status.return_value = dict(connected=True, mapped=False)
        with self.assertRaises(s.HTTPException):
            s.portfolios(self.period)

    def test_analysis_uses_fresh_identity_and_preserves_warning_after_query_failure(self):
        s = self.site
        s.portfolios(self.period)
        s.catalog.portfolios.return_value = [dict(self.p, name="示例-新")]
        self.pg.campaigns.side_effect = RuntimeError("offline")
        s.jobmap["job"] = dict(step=1)
        selection = s.Selection(profile_id="1", portfolio_id="2", campaign_id="3",
                                start="2020-01-01", end="2020-01-31")
        with patch.object(s, "analyze_and_save") as save:
            s.run("job", selection, self.period)
        save.assert_called_once()
        campaign = save.call_args.args[1]
        self.assertEqual(campaign["portfolio_name"], "示例-新")
        self.assertTrue(campaign["directory_fallback"])
        self.assertEqual(campaign["directory_source"], s.FALLBACK_SOURCE)
        s.catalog.terms.assert_called_once_with(campaign, self.period)
