"""A persistent S > L state must not make every condition signal fail.

`_pthread_psynch_cond_signal` treats a snapshot whose S (signal) count is
above its L (lock) count as a race with a waiter still publishing a newer L:
it yields and retries. After 8192 retries it returned EAGAIN, so a state that
never resolved made every later signal on that condition variable fail the
same way, and its waiters were never woken. It now repairs the S count with
an atomic compare-and-swap of both words and retries. Backport of upstream
darling-libpthread b60b2cd.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402



def new_side(path):
    """`path` as built. #412: upstream carries this libpthread change, so darling-lol no longer patches it
    and the file is read at the submodule revision the pinned Darling superproject records."""
    return patched_text('libpthread', path)


class CondSignalRepairTests(unittest.TestCase):
    def test_exhausted_retries_repair_the_signal_count(self):
        text = new_side('src/pthread_cond.c')
        start = text.index('if (retry_count > 8192) {')
        branch = text[start:text.index('} else if (is_seqhigher((ucntval', start)]
        self.assertNotIn('return EAGAIN;', branch)
        self.assertIn('(lcntval & PTHRW_COUNT_MASK);', branch)
        self.assertIn('os_atomic_cmpxchg(c_lsseqaddr, old_ls, new_ls, seq_cst);', branch)
        self.assertRegex(branch, r'retry_count = 0;.*retry = true;\s*continue;'.replace('.*', r'[\s\S]*'))


if __name__ == '__main__':
    unittest.main()
