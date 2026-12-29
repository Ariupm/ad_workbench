"""Word-form regressions against the same module used by the site and skill."""
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest

import engine


forms = SimpleNamespace(**runpy.run_path(str(Path(engine.SCRIPT).with_name("aggregate.py"))))


class TestWordForms(unittest.TestCase):
    def setUp(self):
        self.norm = forms.make_normalizer({})

    def test_stair_treads_and_zebras(self):
        self.assertEqual(self.norm("  Stair Treads  "), "stair tread")
        self.assertEqual(self.norm("Zebras 5 × 7 Rugs"), "zebra 5x7 rug")
        self.assertEqual(self.norm("Stairs Treads"), "stair tread")
        self.assertNotEqual(self.norm("rug 5x7"), self.norm("5x7 rugs"))
        self.assertNotEqual(self.norm("5x7 rugs"), self.norm("7x5 rug"))

    def test_known_inflections(self):
        for source,expected in [
            ("couches porches benches boxes", "couch porch bench box"),
            ("entries nurseries babies", "entry nursery baby"),
            ("hallways entryways", "hallway entryway"),
            ("women men children", "woman man child"),
            ("mice geese feet inches", "mouse goose foot inch"),
            ("shelves knives wolves", "shelf knife wolf"),
            ("runners mats stairways carpets", "runner mat stairway carpet")]:
            with self.subTest(source=source):
                self.assertEqual(self.norm(source),expected)
                self.assertEqual(self.norm(expected),expected)

    def test_unconfirmed_terms_keep_spelling(self):
        words="brass glass grass business series species canvas mattress adidas guess boutiqueRugs 5x7s"
        self.assertEqual(self.norm(words),words.lower())
        self.assertEqual(self.norm("glasses & glass"),"glasses & glass")

    def test_candidates_are_distinct_unresolved_words(self):
        terms=["cranes mats", "cranes on 5x7", "geese rugs", "SUNBURSTS 5x7s",
               "brass glass grass business series", "glasses", "mattress"]
        self.assertEqual(forms.inflection_candidates(terms),["cranes","glasses","sunbursts"])
        self.assertEqual(forms.inflection_candidates(set(terms)),forms.inflection_candidates(terms))
        self.assertEqual(forms.inflection_candidates([]),[])
        self.assertEqual(len(forms.inflection_candidates(["x"*n+"s" for n in range(1,250)])),249)

    def test_explicit_aliases_take_precedence_and_are_scoped(self):
        norm=forms.make_normalizer({"cranes":"crane", "style stars":"style stars"})
        self.assertEqual(norm("cranes style stars rugs"),"crane style stars rug")
        self.assertEqual(self.norm("cranes style stars rugs"),"cranes style star rug")

    def test_normalize_then_aggregate_without_duplicating_evidence(self):
        rows=[dict(term="stair treads",clicks=30,spend=20,orders=3,sales=200),
              dict(term="stair tread",clicks=8,spend=4,orders=0,sales=0),
              dict(term="stair treads for pets",clicks=9,spend=5,orders=1,sales=40),
              dict(term="stair tread",clicks=1,spend=1,orders=0,negative="exact")]
        out=forms.aggregate(rows,dict(roots=["stair treads"]))
        self.assertEqual(len(out["terms"]),2)
        self.assertEqual(out["terms"]["stair tread"]["variants"],["stair tread","stair treads"])
        self.assertTrue(out["terms"]["stair tread"]["blocked"])
        self.assertEqual(out["terms"]["stair tread"]["cpa"],8)
        root=out["roots"]["stair tread"]
        self.assertEqual((root["coverage"],root["clicks"],root["spend"],root["orders"]),(2,47,29,4))
        self.assertEqual(root["cpa"],7.25)


if __name__ == "__main__":
    unittest.main()
