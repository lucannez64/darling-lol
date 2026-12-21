"""Short kernel delays must spin, as XNU does, instead of blocking.

`ml_delay_should_spin` always said no, so `delay()` blocked the microthread.
XNU spins for delays under 10 microseconds. Its callers back off from a
contended lock that way while holding state that blocking would break:
`clear_wait_internal` can run on the very thread whose wait it is clearing,
and blocking there replaced that thread's wait. Backport of upstream
darlingserver e20b832.
"""
from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file, patched_text  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]
PATCH = patch_file('darlingserver')


def new_side(path):
    """`path` as built. #412: upstream darlingserver aca01f82 carries this fix
    (duct-tape/src/stubs.c ml_delay_should_spin), so read the pinned file with the darlingserver
    queue applied."""
    return patched_text('darlingserver', path)


class DelaySpinTests(unittest.TestCase):
    def test_delays_under_ten_microseconds_spin(self):
        text = new_side('duct-tape/src/stubs.c')
        start = text.index('boolean_t ml_delay_should_spin(uint64_t interval) {')
        body = text[start:text.index('\n};', start)]
        self.assertNotIn('return FALSE;', body)
        self.assertIn('nanoseconds_to_absolutetime(10 * NSEC_PER_USEC, &threshold);', body)
        self.assertIn('return interval < threshold;', body)


if __name__ == '__main__':
    unittest.main()
