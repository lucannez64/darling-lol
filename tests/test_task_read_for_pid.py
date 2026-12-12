"""BSD task_read_for_pid (539) and task_inspect_for_pid (538).

Darling had no entry for either syscall, so `ps` and other tools printed
"Unimplemented syscall (539)". XNU (bsd/vm/vm_unix.c) returns an errno, always
copies out a port name (MACH_PORT_NULL on failure) and allows root, the caller
itself or a same-uid target. The duct-tape handler is compiled here against
inert stubs; no server is started.
"""
import re
import shutil
import unittest

import test_runtime_compatibility as compat

function = compat.function

TABLE = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/bsd_syscall_table.c'
PROCESS = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/'

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define EPERM 1
#define ESRCH 3
#define EINVAL 22
typedef uint32_t mach_port_name_t;
typedef int mach_task_flavor_t;
#define TASK_FLAVOR_CONTROL 0
#define TASK_FLAVOR_READ 1
#define TASK_FLAVOR_INSPECT 2
#define TASK_FLAVOR_NAME 3
#define MACH_PORT_NULL 0u
#define MACH_PORT_VALID(n) ((n) != 0u && (n) != ~0u)
typedef struct { int dummy; } ipc_space;
struct task { struct { uint32_t val[8]; } audit_token; ipc_space* itk_space; int id; };
typedef struct task* task_t;
#define TASK_NULL ((task_t) 0)
typedef struct { struct task xnu_task; void* context; } dtape_task_t;
typedef struct port { int flavor; int task; }* ipc_port_t;
#define IPC_PORT_NULL ((ipc_port_t) 0)

static dtape_task_t tasks[8];
static dtape_task_t* current;
static ipc_space space;
static int allows_debug;       /* signing gate result */
static int last_name_only = -1;
static int refs;               /* outstanding task references */
static struct port ports[8];
static int nports;
static uint32_t copied = 0xdeadbeef;

static task_t port_name_to_task(mach_port_name_t name) {
	if (name != 0x103) return TASK_NULL;
	refs++;
	return &current->xnu_task;
}
static void task_deallocate(task_t t) { (void) t; refs--; }
static void dtape_task_release(dtape_task_t* t) { (void) t; refs--; }
static ipc_port_t make_port(task_t t, int flavor) {
	refs--;                                    /* consumes the task ref */
	ports[nports].flavor = flavor; ports[nports].task = t->id;
	return &ports[nports++];
}
static ipc_port_t convert_task_read_to_port(task_t t) { return make_port(t, TASK_FLAVOR_READ); }
static ipc_port_t convert_task_inspect_to_port(task_t t) { return make_port(t, TASK_FLAVOR_INSPECT); }
static mach_port_name_t ipc_port_copyout_send(ipc_port_t p, ipc_space* s) {
	assert(s == &space);
	return 0x1000u + (uint32_t) (p->task * 16 + p->flavor);
}
static int copyout(const void* src, uintptr_t dst, unsigned long n) {
	assert(dst == 0x7000 && n == sizeof(uint32_t));
	memcpy(&copied, src, n);
	return 0;
}
static dtape_task_t* lookup(int id, bool nsid, bool retain) {
	(void) nsid; (void) retain;
	if (id < 1 || id > 7 || !tasks[id].context) return 0;
	refs++;
	return &tasks[id];
}
static task_t current_task(void) { return &current->xnu_task; }
static dtape_task_t* dtape_task_for_xnu_task(task_t t) { return (dtape_task_t*) t; }
typedef enum { dtape_task_port_flavor_control, dtape_task_port_flavor_read,
	dtape_task_port_flavor_inspect, dtape_task_port_flavor_name } dtape_task_port_flavor_t;
static bool task_port_allowed(void* c, void* t, dtape_task_port_flavor_t flavor) {
	(void) c; (void) t; last_name_only = flavor == dtape_task_port_flavor_inspect; return allows_debug;
}
struct dtape_hooks { dtape_task_t* (*task_lookup)(int, bool, bool);
	bool (*task_port_allowed)(void*, void*, dtape_task_port_flavor_t); };
static struct dtape_hooks hooks = { lookup, task_port_allowed };
static struct dtape_hooks* dtape_hooks = &hooks;
'''

DRIVER = r'''
static void setup(void) {
	memset(tasks, 0, sizeof(tasks));
	for (int i = 1; i <= 4; i++) {
		tasks[i].context = &tasks[i];
		tasks[i].xnu_task.id = i;
		tasks[i].xnu_task.itk_space = &space;
	}
	tasks[1].xnu_task.audit_token.val[1] = 0;     /* launchd: root */
	tasks[2].xnu_task.audit_token.val[1] = 501;   /* caller */
	tasks[3].xnu_task.audit_token.val[1] = 501;   /* same user */
	tasks[4].xnu_task.audit_token.val[1] = 0;     /* root caller */
	current = &tasks[2];
	allows_debug = 1;
	refs = 0;
	copied = 0xdeadbeef;
}

int main(void) {
	setup();   /* pid 0: EPERM before anything, name still written */
	assert(dtape_task_read_for_pid(0x103, 0, 0x7000) == EPERM && copied == 0 && refs == 0);
	setup();   /* bad target task port */
	assert(dtape_task_inspect_for_pid(0x999, 3, 0x7000) == EINVAL && copied == 0 && refs == 0);
	setup();   /* no such process */
	assert(dtape_task_read_for_pid(0x103, 6, 0x7000) == ESRCH && copied == 0 && refs == 0);
	setup();   /* user -> root daemon: POSIX check fails */
	assert(dtape_task_read_for_pid(0x103, 1, 0x7000) == EPERM && copied == 0 && refs == 0);
	assert(dtape_task_inspect_for_pid(0x103, 1, 0x7000) == EPERM && copied == 0 && refs == 0);
	setup();   /* same uid, signing gate allows: read port */
	assert(dtape_task_read_for_pid(0x103, 3, 0x7000) == 0);
	assert(copied == 0x1000u + 3 * 16 + 1 && last_name_only == 0 && refs == 0);
	setup();   /* same uid inspect asks the gate at name level */
	assert(dtape_task_inspect_for_pid(0x103, 3, 0x7000) == 0);
	assert(copied == 0x1000u + 3 * 16 + 2 && last_name_only == 1 && refs == 0);
	setup();   /* same uid but the target's signing policy refuses */
	allows_debug = 0;
	assert(dtape_task_read_for_pid(0x103, 3, 0x7000) == EPERM && copied == 0 && refs == 0);
	setup();   /* self is always allowed, even when the gate would refuse */
	allows_debug = 0;
	assert(dtape_task_read_for_pid(0x103, 2, 0x7000) == 0 && copied == 0x1000u + 2 * 16 + 1 && refs == 0);
	setup();   /* a root caller passes the POSIX check for a root target */
	current = &tasks[4];
	assert(dtape_task_inspect_for_pid(0x103, 1, 0x7000) == 0 && copied == 0x1000u + 1 * 16 + 2 && refs == 0);
	return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class TaskReadForPidTests(unittest.TestCase):
    patched = compat.CompatibilityChecks.patched
    run_c = compat.CompatibilityChecks.run_c

    def test_duct_tape_handler_follows_xnu(self):
        task = self.patched('darlingserver', 'duct-tape/src/task.c')
        body = function(task, 'task_flavor_for_pid_internal')
        body += function(task, 'dtape_task_read_for_pid')
        body += function(task, 'dtape_task_inspect_for_pid')
        self.run_c(STUBS + body + DRIVER)

    def test_syscall_table_and_errno_conversion(self):
        # #412: upstream xnu 31198b9c has both syscalls in impl/process/; the server's errno
        # (BSD numbering) comes back negated, and a negative RPC code is an internal failure.
        table = self.patched('xnu', TABLE)
        self.assertIn('[538] = sys_task_inspect_for_pid,', table)
        self.assertIn('[539] = sys_task_read_for_pid,', table)
        for name in ('task_read_for_pid', 'task_inspect_for_pid'):
            impl = function(self.patched('xnu', PROCESS + name + '.c'), 'sys_' + name)
            self.assertIn(f'dserver_rpc_{name}(target_tport, pid, t)', impl)
            self.assertIn('return -code;', impl)

    def test_rpc_calls_exist(self):
        # #412: upstream darlingserver carries both calls and owns their numbers.
        rpc = self.patched('darlingserver', 'scripts/generate-rpc-wrappers.py')
        calls = rpc.split('\ncalls = [', 1)[1].split('\n]\n', 1)[0]
        names = re.findall(r"^\t\('(\w+)',", calls, re.M)
        for name in ('task_read_for_pid', 'task_inspect_for_pid'):
            self.assertEqual(names.count(name), 1)
        for name in ('task_read_for_pid', 'task_inspect_for_pid'):
            entry = calls.split(f"\t('{name}', [", 1)[1].split('\n\n', 1)[0]
            self.assertIn('XNU_TRAP_NO_DTAPE_DEF', entry)
            self.assertIn("('t', 'uint32_t*', 'uint64_t')", entry)


if __name__ == '__main__':
    unittest.main()
