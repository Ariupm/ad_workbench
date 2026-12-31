"""Offline checks for the report UI and shared Excel model."""
from pathlib import Path
import subprocess
import unittest


class RuleWorkbookTests(unittest.TestCase):
    def test_report_rules(self):
        subprocess.run(["node", str(Path(__file__).with_name("rule_workbook.mjs"))],
                       check=True, timeout=30)
