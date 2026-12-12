"""Exercise the noninteractive shortcut wrapper without starting a container."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CreateDesktopEntryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='desktop wrapper ')
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.home = self.repo / 'home'
        self.home.mkdir()
        (self.repo / 'scripts').mkdir()
        shutil.copy2(ROOT / 'scripts/create-desktop-entry.sh', self.repo / 'scripts')
        (self.repo / 'scripts/configure.py').touch()
        tools = self.repo / 'build/runtime/tools'
        tools.mkdir(parents=True)
        (tools / 'desktop-entry.py').write_text('import json, sys\nprint(json.dumps(sys.argv[1:]))\n')

        self.bin = self.repo / 'bin'
        self.bin.mkdir()
        for name, body in {
            'toolbox': 'printf "toolbox should not start for shortcut creation\\n" >&2; exit 99',
            'distrobox': 'printf "distrobox should not start for shortcut creation\\n" >&2; exit 99',
            'podman': '[ "$1" = container ] && [ "$2" = exists ] && [ "$3" = -- ] && [ "$4" = my-box ]',
        }.items():
            script = self.bin / name
            script.write_text(f'#!/bin/sh\n{body}\n')
            script.chmod(0o755)

    def run_entry(self, *args, inside=False, name='', backend=''):
        env = {**os.environ, 'HOME': str(self.home),
               'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
               'DARLING_TOOLBOX_ENV': str(self.repo / 'missing-toolboxenv'),
               'DARLING_CONTAINER_ENV': str(self.repo / 'missing-containerenv'),
               'DARLING_LOL_TOOLBOX': '1' if inside else '0',
               'DARLING_LOL_TOOLBOX_NAME': name,
               'DARLING_LOL_TOOLBOX_BACKEND': backend,
               'DARLING_LOL_WINDOW_ENTRIES': '0'}
        env.pop('CONTAINER_ID', None)
        result = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh'), *args],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout), result.stderr

    def distrobox_toolboxenv(self):
        """distrobox-init creates /run/.toolboxenv inside every Distrobox."""
        toolboxenv = self.repo / 'toolboxenv'
        toolboxenv.write_text('')
        return toolboxenv

    def record_toolbox(self, name='my-box'):
        (self.repo / 'build/toolbox-container').write_text(name + '\n')

    def record_previous_entry(self):
        entry = self.home / '.local/share/applications/darling-launcher.desktop'
        entry.parent.mkdir(parents=True)
        entry.write_text('[Desktop Entry]\nExec=toolbox run -c old-box /path/to/launch-shortcut.sh\n')

    def run_entry_session(self, *args, desktop=None, window_entries=None):
        """Run the wrapper with the session (and optional override) under test."""
        env = {**os.environ, 'HOME': str(self.home),
               'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
               'DARLING_TOOLBOX_ENV': str(self.repo / 'missing-toolboxenv'),
               'DARLING_CONTAINER_ENV': str(self.repo / 'missing-containerenv'),
               'DARLING_LOL_TOOLBOX': '0'}
        env.pop('CONTAINER_ID', None)
        env.pop('DARLING_LOL_WINDOW_ENTRIES', None)
        env.pop('XDG_CURRENT_DESKTOP', None)
        if desktop is not None:
            env['XDG_CURRENT_DESKTOP'] = desktop
        if window_entries is not None:
            env['DARLING_LOL_WINDOW_ENTRIES'] = window_entries
        result = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh'), *args],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_a_gnome_session_keeps_the_window_entries_opt_in(self):
        for desktop in ('GNOME', 'ubuntu:GNOME', 'pop:GNOME'):
            with self.subTest(desktop=desktop):
                self.assertNotIn('--window-entries', self.run_entry_session(desktop=desktop))

    def test_other_sessions_get_no_window_entries(self):
        for desktop in ('KDE', 'XFCE', 'Hyprland', ''):
            with self.subTest(desktop=desktop):
                self.assertNotIn('--window-entries', self.run_entry_session(desktop=desktop))
        self.assertNotIn('--window-entries', self.run_entry_session(desktop=None))

    def test_the_window_entries_can_be_declined_in_gnome(self):
        self.assertNotIn('--window-entries',
                         self.run_entry_session('--no-window-entries', desktop='GNOME'))
        self.assertNotIn('--window-entries',
                         self.run_entry_session(desktop='GNOME', window_entries='0'))

    def test_the_window_entries_can_be_forced_outside_gnome(self):
        self.assertIn('--window-entries',
                      self.run_entry_session('--window-entries', desktop='KDE'))
        self.assertIn('--window-entries',
                      self.run_entry_session(desktop='KDE', window_entries='1'))

    def test_host_uses_recorded_toolbox(self):
        self.record_toolbox()
        args, _ = self.run_entry('--window-entries')
        self.assertEqual(args, ['--toolbox', 'my-box', '--window-entries'])

    def test_inside_uses_recorded_toolbox_before_previous_entry(self):
        self.record_toolbox()
        self.record_previous_entry()
        args, _ = self.run_entry(inside=True)
        self.assertEqual(args, ['--toolbox', 'my-box'])

    def test_inside_preserves_explicit_toolbox_name(self):
        self.record_toolbox()
        args, _ = self.run_entry(inside=True, name='manual-box')
        self.assertEqual(args, ['--toolbox', 'manual-box'])

    def test_inside_preserves_previous_entry_without_install_marker(self):
        self.record_previous_entry()
        args, _ = self.run_entry(inside=True)
        self.assertEqual(args, ['--toolbox', 'old-box'])

    def test_host_ignores_previous_entry_without_install_marker(self):
        self.record_previous_entry()
        args, _ = self.run_entry()
        self.assertEqual(args, [])

    def test_host_prefers_native_install_to_toolbox_marker(self):
        self.record_toolbox()
        (self.repo / 'build/native-install').touch()
        args, _ = self.run_entry()
        self.assertEqual(args, [])

    def test_host_ignores_a_missing_container(self):
        self.record_toolbox('deleted-box')
        args, stderr = self.run_entry()
        self.assertEqual(args, [])
        self.assertIn('deleted-box', stderr)

    def test_host_uses_recorded_distrobox(self):
        self.record_toolbox()
        (self.repo / 'build/toolbox-backend').write_text('distrobox\n')
        args, _ = self.run_entry('--window-entries')
        self.assertEqual(args, ['--distrobox', 'my-box', '--window-entries'])

    def test_inside_distrobox_passes_distrobox_flag(self):
        self.record_toolbox()
        args, _ = self.run_entry(inside=True, backend='distrobox')
        self.assertEqual(args, ['--distrobox', 'my-box'])

    def test_host_ignores_a_missing_distrobox_container(self):
        self.record_toolbox('deleted-box')
        (self.repo / 'build/toolbox-backend').write_text('distrobox\n')
        args, stderr = self.run_entry()
        self.assertEqual(args, [])
        self.assertIn('Distrobox container deleted-box is unavailable', stderr)

    def test_inside_distrobox_with_darling_lol_toolbox_env_uses_distrobox(self):
        containerenv = self.repo / 'containerenv'
        containerenv.write_text('name="my-dbx"\n')
        env = {**os.environ, 'HOME': str(self.home),
               'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
               'DARLING_TOOLBOX_ENV': str(self.distrobox_toolboxenv()),
               'DARLING_CONTAINER_ENV': str(containerenv),
               'DARLING_LOL_TOOLBOX': '1',
               'DARLING_LOL_TOOLBOX_NAME': '',
               'DARLING_LOL_TOOLBOX_BACKEND': '',
               'CONTAINER_ID': 'my-dbx',
               'DARLING_LOL_WINDOW_ENTRIES': '0'}
        result = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh')],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ['--distrobox', 'my-dbx'])

    def test_inside_distrobox_prefers_live_container_id_over_stale_marker(self):
        self.record_toolbox('old-box')
        (self.repo / 'build/toolbox-backend').write_text('distrobox\n')
        containerenv = self.repo / 'containerenv'
        containerenv.write_text('name="new-box"\n')
        env = {**os.environ, 'HOME': str(self.home),
               'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
               'DARLING_TOOLBOX_ENV': str(self.distrobox_toolboxenv()),
               'DARLING_CONTAINER_ENV': str(containerenv),
               'DARLING_LOL_TOOLBOX': '0',
               'DARLING_LOL_TOOLBOX_NAME': '',
               'DARLING_LOL_TOOLBOX_BACKEND': '',
               'CONTAINER_ID': 'new-box',
               'DARLING_LOL_WINDOW_ENTRIES': '0'}
        result = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh')],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ['--distrobox', 'new-box'])

        env['DARLING_LOL_TOOLBOX_NAME'] = 'override-box'
        override = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh')],
                                  env=env, capture_output=True, text=True, check=False)
        self.assertEqual(override.returncode, 0, override.stderr)
        self.assertEqual(json.loads(override.stdout), ['--distrobox', 'override-box'])

    def test_inside_toolbx_with_containerenv_and_no_container_id_uses_toolbox(self):
        # Toolbx (Silverblue) has both markers but never sets CONTAINER_ID.
        self.record_toolbox('cur-tbx')
        (self.repo / 'build/toolbox-backend').write_text('distrobox\n')
        toolboxenv = self.repo / 'toolboxenv'
        toolboxenv.write_text('')
        containerenv = self.repo / 'containerenv'
        containerenv.write_text('name="cur-tbx"\n')
        env = {**os.environ, 'HOME': str(self.home),
               'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
               'DARLING_TOOLBOX_ENV': str(toolboxenv),
               'DARLING_CONTAINER_ENV': str(containerenv),
               'DARLING_LOL_TOOLBOX': '0',
               'DARLING_LOL_TOOLBOX_NAME': '',
               'DARLING_LOL_TOOLBOX_BACKEND': '',
               'DARLING_LOL_WINDOW_ENTRIES': '0'}
        env.pop('CONTAINER_ID', None)
        result = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh')],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ['--toolbox', 'cur-tbx'])

    def test_inside_toolbx_ignores_recorded_distrobox_backend(self):
        self.record_toolbox('cur-tbx')
        (self.repo / 'build/toolbox-backend').write_text('distrobox\n')
        toolboxenv = self.repo / 'toolboxenv'
        toolboxenv.write_text('')
        env = {**os.environ, 'HOME': str(self.home),
               'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
               'DARLING_TOOLBOX_ENV': str(toolboxenv),
               'DARLING_CONTAINER_ENV': str(self.repo / 'missing-containerenv'),
               'DARLING_LOL_TOOLBOX': '0',
               'DARLING_LOL_TOOLBOX_NAME': 'cur-tbx',
               'DARLING_LOL_TOOLBOX_BACKEND': '',
               'DARLING_LOL_WINDOW_ENTRIES': '0'}
        env.pop('CONTAINER_ID', None)
        result = subprocess.run(['sh', str(self.repo / 'scripts/create-desktop-entry.sh')],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ['--toolbox', 'cur-tbx'])
