"""Compile actual patched syscall bodies with inert RPC stubs; never start a server."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import combined_path, patch_file  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    start = re.search(r'^[\w* ]+\b' + re.escape(name) + r'\([^;]*?\)\s*\{', source, re.M).start()
    opening = source.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end] + '\n'


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class CompatibilityChecks(unittest.TestCase):
    def patched(self, name, path):
        components = json.loads((ROOT / 'upstream/manifest.json').read_text())['components']
        component = next((c for c in components if combined_path(c) == 'patches/' + name + '.patch'), None)
        if component is None:
            # #412: a component whose queue upstream absorbed left the manifest; read the
            # file at the submodule revision the pinned superproject records.
            darling = next(c for c in components if c['path'] == '.')
            top = ROOT / 'build/darling-src'
            if not (top / '.git').exists():
                self.skipTest('prepared Darling sources required')
            entry = subprocess.check_output(['git', '-C', str(top), 'ls-tree', darling['revision'],
                                             'src/external/' + name], text=True).split()
            if not entry:
                raise KeyError(name)
            return subprocess.check_output(['git', '-C', str(top / 'src/external' / name), 'show',
                                            entry[2] + ':' + path]).decode()
        repo = ROOT / 'build/darling-src' / component['path']
        if not (repo / '.git').exists():
            self.skipTest('prepared Darling sources required')
        original = (None if path in component['new_files'] else
                    subprocess.check_output(['git', '-C', str(repo), 'show', component['revision'] + ':' + path]))
        marker = 'diff --git a/' + path + ' b/' + path + '\n'
        patch_text = patch_file(name).read_text()
        if marker not in patch_text:
            return original.decode()
        patch = patch_text.split(marker, 1)[1].split('\ndiff --git ', 1)[0]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if original is not None:
                target.write_bytes(original)
            subprocess.run(['patch', '--silent', '-p1', '-d', folder], input=marker + patch + ("" if patch.endswith("\n") else "\n"),
                           text=True, check=True, capture_output=True)
            return target.read_text()

    def run_c(self, source):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'check.c'
            file.write_text(source)
            binary = Path(folder) / 'check'
            result = subprocess.run(['cc', '-std=c11', '-O0', str(file), '-o', str(binary)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsupported_mach_calls_return_errors_and_initialize_outputs(self):
        bodies = []
        for path, names in {
            'duct-tape/src/task.c': ['task_set_exc_guard_behavior', 'task_set_phys_footprint_limit'],
            'duct-tape/src/stubs.c': ['PE_i_can_has_debugger'],
        }.items():
            source = self.patched('darlingserver', path)
            bodies.extend(function(source, name) for name in names)
        self.run_c('''
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <assert.h>
typedef int kern_return_t;
typedef unsigned task_exc_guard_behavior_t;
struct task { task_exc_guard_behavior_t task_exc_guard; };
typedef struct task *task_t;
#define TASK_NULL ((task_t) 0)
#define KERN_SUCCESS 0
#define KERN_INVALID_ARGUMENT 4
#define KERN_FAILURE 5
#define KERN_INVALID_TASK 16
#define KERN_INVALID_VALUE 18
#define TASK_EXC_GUARD_ALL 0xffu
#define dtape_stub_unsafe(...) abort()
''' + ''.join(bodies) + '''
int main(void) {
    /* #412: upstream darlingserver keeps the guard behaviour and answers the footprint limit
     * as XNU without CONFIG_MEMORYSTATUS (a failed MIG reply carries no out values). */
    struct task task = {0};
    int old = 123;
    assert(task_set_exc_guard_behavior(NULL, 0) == KERN_INVALID_TASK);
    assert(task_set_exc_guard_behavior(&task, 0x100) == KERN_INVALID_VALUE && task.task_exc_guard == 0);
    assert(task_set_exc_guard_behavior(&task, 0x11) == KERN_SUCCESS && task.task_exc_guard == 0x11);
    assert(task_set_phys_footprint_limit(&task, 100, &old) == KERN_FAILURE);
    assert(task_set_phys_footprint_limit(NULL, 100, NULL) == KERN_FAILURE);
    uint32_t debugger = 123;
    assert(PE_i_can_has_debugger(&debugger) == 0 && debugger == 0);
    assert(PE_i_can_has_debugger(NULL) == 0);
}
''')

    def test_ptrace_unknown_request_and_existing_requests(self):
        base = 'darling/src/libsystem_kernel/emulation/'
        source = self.patched('xnu', base + 'src/xnu_syscall/bsd/impl/misc/ptrace.c')
        header = self.patched('xnu', base + 'include/xnu_syscall/bsd/impl/misc/ptrace.h')
        self.run_c('''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <signal.h>
#include <stddef.h>
#include <stdlib.h>
#include <unistd.h>
#define __simple_printf(...) ((void)0)
#define __simple_kprintf(...) ((void)0)
#define __simple_abort() abort()
static int calls;
static int sys_getppid(void) { return 1; }
static int errno_linux_to_bsd(int value) { return value; }
static int dserver_rpc_set_tracer(int a, int b) { ++calls; return 0; }
static int sys_kill(int a, int b, int c) { ++calls; return 0; }
static int dserver_rpc_ptrace_sigexc(int a, bool b) { ++calls; return 0; }
static int dserver_rpc_tid_for_thread(void *a, int *b) { ++calls; *b = 1; return 0; }
static int dserver_rpc_ptrace_thupdate(int a, int b) { ++calls; return 0; }
/* #412: upstream xnu 31198b9c implements PT_ATTACH and records PT_DENY_ATTACH in darlingserver;
 * the extracted body keeps calls to ptrace.c's own static helpers. */
static int dserver_rpc_cs_deny_attach(void) { ++calls; return 0; }
static void tracee_add(int pid) { (void)pid; }
static void tracee_remove(int pid) { (void)pid; }
static void resume_stopped_at_start(int pid) { (void)pid; }
static long ptrace_continue(int pid, void* addr, int data) { (void)pid; (void)addr; (void)data; ++calls; return 0; }
''' + header + function(source, 'sys_ptrace') + '''
int main(void) {
    for (int i = 0; i < 1000; ++i) assert(sys_ptrace(0x7fffffff, 0, NULL, 0) == -EINVAL);
    assert(calls == 0);
    assert(sys_ptrace(XNU_PT_DENY_ATTACH, 0, NULL, 0) == 0 && calls == 1);
    assert(sys_ptrace(XNU_PT_PTRACE_ME, 0, NULL, 0) == 0 && calls == 2);
    assert(sys_ptrace(XNU_PT_ATTACH, 5, NULL, 0) == 0 && calls > 2);
}
''')
