"""Use temporary files and generated fixtures only."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lan_code import LanCodeStore, new_code
from workbench_lan import LanGateway


class LanCodeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.state = Path(self.tmp)
        self.store = LanCodeStore(self.state)

    def test_bad_format_and_missing_previous_file_are_not_new_installs(self):
        self.assertIsNone(self.store.load())
        with self.assertRaises(ValueError):
            self.store.save('invalid')
        self.store.path.parent.mkdir()
        with self.assertRaises(FileNotFoundError):
            self.store.load()

    def test_unverified_replacement_keeps_the_previous_file(self):
        self.store.path.parent.mkdir()
        self.store.path.write_bytes(b'previous')
        with patch('lan_code._dpapi', side_effect=[b'new', b'invalid']):
            with self.assertRaises(OSError):
                self.store.save(new_code())
        self.assertEqual(self.store.path.read_bytes(), b'previous')
        self.assertEqual(list(self.store.path.parent.iterdir()), [self.store.path])

    @unittest.skipUnless(os.name == 'nt', 'Windows DPAPI')
    def test_windows_reopen_and_rotate(self):
        def boot():
            lan = LanGateway(8879)
            lan.configure('192.168.29.30/24', store=LanCodeStore(self.state))
            return lan
        gateway = boot()
        original = gateway.code
        blob = self.store.path.read_bytes()
        self.assertNotIn(original.encode('ascii'), blob)
        self.assertTrue(original == boot().code)
        self.assertTrue(self.store.path.read_bytes() == blob)
        gateway.rotate()
        self.assertTrue(original != gateway.code == boot().code)
        self.store.path.write_bytes(b'invalid data')
        with self.assertRaises(OSError):
            boot()
        self.assertEqual(self.store.path.read_bytes(), b'invalid data')
