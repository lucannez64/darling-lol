"""Check the AppKit accessibility constant the League client reads.

darling-lol carried it until upstream darling-cocotron added it (pinned since
df012cca6); the check now reads the patched source instead of the patch.
"""

import unittest

import test_runtime_compatibility as sources


class AppKitAccessibilityChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_full_screen_button_uses_macos_attribute_name(self):
        expected = {
            'AppKit/include/AppKit/NSAccessibilityConstants.h':
                'APPKIT_EXPORT NSAccessibilityAttributeName const NSAccessibilityFullScreenButtonAttribute;\n',
            'AppKit/NSAccessibility.m':
                'NSString *const NSAccessibilityFullScreenButtonAttribute =\n'
                '        @"AXFullScreenButton";\n',
        }
        for path, declared in expected.items():
            with self.subTest(path=path):
                self.assertIn(declared, self.patched('cocotron', path))


if __name__ == '__main__':
    unittest.main()
