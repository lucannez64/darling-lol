"""ensure-appkit-preferences.py: the guest user's org.darlinghq.AppKit settings.

Upstream Darling AppKit (cocotron df012cca6) keeps Control+C/V/X as Command
(DarlingDisplay ControlKeyActsAsCommand) and pointer confinement to fullscreen
windows (X11Display ConfinePointerToFullscreenWindows) behind user settings
that are off when unset; darling-lol's AppKit had both on before ecc27af9.
"""
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest

from patch_sources import patched_text

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/ensure-appkit-preferences.py'
LAUNCHER = ROOT / 'tools/run-riot-client.sh'
BOTH = {'ControlKeyActsAsCommand': True, 'ConfinePointerToFullscreenWindows': True}


class EnsureAppKitPreferences(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / 'Users/user'
        self.domain = self.home / 'Library/Preferences/org.darlinghq.AppKit.plist'

    def run_tool(self, *args):
        env = {'PATH': os.environ['PATH']}
        return subprocess.run([sys.executable, str(TOOL), *args], env=env,
                              capture_output=True, text=True)

    def read(self):
        with self.domain.open('rb') as handle:
            return plistlib.load(handle)

    def test_a_new_domain_gets_both_settings(self):
        result = self.run_tool(str(self.home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(), BOTH)
        self.assertEqual(stat.S_IMODE(self.domain.stat().st_mode), 0o600)
        self.assertIn('ConfinePointerToFullscreenWindows, ControlKeyActsAsCommand', result.stdout)
        self.assertEqual(self.run_tool(str(self.home)).stdout, '')   # nothing missing: no rewrite

    def test_values_set_by_hand_and_other_keys_are_kept(self):
        self.domain.parent.mkdir(parents=True)
        self.domain.write_bytes(plistlib.dumps(
            {'ControlKeyActsAsCommand': False, 'DesktopFileChooser': True}, fmt=plistlib.FMT_BINARY))
        result = self.run_tool(str(self.home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(), {'ControlKeyActsAsCommand': False, 'DesktopFileChooser': True,
                                       'ConfinePointerToFullscreenWindows': True})
        self.assertNotIn('ControlKeyActsAsCommand', result.stdout)

    def test_an_unreadable_domain_is_left_alone(self):
        self.domain.parent.mkdir(parents=True)
        self.domain.write_bytes(b'not a plist')
        result = self.run_tool(str(self.home))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('left alone', result.stderr)
        self.assertEqual(self.domain.read_bytes(), b'not a plist')

    def test_usage_without_a_home(self):
        result = self.run_tool()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('usage: ensure-appkit-preferences.py GUEST_HOME', result.stderr)

    def test_the_launcher_writes_them_before_the_guest_starts(self):
        launcher = LAUNCHER.read_text()
        call = launcher.index('python3 "$runner_dir/ensure-appkit-preferences.py" "$guest_home" ||')
        self.assertLess(launcher.index('. "$runner_dir/runtime-paths.sh"'), call)
        self.assertLess(call, launcher.index('exec python3 "$runner_dir/session-supervisor.py"'))

    def test_appkit_reads_the_keys_from_this_domain(self):
        display = patched_text('cocotron', 'AppKit/DarlingDisplay.m')
        self.assertIn('key, CFSTR("org.darlinghq.AppKit"), &valid);', display)
        self.assertIn('appKitPreference: CFSTR("ControlKeyActsAsCommand")', display)
        x11 = patched_text('cocotron', 'AppKit/X11.backend/X11Display.m')
        self.assertIn('appKitPreference: CFSTR("ConfinePointerToFullscreenWindows")', x11)


if __name__ == '__main__':
    unittest.main()
