"""thread_get_state/thread_set_state(x86_DEBUG_STATE64) compatibility tests.

XNU returns a zeroed debug state with KERN_SUCCESS for a thread that has no
Mach debug state, and accepts a set that clears it. Stock darlingserver
returned KERN_NOT_SUPPORTED for both. #412: upstream darlingserver aca01f82 keeps the
debug state and arms enabled slots as perf hardware breakpoints (duct-tape/src/thread.c,
tests/host/hw_breakpoints_test.cpp). This compiles its x86_DEBUG_STATE64 cases and
dtape_debug_state_validate() and checks them against the XNU results.
"""
import shutil
import unittest

import test_runtime_compatibility as sources

THREAD_C = 'duct-tape/src/thread.c'


def debug_state64_branch(source, function_name):
    """Body of `case x86_DEBUG_STATE64:` in a function."""
    start = source.index(function_name + '(')
    case = source.index('case x86_DEBUG_STATE64:', start) + len('case x86_DEBUG_STATE64:')
    return source[case:source.index('\n\t\t\tdefault:', case)]


def validate(source):
    start = source.index('#define DR7_LOCAL_ENABLE(slot)')
    return source[start:source.index('static void debug_state_slots(', start)]


HARNESS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#define DTAPE_HW_BREAKPOINT_COUNT 4
#define VM_MAX_PAGE_ADDRESS 0x00007ffffffff000ull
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
struct fake_thread { uint64_t debug_state[8]; };
static struct fake_thread the_thread;
#define dthread (&the_thread)
static int stub_calls;
VALIDATE
/* stands in for arming the perf breakpoints: stores the state as the real one does */
static kern_return_t dtape_thread_set_debug_state(struct fake_thread* thread, const uint64_t dr[8]) {
    memcpy(thread->debug_state, dr, sizeof(thread->debug_state));
    return KERN_SUCCESS;
}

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

    /* A fresh thread (debug_state zeroed) reads back all zeros. */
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

    /* Disabled state is stored and read back, as XNU keeps the PCB registers
     * even with the enables clear. dr7 gets its reserved bits fixed (bit 10
     * set); dr4/dr5 read back 0. */
    memset(&ds, 0, sizeof(ds));
    ds.dr0 = 0x1000;
    ds.dr3 = 0xdead000;
    ds.dr6 = 0xffff0ff0;
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_SUCCESS);
    assert(stub_calls == 0);
    memset(&ds, 0xa5, sizeof(ds));
    count = x86_DEBUG_STATE64_COUNT;
    assert(get64(&t64, (thread_state_t) &ds, &count) == KERN_SUCCESS);
    assert(ds.dr0 == 0x1000);
    assert(ds.dr3 == 0xdead000);
    assert(ds.dr6 == 0xffff0ff0);
    assert(ds.dr4 == 0 && ds.dr5 == 0);
    assert(ds.dr7 == (1ull << 10));

    /* Global-enable bits are rejected like XNU, and nothing is stored. */
    for (int i = 0; i < 4; i++) {
        memset(&ds, 0, sizeof(ds));
        ds.dr7 = 2ull << (2 * i);
        assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);
    }

    /* An execute breakpoint (R/W 00) with a non-zero LEN field is invalid. */
    memset(&ds, 0, sizeof(ds));
    ds.dr7 = 0x40000; /* LEN0 = 01, R/W0 = 00 */
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);

    /* An I/O breakpoint (R/W 10) is refused even when disabled, as macOS does. */
    memset(&ds, 0, sizeof(ds));
    ds.dr7 = 0x20000; /* R/W0 = 10 */
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);

    /* An enabled slot beyond user space is refused. */
    memset(&ds, 0, sizeof(ds));
    ds.dr0 = 0xffff800000000000ull;
    ds.dr7 = 1;
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);
    assert(stub_calls == 0);

    /* The failed sets above did not change the stored state. */
    count = x86_DEBUG_STATE64_COUNT;
    assert(get64(&t64, (thread_state_t) &ds, &count) == KERN_SUCCESS);
    assert(ds.dr0 == 0x1000 && ds.dr7 == (1ull << 10));

    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT - 1) == KERN_INVALID_ARGUMENT);
    memset(&ds, 0, sizeof(ds));
    assert(set64(&t32, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_INVALID_ARGUMENT);

    /* A local execute breakpoint in user space is armed and reads back. */
    memset(&ds, 0, sizeof(ds));
    ds.dr0 = 0x401000;
    ds.dr7 = 1;
    assert(set64(&t64, (thread_state_t) &ds, x86_DEBUG_STATE64_COUNT) == KERN_SUCCESS);
    count = x86_DEBUG_STATE64_COUNT;
    assert(get64(&t64, (thread_state_t) &ds, &count) == KERN_SUCCESS);
    assert(ds.dr0 == 0x401000 && ds.dr7 == (1 | (1ull << 10)));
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
        self.run_c(HARNESS.replace('GET_BODY', get_body).replace('SET_BODY', set_body)
                   .replace('VALIDATE', validate(source)))


if __name__ == '__main__':
    unittest.main()
