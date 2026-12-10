"""objc lock debugging must be opt-in, not follow DEBUG.

Darling's default build keeps DEBUG on (CMAKE_BUILD_TYPE stays empty because
Release breaks the objc4 debug macros). objc-os.h turned LOCKDEBUG on with
DEBUG, so every side-table spinlock taken by a retain or release recorded
itself in a lock-debug hash table, with a malloc per acquisition. LOCKDEBUG now
also needs -DDARLING_OBJC_LOCKDEBUG. darling-lol backported upstream
darling-objc4 efffe2c; #412: it is in the ecc27af9 pin, so this reads the file as
the objc4 patch leaves it.
"""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OS_H = 'runtime/objc-os.h'


def new_side(path):
    return patched_text('objc4', path)


class ObjcLockDebugOptInTests(unittest.TestCase):
    def test_lockdebug_needs_the_darling_opt_in(self):
        text = new_side(OS_H)
        self.assertRegex(
            text,
            r'#if DEBUG && defined\(DARLING_OBJC_LOCKDEBUG\)\n#\s+define LOCKDEBUG 1\n#else\n#\s+define LOCKDEBUG 0',
        )
        self.assertNotRegex(text, r'#if DEBUG\n#\s+define LOCKDEBUG 1')

    def test_no_patch_turns_the_opt_in_on(self):
        for patch in sorted((ROOT / 'patches').rglob('*.patch')):
            added = [line for line in patch.read_text(errors='replace').splitlines()
                     if line.startswith('+') and not line.startswith('+++')]
            for line in added:
                code = line[1:].split('//', 1)[0]
                if code.lstrip().startswith(('*', '/*')):
                    continue
                self.assertFalse(
                    re.search(r'(-D|define\s+)DARLING_OBJC_LOCKDEBUG', code),
                    f'{patch.name} enables DARLING_OBJC_LOCKDEBUG: {line}',
                )


if __name__ == '__main__':
    unittest.main()
