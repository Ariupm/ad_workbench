"""In-process HTTP tests with an isolated server, fake RPC and disposable database."""
import importlib.util
import shutil
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient


class TestPreview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # initialize() runs at import, so even __file__ must point outside the real site.
        copied = Path(folder.name) / "server.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "server.py", copied)
        spec = importlib.util.spec_from_file_location("isolated_preview", copied)
        self.site = importlib.util.module_from_spec(spec)
        modules = {name:ModuleType(name) for name in ("aba","engine","catalog","negatives")}
        self.backend = modules["negatives"]
        self.backend.enabled = Mock(return_value=True)
        self.backend.execute = Mock(return_value={"status":"pending","message":"模拟待审批"})
        self.backend.refresh = Mock(return_value={"status":"success","message":"模拟回读成功"})
        with patch.dict(sys.modules, {**modules, spec.name:self.site}):
            spec.loader.exec_module(self.site)
        self.addCleanup(self.site.pool.shutdown)
        self.assertTrue(self.site.DB.is_relative_to(Path(folder.name).resolve()))
        self.client = self.enterContext(TestClient(self.site.app,base_url=f"http://127.0.0.1:{self.site.PORT}"))
        self.client.headers["x-console-key"] = self.client.get("/api/settings").json()["token"]
        self.yesterday = date.today() - timedelta(days=1)
        self.period = f"{self.yesterday-timedelta(days=29)} - {self.yesterday}"
        self.campaign = dict(profile_id="101", portfolio_id="202", campaign_id="303", name="测试活动",
                             portfolio_name="示例 测试", store="模拟店铺", country="US", currency="USD",
                             type="sp", state="enabled", period=self.period)
        self.pick = dict(report="report-a", kind="phrase", term="animal")
        self.report("report-a")

    def report(self, rid, age=0, **overrides):
        campaign = dict(self.campaign,**overrides)
        summary = dict(id=rid, campaign=campaign)
        plan = dict(phrase=[["animal","模拟理由"],["missing","模拟缺失"]], exact=[["animal rug","模拟理由"]])
        terms = {
            "animal rug": {"clicks":5, "spend":1.2, "orders":0},
            "blue animal": {"clicks":7, "spend":2.3, "orders":1},
            "animal": {"clicks":4, "spend":3.4, "orders":2},
            "animals": {"clicks":90, "spend":90, "orders":90},
            "animalistic": {"clicks":80, "spend":80, "orders":80},
        }
        report = {**summary, "plan":plan, "stats":{"terms":terms}}
        self.site.sql("insert or replace into reports values(?,?,?,?,?)", rid, time.time()-age,
                      campaign["profile_id"]+"/"+campaign["campaign_id"],
                      self.site.serial(summary), self.site.serial(report))

    def preview(self, **overrides):
        return self.client.post("/api/negatives/preview", json=dict(self.pick,**overrides))

    def confirm(self, token, **overrides):
        return self.client.post("/api/negatives/confirm", json=dict({"token":token,"confirmed":True}, **overrides))

    def events(self):
        return self.client.get("/api/events").json()["items"]

    def test_phrase_includes_converting_queries_and_skips_substrings(self):
        data = self.preview().json()
        self.assertTrue(data["allowed"])
        self.assertTrue(data["token"])
        self.assertEqual((data["coverage"], data["clicks"], data["spend"], data["orders"]), (3,16,6.9,3))
        self.assertEqual([r["term"] for r in data["conversions"]], ["animal","blue animal"])
        self.assertEqual(data["campaign"],self.campaign)
        self.backend.execute.assert_not_called()

    def test_exact_is_single_query(self):
        data = self.preview(kind="exact",term="animal rug").json()
        self.assertTrue(data["allowed"])
        self.assertEqual((data["coverage"],data["clicks"],data["orders"]), (1,5,0))

    def test_readonly_preview_and_confirmation(self):
        issued = self.preview().json()["token"]
        self.backend.enabled.return_value = False
        data = self.preview().json()
        self.assertFalse(data["allowed"])
        self.assertNotIn("token",data)
        self.assertEqual(data["coverage"],3)
        self.assertEqual(self.confirm(issued).status_code,403)
        self.backend.execute.assert_not_called()
        self.assertEqual(self.events(),[])

    def test_rejects_unrecommended_or_invalid_selection(self):
        self.assertEqual(self.preview(kind="exact").status_code,400)
        self.assertEqual(self.preview(term="other").status_code,400)
        self.assertEqual(self.preview(report="unknown").status_code,404)
        self.assertEqual(self.preview(kind="broad").status_code,422)
        self.assertEqual(self.preview(campaign_id="123").status_code,422)
        self.assertFalse(self.preview(term="missing").json()["allowed"])
        self.backend.execute.assert_not_called()

    def test_rejects_stale_reports_or_unsupported_campaign(self):
        old = self.yesterday - timedelta(days=1)
        for case in (dict(age=3601),dict(type="sb"),dict(state="paused"),dict(period=f"{old} - {old}")):
            with self.subTest(case=case):
                self.report(self.pick["report"],**case)
                data = self.preview().json()
                self.assertFalse(data["allowed"])
                self.assertNotIn("token",data)
        self.backend.execute.assert_not_called()

    def test_confirmation_rechecks_latest_scope(self):
        self.report("report-a",age=2)
        token = self.preview().json()["token"]
        self.report("report-b")
        self.assertFalse(self.preview().json()["allowed"])
        self.assertEqual(self.confirm(token).status_code,403)
        self.backend.execute.assert_not_called()

    def test_expired_ticket_and_changed_fields(self):
        token = self.preview().json()["token"]
        self.assertEqual(self.confirm(token,confirmed=False).status_code,422)
        self.assertEqual(self.confirm(token,term="other").status_code,422)
        self.assertEqual(self.confirm(token,campaign_id="123").status_code,422)
        self.site.tickets[token] = (time.time()-1,self.site.tickets[token][1])
        self.assertEqual(self.confirm(token).status_code,409)
        self.assertEqual(self.confirm("random").status_code,409)
        self.backend.execute.assert_not_called()

    def test_token_single_use_and_refresh_does_not_resubmit(self):
        token = self.preview().json()["token"]
        event = self.confirm(token).json()
        self.assertEqual(event["status"],"pending")
        self.assertEqual(self.confirm(token).status_code,409)
        self.assertEqual(len(self.events()),1)
        self.assertEqual(self.events()[0]["campaign"],self.campaign)
        path = "/api/events/"+event["id"]+"/refresh"
        self.backend.enabled.return_value = False
        self.assertEqual(self.client.post(path,json={}).json()["status"],"success")
        self.assertEqual(self.events()[0]["status"],"success")
        self.assertEqual(self.client.post(path,json={}).status_code,409)
        self.backend.execute.assert_called_once_with(self.campaign,"animal","phrase")
        self.backend.refresh.assert_called_once_with(self.campaign,"animal","phrase")

    def test_ambiguous_response_persisted_and_redacted(self):
        self.backend.execute.side_effect = TimeoutError("sensitive backend details")
        token = self.preview().json()["token"]
        result = self.confirm(token)
        self.assertEqual(result.json()["status"],"unknown")
        self.assertNotIn("sensitive",result.text)
        self.assertEqual(self.events()[0]["status"],"unknown")
        self.assertEqual(self.confirm(token).status_code,409)
        self.backend.execute.assert_called_once()

    def test_console_key_and_origin_required(self):
        path = "/api/negatives/preview"
        for headers in ({"x-console-key":"bad"},{"origin":"https://example.org"}):
            self.assertEqual(self.client.post(path,json=self.pick,headers=headers).status_code,403)
        self.backend.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
