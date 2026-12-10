"""ensure-darling-sip.py: csr-active-config in the prefix's org.darlinghq.security domain."""
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/ensure-darling-sip.py'


class EnsureDarlingSip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefix = Path(self.tmp.name)
        self.domain = self.prefix / 'Library/Preferences/org.darlinghq.security.plist'

    def run_tool(self, mode):
        env = {'PATH': os.environ['PATH'], 'DPREFIX': str(self.prefix)}
        return subprocess.run([sys.executable, str(TOOL), mode], env=env, capture_output=True, text=True)

    def read(self):
        with self.domain.open('rb') as handle:
            return plistlib.load(handle)

    def test_on_creates_the_domain_readable_by_prefsd(self):
        result = self.run_tool('on')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(), {'csr-active-config': 0})
        # darling-prefsd ignores a domain file that group or others can write
        self.assertEqual(stat.S_IMODE(self.domain.stat().st_mode), 0o644)
        self.assertIn('Enabled Darling SIP', result.stdout)
        self.assertEqual(self.run_tool('on').stdout, '')   # already on: no rewrite

    def test_other_keys_are_kept(self):
        self.domain.parent.mkdir(parents=True)
        self.domain.write_bytes(plistlib.dumps({'CodeSigningPolicy': 'warn', 'csr-active-config': 0x6f},
                                               fmt=plistlib.FMT_BINARY))
        self.assertEqual(self.run_tool('on').returncode, 0)
        self.assertEqual(self.read(), {'CodeSigningPolicy': 'warn', 'csr-active-config': 0})
        self.assertEqual(self.run_tool('off').returncode, 0)
        self.assertEqual(self.read(), {'CodeSigningPolicy': 'warn'})

    def test_off_keeps_a_value_set_by_hand(self):
        self.domain.parent.mkdir(parents=True)
        self.domain.write_bytes(plistlib.dumps({'csr-active-config': 0x10}))
        result = self.run_tool('off')
        self.assertEqual((result.returncode, result.stdout), (0, ''))
        self.assertEqual(self.read(), {'csr-active-config': 0x10})
        self.assertEqual(self.run_tool('off').returncode, 0)
        self.assertFalse((self.prefix / 'Library/Preferences/org.darlinghq.security.plist.darling-lol-next').exists())

    def test_off_without_a_domain_writes_nothing(self):
        self.assertEqual(self.run_tool('off').returncode, 0)
        self.assertFalse(self.domain.exists())

    def test_unreadable_domain_is_left_alone(self):
        self.domain.parent.mkdir(parents=True)
        self.domain.write_text('not a plist')
        result = self.run_tool('on')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SIP setting left alone', result.stderr)
        self.assertEqual(self.domain.read_text(), 'not a plist')

    def test_bad_arguments(self):
        result = self.run_tool('maybe')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('usage: ensure-darling-sip.py on|off', result.stderr)


if __name__ == '__main__':
    unittest.main()
