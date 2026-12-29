"""Dimensions share one spelling across statistics and exact negative checks."""
import unittest

from engine import analyze, normalize
from test_engine import record


class DimensionUnits(unittest.TestCase):
    def equivalent(self, canonical, *surfaces):
        for term in (canonical, *surfaces):
            with self.subTest(term=term):
                value = normalize(term)
                self.assertEqual(value, canonical)
                self.assertEqual(normalize(value), value)

    def test_feet_and_plain_sizes(self):
        self.equivalent("5x7 area rug", "5 x 7 area rugs", "5x 7 area rugs",
                        "5' x 7' area rug", "5'x7' area rugs", "5 feet by 7 feet area rugs",
                        "5ftx7ft area rug", "5 ft. × 7 foot area rug", "5x7ft area rug",
                        "5 FT x 7 area rug", "5-foot x 7-foot area rug", "5′ × 7’ area rugs")

    def test_shared_and_explicit_inch_units(self):
        self.equivalent("2x5 rug", '24" x 60" rugs', "24in x 60 rug", "24 x 60 inches rug",
                        "24 by 60 in rug", "24 x 60 in rugs", "24 x 60 in, rugs", "24inx60in rug", "24 inch x 60 inches rug",
                        "24″ × 60″ rug", "24''x60'' rug", '24“ x 60” rug', "24 x 60-inch rug")
        self.equivalent("5x7 rug", '60" x 84" rug', "60 x 84in rug")
        self.equivalent("rug 2x5", "rug 24 x 60 in", 'rug 24" x 60', "rug 24 × 60 in.")

    def test_compound_and_mixed_measures(self):
        self.equivalent("2.5x8 runner", "2.5 x 8 runner", """2'6" x 8' runners""",
                        "2 ft 6 inches by 8 feet runner", "30in x 8ft runner",
                        "2.5 ft x 96 inches runner", "2′ 6″ × 8′ runner")
        self.equivalent("2.5x7.5 runner", """2'6"x7'6" runner""", "30x90in runner")
        self.equivalent("2x5", "24 in x 5 ft", "2' x 60\"", "24in x 60in")

    def test_exact_nonterminating_sizes(self):
        self.equivalent("29x96in rug", '29" x 96" rug', """2'5" x 8' rug""",
                        "29 inches by 8 ft rug", "29 x 96 inches rug")
        self.equivalent("29.5x96in rug", "29.5 inches x 8 ft rug")
        self.assertNotEqual(normalize("29x96in"), normalize("2.416666666666667x8"))
        self.assertNotEqual(normalize("29x96in"), normalize("29x96"))

    def test_conservative_boundaries(self):
        self.equivalent("24x60 rug", "24 x 60 rugs", "24 by 60 rug")
        self.assertNotEqual(normalize("24x60 rug"), normalize("2x5 rug"))
        self.assertNotEqual(normalize("24x60 cm rug"), normalize("2x5 rug"))
        self.assertNotEqual(normalize("24x60 in blue"), normalize("2x5 blue"))
        self.assertNotEqual(normalize("rug 5x7"), normalize("5x7 rug"))
        self.assertNotEqual(normalize("5x7 rug"), normalize("7x5 rug"))
        self.equivalent("2' 6x8'", "2' 6 x 8'")
        self.equivalent("5x7 in blue", "5 x 7 ft in blue", "60x84 inches in blue")
        self.equivalent("2x5in rug", "2 x 5 inch rugs")
        for s in ("5x7 in blue", "5x7 in living room", "3ft runner", '24" mat',
                  "max24x60in", "24x60infinity", "5x7s", "brandx24",
                  "24in x 60cm", "24in x 60 cm", "5x7 ft in rug", "2'6\" x 8", "2' 14\" x 8'",
                  "24in x 60in x 8in", "24in x 60in by 5in"):
            self.equivalent(s)

    def test_report_groups_variants_but_keeps_order_and_originals(self):
        rows = [record("5 x 7 area rugs", 8, 4, 1),
                record("5 feet by 7 feet area rug", 9, 5, 1),
                record('60" x 84" area rug', 10, 6, 1),
                record("area rug 5x7", 3, 2),
                record("60x84 area rug", 1, 1),
                record("5ft x 7ft area rug", 2, 1, st_negative="活动精准否定")]
        scope = analyze.__globals__
        stats, _, _, _ = scope["_aggregate"]([scope["_row"]({}, item) for item in rows], {})
        term = stats["terms"]["5x7 area rug"]
        self.assertEqual((term["clicks"], term["orders"], term["spend"]), (27, 3, 15))
        self.assertEqual(len(term["variants"]), 3)
        self.assertEqual(stats["roots"]["5x7"]["coverage"], 2)
        self.assertEqual(stats["roots"]["5x7"]["clicks"], 30)
        self.assertIn("60x84 area rug", stats["terms"])
        self.assertTrue(term["blocked"])
        self.assertFalse(stats["terms"]["area rug 5x7"]["blocked"])
