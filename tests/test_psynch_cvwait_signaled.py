"""A condition wait that a signal already consumed must still drop the mutex.

`_psynch_cvwait` returned EINVAL when the S (signal) sequence of the condition
variable had already caught up with the L (lock) sequence of the wait. It
returned before releasing the mutex, so the caller kept holding it and every
other thread that needed that mutex blocked forever. It now drops the mutex as
the normal wait path does and reports a completed wakeup. darling-lol carried
this as a backport of darlingserver b81eb72; since the #412 rebase the pinned
upstream (aca01f82, through merge d8c336d) has the same code, so this checks
the source as built.
"""
from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

SYNCH = 'duct-tape/pthread/kern_synch.c'


def new_side(path):
    """`path` as built: the pinned upstream file with the darlingserver queue applied."""
    return patched_text('darlingserver', path)


class SignaledCondWaitTests(unittest.TestCase):
    def setUp(self):
        text = new_side(SYNCH)
        start = text.index('if (is_seqhigher_eq(csgen, lockseq) != 0) {')
        self.branch = text[start:text.index('PTHREAD_TRACE(psynch_cvar_kwait | DBG_FUNC_START', start)]

    def test_already_signaled_wait_drops_the_mutex(self):
        self.assertIn('_psynch_mutexdrop(NULL, mutex, mgen, ugen, 0, flags,', self.branch)
        self.assertIn('if (mutex != 0) {', self.branch)

    def test_already_signaled_wait_reports_a_wakeup_not_einval(self):
        self.assertNotIn('return EINVAL;', self.branch)
        self.assertRegex(self.branch, r'\*retval = 0;\s*return 0;')


if __name__ == '__main__':
    unittest.main()
