"""Offline checks for the pair-first, optional triple design protocol."""
import unittest
from unittest.mock import Mock

import engine
from test_engine import propose, record, review_call


def proposal(*orders, condition=""):
    return dict(suggestions=[dict(orders=list(orders), why="有独立的购买需求", condition=condition)],
                summary="按场景设计")


class TestCombinations(unittest.TestCase):
    def setUp(self):
        self.attrs = ["low pile", "washable", "bedroom", "cream"]
        self.rows = [record(a+" runner rug", 42, 22, 4) for a in self.attrs]
        self.final = dict(core="runner rug", combinationRoots=self.attrs)

    def test_no_design_without_core_or_two_sources(self):
        for core, attrs in [("", self.attrs), ("runner rug", self.attrs[:1])]:
            with self.subTest(core=core, attrs=attrs):
                fake = Mock(side_effect=AssertionError("未达到组合条件，不应发起设计"))
                result, _ = review_call(*self.rows, final=dict(core=core, combinationRoots=attrs),
                                        suggest=fake)
                fake.assert_not_called()
                self.assertEqual(result["plan"]["tests"], [])
                self.assertEqual(result["plan"]["review"]["orderCount"], 0)

    def test_pair_plan_and_complete_query_evidence_go_to_triple_stage(self):
        pair = proposal(["washable", "low pile"], condition="确认可机洗")
        skip = dict(suggestions=[], summary="没有额外的三属性需求")
        fake = Mock(side_effect=[pair, skip])
        result, _ = review_call(*self.rows, record("blue runner rug", 18, 11),
                                final=self.final, suggest=fake)
        first, second = [call.args[0] for call in fake.call_args_list]
        self.assertEqual((first["size"], second["size"]), (2, 3))
        self.assertNotIn("pairPlan", first)
        self.assertEqual(second["pairPlan"], pair)
        for request in (first, second):
            self.assertNotIn("families", request)
            self.assertNotIn("candidates", request)
            self.assertEqual([row[0] for row in request["source"]], self.attrs)
            self.assertEqual({row[0] for row in request["queries"]}, set(result["stats"]["terms"]))
        plan = result["plan"]
        self.assertEqual(plan["review"]["combinationMode"], "pairs-first")
        self.assertEqual(plan["review"]["pairSummary"], pair["summary"])
        self.assertEqual(plan["review"]["tripleSummary"], skip["summary"])
        self.assertEqual(plan["review"]["orderCount"], 1)
        self.assertEqual(plan["tests"], [[["washable", "low pile"], "条件补充",
                                          "有独立的购买需求 确认可机洗", "runner rug"]])
        self.assertEqual(plan["review"]["orderReview"][0]["term"], "washable low pile runner rug")

    def test_no_pair_does_not_forbid_an_independently_justified_triple(self):
        triple = ["bedroom", "washable", "low pile"]
        result, _ = review_call(*self.rows, final=self.final, suggest=propose(triple))
        review = result["plan"]["review"]
        self.assertEqual(review["orderCount"], 1)
        self.assertEqual(review["orderReview"][0]["attributes"], triple)
        self.assertEqual(result["plan"]["tests"][0][1], "第三批")

    def test_illegal_mixed_group_split_attribute_and_wrong_stage_are_rejected(self):
        bad_pairs = [proposal(["washable", "cream"], ["bedroom", "washable"]),
                     proposal(["pile", "washable"]), proposal(["cream", "runner rug"]),
                     proposal(["washable", "cream", "bedroom"])]
        for reply in bad_pairs:
            with self.subTest(reply=reply), self.assertRaises(engine.ReviewError):
                review_call(*self.rows, final=self.final, suggest=lambda _: reply)
        for bad in (["cream", "washable"], ["cream", "cream", "bedroom"],
                    ["cream", "washable", "unknown"]):
            with self.subTest(triple=bad), self.assertRaises(engine.ReviewError):
                review_call(*self.rows, final=self.final,
                            suggest=lambda data: proposal(["cream", "washable"])
                            if data["size"] == 2 else proposal(bad))

    def test_invalid_triple_retry_does_not_repeat_pair_or_keep_invalid_rows(self):
        pair = proposal(["washable", "bedroom"])
        invalid = proposal(["washable", "low pile", "cream"], ["cream", "washable", "bedroom"])
        corrected = proposal(["low pile", "cream", "bedroom"])
        fake = Mock(side_effect=[pair, invalid, corrected])
        result, _ = review_call(*self.rows, final=self.final, suggest=fake)
        self.assertEqual([call.args[0]["size"] for call in fake.call_args_list], [2, 3, 3])
        self.assertEqual(fake.call_args.args[0]["pairPlan"], pair)
        self.assertEqual([t[0] for t in result["plan"]["tests"]],
                         [["washable", "bedroom"], ["low pile", "cream", "bedroom"]])

    def test_existing_query_blocked_order_duplicate_and_reverse_are_distinct(self):
        result, _ = review_call(
            record("navy rug", 36, 19, 4), record("round rug", 40, 25, 5),
            record("washable rug", 50, 29, 5), record("round washable rugs", 2, 1),
            record("navy round mat", 12, 5, st_negatives=[
                dict(keyword_text="navy round", ng_level="campaign", match_type="negativePhrase")]),
            final=dict(core="rug", combinationRoots=["navy", "round", "washable"]),
            suggest=propose(["navy", "round"], ["round", "navy"], ["round", "washable"],
                            ["washable", "round"], ["washable", "round"]))
        ledger = result["plan"]["review"]["orderReview"]
        self.assertEqual([x["status"] for x in ledger],
                         ["excluded", "selected", "existing", "selected", "duplicate"])
        self.assertIn("已有词组否定", ledger[0]["reason"])
        self.assertEqual([t[0] for t in result["plan"]["tests"]],
                         [["round", "navy"], ["washable", "round"]])

    def test_two_attributes_do_not_duplicate_single_multiword_expansion(self):
        result, _ = review_call(
            record("light taupe mat", 45, 26, 5), record("light rug", 52, 27, 4),
            record("taupe rug", 24, 16, 4),
            final=dict(core="rug", combinationRoots=["light", "taupe", "light taupe"]),
            suggest=propose(["light", "taupe"]))
        self.assertIn("light taupe", dict(result["plan"]["expand"]))
        self.assertEqual(result["plan"]["tests"], [])
        self.assertEqual(result["plan"]["review"]["orderReview"][0]["status"], "duplicate")
