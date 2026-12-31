"""Offline rule-desk API flows in a private, temporary instance."""
from datetime import date, timedelta
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import engine
from test_engine import DRAFT, FINAL, record


API = "/api/rule-admin/"
ALICE = dict(id="a", username="示例甲")
BOB = dict(id="b", username="示例乙")


def draft(value=21):
    return dict(kind="draft", reply="已准备草案。", changes=[dict(key="exactSpend", value=value)],
                reason="提高精否金额门槛", acceptance="")


def review(prompt, schema):
    """Return only suggestions that meet the actual job's numeric gate."""
    fields = schema["required"]
    if fields == ["roots"]:
        return dict(roots=[])
    if "compare" in fields:
        return dict(DRAFT, core="rug")
    if "exactReview" in fields:
        data = json.loads(prompt.split("DATA_JSON\n", 1)[1])
        return dict(FINAL, core="rug", exactReview=[
            dict(term=q, status="selected", reason="假设成本偏高。") for q in data["exactEligible"]])
    if "frequency" in fields:
        return dict(frequency=[], sources=[], summary="无有效属性")
    raise AssertionError(fields)


class TestRuleDesk(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        server = Path(tmp) / "server.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "server.py", server)
        spec = importlib.util.spec_from_file_location("desk_test_server", server)
        self.site = site = importlib.util.module_from_spec(spec)
        offline = {name: ModuleType(name) for name in ("aba", "negatives", "catalog")}
        with patch.dict(sys.modules, {spec.name: site, **offline}):
            spec.loader.exec_module(site)

        self.actor = ALICE
        site.admin_auth.user = lambda request: self.actor
        site.admin_auth.verify_otp = Mock(return_value=True)
        site.negatives.enabled = lambda: True
        site.negatives.execute = Mock(side_effect=AssertionError("unexpected ad write"))
        site.aba.lookup = Mock(return_value={})
        site.find_port = lambda *a: {}
        site.attach_listing = lambda *a: None
        end = date.today() - timedelta(days=1)
        self.selection = dict(profile_id="1", portfolio_id="2", campaign_id="3",
                              start=str(end - timedelta(days=29)), end=str(end))
        self.campaign = dict(self.selection, name="虚构活动", currency="USD", country="US", type="sp",
                             period=self.selection["start"] + " - " + self.selection["end"], state="enabled")
        site.campaigns = lambda *a, **kw: dict(items=[dict(self.campaign)])
        site.catalog.terms = Mock(return_value=[record("blue rug", 25, 18)])
        self.chat_cli = self.enterContext(patch.object(engine, "request_rule_chat", return_value=draft()))
        self.analysis_cli = self.enterContext(patch.object(engine._shared["_judge"]._transport, "request",
                                                          side_effect=review))
        self.client = self.enterContext(TestClient(site.app))
        self.addCleanup(site.rule_desk.pool.shutdown)
        self.addCleanup(site.pool.shutdown)
        self.client.headers["x-console-key"] = self.client.get("/api/settings").json()["token"]

    def post(self, path, status=200, **payload):
        response = self.client.post(path if path.startswith("/") else API + path, json=payload)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_context_includes_reference_and_personal_history_only_in_private_prompt(self):
        source = dict(title="虚构样例", turns=3, url="https://chatgpt.com/c/"+"a"*36,
                      notes=["独立计算每个活动，不跨活动汇总。"])
        self.site.rule_desk.source.write_text(json.dumps(source), encoding='utf-8')
        self.chat("第一条私有讨论")
        self.chat("继续第一条，调到 21")
        prompt = self.chat_cli.call_args.args[0]
        self.assertIn(source['notes'][0], prompt)
        self.assertIn("第一条私有讨论", prompt)
        self.assertNotIn(source['url'], prompt)
        for path in ('/api/settings','/api/history','/api/events'):
            result = self.client.get(path).text
            self.assertNotIn(source['notes'][0], result)
            self.assertNotIn("第一条私有讨论", result)
        self.assertEqual(self.state()['source'], source)

    def test_invalid_personal_inputs_are_not_echoed(self):
        response = self.client.post('/api/personal/login', json=['invalid-secret'])
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('invalid-secret', response.text)
        response = self.client.post(API+'confirm', json=dict(token='secret-token', otp='abcdef'))
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('secret-token', response.text)
        self.assertNotIn('abcdef', response.text)

    def state(self):
        response = self.client.get(API + "state")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def finish_chat(self, tid):
        # A sentinel on the single-worker pool completes only after the turn is persisted.
        self.site.rule_desk.pool.submit(lambda: None).result(timeout=5)
        turn = self.state()["turns"][-1]
        self.assertEqual(turn["id"], tid)
        return turn["answer"]

    def chat(self, message="精否金额调为 21 美元", *, kind="draft", base=1):
        tid = self.post("chat", 202, base=base, message=message)["id"]
        answer = self.finish_chat(tid)
        self.assertEqual(answer["kind"], kind, answer)
        return tid

    def confirm(self, preview, status=200, **overrides):
        body = dict(token=preview["token"], confirmed=True, otp="000001")
        return self.post("confirm", status, **{**body, **overrides})

    def run_job(self):
        return self.post("/api/analyze", **self.selection)["id"]

    def report(self, jid):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = self.client.get("/api/jobs/" + jid).json()
            if state["status"] != "running":
                self.assertEqual(state["status"], "done", state)
                return self.client.get("/api/reports/" + jid).json()
            time.sleep(.01)
        self.fail("Analysis did not complete")

    def test_pending_preview_confirmation_replay_and_rollback(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.chat_cli.side_effect = lambda *_: draft() if release.wait(5) else None
        tid = self.post("chat", 202, base=1, message="精否门槛改为 21 美元")["id"]
        self.assertIsNone(self.state()["turns"][-1]["answer"])
        self.post("chat", 429, base=1, message="再次发送")
        self.post("preview", 409, base=1, draft=tid)
        release.set()
        self.assertEqual(self.finish_chat(tid)["target"]["exactSpend"], 21)
        preview = self.post("preview", base=1, draft=tid)
        self.assertEqual(preview["groups"]["exact"]["removed"], ["floral rug"])
        self.assertEqual(preview["before"], engine.DEFAULT_RULES)
        self.confirm(preview, 409, confirmed=False)
        self.confirm(preview, 422, confirmed="true")
        self.confirm(preview, 422, target=dict(exactSpend=999))
        self.site.admin_auth.verify_otp.assert_not_called()
        self.site.admin_auth.verify_otp.return_value = False
        self.confirm(preview, 403)
        self.assertEqual(self.state()["ruleRevision"], 1)
        self.site.admin_auth.verify_otp.return_value = True
        live = self.confirm(preview, otp="000002")
        self.assertEqual(live, dict(ruleRevision=2, rules=dict(engine.DEFAULT_RULES, exactSpend=21)))
        self.confirm(preview, 409)
        self.post("chat", 409, base=1, message="过期操作")
        self.post("preview", 409, base=1, draft=tid)
        rollback = self.post("preview", base=2, rollback=1)
        self.assertEqual(rollback["groups"]["exact"]["added"], ["floral rug"])
        self.assertEqual(self.state()["ruleRevision"], 2)
        self.assertEqual(self.confirm(rollback, otp="000003"), dict(ruleRevision=3, rules=engine.DEFAULT_RULES))
        versions = self.state()["versions"]
        self.assertEqual([v["revision"] for v in versions], [3, 2, 1])
        self.assertEqual(versions[0]["rollback"], 1)
        self.assertEqual(versions[1]["username"], ALICE["username"])
        self.assertEqual(self.client.get("/api/history").json()["items"], [])
        self.analysis_cli.assert_not_called()
        self.site.aba.lookup.assert_not_called()

    def test_private_history_drafts_and_confirmation_are_bound_to_the_actor(self):
        ref = dict(title="虚构示例", url="https://chatgpt.com/c/00000000-0000-0000-0000-000000000000",
                   turns=3, notes=["测试摘要"])
        self.site.rule_desk.source.write_text(json.dumps(ref), encoding="utf-8")
        alice = self.chat("甲的私有说明")
        self.assertIn("测试摘要", self.chat_cli.call_args.args[0])
        self.assertNotIn(ref["url"], self.chat_cli.call_args.args[0])
        ticket = self.post("preview", base=1, draft=alice)
        self.actor = BOB
        self.assertEqual(self.state()["turns"], [])
        self.post("preview", 409, base=1, draft=alice)
        self.confirm(ticket, 409)
        bob = self.chat("乙的私有说明")
        self.assertNotIn("甲的私有说明", self.chat_cli.call_args.args[0])
        second = self.post("preview", base=1, draft=bob)
        self.actor = ALICE
        self.assertEqual([t["id"] for t in self.state()["turns"]], [alice])
        self.confirm(ticket)
        self.actor = BOB
        self.confirm(second, 409)
        self.assertEqual(self.state()["ruleRevision"], 2)
        self.site.admin_auth.verify_otp.assert_called_once_with(ALICE, "000001")

    def test_follow_up_cancels_old_draft_and_development_cannot_publish(self):
        tid = self.chat("先讨论精否阈值")
        first = self.post("preview", base=1, draft=tid)
        latest = self.post("preview", base=1, draft=tid)
        self.confirm(first, 409)
        self.chat_cli.return_value = dict(draft(), kind="discussion", changes=[])
        followup = self.chat("先别改", kind="discussion")
        self.assertIn("先讨论精否阈值", self.chat_cli.call_args.args[0])
        self.confirm(latest, 409)
        self.post("preview", 409, base=1, draft=followup)
        self.chat_cli.return_value = dict(draft(), kind="development", changes=[], acceptance="验证分组")
        dev = self.chat("按组调整算法", kind="development")
        self.post("preview", 409, base=1, draft=dev)
        self.assertEqual(self.state()["ruleRevision"], 1)
        self.site.admin_auth.verify_otp.assert_not_called()

    def test_invalid_changes_and_expired_tickets_fail_closed(self):
        self.post("chat", 422, base=True, message="无效")
        self.post("chat", 422, base=1, message="无效", rules=engine.DEFAULT_RULES)
        self.chat_cli.assert_not_called()
        for raw in (draft(0), draft(100001), draft(True), draft(2.5), draft("10"), draft(15),
                    dict(draft(), changes=draft()["changes"] * 2),
                    dict(draft(), changes=[dict(key="script", value=1)]),
                    dict(draft(), kind="development", acceptance="不允许部分实施")):
            with self.subTest(raw=raw):
                self.chat_cli.return_value = raw
                tid = self.chat(kind="error")
                self.post("preview", 409, base=1, draft=tid)
        self.chat_cli.return_value = draft()
        preview = self.post("preview", base=1, draft=self.chat())
        self.site.rule_desk.tickets[preview["token"]]["expiry"] = 0
        self.confirm(preview, 409)
        self.assertEqual(self.state()["rules"], engine.DEFAULT_RULES)
        self.assertEqual(len(self.state()["versions"]), 1)

    def test_restart_preserves_revision_and_turns_but_not_confirmation(self):
        preview = self.post("preview", base=1, draft=self.chat())
        self.confirm(preview)
        rollback = self.post("preview", base=2, rollback=1)
        previous = self.state()
        self.site.rule_desk.pool.shutdown()
        reopened = self.site.RuleDesk(self.site.STATE, engine)
        self.addCleanup(reopened.pool.shutdown)
        self.assertEqual(reopened.state(ALICE["id"]), previous)
        self.assertEqual(reopened.state(BOB["id"])["turns"], [])
        self.assertNotIn(rollback["token"], reopened.tickets)

    def test_missing_exchange_rate_blocks_spend_preview_not_attribute_counts(self):
        jid = self.run_job()
        saved = self.report(jid)
        # Simulate a historic report from a site with no monthly rate.
        saved["campaign"].update(currency="CAD", usd_to_local=None)
        self.site.sql("UPDATE reports SET payload=? WHERE id=?", json.dumps(saved), jid)
        tid = self.chat()
        self.post("preview", 422, base=1, draft=tid, report=jid)
        self.assertEqual(self.site.rule_desk.tickets, {})
        self.chat_cli.return_value = dict(draft(), changes=[dict(key="attributeOrders", value=5)],
                                          reason="提高属性订单门槛")
        preview = self.post("preview", base=1, draft=self.chat("属性根至少 5 单"), report=jid)
        self.assertTrue(preview["missingRate"])
        self.assertEqual(preview["after"]["attributeOrders"], 5)
        self.assertEqual(self.state()["ruleRevision"], 1)

    def test_saved_report_preview_is_offline_and_old_suggestions_are_disabled(self):
        jid = self.run_job()
        original = self.report(jid)
        self.assertEqual(original["plan"]["ruleRevision"], 1)
        pick = dict(report=jid, kind="exact", term="blue rug")
        allowed = self.post("/api/negatives/preview", **pick)
        self.assertTrue(allowed["allowed"])
        history = self.client.get("/api/history").json()
        self.analysis_cli.reset_mock()
        self.site.aba.lookup.reset_mock()
        self.site.catalog.terms.reset_mock()
        tid = self.chat()
        self.assertNotIn("blue rug", self.chat_cli.call_args.args[0])
        preview = self.post("preview", base=1, draft=tid, report=jid)
        self.assertEqual(preview["groups"]["exact"], dict(before=1, after=0, added=[], removed=["blue rug"]))
        self.confirm(preview)
        self.assertEqual(self.client.get("/api/history").json(), history)
        self.assertEqual(self.client.get("/api/reports/" + jid).json(), original)
        self.site.aba.lookup.assert_not_called()
        self.site.catalog.terms.assert_not_called()
        self.analysis_cli.assert_not_called()
        denied = self.post("/api/negatives/preview", **pick)
        self.assertFalse(denied["allowed"])
        self.assertNotIn("token", denied)
        self.post("/api/negatives/confirm", 403, token=allowed["token"], confirmed=True)
        self.site.negatives.execute.assert_not_called()
        self.assertEqual(self.client.get("/api/events").json()["items"], [])

    def test_queue_deduplicates_per_revision_and_freezes_before_fetch(self):
        release, entered = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def load(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError("Timed out waiting for new revision")
            return [record("blue rug", 25, 18)]
        self.site.catalog.terms.side_effect = load
        old = self.run_job()
        self.assertTrue(entered.wait(5))
        self.assertEqual(self.run_job(), old)
        self.confirm(self.post("preview", base=1, draft=self.chat()))
        new = self.run_job()
        self.assertNotEqual(old, new)
        self.assertEqual(self.run_job(), new)
        release.set()
        for jid, revision, floor in ((old, 1, 15), (new, 2, 21)):
            result = self.report(jid)
            plan = result["plan"]
            self.assertEqual(result["ruleRevision"], revision)
            self.assertEqual(plan["ruleRevision"], revision)
            self.assertEqual(plan["rules"]["exactSpend"], floor)
            self.assertEqual(plan["minSpend"], floor)
            self.assertEqual(bool(plan["exact"]), revision == 1)
        self.assertEqual(self.site.catalog.terms.call_count, 2)
        history = self.client.get("/api/history").json()["items"]
        self.assertCountEqual([r["ruleRevision"] for r in history], [1, 2])
