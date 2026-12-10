"""EVFILT_READ must read a socket's FIONREAD count as an int.

FIONREAD stores an int, but copyout passed the 64-bit `dst->data`, which still
held the data given at registration. Only its low half was overwritten, so the
reported byte count could be huge, and a zero count (end of file) went
unnoticed when the upper half was not zero. Backport of upstream
darling-libkqueue 38b08e2.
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


class FionreadIntTests(unittest.TestCase):
    def test_count_goes_through_an_int(self):
        text = new_side('src/linux/read.c')
        self.assertNotIn('ioctl(dst->ident, FIONREAD, &dst->data)', text)
        start = text.index('if (ioctl(dst->ident, FIONREAD, &avail) < 0) {')
        self.assertIn('int avail;', text[:start])
        self.assertRegex(text[start:], r'dst->data = avail;\s*if \(avail == 0\)\s*dst->flags \|= EV_EOF;')


if __name__ == '__main__':
    unittest.main()
