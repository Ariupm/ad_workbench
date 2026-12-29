"""All sheet responses and configuration are synthetic. No local CLI is started."""
import json
import unittest
from unittest.mock import Mock, patch

import aba
import aba_source as source


def fixture(**changes):
    return dict(dict(profile="fixture", token="demo", country="XX",
                     raw_sheet="a", index_sheet="b",
                     raw_url="https://example.invalid/a", index_url="https://example.invalid/b"), **changes)


class TestAba(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(aba, "_CACHE", None))
        self.config = self.enterContext(patch.object(aba, "_CONFIG", Mock()))
        self.config.read_text.return_value = json.dumps(fixture())
        self.enterContext(patch("aba_source.shutil.which", return_value="fake-cli"))
        self.call = self.enterContext(patch("aba_source.subprocess.run"))

    def test_disabled_wrong_site_invalid_config(self):
        self.config.read_text.side_effect = FileNotFoundError
        self.assertIn("未配置", aba.lookup([], "XX", "2020-02-29")["note"])
        self.config.read_text.side_effect = None
        self.assertIn("站点", aba.lookup([], "YY", "2020-02-29")["note"])
        for bad in ({}, fixture(profile="--other"), fixture(raw_url="javascript:alert(1)")):
            self.config.read_text.return_value = json.dumps(bad)
            self.assertFalse(aba.lookup([], "XX", "2020-02-29")["month"])
        self.call.assert_not_called()

    @staticmethod
    def reply(**data):
        return Mock(returncode=0, stdout=json.dumps(dict(ok=True, identity="bot",
                    data={"token": "demo", "revision": 1, **data})).encode())

    def test_read_only_verified_join_conflicts_and_cache(self):
        def rows(ref, cols, start, content):
            ids = list(range(start, start + len(content)))
            csv = "\n".join(f"[row={i}] {text}" for i, text in zip(ids, content))
            return self.reply(actual_range=ref, col_indices=list(cols), row_indices=ids, annotated_csv=csv)

        self.call.side_effect = [
            self.reply(sheets=[dict(sheet_id="a", row_count=6, column_count=4),
                               dict(sheet_id="b", row_count=2)]),
            rows("A1:D2", "ABCD", 1, [",2020 ABA排名,,环比", ",1月,2月,2月"]),
            rows("A1:B2", "AB", 1, ["2020-01,ABA 2020-01", "2020-02,ABA 2020-02"]),
            rows("A3:A6", "A", 3, [" Example ", "duplicate", "DUPLICATE", "mismatch"]),
            rows("B3:C6", "BC", 3, ['"1,000",500', "5,5", "5,5", "10,2"]),
            rows("D3:D6", "D", 3, ["50%", "0%", "0%", "-15%"]),
        ]
        args = (["EXAMPLE", "duplicate", "mismatch", "unseen"], "XX", "2020-02-29")
        result = aba.lookup(*args)
        self.assertEqual(result["ranks"], {"EXAMPLE": dict(now=500, before=1000, row=3)})
        self.assertEqual((result["prior"], result["month"]), ("2020-01", "2020-02"))
        self.assertEqual(aba.lookup(*args), result)
        self.assertEqual(self.call.call_count, 6)
        for call in self.call.call_args_list:
            cmd = call.args[0]
            self.assertEqual(cmd[cmd.index("--as") + 1], "bot")
            self.assertIn(cmd[4], ("+workbook-info", "+csv-get"))

    def test_missing_publication_or_failed_read_never_fabricates_rank(self):
        with patch.object(source.SheetBook, "fetch", return_value=dict(
                month="2020-02", prior_month="2020-01", registered=["2020-01"])):
            self.assertIn("目录", aba.lookup(["example"], "XX", "2020-02-29")["note"])
        self.call.return_value = self.reply(token="other")
        result = aba.lookup(["example"], "XX", "2020-03-01")
        self.assertFalse(result["ranks"])
        self.assertNotIn("other", result["note"])
        self.call.return_value = self.reply(revision=2)
        with self.assertRaises(RuntimeError):
            source.SheetBook(fixture())._range("a", "A", "A", 1, 1, 1)

    def test_calendar_and_title_check(self):
        self.assertEqual(source.closed_month("2021-01-01"), "2020-12")
        rank, _ = source._month_columns({1: {"A": "2020-2021 ABA排名", "B": ""},
                                         2: {"A": "12月", "B": "1月"}})
        self.assertEqual(list(rank), ["2020-12", "2021-01"])
        self.call.return_value = self.reply(title="other", sheets=[dict(sheet_id="a"), dict(sheet_id="b")])
        with self.assertRaises(RuntimeError):
            source.SheetBook(fixture(workbook_title="expected")).fetch("2020-01-01")
        self.assertEqual(self.call.call_count, 1)
