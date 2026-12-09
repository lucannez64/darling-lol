"""Check the AppKit accessibility constant added by the Cocotron patch."""

from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]


class AppKitAccessibilityChecks(unittest.TestCase):
    def test_full_screen_button_uses_macos_attribute_name(self):
        patch = patch_file('cocotron').read_text()
        expected = {
            'AppKit/include/AppKit/NSAccessibilityConstants.h':
                '+APPKIT_EXPORT NSString *const NSAccessibilityFullScreenButtonAttribute;\n',
            'AppKit/NSAccessibility.m':
                '+NSString *const NSAccessibilityFullScreenButtonAttribute =\n'
                '+        @"AXFullScreenButton";\n',
        }
        for path, added in expected.items():
            with self.subTest(path=path):
                _, _, section = patch.partition(f'diff --git a/{path} b/{path}\n')
                self.assertIn(added, section.split('\ndiff --git ', 1)[0])


if __name__ == '__main__':
    unittest.main()
