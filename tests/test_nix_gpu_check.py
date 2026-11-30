"""The Nix session warns when the host NVIDIA Vulkan driver is hidden (#383)."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('nix_gpu_check', ROOT / 'scripts/nix-gpu-check.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class NixGpuCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.proc = self.root / 'nvidia-version'
        self.proc.write_text('NVRM version: 580.95.05\n')
        self.icd = self.root / 'share/vulkan/icd.d'
        self.icd.mkdir(parents=True)
        self.manifest('lvp_icd.x86_64.json', '/usr/lib/libvulkan_lvp.so')
        # XDG_DATA_DIRS points the search at the fixture; the fixed FHS paths
        # never hold an NVIDIA manifest on a test host without NVIDIA.
        self.env = {'XDG_DATA_DIRS': str(self.root / 'share')}

    def manifest(self, name, library, folder=None):
        path = (folder or self.icd) / name
        path.write_text(json.dumps({'ICD': {'library_path': library}}))
        return path

    def warning(self, **env):
        return check.warning(dict(self.env, **env), nvidia_proc=str(self.proc))

    def test_no_nvidia_driver_means_no_warning(self):
        self.assertIsNone(check.warning(self.env, nvidia_proc=str(self.root / 'missing')))

    def test_only_llvmpipe_visible_warns_and_names_the_fix(self):
        if any(check.is_nvidia(p) for p in check.manifests({})):
            self.skipTest('this host exposes an NVIDIA manifest in a fixed path')
        message = self.warning()
        self.assertIn('llvmpipe', message)
        self.assertIn('nixGL', message)

    def test_visible_nvidia_manifest_is_enough(self):
        self.manifest('nvidia_icd.json', 'libGLX_nvidia.so.0')
        self.assertIsNone(self.warning())

    def test_nixgl_explicit_driver_files_are_honoured(self):
        other = self.root / 'nixgl'
        other.mkdir()
        icd = self.manifest('icd.json', '/nix/store/x-nvidia-x11/lib/libGLX_nvidia.so.0', other)
        self.assertIsNone(self.warning(VK_ICD_FILENAMES=str(icd)))
        self.assertIsNone(self.warning(VK_DRIVER_FILES=str(other)))

    def test_user_manifest_directories_are_searched(self):
        data = self.root / 'data'
        (data / 'vulkan/icd.d').mkdir(parents=True)
        self.manifest('nvidia_icd.json', 'libGLX_nvidia.so.0', data / 'vulkan/icd.d')
        self.assertIsNone(self.warning(XDG_DATA_HOME=str(data)))
        home = self.root / 'home'
        (home / '.config/vulkan/icd.d').mkdir(parents=True)
        self.manifest('nvidia_icd.json', 'libGLX_nvidia.so.0', home / '.config/vulkan/icd.d')
        self.assertIsNone(self.warning(HOME=str(home)))

    def test_additions_are_ignored_while_an_override_is_set(self):
        if any(check.is_nvidia(p) for p in check.manifests({})):
            self.skipTest('this host exposes an NVIDIA manifest in a fixed path')
        extra = self.root / 'extra'
        extra.mkdir()
        nvidia = self.manifest('nvidia_icd.json', 'libGLX_nvidia.so.0', extra)
        lvp = self.icd / 'lvp_icd.x86_64.json'
        self.assertIsNone(self.warning(VK_ADD_DRIVER_FILES=str(nvidia)))
        self.assertIsNotNone(self.warning(VK_ICD_FILENAMES=str(lvp), VK_ADD_DRIVER_FILES=str(nvidia)))

    def test_explicit_cpu_driver_still_warns(self):
        if any(check.is_nvidia(p) for p in check.manifests({})):
            self.skipTest('this host exposes an NVIDIA manifest in a fixed path')
        lvp = self.icd / 'lvp_icd.x86_64.json'
        self.assertIsNotNone(self.warning(VK_ICD_FILENAMES=str(lvp)))


if __name__ == '__main__':
    unittest.main()
