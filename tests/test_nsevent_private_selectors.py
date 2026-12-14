"""Check private AppKit NSEvent selectors expected by macOS callers."""

from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]


class NSEventPrivateSelectorChecks(unittest.TestCase):
    def test_nsevent_exposes_delayed_event_and_cgevent_init_selectors(self):
        patch = patch_file('cocotron').read_text()
        _, _, section = patch.partition(
            'diff --git a/AppKit/NSEvent.subproj/NSEvent.m '
            'b/AppKit/NSEvent.subproj/NSEvent.m\n'
        )
        body = section.split('\ndiff --git ', 1)[0]
        self.assertIn(
            '++ (NSEvent *) _delayedEventMatchingMask: (NSEventMask) mask pull: (BOOL) pull {',
            body,
        )
        self.assertIn(
            '+- (instancetype) _initWithCGEvent: (void *) cgEvent eventRef: (void *) eventRef {',
            body,
        )


if __name__ == '__main__':
    unittest.main()
