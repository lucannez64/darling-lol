"""thread_get_state/thread_set_state(x86_DEBUG_STATE64) compatibility tests.

XNU returns a zeroed debug state with KERN_SUCCESS for a thread that has no
Mach debug state, and accepts a set that clears it. Stock darlingserver
returned KERN_NOT_SUPPORTED for both. This compiles the patched branches of
duct-tape/src/thread.c and checks them against the XNU results.
"""
import shutil
import unittest

import test_runtime_compatibility as sources

THREAD_C = 'duct-tape/src/thread.c'


def debug_state64_branch(source, function_name):
    """Body of the `#else` branch of `case x86_DEBUG_STATE64:` in a function."""
    start = source.index(function_name + '(')
    case = source.index('case x86_DEBUG_STATE64:', start)
    branch = source.index('#else\n', case) + len('#else\n')
    return source[branch:source.index('#endif', branch)]


HARNESS = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>

typedef int kern_return_t;
typedef unsigned int mach_msg_type_number_t;
typedef unsigned int *thread_state_t;
#define KERN_SUCCESS 0
#define KERN_INVALID_ARGUMENT 4
#define KERN_NOT_SUPPORTED 46
typedef struct {
    uint64_t dr0, dr1, dr2, dr3, dr4, dr5, dr6, dr7;
} x86_debug_state64_t;
#define x86_DEBUG_STATE64_COUNT ((mach_msg_type_number_t) (sizeof(x86_debug_state64_t) / sizeof(int)))
enum { dserver_rpc_architecture_x86_64 = 1, dserver_rpc_architecture_i386 = 2 };
struct task { int architecture; };
static int stub_calls;
#define dtape_stub(msg) (stub_calls++)

static kern_return_t get64(struct task* dtask, thread_state_t state, mach_msg_type_number_t* state_count) {
GET_BODY
}

static kern_return_t set64(struct task* dtask, thread_state_t state, mach_msg_type_number_t state_count) {
SET_BODY
}

int main(void) {
    struct task t64 = { dserver_rpc_architecture_x86_64 };
    struct task t32 = { dserver_rpc_architecture_i386 };
    x86_debug_state64_t ds;
    mach_msg_type_number_t count;

    memset(&ds, 0xa5, sizeof(ds));
    count = x86_DEBUG_STATE64_COUNT;
    assert(get64(&t64, (thread_state_t) &ds, &count) == KERN_SUCCESS);
    assert(count == x86_DEBUG_STATE64_COUNT);
    x86_debug_state64_t zero;
    memset(&zero, 0, sizeof(zero));
    assert(memcmp(&ds, &zero, sizeof(ds)) == 0);

    count = x86_DEBUG_STATE64_COUNT - 1;
    assert(get64(&t64, (thread_state_t) &ds, &count) == KERN_INVALID_ARGUMENT);
    count = x86_DEBUG_STATE64_COUNT;
    assert(get64(&t32, (thread_state_t) &ds, &count) == KERN_INVALID_ARGUMENT);

    /* Clearing (no local-enable bits) succeeds like XNU. */
    memset(&ds, 0, sizeof(ds));
    ds.dr0 = 0x1000;
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_SUCCESS);
    assert(stub_calls == 0);

    /* Global-enable bits are rejected like XNU. */
    for (int i = 0; i < 4; i++) {
        ds.dr7 = 2ull << (2 * i);
        assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);
    }

    /* Arming a breakpoint is still not supported, and the stub fires. */
    ds.dr7 = 1;
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_NOT_SUPPORTED);
    assert(stub_calls == 1);

    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT - 1) == KERN_INVALID_ARGUMENT);
    ds.dr7 = 0;
    assert(set64(&t32, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class ThreadDebugStateTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c
    patched = sources.CompatibilityChecks.patched

    def test_debug_state64_matches_xnu_for_threads_without_mach_breakpoints(self):
        source = self.patched('darlingserver', THREAD_C)
        get_body = debug_state64_branch(source, 'thread_get_state_internal')
        set_body = debug_state64_branch(source, '\nthread_set_state')
        self.assertNotIn('return KERN_NOT_SUPPORTED;\n', get_body)
        self.run_c(HARNESS.replace('GET_BODY', get_body).replace('SET_BODY', set_body))


if __name__ == '__main__':
    unittest.main()
