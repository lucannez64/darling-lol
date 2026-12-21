"""Run launchd's orphan reaper against tracked and orphaned child fixtures.

Children whose parent dies are reparented to the guest launchd, which only reaped PIDs it has a
job record for, so leftover client processes stayed zombies until shutdown. darling-lol reaped
them on a timer (jobmgr_reap_orphaned_children). #412: upstream darling (ecc27af9) has
jobmgr_reap_orphans in src/launchd/src/core.c: waitid(WNOWAIT) peeks at each exited child, a
tracked one is left for job_reap(), and the reaper runs on a 5 second timer and after every job
reap. This compiles that function against fixtures.
"""
from pathlib import Path
import re
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_runtime_compatibility as sources  # noqa: E402
from patch_sources import patched_text  # noqa: E402


def core():
    return patched_text('darling', 'src/launchd/src/core.c')


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class OrphanReapingTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c

    def test_untracked_exited_children_are_reaped(self):
        text = core()
        start = text.index('void\njobmgr_reap_orphans(void)')
        reaper = sources.function(text[start:].replace('void\njobmgr_reap_orphans', 'void jobmgr_reap_orphans', 1),
                                  'jobmgr_reap_orphans')
        self.run_c(r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
typedef int pid_t;
typedef struct { pid_t si_pid; } siginfo_t;
typedef int idtype_t;
#define P_ALL 0
#define WEXITED 4
#define WNOHANG 1
#define WNOWAIT 0x1000000
struct job { int pid; };
struct manager { struct job *job; };
typedef struct manager *jobmgr_t;
typedef struct job *job_t;
static jobmgr_t root_jobmgr;
static pid_t exited[8];
static int count;
static unsigned reaped;
static int waitid(idtype_t type, int id, siginfo_t *info, int options) {
    assert(type == P_ALL && id == 0 && options == (WEXITED | WNOHANG | WNOWAIT));
    info->si_pid = count ? exited[0] : 0;  /* WNOWAIT: the child stays waitable */
    return 0;
}
static pid_t waitpid(pid_t pid, int *status, int options) {
    assert(status == NULL && options == WNOHANG);
    for (int i = 0; i < count; i++) {
        if (exited[i] == pid) {
            for (int j = i; j + 1 < count; j++) exited[j] = exited[j + 1];
            count--;
            reaped |= 1u << pid;
            return pid;
        }
    }
    return 0;
}
static job_t jobmgr_find_by_pid_deep(jobmgr_t manager, pid_t pid, bool anon_okay) {
    (void)anon_okay;
    return manager->job && manager->job->pid == pid ? manager->job : NULL;
}
''' + reaper + r'''
int main(void) {
    struct job tracked = {2};
    struct manager root = {&tracked};
    root_jobmgr = &root;
    /* untracked zombies are all reaped */
    exited[0] = 4; exited[1] = 5; count = 2;
    jobmgr_reap_orphans();
    assert(reaped == ((1u << 4) | (1u << 5)) && count == 0);
    /* a tracked child keeps its status for job_reap(), which runs the reaper again afterwards */
    reaped = 0; exited[0] = 2; exited[1] = 6; count = 2;
    jobmgr_reap_orphans();
    assert(reaped == 0 && count == 2);
    waitpid(2, NULL, WNOHANG); reaped = 0; /* job_reap() */
    jobmgr_reap_orphans();
    assert(reaped == (1u << 6) && count == 0);
    return 0;
}
''')

    def test_reaper_runs_on_a_timer_and_after_each_job_reap(self):
        text = core()
        self.assertRegex(text, r'kevent_mod\(\(uintptr_t\)&orphan_reap_timer, EVFILT_TIMER, EV_ADD, NOTE_SECONDS, 5, jmr\)')
        self.assertRegex(text, r'kev->ident == \(uintptr_t\)&orphan_reap_timer\) \{\s*jobmgr_reap_orphans\(\);')
        self.assertRegex(text, r'Job was implicitly reaped by the kernel\."\);\s*\}\s*#ifdef DARLING\s*jobmgr_reap_orphans\(\);')
        self.assertIsNone(re.search(r'\bjobmgr_reap_orphaned_children\b', text))


if __name__ == '__main__':
    unittest.main()
