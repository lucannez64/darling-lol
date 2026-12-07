"""RCLOL_CLIENT_REFRESH_HZ paces the clients and never the League game process.

Extracts the patched gate helpers from CoreVideo (CVDisplayLink.mm) and the
OpenGL async presenter (CGLAsyncPresent.inc), compiles them on the host with a
raw-syscall shim, and runs them normally and re-executed with the game's
argv[0]. The game must keep the session's RCLOL_REFRESH_HZ (the launcher sets
it to the display rate), while a client prefers RCLOL_CLIENT_REFRESH_HZ.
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
        cls.mm_override = function_text(display, 'static long rclolRefreshOverrideHz(void)')
        cls.inc_override = function_text(presenter, 'static long rclolRefreshOverrideHz(void)')
        cls.interval = function_text(presenter, 'static uint64_t nativeRefreshIntervalNS(void)')

    def run_case(self, *, hz=None, client_hz=None, expect_interval, expect_override=0, expect_game=False,
                 game_argv0=False):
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
''' + self.mm_gate + '\n' + self.mm_override + r'''
}

namespace inc {
''' + self.inc_gate + '\n' + self.inc_override + '\n' + self.interval + r'''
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
    const long expect_override = atol(getenv("TEST_EXPECT_OVERRIDE") ? getenv("TEST_EXPECT_OVERRIDE") : "0");
    if (mm::rclolRefreshOverrideHz() != expect_override || inc::rclolRefreshOverrideHz() != expect_override) {
        fprintf(stderr, "override mm=%ld inc=%ld expected=%ld\n", mm::rclolRefreshOverrideHz(),
                inc::rclolRefreshOverrideHz(), expect_override);
        return 3;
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
        self.run_case(hz=30, expect_interval=33333333, expect_override=30)

    def test_client_keeps_default_without_override(self):
        self.run_case(hz=None, expect_interval=16666667)

    def test_client_keeps_default_on_garbage_and_out_of_range(self):
        self.run_case(hz='not-a-number', expect_interval=16666667)
        self.run_case(hz=2000, expect_interval=16666667)

    def test_client_rate_replaces_the_session_rate_in_a_client(self):
        self.run_case(hz=144, client_hz=30, expect_interval=33333333, expect_override=30)
        self.run_case(client_hz=30, expect_interval=33333333, expect_override=30)

    def test_invalid_client_rate_falls_back_to_the_session_rate(self):
        for bad in ('0', 'fast', 2000, ''):
            self.run_case(hz=144, client_hz=bad, expect_interval=6944444, expect_override=144)

    def test_game_keeps_the_session_rate(self):
        # The launcher exports the display rate; the game must not fall back to 60 Hz.
        self.run_case(hz=144, expect_interval=6944444, expect_override=144, expect_game=True, game_argv0=True)
        self.run_case(hz=144, client_hz=30, expect_interval=6944444, expect_override=144, expect_game=True,
                      game_argv0=True)

    def test_game_ignores_the_client_rate(self):
        self.run_case(client_hz=30, expect_interval=16666667, expect_game=True, game_argv0=True)


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class MetalPresentAdmission(unittest.TestCase):
    """The Metal present admission interval: the game is exempt (0), clients pace at
    RCLOL_CLIENT_REFRESH_HZ, then RCLOL_REFRESH_HZ, then 60 Hz, and
    RCLOL_METAL_PRESENT_PACING=0 turns it off."""

    @classmethod
    def setUpClass(cls):
        checker = _CheckerShim()
        layer = checker.patched('cocotron', 'QuartzCore/CAMetalLayer.mm')
        cls.admission = function_text(layer, 'static uint64_t rclolMetalPresentIntervalNS(void)')

    def run_case(self, *, hz=None, client_hz=None, pacing=None, expect_ns, expect_zero=False, game_argv0=False):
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
            for name, value in (('RCLOL_REFRESH_HZ', hz), ('RCLOL_CLIENT_REFRESH_HZ', client_hz),
                                ('RCLOL_METAL_PRESENT_PACING', pacing)):
                env.pop(name, None)
                if value is not None:
                    env[name] = str(value)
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
        self.run_case(client_hz=30, expect_ns=0, expect_zero=True, game_argv0=True)

    def test_client_rate_comes_first(self):
        self.run_case(hz=144, client_hz=30, expect_ns=33333333)
        self.run_case(hz=144, client_hz='fast', expect_ns=6944444)

    def test_opt_out_turns_admission_off(self):
        self.run_case(hz=60, pacing='0', expect_ns=0, expect_zero=True)
        self.run_case(hz=60, pacing='1', expect_ns=16666666)


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class MetalPresentAdmissionSchedule(unittest.TestCase):
    """The admission arithmetic: a producer that presents as fast as it can gets one
    present per tick, and a present after an idle period is not delayed."""

    def test_one_present_per_tick(self):
        layer = _CheckerShim().patched('cocotron', 'QuartzCore/CAMetalLayer.mm')
        admit = function_text(layer, 'static uint64_t rclolAdmitPresent(')
        served = function_text(layer, 'static uint64_t rclolClaimPresentTick(')
        # The layer calls both helpers and keeps no second copy of the arithmetic.
        self.assertIn('rclolAdmitPresent(&_nextPresentDeadlineNS, nowNS, admissionNS)', layer)
        self.assertIn('rclolClaimPresentTick(&self->_nextPresentDeadlineNS, dueNS, nowNS, admissionNS)', layer)
        self.assertNotIn('_nextPresentDeadlineNS = 0; /* the tick is served', layer)
        source = r'''
#include <cstdint>
#include <cstdio>

''' + admit + '\n' + served + r'''

int main() {
    const uint64_t tick = 16666666;
    uint64_t deadline = 0, now = 1000;
    int presents = 0;
    /* One second of a producer that queues its next present 1 us after the last one ran. */
    while (now < 1000 + 60 * tick) {
        const uint64_t due = rclolAdmitPresent(&deadline, now, tick);
        if (due) {
            if (due <= now) { puts("a waited tick is in the past"); return 1; }
            now = due + 200000; /* the main thread serves it 0.2 ms late */
            if (rclolClaimPresentTick(&deadline, due, now, tick) != 0) { puts("lone present lost its tick"); return 1; }
        }
        ++presents;
        now += 1000;
    }
    if (presents < 59 || presents > 61) { printf("%d presents in 60 ticks\n", presents); return 2; }

    /* After an idle period the present runs at once. */
    now += 5 * tick;
    if (rclolAdmitPresent(&deadline, now, tick) != 0) { puts("present after idle was delayed"); return 3; }

    /* A burst before the tick waits for that one tick. Only its first present renders at
     * the tick; the second is sent to the tick the first one armed, and renders there. */
    const uint64_t first = rclolAdmitPresent(&deadline, now + 10, tick);
    const uint64_t second = rclolAdmitPresent(&deadline, now + 20, tick);
    if (!first || first != second || first != now + tick) { puts("burst did not share the tick"); return 4; }
    if (rclolClaimPresentTick(&deadline, first, first, tick) != 0) { puts("first of the burst waited"); return 5; }
    const uint64_t retry = rclolClaimPresentTick(&deadline, second, first + 5, tick);
    if (retry != first + tick) { puts("second of the burst rendered in the same tick"); return 6; }
    if (rclolClaimPresentTick(&deadline, retry, retry, tick) != 0 || deadline != retry + tick) {
        puts("deferred present did not render at its new tick"); return 8;
    }

    /* A present served a whole tick late arms the next tick from now, not from its stale
     * tick, so the present after it still waits a full tick. */
    deadline = 0; now = 1000000;
    rclolAdmitPresent(&deadline, now, tick);
    const uint64_t late = rclolAdmitPresent(&deadline, now + 1, tick);
    const uint64_t served_at = late + 4 * tick;
    if (rclolClaimPresentTick(&deadline, late, served_at, tick) != 0) { puts("late present lost its tick"); return 9; }
    if (rclolAdmitPresent(&deadline, served_at + 1, tick) != served_at + tick) {
        puts("present after a late one ran at once"); return 10;
    }

    /* A present admitted to run at once (no tick) always renders. */
    if (rclolClaimPresentTick(&deadline, 0, served_at + 2, tick) != 0) { puts("immediate present waited"); return 11; }
    deadline = 0;

    /* No admission: nothing waits and nothing is recorded. */
    if (rclolAdmitPresent(&deadline, now, 0) != 0 || deadline != 0) { puts("exempt process was paced"); return 7; }
    puts("OK");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'check.cpp').write_text(source)
            build = subprocess.run(['c++', '-std=c++17', str(path / 'check.cpp'), '-o', str(path / 'check')],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(path / 'check')], capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == '__main__':
    unittest.main()

