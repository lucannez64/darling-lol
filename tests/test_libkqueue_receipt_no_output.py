"""A successful EV_RECEIPT change must not fail for lack of output space.

When the event list was full or absent, kevent() returned -1 for a change that
had succeeded, with whatever errno was left over, and stopped applying the
remaining changes. A successful receipt needs output space only to be
reported, so the remaining changes are now applied; real registration errors
still fail, with their own errno. Backport of upstream darling-libkqueue
3813b45.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402



def new_side(path):
    """`path` as built. #412: upstream carries this libkqueue change, so darling-lol no longer patches it
    and the file is read at the submodule revision the pinned Darling superproject records."""
    return patched_text('libkqueue', path)


class ReceiptWithoutOutputTests(unittest.TestCase):
    def test_only_failed_changes_return_an_error(self):
        text = new_side('src/common/kevent.c')
        self.assertRegex(
            text,
            r'nret\+\+;\s*\} else if \(status != 0\) \{\s*errno = status;\s*return \(-1\);\s*\}',
        )


if __name__ == '__main__':
    unittest.main()
