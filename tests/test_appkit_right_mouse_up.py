"""Check that NSWindow keeps separate press locations for the left and right buttons.

With one shared location, whichever button went up first reset it to NaN, so the other
button's release hit-tested NaN and never reached a view: the button released last stayed
pressed in the game (camera following the cursor, character running).
"""
import unittest
import test_runtime_compatibility as sources


def case_body(source, label):
    """Statements of one `case` label in the main event switch of -[NSWindow sendEvent:], up to its break.

    sendEvent: also has a toolbar sub-switch with its own `case NSLeftMouseUp:`, so take the
    last label: the main switch comes after it.
    """
    method = source.split('- (void) sendEvent: (NSEvent *) event {', 1)[1]
    return method.split('case ' + label + ':')[-1].split('break;', 1)[0]


class RightMouseUpChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def setUp(self):
        self.window = self.patched('cocotron', 'AppKit/NSWindow.m')
        self.header = self.patched('cocotron', 'AppKit/include/AppKit/NSWindow.h')

    def test_right_button_has_its_own_press_location(self):
        self.assertIn('NSPoint _mouseDownLocationInWindow;', self.header)
        self.assertIn('NSPoint _rightMouseDownLocationInWindow;', self.header)

    def test_right_button_events_use_only_the_right_location(self):
        for label in ('NSRightMouseUp', 'NSRightMouseDragged'):
            body = case_body(self.window, label)
            self.assertIn('_rightMouseDownLocationInWindow', body, label)
            self.assertNotIn('_mouseDownLocationInWindow', body.replace('_rightMouseDownLocationInWindow', ''), label)
        down = case_body(self.window, 'NSRightMouseDown')
        self.assertIn('_rightMouseDownLocationInWindow = [event locationInWindow]', down)
        self.assertNotIn('_mouseDownLocationInWindow', down.replace('_rightMouseDownLocationInWindow', ''))

    def test_left_button_events_never_touch_the_right_location(self):
        for label in ('NSLeftMouseUp', 'NSLeftMouseDragged'):
            self.assertNotIn('_rightMouseDownLocationInWindow', case_body(self.window, label), label)

    def test_releasing_one_button_does_not_reset_the_other(self):
        """Each button only resets its own location, so the second release still finds a view."""
        left_up = case_body(self.window, 'NSLeftMouseUp')
        right_up = case_body(self.window, 'NSRightMouseUp')
        self.assertIn('_mouseDownLocationInWindow = NSMakePoint(NAN, NAN)', left_up)
        self.assertNotIn('_rightMouseDownLocationInWindow = NSMakePoint', left_up)
        self.assertIn('_rightMouseDownLocationInWindow = NSMakePoint(NAN, NAN)', right_up)
        self.assertNotIn('\n        _mouseDownLocationInWindow = NSMakePoint', right_up)


if __name__ == '__main__':
    unittest.main()
