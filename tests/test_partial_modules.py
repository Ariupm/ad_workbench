"""Offline module isolation. Requests are synthetic and never leave this process."""
import json
from pathlib import Path
import runpy
import unittest

judge = runpy.run_path(str(Path(__file__).resolve().parents[1] / "analysis" / "judgement.py"))
explore, harvest, ReviewError = judge["_explore"], judge["_harvest"], judge["ReviewError"]


def metrics(**changes):
    return dict(dict(clicks=30, orders=3, spend=24, sales=100, cpa=8, acos=.24, cvr=.1, coverage=3),
                **changes)


def decision(term, status="selected", reason="成交成本合理"):
    return dict(term=term, status=status, reason=reason)


def group(*orders, why="场景和功能互补"):
    return dict(orders=list(orders), why=why, condition="")


class TestPartialModules(unittest.TestCase):
    def setUp(self):
        self.stats = dict(terms={}, total=metrics(), roots={}, negatives=dict(exact=[], phrase=[]))
        self.plan = dict(review=dict(rounds=0), notes=[], core="rug", categories={}, incomplete=[],
                         currency="USD", period="2026", minHarvestSpend=20, exact=[], phrase=[])
        self.calls = []
        self.responses = {}
        self.ask = explore.reader(self.request, judge["_check"], ReviewError, partial=True)

    def roots(self, *words):
        self.stats["roots"] = {q: metrics() for q in words}
        self.plan["categories"] = dict.fromkeys(words, "本地分类")
        self.responses["frequency"] = dict(
            frequency=[dict(category=" ", terms=list(words))], summary="本次属性",
            sources=[dict(term=q, reason="需求稳定", tier="主推") for q in words])

    def request(self, prompt, schema):
        payload = json.loads(prompt.split("\nDATA_JSON\n")[-1])
        key = payload.get("size", next(iter(schema["properties"])))
        self.calls.append(key)
        reply = self.responses[key]
        if isinstance(reply, Exception):
            raise reply
        return reply(payload) if callable(reply) else reply

    def apply(self):
        explore.apply(self.stats, self.plan, set(self.stats["terms"]), [], self.ask, lambda _: None,
                      harvest.review_harvest, harvest._conflicts)
        self.assertNotRegex(json.dumps(self.plan, ensure_ascii=False), "unreviewed|未复核|未完成|漏答")
        return self.plan["review"]

    def test_missing_core_uses_actual_product_for_both_modules(self):
        self.roots("blue","washable")
        self.plan.update(core="",coreReason="缺少单个核心",rootLabels={"entry mat":"核心产品词","mat":"品类"})
        self.stats["roots"].update({"entry mat":metrics(coverage=9),"mat":metrics(coverage=11)})
        self.responses["product"]=lambda data:dict(
            product=next(k for k,v in data["candidates"].items() if v[0]=="entry mat"),reason="用途明确。")
        self.responses["decisions"]=dict(decisions=[decision("blue entry mat"),decision("washable entry mat")])
        self.responses[2]=dict(suggestions=[group(["blue","washable"])],summary="两种属性")
        review=self.apply()
        self.assertEqual(self.calls.count("product"),1)
        self.assertEqual(self.plan["core"],"entry mat")
        self.assertIn("9 个完整词",self.plan["coreReason"])
        self.assertEqual(set(review["coreExpressions"]),{"entry mat"})
        self.assertEqual(len(self.plan["expand"]),2)
        self.assertEqual(self.plan["tests"][0][3],"entry mat")
        self.assertNotIn("核心词未确定",str(self.plan["notes"]))

    def test_unavailable_core_never_invents_a_product_or_loses_harvest(self):
        self.roots("blue","washable")
        self.plan.update(core="",rootLabels={"entry mat":"核心产品词"})
        self.stats["roots"]["entry mat"]=metrics()
        self.stats["terms"]["entry mat"]=metrics()
        self.responses["product"]=ReviewError("service unavailable")
        self.responses["harvestReview"]=dict(harvestReview=[decision("entry mat")])
        self.apply()
        self.assertEqual(self.plan["core"],"")
        self.assertEqual(self.plan["harvest"],["entry mat"])
        self.assertEqual(self.plan["expand"],[])
        self.assertEqual(self.plan["tests"],[])
        self.assertIn("共用产品词",self.plan["empty"]["人造组合测试"])

    def test_failed_focus_keeps_local_categories_and_independent_harvest_decisions(self):
        self.roots("blue", "soft")
        self.responses["frequency"] = ReviewError("不可用")
        self.stats["terms"] = {q: metrics() for q in ["blue rug", "soft rug", "large rug", "red rug"]}
        self.stats["terms"]["small rug"] = metrics(clicks=20)
        self.stats["negatives"]["exact"] = ["blue rug"]
        self.responses["harvestReview"] = dict(harvestReview=[
            None, decision("  BLUE   rug "), decision("soft rug"), decision("soft rug", "excluded"),
            decision("large rug", reason=" "), decision("small rug"), decision([])])
        review = self.apply()
        self.assertCountEqual(self.calls, ["frequency", "harvestReview"])
        self.assertEqual(self.plan["categories"], {"blue": "本地分类", "soft": "本地分类"})
        self.assertEqual(self.plan["harvest"], ["blue rug","large rug"])
        self.assertIn("已有精准否定", review["conflicts"]["blue rug"][0])
        self.assertEqual({x["term"]: x["status"] for x in review["harvestReview"]},
                         {"blue rug": "selected","large rug":"selected", "small rug": "observe"})
        self.assertTrue({"优质词收割", "词根词频"} <= set(self.plan["incomplete"]))
        self.assertFalse(self.plan["expand"] or self.plan["tests"])

    def test_failed_middle_batch_keeps_both_neighbours(self):
        self.stats["terms"] = {f"rug {i:03d}": metrics() for i in range(161)}

        def respond(payload):
            if payload["harvestEligible"][0] == "rug 080":
                raise ReviewError("中间批次未完成")
            return dict(harvestReview=[decision(q) for q in payload["harvestEligible"]])

        self.responses["harvestReview"] = respond
        review = self.apply()
        self.assertEqual(self.calls, ["harvestReview"] * 3)
        self.assertEqual(self.plan["harvest"], list(self.stats["terms"])[:80] + ["rug 160"])
        self.assertEqual([x["term"] for x in review["harvestReview"]], self.plan["harvest"])

    def test_invalid_items_and_failed_triple_keep_verified_singles_and_pairs(self):
        self.roots("blue", "round", "soft", "red", "small", "cream")
        self.plan["phrase"] = [["red", "低效"]]
        self.stats["roots"]["small"]["orders"] = 2
        self.stats["negatives"]["exact"] = ["round blue rug"]
        focus = self.responses["frequency"]
        focus["frequency"].extend([None, dict(category="未知", terms=[[], "no such root"])])
        focus["sources"].extend([None, dict(term="invented", reason="来源不明", tier="主推")])
        focus["sources"][5]["reason"] = ""
        self.responses["decisions"] = dict(decisions=[
            None, decision("blue rug"), decision("soft rug", reason=[]), decision("blue rug", "excluded"),
            decision(" ROUND   rug "), decision("other rug")])
        self.responses[2] = dict(summary="", suggestions=[
            None, group(["foo", "soft"], ["blue", "round"], ["round", "blue"], ["round", "soft"], [[], {}]),
            group(["soft", "round"], why=" ")])
        self.responses[3] = ReviewError("三属性未完成")
        review = self.apply()
        self.assertEqual(self.calls, ["frequency", "decisions", 2, 3])
        self.assertEqual(review["combinationRoots"], ["blue", "round", "soft"])
        self.assertEqual([x[0] for x in self.plan["expand"]], ["round"])
        self.assertEqual([x[0] for x in self.plan["tests"]], [["blue", "round"]])
        self.assertEqual([r["status"] for r in review["orderReview"]], ["selected", "excluded"])
        self.assertIn("人造组合测试", self.plan["incomplete"])

    def test_failed_single_keeps_unrelated_design_but_does_not_reissue_same_target(self):
        self.roots("soft", "blue", "soft blue")
        self.responses["decisions"] = ReviewError("单属性未完成")
        self.responses[2] = dict(suggestions=[group(["soft", "blue"], ["blue", "soft"])], summary="方向")
        self.responses[3] = dict(suggestions=[], summary="无需补充")
        review = self.apply()
        self.assertEqual(review["expansionReview"], [])
        self.assertEqual(review["orderCount"], 1)
        self.assertEqual(review["families"][0]["attributes"], ["blue", "soft"])
        self.assertEqual(self.calls, ["frequency", "decisions", 2, 3])
        self.assertEqual(self.plan["expand"], [])
        self.assertEqual([x[0] for x in self.plan["tests"]], [["blue", "soft"]])

    def test_failed_pairs_leave_independent_targets_only(self):
        self.roots("blue", "soft", "round")
        self.stats["terms"]["blue rug"] = metrics()
        self.responses["harvestReview"] = ReviewError("收割未完成")

        def singles(data):
            self.assertEqual([c["term"] for c in data["candidates"]], ["soft rug", "round rug"])
            return dict(decisions=[decision("soft rug")])

        self.responses["decisions"] = singles
        self.responses[2] = ReviewError("双属性未完成")
        review = self.apply()
        self.assertEqual(review["harvestReview"], [])
        self.assertEqual([x["term"] for x in review["expansionReview"]], ["soft rug"])
        self.assertCountEqual(self.calls, ["frequency", "harvestReview", "decisions", 2])
        self.assertEqual([x[0] for x in self.plan["expand"]], ["soft"])
        self.assertEqual(self.plan["tests"], [])

    def test_programming_errors_surface_and_strict_mode_still_checks_replies(self):
        self.responses["decisions"] = RuntimeError("bug")
        with self.assertRaisesRegex(RuntimeError, "bug"):
            self.ask("task", {}, explore.SINGLES, lambda x: x)
        self.calls.clear()
        self.responses["decisions"] = {"decisions": "invalid"}
        strict = explore.reader(self.request, judge["_check"], ReviewError)
        with self.assertRaises(ReviewError):
            strict("task", {}, explore.SINGLES, lambda x: x)
        self.assertEqual(self.calls, ["decisions"] * 3)
