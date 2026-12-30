"""Offline ASGI checks. Database, console, browser peers and ad services are isolated."""
import importlib.util
import json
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

import workbench_lan


class TestLan(unittest.TestCase):
    server_ip = "192.168.29.30"
    peer = "192.168.29.31"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        copied = root / "server.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "server.py", copied)
        assets = root / "static"
        assets.mkdir()
        for name in ("index.html", "lan-login.html", "lan-login.js", "app.js", "app.css", "icon.svg"):
            (assets / name).write_text(name, encoding="utf8")
        spec = importlib.util.spec_from_file_location("isolated_lan", copied)
        self.site = importlib.util.module_from_spec(spec)
        fake = {name: ModuleType(name) for name in ("aba", "catalog", "engine", "negatives")}
        self.ads = fake["negatives"]
        self.ads.enabled = Mock(return_value=True)
        self.ads.execute = Mock()
        self.ads.refresh = Mock()
        with patch.dict(sys.modules, {**fake, spec.name: self.site}):
            spec.loader.exec_module(self.site)
        self.addCleanup(self.site.pool.shutdown)
        self.assertTrue(self.site.DB.is_relative_to(root.resolve()))
        self.submit = self.enterContext(patch.object(self.site.pool, "submit"))
        self.gateway = self.site.lan
        self.local = self.browser("127.0.0.1", "127.0.0.1")
        self.local.headers["x-console-key"] = self.local.get("/api/settings").json()["token"]
        self.gateway.configure(self.server_ip + "/24")
        self.remote = self.browser(self.peer)
        end = date.today() - timedelta(days=1)
        self.selection = dict(profile_id="11", portfolio_id="22", campaign_id="33",
                              start=str(end-timedelta(days=29)), end=str(end))
        campaign = dict(self.selection, period=self.selection["start"]+" - "+str(end),
                        name="模拟活动", state="enabled", type="sp", currency="USD")
        summary = dict(id="demo", campaign=campaign)
        report = dict(summary, rows=[], plan={"phrase": [["blue", "模拟依据"]]},
                      stats={"terms": {"blue rug": dict(clicks=25, spend=24, orders=1)}})
        self.site.sql("insert into reports values(?,?,?,?,?)", "demo", time.time(), "11/33",
                      self.site.serial(summary), self.site.serial(report))
        self.pick = dict(report="demo", kind="phrase", term="blue")

    def tearDown(self):
        self.ads.execute.assert_not_called()
        self.ads.refresh.assert_not_called()

    def browser(self, peer, host=None):
        url = f"http://{host or self.server_ip}:{self.site.PORT}"
        return self.enterContext(TestClient(self.site.app, base_url=url, client=(peer, 49152)))

    def control(self, action):
        response = self.local.post("/api/lan/access", json={"action": action})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def login(self, client=None, code=None):
        client = client or self.remote
        response = client.post("/api/lan/login", json={"code": code or self.gateway.code})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True})
        client.headers["x-console-key"] = client.get("/api/settings").json()["token"]
        return response

    def test_local_works_without_login_with_or_without_lan(self):
        for active in (False, True):
            with self.subTest(active=active):
                if not active:
                    self.site.lan = workbench_lan.LanGateway(self.site.PORT)
                else:
                    self.site.lan = self.gateway
                self.assertEqual(self.local.get("/").text, "index.html")
                settings = self.local.get("/api/settings").json()
                self.assertFalse(settings["remote"])
                self.assertTrue(settings["write"] and settings["canAnalyze"])
                self.assertEqual(settings["token"], self.site.TOKEN)
                self.assertEqual(settings["lanUrl"], self.gateway.url if active else None)
                self.assertNotIn("code", settings)
                self.assertEqual(self.local.get("/api/reports/demo").status_code, 200)
                if not active:
                    self.assertEqual(self.remote.get("/").status_code, 403)
        self.assertEqual(self.control("view")["code"], self.gateway.code)
        self.assertEqual(self.local.post("/api/lan/access", json={"action": "rotate"},
                                         headers={"x-console-key": "invalid"}).status_code, 403)

    def test_before_login_only_login_assets_are_public(self):
        self.assertEqual(self.remote.get("/").text, "lan-login.html")
        for name in ("lan-login.js", "app.css", "icon.svg"):
            self.assertEqual(self.remote.get("/static/"+name).status_code, 200)
        for path in ("/api/settings", "/api/connection", "/api/history", "/api/reports/demo",
                     "/api/export/demo/csv", "/api/events", "/api/jobs/demo", "/static/app.js",
                     "/api/portfolios", "/api/campaigns/11/22"):
            with self.subTest(path=path):
                denied = self.remote.get(path)
                self.assertEqual(denied.status_code, 401)
                self.assertEqual(denied.headers["cache-control"], "no-store")
                self.assertNotIn(self.gateway.code, denied.text)
                self.assertNotIn(self.site.TOKEN, denied.text)
        for path in ("/api/lan/access", "/api/analyze", "/api/negatives/preview", "/api/negatives/confirm"):
            self.assertEqual(self.remote.post(path, json={}, headers={"x-console-key": self.site.TOKEN}).status_code, 401)
        self.submit.assert_not_called()

    def test_valid_code_sets_browser_bound_session_and_separate_console_key(self):
        response = self.login(code=self.gateway.code.lower().replace("-", " "))
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        settings = self.remote.get("/api/settings").json()
        self.assertTrue(settings["remote"])
        self.assertFalse(settings["write"])
        self.assertNotEqual(settings["token"], self.site.TOKEN)
        self.assertNotIn(self.gateway.code, str(settings))
        self.assertEqual(self.remote.get("/").text, "index.html")
        self.assertEqual(self.remote.get("/api/history").json()["items"][0]["id"], "demo")
        self.assertEqual(self.remote.get("/api/export/demo/csv").status_code, 200)
        other = self.browser("192.168.29.32")
        other.cookies.update(self.remote.cookies)
        self.assertEqual(other.get("/api/history").status_code, 401)
        self.login(other)
        self.assertNotEqual(other.headers["x-console-key"], settings["token"])
        for bad in (self.site.TOKEN, other.headers["x-console-key"]):
            self.assertEqual(self.remote.post("/api/negatives/preview", json=self.pick,
                                              headers={"x-console-key": bad}).status_code, 403)

    def test_only_configured_host_and_subnet_are_accepted(self):
        for ip in ("192.168.28.31", "192.168.29.0", "192.168.29.255", "10.0.0.5", "::1"):
            with self.subTest(ip=ip):
                outside = self.browser(ip)
                self.assertEqual(outside.get("/", headers={"X-Forwarded-For": self.peer}).status_code, 403)
        for host in (f"127.0.0.1:{self.site.PORT}", f"localhost:{self.site.PORT}",
                     f"192.168.29.33:{self.site.PORT}", f"{self.server_ip}:1234", "example.invalid"):
            with self.subTest(host=host):
                headers = {"host": host, "X-Forwarded-For": "127.0.0.1",
                           "X-Forwarded-Host": f"127.0.0.1:{self.site.PORT}"}
                self.assertEqual(self.remote.get("/api/settings", headers=headers).status_code, 403)
        self.assertEqual(self.remote.get("/api/settings", headers={"X-Forwarded-For": "127.0.0.1"}).status_code, 401)
        self.assertEqual(self.remote.post("/api/lan/login", json={"code": self.gateway.code},
                                          headers={"origin": "http://example.invalid"}).status_code, 403)
        self.assertFalse(self.gateway.sessions)

    def test_nonprivate_broad_or_reserved_listen_addresses_rejected(self):
        for address in ("0.0.0.0/24", "127.0.0.1/24", "192.168.29.30/16", "192.168.29.255/24",
                        "192.168.29.0/24", "192.168.29.30/31", "198.51.100.1/24"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                workbench_lan.LanGateway(self.site.PORT).configure(address)

    def test_bad_codes_rate_limited_per_peer_and_time_window(self):
        with patch.object(workbench_lan, "time") as clock:
            clock.monotonic.return_value = 100
            for _ in range(6):
                self.assertEqual(self.remote.post("/api/lan/login", json={"code": "bad"}).status_code, 401)
            self.assertEqual(self.remote.post("/api/lan/login", json={"code": self.gateway.code}).status_code, 429)
            self.login(self.browser("192.168.29.32"))
            clock.monotonic.return_value = 161
            self.login()

    def test_expiry_and_logout_revoke_sessions(self):
        with patch.object(workbench_lan, "time") as clock:
            clock.monotonic.return_value = 100
            self.login()
            clock.monotonic.return_value += workbench_lan.LIFETIME
            self.assertEqual(self.remote.get("/api/settings").status_code, 401)
            self.login()
            replay = self.browser(self.peer)
            replay.cookies.update(self.remote.cookies)
            self.assertEqual(self.remote.post("/api/lan/logout", json={}).status_code, 200)
            self.assertEqual(replay.get("/api/settings").status_code, 401)

    def test_rotation_is_local_only_and_revokes_sessions_but_keeps_analysis(self):
        self.login()
        second = self.browser("192.168.29.32")
        self.login(second)
        old = self.gateway.code
        self.control("enable")
        for action in ("view", "enable", "disable", "rotate"):
            self.assertEqual(self.remote.post("/api/lan/access", json={"action": action}).status_code, 403)
        changed = self.control("rotate")
        self.assertNotEqual(changed["code"], old)
        self.assertTrue(changed["allowAnalysis"])
        for client in (self.remote, second):
            self.assertEqual(client.get("/api/history").status_code, 401)
        self.assertEqual(self.remote.post("/api/lan/login", json={"code": old}).status_code, 401)
        self.login(code=changed["code"])

    def test_remote_preview_never_issues_a_ticket_or_allows_confirmation(self):
        self.login()
        local = self.local.post("/api/negatives/preview", json=self.pick).json()
        self.assertTrue(local["allowed"])
        for state in ("disable", "enable"):
            self.control(state)
            remote = self.remote.post("/api/negatives/preview", json=self.pick).json()
            self.assertFalse(remote["allowed"])
            self.assertNotIn("token", remote)
            self.assertEqual(remote["orders"], 1)
            denied = self.remote.post("/api/negatives/confirm", json={"token": local["token"], "confirmed": True})
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(self.remote.post("/api/events/demo/refresh", json={}).status_code, 403)
            self.assertEqual(list(self.site.tickets), [local["token"]])
            self.assertEqual(self.site.sql("select * from events"), [])

    def test_analysis_requires_explicit_local_enable_and_can_be_disabled(self):
        self.login()
        self.assertFalse(self.remote.get("/api/settings").json()["canAnalyze"])
        self.assertEqual(self.remote.post("/api/analyze", json=self.selection).status_code, 403)
        self.submit.assert_not_called()
        self.control("enable")
        self.assertTrue(self.remote.get("/api/settings").json()["canAnalyze"])
        started = self.remote.post("/api/analyze", json=self.selection)
        self.assertEqual(started.status_code, 200)
        self.submit.assert_called_once()
        self.assertEqual(started.json()["id"], self.submit.call_args.args[1])
        self.control("disable")
        self.assertEqual(self.remote.post("/api/analyze", json=self.selection).status_code, 403)
        self.submit.assert_called_once()

    @staticmethod
    def memory_store(initial=None):
        store = Mock(spec_set=["load", "save"])
        store.load.return_value = initial

        def save(code):
            store.load.return_value = code

        store.save.side_effect = save
        return store

    def restart_with(self, store, policy=None):
        # A new gateway has process-local sessions and reloads the supplied stores.
        gateway = workbench_lan.LanGateway(self.site.PORT)
        gateway.configure(self.server_ip + "/24", store=store, policy=policy)
        self.site.lan = self.gateway = gateway

    def test_first_start_saves_once_restart_reuses_code_but_not_session(self):
        store = self.memory_store()
        self.restart_with(store)
        first = self.control("view")["code"]
        self.assertTrue(first)
        store.save.assert_called_once_with(first)
        self.login(code=first)
        old_key = self.remote.headers["x-console-key"]
        self.control("enable")
        self.control("disable")
        self.restart_with(store)
        self.assertEqual(self.remote.get("/api/history").status_code, 401)
        self.assertEqual(self.control("view")["code"], first)
        self.login(code=first)
        self.assertNotEqual(self.remote.headers["x-console-key"], old_key)
        store.save.assert_called_once_with(first)

    def test_only_local_rotate_replaces_saved_code_and_revokes_previous_access(self):
        previous = "ABCD-EFGH-2345"
        store = self.memory_store(previous)
        self.restart_with(store)
        self.assertEqual(self.control("view")["code"], previous)
        self.login(code=previous)
        self.assertEqual(self.remote.post("/api/lan/access", json={"action": "rotate"}).status_code, 403)
        store.save.assert_not_called()
        changed = self.control("rotate")["code"]
        self.assertNotEqual(changed, previous)
        store.save.assert_called_once_with(changed)
        for restarted in (False, True):
            with self.subTest(restarted=restarted):
                if restarted:
                    self.restart_with(store)
                self.assertEqual(self.control("view")["code"], changed)
                self.assertEqual(self.remote.get("/api/history").status_code, 401)
                self.assertEqual(self.remote.post("/api/lan/login", json={"code": previous}).status_code, 401)
                self.login(code=changed)
        store.save.assert_called_once_with(changed)

    def test_unreadable_store_is_not_treated_as_first_start(self):
        store = self.memory_store("ABCD-EFGH-2345")
        store.load.side_effect = ValueError("simulated corrupt record")
        gateway = workbench_lan.LanGateway(self.site.PORT)
        with self.assertRaises(ValueError):
            gateway.configure(self.server_ip + "/24", store=store)
        store.save.assert_not_called()
        self.assertIsNone(gateway.code)
        store.load.side_effect = None
        self.restart_with(store)
        self.assertEqual(self.control("view")["code"], "ABCD-EFGH-2345")
        store.save.assert_not_called()

    def test_failed_rotation_preserves_code_session_and_saved_value(self):
        previous = "ABCD-EFGH-2345"
        store = self.memory_store(previous)
        self.restart_with(store)
        self.login(code=previous)
        key = self.remote.headers["x-console-key"]
        store.save.side_effect = OSError("simulated write failure")
        response = self.local.post("/api/lan/access", json={"action": "rotate"})
        self.assertEqual(response.status_code, 503)
        store.save.assert_called_once()
        self.assertNotIn(store.save.call_args.args[0], response.text)
        self.assertEqual(self.control("view")["code"], previous)
        self.assertEqual(self.remote.get("/api/settings").json()["token"], key)
        self.assertEqual(self.remote.get("/api/history").status_code, 200)
        self.login(self.browser("192.168.29.32"), code=previous)
        self.restart_with(store)
        self.assertEqual(self.control("view")["code"], previous)
        store.save.assert_called_once()

    def test_analysis_setting_survives_rotation_and_restart_in_both_states(self):
        state = self.site.STATE
        store = self.memory_store()
        self.restart_with(store, workbench_lan.AnalysisPolicy(state))
        self.assertFalse(self.control("view")["allowAnalysis"])
        for action, expected in (("enable", True), ("disable", False)):
            with self.subTest(action=action):
                self.assertIs(self.control(action)["allowAnalysis"], expected)
                saved = json.loads((state / "lan-policy.json").read_text(encoding="utf-8-sig"))
                self.assertIs(saved["allowAnalysis"], expected)
                self.login()
                changed = self.control("rotate")
                self.assertIs(changed["allowAnalysis"], expected)
                self.assertEqual(self.remote.get("/api/settings").status_code, 401)
                self.restart_with(store, workbench_lan.AnalysisPolicy(state))
                self.assertIs(self.control("view")["allowAnalysis"], expected)
                self.login(code=changed["code"])
                self.assertIs(self.remote.get("/api/settings").json()["canAnalyze"], expected)

    def test_policy_accepts_only_explicit_boolean_true(self):
        policy = workbench_lan.AnalysisPolicy(self.site.STATE)
        path = self.site.STATE / "lan-policy.json"
        self.assertIs(policy.load(), False)
        for raw in (b"{", b"\xff", b"[]", b"null", b"true", b"{}", b'{"allowAnalysis":false}',
                    b'{"allowAnalysis":1}', b'{"allowAnalysis":"true"}', b'{"allowAnalysis":[true]}'):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                self.assertIs(policy.load(), False)
        path.write_text('{"allowAnalysis":true}', encoding="utf8")
        self.assertIs(policy.load(), True)

    def test_failed_policy_write_keeps_previous_permission_and_session(self):
        store = self.memory_store()
        for before, action in ((False, "enable"), (True, "disable")):
            with self.subTest(before=before):
                policy = workbench_lan.AnalysisPolicy(self.site.STATE)
                policy.save(before)
                self.restart_with(store, policy)
                self.login()
                session = self.remote.headers["x-console-key"]
                before_files = set(self.site.STATE.iterdir())
                with patch.object(workbench_lan.os, "replace", side_effect=OSError("simulated write failure")):
                    result = self.local.post("/api/lan/access", json={"action": action})
                self.assertEqual(result.status_code, 503)
                self.assertEqual(set(self.site.STATE.iterdir()), before_files)
                self.assertIs(self.control("view")["allowAnalysis"], before)
                self.assertIs(workbench_lan.AnalysisPolicy(self.site.STATE).load(), before)
                settings = self.remote.get("/api/settings").json()
                self.assertEqual(settings["token"], session)
                self.assertIs(settings["canAnalyze"], before)
                started = self.remote.post("/api/analyze", json=self.selection)
                self.assertEqual(started.status_code, 200 if before else 403)
        self.submit.assert_called_once()

    def test_analysis_is_shared_by_logged_in_peers_but_management_stays_local(self):
        self.login()
        self.control("enable")
        second = self.browser("192.168.29.32")
        self.assertEqual(second.post("/api/analyze", json=self.selection).status_code, 401)
        self.login(second)
        self.assertNotEqual(self.remote.headers["x-console-key"], second.headers["x-console-key"])
        for client, campaign_id in ((self.remote, "33"), (second, "34")):
            settings = client.get("/api/settings").json()
            self.assertTrue(settings["canAnalyze"])
            self.assertFalse(settings["write"])
            for action in ("view", "rotate", "enable", "disable"):
                self.assertEqual(client.post("/api/lan/access", json={"action": action}).status_code, 403)
            selection = dict(self.selection, campaign_id=campaign_id)
            result = client.post("/api/analyze", json=selection)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(self.submit.call_args.args[1], result.json()["id"])
        self.assertEqual(self.submit.call_count, 2)
        self.control("disable")
        for client in (self.remote, second):
            self.assertFalse(client.get("/api/settings").json()["canAnalyze"])
            self.assertEqual(client.post("/api/analyze", json=self.selection).status_code, 403)
        self.assertEqual(self.submit.call_count, 2)
