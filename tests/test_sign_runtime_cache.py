"""Signed-copy cache reporting in tools/sign-darling-runtime.sh (issue #444).

Runs the signer on a temporary tree with stub dc-codesign and rcodesign, so it
never touches the installed runtime and needs no signing tools.
"""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SIGNER = REPO / 'tools/sign-darling-runtime.sh'
MARK = b'--stub-signature--'
# Thin x86-64 MH_DYLIB header followed by a body that tells builds apart.
MACHO = b'\xcf\xfa\xed\xfe\x07\x00\x00\x01\x03\x00\x00\x00\x06\x00\x00\x00'

STUB_DCC = f"""#!/usr/bin/env python3
import hashlib, sys
cmd, path = sys.argv[1], sys.argv[2]
data = open(path, 'rb').read()
signed = data.endswith({MARK!r})
if cmd == 'cdhash' and signed:
    print(hashlib.sha256(data).hexdigest()[:40])
sys.exit(0 if signed else 1)
"""

STUB_RCODESIGN = f"""#!/usr/bin/env python3
import sys
with open(sys.argv[-1], 'ab') as handle:
    handle.write({MARK!r})
"""


class SignRuntimeCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tree = self.root / 'tree'
        self.tree.mkdir()
        self.cache = self.root / 'cache'
        self.dcc = self.stub('dc-codesign', STUB_DCC)
        self.rcodesign = self.stub('rcodesign', STUB_RCODESIGN)

    def stub(self, name, body):
        path = self.root / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def install(self, name, build):
        """Put an unsigned binary in place, as `cmake --install` does."""
        (self.tree / name).write_bytes(MACHO + build)

    def sign(self, *args):
        env = {**os.environ, 'DCC': str(self.dcc), 'RCODESIGN': str(self.rcodesign),
               'DARLING_SIGN_CACHE': str(self.cache)}
        result = subprocess.run(
            ['sh', str(SIGNER), '--quiet', '--no-trust', '--allow-running', *args, str(self.tree)],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def restored_list(self):
        found = list(self.cache.glob('*/restored'))
        return found[0] if found else None

    def test_quiet_run_names_the_restored_files(self):
        self.install('libA.dylib', b'build 1')
        self.install('libB.dylib', b'build 1')
        first = self.sign()
        self.assertIn('signed=2 restored=0', first)
        self.assertIsNone(self.restored_list())

        # Next update: libA comes back unchanged, libB is a new build.
        self.install('libA.dylib', b'build 1')
        self.install('libB.dylib', b'build 2')
        second = self.sign()
        self.assertIn('signed=1 restored=1', second)
        listing = self.restored_list()
        self.assertIsNotNone(listing)
        self.assertIn(f'list: {listing}', second)
        self.assertEqual(listing.read_text().splitlines(), [str(self.tree / 'libA.dylib')])
        # The new build is signed fresh, never replaced by the older cached copy.
        self.assertEqual((self.tree / 'libB.dylib').read_bytes(), MACHO + b'build 2' + MARK)

    def test_list_is_cleared_when_nothing_is_restored(self):
        self.install('libA.dylib', b'build 1')
        self.sign()
        self.install('libA.dylib', b'build 1')
        self.sign()
        listing = self.restored_list()
        self.assertIsNotNone(listing)

        self.install('libA.dylib', b'build 2')
        output = self.sign()
        self.assertIn('restored=0', output)
        self.assertFalse(listing.exists())
        self.assertNotIn('list:', output)

    def test_list_is_cleared_when_the_cache_is_off(self):
        for flag in ('--no-cache', '--force'):
            with self.subTest(flag=flag):
                self.install('libA.dylib', b'build 1')
                self.sign()
                self.install('libA.dylib', b'build 1')
                self.sign()
                listing = self.restored_list()
                self.assertIsNotNone(listing)

                self.install('libA.dylib', b'build 1')
                output = self.sign(flag)
                self.assertIn('restored=0', output)
                self.assertFalse(listing.exists())


if __name__ == '__main__':
    unittest.main()
