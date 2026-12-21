"""EVFILT_USER copyout must never block on its eventfd with the kqueue locked.

Copyout consumes a triggered user event by lowering (reading) its eventfd; our
Chromium change does that for every returned user knote. The eventfd was
blocking, so when two threads waiting on the same kqueue woke for one trigger,
the second read the already lowered eventfd and slept there holding the kqueue
lock. Triggering the event again needs that lock: the kqueue deadlocked. The
eventfd is now nonblocking, and a copyout that finds it already lowered drops
the event. Port of upstream darling-libkqueue 9f762df.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

USER_C = 'src/linux/user.c'


def new_side(path):
    """`path` as built. #412: upstream carries this libkqueue change, so darling-lol no longer patches it
    and the file is read at the submodule revision the pinned Darling superproject records."""
    return patched_text('libkqueue', path)


class UserEventNonblockingTests(unittest.TestCase):
    def setUp(self):
        self.text = new_side(USER_C)

    def test_eventfd_is_created_nonblocking(self):
        self.assertIn('evfd = eventfd(0, EFD_NONBLOCK);', self.text)
        self.assertNotIn('evfd = eventfd(0, 0);', self.text)

    def test_lower_reports_an_already_lowered_eventfd(self):
        start = self.text.index('eventfd_lower(int evfd)')
        body = self.text[start:self.text.index('\n}', start)]
        self.assertRegex(body, r'if \(errno == EAGAIN\)\s*return \(0\);')
        self.assertIn('while (n < 0 && errno == EINTR);', body)
        self.assertIn('return (1);', body)

    def test_copyout_drops_an_event_another_thread_consumed(self):
        start = self.text.index('int rv = eventfd_lower(src->kdata.kn_eventfd);')
        rest = self.text[start:]
        drop = rest.index('dst->filter = EVFILT_DROP;')
        self.assertLess(rest.index('if (rv == 0) {'), drop)
        self.assertLess(drop, rest.index('src->kev.fflags &= ~NOTE_TRIGGER;'))


if __name__ == '__main__':
    unittest.main()
