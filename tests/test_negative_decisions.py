"""V10 negative decisions. Fake model responses only, no account calls."""
import unittest
from unittest.mock import Mock
import engine
from test_engine import CAMPAIGN, PERIOD, DRAFT, FINAL, choice, record, review_call


def verdict(term, status="selected", reason="按完整词的花费和点击复核。"):
    return dict(term=term, status=status, reason=reason)


class NegativeDecisions(unittest.TestCase):
    def test_one_verdict_per_eligible_normalized_query(self):
        result, prompts = review_call(
            record("blue rug", 14, 10), record("blue rugs", 5, 5),
            record("grey mat", 10, 16), record("beige rug", 55, 25),
            record("cream rug", 45, 14.99), record("great rug", 45, 20, 1),
            record("black rug", 20, 22, st_negative="活动精准否定"),
            record("black rug", 22, 20),
            final=dict(phrase=[choice("beige")], exactReview=[
                verdict("blue rug"), verdict("grey mat","excluded","点击证据不足。"),
                verdict("beige rug")]))
        plan = result["plan"]
        self.assertEqual(prompts[1]["exactEligible"], ["beige rug","blue rug","grey mat"])
        self.assertCountEqual(dict(plan["exact"]), ["blue rug"])
        audit = plan["review"]["exactReview"]
        self.assertEqual({i["term"]:i["status"] for i in audit},
                         {"blue rug":"selected","grey mat":"excluded","beige rug":"covered"})
        self.assertIn("beige",audit[-1]["reason"])
        self.assertTrue(all(item["reason"].strip() for item in audit))

    def test_bad_or_incomplete_decisions_are_rejected(self):
        q="blue rug"
        for answers in ([],[verdict(q)]*2,[verdict(q,"invalid")],
                        [verdict(q,reason="  ")],[verdict("other"),verdict(q)],
                        [verdict("red rug")],[verdict("blue rugs")]):
            with self.subTest(answers=answers), self.assertRaises(engine.ReviewError):
                review_call(record(q,30,20),record("red rug",55,14.99),
                            final=dict(exactReview=answers))

    def test_retry_fills_gap_without_leaking_prior_recommendations(self):
        reviewer=Mock(side_effect=[
            dict(roots=[]),DRAFT,dict(FINAL,phrase=[choice("blue")]),
            dict(FINAL,exactReview=[verdict("blue rug")]),
            dict(frequency=[],sources=[],summary="无")])
        p=engine.analyze(CAMPAIGN,[record("blue rug",29,22)],PERIOD,reviewer=reviewer)["plan"]
        self.assertIn("漏答精准否定",reviewer.call_args_list[3].args[0])
        self.assertEqual(p["phrase"],[])
        self.assertEqual(p["review"]["exactReview"][0]["status"],"selected")
        self.assertEqual(p["exact"][0][0],"blue rug")

    def test_no_coverage_preserves_evidence_and_does_not_block_exact(self):
        result,_=review_call(record("vintage-style rug",40,35),
                             final=dict(phrase=[choice("vintage")],exact=[choice("vintage-style rug")]))
        p,s=result["plan"],result["stats"]
        self.assertEqual(s["roots"]["vintage"]["clicks"],40)
        self.assertEqual(p["phrase"],[])
        self.assertEqual(s["phrase_impact"],{})
        self.assertEqual(p["review"]["skippedPhrases"],["vintage"])
        self.assertFalse(p["review"]["phraseBasis"]["vintage"]["selected"])
        self.assertTrue(any("预览覆盖为零" in n for n in p["notes"]))
        self.assertEqual(p["exact"][0][0],"vintage-style rug")
        self.assertEqual(s["negative_impact"]["coverage"],1)

    def test_alias_only_zero_no_shadowing(self):
        result,_=review_call(record("nonslip mat",63,52),
            final=dict(phrase=[choice("non slip")],exactReview=[verdict("nonslip mat","excluded")]))
        self.assertFalse(result["plan"]["phrase"])
        self.assertEqual(result["stats"]["negative_impact"]["coverage"],0)
        self.assertEqual(result["plan"]["review"]["exactReview"][0]["status"],"excluded")

    def test_spanning_punctuation_does_not_expand_contiguous_preview(self):
        r,_=review_call(record("vintage-style rug",30,15),record("vintage mat",10,3),
                        final=dict(phrase=[choice("vintage")],exact=[choice("vintage-style rug")]))
        self.assertEqual(r["stats"]["phrase_impact"]["vintage"]["clicks"],10)
        self.assertEqual(r["stats"]["roots"]["vintage"]["clicks"],40)
        self.assertEqual(r["plan"]["review"]["exactReview"][0]["status"],"selected")
        self.assertEqual(r["plan"]["review"]["skippedPhrases"],[])

    def test_no_candidates_empty_audit(self):
        for rows in ([],[record("red rug",3,3)],[record("x",5,8,st_negative="活动精准否定")]):
            self.assertEqual(review_call(*rows)[0]["plan"]["review"]["exactReview"],[])
