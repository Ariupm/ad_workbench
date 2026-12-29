"""Offline regression checks for rows with several existing negatives."""
import unittest

from test_engine import record, review_call


def phrase(text, level="campaign", **extra):
    return dict(keyword_text=text, match_type="negativePhrase", ng_level=level, **extra)


class MultiNegatives(unittest.TestCase):
    def test_two_campaign_phrases_block_both_without_counting_row_twice(self):
        report, requests = review_call(
            record("blue cheap rug", 7, 3, 1, st_negative="活动精准否定",
                   st_negatives=[phrase("blue"), phrase("cheap")]),
            record("cheap mat", 44, 37), record("blue runner", 25, 22),
            record("green rug", 30, 20))
        stats = report["stats"]
        self.assertEqual(stats["negatives"], {"phrase": ["blue", "cheap"], "exact": []})
        self.assertEqual(requests[0]["exactEligible"], ["green rug"])
        self.assertEqual((stats["raw_total"]["spend"], stats["total"]["spend"]), (82, 79))
        counts = stats["counts"]
        self.assertEqual((counts["raw"], counts["active"], counts["negative_phrase"],
                          counts["negative_exact"]), (4, 3, 1, 0))
        self.assertTrue(stats["terms"]["cheap mat"]["blocked"])
        self.assertTrue(stats["terms"]["blue runner"]["blocked"])

    def test_mixed_scope_and_kind_are_independent(self):
        report, requests = review_call(
            record("red rugs", 8, 6, group=1, st_negative="活动词组否定",
                   st_negatives=[phrase("red", "ad_group"),
                                 dict(negative_keyword="red rugs", match_type="精准否定",
                                      negative_level="活动")]),
            record("red rug", 44, 33, group=2),
            record("red rug large", 25, 18, group=2))
        row = report["rows"][0]
        self.assertEqual((row["negative"], row["negative_term"], row["negative_scope"]),
                         ("phrase", "red", "ad_group"))
        self.assertEqual([(e["kind"], e["scope"], e["term"], e["group_id"])
                          for e in row["negative_entries"]],
                         [("phrase", "ad_group", "red", "1"), ("exact", "campaign", "red rug", "")])
        self.assertEqual(report["stats"]["negatives"], {"phrase": [], "exact": ["red rug"]})
        self.assertEqual(requests[0]["exactEligible"], ["red rug large"])
        self.assertTrue(any("广告组" in n and "活动" in n and "排除" in n for n in report["plan"]["notes"]))

    def test_group_rules_must_cover_every_group_for_each_term(self):
        report, _ = review_call(
            record("blue bedrooms", 3, 3, group=1,
                   st_negatives=[phrase("blue", "ad_group"), phrase("bedrooms", "ad_group")]),
            record("bedroom mat", 2, 3, group=2, st_negatives=phrase("bedroom", "ad_group")),
            record("blue rug", 28, 23, group=2))
        self.assertEqual(report["stats"]["negatives"]["phrase"], ["bedroom"])
        self.assertFalse(report["stats"]["terms"]["blue rug"]["blocked"])

    def test_declared_group_id_is_not_borrowed_from_parent_row(self):
        report, _ = review_call(
            record("blue rug", 1, 1, group=1,
                   st_negatives=[phrase("blue", "ad_group", ad_group_id=2)]),
            record("blue mat", 30, 21, group=1))
        self.assertEqual(report["rows"][0]["negative_entries"][0]["group_id"], "2")
        self.assertFalse(report["stats"]["terms"]["blue mat"]["blocked"])

    def test_local_inflections_apply_even_to_secondary_entries(self):
        report, requests = review_call(
            record("premium bubbles rugs", 5, 3,
                   st_negatives=[phrase("premium"), phrase("Bubbles"), phrase("BUBBLES")]),
            record("bubble mat", 25, 21), forms={"bubbles": "bubble"})
        self.assertEqual(report["stats"]["negatives"]["phrase"], ["bubble", "premium"])
        self.assertEqual(requests[0]["exactEligible"], [])
        self.assertEqual([entry["raw_term"] for entry in report["rows"][0]["negative_entries"]],
                         ["premium", "Bubbles", "BUBBLES"])

    def test_valid_entry_cannot_disguise_unknown_match_type(self):
        with self.assertRaisesRegex(ValueError, "匹配方式"):
            review_call(record("red rug", 2, 1, st_negative="活动词组否定",
                               st_negatives=[phrase("red"), dict(keyword_text="rug", match_type="unknown")]))

    def test_legacy_summary_is_used_only_without_detail_and_can_round_trip(self):
        report, _ = review_call(record("5 by 7 rugs", 7, 6, st_negative="活动精准否定"),
                                record("rug 5x7", 33, 17))
        self.assertEqual(report["stats"]["negatives"], {"phrase": [], "exact": ["5x7 rug"]})
        again, _ = review_call(*report["rows"])
        self.assertEqual(again["stats"]["negatives"], report["stats"]["negatives"])
        self.assertEqual(again["rows"][0]["negative_entries"], report["rows"][0]["negative_entries"])

    def test_detail_group_id_beats_broader_summary(self):
        report, _ = review_call(
            record("blue rug", 1, 1, group=1, st_negative="活动词组否定",
                   st_negatives=[dict(keyword_text="blue", match_type="negativePhrase", ad_group_id=1)]),
            record("blue mat", 30, 21, group=2))
        self.assertEqual(report["rows"][0]["negative_scope"], "ad_group")
        self.assertFalse(report["stats"]["terms"]["blue mat"]["blocked"])

    def test_missing_phrase_or_unknown_level_is_not_guessed(self):
        for entry, error in ((phrase("blue", "unknown"), "层级"), (phrase(""), "实际否定词组")):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, error):
                review_call(record("red blue mat", 2, 1, st_negative="活动词组否定",
                                   st_negatives=[phrase("red"), entry]))

    def test_single_scope_without_ids_keeps_legacy_exclusions(self):
        rows=[dict(term="blue cheap rug",clicks=1,spend=1,orders=0,
                   st_negatives=[phrase("blue","ad_group"),phrase("cheap","ad_group")]),
              dict(term="cheap mat",clicks=30,spend=30,orders=0)]
        result,prompts=review_call(*rows)
        self.assertEqual(result["stats"]["negatives"]["phrase"],["blue","cheap"])
        self.assertEqual(prompts[0]["exactEligible"],[])
