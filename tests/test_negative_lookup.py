"""Synthetic report rows and fake negative list pages. No live service."""
from unittest import TestCase
from unittest.mock import patch
import catalog
from test_engine import review_call, record


class NegativeLookup(TestCase):
    def setUp(self):
        self.campaign=dict(profile_id="11",campaign_id="42",type="sp")
        self.entries=[
            dict(negative_id="20",match_type="词组否定",ng_level="ad_group"),
            dict(negative_id="25",match_type="词组否定",ng_level="campaign"),
            dict(negative_id="27",match_type="精准否定",ng_level="ad_group")]
        self.row=record("navy blue rug",12,9,group=101,st_negatives=self.entries)
        self.one=dict(keyword_id=20,keyword_text="blue",campaign_id=42,profile_id=11,
                      ad_group_id=101,negative_level="ad_group",match_type="negativePhrase")
        self.two=dict(self.one,keyword_id=25,keyword_text="navy",negative_level="campaign",ad_group_id=0)

    @patch("negatives._pages")
    def test_only_resolve_missing_phrases_in_these_rows(self,pages):
        pages.return_value=[dict(self.one,keyword_id=23,keyword_text="rug"),self.one,self.two]
        catalog._resolve_multi_phrases(self.campaign,[self.row])
        pages.assert_called_once_with("ad_sp_negative_keyword_profile_list","keyword_id",
                                      profile_id="11",match_type="negativePhrase")
        report,_=review_call(self.row,record("blue mat",10,2,group=202))
        self.assertEqual(report["stats"]["negatives"]["phrase"],["navy"])
        self.assertEqual([x["negative_id"] for x in report["rows"][0]["negative_entries"]],["20","25","27"])
        self.assertEqual([x["term"] for x in report["rows"][0]["negative_entries"]],["blue","navy","navy blue rug"])
        self.assertEqual(report["stats"]["counts"]["negative_phrase"],1)

    @patch("negatives._pages")
    def test_sb_keeps_group(self,pages):
        self.entries.pop(1)
        pages.return_value=[self.one]
        catalog._resolve_multi_phrases(dict(self.campaign,type="sb"),[self.row])
        pages.assert_called_once_with("ad_sb_negative_keyword_profile_list","keyword_id",accurate="1",
            profile_id="11",campaign_id=["42"],ad_group_id=["101"],match_type="negativePhrase")
        self.assertEqual(self.entries[0]["keyword_text"],"blue")

    @patch("negatives._pages")
    def test_no_lookups_for_single_or_complete_rows(self,pages):
        catalog._resolve_multi_phrases(self.campaign,[record("b",1,1,st_negatives=[self.one]),
            record("a",1,1,st_negatives=[self.entries[0]]),record("c",1,1,st_negatives=[self.one,self.two])])
        pages.assert_not_called()

    @patch("negatives._pages")
    def test_no_guessing_or_cross_account_terms(self,pages):
        for change in [dict(profile_id=99),dict(campaign_id=555),dict(ad_group_id=109),
                       dict(match_type="negativeExact"),dict(negative_level="campaign"),dict(keyword_text="")]:
            pages.return_value=[dict(self.one,**change)]
            with self.subTest(change=change),self.assertRaises(catalog.NegativeEvidenceError):
                catalog._resolve_multi_phrases(self.campaign,[self.row])
            self.assertNotIn("keyword_text",self.entries[0])
    @patch("negatives._pages",side_effect=RuntimeError("simulated failure"))
    def test_failure_is_visible(self,pages):
        with self.assertRaisesRegex(catalog.NegativeEvidenceError,"读取权限"):
            catalog._resolve_multi_phrases(self.campaign,[self.row])
