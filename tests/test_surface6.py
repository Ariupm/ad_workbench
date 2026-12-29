"""Root evidence must not broaden exact keywords or negative execution."""
import unittest
from unittest.mock import patch

import engine


scope = engine.analyze.__globals__
normalize = scope['normalize']
row = scope['_row']
aggregate = scope['_aggregate']


def rec(term, clicks=1, orders=0, **rest):
    return row({},dict(query=term, clicks=clicks, spend=clicks, orders=orders,
                       impressions=clicks*10, sales=orders*20, **rest))


class TestSurface6(unittest.TestCase):
    def test_boundary_and_inflection(self):
        examples = ['kitchen. rugs', 'kitchen-rugs-washable', 'muted vintage-style runner',
                    'room–rooms rug', '5.5 x 7.5 rugs', '0.25 pile', 'b0abcd1234']
        data, labels, support, _ = aggregate([rec(q) for q in examples], {}, {'rooms':'room'})
        roots = data['roots']
        for q,n in [('kitchen',2), ('kitchen rug',2), ('washable',1), ('vintage',1),
                    ('room',1), ('5.5x7.5',1), ('0.25',1)]:
            self.assertEqual(roots[q]['clicks'],n,q)
            self.assertEqual(roots[q]['coverage'],n,q)
            self.assertEqual(len(support[q]),n,q)
        self.assertEqual(labels['room'],'场景')
        self.assertEqual(labels['5.5x7.5'],'尺寸')
        self.assertNotIn('b0abcd1234', roots)
        self.assertNotIn('25',roots)
        self.assertNotIn('kitchen rug',data['terms'])

    def test_combined_non_slip_with_overlap(self):
        rows=[rec('non slip rug',1),rec('non-slip rugs',2),
              rec('nonslip rug',3,1),rec('nonslip non slip rug',4),
              rec('nonslip',9,st_negative='exact')]
        data,_,support,_=aggregate(rows,{})
        first,second=data['roots']['non slip'],data['roots']['nonslip']
        self.assertEqual((first['clicks'],first['coverage'],first['orders']),(10,3,1))
        self.assertEqual((second['clicks'],second['coverage']),(7,2))
        self.assertEqual(data['terms']['non slip rug']['clicks'],3)
        self.assertEqual(data['terms']['nonslip rug']['clicks'],3)
        self.assertIn('nonslip rug',support['non slip'])
        self.assertFalse(scope['_hit']('nonslip rug','non slip'))
        self.assertFalse(first['blocked'])

    def test_categories_and_real_negative_scope(self):
        def fake_review(stats,plan,*args):
            plan.update(phrase=[['non slip','test']],review={})
        rows=[rec('nonslip runner',12),rec('non slip rug',8),
              rec('cream zebra rug',2),rec('unknownterm room 2.5x7 rugs')]
        with patch.object(scope['_judge'],'review',fake_review), patch.dict(scope, lexical_evidence=lambda *args:({},{},[])):
            got=engine.analyze({'name':'scope','currency':'USD'},rows,'test')
        self.assertEqual(got['stats']['roots']['non slip']['clicks'],20)
        self.assertEqual(got['stats']['negative_impact']['clicks'],8)
        self.assertIn('cream zebra',got['stats']['roots'])
        self.assertNotIn('cream zebra',got['plan']['categories'])
        self.assertNotIn('unknownterm',got['plan']['categories'])
        self.assertIn('room',got['plan']['categories'])
        self.assertIn('2.5x7',got['plan']['categories'])
