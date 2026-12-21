"""EVFILT_TIMER copyout must never block on its timerfd with the kqueue locked.

When two threads waiting on one kqueue woke for the same timer expiration, the
second read the timerfd after the first had reset it and slept until the next
expiration with the kqueue lock held: a whole period for a repeating timer,
forever for a one-shot one. The timerfd is now nonblocking, and a copyout that
finds nothing expired drops the event. Port of upstream darling-libkqueue
b0c901f.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

TIMER_C = 'src/linux/timer.c'


def new_side(path):
    """`path` as built. #412: upstream carries this libkqueue change, so darling-lol no longer patches it
    and the file is read at the submodule revision the pinned Darling superproject records."""
    return patched_text('libkqueue', path)


class TimerNonblockingTests(unittest.TestCase):
    def setUp(self):
        self.text = new_side(TIMER_C)

    def test_timerfd_is_created_nonblocking(self):
        # Upstream later picks the clock per timer (timer_linux_clock); the descriptor stays nonblocking.
        self.assertRegex(self.text, r'tfd = timerfd_create\([^;]*, TFD_NONBLOCK\);')
        self.assertNotRegex(self.text, r'timerfd_create\([^;]*, 0\);')

    def test_copyout_drops_an_expiration_another_thread_consumed(self):
        start = self.text.index('n = read(src->data.pfd, &expired, sizeof(expired));')
        rest = self.text[start:]
        self.assertRegex(rest, r'\} while \(n < 0 && errno == EINTR\);\s*if \(n < 0 && errno == EAGAIN\) \{')
        drop = rest.index('dst->filter = EVFILT_DROP;')
        self.assertLess(drop, rest.index('if (n != sizeof(expired)) {'))


if __name__ == '__main__':
    unittest.main()
