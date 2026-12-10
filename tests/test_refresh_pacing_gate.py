"""RCLOL_CLIENT_REFRESH_HZ paces the clients and never the League game process.

Extracts the patched gate helpers from CoreVideo (CVDisplayLink.mm), compiles
them on the host, and runs them normally and re-executed with the game's
argv[0]. The game must keep the session's RCLOL_REFRESH_HZ (the launcher sets
it to the display rate), while a client prefers RCLOL_CLIENT_REFRESH_HZ.

darling-lol #401 also paced OpenGL swaps (CGLAsyncPresent.inc) and Metal
presents (CAMetalLayer.mm) with the same rates. Upstream (darling ecc27af9,
darling-cocotron df012cca6) replaced both: OpenGL paces a swap to the refresh
rate of the output the window is on (CGLSetDrawableRefreshRate, swap_pacing.h),
the layer context composites Metal presents from a 60 Hz timer, and a Metal
layer alone on its window presents through a Vulkan swapchain. The display
link gate is what darling-lol keeps (pr401-client-pacing-present).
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
        cls.mm_gate = function_text(display, 'static int rclolIsLeagueGame(void)')
        cls.mm_override = function_text(display, 'static long rclolRefreshOverrideHz(void)')

    def run_case(self, *, hz=None, client_hz=None, expect_override=0, expect_game=False, game_argv0=False):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'check.cpp').write_text(r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <unistd.h>

namespace mm {
''' + self.mm_gate + '\n' + self.mm_override + r'''
}

int main(int argc, char** argv) {
    if (const char* spoof = getenv("TEST_GAME_ARGV0")) {
        unsetenv("TEST_GAME_ARGV0");
        char* newargv[2] = { const_cast<char*>(spoof), nullptr };
        execv("/proc/self/exe", newargv);
        return 127;
    }
    const int expect_game = atoi(getenv("TEST_EXPECT_GAME") ? getenv("TEST_EXPECT_GAME") : "0");

    const bool mm_game = mm::rclolIsLeagueGame();
    if (mm_game != expect_game) {
        fprintf(stderr, "gate mm=%d expected=%d\n", (int) mm_game, expect_game);
        return 1;
    }
    /* argv[0] must be the only input: a client that merely mentions the path must stay a client. */
    if (expect_game != ((argc > 0 && strstr(argv[0], "''' + MARK + r'''")) ? 1 : 0)) {
        fprintf(stderr, "argv0 classification mismatch\n");
        return 1;
    }
    const long expect_override = atol(getenv("TEST_EXPECT_OVERRIDE") ? getenv("TEST_EXPECT_OVERRIDE") : "0");
    if (mm::rclolRefreshOverrideHz() != expect_override) {
        fprintf(stderr, "override mm=%ld expected=%ld\n", mm::rclolRefreshOverrideHz(), expect_override);
        return 3;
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
            env['TEST_EXPECT_OVERRIDE'] = str(expect_override)
            for name, value in (('RCLOL_REFRESH_HZ', hz), ('RCLOL_CLIENT_REFRESH_HZ', client_hz)):
                env.pop(name, None)
                if value is not None:
                    env[name] = str(value)
            if game_argv0:
                env['TEST_GAME_ARGV0'] = GAME_ARGV0
            run = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('OK', run.stdout)

    def test_client_honors_30hz(self):
        self.run_case(hz=30, expect_override=30)

    def test_client_keeps_default_without_override(self):
        self.run_case(hz=None)

    def test_client_keeps_default_on_garbage_and_out_of_range(self):
        self.run_case(hz='not-a-number')
        self.run_case(hz=2000)

    def test_client_rate_replaces_the_session_rate_in_a_client(self):
        self.run_case(hz=144, client_hz=30, expect_override=30)
        self.run_case(client_hz=30, expect_override=30)

    def test_invalid_client_rate_falls_back_to_the_session_rate(self):
        for bad in ('0', 'fast', 2000, ''):
            self.run_case(hz=144, client_hz=bad, expect_override=144)

    def test_game_keeps_the_session_rate(self):
        # The launcher exports the display rate; the game must not fall back to 60 Hz.
        self.run_case(hz=144, expect_override=144, expect_game=True, game_argv0=True)
        self.run_case(hz=144, client_hz=30, expect_override=144, expect_game=True, game_argv0=True)

    def test_game_ignores_the_client_rate(self):
        self.run_case(client_hz=30, expect_game=True, game_argv0=True)


if __name__ == '__main__':
    unittest.main()

