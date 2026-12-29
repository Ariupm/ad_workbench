"""Operator rules and no silent truncation across V8 modules."""
import unittest
from test_engine import record, review_call, expand, choice, propose


class TestV8(unittest.TestCase):
    def test_root_is_not_automatically_a_target(self):
        r,_=review_call(record("snow drift mat",1,.25),record("pad & 4",1,.9),
                      phrases=[dict(category="花型",terms=["snow drift"])])
        p=r['plan']
        self.assertIn("snow drift",p["categories"])
        self.assertNotIn("&",p["categories"])
        self.assertIn("&",r["stats"]["roots"])
        self.assertIn("drift",r["stats"]["roots"])
        self.assertEqual(p['tests'],[])

    def test_no_automatic_products_of_single_attributes(self):
        r,_=review_call(record('soft rug',25,20,3),record('navy rug',25,20,3),
                         final=dict(core='rug',expand=[expand('soft'),expand('navy')]),
                         suggest=lambda data:dict(suggestions=[],summary='暂不搭配'))
        self.assertEqual(r['plan']['review']['families'],[])
        self.assertEqual(r['plan']['review']['orderReview'],[])
        self.assertEqual(r['plan']['review']['pairSummary'],'暂不搭配')
        self.assertFalse(r['plan']['tests'])
        self.assertTrue({"soft","navy","rug"}.issubset(r["plan"]["categories"]))

    def test_common_attributes_share_core_no_invented_orders(self):
        rows=[record(term+' rug',7,15,3) for term in ['low pile','navy','washable','soft']]
        def suggestions(payload):
            self.assertNotIn('candidates',payload)
            self.assertEqual(payload['core'],'rug')
            if payload['size']==2:
                return dict(suggestions=[dict(orders=[['low pile','washable'],['washable','low pile']],
                                          why='低绒水洗',condition='')],summary='两属性')
            return dict(suggestions=[dict(orders=[['navy','low pile','washable']],
                                          why='深色适用',condition='')],summary='三属性')
        attrs=['low pile','navy','washable']
        r,_=review_call(*rows,record('runner rug',11,10,3),suggest=suggestions,
                    final=dict(core='rug',expand=[expand('soft')],combinationRoots=attrs))
        p=r['plan']
        self.assertEqual(set(p['review']['combinationRoots']),set(dict(p['expand'])))
        self.assertEqual(len(p['review']['families']),2)
        self.assertEqual(len(p['tests']),3)
        self.assertEqual({t[3] for t in p['tests']},{'rug'})
        self.assertEqual([t[1] for t in p['tests']],['第一批','第一批','第三批'])
        self.assertTrue(all('soft' not in t[0] for t in p['tests']))
        self.assertIn(['low pile','washable'],[t[0] for t in p['tests']])
        self.assertIn(['washable','low pile'],[t[0] for t in p['tests']])

    def test_full_term_metrics_only_no_negative_preselection(self):
        r,_=review_call(record('kitchen rug',47,34.33,4),
            record('kitchen rugs',77,55.83,5,st_negative='广告组精准否定'),
            record('large kitchen rug',14,8,2),final=dict(harvest=[choice('kitchen rug')]))
        ledger={x['term']:x for x in r['plan']['review']['harvestReview']}
        self.assertEqual(ledger['kitchen rug']['status'],'selected')
        self.assertEqual(ledger['large kitchen rug']['status'],'observe')
        self.assertEqual(r['stats']['terms']['kitchen rug']['orders'],4)
        self.assertEqual(r['stats']['roots']['kitchen rug']['orders'],6)
        self.assertEqual(r['plan']['harvest'],['kitchen rug'])
        self.assertTrue(ledger['kitchen rug']['conflicts'])

    def test_negative_attribute_removed_from_shared_sources(self):
        r,_=review_call(record('red rug',7,2,3),record('cream rug',7,2,3),
                    final=dict(core='rug',phrase=[choice('red')],combinationRoots=['red','cream']))
        self.assertFalse(r['plan']['tests'])
        self.assertEqual(r['plan']['review']['combinationRoots'],['cream'])
        self.assertEqual(list(dict(r['plan']['expand'])),['cream'])

    def test_unclassified_negative_does_not_force_frequency_listing(self):
        r,_=review_call(record('odd adjacent mat',22,26), final=dict(phrase=[choice('odd adjacent')]))
        self.assertNotIn('odd adjacent',r['plan']['categories'])
        self.assertIn('odd adjacent',r['stats']['roots'])

    def test_single_expansion_conflict_never_rejects_whole_review(self):
        r,_=review_call(record('kitchen rug',47,34.33,4),
            record('kitchen rugs',12,8,5,st_negative='活动精准否定'),
            final=dict(core='rug',expand=[expand('kitchen')],harvest=[choice('kitchen rug')]))
        p=r['plan']
        self.assertEqual(p['harvest'],['kitchen rug'])
        self.assertFalse(p['expand'])
        self.assertIn('已有精准否定',p['review']['expansionReview'][0]['reason'])

    def test_all_metrics_kept_even_if_label_not_selected(self):
        r,_=review_call(record('green rug',120,90),record('navy rug',5,2,3),focus=['green'])
        self.assertEqual(set(r['plan']['categories']),{'green'})
        self.assertEqual(r['stats']['roots']['green']['orders'],0)
        self.assertEqual(r['stats']['roots']['navy']['orders'],3)
        self.assertIn('navy',r['plan']['review']['detailCategories'])
        self.assertEqual(r['plan']['tests'],[])

    def test_one_proposal_duplicate_expansion_and_seen_excluded(self):
        suggestions=propose(['low','pile'],['pile','low'],['blue','low'],['blue','low'])
        r,_=review_call(record('low pile rug',23,11,4),record('pile low rugs',7,3,1),record('blue rug',25,21,3),
            suggest=suggestions,final=dict(core='rug',expand=[expand('low pile')],combinationRoots=['low','pile','blue']))
        self.assertEqual([t[0] for t in r['plan']['tests']],[['blue','low']])
        ledger=r['plan']['review']['orderReview']
        self.assertEqual(len(ledger),4)
        self.assertEqual(sum(x['status']=='duplicate' for x in ledger),1)
        self.assertEqual(sum(x['status']=='existing' for x in ledger),2)
        self.assertEqual(sum(x['status']=='selected' for x in ledger),1)

    def test_no_generated_permutations_when_no_evidence(self):
        result,_=review_call(record('blue rug',40,30,5),record('cream rug',30,20,4),
            suggest=lambda _:dict(suggestions=[],summary='两种颜色不宜组合'),
            final=dict(core='rug',combinationRoots=['cream','blue']))
        self.assertFalse(result['plan']['tests'])
        self.assertEqual(result['plan']['review']['orderCount'],0)
        self.assertEqual(result['plan']['review']['pairSummary'],'两种颜色不宜组合')

    def test_all_sources_and_only_explicit_orders_survive(self):
        attrs=['ivory','washable','round','black','soft','grey','green','cotton','wool']
        parts=[[a,'washable'] for a in attrs if a!='washable']+[['round','green','wool']]
        r,requests=review_call(*[record(a+' rug',7,14,3) for a in attrs],suggest=propose(*parts),
                            final=dict(core='rug',combinationRoots=attrs))
        p=r['plan']
        self.assertEqual(len(p['review']['families']),len(parts))
        self.assertEqual([x[0] for x in p['tests']],parts)
        self.assertEqual([x['size'] for x in requests[2:]],[2,3])
        self.assertEqual(len(requests[-1]['source']),9)
        self.assertNotIn('candidates',requests[-1])

    def test_generated_target_hits_phrase_only_in_one_direction(self):
        r,_=review_call(record('kitchen runner rug',60,43.05,2),record('kitchen mat',50,20,6),
            record('washable rug',27,20,5),final=dict(core='runner rug',phrase=[choice('kitchen runner rug')],
            combinationRoots=['washable','kitchen']),
            suggest=propose(['washable','kitchen'],['kitchen','washable']))
        p=r['plan']
        self.assertEqual(p['review']['combinationRoots'],['washable','kitchen'])
        self.assertNotIn('kitchen',dict(p['expand']))
        self.assertEqual([t[0] for t in p['tests']],[['kitchen','washable']])
        self.assertIn('本次建议',p['review']['orderReview'][0]['reason'])

    def test_exact_negative_does_not_cover_longer_targets(self):
        r,_=review_call(record('kitchen mat',60,32,5),record('kitchen rug',30,24),record('soft rug',45,24,5),
                        final=dict(core='rug',exact=[choice('kitchen rug')],combinationRoots=['kitchen','soft']),
                        suggest=propose(['kitchen','soft'],['soft','kitchen']))
        self.assertNotIn('kitchen',dict(r['plan']['expand']))
        self.assertEqual(len(r['plan']['tests']),2)

    def test_single_uses_full_query_history_without_changing_pool(self):
        def judge(data):
            a,b=data['candidates']
            self.assertEqual(a['actual'][:5],['kitchen rug',1,60,43.05,2])
            self.assertEqual(a['root'][4],8)
            self.assertIsNone(b['actual'])
            return dict(decisions=[dict(term=a['term'],status='excluded',reason='该完整词成本高'),
                                   dict(term=b['term'],status='selected',reason='有效')])
        r,_=review_call(record('kitchen rug',60,43.05,2),record('kitchen mat',50,20,6),record('soft mat',33,11,5),
                        record('rug',3,2),single=judge,final=dict(core='rug',combinationRoots=['kitchen','soft']),
                        suggest=propose(['kitchen','soft'],['soft','kitchen']))
        self.assertEqual(list(dict(r['plan']['expand'])),['soft'])
        self.assertEqual(set(r['plan']['review']['combinationRoots']),{'soft','kitchen'})
        self.assertEqual(len(r['plan']['tests']),2)

    def test_all_four_batches_and_conditional_terms(self):
        suggest=propose(['red','large'],['low pile','red','green'],['large','soft'],['soft','large','red'])
        r,_=review_call(*[record('rug '+a,22,12,4) for a in ['red','large','low pile','green','soft']],
                suggest=suggest,tiers={'green':'条件补充','soft':'补充'},final=dict(core='rug',combinationRoots=['red','large','low pile','green','soft']))
        self.assertEqual([t[1] for t in r['plan']['tests']],['第一批','第二批','第三批','条件补充'])
