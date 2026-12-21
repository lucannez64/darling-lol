"""Offline contract for -[NSView getRectsBeingDrawn:count:] with no opaque ancestor.

darling-lol PR #173 fixed this; upstream darling-cocotron carries the same fix
(pinned since df012cca6), so the checks read the patched source.
"""
import re
import unittest

import test_runtime_compatibility as sources

IMPLEMENTATION = 'AppKit/NSView.m'


class RectsBeingDrawnTests(unittest.TestCase):
    # opaqueAncestor returns nil when no view up the chain is opaque (an Electron
    # autofill popup); a message to nil writes nothing, so the out-parameters
    # must start empty or NSZoneCalloc gets a stack-garbage count.
    def source(self):
        return sources.CompatibilityChecks().patched('cocotron', IMPLEMENTATION)

    def test_ancestor_out_parameters_start_empty(self):
        source = self.source()
        self.assertEqual(source.count('const NSRect *ancestorRects = NULL;'), 2)
        self.assertEqual(source.count('NSInteger ancestorRectsCount = 0;'), 2)

    def test_count_is_ignored_when_no_rects_came_back(self):
        source = self.source()
        self.assertIn('_rectsBeingRedrawnCount = ancestorRects ? ancestorRectsCount : 0;', source)
        self.assertIn('if (ancestorRects == NULL)\n                    ancestorRectsCount = 0;', source)

    def test_ivar_is_no_longer_the_out_parameter(self):
        self.assertIsNone(re.search(r'count:\s*&(NS_EXTRA\(NSView, self\)->)?_rectsBeingRedrawnCount\]',
                                    self.source()))

    def test_ancestor_queries_are_kept(self):
        source = self.source()
        self.assertEqual(source.count('[opaqueAncestor getRectsBeingDrawn: &ancestorRects'), 2)
        self.assertEqual(source.count('count: &ancestorRectsCount];'), 2)


if __name__ == '__main__':
    unittest.main()
