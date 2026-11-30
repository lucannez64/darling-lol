"""system_profiler hardware/software overviews, with stub guest commands; never starts Darling."""
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/darling-system_profiler.sh'

IOREG = '''+-o MacBookPro16,1  <class IOPlatformExpertDevice, id 0x100000110, registered, matched, active, busy 0 (0 ms), retain 30>
    {
      "IOPlatformSerialNumber" = "USER-SUPPLIED"
      "model" = <"MacBookPro16,1">
      "manufacturer" = <"Apple Inc.">
      "IOPlatformUUID" = "8E1F2A3B-4C5D-4E6F-8A7B-9C0D1E2F3A4B"
      "provisioning_UDID" = "8E1F2A3B-4C5D-4E6F-8A7B-9C0D1E2F3A4B"
      "ROM" = <0a1b2c3d4e5f>
    }
'''
SYSCTL = {
    'hw.physicalcpu': '8', 'hw.packages': '1', 'hw.memsize': str(32 << 30),
    'machdep.cpu.brand_string': 'AMD Ryzen 7 5800X 8-Core Processor & more',
    'hw.l2cachesize': str(512 << 10), 'hw.l3cachesize': str(32 << 20), 'hw.cpufrequency': '3800000000',
}

# SPDisplaysDataType of a MacBookPro16,1 (Radeon Pro 5500M 4 GB) on macOS 13, GPU entries only.
MAC_IGPU = {
    '_name': 'kHW_IntelUHDGraphics630Item', '_spdisplays_vram': '1536 MB',
    'spdisplays_automatic_graphics_switching': 'spdisplays_supported', 'spdisplays_device-id': '0x3e9b',
    'spdisplays_gmux-version': '5.0.0', 'spdisplays_mtlgpufamilysupport': 'spdisplays_metal3',
    'spdisplays_revision-id': '0x0002', 'spdisplays_vendor': 'Intel', 'spdisplays_vram_shared': '1536 MB',
    'sppci_bus': 'spdisplays_builtin', 'sppci_device_type': 'spdisplays_gpu',
    'sppci_model': 'Intel UHD Graphics 630',
}
MAC_DGPU = {
    '_name': 'kHW_AMDRadeonPro5500MItem',
    'spdisplays_automatic_graphics_switching': 'spdisplays_supported', 'spdisplays_device-id': '0x7340',
    'spdisplays_efi-version': '01.A1.190', 'spdisplays_gmux-version': '5.0.0',
    'spdisplays_mtlgpufamilysupport': 'spdisplays_metal3', 'spdisplays_optionrom-version': '113-D32206U1-020',
    'spdisplays_pcie_width': 'x16', 'spdisplays_revision-id': '0x0040',
    'spdisplays_rom-revision': '113-D3220E-190', 'spdisplays_vbios-version': '113-D32206U1-020',
    'spdisplays_vendor': 'sppci_vendor_amd', 'spdisplays_vram': '4 GB',
    'sppci_bus': 'spdisplays_pcie_device', 'sppci_device_type': 'spdisplays_gpu',
    'sppci_model': 'AMD Radeon Pro 5500M',
}
MAC_TEXT = '''Graphics/Displays:

    Intel UHD Graphics 630:

      Chipset Model: Intel UHD Graphics 630
      Type: GPU
      Bus: Built-In
      VRAM (Dynamic, Max): 1536 MB
      Vendor: Intel
      Device ID: 0x3e9b
      Revision ID: 0x0002
      Automatic Graphics Switching: Supported
      gMux Version: 5.0.0
      Metal Support: Metal 3

    AMD Radeon Pro 5500M:

      Chipset Model: AMD Radeon Pro 5500M
      Type: GPU
      Bus: PCIe
      PCIe Lane Width: x16
      VRAM (Total): 4 GB
      Vendor: AMD (0x1002)
      Device ID: 0x7340
      Revision ID: 0x0040
      ROM Revision: 113-D3220E-190
      VBIOS Version: 113-D32206U1-020
      Option ROM Version: 113-D32206U1-020
      EFI Driver Version: 01.A1.190
      Automatic Graphics Switching: Supported
      gMux Version: 5.0.0
      Metal Support: Metal 3

'''


class SystemProfilerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.bin = Path(self.folder.name)
        self.stub('sysctl', 'import sys\nvalues = %r\nname = sys.argv[-1]\n'
                  'if name not in values: sys.exit(1)\nprint(values[name])' % SYSCTL)
        self.stub('sw_vers', 'import sys\nprint({"-productName": "macOS", "-productVersion": "11.7.4", '
                  '"-buildVersion": "20G1120"}[sys.argv[1]])')
        self.stub('uname', 'print("Darwin 20.6.0")')
        self.stub('hostname', 'print("darling")')
        self.stub('ioreg', 'import sys\nsys.stdout.write(%r)' % IOREG)

    def tearDown(self):
        self.folder.cleanup()

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!%s\n%s\n' % (sys.executable, body))
        path.chmod(0o755)

    def run_profiler(self, *args, env=None):
        child_env = {'PATH': '%s:%s' % (self.bin, os.environ['PATH']), 'USER': 'player'}
        child_env.update(env or {})
        return subprocess.run(['sh', str(SCRIPT), *args], env=child_env, check=True, capture_output=True, text=True).stdout

    def drm_root(self, vendor='0x1002', device='0x67ff', vram=4 << 30):
        root = Path(self.folder.name) / 'system-root'
        device_dir = root / 'sys/class/drm/card0/device'
        device_dir.mkdir(parents=True)
        (device_dir / 'vendor').write_text(vendor + '\n')
        (device_dir / 'device').write_text(device + '\n')
        (device_dir / 'mem_info_vram_total').write_text(str(vram) + '\n')
        return root

    def display(self, root, **env):
        child_env = {'RCLOL_SYSTEM_ROOT': str(root)}
        child_env.update(env)
        return self.xml_items('SPDisplaysDataType', env=child_env)

    def xml_items(self, data_type, env=None):
        report = plistlib.loads(self.run_profiler('-xml', data_type, env=env).encode())
        self.assertEqual(report[0]['_dataType'], data_type)
        return report[0]['_items'][0]

    def test_hardware_reports_iokit_identity_and_sysctl_values(self):
        item = self.xml_items('SPHardwareDataType')
        self.assertEqual(item, {
            '_name': 'hardware_overview', 'machine_name': 'MacBook Pro', 'machine_model': 'MacBookPro16,1',
            'cpu_type': 'AMD Ryzen 7 5800X 8-Core Processor & more', 'current_processor_speed': '3.8 GHz',
            'packages': 1, 'number_processors': 8, 'l2_cache_core': '512 KB', 'l3_cache': '32 MB',
            'physical_memory': '32 GB', 'serial_number': 'USER-SUPPLIED',
            'platform_UUID': '8E1F2A3B-4C5D-4E6F-8A7B-9C0D1E2F3A4B',
            'provisioning_UDID': '8E1F2A3B-4C5D-4E6F-8A7B-9C0D1E2F3A4B',
        })
        text = self.run_profiler('SPHardwareDataType')
        self.assertIn('      Serial Number (system): USER-SUPPLIED\n', text)
        self.assertIn('      Model Name: MacBook Pro\n', text)

    def test_missing_iokit_and_sysctl_values_are_omitted(self):
        self.stub('ioreg', 'import sys\nsys.exit(1)')
        self.stub('sysctl', 'import sys\nsys.exit(1)')
        self.assertEqual(self.xml_items('SPHardwareDataType'), {'_name': 'hardware_overview'})
        self.assertNotIn('Serial Number', self.run_profiler('SPHardwareDataType'))

    def test_software_overview(self):
        item = self.xml_items('SPSoftwareDataType')
        self.assertEqual(item, {
            '_name': 'os_overview', 'os_version': 'macOS 11.7.4 (20G1120)', 'kernel_version': 'Darwin 20.6.0',
            'boot_volume': 'Macintosh HD', 'boot_mode': 'normal_boot', 'local_host_name': 'darling',
            'user_name': 'player',
        })
        self.assertIn('      Boot Mode: Normal\n', self.run_profiler('SPSoftwareDataType'))

    def test_listed_and_default_types(self):
        listed = self.run_profiler('-listDataTypes')
        self.assertIn('SPHardwareDataType', listed)
        self.assertIn('SPSoftwareDataType', listed)
        types = [entry['_dataType'] for entry in plistlib.loads(self.run_profiler('-xml').encode())]
        self.assertEqual(types[:2], ['SPHardwareDataType', 'SPSoftwareDataType'])

    def test_host_display_reports_host_card_by_default(self):
        item = self.display(self.drm_root(), RCLOL_PLATFORM_PROFILE='host',
                            RCLOL_GPU_NAME='host', RCLOL_GPU_VRAM_MB='host')
        self.assertEqual(item['sppci_model'], 'AMD Graphics')
        self.assertEqual(item['spdisplays_device-id'], '0x67ff')
        self.assertEqual(item['spdisplays_vendor'], 'AMD (0x1002)')
        self.assertEqual(item['spdisplays_vram'], '4096 MB')
        self.assertEqual(item['spdisplays_bus'], 'spdisplays_builtin')

    def test_compat_display_is_opt_in_and_matches_metal_for_amd(self):
        item = self.display(self.drm_root(), RCLOL_PLATFORM_PROFILE='compat',
                            RCLOL_GPU_NAME='mac', RCLOL_GPU_VRAM_MB='4096')
        self.assertEqual(item, MAC_DGPU)

    def test_compat_display_presents_nvidia_as_the_mac_discrete_gpu(self):
        # No Mac that runs macOS 14 has an NVIDIA GPU; iokitd and Metal present
        # the same Radeon Pro 5500M.
        item = self.display(self.drm_root('0x10de', '0x1b80', 6 << 30),
                            RCLOL_PLATFORM_PROFILE='compat', RCLOL_GPU_NAME='mac',
                            RCLOL_GPU_VRAM_MB='4096')
        self.assertEqual(item, MAC_DGPU)

    def cards_root(self, *cards):
        """A host /sys with one card per (vendor, device, VRAM bytes or None), in card order."""
        root = Path(self.folder.name) / 'cards-root'
        for index, (vendor, device, vram) in enumerate(cards):
            device_dir = root / ('sys/class/drm/card%d/device' % index)
            device_dir.mkdir(parents=True)
            (device_dir / 'vendor').write_text(vendor + '\n')
            (device_dir / 'device').write_text(device + '\n')
            if vram is not None:
                (device_dir / 'mem_info_vram_total').write_text('%d\n' % vram)
        return root

    def mac_env(self, root, vram='4096'):
        return {'RCLOL_SYSTEM_ROOT': str(root), 'RCLOL_PLATFORM_PROFILE': 'compat',
                'RCLOL_GPU_NAME': 'mac', 'RCLOL_GPU_VRAM_MB': vram}

    def items(self, env):
        return plistlib.loads(self.run_profiler('-xml', 'SPDisplaysDataType', env=env).encode())[0]['_items']

    def test_compat_display_lists_what_the_mac_lists_for_both_gpus(self):
        env = self.mac_env(self.cards_root(('0x8086', '0x9a49', None), ('0x10de', '0x2489', None)))
        self.assertEqual(self.run_profiler('SPDisplaysDataType', env=env), MAC_TEXT)
        self.assertEqual(self.items(env), [MAC_IGPU, MAC_DGPU])

    def test_compat_xml_keys_are_sorted_like_macos(self):
        env = self.mac_env(self.cards_root(('0x8086', '0x9a49', None), ('0x10de', '0x2489', None)))
        entries = self.run_profiler('-xml', 'SPDisplaysDataType', env=env).split('<dict>')[2:]
        self.assertEqual(len(entries), 2)
        for entry, expected in zip(entries, (MAC_IGPU, MAC_DGPU)):
            keys = re.findall(r'<key>([^<]+)</key>', entry)
            self.assertEqual(keys, sorted(expected))

    def test_compat_apu_beside_a_dgpu_gets_both_mac_entries(self):
        env = self.mac_env(self.cards_root(('0x1002', '0x1638', 512 << 20), ('0x1002', '0x73df', 12 << 30)))
        self.assertEqual(self.items(env), [MAC_IGPU, MAC_DGPU])

    def test_compat_card_of_another_vendor_keeps_host_fields(self):
        env = self.mac_env(self.cards_root(('0x10de', '0x2489', None), ('0x1af4', '0x1050', None)))
        discrete, other = self.items(env)
        self.assertEqual(discrete, MAC_DGPU)
        self.assertEqual(other, {
            '_name': 'Display', 'spdisplays_bus': 'spdisplays_builtin', 'spdisplays_device-id': '0x1050',
            'spdisplays_vendor': 'Display (0x1af4)', 'spdisplays_vram': '4096 MB',
            'sppci_model': 'Display', 'sppci_device_type': 'spdisplays_gpu'})

    def test_host_name_with_a_separator_stays_a_host_entry(self):
        # The name is free text (RCLOL_GPU_NAME, or NVIDIA's /proc model line).
        env = {'RCLOL_SYSTEM_ROOT': str(self.cards_root(('0x8086', '0x9a49', None))),
               'RCLOL_PLATFORM_PROFILE': 'compat', 'RCLOL_GPU_NAME': 'Foo|mac_dgpu'}
        self.assertEqual(self.items(env), [{
            '_name': 'Foo', 'spdisplays_bus': 'spdisplays_mac_dgpu|builtin', 'spdisplays_device-id': '0x9a49',
            'spdisplays_vendor': 'Foo (0x8086)', 'sppci_model': 'Foo', 'sppci_device_type': 'spdisplays_gpu'}])
        self.assertEqual(self.run_profiler('SPDisplaysDataType', env=env), (
            'Graphics/Displays:\n\n    Foo:\n\n      Chipset Model: Foo\n      Type: GPU\n'
            '      Bus: Built-In\n      Vendor: Foo (0x8086)\n      Device ID: 0x9a49\n\n'))

    def test_compat_vram_is_in_gigabytes_when_whole(self):
        root = self.drm_root()
        for megabytes, text in (('8192', '8 GB'), ('3000', '3000 MB'), ('08192', '8 GB'), ('02000', '2000 MB')):
            env = self.mac_env(root, megabytes)
            self.assertEqual(self.items(env)[0]['spdisplays_vram'], text)
            self.assertIn('      VRAM (Total): %s\n' % text, self.run_profiler('SPDisplaysDataType', env=env))

    def test_host_display_output_is_unchanged(self):
        # The exact bytes of the host report, text and -xml: key order included.
        root = self.cards_root(('0x1002', '0x67ff', 4 << 30), ('0x8086', '0x9bc4', None))
        env = {'RCLOL_SYSTEM_ROOT': str(root), 'RCLOL_PLATFORM_PROFILE': 'host',
               'RCLOL_GPU_NAME': 'host', 'RCLOL_GPU_VRAM_MB': 'host'}
        self.assertEqual(self.run_profiler('SPDisplaysDataType', env=env), (
            'Graphics/Displays:\n\n'
            '    AMD Graphics:\n\n      Chipset Model: AMD Graphics\n      Type: GPU\n'
            '      Bus: Built-In\n      VRAM (Total): 4096 MB\n      Vendor: AMD (0x1002)\n'
            '      Device ID: 0x67ff\n\n'
            '    Intel Graphics:\n\n      Chipset Model: Intel Graphics\n      Type: GPU\n'
            '      Bus: Built-In\n      Vendor: Intel (0x8086)\n      Device ID: 0x9bc4\n\n'))
        xml = self.run_profiler('-xml', 'SPDisplaysDataType', env=env)
        self.assertIn(
            '   <dict>\n'
            '    <key>_name</key><string>AMD Graphics</string>\n'
            '    <key>spdisplays_bus</key><string>spdisplays_builtin</string>\n'
            '    <key>spdisplays_device-id</key><string>0x67ff</string>\n'
            '    <key>spdisplays_vendor</key><string>AMD (0x1002)</string>\n'
            '    <key>spdisplays_vram</key><string>4096 MB</string>\n'
            '    <key>sppci_model</key><string>AMD Graphics</string>\n'
            '    <key>sppci_device_type</key><string>spdisplays_gpu</string>\n'
            '   </dict>\n'
            '   <dict>\n'
            '    <key>_name</key><string>Intel Graphics</string>\n'
            '    <key>spdisplays_bus</key><string>spdisplays_builtin</string>\n'
            '    <key>spdisplays_device-id</key><string>0x9bc4</string>\n'
            '    <key>spdisplays_vendor</key><string>Intel (0x8086)</string>\n'
            '    <key>sppci_model</key><string>Intel Graphics</string>\n'
            '    <key>sppci_device_type</key><string>spdisplays_gpu</string>\n'
            '   </dict>\n', xml)

    def test_host_name_keeps_nvidia_identity(self):
        item = self.display(self.drm_root('0x10de', '0x1b80', 6 << 30),
                            RCLOL_PLATFORM_PROFILE='compat', RCLOL_GPU_NAME='host')
        self.assertEqual(item['spdisplays_device-id'], '0x1b80')
        self.assertEqual(item['spdisplays_vendor'], 'NVIDIA (0x10de)')

    def test_standalone_run_reads_the_installed_profile(self):
        prop = Path(self.folder.name) / 'darling-system.prop'
        prop.write_text('profile=host\nprofile=compat\ncompat.gpu.name=mac\ncompat.gpu.vram=4096\n')
        item = self.display(self.drm_root(), RCLOL_SYSTEM_PROP=str(prop))
        self.assertEqual(item['sppci_model'], 'AMD Radeon Pro 5500M')
        self.assertEqual(item['spdisplays_vram'], '4 GB')

    def test_launcher_handoff_wins_over_the_installed_profile(self):
        prop = Path(self.folder.name) / 'darling-system.prop'
        prop.write_text('profile=compat\ncompat.gpu.name=mac\ncompat.gpu.vram=4096\n')
        item = self.display(self.drm_root(), RCLOL_SYSTEM_PROP=str(prop), RCLOL_PLATFORM_PROFILE='host',
                            RCLOL_GPU_NAME='host', RCLOL_GPU_VRAM_MB='host')
        self.assertNotEqual(item['sppci_model'], 'AMD Radeon Pro 5500M')

    def test_nvidia_proc_model_pcie_bus_and_host_vram_fallback(self):
        root = Path(self.folder.name) / 'nvidia-root'
        device_dir = root / 'sys/class/drm/card1/device'
        device_dir.mkdir(parents=True)
        (device_dir / 'vendor').write_text('0x10de\n')
        (device_dir / 'device').write_text('0x2489\n')
        (device_dir / 'uevent').write_text('DRIVER=nvidia\nPCI_SLOT_NAME=0000:05:00.0\n')
        nv_info = root / 'proc/driver/nvidia/gpus/0000:05:00.0'
        nv_info.mkdir(parents=True)
        (nv_info / 'information').write_text('Model: \t\t NVIDIA GeForce RTX 3060 Ti\nBus Type: \t PCIe\n')
        item = self.display(root, RCLOL_PLATFORM_PROFILE='host', RCLOL_GPU_NAME='host',
                            RCLOL_GPU_VRAM_MB='host', RCLOL_HOST_GPU_VRAM_MB='8192')
        self.assertEqual(item, {
            '_name': 'NVIDIA GeForce RTX 3060 Ti', 'spdisplays_bus': 'spdisplays_pcie',
            'spdisplays_device-id': '0x2489', 'spdisplays_vendor': 'NVIDIA (0x10de)',
            'spdisplays_vram': '8192 MB', 'sppci_model': 'NVIDIA GeForce RTX 3060 Ti',
            'sppci_device_type': 'spdisplays_gpu'})
        text = self.run_profiler('SPDisplaysDataType', env={
            'RCLOL_SYSTEM_ROOT': str(root), 'RCLOL_PLATFORM_PROFILE': 'host', 'RCLOL_GPU_NAME': 'host',
            'RCLOL_GPU_VRAM_MB': 'host', 'RCLOL_HOST_GPU_VRAM_MB': '8192'})
        self.assertEqual(text, (
            'Graphics/Displays:\n\n    NVIDIA GeForce RTX 3060 Ti:\n\n'
            '      Chipset Model: NVIDIA GeForce RTX 3060 Ti\n      Type: GPU\n      Bus: PCIe\n'
            '      VRAM (Total): 8192 MB\n      Vendor: NVIDIA (0x10de)\n      Device ID: 0x2489\n\n'))

    def test_host_vram_fallback_is_not_applied_to_non_nvidia_cards(self):
        root = Path(self.folder.name) / 'intel-root'
        device_dir = root / 'sys/class/drm/card0/device'
        device_dir.mkdir(parents=True)
        (device_dir / 'vendor').write_text('0x8086\n')
        (device_dir / 'device').write_text('0x9bc4\n')
        item = self.display(root, RCLOL_PLATFORM_PROFILE='host', RCLOL_GPU_NAME='host',
                            RCLOL_GPU_VRAM_MB='host', RCLOL_HOST_GPU_VRAM_MB='8192')
        self.assertNotIn('8192', item.get('spdisplays_vram', ''))


if __name__ == '__main__':
    unittest.main()
