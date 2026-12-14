"""Unit coverage for the CMakeCache.txt warning in scripts/build.sh.

build.sh runs for real in a temporary repo, with fake python3 and cmake
binaries first on PATH that only record argv, and RCLOL_SKIP_PREFLIGHT=1.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'scripts/build.sh'
SH = shutil.which('sh')

STUB = '''#!/bin/sh
printf '%s\\n' "$*" >> "${BUILD_STUB_LOG:?}"
printf '%s\\n' "$PWD" >> "${BUILD_STUB_LOG:?}.pwd"
case "$*" in
  *llvm_tools.py*compilers*) printf '%s\\n' "${BUILD_STUB_CC:-/usr/bin/clang}" "${BUILD_STUB_CXX:-/usr/bin/clang++}" "${BUILD_STUB_CFLAGS:-}" "${BUILD_STUB_CXXFLAGS:-}"; exit "${BUILD_STUB_COMPILERS_STATUS:-0}" ;;
  *build-configure-stamp.py*check*) [ "${BUILD_STUB_STAMP_CURRENT:-0}" = 1 ] || exit 1 ;;
  *darling-build-stamp.py*check*) [ "${BUILD_STUB_BUILD_CURRENT:-0}" = 1 ] || exit 1 ;;
esac
exit 0
'''


class BuildCacheWarningTests(unittest.TestCase):
    def setUp(self):
        if SH is None:
            raise unittest.SkipTest('sh is unavailable')
        tmp = tempfile.TemporaryDirectory(prefix='build-cache-warning ')
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.repo = folder / 'repo'
        self.bindir = folder / 'bin'
        self.log = folder / 'stubs.log'
        (self.repo / 'scripts').mkdir(parents=True)
        self.bindir.mkdir()
        shutil.copy2(BUILD, self.repo / 'scripts' / 'build.sh')
        for name in ('python3', 'cmake'):
            stub = self.bindir / name
            stub.write_text(STUB)
            stub.chmod(0o755)
        self.env = dict(os.environ)
        self.env.update(RCLOL_SKIP_PREFLIGHT='1', BUILD_STUB_LOG=str(self.log))
        self.env['PATH'] = f'{self.bindir}:{self.env["PATH"]}'
        self.cache = self.repo / 'build/darling-src/build/CMakeCache.txt'

    def write_cache(self, *entries):
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text('\n'.join(entries) + '\n')

    def run_build(self):
        return subprocess.run(
            [SH, str(self.repo / 'scripts' / 'build.sh')],
            capture_output=True, text=True, check=False, cwd=self.repo, env=self.env,
        )

    def test_warns_on_missing_filepath_entries(self):
        self.write_cache('LIBXML2_LIBRARY:FILEPATH=/nao/existe/libxml2.so')
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('/nao/existe/libxml2.so', result.stderr)
        self.assertIn('no rule to make target', result.stderr)

    def test_silent_on_healthy_cache(self):
        existing = self.repo / 'exists.so'
        existing.write_text('')
        self.write_cache(f'GOOD_LIB:FILEPATH={existing}')
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')

    def test_silent_without_cache(self):
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')

    def test_all_zero_prepare_jobs_use_the_fallback(self):
        for value in ('0', '00', '000'):
            self.env['RCLOL_PREPARE_JOBS'] = value
            result = self.run_build()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('scripts/prepare.py --jobs 8', self.log.read_text())
            self.log.unlink()

    def test_configures_with_the_physical_path_through_a_symlink(self):
        # CMake records the logical $PWD in every target's flags, so a checkout
        # built once through a symlink (~/dev -> ~/Development) and once
        # without recompiled everything. Both routes must configure the same path.
        link = self.repo.parent / 'link'
        link.symlink_to(self.repo.name)
        self.env['PWD'] = str(link)
        result = subprocess.run(
            [SH, str(link / 'scripts' / 'build.sh')],
            capture_output=True, text=True, check=False, cwd=link, env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        seen = set(Path(f'{self.log}.pwd').read_text().splitlines())
        self.assertEqual(seen, {os.path.realpath(self.repo)})

    def test_ignores_notfound_and_relative_paths(self):
        self.write_cache('X:FILEPATH=X-NOTFOUND', 'Y:FILEPATH=relativo/p')
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')

    def test_matches_variable_names_with_dash_and_dot(self):
        self.write_cache('Some-Dashed.var:FILEPATH=/nao/existe')
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('/nao/existe', result.stderr)

    def test_never_modifies_cache_or_build_dir(self):
        self.write_cache('LIBXML2_LIBRARY:FILEPATH=/nao/existe/libxml2.so')
        before = self.cache.read_bytes()
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cache.read_bytes(), before)
        # The fake cmake was still invoked, for both configure and build.
        argv = self.log.read_text().splitlines()
        self.assertTrue(any(line.startswith('-S ') for line in argv), argv)
        self.assertTrue(any(line.startswith('--build ') for line in argv), argv)

    def test_skips_configure_when_the_stamp_is_current(self):
        self.write_cache('GOOD_LIB:FILEPATH=/tmp/lib.so')
        self.env['BUILD_STUB_STAMP_CURRENT'] = '1'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('skipping the configure step', result.stdout)
        argv = self.log.read_text().splitlines()
        self.assertFalse(any(line.startswith('-S ') for line in argv), argv)
        self.assertTrue(any(line.startswith('--build ') for line in argv), argv)

    def test_forced_reconfigure_ignores_a_current_stamp(self):
        self.write_cache('GOOD_LIB:FILEPATH=/tmp/lib.so')
        self.env['BUILD_STUB_STAMP_CURRENT'] = '1'
        self.env['RCLOL_FORCE_RECONFIGURE'] = '1'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.log.read_text().splitlines()
        self.assertTrue(any(line.startswith('-S ') for line in argv), argv)
        self.assertTrue(any('build-configure-stamp.py' in line and 'record' in line
                            for line in argv), argv)

    def test_skips_cmake_build_when_configure_and_build_stamps_are_current(self):
        self.write_cache('GOOD_LIB:FILEPATH=/tmp/lib.so')
        self.env['BUILD_STUB_STAMP_CURRENT'] = '1'
        self.env['BUILD_STUB_BUILD_CURRENT'] = '1'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('skipping cmake --build', result.stdout)
        argv = self.log.read_text().splitlines()
        self.assertFalse(any(line.startswith('-S ') for line in argv), argv)
        self.assertFalse(any(line.startswith('--build ') for line in argv), argv)

    def test_forced_rebuild_runs_cmake_build_and_records_stamp(self):
        self.write_cache('GOOD_LIB:FILEPATH=/tmp/lib.so')
        self.env['BUILD_STUB_STAMP_CURRENT'] = '1'
        self.env['BUILD_STUB_BUILD_CURRENT'] = '1'
        self.env['RCLOL_FORCE_REBUILD'] = '1'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.log.read_text().splitlines()
        self.assertTrue(any(line.startswith('--build ') for line in argv), argv)
        self.assertTrue(any('darling-build-stamp.py' in line and 'record' in line
                            for line in argv), argv)

    def test_reconfigure_always_runs_cmake_build(self):
        self.write_cache('GOOD_LIB:FILEPATH=/tmp/lib.so')
        self.env['BUILD_STUB_STAMP_CURRENT'] = '0'
        self.env['BUILD_STUB_BUILD_CURRENT'] = '1'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.log.read_text().splitlines()
        self.assertTrue(any(line.startswith('-S ') for line in argv), argv)
        self.assertTrue(any(line.startswith('--build ') for line in argv), argv)

    def test_clears_checkout_digest_cache_after_prepare(self):
        cache = self.repo / 'digest-cache.json'
        cache.write_text('{"root":"x","digest":"0"}')
        self.env['RCLOL_CHECKOUT_DIGEST_CACHE'] = str(cache)
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(cache.exists())

    def test_configures_with_the_resolved_clang(self):
        self.env['BUILD_STUB_CC'] = '/opt/llvm/bin/clang-19'
        self.env['BUILD_STUB_CXX'] = '/opt/llvm/bin/clang++-19'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        configure = [line for line in self.log.read_text().splitlines() if line.startswith('-S ')]
        self.assertEqual(len(configure), 1, configure)
        self.assertIn('-DCMAKE_C_COMPILER=/opt/llvm/bin/clang-19', configure[0])
        self.assertIn('-DCMAKE_CXX_COMPILER=/opt/llvm/bin/clang++-19', configure[0])

    def test_forwards_extra_compiler_flags_from_cc_and_cxx(self):
        self.env['BUILD_STUB_CC'] = '/opt/llvm/bin/clang-19'
        self.env['BUILD_STUB_CXX'] = '/opt/llvm/bin/clang++-19'
        self.env['BUILD_STUB_CFLAGS'] = '--gcc-toolchain=/opt/gcc'
        self.env['BUILD_STUB_CXXFLAGS'] = '-fcolor-diagnostics'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        configure = [line for line in self.log.read_text().splitlines() if line.startswith('-S ')]
        self.assertEqual(len(configure), 1, configure)
        self.assertIn('-DCMAKE_C_FLAGS=-O3 -march=native -mtune=generic -pipe --gcc-toolchain=/opt/gcc', configure[0])
        self.assertIn('-DCMAKE_CXX_FLAGS=-O3 -march=native -mtune=generic -pipe -fcolor-diagnostics', configure[0])

    def test_missing_clang_stops_before_cmake(self):
        self.env['BUILD_STUB_COMPILERS_STATUS'] = '1'
        result = self.run_build()
        self.assertNotEqual(result.returncode, 0)
        argv = self.log.read_text().splitlines()
        self.assertFalse(any(line.startswith('-S ') for line in argv), argv)

    def test_drops_a_cache_configured_with_gcc(self):
        """Issue #409: a cache holding /usr/bin/cc must not survive the switch to clang."""
        self.write_cache('CMAKE_C_COMPILER:FILEPATH=/nao/existe/cc',
                         'CMAKE_CXX_COMPILER:FILEPATH=/nao/existe/c++')
        detection = self.cache.parent / 'CMakeFiles/3.31.6'
        detection.mkdir(parents=True)
        (detection / 'CMakeCCompiler.cmake').write_text('set(CMAKE_C_COMPILER "/nao/existe/cc")\n')
        target = self.cache.parent / 'CMakeFiles/keep.dir'
        target.mkdir()
        self.env['BUILD_STUB_STAMP_CURRENT'] = '1'
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('reconfiguring with /usr/bin/clang / /usr/bin/clang++', result.stderr)
        self.assertFalse(self.cache.exists())
        self.assertFalse(detection.exists())
        self.assertTrue(target.exists())

    def test_keeps_a_cache_configured_with_the_same_clang(self):
        folder = self.cache.parent.parent / 'toolchain'
        folder.mkdir(parents=True)
        for name in ('clang', 'clang++'):
            (folder / name).write_text('#!/bin/sh\n')
            (folder / (name + '-link')).symlink_to(folder / name)
        self.write_cache(f'CMAKE_C_COMPILER:FILEPATH={folder}/clang-link',
                         f'CMAKE_CXX_COMPILER:FILEPATH={folder}/clang++-link')
        self.env['BUILD_STUB_CC'] = str(folder / 'clang')
        self.env['BUILD_STUB_CXX'] = str(folder / 'clang++')
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('reconfiguring with', result.stderr)
        self.assertTrue(self.cache.exists())


if __name__ == '__main__':
    unittest.main()
