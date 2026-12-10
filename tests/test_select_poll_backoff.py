"""The Riot client's zero-timeout select() loops back off; the game's do not.

The client polls one descriptor with a zero timeout tens of thousands of times a
second (issue #82). select.c sleeps briefly after a long run of empty polls on
the same thread, only in LeagueClient, LeagueClientUx and RiotClientServices, and
the host file /tmp/rclol-no-select-backoff turns it off. The back-off functions
are compiled from the patched select.c against fake Linux syscalls.
"""
import shutil
import unittest

import test_runtime_compatibility as sources

SELECT_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/select/select.c'

HARNESS = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <string.h>
struct bsd_timeval { long tv_sec; int tv_usec; };
enum { __NR_access = 1, __NR_open, __NR_read, __NR_close, __NR_gettid, __NR_nanosleep };
static const char* cmdline;
static int opt_out, sleeps, tid = 42;
static long fake(long nr, ...) {
    switch (nr) {
    case __NR_access: return opt_out ? 0 : -2;
    case __NR_open: return 9;
    case __NR_read: {
        va_list ap;
        va_start(ap, nr);
        (void) va_arg(ap, long);
        char* buffer = va_arg(ap, char*);
        va_end(ap);
        unsigned long n = strlen(cmdline) + 1;
        memcpy(buffer, cmdline, n);
        return n;
    }
    case __NR_nanosleep: ++sleeps; return 0;
    case __NR_gettid: return tid;
    default: return 0;
    }
}
#define LINUX_SYSCALL(nr, ...) fake(nr, __VA_ARGS__)
#define LINUX_SYSCALL0(nr) fake(nr)
#define LINUX_SYSCALL1(nr, a) fake(nr, (long)(a))
BACKOFF
static void poll_empty(int n) {
    struct bsd_timeval zero = {0, 0};
    for (int i = 0; i < n; ++i) {
        rclol_select_backoff_before(&zero);
        rclol_select_backoff_after(&zero, 0);
    }
}
int main(void) {
    struct bsd_timeval zero = {0, 0}, wait = {1, 0};
    cmdline = "/Applications/League of Legends.app/Contents/LoL/LeagueClient.app/Contents/MacOS/LeagueClientUx";
    poll_empty(2000);
    assert(sleeps == 0);                 /* the first 2000 empty polls run at full speed */
    poll_empty(10);
    assert(sleeps == 10);
    rclol_select_backoff_before(&zero);
    rclol_select_backoff_after(&zero, 1); /* something was ready: the streak restarts */
    sleeps = 0;
    poll_empty(100);
    assert(sleeps == 0);
    rclol_select_backoff_before(&wait);
    rclol_select_backoff_after(&wait, 0); /* a real timeout is not an idle poll */
    assert(sleeps == 0);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class SelectPollBackoffTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c
    patched = sources.CompatibilityChecks.patched

    def backoff(self):
        source = self.patched('xnu', SELECT_C)
        start = source.index('struct rclol_poll_slot {')
        end = source.index('static long sys_select_backoff(')
        return source[start:end]

    def run_case(self, cmdline, opt_out, expect_sleeps):
        harness = HARNESS.replace('BACKOFF', self.backoff())
        harness = harness.replace(
            'int main(void) {\n', 'int main(void) {\n    opt_out = %d;\n    cmdline = "%s";\n'
            '    poll_empty(3000);\n    assert(sleeps == %d);\n    return 0;\n}\nint unused(void) {\n'
            % (opt_out, cmdline, expect_sleeps), 1)
        self.run_c(harness)

    def test_client_backs_off_after_a_long_empty_streak(self):
        self.run_c(HARNESS.replace('BACKOFF', self.backoff()))

    def test_game_and_opt_out_never_sleep(self):
        self.run_case('/Applications/League of Legends.app/Contents/LoL/Game/LeagueofLegends', 0, 0)
        self.run_case('RiotClientServices', 1, 0)

    def test_riot_client_services_backs_off(self):
        self.run_case('/Users/Shared/Riot Games/Riot Client.app/Contents/MacOS/RiotClientServices', 0, 1000)

    def test_both_select_entry_points_go_through_the_backoff(self):
        source = self.patched('xnu', SELECT_C)
        for name, cancelable in (('sys_select', 'true'), ('sys_select_nocancel', 'false')):
            body = sources.function(source, name)
            self.assertIn(f'return sys_select_backoff(nfds, rfds, wfds, efds, timeout, {cancelable});', body)


if __name__ == '__main__':
    unittest.main()
