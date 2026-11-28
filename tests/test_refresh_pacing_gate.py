"""The RCLOL_REFRESH_HZ pacing override must never bind in the League game process.

Extracts the patched gate helpers from CoreVideo (CVDisplayLink.mm) and the
OpenGL async presenter (CGLAsyncPresent.inc), compiles them on the host with a
raw-syscall shim, and runs them twice: once normally and once re-executed with
the game's argv[0], asserting that the game keeps the 60 Hz default while a
client process honors the override.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
import test_runtime_compatibility as sources

GAME_ARGV0 = '/Game/LeagueOfLegends.app/Contents/MacOS/LeagueofLegends'
MARK = '/Game/LeagueOfLegends.app/Contents/MacOS/'


def function_text(source, signature):
    start = source.index(signature)
    brace = source.index('{', start)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == '{':
            depth += 1
        elif source[i] == '}':
            depth -= 1
            if depth == 0:
                return source[start:i + 1]
    raise AssertionError('unbalanced braces in extracted function')


class _CheckerShim:
    """Binds CompatibilityChecks.patched without running its other cases."""

    def skipTest(self, msg):
        raise unittest.SkipTest(msg)


_CheckerShim.patched = sources.CompatibilityChecks.patched


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class RefreshPacingGate(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    @classmethod
    def setUpClass(cls):
        checker = _CheckerShim()
        display = checker.patched('darling', 'src/frameworks/CoreVideo/src/CVDisplayLink.mm')
        presenter = checker.patched('darling', 'src/frameworks/OpenGL/CGLAsyncPresent.inc')
        cls.mm_gate = function_text(display, 'static int rclolIsLeagueGame(void)')
        cls.inc_gate = function_text(presenter, 'static int rclolIsLeagueGame(void)')
        cls.interval = function_text(presenter, 'static uint64_t nativeRefreshIntervalNS(void)')

    def run_case(self, *, hz=None, expect_interval, expect_game, game_argv0=False):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'check.cpp').write_text(r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unistd.h>
#include <sys/syscall.h>

extern "C" long __lolsys_syscall(long a, long b, long c, long d, long e, long f, int nr) {
    return syscall(nr, a, b, c, d, e, f);
}

namespace mm {
''' + self.mm_gate + r'''
}

namespace inc {
''' + self.inc_gate + '\n' + self.interval + r'''
}

int main(int argc, char** argv) {
    if (const char* spoof = getenv("TEST_GAME_ARGV0")) {
        unsetenv("TEST_GAME_ARGV0");
        char* newargv[2] = { const_cast<char*>(spoof), nullptr };
        execv("/proc/self/exe", newargv);
        return 127;
    }
    const int expect_game = atoi(getenv("TEST_EXPECT_GAME") ? getenv("TEST_EXPECT_GAME") : "0");
    const unsigned long long expect_interval =
        strtoull(getenv("TEST_EXPECT_INTERVAL") ? getenv("TEST_EXPECT_INTERVAL") : "16666667", nullptr, 10);

    const bool mm_game = mm::rclolIsLeagueGame();
    const bool inc_game = inc::rclolIsLeagueGame();
    if (mm_game != expect_game || inc_game != expect_game) {
        fprintf(stderr, "gate mm=%d inc=%d expected=%d\n", (int) mm_game, (int) inc_game, expect_game);
        return 1;
    }
    /* argv[0] must be the only input: a client that merely mentions the path must stay a client. */
    if (!expect_game && argc > 0 && !strstr(argv[0], "''' + MARK + r'''")) {
        /* normal run: helpers must agree with the mark check below */
    }
    if (expect_game != ((argc > 0 && strstr(argv[0], "''' + MARK + r'''")) ? 1 : 0)) {
        fprintf(stderr, "argv0 classification mismatch\n");
        return 1;
    }
    const unsigned long long interval = inc::nativeRefreshIntervalNS();
    if (interval != expect_interval) {
        fprintf(stderr, "interval %llu expected %llu\n", interval, expect_interval);
        return 2;
    }
    puts("OK");
    return 0;
}
''')
            binary = path / 'check'
            result = subprocess.run(['c++', '-std=c++17', str(path / 'check.cpp'), '-o', str(binary)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            env = {k: v for k, v in os.environ.items() if not k.startswith('TEST_')}
            env['TEST_EXPECT_GAME'] = '1' if expect_game else '0'
            env['TEST_EXPECT_INTERVAL'] = str(expect_interval)
            if hz is not None:
                env['RCLOL_REFRESH_HZ'] = str(hz)
            else:
                env.pop('RCLOL_REFRESH_HZ', None)
            if game_argv0:
                env['TEST_GAME_ARGV0'] = GAME_ARGV0
            run = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('OK', run.stdout)

    def test_client_honors_30hz(self):
        self.run_case(hz=30, expect_interval=33333333, expect_game=False)

    def test_client_keeps_default_without_override(self):
        self.run_case(hz=None, expect_interval=16666667, expect_game=False)

    def test_client_keeps_default_on_garbage_and_out_of_range(self):
        self.run_case(hz='not-a-number', expect_interval=16666667, expect_game=False)
        self.run_case(hz=2000, expect_interval=16666667, expect_game=False)

    def test_game_process_ignores_the_override(self):
        self.run_case(hz=30, expect_interval=16666667, expect_game=True, game_argv0=True)


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class MetalPresentAdmission(unittest.TestCase):
    """The Metal present admission interval: the game is exempt (0), clients pace
    at RCLOL_REFRESH_HZ and unset keeps 60 Hz."""

    @classmethod
    def setUpClass(cls):
        checker = _CheckerShim()
        layer = checker.patched('cocotron', 'QuartzCore/CAMetalLayer.mm')
        cls.admission = function_text(layer, 'static uint64_t rclolMetalPresentIntervalNS(void)')

    def run_case(self, *, hz=None, expect_ns, expect_zero=False, game_argv0=False):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            source = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <unistd.h>

namespace metal {
''' + self.admission + r'''
}

int main() {
    const unsigned long long interval = metal::rclolMetalPresentIntervalNS();
    const unsigned long long expect = ''' + ('0' if expect_zero else str(expect_ns)) + r''';
    if (interval != expect) {
        fprintf(stderr, "admission interval %llu expected %llu\n", interval, expect);
        return 1;
    }
    puts("OK");
    return 0;
}
'''
            (path / 'check.cpp').write_text(source)
            binary = path / 'check'
            result = subprocess.run(['c++', '-std=c++17', str(path / 'check.cpp'), '-o', str(binary)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            env = {k: v for k, v in os.environ.items() if not k.startswith('TEST_')}
            if hz is not None:
                env['RCLOL_REFRESH_HZ'] = str(hz)
            else:
                env.pop('RCLOL_REFRESH_HZ', None)
            if game_argv0:
                # The helper reads argv[0]; run it under the game's argv[0] like the gate test.
                reexec = path / 'reexec.cpp'
                reexec.write_text(r'''
#include <unistd.h>
int main(int argc, char** argv) { (void) argc; execv(argv[1], argv + 2); return 127; }
''')
                helper = path / 'reexec'
                subprocess.run(['c++', '-std=c++17', str(reexec), '-o', str(helper)], check=True)
                run = subprocess.run([str(helper), str(binary), GAME_ARGV0],
                                     capture_output=True, text=True, env=env, timeout=10)
            else:
                run = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_client_paces_at_refresh_hz(self):
        self.run_case(hz=30, expect_ns=33333333)

    def test_client_keeps_60hz_without_override(self):
        self.run_case(hz=None, expect_ns=16666666)

    def test_game_process_is_exempt(self):
        self.run_case(hz=30, expect_ns=0, expect_zero=True, game_argv0=True)


if __name__ == '__main__':
    unittest.main()

