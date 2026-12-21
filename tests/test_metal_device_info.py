"""Compile tools/test-metal-device-info.cpp against MTLDeviceInfo.h as the metal queue leaves it.

#412: upstream Metal (ecc27af9 gitlink) ships private-include/Metal/MTLDeviceInfo.h and MTLDevice
delegates supportsFamily/supportsFeatureSet to it (src/Metal/MTLDevice.mm); the queue adds the
MacBookPro16,1 presentation helpers.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADER = 'private-include/Metal/MTLDeviceInfo.h'


def header_from_patch():
    return patched_text('metal', HEADER)


def device_source():
    return patched_text('metal', 'src/Metal/MTLDevice.mm')


class MetalDeviceInfoTests(unittest.TestCase):
    def test_host_check_passes(self):
        compiler = shutil.which('c++')
        if not compiler:
            self.skipTest('no C++ compiler')
        with tempfile.TemporaryDirectory() as folder:
            include = Path(folder) / 'include/Metal'
            include.mkdir(parents=True)
            (include / 'MTLDeviceInfo.h').write_text(header_from_patch())
            binary = Path(folder) / 'test-metal-device-info'
            build = subprocess.run([compiler, '-std=c++17', '-Wall', '-Werror', '-I', str(include.parent),
                                    str(ROOT / 'tools/test-metal-device-info.cpp'), '-o', str(binary)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn('METAL_DEVICE_INFO failures=0 pass=1', result.stdout)
            self.assertIn('PASS registry ID is non-zero', result.stdout)
            self.assertIn('PASS Mac GPU name', result.stdout)
            self.assertIn('PASS GPU family queries', result.stdout)
            self.assertIn('PASS feature set queries', result.stdout)

    def test_mtldevice_delegates_family_and_feature_set_queries(self):
        source = device_source()
        self.assertRegex(source, r'- \(BOOL\)supportsFamily: \(MTLGPUFamily\)gpuFamily\s*\{\s*return MTLDeviceInfo::supportsFamily\(gpuFamily\);')
        self.assertRegex(source, r'- \(BOOL\)supportsFeatureSet: \(MTLFeatureSet\)featureSet\s*\{\s*return MTLDeviceInfo::supportsFeatureSet\(featureSet\);')
        self.assertNotRegex(source, r'supports(?:Family|FeatureSet):[^{]*\{\s*return YES;')

    def test_mtldevice_reports_the_working_set_of_its_mac_name(self):
        # The VRAM override must not be applied to a device named as the UHD 630.
        source = device_source()
        self.assertIn('workingSet = MTLDeviceInfo::reportedWorkingSet(nameOverridden ? nullptr : mac, vramOverride, workingSet);',
                      source)
        self.assertNotIn('workingSet = vramOverride;', source)


if __name__ == '__main__':
    unittest.main()
