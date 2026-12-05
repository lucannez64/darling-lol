"""Check that fixed-size windows resize under Mutter and keypad keys carry the numeric pad flag."""
import unittest
import test_runtime_compatibility as sources


def body(source, signature):
    return source.split(signature + ' {', 1)[1].split('\n}', 1)[0]


class FixedSizeResizeChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_size_hints_are_refreshed_before_the_resize_request(self):
        # Mutter checks XMoveResizeWindow against the current WM_NORMAL_HINTS,
        # so fixed min/max hints must already carry the new size.
        source = self.patched('cocotron', 'AppKit/X11.backend/X11Window.m')
        method = body(source, '- (void) setFrame: (O2Rect) frame')
        hints = method.index('XSetWMSizeHints(_display, _window, &hints, XA_WM_NORMAL_HINTS);')
        resize = method.index('XMoveResizeWindow(_display, _window, frame.origin.x, frame.origin.y,')
        self.assertLess(hints, resize)
        self.assertEqual(method.count('XMoveResizeWindow('), 1)


class KeypadFlagChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_keypad_keysyms_set_the_numeric_pad_flag(self):
        source = self.patched('cocotron', 'AppKit/X11.backend/X11Display.m')
        method = body(source, '- (void) postKeyEventDown: (BOOL) down keyCode: (unsigned int) keyCode keySym: (KeySym) keySym\n'
                              '                     utf8: (const char *) utf8 modifierFlags: (NSEventModifierFlags) modifierFlags\n'
                              '                 location: (NSPoint) location isARepeat: (BOOL) isARepeat window: (id) delegate')
        self.assertIn('if (keySym >= XK_KP_Space && keySym <= XK_KP_Equal)\n        modifierFlags |= NSNumericPadKeyMask;', method)
        # The flag must be set before the Control-to-Command remap reads the flags.
        self.assertLess(method.index('NSNumericPadKeyMask'), method.index('NSControlKeyMask'))


if __name__ == '__main__':
    unittest.main()
