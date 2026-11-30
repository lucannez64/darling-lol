"""dc-codesign takes its OpenSSL flags from pkg-config (issue #383).

The Nix FHS compiler does not search /usr/include, so a build that only links
-lcrypto cannot find openssl/evp.h there. These checks dry-run make with a stub
pkg-config; nothing is compiled.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAKEFILE_DIR = ROOT / 'tools/dc-codesign'


@unittest.skipUnless(shutil.which('make'), 'make not available')
class DcCodesignMakefileTests(unittest.TestCase):
    def dry_run(self, *args):
        env = {k: v for k, v in os.environ.items()
               if k not in {'CFLAGS', 'CPPFLAGS', 'LDLIBS', 'PKG_CONFIG'}}
        result = subprocess.run(
            ['make', '-s', '-n', '-B', '-C', str(MAKEFILE_DIR), *args],
            capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def stub_pkg_config(self, folder):
        stub = Path(folder) / 'pkg-config'
        stub.write_text('#!/bin/sh\n'
                        'case "$1" in\n'
                        '  --cflags) echo "-I/stub/openssl/include";;\n'
                        '  --libs) echo "-L/stub/openssl/lib -lcrypto";;\n'
                        'esac\n')
        stub.chmod(0o755)
        return stub

    def test_builds_use_pkg_config_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            stub = self.stub_pkg_config(folder)
            for target in ['dc-codesign', 'dc-parse-fuzz']:
                commands = self.dry_run(f'PKG_CONFIG={stub}', target)
                self.assertIn('-I/stub/openssl/include', commands)
                self.assertIn('-L/stub/openssl/lib -lcrypto', commands)

    def test_falls_back_to_lcrypto_without_pkg_config(self):
        commands = self.dry_run('PKG_CONFIG=/nonexistent/pkg-config', 'dc-codesign')
        self.assertIn('-lcrypto', commands)
        self.assertNotIn('-I/', commands)

    def test_explicit_ldlibs_still_wins(self):
        commands = self.dry_run('LDLIBS=-lmycrypto', 'dc-codesign')
        self.assertIn('-lmycrypto', commands)


if __name__ == '__main__':
    unittest.main()
