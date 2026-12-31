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

    def scan_once(self, queries, reply):
        calls = []
        def ask(prompt, schema):
            calls.append(prompt)
            return reply
        result = scan(queries, ask)
        self.assertEqual(len(calls), 1)
        return result

    def test_valid_terms_survive_unmatched_suggestions_without_retry(self):
        reply = roots("pink", "rug pink", "title only", "rugs", "pink rug (5 clicks)",
                      "pin", "pink cream", "non slip", "two tone", "light   TAUPE", " PINK ")
        actual = self.scan_once(["pink rug", "cream nonslip rug", "two-tone rug", "light taupe rug"], reply)
        self.assertEqual(actual, {"pink": "属性", "light taupe": "属性"})

    def test_bad_groups_and_nontext_terms_do_not_discard_valid_neighbors(self):
        reply = {"roots": [
            {"category": " 颜色 ", "terms": [" CREAM ", None, 8, {}, ["rug"], ""]},
            None, "invalid", [], {}, {"terms": ["rug"]},
            {"category": " ", "terms": ["rug"]},
            {"category": 42, "terms": ["rug"]},
            {"category": "错误", "terms": "rug"},
            {"category": "错误", "terms": {"rug": 1}},
            {"category": "错误", "terms": None},
            {"category": "场景", "terms": ["living  room", "room living"]},
        ], "extra": "rug"}
        self.assertEqual(self.scan_once(["cream rug", "living room rug"], reply),
                         {"cream": "颜色", "rug":"产品", "living room": "场景"})

    def test_no_valid_suggestions_returns_empty_mapping_without_retry(self):
        for bad in (None, [], {}, {"roots": None}, {"roots": {}}, {"roots": "cream"},
                    roots(), roots("title only", "non slip", "rug cream", "   ")):
            with self.subTest(reply=bad):
                self.assertEqual(self.scan_once(["cream nonslip rug"], bad), {})

    def test_empty_category_keeps_known_and_asks_only_about_unknown(self):
        reply={"roots":[{"category":"", "terms":["rug","sunwashed","phantom"]}]}
        self.assertEqual(self.scan_once(["sunwashed rug"],reply),{"rug":"产品","sunwashed":"待核实属性"})
        def unavailable(*args):raise RuntimeError("offline")
        self.assertEqual(lex["complete_labels"](["sunwashed"],{"sunwashed":["sunwashed rug"]},
                                               [],unavailable,RuntimeError),{})

    def test_transport_failure_propagates_unchanged(self):
        failure = RuntimeError("simulated transport unavailable")
        calls = []
        def unavailable(prompt, schema):
            calls.append(prompt)
            raise failure
        with self.assertRaises(RuntimeError) as raised:
            scan(["cream rug"], unavailable)
        self.assertIs(raised.exception, failure)
        self.assertEqual(len(calls), 1)

    def test_large_schema_never_truncates_terms_or_skips_validation(self):
        for queries in ([f"shade{i} rug" for i in range(260)], ["a"*6100, "last rug"]):
            calls = []
            def ask(prompt, schema):
                calls.append(prompt)
                self.assertNotIn("enum", items(schema))
                payload = json.loads(prompt.split("DATA_JSON\n", 1)[1])
                self.assertEqual(payload["queries"], queries)
                return roots("title only", queries[-1], "unknown")
            self.assertEqual(scan(queries, ask), {queries[-1]: "属性"})
            self.assertEqual(len(calls), 1)
            self.assertEqual(self.scan_once(queries, roots("title only")), {})

    def test_multiple_batches_check_against_only_their_own_queries(self):
        queries = ["mint " + "a"*11000, "taupe " + "b"*11000]
        calls = []
        def ask(prompt, schema):
            batch = json.loads(prompt.split("DATA_JSON\n", 1)[1])["queries"]
            self.assertEqual(len(batch), 1)
            calls.append(batch[0])
            category = "甲" if batch[0] == queries[0] else "乙"
            return {"roots": [{"category": category, "terms": ["mint", "taupe", "title only"]}]}
        self.assertEqual(scan(queries, ask), {"mint": "甲", "taupe": "乙"})
        self.assertCountEqual(calls, queries)

    def test_simultaneous_batches_do_not_share_choices(self):
        barrier = Barrier(2, timeout=5)
        def single(word):
            def ask(prompt, schema):
                barrier.wait()
                self.assertEqual(items(schema)["enum"], [word])
                return roots("taupe", "mint")
            return scan([word], ask)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(single, ("taupe", "mint")))
        self.assertEqual(results, [{"taupe": "属性"}, {"mint": "属性"}])
        self.assertNotIn("enum", items(lex["ROOTS"]))


class TestReviewSchema(unittest.TestCase):
    def setUp(self):
        self.judge = runpy.run_path(str(Path(__file__).resolve().parents[1] / "analysis" / "judgement.py"))
        self.bound = self.judge["_observed_schema"]
        self.observed = {"mint", "rug", "mint rug"}

    def test_first_pass_limits_term_lists_without_leaking_into_next_job(self):
        template = self.judge["DISCOVER"]
        schema = self.bound(template, self.observed, ["mint rug"])
        self.assertEqual(set(schema["$defs"]["observed"]["enum"]), self.observed)
        fields = schema["properties"]
        self.assertEqual(set(fields["core"]["enum"]), self.observed | {""})
        for key in ("compare", "attributes", "phrase"):
            self.assertEqual(fields[key]["items"], {"$ref": "#/$defs/observed"})
        self.assertEqual(fields["exact"]["items"]["enum"], ["mint rug"])
        other = self.bound(template, {"yellow"}, [])
        self.assertEqual(other["$defs"]["observed"]["enum"], ["yellow"])
        self.assertNotIn("$defs", template)
        self.assertNotIn("enum", template["properties"]["core"])

    def test_last_pass_does_not_restrict_explanations_or_change_eligibility(self):
        template = self.judge["FINAL"]
        schema = self.bound(template, self.observed, ["mint rug"])
        fields = schema["properties"]
        exact = fields["exactReview"]["items"]["properties"]
        self.assertEqual(exact["term"]["enum"], ["mint rug"])
        self.assertEqual(exact["status"]["enum"], ["selected", "excluded"])
        self.assertEqual(exact["reason"], {"type": "string"})
        phrase = fields["phrase"]["items"]["properties"]
        self.assertEqual(phrase["term"]["$ref"], "#/$defs/observed")
        self.assertEqual(phrase["reason"], {"type": "string"})
        self.assertIs(self.bound(template, {str(i) for i in range(250)}, []), template)

    def test_invalid_comparison_is_ignored_without_rejecting_real_roots(self):
        from test_engine import review_call, record
        report, prompts = review_call(record("mint rug", 5, 3),
            draft=dict(compare=["mint 5 clicks", "mint"], roots=[
                dict(term="only in title", category="花型"), dict(term="rug", category="  ")]))
        self.assertEqual(set(prompts[1]["recheck"]), {"mint","rug","mint rug"})
        self.assertNotIn("mint 5 clicks", report["stats"]["roots"])
        self.assertNotIn("only in title", report["plan"]["rootLabels"])
        self.assertEqual(report["plan"]["review"]["provider"], "Codex")

    def test_uncertain_aliases_keep_original_word(self):
        def reply(*_):
            return {"forms": [
                {"word": "cranes", "canonical": "crane"},
                {"word": "bubbles", "canonical": "bubble"},
                {"word": "bubbles", "canonical": "bubbles"},
                {"word": "sunbursts", "canonical": "cranes"},
                {"word": "unknown", "canonical": "other"}, None, {"word": []},
            ]}
        words = ["cranes", "bubbles", "glasses", "sunbursts"]
        result = lex["forms"](words, words, [], str.lower, reply, RuntimeError)
        self.assertEqual(result, {"cranes": "crane"})
