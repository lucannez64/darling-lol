"""Per-process credentials and executable path in process listings.

XNU reports each process's own uid/gid in proc_pidinfo(PROC_PIDT_SHORTBSDINFO /
PROC_PIDTBSDINFO) and sysctl KERN_PROC, and a forked child keeps its parent's
executable until it execs. Darling used to stamp the caller's uid on every
process and left a forked-not-exec'd child (shellspawn's session child) with an
empty path, which proc_pidpath turned into "/Volumes/SystemRoot".
"""
import re
import shutil
import unittest

import test_runtime_compatibility as compat

function = compat.function

PROC_INFO = ('darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/proc_info.c')
SYSCTL_PROC = ('darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/misc/sysctl_proc.c')


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class ProcessCredentialTests(unittest.TestCase):
    patched = compat.CompatibilityChecks.patched
    run_c = compat.CompatibilityChecks.run_c

    def test_uidgid_lookup_uses_target_and_falls_back_to_caller(self):
        body = function(self.patched('xnu', SYSCTL_PROC), 'darling_process_uidgid')
        self.run_c('''
#include <assert.h>
#include <stdint.h>
#define ESRCH 3
static int sys_getuid(void) { return 501; }
static int sys_getgid(void) { return 20; }
static int dserver_rpc_process_uidgid(int32_t pid, int32_t* uid, int32_t* gid) {
	if (pid == 1) { *uid = 0; *gid = 0; return 0; }          /* launchd */
	if (pid == 7) { *uid = 278; *gid = 278; return 0; }      /* daemon with UserName */
	if (pid == 9) { *uid = -1; *gid = -1; return 0; }        /* no credentials */
	if (pid == 8) return -22;                                /* server error */
	return ESRCH;                                            /* unknown/exited */
}
''' + body + '''
int main(void) {
	int uid = -5, gid = -5;
	darling_process_uidgid(1, &uid, &gid); assert(uid == 0 && gid == 0);
	darling_process_uidgid(7, &uid, &gid); assert(uid == 278 && gid == 278);
	darling_process_uidgid(42, &uid, &gid); assert(uid == 501 && gid == 20);
	darling_process_uidgid(8, &uid, &gid); assert(uid == 501 && gid == 20);
	darling_process_uidgid(9, &uid, &gid); assert(uid == 501 && gid == 20);
	return 0;
}
''')

    def test_listings_use_each_target_process_credentials(self):
        shortinfo = function(self.patched('xnu', PROC_INFO), '_proc_pidinfo_shortbsdinfo')
        self.assertIn('darling_process_uidgid(pid, &uid, &gid);', shortinfo)
        self.assertNotIn('static int uid', shortinfo)
        self.assertNotIn('sys_getuid()', shortinfo)

        load_proc = function(self.patched('xnu', SYSCTL_PROC), 'load_proc')
        self.assertIn('darling_process_uidgid(kinfo->kinfo.kp_proc.p_pid, &uid, &gid);', load_proc)
        self.assertNotIn('static int uid', load_proc)
        self.assertNotIn('everything is owned by us', load_proc)
        # KERN_PROC_UID / KERN_PROC_RUID filter on the per-process value.
        self.assertLess(load_proc.index('darling_process_uidgid('),
                        load_proc.index('case KERN_PROC_UID:'))

    def test_server_reports_target_audit_token_and_keeps_call_numbers(self):
        rpc = self.patched('darlingserver', 'scripts/generate-rpc-wrappers.py')
        calls = rpc.split('\ncalls = [', 1)[1].split('\n]\n', 1)[0]
        names = re.findall(r"^\t\('(\w+)',", calls, re.M)
        # Appended after the last upstream-era call: later calls may follow,
        # but nothing may be inserted before it (call numbers must not shift).
        self.assertEqual(names.index('process_uidgid'), names.index('trustcache_contains') + 1,
                         'append new calls to keep numbering stable')
        self.assertEqual(names.count('process_uidgid'), 1)

        call = self.patched('darlingserver', 'src/call.cpp')
        body = call.split('void DarlingServer::Call::ProcessUidgid::processCall() {', 1)[1]
        body = body.split('\n}\n', 1)[0]
        self.assertIn('lookupEntryByNSID(_body.pid)', body)
        self.assertIn('dtape_task_uidgid(targetProcess->_dtapeTask, -1, -1, &uid, &gid);', body)
        self.assertIn('code = ESRCH;', body)

    def test_fork_child_inherits_executable_path(self):
        process = self.patched('darlingserver', 'src/process.cpp')
        ctor = process.split('DarlingServer::Process::Process(ID id', 1)[1]
        ctor = ctor.split('DarlingServer::Process::Process(KernelProcessConstructorTag', 1)[0]
        parent_block = ctor.split('if (parentProcess) {', 1)[1]
        self.assertIn('std::shared_lock parentLock(parentProcess->_rwlock);', parent_block)
        self.assertIn('_executablePath = parentProcess->_executablePath;', parent_block)


if __name__ == '__main__':
    unittest.main()
