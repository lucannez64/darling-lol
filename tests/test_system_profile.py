"""The single hardware-presentation profile and its launcher/guest handoff."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'tools/system.prop'


def profile_values():
    values = {}
    for raw in PROFILE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        if not separator:
            raise AssertionError(f'invalid system.prop line: {raw!r}')
        if key in values:
            raise AssertionError(f'duplicate system.prop key: {key}')
        values[key] = value
    return values


class SystemProfileTests(unittest.TestCase):
    def test_default_profile_is_compat_and_host_is_opt_out(self):
        # Issue #31: the notarization fallback in security.patch needs COMPAT.
        values = profile_values()
        self.assertEqual(values['profile'], 'compat')
        self.assertEqual(values['profile.default'], 'compat')
        self.assertEqual(values['compat.cpu.brand'],
                         'Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz')
        self.assertEqual(values['compat.gpu.name'], 'mac')
        self.assertEqual(values['compat.gpu.vram'], '4096')
        self.assertEqual(values['compat.memory.bytes'], '17179869184')

    def test_profile_does_not_contain_real_apple_or_account_identifiers(self):
        values = profile_values()
        self.assertNotIn('serial', values)
        self.assertNotIn('uuid', values)
        self.assertNotIn('rom', values)
        self.assertNotIn('token', values)

    def test_launcher_reads_the_profile_and_does_not_pin_mac_defaults(self):
        launcher = (ROOT / 'tools/run-riot-client.sh').read_text()
        self.assertIn('darling-system.prop', launcher)
        self.assertIn('RCLOL_PLATFORM_PROFILE', launcher)
        self.assertNotIn('DARLING_METAL_VRAM_MB:-4096', launcher)
        self.assertNotIn('DARLING_METAL_MAC_GPU_NAME=1', launcher.split('if [ "$profile" = compat ]', 1)[0])

    def test_guest_sysctls_use_the_launcher_values(self):
        xnu = patch_file('xnu').read_text()
        self.assertIn('getenv("RCLOL_CPU_BRAND")', xnu)
        # host_info runs this from dyld before libc exists: a raw environ read,
        # never getenv() (that crashed launchd at boot).
        self.assertIn('darling_environ_value("RCLOL_MEMORY_BYTES")', xnu)
        self.assertIn('darling_configured_memory_bytes()', xnu)
        self.assertNotIn('getenv("RCLOL_MEMORY_BYTES")', xnu)

    def test_install_runtime_preserves_an_existing_profile(self):
        installer = (ROOT / 'scripts/install-runtime.sh').read_text()
        self.assertIn('darling-system.prop', installer)
        self.assertIn('[ ! -e "$prefix/private/etc/darling-system.prop" ]', installer)
        self.assertIn('migrate-system-profile.py "$prefix/private/etc/darling-system.prop"', installer)

    def migrate(self, text):
        import importlib.util
        spec = importlib.util.spec_from_file_location('migrate_system_profile',
                                                      ROOT / 'tools/migrate-system-profile.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.migrate(text)

    def test_migration_moves_an_old_host_default_to_compat_once(self):
        old = '# profile=compat\nprofile=host\nhost.cpu.brand=host\n'
        new, changed = self.migrate(old)
        self.assertTrue(changed)
        self.assertIn('\nprofile=compat\n', new)
        self.assertIn('# profile=compat\n', new)
        self.assertTrue(new.endswith('profile.default=compat\n'))
        # After the marker, an explicit HOST choice is kept.
        chosen = new.replace('\nprofile=compat\n', '\nprofile=host\n')
        self.assertEqual(self.migrate(chosen), (chosen, False))

    def test_migration_ignores_lines_the_readers_ignore(self):
        new, changed = self.migrate('profile=host\n profile=compat\n')
        self.assertTrue(changed)
        self.assertTrue(new.startswith('profile=compat\n profile=compat\n'))

    def test_migration_replaces_the_old_i9_brand_only(self):
        new, _ = self.migrate('profile=compat\n'
                              'compat.cpu.brand=Intel(R) Core(TM) i9-9980HK CPU @ 2.40GHz\n')
        self.assertIn('compat.cpu.brand=Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz\n', new)
        self.assertNotIn('9980HK', new)
        custom = 'profile=compat\ncompat.cpu.brand=Intel(R) Xeon(R) W-3245 CPU @ 3.20GHz\n'
        self.assertIn('W-3245', self.migrate(custom)[0])

    def test_migration_keeps_compat_and_the_current_template(self):
        new, changed = self.migrate('profile=compat\n')
        self.assertTrue(changed)
        self.assertIn('profile=compat\n', new)
        template = PROFILE.read_text()
        self.assertEqual(self.migrate(template), (template, False))

    def launcher_handoff(self, profile, **extra):
        launcher = (ROOT / 'tools/run-riot-client.sh').read_text()
        start = launcher.index('system_prop=')
        end = launcher.index('# Opt-in partial recovery:')
        with tempfile.TemporaryDirectory() as folder:
            prefix = Path(folder) / 'prefix'
            (prefix / 'private/etc').mkdir(parents=True)
            (prefix / 'private/etc/darling-system.prop').write_text(PROFILE.read_text())
            block = Path(folder) / 'profile-block.sh'
            block.write_text(launcher[start:end])
            env = {
                'PATH': os.environ['PATH'], 'HOME': folder, 'prefix_dir': str(prefix),
                'runner_dir': str(ROOT / 'tools'), 'RCLOL_PLATFORM_PROFILE': profile,
            }
            env.update(extra)
            script = ('. "$1"; '
                      'printf "profile=%s\\ncpu=%s\\ngpu=%s\\nvram=%s\\nmetal_mac=%s\\nmetal_vram=%s\\nsip=%s\\n" '
                      '"$RCLOL_PLATFORM_PROFILE" "$RCLOL_CPU_BRAND" "$RCLOL_GPU_NAME" '
                      '"$RCLOL_GPU_VRAM_MB" "${DARLING_METAL_MAC_GPU_NAME-}" "${DARLING_METAL_VRAM_MB-}" '
                      '"$sip_mode"')
            result = subprocess.run(['sh', '-c', script, 'sh', str(block)], env=env,
                                    check=True, capture_output=True, text=True)
        return dict(line.split('=', 1) for line in result.stdout.splitlines())

    def test_launcher_uses_the_file_default_compat(self):
        self.assertEqual(self.launcher_handoff('')['profile'], 'compat')

    def test_launcher_falls_back_to_compat_on_an_invalid_profile(self):
        self.assertEqual(self.launcher_handoff('Compat')['profile'], 'compat')

    def test_launcher_honours_explicit_host_and_compat(self):
        host = self.launcher_handoff('host')
        self.assertEqual(host['profile'], 'host')
        self.assertTrue(host['cpu'])
        self.assertEqual(host['gpu'], 'host')
        self.assertEqual(host['metal_mac'], '')
        self.assertEqual(host['metal_vram'], '')

        compat = self.launcher_handoff('compat')
        self.assertEqual(compat['profile'], 'compat')
        self.assertEqual(compat['cpu'], 'Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz')
        self.assertEqual(compat['gpu'], 'mac')
        self.assertEqual(compat['vram'], '4096')
        self.assertEqual(compat['metal_mac'], '1')
        self.assertEqual(compat['metal_vram'], '4096')

    def test_compat_keeps_user_metal_overrides(self):
        compat = self.launcher_handoff('compat', DARLING_METAL_MAC_GPU_NAME='0',
                                       DARLING_METAL_VRAM_MB='8192')
        self.assertEqual(compat['metal_mac'], '0')
        self.assertEqual(compat['metal_vram'], '8192')

    def launcher_handoff_raw(self, profile, **extra):
        launcher = (ROOT / 'tools/run-riot-client.sh').read_text()
        start = launcher.index('system_prop=')
        end = launcher.index('# Opt-in partial recovery:')
        with tempfile.TemporaryDirectory() as folder:
            prefix = Path(folder) / 'prefix'
            (prefix / 'private/etc').mkdir(parents=True)
            (prefix / 'private/etc/darling-system.prop').write_text(PROFILE.read_text())
            block = Path(folder) / 'profile-block.sh'
            block.write_text(launcher[start:end])
            env = {
                'PATH': os.environ['PATH'], 'HOME': folder, 'prefix_dir': str(prefix),
                'runner_dir': str(ROOT / 'tools'), 'RCLOL_PLATFORM_PROFILE': profile,
            }
            env.update(extra)
            return subprocess.run(['sh', '-c', '. "$1"', 'sh', str(block)], env=env,
                                  check=True, capture_output=True, text=True)

    def test_compat_warns_when_perf_event_paranoid_blocks_perf(self):
        with tempfile.TemporaryDirectory() as folder:
            sysctl = Path(folder) / 'perf_event_paranoid'
            sysctl.write_text('3\n')
            compat = self.launcher_handoff_raw('compat', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl))
            self.assertIn('WARNING: kernel.perf_event_paranoid=3', compat.stderr)
            self.assertIn('sudo sysctl kernel.perf_event_paranoid=2', compat.stderr)

            host = self.launcher_handoff_raw('host', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl))
            self.assertNotIn('perf_event_paranoid', host.stderr)

            for allowed in ('2\n', '-1\n'):
                sysctl.write_text(allowed)
                ok = self.launcher_handoff_raw('compat', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl),
                                               RCLOL_PERF_EVENT_OPEN_RESULT='ok')
                self.assertNotIn('perf_event_paranoid', ok.stderr)
                self.assertNotIn('perf_event_open is refused', ok.stderr)

    def test_compat_warns_when_a_sandbox_refuses_perf_event_open(self):
        with tempfile.TemporaryDirectory() as folder:
            sysctl = Path(folder) / 'perf_event_paranoid'
            sysctl.write_text('2\n')
            blocked = self.launcher_handoff_raw('compat', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl),
                                                RCLOL_PERF_EVENT_OPEN_RESULT='EPERM')
            self.assertIn('WARNING: perf_event_open is refused (EPERM)', blocked.stderr)
            self.assertIn('seccomp', blocked.stderr)
            # The paranoid warning already explains a refusal it causes.
            sysctl.write_text('3\n')
            paranoid = self.launcher_handoff_raw('compat', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl),
                                                 RCLOL_PERF_EVENT_OPEN_RESULT='EACCES')
            self.assertNotIn('perf_event_open is refused', paranoid.stderr)
            # HOST never needs perf_event_open.
            host = self.launcher_handoff_raw('host', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl),
                                             RCLOL_PERF_EVENT_OPEN_RESULT='EPERM')
            self.assertNotIn('perf_event_open', host.stderr)

    def test_compat_runs_the_real_probe_without_an_override(self):
        with tempfile.TemporaryDirectory() as folder:
            sysctl = Path(folder) / 'perf_event_paranoid'
            sysctl.write_text('2\n')
            result = self.launcher_handoff_raw('compat', RCLOL_PERF_EVENT_PARANOID_PATH=str(sysctl))
            # Whatever this host answers, the probe runs and never breaks the launch.
            self.assertNotIn('Traceback', result.stderr)

    def test_compat_enables_sip_enforcement_by_default_with_opt_out(self):
        compat = self.launcher_handoff('compat')
        self.assertEqual(compat['sip'], 'on')
        opt_out = self.launcher_handoff('compat', RCLOL_SIP_ENFORCE='0')
        self.assertEqual(opt_out['sip'], 'off')
        explicit = self.launcher_handoff('compat', DARLING_SIP_ENFORCE='0')
        self.assertEqual(explicit['sip'], 'off')
        host = self.launcher_handoff('host')
        self.assertEqual(host['sip'], 'off')
        forced = self.launcher_handoff('host', DARLING_SIP_ENFORCE='1')
        self.assertEqual(forced['sip'], 'on')


if __name__ == '__main__':
    unittest.main()
