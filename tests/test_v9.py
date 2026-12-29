"""V9 checks. No live account calls."""
import unittest
from unittest.mock import patch
from test_engine import record,review_call,choice,propose
import engine, negatives
from test_negatives import CAMPAIGN

class V9Cases(unittest.TestCase):
    def test_scope(self):
        r,_=review_call(record("blue",1,1,st_negative="活动精准否定"),
            record("blue mat",80,70),record("blue",5,4),final=dict(phrase=[choice("blue")]))
        self.assertTrue(r['stats']['terms']['blue']['blocked'])
        self.assertFalse(r['stats']['roots']['blue']['blocked'])
        self.assertEqual(r['stats']['phrase_impact']['blue']['clicks'],85)
        self.assertIn('blue',dict(r['plan']['phrase']))

    def test_excluded_existing_phrase(self):
        with self.assertRaises(engine.ReviewError):
            review_call(record("blue",1,1,st_negative="活动词组否定"),
                        record("blue rug",20,21),final=dict(phrase=[choice("blue rug")]))

    def test_matching_preview(self):
        r,_=review_call(record("vintage-style rug",2,1.5),record("vintage runner",20,19),
                       final=dict(phrase=[choice("vintage")]))
        self.assertEqual(r['stats']['phrase_impact']['vintage']['clicks'],20)
        self.assertEqual(r['stats']['roots']['vintage']['clicks'],22)
        self.assertIn("少覆盖",r['plan']['phrase'][0][1])

    def test_missing_family_reason_fails(self):
        for answer in (dict(suggestions=[],summary=' '),
                       dict(suggestions=[dict(orders=[['red','blue']],why='',condition='')],summary='搭配'),
                       dict(suggestions=[dict(orders=[],why='自然',condition='')],summary='搭配')):
            with self.subTest(answer=answer), self.assertRaises(engine.ReviewError):
                review_call(record("blue rug",30,18,3),record("red rug",31,18,4),
                    final=dict(core='rug',combinationRoots=['red','blue']),suggest=lambda _:answer)

    def test_two_supplements_allow_both_orders(self):
        r,_=review_call(record("low pile rug",30,18,3),record("red rug",31,18,4),
                    final=dict(core='rug',combinationRoots=['red','low pile']),
                    tiers={'red':'补充','low pile':'补充'},
                    suggest=propose(['red','low pile'],['low pile','red']))
        self.assertEqual([x[1] for x in r['plan']['tests']],['第二批','第二批'])

    def test_write_preflight_only_same_exact_can_pass_phrase(self):
        with patch.object(negatives,'_build',return_value='payload'),patch.object(negatives,'_identity'),patch.object(negatives,'_schema'),patch.object(negatives,'_existing') as existing:
            existing.return_value=[(True,dict(match_type='negativeExact'))]
            self.assertEqual(negatives._preflight(CAMPAIGN,'blue','phrase'),'payload')
            for kind,t in [('exact','negativeExact'),('phrase','negativePhrase'),('phrase','unknown')]:
                existing.return_value=[(True,dict(match_type=t))]
                with self.assertRaises(negatives.Blocked):negatives._preflight(CAMPAIGN,'blue',kind)

    def test_clean_across_families(self):
        result,_=review_call(record('blue rug',31,10,4),record('grey rug',30,12,5),
            final=dict(core='rug',combinationRoots=['blue','grey']),
            suggest=lambda _:dict(suggestions=[],summary='两色不适用于同一款'))
        self.assertEqual(result['plan']['tests'],[])
        self.assertEqual(result['plan']['review']['orderReview'],[])
        self.assertEqual(result['plan']['review']['pairSummary'],'两色不适用于同一款')
