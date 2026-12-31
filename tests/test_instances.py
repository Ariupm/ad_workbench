"""No production settings or network needed."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import engine
import negatives
import site_config


class Isolation(unittest.TestCase):
    def test_clean_clone_defaults_to_local_development(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(site_config.read_instance(Path(td))[:2], (False, 8880))
        self.assertEqual(engine.SCRIPT.resolve().parent, Path(__file__).resolve().parents[1]/'analysis')

    def test_feature_worktree_can_use_a_separate_development_port(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root/'data').mkdir()
            path = root/'data'/'instance.json'
            path.write_text(json.dumps(dict(mode='development', development_port=8881)))
            self.assertEqual(site_config.read_instance(root)[:2], (False, 8881))
            for invalid in (8879, 8900, '8881', False):
                path.write_text(json.dumps(dict(mode='development', development_port=invalid)))
                with self.assertRaises(ValueError):
                    site_config.read_instance(root)

    def test_live_config_not_accepted_in_git_tree(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root/'data').mkdir()
            (root/'data'/'instance.json').write_text(json.dumps({'mode':'production','portfolio_prefix':'Test'}))
            (root/'RELEASE').write_text('a'*40)
            self.assertEqual(site_config.read_instance(root)[:4], (True, 8879, 'Test', 'a'*40))
            (root/'.git').mkdir()
            with self.assertRaises(ValueError):
                site_config.read_instance(root)

    def test_dev_disables_ad_writes_even_if_process_inherits_flag(self):
        with patch.dict(os.environ, {'LX_NEGATIVE_WRITE': '1'}), patch.object(site_config,'PRODUCTION',False):
            self.assertFalse(negatives.enabled())

    def test_blank_prefix_cannot_open_whole_catalog(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'data'
            path.mkdir()
            (path/'instance.json').write_text(json.dumps({'portfolio_prefix': ' '}))
            with self.assertRaises(ValueError):
                site_config.read_instance(Path(td))
