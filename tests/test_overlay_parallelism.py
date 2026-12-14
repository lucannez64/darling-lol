"""The overlay builders run concurrently without losing their ordering constraints."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load_worker_count(path):
    tree = ast.parse(Path(path).read_text())
    fn = next(node for node in tree.body
              if isinstance(node, ast.FunctionDef) and node.name == '_worker_count')
    namespace = {'os': os}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(path), 'exec'), namespace)
    return namespace['_worker_count']


class OverlayPoolTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / 'tools/install-riot-gpu-runtime.sh').read_text()

    def test_metal_runs_after_the_independent_pool(self):
        list_start = self.script.index("printf '%s\\n' \\")
        pool = self.script.index('sh tools/run-parallel.sh')
        metal = self.script.index('python3 tools/build-riot-metal-runtime.py')
        self.assertLess(list_start, pool)
        self.assertLess(pool, metal)
        builders = self.script[list_start:pool]
        self.assertIn('build-riot-indium-runtime.py', builders)
        self.assertNotIn('build-riot-metal-runtime.py', builders)

    def test_every_builder_goes_through_the_pool(self):
        builders = self.script[self.script.index("printf '%s\\n' \\"):
                               self.script.index('sh tools/run-parallel.sh')]
        for name in ('build-riot-x11-runtime.py', 'build-riot-server-runtime.py',
                     'build-m58f333-iosurface.py'):
            self.assertIn("'python3 tools/%s'" % name, builders)
        # Metal is the only builder allowed outside the pool: it waits for it.
        direct = [line.strip() for line in self.script.splitlines()
                  if line.strip().startswith('python3 tools/build-')]
        self.assertEqual(direct, ['python3 tools/build-riot-metal-runtime.py'])


class BuilderWorkerCountTests(unittest.TestCase):
    BUILDERS = (
        'tools/build-riot-libc-runtime.py',
        'tools/build-riot-platform-strings.py',
        'tools/build-riot-objc-runtime.py',
        'tools/build-riot-corefoundation-runtime.py',
        'build/runtime/tools/build-riot-libc-runtime.py',
        'build/runtime/tools/build-riot-platform-strings.py',
        'build/runtime/tools/build-riot-objc-runtime.py',
        'build/runtime/tools/build-riot-corefoundation-runtime.py',
    )

    def test_worker_count_scales_with_cpu_and_respects_overrides(self):
        for rel in self.BUILDERS:
            path = ROOT / rel
            if not path.is_file():
                # configure.py renders build/runtime/tools; a fresh clone has none yet.
                if rel.startswith('build/'):
                    continue
                self.fail(f'Missing builder {rel}')
            worker_count = load_worker_count(path)
            with self.subTest(builder=rel):
                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop('RCLOL_PARALLEL_JOBS', None)
                    os.environ.pop('JOBS', None)
                    with patch.object(os, 'cpu_count', return_value=16):
                        self.assertEqual(worker_count(), 16)
                    with patch.object(os, 'cpu_count', return_value=None):
                        self.assertEqual(worker_count(), 6)
                with patch.dict(os.environ, {'RCLOL_PARALLEL_JOBS': '10', 'JOBS': '4'}):
                    self.assertEqual(worker_count(), 10)
                with patch.dict(os.environ, {'RCLOL_PARALLEL_JOBS': '0', 'JOBS': '5'}):
                    self.assertEqual(worker_count(), 5)
                with patch.dict(os.environ, {'RCLOL_PARALLEL_JOBS': 'bad', 'JOBS': '-1'}):
                    with patch.object(os, 'cpu_count', return_value=12):
                        self.assertEqual(worker_count(), 12)


class ProbeSkipTests(unittest.TestCase):
    PROBE_BUILDERS = (
        'build-m58f333-iosurface.py',
        'build-m58f327-opengl.py',
        'build-m58f341-corevideo.py',
        'build-riot-x11-runtime.py',
        'build-riot-appkit-runtime.py',
        'build-riot-coretext-runtime.py',
        'build-riot-carboncore-runtime.py',
        'build-riot-kqueue-runtime.py',
        'build-riot-malloc-runtime.py',
        'build-riot-pthread-runtime.py',
        'build-riot-audio-runtime.py',
        'build-riot-objc-runtime.py',
        'build-riot-cxxabi-runtime.py',
        'build-riot-metal-runtime.py',
    )

    def test_gpu_runtime_installer_skips_probes_by_default(self):
        script = (ROOT / 'tools/install-riot-gpu-runtime.sh').read_text()
        self.assertIn('RCLOL_SKIP_PROBES=${RCLOL_SKIP_PROBES:-1}', script)
        self.assertIn('export RCLOL_CLANG_CACHE_SHIMS PATH RCLOL_SKIP_PROBES', script)

    def test_probe_builders_honour_skip_probes(self):
        for name in self.PROBE_BUILDERS:
            with self.subTest(builder=name):
                text = (ROOT / 'tools' / name).read_text()
                self.assertIn('RCLOL_SKIP_PROBES', text)
        # build-riot-server-runtime.py builds riot-host-message-check, which
        # install-riot-gpu-runtime.sh executes directly.
        server = (ROOT / 'tools/build-riot-server-runtime.py').read_text()
        self.assertNotIn('RCLOL_SKIP_PROBES', server)

    def test_native_check_reports_skip_probes_when_binary_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            temp_root = Path(temporary)
            (temp_root / 'tools').mkdir()
            runner = temp_root / 'tools/run-riot-native-check.py'
            shutil.copy2(ROOT / 'tools/run-riot-native-check.py', runner)
            result = subprocess.run(
                [sys.executable, str(runner), 'riot-event-coalescing-check'],
                text=True, capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('RCLOL_SKIP_PROBES=0', result.stderr)
        testing_doc = (ROOT / 'docs/TESTING.md').read_text()
        line = next(l for l in testing_doc.splitlines() if '`riot-event-coalescing-check`:' in l)
        self.assertIn('RCLOL_SKIP_PROBES=0', line)


if __name__ == '__main__':
    unittest.main()
