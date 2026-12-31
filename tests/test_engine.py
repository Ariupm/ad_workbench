"""Offline tests. No MCP calls or writes to seller accounts."""
import json
import unittest

import engine


CAMPAIGN = dict(campaign_id="123456789123456789", profile_id="351", name="test",
                portfolio_id="22", country="US", store="US", currency="USD", type="sp")
PERIOD = "2026-11-28 - 2026-12-27"


def record(term, clicks, spend, orders=0, group=123, direct=0, **extra):
    return {**dict(query=term, clicks=clicks, spends=spend, orders=orders, direct_orders=direct,
                   indirect_orders=orders-direct, impressions=clicks*12, sales=orders*50,
                   ad_group_id=group, ad_group_name=str(group), keyword_text="rug",
                   match_type="broad", st_negative="", st_negatives=[]), **extra}


from unittest.mock import Mock


DRAFT = dict(roots=[],core="",phrase=[],exact=[],compare=[],attributes=[])
FINAL = dict(roots=[],core="",coreReason="无足够依据",phrase=[],exactReview=[],
             notes=[])


def choice(term):
    return dict(term=term,reason="综合本活动的成交与消耗。")


def expand(term):
    return dict(choice(term),batch="补充",category="属性")


def propose(*parts):
    """Fake reviewer: only propose the supplied orders, in their own design phase."""
    def answer(data):
        groups={}
        for part in parts:
            if len(part)==data["size"]:
                groups.setdefault(frozenset(part),[]).append(list(part))
        return dict(suggestions=[dict(orders=orders,why="符合本期需求",condition="")
                                 for orders in groups.values()],
                    summary="本轮只推荐指定词序" if groups else "本轮依据不足")
    return answer


def review_call(*records, campaign=CAMPAIGN, draft=None, final=None, forms=None, phrases=None, suggest=None, focus=None, single=None, tiers=None):
    payloads=[]
    def reviewer(prompt,schema):
        data=json.loads(prompt.split("DATA_JSON\n",1)[1])
        if "forms" in schema["properties"]:
            return dict(forms=[dict(word=w,canonical=(forms or {}).get(w,w)) for w,_ in data["candidates"]])
        if list(schema["properties"])==["roots"]:return dict(roots=phrases or [])
        options=dict(final or {})
        selection=options.pop("harvest",[])
        attrs=list(dict.fromkeys(options.pop("combinationRoots",[])+[r['term'] for r in options.pop('expand',[])]))
        if "product" in schema["properties"]:
            return dict(product="none",reason="此测试未指定可供补选的产品词")
        if "decisions" in schema["properties"]:
            if single:return single(data)
            return dict(decisions=[dict(term=x['term'],status='selected',reason='核对单属性目标') for x in data['candidates']])
        if "harvestReview" in schema["properties"]:
            chosen={x["term"] for x in selection}
            return dict(harvestReview=[dict(term=q,status="selected" if q in chosen else "excluded",
                                             reason="核对完整词CPA") for q in dict.fromkeys(data['harvestEligible']+list(chosen))])
        if "frequency" in schema["properties"]:
            groups=list(phrases or [])
            labels={k for row in groups for k in row['terms']}
            visible=(set(focus) if focus is not None else {q[0] for q in data['rootData'] if ' ' not in q[0] and q[0]!='&'})
            groups.append(dict(terms=sorted((visible|set(attrs))-labels),category='属性'))
            return dict(frequency=groups,sources=[dict(choice(q),tier=(tiers or {}).get(q,'主推')) for q in attrs],summary='代表词根')
        payloads.append(data)
        if "suggestions" in schema["properties"]:
            return (suggest or propose())(data)
        if "compare" in schema["properties"]:return dict(DRAFT,**(draft or {}))
        # Old fixtures list just selected terms. Simulate a complete review of the
        # supplied candidates unless a test sends a raw exactReview response.
        if "exactReview" not in options:
            picks=options.pop("exact",[])
            answers=[dict(row,term=engine.normalize(row['term'],forms),status='selected') for row in picks]
            picked={e['term'] for e in answers}
            answers.extend(dict(term=q,status='excluded',reason='综合样本后保留。')
                           for q in data["exactEligible"] if q not in picked)
            options["exactReview"]=answers
        return dict(FINAL,**options)
    r=engine.analyze(campaign,list(records),PERIOD,reviewer=reviewer)
    json.dumps(r,allow_nan=False)
    return r,payloads


def analyze(*records):
    return review_call(*records)[0]


class TermEngineTests(unittest.TestCase):
    def test_normalization_and_exact_sequences(self):
        self.assertEqual(engine.normalize("  NON-slip   runner  RUGS  5' x 7' "),
                         "non slip runner rug 5x7")
        self.assertEqual(engine.normalize("5 by 7 Rugs"), "5x7 rug")
        self.assertEqual(engine.normalize("Brass Rugs"), "brass rug")
        report = analyze(record("rugs 5x7", 6, 3), record("rug 5 × 7", 2, 2),
                         record("5 by 7 rug", 2, 1), record("rug rug", 4, 8),
                         record("B0ABCD1234", 11, 12, 2))
        s = report["stats"]
        self.assertEqual(s["counts"]["normalized"], 3)
        self.assertEqual(s["counts"]["asin"], 1)
        self.assertEqual(s["terms"]["rug 5x7"]["spend"], 5)
        self.assertEqual(s["terms"]["5x7 rug"]["spend"], 1)
        self.assertEqual(s["roots"]["rug"]["coverage"], 3)
        self.assertEqual(s["roots"]["rug"]["spend"], 14)
        self.assertEqual(s["total"]["spend"], 26)
        self.assertAlmostEqual(s["total"]["cpa"], 13)
        self.assertNotIn("b0abcd1234",s["roots"])

    def test_empty_and_sparse(self):
        for rows in [[], [record("rug",8,2)], [record("rug",19,18,2)],
                     [record("rug",20,16,st_negative="活动精准否定")]]:
            r = analyze(*rows)
            for name in ("phrase","exact","harvest","expand","tests"):
                self.assertEqual(r["plan"][name], [])
            if not r["stats"]["total"]["orders"]:
                self.assertIsNone(r["stats"]["total"]["cpa"])

    def test_rows_cannot_mix_campaigns_or_currencies(self):
        for bad in [dict(profile_id="9"),dict(portfolio_id=888),dict(campaign_id="7"),
                    dict(currency="GBP"),dict(spends="NaN"),dict(st_negative="未知否定")]:
            with self.assertRaises(ValueError):
                analyze(record("rug",1,2,**bad))

    def test_group_scoped_negative_keeps_other_groups_traffic(self):
        r = analyze(record("red rug",21,19,group=123,st_negative="广告组精准否定",
                           st_negatives=[dict(ng_level="ad_group",match_type="精准否定")]),
                    record("red rugs",22,25,group=456),record("red rugs small",2,4,group=456),
                    record("small rug",50,40,8,group=456))
        s = r["stats"]
        self.assertEqual(r["rows"][0]["negative_scope"],"ad_group")
        self.assertEqual(r["rows"][0]["group_id"],"123")
        self.assertEqual(s["counts"]["negative_exact"],1)
        self.assertEqual(s["raw_total"]["spend"],88)
        self.assertEqual(s["total"]["spend"],69)
        self.assertEqual(s["terms"]["red rug"]["spend"],25)
        self.assertFalse(s["terms"]["red rug small"]["blocked"])
        self.assertEqual(r["plan"]["exact"],[])

    def test_unknown_attribution_remains_unknown(self):
        r = analyze(record("red rug",3,2,1,direct_orders=None,indirect_orders=None,sales=None))
        self.assertIsNone(r["stats"]["total"]["direct_orders"])
        self.assertIsNone(r["stats"]["total"]["acos"])
        self.assertIsNone(r["stats"]["terms"]["red rug"]["indirect_orders"])



    def test_no_remote_call_for_empty_input(self):
        r,p=review_call(record("rug", 5,3,st_negative="活动精准否定"))
        self.assertFalse(p)
        self.assertEqual(r["plan"]["review"]["rounds"],0)

    def test_program_facts_no_account_or_database_in_review(self):
        r,p=review_call(record("rug",30,25,3),record("rugs",3,1),campaign=dict(
            CAMPAIGN,password="marker",name="marker",store="marker",profile_id="marker"))
        self.assertEqual(len(p),2)
        self.assertNotIn("marker",json.dumps(p))
        self.assertEqual(p[0]["terms"][0][2:5],[33,26,3])
        self.assertEqual(p[0]["harvestEligible"],["rug"])
        self.assertEqual(r["plan"]["harvest"],[])
        self.assertEqual(r["plan"]["policy"],engine.POLICY)

    def test_failure_cannot_fall_back_to_local_decisions(self):
        with self.assertRaisesRegex(engine.ReviewError,"不可用"):
            engine.analyze(CAMPAIGN,[record("bad rug",200,80)],PERIOD,
                           reviewer=Mock(side_effect=engine.ReviewError("不可用")))

    def test_invalid_replies_cannot_return_an_empty_success(self):
        with self.assertRaises(engine.ReviewError):
            engine.analyze(CAMPAIGN,[record("test rug",2,1)],PERIOD,reviewer=lambda *_:{})

    def test_original_thresholds_only_and_rounded_exchange(self):
        cases=[(20,25,2,False),(21,25,1,False),(21,19.99,3,False),(21,20,2,True)]
        for clicks,cost,n,ok in cases:
            _,p=review_call(record("rug",clicks,cost,n))
            self.assertEqual(p[0]["harvestEligible"],["rug"] if ok else [])
        for rate,ok in [(None,False),("1.3334",True)]:
            r,p=review_call(record("mat",21,26.67,2),campaign=dict(CAMPAIGN,currency="CAD",usd_to_local=rate))
            self.assertEqual(r["plan"]["minHarvestSpend"],26.67 if ok else None)
            self.assertEqual(p[0]["harvestEligible"],["mat"] if ok else [])

    def test_judgment_not_forced_by_cpa_cvr_or_acos(self):
        a=record("mat",32,60,2)
        b=record("entry mat",36,6,6)
        r,_=review_call(a,b,final=dict(harvest=[choice("mat")]))
        self.assertEqual(r["plan"]["harvest"],["mat"])
        self.assertEqual(analyze(a,b)["plan"]["harvest"],[])

    def test_exact_spend_floor_and_soft_click_guidance(self):
        for clicks,cost,expected in [(71,13.36,False),(19,13.9,False),(50,14.99,False),(19,15,True),(21,16,True)]:
            r,requests=review_call(record("blue mat",clicks,cost),record("mat",100,80,5),
                                   draft=dict(exact=['blue mat']),final=dict(exact=[choice("blue mat")] if expected else []))
            self.assertEqual("blue mat" in dict(r["plan"]["exact"]),expected)
            self.assertEqual("blue mat" in requests[0]['exactEligible'],expected)
            self.assertEqual("blue mat" in requests[1]['draft']['exact'],expected)
        self.assertEqual(analyze(record("blue mat",120,90))["plan"]["exact"],[])

    def test_exact_after_normalization_and_conversion(self):
        for rate,amt,ok in [(None,36,False),('1.3334',20,False),('1.3334',20.01,True)]:
            r,_=review_call(record('rug 5x7',12,amt-3),record("rugs 5' x 7'",9,3),
                campaign=dict(CAMPAIGN,currency='CAD',usd_to_local=rate),final=dict(exact=[choice('rug 5x7')] if ok else []))
            self.assertEqual(bool(r['plan']['exact']),ok)

    def test_exact_already_covered_by_phrase(self):
        r,_=review_call(record('runner rug',32,26),final=dict(phrase=[choice('runner')],exact=[choice('runner rug')]))
        self.assertFalse(r['plan']['exact'])

    def test_proposed_overlap_is_deduplicated_and_final_scope_recomputed(self):
        items=[record("cream red dot rug",10,6),record("red dot rug",3,1),
               record("cream dot rug",7,5),record("dot rug",21,10,1)]
        r,p=review_call(*items,draft=dict(phrase=["red","cream"],compare=["dot"]),
                         final=dict(phrase=[choice("cream")]))
        self.assertNotIn("withoutOthers",p[1]["recheck"]["dot"])
        self.assertEqual(p[1]["recheck"]["dot"]["all"][:4],[4,41,22,1])
        self.assertEqual(r["stats"]["negative_impact"]["spend"],11)
        self.assertEqual(r["plan"]["review"]["overlap"]["dot"]["remaining"]["spend"],11)

    def test_unknown_multiword_root_from_one_term_is_allowed(self):
        r,_=review_call(record("sunset blush mat gray",1,1,3),
               final=dict(core="mat",expand=[expand("sunset blush")]))
        self.assertIn("sunset blush",dict(r["plan"]["expand"]))
        self.assertEqual(r["stats"]["roots"]["sunset blush"]["coverage"],1)

    def test_single_click_and_mixed_patterns_and_order_are_reviewed_not_filtered(self):
        r,p=review_call(record("leopard zebra mats",1,1,3),record("cream zebra mat",9,5,4),
            campaign=dict(CAMPAIGN,product_titles=["Zebra mat"]),
            draft=dict(core="mat",attributes=["leopard","zebra","cream"]),
            final=dict(core="mat",expand=[expand("leopard"),expand("cream")],
                combinationRoots=["leopard","cream","zebra"]),
            suggest=propose(["zebra","cream"],["leopard","cream","zebra"]))
        self.assertEqual([x[0] for x in p[2]["source"]],["leopard","cream","zebra"])
        self.assertEqual(len(r["plan"]["tests"]),2)
        self.assertEqual(p[0]["convertingRows_clicks_orders_direct"]["leopard zebra mat"],[[1,3,0]])

    def test_partial_group_negative_and_normalized_spelling(self):
        r,_=review_call(record("red rug",30,25,group=456),record("red rugs",5,2,group=123,
            st_negative="广告组精准否定"),final=dict(exact=[choice("red rugs")]))
        self.assertIn("red rug",dict(r["plan"]["exact"]))

    def test_no_double_build_when_harvest_reappears(self):
        r,_=review_call(record("red rug",30,25,4),final=dict(core="rug",expand=[expand("red")],
                                                             harvest=[choice("red rug")]))
        self.assertEqual(r["plan"]["already_harvested"],["red rug"])
        self.assertIn("不重复",r["plan"]["expand"][0][1])

    def test_positive_quality_survives_negative_review_separately(self):
        r,_=review_call(record('red rug',25,25,3),final=dict(phrase=[choice('red')],harvest=[choice('red rug')]))
        self.assertEqual(r['plan']['review']['harvestReview'][0]['status'],'selected')
        self.assertIn('本次建议',r['plan']['review']['harvestReview'][0]['conflicts'][0])
        self.assertEqual(r['plan']['harvest'],['red rug'])

    def test_invalid_recommendations_rejected(self):
        for invalid in [
          dict(phrase=[choice("unseen")]),dict(exact=[choice("red rug")]),
          dict(harvest=[choice("unknown")]),dict(harvest=[choice("tiny rug")]),
          dict(core="rug",expand=[expand("tiny")]),dict(exact=[choice("blocked")]),
          dict(core="rug",combinationRoots=["tiny","red"]),
          dict(core="rug",combinationRoots=["yellow","blue"]),
          dict(core="rug",combinationRoots=["rug","red"])]:
            with self.subTest(invalid=invalid),self.assertRaises(engine.ReviewError):
                review_call(record("red rug",25,25,3),record("blue red rug",20,10,4),
                   record("tiny rug",12,11,2),record("blocked",23,31,st_negative="活动精准否定"),final=invalid)

    def test_repair_must_return_valid_new_decisions(self):
        mock=Mock(side_effect=[dict(roots=[]),DRAFT,dict(FINAL,phrase=[choice("fake")]),dict(FINAL,exactReview=[dict(choice("rug"),status="selected")]),dict(frequency=[],sources=[],summary="无")])
        p=engine.analyze(CAMPAIGN,[record("rug",50,30)],PERIOD,reviewer=mock)["plan"]
        self.assertEqual(p["exact"][0][0],"rug")
        self.assertNotIn("fake",p["categories"])


    def test_unknown_inflection_before_metrics_eligibility_and_negative(self):
        r,p=review_call(record("cranes rugs",12,11,1),record("crane rug",10,10,1),
                        record("bubbles mat",25,19),record("bubble mat",1,0,st_negative="活动精准否定"),
                        record("BoutiqueRugs",3,1),forms={"cranes":"crane","bubbles":"bubble"},
                        final=dict(harvest=[choice("crane rug")]))
        self.assertEqual(p[0]["harvestEligible"],["crane rug"])
        self.assertTrue(r["stats"]["terms"]["bubble mat"]["blocked"])
        self.assertIn("boutiquerugs",r["stats"]["terms"])
        self.assertEqual(r["plan"]["review"]["wordForms"]["cranes"],"crane")
        self.assertEqual(engine.normalize("cranes"),"cranes")

    def test_full_span_visible_even_with_no_orders_or_one_occurrence(self):
        r,_=review_call(record("snow drift mat",2,1),record("cream zebra mat",1,1,3),
                        phrases=[dict(terms=["snow drift"],category="花型")])
        self.assertEqual(r["plan"]["categories"]["snow drift"],"花型")
        self.assertEqual(r["stats"]["roots"]["snow drift"]["coverage"],1)
        self.assertIn("cream zebra",r["stats"]["roots"])
        self.assertNotIn("cream zebra",r["plan"]["categories"])
        self.assertEqual(r["plan"]["expand"],[])

    def test_core_fragment_can_be_independent_without_whitelist(self):
        r,_=review_call(record("soft light cover",21,22,4),record("light sheet",10,10,4),
            final=dict(core="light cover",expand=[expand("light")]))
        self.assertEqual(r["plan"]["expand"][0][0],"light")
        r,_=review_call(record("runner rug",30,24,3),record("runner",25,13,3),
                        final=dict(core="rug",expand=[expand("runner")]))
        self.assertEqual(r["plan"]["expand"][0][0],"runner")

    def test_explicit_recommendations_without_slicing_or_breaking_phrases(self):
        attrs=["low pile","plush","green","black","stripe","round"]
        parts=[["low pile","green"],["green","low pile"],["round","low pile","stripe"]]
        r,p=review_call(*[record("rug "+w,40,20,4) for w in attrs],
                     final=dict(core="rug",combinationRoots=attrs),suggest=propose(*parts))
        ledger=r["plan"]["review"]["orderReview"]
        self.assertEqual([i["attributes"] for i in ledger],parts)
        self.assertEqual([i[0] for i in r["plan"]["tests"]],parts)
        self.assertEqual([i["size"] for i in p[2:]],[2,3])
        self.assertTrue(all("low pile" in x["term"] for x in ledger if "pile" in x["term"]))

    def test_final_pool_and_core_drive_combination_statuses(self):
        r,p=review_call(record("green blue rug",21,25,4),record("red rug",33,10,5),
               record("red blue rug",2,1,st_negative="活动精准否定"),
               draft=dict(core="green",attributes=["blue"]),final=dict(core="rug",combinationRoots=["blue","green","red"]),
               suggest=propose(["green","blue"],["red","blue"],["blue","red"]))
        by_word={r["term"]:r for r in r["plan"]["review"]["orderReview"]}
        self.assertEqual(by_word["green blue rug"]["status"],"existing")
        self.assertEqual(by_word["red blue rug"]["status"],"existing")
        self.assertNotIn("blue green rug",by_word)
        self.assertEqual(by_word["blue red rug"]["status"],"selected")
        self.assertEqual(len(by_word),3)

    def test_unknown_or_malformed_order_retried(self):
        def response(part):
            return dict(suggestions=[dict(orders=[part],why='正确属性',condition='')],summary='检查词序')
        for part in [['red'],['red','red'],['red','unknown'],['red','green','rug']]:
            args=[record("red rug",22,20,3),record("green rug",24,20,3)]
            final=dict(core='rug',combinationRoots=['red','green'])
            with self.assertRaises(engine.ReviewError):
                review_call(*args,final=final,suggest=lambda _:response(part))
            fn=Mock(side_effect=[response(part),response(['green','red'])])
            r,_=review_call(*args,final=final,suggest=fn)
            self.assertEqual(fn.call_count,2)
            self.assertEqual([q[0] for q in r['plan']['tests']],[['green','red']])


if __name__ == "__main__":
    unittest.main()
