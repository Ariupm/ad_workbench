"""Offline checks for per-job thresholds and the administrator's candidate preview."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import unittest
from unittest.mock import patch

import engine
from test_engine import CAMPAIGN, DRAFT, FINAL, PERIOD, record


CUSTOM = dict(exactSpend=11, harvestClicks=9, harvestOrders=4, harvestSpend=12, attributeOrders=5)


def simulate(rows, rules, *, campaign=CAMPAIGN, attribute=None, partial=False, on_draft=None):
    calls = {}

    def decide(term):
        return dict(term=term, status="selected", reason="样本充分。")

    def reviewer(prompt, schema):
        text, payload = prompt.split("\nDATA_JSON\n", 1)
        data = json.loads(payload)
        fields = schema["required"]
        if fields == ["roots"]:
            return {"roots": []}
        if "compare" in fields:
            if on_draft:
                on_draft()
            calls["draft"] = text, data
            return dict(DRAFT, core="rug")
        if "exactReview" in fields:
            calls["final"] = text, data
            return dict(FINAL, core="rug", exactReview=[decide(q) for q in data["exactEligible"]])
        if "harvestReview" in fields:
            calls["harvest"] = text, data
            return dict(harvestReview=[decide(q) for q in data["harvestEligible"]])
        if "frequency" in fields:
            calls["roots"] = text, data
            if not attribute:
                return dict(frequency=[], sources=[], summary="")
            return dict(frequency=[dict(category="属性", terms=[attribute])],
                        sources=[dict(term=attribute, reason="符合需求。", tier="主推")], summary="")
        if "decisions" in fields:
            return dict(decisions=[decide(row["term"]) for row in data["candidates"]])
        if all(name.startswith("label_") for name in fields):
            return dict.fromkeys(fields, "属性")
        raise AssertionError(fields)

    result = engine.analyze(campaign, rows, PERIOD, rules=rules, reviewer=reviewer, best_effort=partial)
    return result, calls


class RuleEngineTests(unittest.TestCase):
    def test_prompt_gates_match_numeric_preview_and_audit(self):
        rows = [record("blue rug", 2, 11), record("green rug", 88, 10.99),
                record("red rug", 10, 12, 4), record("small rug", 9, 22, 4),
                record("navy rug", 35, 21, 3), record("white rug", 15, 11.99, 5),
                record("pink rug", 5, 18), record("pink", 2, 8, st_negative="活动词组否定"),
                record("black rug", 5, 19), record("black rug", 2, 8, st_negative="活动精准否定")]
        for partial in (True, False):
            result, calls = simulate(rows, CUSTOM, attribute="white", partial=partial)
            plan = result["plan"]
            self.assertEqual(plan["rules"], CUSTOM)
            self.assertEqual(list(dict(plan["exact"])), ["blue rug"])
            self.assertEqual(plan["harvest"], ["red rug"])
            self.assertEqual(list(dict(plan["expand"])), ["white"])
            for stage in ("draft", "final"):
                text, data = calls[stage]
                self.assertIn("至少11美元", text)
                self.assertIn("约20次点击", text)
                self.assertIn("至少5单", text)
                self.assertIn("点击超过9次、至少4单、花费至少12美元", text)
                self.assertEqual(data["exactEligible"], ["blue rug"])
                self.assertEqual(data["harvestEligible"], ["red rug"])
            self.assertIn("至少5单", calls["roots"][0])
            self.assertIn("点击超过9次、至少4单、花费至少12美元", calls["harvest"][0])
            ledger = {r["term"]: r["reason"] for r in plan["review"]["harvestReview"]}
            self.assertIn("未超过 9 次", ledger["small rug"])
            self.assertIn("不足 4 单", ledger["navy rug"])
            self.assertIn("不足 12.00 USD", ledger["white rug"])
            preview = engine.rule_candidates(result["stats"], CAMPAIGN, CUSTOM, plan["core"])
            self.assertEqual(preview, dict(exact=["blue rug"], harvest=["red rug"],
                                           attributes=["white", "white rug"], minSpend=11, minHarvestSpend=12))

    def test_attribute_threshold_changes_evidence_and_validation(self):
        rows = [record("sunset blush rug", 33, 20, 2)]
        result, calls = simulate(rows, dict(CUSTOM, attributeOrders=2), attribute="sunset blush")
        self.assertIn("sunset blush", [r[0] for r in calls["roots"][1]["rootData"]])
        self.assertIn("sunset blush", dict(result["plan"]["expand"]))
        with self.assertRaisesRegex(engine.ReviewError, "至少5单"):
            simulate(rows, CUSTOM, attribute="sunset")
        result, calls = simulate(rows, CUSTOM, attribute="sunset", partial=True)
        self.assertNotIn("sunset blush", [r[0] for r in calls["roots"][1]["rootData"]])
        self.assertEqual(result["plan"]["expand"], [])

    def test_currency_rounding_and_missing_rate(self):
        rows = [record("blue rug", 4, 14.67), record("red rug", 10, 16.01, 4)]
        for rate, floors in (("1.3334", (14.67, 16.01)), (None, (None, None))):
            campaign = dict(CAMPAIGN, currency="CAD", usd_to_local=rate)
            result, _ = simulate(rows, CUSTOM, campaign=campaign)
            preview = engine.rule_candidates(result["stats"], campaign, CUSTOM, "rug")
            for item in (preview, result["plan"]):
                self.assertEqual((item["minSpend"], item["minHarvestSpend"]), floors)
                self.assertEqual(bool(item["harvest"]), bool(rate))
                self.assertEqual(bool(item["exact"]), bool(rate))
            if not rate:
                self.assertIn("11 美元", result["plan"]["empty"]["精准否定"])
                self.assertIn("12 美元", result["plan"]["review"]["harvestReview"][0]["reason"])

    def test_inflight_mutation_and_simultaneous_default_job_are_isolated(self):
        barrier = threading.Barrier(2, timeout=5)
        rows = [record("blue rug", 1, 11), record("red rug", 10, 12, 4)]
        rules = dict(CUSTOM)
        def mutate():
            rules.update(engine.DEFAULT_RULES)
            barrier.wait()
        with ThreadPoolExecutor(2) as pool:
            custom = pool.submit(simulate, rows, rules, on_draft=mutate)
            default = pool.submit(simulate, rows, None, on_draft=barrier.wait)
            a, b = custom.result()[0]["plan"], default.result()[0]["plan"]
        self.assertEqual(a["rules"], CUSTOM)
        self.assertEqual(a["harvest"], ["red rug"])
        self.assertNotIn("rules", b)
        self.assertFalse(b["harvest"] or b["exact"])

    def test_statistics_and_invalid_config_do_not_call_cli(self):
        with patch.object(engine._shared["_judge"]._transport, "request") as cli:
            report = engine.analyze(CAMPAIGN, [], PERIOD, statistics_only=True, rules=CUSTOM)
            self.assertEqual(report["plan"]["rules"], CUSTOM)
            for bad in ({}, dict(CUSTOM, harvestSpend=0), dict(CUSTOM, attributeOrders=True)):
                with self.assertRaises(ValueError):
                    engine.analyze(CAMPAIGN, [], PERIOD, rules=bad)
            cli.assert_not_called()
            engine.request_rule_chat("测试需求", {"type": "object"})
            cli.assert_called_once_with("测试需求", {"type": "object"})
