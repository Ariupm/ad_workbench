"""Offline contract tests. Load the sibling harvest module or use the website's skill path."""
from pathlib import Path
import runpy
import unittest

source = Path(__file__).with_name("harvest.py")
if not source.exists():
    import engine
    source = engine.SCRIPT.with_name("harvest.py")
review_harvest = runpy.run_path(str(source))["review_harvest"]


def term(clicks=21, orders=2, spend=20):
    return dict(clicks=clicks, orders=orders, spend=spend,
                cpa=spend / orders if orders else None, acos=.9, direct_orders=0)


def headers(terms, floor=20):
    stats = dict(terms=terms, total=term(), negatives=dict(exact=[], phrase=[]))
    plan = dict(review={"rounds":2}, notes=[], exact=[], phrase=[], expand=[],
                minHarvestSpend=floor, currency="USD", period="2026")
    return stats, plan


def yes(task, payload, schema, convert):
    return convert(dict(harvestReview=[dict(term=t, status="selected", reason="CPA 合理。")
                                       for t in payload["harvestEligible"]]))


class HarvestTests(unittest.TestCase):
    def test_exact_boundaries(self):
        stats, plan = headers({"ok":term(), "clicks":term(20), "orders":term(orders=1),
                               "spend":term(spend=19.99), "none":term(orders=0)})
        review_harvest(stats, plan, yes)
        self.assertEqual(plan["harvest"], ["ok"])
        ledger = {row["term"]:row for row in plan["review"]["harvestReview"]}
        self.assertEqual(len(ledger), 4)
        for q, reason in (("orders","2 单"),("clicks","20 次"),("spend","20.00 USD")):
            self.assertEqual(ledger[q]["status"], "observe")
            self.assertIn(reason, ledger[q]["reason"])

    def test_performance_before_negative_review(self):
        queries = ["kitchen rug", "kitchen rug washable", "big rug", "bigger rug", "red rug", "bad"]
        stats, plan = headers({q:term() for q in queries})
        stats["terms"]["kitchen rug"]["blocked"] = True
        stats["negatives"] = dict(exact=["kitchen rug"], phrase=["big"])
        plan["phrase"] = [["red","低效"]]
        plan["expand"] = [["bigger","主推"]]
        def ask(task, payload, schema, convert):
            self.assertCountEqual(queries,payload["harvestEligible"])
            self.assertNotIn("blocked", payload["terms"]["kitchen rug"])
            return convert(dict(harvestReview=[dict(term=q, status="selected" if q!="bad" else "excluded",
                                                    reason="综合判断") for q in queries]))
        review_harvest(stats, plan, ask)
        ledger = {row["term"]:row for row in plan["review"]["harvestReview"]}
        for q, reason in (("kitchen rug","已有精准"), ("big rug","已有词组"), ("red rug","本次建议词组")):
            self.assertEqual(ledger[q]["status"], "selected")
            self.assertEqual(len(ledger[q]["conflicts"]), 1)
            self.assertIn(reason, ledger[q]["conflicts"][0])
            self.assertIn(reason, ledger[q]["reason"])
            self.assertEqual(plan["harvestReasons"][q], ledger[q]["reason"])
        self.assertEqual(ledger["bad"]["status"], "excluded")
        self.assertEqual(ledger["bigger rug"]["conflicts"], [])
        self.assertEqual(ledger["kitchen rug washable"]["conflicts"], [])
        self.assertIn("尚未提交", ledger["red rug"]["reason"])
        self.assertNotIn("尚未提交", ledger["kitchen rug"]["reason"])
        self.assertEqual(plan["expand"], [["bigger","主推"]])
        self.assertEqual(plan["phrase"], [["red","低效"]])
        self.assertCountEqual(plan["harvest"], [q for q in queries if q != "bad"])
        self.assertCountEqual(plan["harvestReasons"],plan["harvest"])
        self.assertIn("收割 5 个，其中 3 个需核对", plan["notes"][0])

    def test_existing_and_proposed_negatives_stay_separate(self):
        stats, plan = headers({"kitchen rug":term(47,4,34.33),"kitchen mat":term(18)})
        stats["negatives"]["exact"] = ["kitchen rug"]
        plan["phrase"] = [["kitchen","测试拟加"]]
        review_harvest(stats, plan, yes)
        self.assertEqual(plan["harvest"], ["kitchen rug"])
        selected, observed = plan["review"]["harvestReview"]
        self.assertEqual(selected["status"], "selected")
        self.assertEqual(selected["conflicts"], ["已有精准否定「kitchen rug」","本次建议词组否定「kitchen」"])
        self.assertEqual(observed["status"], "observe")
        self.assertEqual(observed["conflicts"], ["本次建议词组否定「kitchen」"])
        self.assertIn("收割 1 个，其中 1 个需核对", plan["notes"][0])
        self.assertIn("尚未提交", plan["harvestReasons"]["kitchen rug"])

    def test_conflict_cannot_override_a_cost_rejection(self):
        stats, plan = headers({"costly":term(30,2,60)})
        plan["exact"] = [["costly","示例"]]
        def reject(task, payload, schema, convert):
            return convert(dict(harvestReview=[dict(term="costly",status="excluded",reason="CPA 偏高。")]))
        review_harvest(stats, plan, reject)
        row = plan["review"]["harvestReview"][0]
        self.assertEqual(row["status"], "excluded")
        self.assertEqual(row["conflicts"], ["本次建议精准否定「costly」"])
        self.assertIn("CPA 偏高", row["reason"])
        self.assertEqual(plan["harvest"], [])

    def test_missing_rate(self):
        stats, plan = headers({"abc":term(1,1,300)}, None)
        review_harvest(stats, plan, lambda *_:self.fail("no eligible terms"))
        reason = plan["review"]["harvestReview"][0]["reason"]
        for word in ("汇率","订单","点击"):
            self.assertIn(word,reason)
        self.assertEqual(plan["review"]["rounds"], 2)

    def test_local_currency_threshold(self):
        stats, plan = headers({"local":term(spend=123.45),"low":term(spend=123.44)}, 123.45)
        plan["currency"] = "ABC"
        review_harvest(stats, plan, yes)
        self.assertEqual(plan["harvest"], ["local"])

    def test_no_policy_ceiling(self):
        stats, plan = headers({str(i):term(spend=1000) for i in range(161)})
        review_harvest(stats, plan, yes)
        self.assertEqual(len(plan["harvest"]), 161)
        self.assertEqual(plan["review"]["rounds"], 5)

    def test_all_answers_checked(self):
        answer = dict(term="query",status="selected",reason="依据")
        for rows in ([], [answer,answer], [dict(answer,term="other")], [dict(answer,status="blocked")],
                     [dict(answer,reason=" ")]):
            stats, plan = headers({"query":term()})
            with self.assertRaises(ValueError):
                review_harvest(stats,plan,lambda task,payload,schema,convert:convert(dict(harvestReview=rows)))
            self.assertNotIn("harvestReview",plan["review"])


if __name__ == "__main__":
    unittest.main()
