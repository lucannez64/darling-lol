"""Guard League's Krisp voice noise suppression preference on non-Intel CPUs (issue #443)."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/krisp-voice-guard.py'
LAUNCHER = ROOT / 'tools/run-riot-client.sh'
SH = shutil.which('sh')

SPEC = importlib.util.spec_from_file_location('krisp_voice_guard', SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

AMD_CPUINFO = (
    'processor\t: 0\n'
    'vendor_id\t: AuthenticAMD\n'
    'cpu family\t: 25\n'
    'model name\t: AMD Ryzen 7 7800X3D 8-Core Processor\n'
)
INTEL_CPUINFO = (
    'processor\t: 0\n'
    'vendor_id\t: GenuineIntel\n'
    'cpu family\t: 6\n'
    'model name\t: Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz\n'
)


class CpuVendorDetectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cpuinfo = Path(self.temp.name) / 'cpuinfo'

    def test_detects_amd_and_other_non_intel_vendors(self):
        self.cpuinfo.write_text(AMD_CPUINFO)
        self.assertEqual(guard.cpu_vendor(self.cpuinfo), 'AuthenticAMD')
        self.assertTrue(guard.is_non_intel_cpu(self.cpuinfo))

        self.cpuinfo.write_text('processor\t: 0\nvendor_id\t: HygonGenuine\n')
        self.assertEqual(guard.cpu_vendor(self.cpuinfo), 'HygonGenuine')
        self.assertTrue(guard.is_non_intel_cpu(self.cpuinfo))

    def test_detects_genuine_intel(self):
        self.cpuinfo.write_text(INTEL_CPUINFO)
        self.assertEqual(guard.cpu_vendor(self.cpuinfo), 'GenuineIntel')
        self.assertFalse(guard.is_non_intel_cpu(self.cpuinfo))

    def test_missing_unreadable_or_vendorless_cpuinfo_fails_open(self):
        missing = Path(self.temp.name) / 'no-such-cpuinfo'
        self.assertEqual(guard.cpu_vendor(missing), '')
        self.assertFalse(guard.is_non_intel_cpu(missing))

        # A directory triggers OSError on read, simulating unreadable /proc/cpuinfo.
        unreadable = Path(self.temp.name) / 'unreadable'
        unreadable.mkdir()
        self.assertEqual(guard.cpu_vendor(unreadable), '')
        self.assertFalse(guard.is_non_intel_cpu(unreadable))

        self.cpuinfo.write_text('processor\t: 0\nHardware\t: Generic ARM\n')
        self.assertEqual(guard.cpu_vendor(self.cpuinfo), '')
        self.assertFalse(guard.is_non_intel_cpu(self.cpuinfo))

        with patch.object(Path, 'read_text', side_effect=PermissionError('denied')):
            self.assertEqual(guard.cpu_vendor(self.cpuinfo), '')
            self.assertFalse(guard.is_non_intel_cpu(self.cpuinfo))


class YamlRewriteTests(unittest.TestCase):
    def test_preserves_crlf_and_exact_indentation(self):
        before = (
            'lol-premade-voice:\r\n'
            '    data:\r\n'
            '        autoJoin: true\r\n'
            '        noiseSuppressionEnabled: true\r\n'
            '        voiceActivityThreshold: -50\r\n'
            '    schemaVersion: 2\r\n'
            'lol-user-experience:\r\n'
            '    data:\r\n'
            '        potatoModeEnabled: true\r\n'
        )
        expected = before.replace(
            '        noiseSuppressionEnabled: true\r\n',
            '        noiseSuppressionEnabled: false\r\n',
        )
        self.assertIs(guard.noise_suppression_enabled_in_text(before), True)
        after, changed = guard.disable_noise_suppression_text(before)
        self.assertTrue(changed)
        self.assertEqual(after, expected)
        self.assertIs(guard.noise_suppression_enabled_in_text(after), False)

    def test_preserves_lf_inline_comments_and_other_indent_widths(self):
        before = (
            'lol-premade-voice:\n'
            '  schemaVersion: 2\n'
            '  data:\n'
            '    inputMode: "voiceActivity"\n'
            '    noiseSuppressionEnabled:   "true"  # krisp\n'
        )
        expected = (
            'lol-premade-voice:\n'
            '  schemaVersion: 2\n'
            '  data:\n'
            '    inputMode: "voiceActivity"\n'
            '    noiseSuppressionEnabled:   false  # krisp\n'
        )
        after, changed = guard.disable_noise_suppression_text(before)
        self.assertTrue(changed)
        self.assertEqual(after, expected)

    def test_preserves_bom_utf8_and_missing_final_newline(self):
        before = (
            '\ufefflol-premade-voice:\n'
            '    data:\n'
            '        inputDevice: "Micrófono USB"\n'
            '        noiseSuppressionEnabled: True'
        )
        after, changed = guard.disable_noise_suppression_text(before)
        self.assertTrue(changed)
        self.assertEqual(
            after,
            '\ufefflol-premade-voice:\n'
            '    data:\n'
            '        inputDevice: "Micrófono USB"\n'
            '        noiseSuppressionEnabled: false',
        )

    def test_scoped_strictly_to_lol_premade_voice_data(self):
        before = (
            'noiseSuppressionEnabled: true\n'
            'other-section:\n'
            '    data:\n'
            '        noiseSuppressionEnabled: true\n'
            'lol-premade-voice:\n'
            '    noiseSuppressionEnabled: true\n'
            '    meta:\n'
            '        data:\n'
            '            noiseSuppressionEnabled: true\n'
            '    data:\n'
            '        # noiseSuppressionEnabled: true\n'
            '        noiseSuppressionEnabledV2: true\n'
            '        nested:\n'
            '            noiseSuppressionEnabled: true\n'
            '        noiseSuppressionEnabled: true\n'
            '    after:\n'
            '        noiseSuppressionEnabled: true\n'
            'lol-user-experience:\n'
            '    data:\n'
            '        noiseSuppressionEnabled: true\n'
        )
        after, changed = guard.disable_noise_suppression_text(before)
        self.assertTrue(changed)
        lines_before = before.splitlines()
        lines_after = after.splitlines()
        diffs = [
            (i, old, new)
            for i, (old, new) in enumerate(zip(lines_before, lines_after))
            if old != new
        ]
        self.assertEqual(
            diffs,
            [(14, '        noiseSuppressionEnabled: true', '        noiseSuppressionEnabled: false')],
        )

    def test_ignores_duplicate_when_effective_value_is_false(self):
        text = (
            'lol-premade-voice:\n'
            '    data:\n'
            '        noiseSuppressionEnabled: true\n'
            '        noiseSuppressionEnabled: false\n'
        )
        self.assertIs(guard.noise_suppression_enabled_in_text(text), False)
        after, changed = guard.disable_noise_suppression_text(text)
        self.assertFalse(changed)
        self.assertEqual(after, text)

    def test_noop_for_false_missing_section_or_malformed_values(self):
        cases = [
            '',
            'lol-user-experience:\n    data:\n        potatoModeEnabled: true\n',
            'lol-premade-voice: {}\n',
            'lol-premade-voice:\n    data: {}\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: false\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: "false"\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled:\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: maybe\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: "true\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: true#junk\n',
            'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled:true\n',
            'lol-premade-voice:\n    other:\n        noiseSuppressionEnabled: true\n',
        ]
        for text in cases:
            with self.subTest(text=text):
                after, changed = guard.disable_noise_suppression_text(text)
                self.assertFalse(changed)
                self.assertEqual(after, text)


class GuardFileAndCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / 'prefix'
        self.pref = guard.preferences_path(self.prefix)
        self.pref.parent.mkdir(parents=True)
        self.cpuinfo = self.root / 'cpuinfo'
        self.cpuinfo.write_text(AMD_CPUINFO)

    def write_pref(self, content, mode=0o640):
        self.pref.write_bytes(content)
        os.chmod(self.pref, mode)

    def test_rewrites_on_amd_atomically_and_is_idempotent(self):
        original = (
            b'lol-premade-voice:\r\n'
            b'    data:\r\n'
            b'        noiseSuppressionEnabled: true\r\n'
        )
        self.write_pref(original, mode=0o640)
        original_inode = self.pref.stat().st_ino

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc = guard.main(
                ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(
            self.pref.read_bytes(),
            original.replace(b'true', b'false'),
        )
        self.assertEqual(self.pref.stat().st_mode & 0o777, 0o640)
        # os.replace installs a new file atomically and leaves no temp files behind.
        self.assertNotEqual(self.pref.stat().st_ino, original_inode)
        self.assertEqual(list(self.pref.parent.iterdir()), [self.pref])
        notice = stderr.getvalue()
        self.assertEqual(len(notice.splitlines()), 1)
        self.assertIn('AuthenticAMD', notice)
        self.assertIn('RCLOL_KRISP_VOICE_GUARD=0', notice)

        # Second run is a no-op and does not rewrite the file.
        second_inode = self.pref.stat().st_ino
        stderr2 = io.StringIO()
        with contextlib.redirect_stderr(stderr2):
            rc2 = guard.main(
                ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
                env={},
            )
        self.assertEqual(rc2, 0)
        self.assertEqual(stderr2.getvalue(), '')
        self.assertEqual(self.pref.stat().st_ino, second_inode)

    def test_intel_cpu_leaves_preferences_untouched(self):
        self.cpuinfo.write_text(INTEL_CPUINFO)
        original = b'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: true\n'
        self.write_pref(original)
        inode = self.pref.stat().st_ino
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc = guard.main(
                ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(stderr.getvalue(), '')
        self.assertEqual(self.pref.read_bytes(), original)
        self.assertEqual(self.pref.stat().st_ino, inode)

    def test_opt_out_env_var_leaves_preferences_untouched(self):
        original = b'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: true\n'
        self.write_pref(original)
        inode = self.pref.stat().st_ino
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc = guard.main(
                ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
                env={'RCLOL_KRISP_VOICE_GUARD': '0'},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(stderr.getvalue(), '')
        self.assertEqual(self.pref.read_bytes(), original)
        self.assertEqual(self.pref.stat().st_ino, inode)

    def test_missing_unreadable_and_invalid_utf8_files_are_safe_noops(self):
        # Missing file
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc = guard.main(
                ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(stderr.getvalue(), '')
        self.assertFalse(self.pref.exists())

        # Invalid UTF-8 bytes
        bad = b'\xff\xfe\x00lol-premade-voice:\n'
        self.write_pref(bad)
        rc = guard.main(
            ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
            env={},
        )
        self.assertEqual(rc, 0)
        self.assertEqual(self.pref.read_bytes(), bad)

        # Unreadable file (simulated OSError on read_bytes)
        self.write_pref(b'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: true\n')
        with patch.object(Path, 'read_bytes', side_effect=PermissionError('denied')):
            changed, vendor = guard.guard_preferences(
                self.pref, cpuinfo_path=self.cpuinfo, env={})
        self.assertFalse(changed)
        self.assertEqual(vendor, 'AuthenticAMD')

    def test_atomic_write_failure_preserves_original_and_cleans_temp_file(self):
        original = b'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: true\n'
        self.write_pref(original)
        stderr = io.StringIO()
        with patch.object(os, 'replace', side_effect=OSError('disk full')), \
                contextlib.redirect_stderr(stderr):
            rc = guard.main(
                ['--prefix', str(self.prefix), '--cpuinfo', str(self.cpuinfo)],
                env={},
            )
        self.assertEqual(rc, 1)
        self.assertIn('could not update', stderr.getvalue())
        self.assertEqual(self.pref.read_bytes(), original)
        self.assertEqual(list(self.pref.parent.iterdir()), [self.pref])

    def test_symlink_target_is_updated_without_replacing_the_symlink(self):
        real_file = self.root / 'real-prefs.yaml'
        real_file.write_bytes(
            b'lol-premade-voice:\n    data:\n        noiseSuppressionEnabled: true\n'
        )
        self.pref.symlink_to(real_file)
        changed, vendor = guard.guard_preferences(
            self.pref, cpuinfo_path=self.cpuinfo, env={})
        self.assertTrue(changed)
        self.assertEqual(vendor, 'AuthenticAMD')
        self.assertTrue(self.pref.is_symlink())
        self.assertIn(b'noiseSuppressionEnabled: false', real_file.read_bytes())


class LauncherIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / 'prefix'
        self.pref = guard.preferences_path(self.prefix)
        self.pref.parent.mkdir(parents=True)
        self.cpuinfo = self.root / 'cpuinfo'
        self.cpuinfo.write_text(AMD_CPUINFO)

    def _guard_block(self):
        source = LAUNCHER.read_text()
        start = source.index('# On non-Intel CPUs, Krisp')
        end = source.index('# Opt-in automatic client-in-game handling.')
        return source[start:end]

    def _run_guard_block(self, **extra_env):
        script = self.root / 'guard-block.sh'
        script.write_text(
            'set -eu\n'
            f'runner_dir="{ROOT / "tools"}"\n'
            f'prefix_dir="{self.prefix}"\n'
            + self._guard_block()
        )
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
               'RCLOL_CPUINFO_PATH': str(self.cpuinfo)}
        env.update(extra_env)
        return subprocess.run(
            [SH, str(script)], env=env, capture_output=True, text=True, timeout=30
        )

    def test_launcher_invokes_guard_after_installed_client_check(self):
        source = LAUNCHER.read_text()
        self.assertLess(
            source.index('Riot Client is not installed in'),
            source.index('krisp-voice-guard.py'),
        )
        self.assertLess(
            source.index('krisp-voice-guard.py'),
            source.index('RCLOL_CLIENT_IN_GAME_TRICKS'),
        )

    def test_launcher_block_rewrites_on_amd_and_honors_opt_out_and_installer(self):
        raw = b'lol-premade-voice:\r\n    data:\r\n        noiseSuppressionEnabled: true\r\n'
        self.pref.write_bytes(raw)

        # Opt-out keeps the file untouched.
        result = self._run_guard_block(RCLOL_KRISP_VOICE_GUARD='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.pref.read_bytes(), raw)

        # First-time installer launch skips the guard.
        result = self._run_guard_block(RIOT_LAUNCHER_HOST='/tmp/installer')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.pref.read_bytes(), raw)

        # Default installed-client launch rewrites true -> false on AMD.
        result = self._run_guard_block()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.pref.read_bytes(), raw.replace(b'true', b'false'))
        self.assertIn('krisp-voice-guard:', result.stderr)


if __name__ == '__main__':
    unittest.main()
