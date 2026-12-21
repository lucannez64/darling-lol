"""Check that fixed-size windows resize under Mutter and keypad keys carry the numeric pad flag.

darling-lol PR #411 fixed both; upstream darling-cocotron carries the fixes in
its own form (pinned since df012cca6), so the checks read upstream's code.
"""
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
        record = method.index('_frame = frame;')
        hints = method.index('[self updateSizeHints: _styleMask];')
        resize = method.index('[_cgsWindow setToplevelFrame: NSRectToCGRect(cocoaFrame)];')
        self.assertLess(record, hints)
        self.assertLess(hints, resize)
        self.assertEqual(method.count('setToplevelFrame:'), 1)
        # A fixed-size window hints its (new) frame size as both limits.
        self.assertIn('minimum = maximum = _frame.size;', body(source, '- (void) updateSizeHints: (NSUInteger) mask'))


class KeypadFlagChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_keypad_keys_set_the_numeric_pad_flag(self):
        # The flag belongs to the key code (keypad keys and arrows), as on macOS.
        events = self.patched('cocotron', 'CoreGraphics/CGEvent.m')
        classes = events.split('static uint32_t keyClassFlags(CGKeyCode key)\n{', 1)[1].split('\n}', 1)[0]
        keypad = classes.split('return kCGEventFlagMaskNumericPad;', 1)[0]
        for code in ('65', '67', '69', '75', '76', '78', '81', '82', '83', '89', '91', '92'):
            self.assertIn(f'case {code}:', keypad)
        keyboard = self.patched('cocotron', 'CoreGraphics/X11.backend/CGSX11Keyboard.m')
        self.assertIn('flags |= CGEventGetFlags(event) & kCGEventFlagMaskNumericPad;', keyboard)


if __name__ == '__main__':
    unittest.main()
