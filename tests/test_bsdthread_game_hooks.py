"""bsdthread_register wires the League game's mutex policy and core isolation.

mach_traps.c defines __darling_core_isolate_main_thread/new_thread (opt-in with
/tmp/rclol-core-isolation, docs/STATUS.md) and __darling_is_league_game; the
callers live in bsdthread_register.c. Registration also gives the game
FIRSTFIT|USE_ULOCK as libpthread's default mutex policy unless
/tmp/rclol-no-local-condvars exists. enable_local_conditions() is compiled from
the patched file against fake syscalls.
"""
import shutil
import unittest

import test_runtime_compatibility as sources

REGISTER_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/bsdthread/bsdthread_register.c'
TRAPS_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/mach/impl/mach_traps.c'

HARNESS = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
enum { __NR_access = 21 };
static int game, all, opt_out;
static long fake(long nr, const char* path, long mode) {
    (void) nr; (void) mode;
    if (!strcmp(path, "/tmp/rclol-local-condvars-all")) return all ? 0 : -2;
    if (!strcmp(path, "/tmp/rclol-no-local-condvars")) return opt_out ? 0 : -2;
    return -2;
}
#define LINUX_SYSCALL(nr, a, b) fake(nr, a, (long)(b))
static int __darling_is_league_game(void) { return game; }
struct _pthread_registration_data { uint64_t version; };
ENABLE
static uint32_t policy_for(int is_game, int is_all, int no, uint64_t version, unsigned long length) {
    unsigned char data[48] = { 0 };
    memcpy(data, &version, sizeof(version));
    game = is_game; all = is_all; opt_out = no;
    enable_local_conditions((const struct _pthread_registration_data*) data, length);
    uint32_t policy;
    memcpy(&policy, data + 44, sizeof(policy));
    return policy;
}
int main(void) {
    assert(policy_for(1, 0, 0, 48, 48) == 0x103);
    assert(policy_for(0, 0, 0, 48, 48) == 0);
    assert(policy_for(1, 0, 1, 48, 48) == 0);
    assert(policy_for(0, 1, 1, 48, 48) == 0x103);
    assert(policy_for(1, 0, 0, 40, 48) == 0);   /* old registration layout */
    assert(policy_for(1, 0, 0, 48, 40) == 0);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class BsdthreadGameHooksTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c
    patched = sources.CompatibilityChecks.patched

    def test_game_gets_firstfit_ulock_mutex_policy(self):
        source = self.patched('xnu', REGISTER_C)
        self.run_c(HARNESS.replace('ENABLE', sources.function(source, 'enable_local_conditions')))

    def test_registration_and_thread_entries_call_the_hooks(self):
        source = self.patched('xnu', REGISTER_C)
        register = sources.function(source, 'sys_bsdthread_register')
        self.assertIn('enable_local_conditions(pth_regdata, pth_regdata_len);', register)
        self.assertIn('__darling_core_isolate_main_thread();', register)
        for entry in ('pthread_entry_point_wrapper', 'wqueue_entry_point_wrapper'):
            body = sources.function(source, entry)
            self.assertLess(body.index('sigexc_thread_setup();'), body.index('__darling_core_isolate_new_thread();'))
        pthread_entry = sources.function(source, 'pthread_entry_point_wrapper')
        self.assertLess(pthread_entry.index('__darling_core_isolate_new_thread();'), pthread_entry.index('register void*'))

    def test_hooks_are_defined_where_they_are_declared(self):
        traps = self.patched('xnu', TRAPS_C)
        for name in ('int __darling_is_league_game(void)', 'void __darling_core_isolate_main_thread(void)',
                     'void __darling_core_isolate_new_thread(void)'):
            self.assertIn(name, traps)
        self.assertIn('"/tmp/rclol-core-isolation"', traps)


if __name__ == '__main__':
    unittest.main()
