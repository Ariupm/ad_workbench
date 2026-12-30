"""Offline checks for strict, report-local source spans."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
from threading import Barrier
import unittest

lex = runpy.run_path(str(Path(__file__).resolve().parents[1] / "analysis" / "lexicon.py"))


def items(schema):
    return schema["properties"]["roots"]["items"]["properties"]["terms"]["items"]


def roots(*terms):
    return {"roots": [{"category": "属性", "terms": list(terms)}]}


def scan(queries, request):
    return lex["phrases"](queries, ["title only"], {"rug": "产品"}, request, RuntimeError)


class TestSpans(unittest.TestCase):
    def test_all_observed_contiguous_spans_only(self):
        def ask(prompt, schema):
            self.assertEqual(set(items(schema)["enum"]), {
                "light", "taupe", "rug", "light taupe", "taupe rug", "light taupe rug",
                "two-tone", "two-tone rug",
            })
            return roots("light taupe", "two-tone")
        self.assertEqual(scan(["light taupe rug", "two-tone rug"], ask),
                         {"light taupe": "属性", "two-tone": "属性"})

    def test_retry_names_bad_spans_and_checks_complete_resubmission(self):
        calls = []
        def ask(prompt, schema):
            calls.append(prompt)
            if len(calls) == 1:
                return roots("pink", "rug pink", "title only", "rugs")
            for word in ("rug pink", "title only", "rugs"):
                self.assertIn(word, prompt)
            return roots("pink rug")
        self.assertEqual(scan(["pink rug"], ask), {"pink rug": "属性"})
        self.assertEqual(len(calls), 2)

    def test_invalid_replies_never_become_partial_results(self):
        for bad in (roots("cream", "non slip"), roots("title only"), {"roots": {}},
                    {"roots": [{"category": "", "terms": ["cream"]}]}):
            with self.subTest(reply=bad), self.assertRaisesRegex(RuntimeError, "原文核对"):
                scan(["cream nonslip rug"], lambda *_: bad)

    def test_large_schema_never_truncates_terms_or_skips_validation(self):
        for queries in ([f"shade{i} rug" for i in range(260)], ["a"*6100, "last rug"]):
            def ask(prompt, schema):
                self.assertNotIn("enum", items(schema))
                payload = json.loads(prompt.split("DATA_JSON\n", 1)[1])
                self.assertEqual(payload["queries"], queries)
                return roots(queries[-1])
            self.assertIn(queries[-1], scan(queries, ask))
            with self.assertRaisesRegex(RuntimeError, "原文核对"):
                scan(queries, lambda *_: roots("title only"))

    def test_simultaneous_batches_do_not_share_choices(self):
        barrier = Barrier(2, timeout=5)
        def single(word):
            def ask(prompt, schema):
                barrier.wait()
                self.assertEqual(items(schema)["enum"], [word])
                return roots(word)
            return scan([word], ask)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(single, ("taupe", "mint")))
        self.assertEqual(results, [{"taupe": "属性"}, {"mint": "属性"}])
        self.assertNotIn("enum", items(lex["ROOTS"]))
