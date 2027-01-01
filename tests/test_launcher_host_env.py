"""The launcher's host display and GPU setup, run from its own text with fake cookies and a fake DRM tree."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / 'tools/run-riot-client.sh'
SH = shutil.which('sh')


def launcher_text(start, end):
    """The launcher source from the first `start` up to the next `end`."""
    source = LAUNCHER.read_text()
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


def load_preflight():
    spec = importlib.util.spec_from_file_location('preflight', ROOT / 'scripts/preflight.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HostEnvFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='launcher host env ')
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home = root / 'home'
        self.runtime = root / 'runtime dir'
        self.bin = root / 'bin'
        for folder in (self.home, self.runtime, self.bin):
            folder.mkdir()
        # Only these tools are visible, so the host's own xauth or nvidia-smi is never run.
        for tool in ('awk', 'sed', 'cat'):
            (self.bin / tool).symlink_to(shutil.which(tool))

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def run_block(self, block, tail, *arguments, **extra):
        script = Path(self.tmp.name) / 'block.sh'
        script.write_text(block)
        env = {'PATH': str(self.bin), 'HOME': str(self.home)}
        env.update(extra)
        result = subprocess.run([SH, '-euc', '. "$1"; ' + tail, 'sh', str(script), *arguments],
                                env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()


class WaylandGameWindow(HostEnvFixture):
    """RCLOL_WAYLAND plumbing: the launcher's own block, then its guest `env` assignments."""
    BLOCK = launcher_text('wayland_socket_path() {', '# The client saves its locale')
    ASSIGNMENTS = launcher_text('  XMODIFIERS=', '  "$darling_bin" "$A"')
    GUEST_PATH = '/.darling/guest'
    SEEN = 'printf "%s\\n" "${RCLOL_WAYLAND_SOCKET-unset}" "${DARLING_WAYLAND_LIBRARY-unset}" ' \
           '"${RCLOL_WAYLAND_ACTIVATION_TOKEN-unset}" "${RCLOL_WAYLAND_SCOPE-unset}" ' \
           '"${RCLOL_WAYLAND_WINDOW_LOCK-unset}"'
    OFF = ['unset', 'unset', 'unset', 'unset', 'unset']

    def setUp(self):
        super().setUp()
        self.env_tool = shutil.which('env')

    def listen(self, path):
        """A real AF_UNIX socket file at path; the file stays after the server closes."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(path))
        return str(path)

    def launch(self, **env):
        """Run the block and the guest env list; return (guest values, stderr)."""
        script = Path(self.tmp.name) / 'wayland launch.sh'
        script.write_text(
            'set -eu\nguest_path=' + self.GUEST_PATH + '\n' + self.BLOCK +
            self.env_tool + ' \\\n' + self.ASSIGNMENTS +
            '  ' + SH + " -c '" + self.SEEN + "'\n")
        base = {'PATH': str(self.bin), 'HOME': str(self.home)}
        base.update(env)
        result = subprocess.run([SH, str(script)], env=base, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines(), result.stderr

    def test_unset_flag_passes_nothing_even_with_a_socket(self):
        self.listen(self.runtime / 'wayland-1')
        values, stderr = self.launch(WAYLAND_DISPLAY='wayland-1', XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values, self.OFF)
        self.assertEqual(stderr, '')

    def test_inherited_guest_values_do_not_survive_when_the_flag_is_off(self):
        values, _ = self.launch(RCLOL_WAYLAND='0', RCLOL_WAYLAND_SOCKET='/stale', XDG_RUNTIME_DIR=str(self.runtime),
                                RCLOL_WAYLAND_ACTIVATION_TOKEN='stale', XDG_ACTIVATION_TOKEN='fresh')
        self.assertEqual(values, self.OFF)

    def test_flag_on_passes_the_host_socket_library_and_token(self):
        socket_path = self.listen(self.runtime / 'wayland-1')
        values, stderr = self.launch(RCLOL_WAYLAND='game', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime), XDG_ACTIVATION_TOKEN='token-1')
        self.assertEqual(values, [socket_path, self.GUEST_PATH + '/libDarlingWayland.dylib', 'token-1', 'game',
                                  'unset'])
        self.assertEqual(stderr, 'wayland: experimental native Wayland for the game window '
                                 '(socket %s)\n' % socket_path)
        self.assertNotIn('token-1', stderr)

    def test_flag_one_passes_scope_all_and_the_game_and_client_line(self):
        socket_path = self.listen(self.runtime / 'wayland-1')
        values, stderr = self.launch(RCLOL_WAYLAND='1', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime), XDG_ACTIVATION_TOKEN='token-1')
        self.assertEqual(values[:4], [socket_path, self.GUEST_PATH + '/libDarlingWayland.dylib', 'token-1', 'all'])
        self.assertEqual(stderr, 'wayland: experimental native Wayland for the game and client windows '
                                 '(socket %s)\n' % socket_path)
        self.assertNotIn('token-1', stderr)
        # The Wayland shim locks this host file while a client window is up (#436).
        lock = Path(values[4])
        self.assertEqual(lock.parent, self.runtime)
        self.assertRegex(lock.name, r'^darling-lol-wayland-windows-\d+\.lock$')
        self.assertTrue(lock.is_file())
        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)

    def idle_stop_seconds(self, **env):
        """Run only the launcher block; return RCLOL_STOP_AFTER_CLIENT_SECONDS as it leaves the block."""
        script = Path(self.tmp.name) / 'wayland idle.sh'
        script.write_text('set -eu\nguest_path=' + self.GUEST_PATH + '\n' + self.BLOCK +
                          'printf "%s\\n" "${RCLOL_STOP_AFTER_CLIENT_SECONDS-unset}"\n')
        base = {'PATH': str(self.bin), 'HOME': str(self.home), 'XDG_RUNTIME_DIR': str(self.runtime),
                'WAYLAND_DISPLAY': 'wayland-1'}
        base.update(env)
        result = subprocess.run([SH, str(script)], env=base, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_client_scope_keeps_the_idle_stop_through_the_window_lock(self):
        self.listen(self.runtime / 'wayland-1')
        # The supervisor sees Wayland client windows through the shim's lock file, so the idle
        # stop stays on; a closed client used to keep the runtime up until `darling shutdown` (#436).
        self.assertEqual(self.idle_stop_seconds(RCLOL_WAYLAND='1'), 'unset')
        self.assertEqual(self.idle_stop_seconds(RCLOL_WAYLAND='1', RCLOL_STOP_AFTER_CLIENT_SECONDS='90'), '90')
        # The game scope keeps client windows on X11, where the supervisor can see them.
        self.assertEqual(self.idle_stop_seconds(RCLOL_WAYLAND='game'), 'unset')
        self.assertEqual(self.idle_stop_seconds(RCLOL_WAYLAND='game', RCLOL_STOP_AFTER_CLIENT_SECONDS='90'), '90')
        self.assertEqual(self.idle_stop_seconds(RCLOL_WAYLAND='0'), 'unset')

    def test_client_scope_without_a_lock_file_turns_off_the_idle_stop(self):
        # An absolute WAYLAND_DISPLAY works without XDG_RUNTIME_DIR, but then there is nowhere for the lock.
        socket_path = self.listen(self.runtime / 'wayland-1')
        script = Path(self.tmp.name) / 'wayland no lock.sh'
        script.write_text('set -eu\nguest_path=' + self.GUEST_PATH + '\n' + self.BLOCK +
                          'printf "%s|%s\\n" "${RCLOL_STOP_AFTER_CLIENT_SECONDS-unset}" "$wayland_window_lock"\n')
        result = subprocess.run([SH, str(script)], env={'PATH': str(self.bin), 'HOME': str(self.home),
                                                        'RCLOL_WAYLAND': '1', 'WAYLAND_DISPLAY': socket_path},
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0|')
        self.assertIn('wayland: no window lock file in XDG_RUNTIME_DIR; the client-window idle stop is off',
                      result.stderr)

    def test_supervisor_gets_the_same_window_lock(self):
        supervisor = launcher_text('exec python3 "$runner_dir/session-supervisor.py"', ' -- \\\n')
        self.assertIn('${wayland_window_lock:+--wayland-window-lock "$wayland_window_lock"}', supervisor)

    def test_flag_game_passes_scope_game_with_the_game_only_line(self):
        socket_path = self.listen(self.runtime / 'wayland-1')
        values, stderr = self.launch(RCLOL_WAYLAND='game', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values[0], socket_path)
        self.assertEqual(values[3], 'game')
        self.assertEqual(stderr, 'wayland: experimental native Wayland for the game window '
                                 '(socket %s)\n' % socket_path)

    def test_scope_is_removed_when_off_or_without_a_socket(self):
        self.listen(self.runtime / 'wayland-1')
        inherited = {'RCLOL_WAYLAND_SCOPE': 'all', 'XDG_RUNTIME_DIR': str(self.runtime),
                     'WAYLAND_DISPLAY': 'wayland-1'}
        values, stderr = self.launch(RCLOL_WAYLAND='0', **inherited)
        self.assertEqual((values, stderr), (self.OFF, ''))
        values, stderr = self.launch(**inherited)
        self.assertEqual((values, stderr), (self.OFF, ''))
        values, _ = self.launch(RCLOL_WAYLAND='game', RCLOL_WAYLAND_SCOPE='all', XDG_RUNTIME_DIR=str(self.runtime),
                                WAYLAND_DISPLAY='wayland-missing')
        self.assertEqual(values, self.OFF)
        values, _ = self.launch(RCLOL_WAYLAND='1', RCLOL_WAYLAND_SCOPE='game', XDG_RUNTIME_DIR=str(self.runtime),
                                WAYLAND_DISPLAY='wayland-missing')
        self.assertEqual(values, self.OFF)

    def test_game_without_a_socket_warns_and_passes_nothing(self):
        path = self.runtime / 'wayland-1'
        values, stderr = self.launch(RCLOL_WAYLAND='game', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values, self.OFF)
        self.assertEqual(stderr, 'wayland: RCLOL_WAYLAND=game but no Wayland socket at %s; '
                                 'the game stays on X11\n' % path)

    def test_absolute_display_is_used_as_it_is_and_the_default_name_is_wayland_0(self):
        absolute = self.listen(Path(self.tmp.name) / 'compositor dir' / 'wl')
        values, _ = self.launch(RCLOL_WAYLAND='1', WAYLAND_DISPLAY=absolute, XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values[0], absolute)
        default = self.listen(self.runtime / 'wayland-0')
        values, _ = self.launch(RCLOL_WAYLAND='1', XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values[0], default)

    def test_missing_or_non_socket_path_warns_and_passes_nothing(self):
        path = self.runtime / 'wayland-1'
        expected = ('wayland: RCLOL_WAYLAND=1 but no Wayland socket at %s; the game stays on X11\n' % path)
        for setup in (lambda: None, lambda: path.write_text('')):
            setup()
            values, stderr = self.launch(RCLOL_WAYLAND='1', WAYLAND_DISPLAY='wayland-1',
                                         XDG_RUNTIME_DIR=str(self.runtime), XDG_ACTIVATION_TOKEN='token-1')
            self.assertEqual(values, self.OFF)
            self.assertEqual(stderr, expected)
            path.unlink(missing_ok=True)

    def test_other_values_warn_and_mean_off(self):
        self.listen(self.runtime / 'wayland-1')
        values, stderr = self.launch(RCLOL_WAYLAND='yes', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values, self.OFF)
        self.assertIn('RCLOL_WAYLAND=yes is not 0, 1 or game; treating it as 0', stderr)
        values, stderr = self.launch(RCLOL_WAYLAND='Game', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual(values, self.OFF)
        self.assertIn('RCLOL_WAYLAND=Game is not 0, 1 or game; treating it as 0', stderr)
        values, stderr = self.launch(RCLOL_WAYLAND='', WAYLAND_DISPLAY='wayland-1',
                                     XDG_RUNTIME_DIR=str(self.runtime))
        self.assertEqual((values, stderr), (self.OFF, ''))

    def test_library_path_can_be_overridden(self):
        self.listen(self.runtime / 'wayland-1')
        values, _ = self.launch(RCLOL_WAYLAND='1', WAYLAND_DISPLAY='wayland-1', XDG_RUNTIME_DIR=str(self.runtime),
                                DARLING_WAYLAND_LIBRARY='/opt/custom/libDarlingWayland.dylib')
        self.assertEqual(values[1], '/opt/custom/libDarlingWayland.dylib')

    def test_the_guest_env_list_keeps_the_xshm_library_line(self):
        self.assertIn('DARLING_XSHM_LIBRARY="${DARLING_XSHM_LIBRARY:-$guest_path/libDarlingXShm.dylib}"',
                      self.ASSIGNMENTS)


class XwaylandCookie(HostEnvFixture):
    BLOCK = launcher_text('newest_xwayland_cookie() {', '# Capture ownership before')

    def cookie(self, name, age, entry='host/unix: MIT-MAGIC-COOKIE-1 00'):
        path = self.runtime / name
        path.write_text(entry + '\n')
        os.utime(path, (1_700_000_000 - age, 1_700_000_000 - age))
        return str(path)

    def exported(self, **extra):
        env = {'DISPLAY': ':0', 'XDG_RUNTIME_DIR': str(self.runtime)}
        env.update(extra)
        return self.run_block(self.BLOCK, 'printf "%s\\n" "${XAUTHORITY-unset}"', **env)

    def test_newest_cookie_wins_whatever_its_name_and_preflight_agrees(self):
        self.cookie('.mutter-Xwaylandauth.AAAAAA', age=10)
        newest = self.cookie('.mutter-Xwaylandauth.BBBBBB', age=5)
        self.assertEqual(self.exported(), newest)
        # A stale cookie of an earlier login sorts last and is still not chosen.
        self.cookie('.mutter-Xwaylandauth.ZZZZZZ', age=3600)
        self.cookie('xauth_stale', age=7200)
        self.assertEqual(self.exported(), newest)
        newest = self.cookie('.mutter-Xwaylandauth.AAAAAA', age=1)
        self.assertEqual(self.exported(), newest)
        preflight = load_preflight()
        self.assertEqual(preflight.discover_xauthority({'XDG_RUNTIME_DIR': str(self.runtime)}), newest)

    def test_xauth_drops_cookies_for_another_display(self):
        self.stub('xauth', 'cat "$2"')
        matching = self.cookie('.mutter-Xwaylandauth.AAAAAA', age=10, entry='host/unix:1 MIT-MAGIC-COOKIE-1 00')
        self.cookie('.mutter-Xwaylandauth.BBBBBB', age=5, entry='host/unix:7 MIT-MAGIC-COOKIE-1 00')
        self.assertEqual(self.exported(DISPLAY=':1.0'), matching)
        any_display = self.cookie('xauth_any', age=2)
        self.assertEqual(self.exported(DISPLAY=':1.0'), any_display)

    def test_readable_xauthority_is_kept_and_no_cookie_changes_nothing(self):
        self.assertEqual(self.exported(), 'unset')
        self.assertEqual(self.exported(XAUTHORITY='/nonexistent/cookie'), '/nonexistent/cookie')
        newest = self.cookie('.mutter-Xwaylandauth.AAAAAA', age=5)
        mine = Path(self.tmp.name) / 'my cookie'
        mine.write_text('')
        self.assertEqual(self.exported(XAUTHORITY=str(mine)), str(mine))
        self.assertEqual(self.exported(XAUTHORITY='/nonexistent/cookie'), newest)
        env = {'XDG_RUNTIME_DIR': str(self.runtime)}
        self.assertEqual(self.run_block(self.BLOCK, 'printf "%s\\n" "${XAUTHORITY-unset}"', **env), 'unset')

    def test_home_xauthority_is_never_written(self):
        self.cookie('.mutter-Xwaylandauth.AAAAAA', age=5)
        self.exported()
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertNotIn('.Xauthority', LAUNCHER.read_text().replace('~/.Xauthority', ''))


class NvidiaVram(HostEnvFixture):
    BLOCK = launcher_text('host_gpus_all_nvidia() {', 'if [ "$profile" = compat ]; then')
    FUNCTIONS = launcher_text('host_gpus_all_nvidia() {', 'if [ -z "${RCLOL_HOST_GPU_VRAM_MB:-}" ]; then')

    def setUp(self):
        super().setUp()
        self.calls = Path(self.tmp.name) / 'nvidia-smi calls'
        self.smi('echo 8192')

    def smi(self, body):
        self.stub('nvidia-smi', f'echo "$*" >> "{self.calls}"\n{body}')

    def drm(self, *vendors):
        root = Path(tempfile.mkdtemp(dir=self.tmp.name)) / 'drm'
        for index, vendor in enumerate(vendors):
            device = root / f'card{index}' / 'device'
            device.mkdir(parents=True)
            (device / 'vendor').write_text(vendor + '\n')
        (root / 'card0-DP-1').mkdir(parents=True)
        return str(root)

    def vram(self, *vendors):
        return self.run_block(self.FUNCTIONS, 'host_nvidia_vram_mb "$2"', self.drm(*vendors))

    def test_only_an_all_nvidia_host_runs_nvidia_smi(self):
        for vendors in ((), ('0x1002',), ('0x8086', '0x10de'), ('0x10de', '0x1002')):
            self.assertEqual(self.vram(*vendors), '', vendors)
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.vram('0x10de'), '8192')
        self.assertEqual(self.calls.read_text().count('memory.total'), 1)

    def test_several_gpus_a_failure_or_garbage_export_nothing(self):
        self.smi('echo 8192; echo 8192')
        self.assertEqual(self.vram('0x10de', '0x10de'), '')
        self.smi('echo 8192; exit 9')
        self.assertEqual(self.vram('0x10de'), '')
        self.smi('echo "[N/A]"')
        self.assertEqual(self.vram('0x10de'), '')

    def test_nvidia_smi_runs_under_a_time_limit_when_timeout_exists(self):
        limits = Path(self.tmp.name) / 'timeout calls'
        self.stub('timeout', f'echo "$*" >> "{limits}"\nwhile [ "$1" != nvidia-smi ]; do shift; done\n"$@"')
        self.assertEqual(self.vram('0x10de'), '8192')
        self.assertIn('5 nvidia-smi', limits.read_text())
        # A run that hit the limit ends with status 124 whatever it printed before.
        self.stub('timeout', 'echo 8192; exit 124')
        self.assertEqual(self.vram('0x10de'), '')

    def test_a_user_value_wins_and_this_host_decides_the_export(self):
        tail = 'printf "%s\\n" "${RCLOL_HOST_GPU_VRAM_MB-unset}"'
        self.assertEqual(self.run_block(self.BLOCK, tail, RCLOL_HOST_GPU_VRAM_MB='4096'), '4096')
        self.assertFalse(self.calls.exists())
        vendors = {path.read_text().strip() for path in Path('/sys/class/drm').glob('card*/device/vendor')}
        expected = '8192' if vendors == {'0x10de'} else 'unset'
        self.assertEqual(self.run_block(self.BLOCK, tail), expected)

    def test_the_icd_pin_uses_the_same_condition(self):
        source = LAUNCHER.read_text()
        self.assertEqual(source.count('/device/vendor'), 2)
        pin = source[source.index('NVIDIA Vulkan ICD pin'):source.index('newest_xwayland_cookie() {')]
        self.assertEqual(pin.count('host_gpus_all_nvidia "$4" || return 0'), 2)
        self.assertIn('pin_nvidia_vulkan_icd /run/.toolboxenv /run/host \'\' /sys/class/drm\n', pin)
        self.assertEqual(pin.count('$(nvidia_64bit_icd "$'), 2)

    def icd_dir(self, **manifests):
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name)) / 'icd.d'
        folder.mkdir()
        for name, arch in manifests.items():
            body = '{\n  "file_format_version": "1.0.1",\n  "ICD": {\n'
            body += '    "library_path": "libGLX_nvidia.so.0",\n'
            if arch:
                body += f'    "library_arch": "{arch}",\n'
            body += '    "api_version": "1.4.312"\n  }\n}\n'
            (folder / f'{name}.json').write_text(body)
        return str(folder)

    def pick(self, *folders):
        return self.run_block(self.FUNCTIONS, 'nvidia_64bit_icd "$@" || echo none', *folders)

    def test_icd_pin_skips_the_32_bit_manifest(self):
        # Fedora with the 32-bit driver (issue #385): i686 sorts first.
        folder = self.icd_dir(nvidia_icd_i686=None, nvidia_icd_x86_64='64')
        os.rename(f'{folder}/nvidia_icd_i686.json', f'{folder}/nvidia_icd.i686.json')
        os.rename(f'{folder}/nvidia_icd_x86_64.json', f'{folder}/nvidia_icd.x86_64.json')
        self.assertEqual(self.pick(folder), f'{folder}/nvidia_icd.x86_64.json')

    def test_icd_pin_reads_library_arch_and_keeps_unmarked_manifests(self):
        folder = self.icd_dir(nvidia_icd_a='32', nvidia_icd_b=None)
        self.assertEqual(self.pick(folder), f'{folder}/nvidia_icd_b.json')
        # JSON allows a newline between the key and the value.
        split = self.icd_dir(nvidia_icd_a='32', nvidia_icd_b='64')
        text = Path(split, 'nvidia_icd_a.json').read_text()
        Path(split, 'nvidia_icd_a.json').write_text(text.replace('"library_arch": ', '"library_arch" :\n\t '))
        self.assertEqual(self.pick(split), f'{split}/nvidia_icd_b.json')
        plain = self.icd_dir(nvidia_icd=None)
        self.assertEqual(self.pick(plain), f'{plain}/nvidia_icd.json')

    def test_icd_pin_with_only_32_bit_manifests_pins_nothing(self):
        only32 = self.icd_dir(nvidia_icd_x='32')
        os.rename(f'{only32}/nvidia_icd_x.json', f'{only32}/nvidia_icd.i686.json')
        self.assertEqual(self.pick(only32, self.icd_dir()), 'none')


class ToolboxNvidia(HostEnvFixture):
    """The Vulkan ICD pin and the Toolbox EGL manifests, on a fake container and host tree (issue #361)."""
    PIN = launcher_text('host_gpus_all_nvidia() {', 'host_nvidia_vram_mb() {') + launcher_text(
        'pin_nvidia_vulkan_icd() {', 'pin_nvidia_vulkan_icd /run/.toolboxenv')
    EGL_VARS = ('__EGL_VENDOR_LIBRARY_FILENAMES', '__EGL_VENDOR_LIBRARY_DIRS',
                '__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES', '__EGL_EXTERNAL_PLATFORM_CONFIG_DIRS')

    def setUp(self):
        super().setUp()
        root = Path(self.tmp.name)
        self.marker = root / 'toolboxenv'
        self.container = root / 'container'
        self.host = root / 'host'
        self.stage = self.runtime / 'darling-lol-nvidia-egl'
        self.marker.touch()
        (self.bin / 'mkdir').symlink_to(shutil.which('mkdir'))

    drm = NvidiaVram.drm

    def touch(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{}\n')
        return path

    def host_driver(self):
        """The host-only NVIDIA userspace the reporter of issue #361 had."""
        for name in ('libEGL_nvidia.so.0', 'libnvidia-egl-xlib.so.1', 'libnvidia-egl-xcb.so.1'):
            self.touch(self.host / 'usr/lib64' / name)
        return self.touch(self.host / 'usr/share/vulkan/icd.d/nvidia_icd.x86_64.json')

    def launch(self, vendors=('0x10de',), marker=None, **env):
        # "$1" is the sourced block; the fixture paths follow it.
        tail = 'pin_nvidia_vulkan_icd "$2" "$3" "$4" "$5"; write_nvidia_egl_manifests "$2" "$3" "$4" "$5" "$6"; '
        tail += ''.join(f'printf "{name}=%s\\n" "${{{name}-unset}}"; '
                        for name in ('VK_DRIVER_FILES', 'VK_ICD_FILENAMES', *self.EGL_VARS))
        out = self.run_block(self.PIN, tail, str(marker or self.marker), str(self.host), str(self.container),
                             self.drm(*vendors), str(self.stage), **env)
        return dict(line.split('=', 1) for line in out.splitlines())

    def test_host_only_driver_gets_absolute_manifests_and_the_host_icd(self):
        icd = self.host_driver()
        values = self.launch()
        self.assertEqual(values['VK_DRIVER_FILES'], str(icd))
        self.assertEqual(values['VK_ICD_FILENAMES'], str(icd))
        vendor = self.stage / 'vendor.json'
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'], str(vendor))
        self.assertEqual(json.loads(vendor.read_text()),
                         {'file_format_version': '1.0.0',
                          'ICD': {'library_path': str(self.host / 'usr/lib64/libEGL_nvidia.so.0')}})
        platforms = values['__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES'].split(':')
        self.assertEqual(platforms, [str(self.stage / 'xcb.json'), str(self.stage / 'xlib.json')])
        libraries = [json.loads(Path(item).read_text())['ICD']['library_path'] for item in platforms]
        self.assertEqual(libraries, [str(self.host / 'usr/lib64/libnvidia-egl-xcb.so.1'),
                                     str(self.host / 'usr/lib64/libnvidia-egl-xlib.so.1')])
        self.assertTrue(all(Path(item).is_absolute() for item in libraries))
        self.assertEqual(self.stage.stat().st_mode & 0o777, 0o700)
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_DIRS'], 'unset')

    def test_native_host_and_other_gpus_are_untouched(self):
        self.host_driver()
        expected = {name: 'unset' for name in ('VK_DRIVER_FILES', 'VK_ICD_FILENAMES', *self.EGL_VARS)}
        self.assertEqual(self.launch(marker=self.marker.parent / 'no toolboxenv'), expected)
        self.assertEqual(self.launch(vendors=('0x1002',)), expected)
        self.assertEqual(self.launch(vendors=('0x8086', '0x10de')), expected)
        self.assertFalse(self.stage.exists())

    def test_user_values_are_untouched(self):
        self.host_driver()
        for name in self.EGL_VARS:
            values = self.launch(**{name: '/mine.json'})
            self.assertEqual(values[name], '/mine.json', name)
            for other in self.EGL_VARS:
                if other != name:
                    self.assertEqual(values[other], 'unset', (name, other))
        self.assertFalse(self.stage.exists())
        values = self.launch(VK_ICD_FILENAMES='/mine_icd.json')
        self.assertEqual((values['VK_ICD_FILENAMES'], values['VK_DRIVER_FILES']), ('/mine_icd.json', 'unset'))

    def container_driver(self):
        """The NVIDIA userspace `distrobox create --nvidia` mounts into the container."""
        for name in ('libEGL_nvidia.so.0', 'libnvidia-egl-xcb.so.1', 'libnvidia-egl-xlib.so.1'):
            self.touch(self.container / 'usr/lib64' / name)
        self.touch(self.container / 'usr/share/glvnd/egl_vendor.d/10_nvidia.json')
        self.touch(self.container / 'usr/share/vulkan/icd.d/nvidia_icd.json')

    def test_container_driver_with_its_own_manifests_is_kept(self):
        self.host_driver()
        self.container_driver()
        self.touch(self.container / 'usr/share/egl/egl_external_platform.d/20_nvidia_xcb.json')
        values = self.launch()
        # Without lvp the container's own NVIDIA ICD is not pinned (issue #127 rule).
        self.assertEqual(values['VK_ICD_FILENAMES'], 'unset')
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'], 'unset')
        self.assertEqual(values['__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES'], 'unset')
        self.assertFalse(self.stage.exists())

    def test_container_driver_without_an_x11_platform_library_is_kept(self):
        # Drivers before egl-x11 draw into X11 windows from libEGL_nvidia itself.
        self.touch(self.container / 'usr/lib64/libEGL_nvidia.so.0')
        self.touch(self.container / 'usr/share/glvnd/egl_vendor.d/10_nvidia.json')
        values = self.launch()
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'], 'unset')
        self.assertEqual(values['__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES'], 'unset')
        self.assertFalse(self.stage.exists())

    def test_container_driver_missing_the_x11_platform_manifests_gets_them(self):
        # `distrobox create --nvidia` mounts libnvidia-egl-xcb/xlib but not their
        # 20_nvidia_xcb/xlib.json manifests: without them EGL cannot use the NVIDIA
        # driver on the game's X11 window and OpenGL falls back to llvmpipe.
        self.container_driver()
        self.touch(self.container / 'usr/share/egl/egl_external_platform.d/10_nvidia_wayland.json')
        values = self.launch()
        vendor = self.stage / 'vendor.json'
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'], str(vendor))
        self.assertEqual(json.loads(vendor.read_text())['ICD']['library_path'],
                         str(self.container / 'usr/lib64/libEGL_nvidia.so.0'))
        platforms = values['__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES'].split(':')
        self.assertEqual(platforms, [str(self.stage / 'xcb.json'), str(self.stage / 'xlib.json')])
        libraries = [json.loads(Path(item).read_text())['ICD']['library_path'] for item in platforms]
        self.assertEqual(libraries, [str(self.container / 'usr/lib64/libnvidia-egl-xcb.so.1'),
                                     str(self.container / 'usr/lib64/libnvidia-egl-xlib.so.1')])

    def test_container_library_without_a_manifest_is_preferred_over_the_host_copy(self):
        self.host_driver()
        self.touch(self.container / 'usr/lib/x86_64-linux-gnu/libEGL_nvidia.so.0')
        self.launch()
        self.assertEqual(json.loads((self.stage / 'vendor.json').read_text())['ICD']['library_path'],
                         str(self.container / 'usr/lib/x86_64-linux-gnu/libEGL_nvidia.so.0'))

    def test_host_icd_prefers_x86_64_over_the_i686_manifest(self):
        self.host_driver()
        self.touch(self.host / 'usr/share/vulkan/icd.d/nvidia_icd.i686.json')
        values = self.launch()
        expected = str(self.host / 'usr/share/vulkan/icd.d/nvidia_icd.x86_64.json')
        self.assertEqual((values['VK_DRIVER_FILES'], values['VK_ICD_FILENAMES']), (expected, expected))

    def test_container_icd_prefers_the_64_bit_manifest(self):
        icd_dir = self.container / 'usr/share/vulkan/icd.d'
        for name in ('lvp_icd.x86_64.json', 'nvidia_icd.i686.json', 'nvidia_icd.json'):
            self.touch(icd_dir / name)
        values = self.launch()
        self.assertEqual(values['VK_ICD_FILENAMES'], str(icd_dir / 'nvidia_icd.json'))
        (icd_dir / 'nvidia_icd.json').rename(icd_dir / 'nvidia_icd.x86_64.json')
        self.assertEqual(self.launch()['VK_ICD_FILENAMES'], str(icd_dir / 'nvidia_icd.x86_64.json'))

    def test_container_with_only_an_i686_icd_falls_back_to_the_host(self):
        icd = self.host_driver()
        self.touch(self.host / 'usr/share/vulkan/icd.d/nvidia_icd.i686.json')
        self.touch(self.container / 'usr/share/vulkan/icd.d/nvidia_icd.i686.json')
        self.assertEqual(self.launch()['VK_ICD_FILENAMES'], str(icd))
        # Outside Toolbox an i686-only container is left alone.
        self.touch(self.container / 'usr/share/vulkan/icd.d/lvp_icd.x86_64.json')
        values = self.launch(marker=self.marker.parent / 'no toolboxenv')
        self.assertEqual(values['VK_ICD_FILENAMES'], 'unset')

    def test_wayland_platform_alone_keeps_the_system_platform_list(self):
        self.touch(self.host / 'usr/lib64/libEGL_nvidia.so.0')
        self.touch(self.host / 'usr/lib64/libnvidia-egl-wayland.so.1')
        values = self.launch()
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'], str(self.stage / 'vendor.json'))
        self.assertEqual(values['__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES'], 'unset')

    def test_wayland_platform_stays_next_to_an_x11_platform(self):
        self.host_driver()
        self.touch(self.host / 'usr/lib64/libnvidia-egl-wayland.so.1')
        platforms = self.launch()['__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES'].split(':')
        self.assertEqual(platforms, [str(self.stage / name) for name in ('wayland.json', 'xcb.json', 'xlib.json')])

    def test_no_runtime_directory_writes_nothing(self):
        self.host_driver()
        self.stage = ''
        values = self.launch()
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'], 'unset')
class DenyImages(HostEnvFixture):
    """The loader deny list is set only where a bundled SDK is certain to fail on the host.

    Intel MKL, bundled in the Krisp voice SDK, identifies the CPU with cpuid. Under the
    compat identity an AMD host contradicts it, MKL refuses the CPU and the SDK is used
    anyway, which aborts the Riot Client in champ select (issue #443). The Voicemod SDK runs
    AVX2 instructions unconditionally, so on a host without AVX2 the Riot Client dies with
    SIGILL when Play is clicked (issue #447). Refusing a load is only correct where that
    failure is certain, so a host that can run the SDK must not be affected.
    """

    BLOCK = launcher_text('rclol_host_cpu_vendor() {', '# True when the host has a DRM card')
    TAIL = 'printf "%s\\n" "${RCLOL_DENY_IMAGES-unset}"'

    AVX2 = 'fpu sse sse2 avx f16c fma avx2 bmi2'
    NO_AVX2 = 'fpu sse sse2 avx f16c'

    def exported(self, vendor, profile='compat', preset=None, flags=None):
        cpuinfo = Path(self.tmp.name) / 'cpuinfo'
        text = 'processor\t: 0\nvendor_id\t: %s\n' % vendor
        if flags is not None:
            text += 'flags\t\t: %s\n' % flags
        # A second CPU with different flags must not change the answer: only the first
        # flags line is read, like the vendor.
        text += 'processor\t: 1\nvendor_id\t: %s\nflags\t\t: %s\n' % (vendor, self.AVX2)
        cpuinfo.write_text(text)
        extra = {'profile': profile, 'RCLOL_CPUINFO': str(cpuinfo)}
        if preset is not None:
            extra['RCLOL_DENY_IMAGES'] = preset
        return self.run_block(self.BLOCK, self.TAIL, **extra)

    def test_set_for_amd_under_the_compat_identity(self):
        self.assertEqual(self.exported('AuthenticAMD'), 'libkrisp-audio-sdk')

    def test_not_set_for_intel_where_the_sdk_works(self):
        self.assertEqual(self.exported('GenuineIntel'), 'unset')

    def test_set_under_the_host_identity_too(self):
        # macOS never shipped on AMD, so the bundled MKL has no non-Intel path under either
        # profile: refusing the load must not depend on which identity is presented.
        self.assertEqual(self.exported('AuthenticAMD', profile='host'), 'libkrisp-audio-sdk')

    def test_appends_to_an_existing_list(self):
        self.assertEqual(self.exported('AuthenticAMD', preset='other-lib'),
                         'other-lib:libkrisp-audio-sdk')

    def test_voicemod_denied_without_avx2(self):
        # Ivy Bridge, the host of issue #447: AVX but no AVX2.
        self.assertEqual(self.exported('GenuineIntel', flags=self.NO_AVX2), 'libVoicemodUSDK')

    def test_voicemod_kept_with_avx2(self):
        self.assertEqual(self.exported('GenuineIntel', flags=self.AVX2), 'unset')

    def test_avx2_is_matched_as_a_whole_flag(self):
        # avx2 must be its own word; avx512 or a vendor flag that contains it does not count.
        self.assertEqual(self.exported('GenuineIntel', flags='avx avx512f xavx2x'),
                         'libVoicemodUSDK')

    def test_voicemod_denied_under_the_host_identity_too(self):
        # The missing instructions are a hardware limit, whichever identity is presented.
        self.assertEqual(self.exported('GenuineIntel', profile='host', flags=self.NO_AVX2),
                         'libVoicemodUSDK')

    def test_both_images_denied_on_an_amd_host_without_avx2(self):
        # An AMD FX or Phenom host hits both failures.
        self.assertEqual(self.exported('AuthenticAMD', flags=self.NO_AVX2),
                         'libkrisp-audio-sdk:libVoicemodUSDK')

    def test_voicemod_appends_to_an_existing_list(self):
        self.assertEqual(self.exported('GenuineIntel', preset='other-lib', flags=self.NO_AVX2),
                         'other-lib:libVoicemodUSDK')

    def test_cpuinfo_without_flags_stays_silent(self):
        cpuinfo = Path(self.tmp.name) / 'cpuinfo'
        cpuinfo.write_text('processor\t: 0\nvendor_id\t: GenuineIntel\n')
        self.assertEqual(self.run_block(self.BLOCK, self.TAIL,
                                        profile='compat', RCLOL_CPUINFO=str(cpuinfo)), 'unset')

    def test_missing_cpuinfo_stays_silent(self):
        missing = str(Path(self.tmp.name) / 'absent')
        self.assertEqual(self.run_block(self.BLOCK, self.TAIL,
                                        profile='compat', RCLOL_CPUINFO=missing), 'unset')


class ShaderCacheDirectories(HostEnvFixture):
    """Host shader caches: the guest $HOME (/Users/<user>) does not exist on the host."""

    BLOCK = launcher_text('cache_root=${XDG_CACHE_HOME',
                          '# NVIDIA proprietary driver: limit pre-rendered frames.')
    SHOW = 'printf "%s\\n%s\\n" "$MESA_SHADER_CACHE_DIR" "$__GL_SHADER_DISK_CACHE_PATH"'

    def setUp(self):
        super().setUp()
        (self.bin / 'mkdir').symlink_to(shutil.which('mkdir'))

    def test_nvidia_cache_defaults_to_a_host_directory_next_to_mesa(self):
        mesa, nvidia = self.run_block(self.BLOCK, self.SHOW).splitlines()
        self.assertEqual(mesa, str(self.home / '.cache/darling-lol'))
        self.assertEqual(nvidia, str(self.home / '.cache/darling-lol/nvidia'))
        self.assertTrue(Path(nvidia).is_dir())

    def test_nvidia_cache_follows_xdg_cache_home(self):
        cache = Path(self.tmp.name) / 'xdg cache'
        _, nvidia = self.run_block(self.BLOCK, self.SHOW, XDG_CACHE_HOME=str(cache)).splitlines()
        self.assertEqual(nvidia, str(cache / 'darling-lol/nvidia'))
        self.assertTrue(Path(nvidia).is_dir())

    def test_a_cache_path_set_by_the_user_is_kept(self):
        mine = str(Path(self.tmp.name) / 'my nvidia cache')
        _, nvidia = self.run_block(self.BLOCK, self.SHOW,
                                   __GL_SHADER_DISK_CACHE_PATH=mine).splitlines()
        self.assertEqual(nvidia, mine)
        self.assertFalse(Path(mine).exists())

    def test_the_cache_path_is_exported_to_the_guest(self):
        tail = 'sh -c \'printf "%s" "${__GL_SHADER_DISK_CACHE_PATH-unset}"\''
        (self.bin / 'sh').symlink_to(SH)
        self.assertEqual(self.run_block(self.BLOCK, tail),
                         str(self.home / '.cache/darling-lol/nvidia'))


if __name__ == '__main__':
    unittest.main()


class DesktopSessionReport(HostEnvFixture):
    """The launcher's one-line session report and its GNOME/Xwayland notes."""
    BLOCK = launcher_text('session_desktop=${XDG_CURRENT_DESKTOP:-unknown}',
                          '# Experimental native Wayland')

    def report(self, **env):
        script = Path(self.tmp.name) / 'session.sh'
        script.write_text('set -eu\n' + self.BLOCK)
        base = {'PATH': str(self.bin), 'HOME': str(self.home)}
        base.update(env)
        result = subprocess.run([SH, str(script)], env=base,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stderr

    def test_the_session_line_names_the_desktop_and_the_session_type(self):
        self.assertEqual(
            self.report(XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland', DISPLAY=':0'),
            'session: GNOME (wayland)\n')
        self.assertEqual(
            self.report(XDG_CURRENT_DESKTOP='KDE', XDG_SESSION_TYPE='x11', DISPLAY=':0'),
            'session: KDE (x11)\n')

    def test_an_unknown_session_still_reports_one_line(self):
        self.assertEqual(self.report(DISPLAY=':0'), 'session: unknown (unknown)\n')

    def test_a_wayland_session_without_xwayland_warns_once(self):
        stderr = self.report(XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland')
        self.assertIn('Wayland session without DISPLAY', stderr)
        self.assertIn('Xwayland', stderr)

    def test_the_xwayland_warning_is_silent_with_a_display_or_native_client_windows(self):
        with_display = self.report(XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland',
                                   DISPLAY=':0')
        self.assertNotIn('without DISPLAY', with_display)
        # RCLOL_WAYLAND=1 puts the client windows on the compositor, so a
        # missing X11 display is the expected state, not a problem.
        native = self.report(XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland',
                             RCLOL_WAYLAND='1')
        self.assertNotIn('without DISPLAY', native)

    def test_gnome_gets_the_mutter_focus_and_tearing_note_only_for_full_wayland(self):
        full = self.report(XDG_CURRENT_DESKTOP='ubuntu:GNOME', XDG_SESSION_TYPE='wayland',
                           DISPLAY=':0', RCLOL_WAYLAND='1')
        self.assertIn('cannot take focus', full)
        self.assertIn('RCLOL_WAYLAND=game', full)

        for mode in ('game', '0'):
            with self.subTest(mode=mode):
                quiet = self.report(XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland',
                                    DISPLAY=':0', RCLOL_WAYLAND=mode)
                self.assertNotIn('cannot take focus', quiet)

    def test_other_desktops_never_get_the_gnome_note(self):
        stderr = self.report(XDG_CURRENT_DESKTOP='KDE', XDG_SESSION_TYPE='wayland',
                             DISPLAY=':0', RCLOL_WAYLAND='1')
        self.assertEqual(stderr, 'session: KDE (wayland)\n')


class ClientRefreshCap(HostEnvFixture):
    """High-refresh displays cap RCLOL_CLIENT_REFRESH_HZ at 60 Hz unless overridden."""
    BLOCK = launcher_text(
        '# --- darling-lol perf: scheduling & driver latency hints ---',
        '# Vulkan WSI & Mesa optimizations',
    )
    # Inspect from a child shell so the test verifies export, not just shell assignment.
    SEEN = SH + ' -c \'printf "%s:%s\\n" "${RCLOL_REFRESH_HZ-unset}" "${RCLOL_CLIENT_REFRESH_HZ-unset}"\''

    def stub_xrandr(self, rate):
        self.stub('xrandr', (
            'cat <<\'EOF\'\n'
            'Screen 0: minimum 320 x 200, current 2560 x 1440, maximum 16384 x 16384\n'
            f'DP-1 connected primary 2560x1440+0+0\n'
            f'   2560x1440     {rate}*+  144.00   60.00\n'
            'EOF'
        ))

    def probe(self, **extra):
        return self.run_block(self.BLOCK, self.SEEN, **extra)

    def test_high_refresh_display_caps_clients_at_60_and_keeps_game_rate(self):
        self.stub_xrandr('165.00')
        self.assertEqual(self.probe(), '165:60')

    def test_sixty_hz_or_lower_leaves_client_rate_unset(self):
        for rate, expected in (('60.00', '60:unset'), ('50.00', '50:unset')):
            with self.subTest(rate=rate):
                self.stub_xrandr(rate)
                self.assertEqual(self.probe(), expected)

    def test_explicit_refresh_hz_above_60_also_caps_clients_at_60(self):
        self.assertEqual(self.probe(RCLOL_REFRESH_HZ='144'), '144:60')

    def test_explicit_client_refresh_hz_is_preserved(self):
        self.stub_xrandr('165.00')
        for value in ('30', '165'):
            with self.subTest(value=value):
                self.assertEqual(self.probe(RCLOL_CLIENT_REFRESH_HZ=value), f'165:{value}')

    def test_explicit_empty_client_refresh_hz_opts_out_of_cap(self):
        self.stub_xrandr('165.00')
        self.assertEqual(self.probe(RCLOL_CLIENT_REFRESH_HZ=''), '165:')

    def test_invalid_or_out_of_range_refresh_hz_does_not_fail(self):
        for bad in ('abc', '1001', '99999999999999999999'):
            with self.subTest(bad=bad):
                self.assertEqual(self.probe(RCLOL_REFRESH_HZ=bad), f'{bad}:unset')
