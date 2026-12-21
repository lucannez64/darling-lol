"""Raw inline x86-64 Darwin syscall trapping via seccomp(SECCOMP_RET_TRAP).

Some macOS binaries execute raw `syscall` (0f 05) instructions with Darwin
class-tagged numbers (0x01000000..0x04ffffff) directly instead of calling
libsystem_kernel wrappers. Without interception, Linux returns -ENOSYS (-38).
This suite verifies the patch wiring and compiles and runs the real seccomp
setup + SIGSYS dispatcher against real inline `syscall` instructions on Linux.
"""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EMULATION = 'darling/src/libsystem_kernel/emulation'
TRAP_H = f'{EMULATION}/include/linux_premigration/signal/darwin_syscall_trap.h'
TRAP_C = f'{EMULATION}/src/linux_premigration/signal/darwin_syscall_trap.c'
SIGEXC_C = f'{EMULATION}/src/linux_premigration/signal/sigexc.c'
SIGPROCMASK_C = f'{EMULATION}/src/xnu_syscall/bsd/impl/signal/sigprocmask.c'
SIGACTION_C = f'{EMULATION}/src/xnu_syscall/bsd/impl/signal/sigaction.c'


def patched_lines(path):
    patch = patch_file('xnu').read_text()
    section = patch.split(f'diff --git a/{path} b/{path}\n', 1)[1].split('\ndiff --git ', 1)[0]
    return '\n'.join(
        line[1:]
        for line in section.splitlines()
        if line.startswith(('+', ' ')) and not line.startswith('+++')
    )


class DarwinSyscallTrapTests(unittest.TestCase):
    def test_sigexc_wiring_and_sigsys_handler_attributes(self):
        sigexc = patched_lines(SIGEXC_C)
        self.assertIn('#include <darling/emulation/linux_premigration/signal/darwin_syscall_trap.h>', sigexc)
        self.assertIn('rclol_darwin_syscall_setup();', sigexc)

        # SIGSYS must run on the caller's normal thread stack (not sigexc_altstack),
        # with sa_mask = 0 and SA_NODEFER, and other handlers must not block SIGSYS.
        self.assertIn('if (linux_signum == LINUX_SIGSYS) {', sigexc)
        self.assertIn('sa.sa_mask = 0;', sigexc)
        self.assertIn(
            'sa.sa_flags = LINUX_SA_RESTORER | LINUX_SA_SIGINFO | LINUX_SA_RESTART | LINUX_SA_NODEFER;',
            sigexc,
        )
        self.assertIn('sa.sa_mask = 0x7fffffff & ~(1ull << (LINUX_SIGSYS - 1));', sigexc)

        # SIGSYS fast path must run before forwarding to app handlers or Mach exceptions.
        hook = 'if (linux_signum == LINUX_SIGSYS && rclol_darwin_syscall_handle(info, ctxt))\n\t\treturn;'
        handler = sigexc[sigexc.index('void sigexc_handler('):]
        self.assertIn(hook, handler)
        self.assertLess(handler.index(hook), handler.index('emulate_arm64_sigill'))

        # Guest handler masks must keep SIGSYS deliverable.
        forward = sigexc[sigexc.index('if (!(sig_flags[linux_signum] & BSD_SA_NODEFER))'):]
        forward = forward[:forward.index('// The guard covers only Darling\'s own handler code.')]
        self.assertIn('set = rclol_darwin_syscall_mask(set);', forward)

    def test_sigprocmask_and_sigaction_keep_sigsys_deliverable(self):
        procmask = patched_lines(SIGPROCMASK_C)
        self.assertIn('in = rclol_darwin_syscall_mask(in);', procmask)
        self.assertLess(procmask.index('rclol_darwin_syscall_mask('), procmask.index('__NR_rt_sigprocmask'))

        sigact = patched_lines(SIGACTION_C)
        self.assertIn('sa.sa_mask = rclol_darwin_syscall_mask(sa_mask);', sigact)

    @unittest.skipUnless(shutil.which('cc') and platform.machine() == 'x86_64', 'x86_64 C compiler required')
    def test_mask_helper_clears_only_sigsys_when_active(self):
        header = patched_lines(TRAP_H)
        helper = header[header.index('static inline unsigned long long rclol_darwin_syscall_mask('):]
        helper = helper[:helper.index('\n}\n') + 3]
        harness = f"""
#include <assert.h>
#include <signal.h>
static int g_on;
static int rclol_darwin_syscall_active(void) {{ return g_on; }}
{helper}
int main(void)
{{
    unsigned long long all = ~0ull, bit = 1ull << (SIGSYS - 1);
    assert(rclol_darwin_syscall_mask(all) == all);
    g_on = 1;
    assert(rclol_darwin_syscall_mask(all) == (all & ~bit));
    assert(rclol_darwin_syscall_mask(bit) == 0);
    assert(rclol_darwin_syscall_mask(1ull << (SIGSEGV - 1)) == (1ull << (SIGSEGV - 1)));
    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / 'mask.c'
            exe = Path(td) / 'mask'
            src.write_text(harness)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(src), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    @unittest.skipUnless(shutil.which('cc') and platform.machine() == 'x86_64', 'x86_64 C compiler required')
    def test_seccomp_traps_raw_darwin_syscalls_and_sets_xnu_abi(self):
        src_c = patched_lines(TRAP_C)
        # Strip Darling-specific #include lines so we can compile against host headers
        # and stub syscall tables in a standalone Linux test process.
        body_start = src_c.index('// Minimal Linux seccomp / BPF ABI')
        body_end = src_c.rindex('#endif // __x86_64__')
        impl = src_c[body_start:body_end]
        header = patched_lines(TRAP_H)
        mask_helper = header[header.index('static inline unsigned long long rclol_darwin_syscall_mask('):]
        mask_helper = mask_helper[:mask_helper.index('\n}\n') + 3]

        harness = f"""
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <ucontext.h>
#include <unistd.h>

typedef unsigned long long linux_sigset_t;
struct linux_siginfo {{
    int si_signo;
    int si_errno;
    int si_code;
    void* _si_addr;
    int _pad[28];
}};
struct linux_gregset {{
    long long r8, r9, r10, r11, r12, r13, r14, r15, rdi, rsi, rbp, rbx;
    long long rdx, rax, rcx, rsp, rip, efl;
    short cs, gs, fs, __pad0;
    long long err, trapno, oldmask, cr2;
}};
struct linux_ucontext {{
    unsigned long uc_flags;
    struct linux_ucontext* uc_link;
    stack_t uc_stack;
    struct {{
        struct linux_gregset gregs;
        void* fpregs;
        unsigned long long __reserved[8];
    }} uc_mcontext;
    linux_sigset_t uc_sigmask;
}};

/* Darling's LINUX_SYSCALL returns -errno on failure, not -1/errno. */
static long rclol_sc_ret(long r) {{ return r == -1 ? -errno : r; }}
#define LINUX_SYSCALL0(nr) rclol_sc_ret(syscall((nr)))
#define LINUX_SYSCALL(nr, ...) rclol_sc_ret(syscall((nr), __VA_ARGS__))
static void __simple_printf(const char* fmt, ...) {{ (void)fmt; }}

/* Darwin sigset_t is 32 bits; the test keeps Linux bit numbering (identity
 * conversion) so masks can be checked against the host's live mask. */
typedef unsigned int darwin_sigset_t;
static void sigset_bsd_to_linux(const darwin_sigset_t* b, linux_sigset_t* l) {{ *l = *b; }}
static void sigset_linux_to_bsd(const linux_sigset_t* l, darwin_sigset_t* b) {{ *b = (darwin_sigset_t)*l; }}
static unsigned long long rclol_cpuid_fault_mask(unsigned long long m) {{ return m; }}
int rclol_darwin_syscall_active(void);
{mask_helper}

void* __bsd_syscall_table[600];
void* __mach_syscall_table[128];
void* __machdep_syscall_table[10];

static volatile int g_sigsys_count = 0;
static volatile long g_last_args[6];
static volatile long g_a7, g_a8;

static long fake_getpid(long a1, long a2, long a3, long a4, long a5, long a6) {{
    g_last_args[0] = a1; g_last_args[1] = a2; g_last_args[2] = a3;
    g_last_args[3] = a4; g_last_args[4] = a5; g_last_args[5] = a6;
    return 12345;
}}
static long fake_ptrace(int req, int pid, void* addr, int data) {{
    (void)pid; (void)addr; (void)data;
    return (req == 31) ? 0 : -22;
}}
static long fake_csrctl(uint32_t op, uint32_t* out, size_t sz) {{
    if (op == 1 && out && sz == 4) {{ *out = 0; return 0; }}
    return -1; /* -EPERM */
}}
long sys_pipe(int fds[2]) {{
    fds[0] = 77;
    fds[1] = 88;
    return 77;
}}
static long fake_task_self(void) {{ return 0x103; }}
static long fake_machdep(long a1) {{ return a1 + 9; }}
static long fake_fork(void) {{
    pid_t p = fork();
    return p < 0 ? -errno : p;
}}
static long fake_eight(long a1, long a2, long a3, long a4, long a5, long a6, long a7, long a8) {{
    (void)a1; (void)a2; (void)a3; (void)a4; (void)a5; (void)a6;
    g_a7 = a7; g_a8 = a8;
    return 0;
}}
/* machdep slot 3 (thread_set_tsd_base) returns void, like the real handler. */
static volatile long g_tsd_ran, g_tsd_ptr, g_tsd_unk;
static void fake_set_tsd(void* ptr, int unk) {{
    g_tsd_ran = 1; g_tsd_ptr = (long)ptr; g_tsd_unk = unk;
}}

#define sigset_t darwin_sigset_t
{impl}
#undef sigset_t

/* raw8(a1..a6, a7, a8, nr): like a libsystem wrapper, args 7 and 8 are on
 * the stack above the return address when `syscall` runs. */
long raw8(long a1, long a2, long a3, long a4, long a5, long a6, long a7, long a8, long nr);
__asm__(
    ".text\\n"
    ".globl raw8\\n"
    "raw8:\\n"
    "  movq 24(%rsp), %rax\\n"
    "  movq %rcx, %r10\\n"
    "  syscall\\n"
    "  ret\\n");

/* raw_on_stack(nr, sp, a1): issue a raw syscall with RDI = a1 and RSP switched
 * to `sp`, so the spilled arguments at sp+8 can sit on an unmapped page.
 * Returns RAX, negated when the carry flag reports an error. */
long raw_on_stack(long nr, long sp, long a1);
__asm__(
    ".text\\n"
    ".globl raw_on_stack\\n"
    "raw_on_stack:\\n"
    "  pushq %rbx\\n"
    "  movq %rsp, %rbx\\n"
    "  movq %rdi, %rax\\n"
    "  movq %rdx, %rdi\\n"
    "  movq %rsi, %rsp\\n"
    "  xorl %esi, %esi\\n"
    "  xorl %edx, %edx\\n"
    "  xorl %r10d, %r10d\\n"
    "  xorl %r8d, %r8d\\n"
    "  xorl %r9d, %r9d\\n"
    "  syscall\\n"
    "  jnc 1f\\n"
    "  negq %rax\\n"
    "1:\\n"
    "  movq %rbx, %rsp\\n"
    "  popq %rbx\\n"
    "  ret\\n");

/* Repeatedly unmaps and remaps one page so a copy fallback that checks a
 * mapping and then dereferences it would eventually fault. */
static char* volatile g_race_page;
static volatile int g_race_stop;
static void* race_remap(void* arg) {{
    long pg = (long)arg;
    while (!g_race_stop) {{
        munmap(g_race_page, pg);
        mmap(g_race_page, pg, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    }}
    return NULL;
}}

static void sigsys_handler(int sig, siginfo_t* info, void* uctx) {{
    (void)sig;
    g_sigsys_count++;
    bool ok = rclol_darwin_syscall_handle((struct linux_siginfo*)info, (struct linux_ucontext*)uctx);
    assert(ok);
}}

static void raw_call(uint32_t nr, long a1, long a2, long a3, long a4, long a5, long a6,
                     long* out_rax, long* out_rdx, uint8_t* out_cf) {{
    long rax = (long)nr;
    long rdx = a3;
    uint8_t cf = 0;
    register long r10 __asm__("r10") = a4;
    register long r8  __asm__("r8")  = a5;
    register long r9  __asm__("r9")  = a6;
    __asm__ __volatile__(
        "syscall\\n"
        "setc %2\\n"
        : "+a"(rax), "+d"(rdx), "=r"(cf)
        : "D"(a1), "S"(a2), "r"(r10), "r"(r8), "r"(r9)
        : "rcx", "r11", "memory", "cc"
    );
    *out_rax = rax;
    *out_rdx = rdx;
    *out_cf = cf;
}}

int main(void) {{
    __bsd_syscall_table[20] = (void*)fake_getpid;
    __bsd_syscall_table[26] = (void*)fake_ptrace;
    __bsd_syscall_table[483] = (void*)fake_csrctl;
    __mach_syscall_table[28] = (void*)fake_task_self;
    __machdep_syscall_table[3] = (void*)fake_set_tsd;  /* void return, typed adapter */
    __machdep_syscall_table[5] = (void*)fake_machdep;  /* generic long-returning slot */
    __bsd_syscall_table[2] = (void*)fake_fork;
    __bsd_syscall_table[40] = (void*)fake_eight; /* 6-arg slot: no stack read */
    __bsd_syscall_table[305] = (void*)fake_eight; /* psynch_cvwait, 8 args */
    __bsd_syscall_table[303] = (void*)fake_eight; /* psynch_cvbroad, 7 args */
    __mach_syscall_table[32] = (void*)fake_eight; /* mach_msg_overwrite_trap, 8 args */
    __bsd_syscall_table[369] = (void*)fake_eight; /* kevent64, 7 args */

    /* An alternate signal stack lets the EFAULT test run a syscall with RSP
     * at the edge of an unmapped page. */
    static char altstack_mem[1 << 16];
    stack_t ss;
    memset(&ss, 0, sizeof(ss));
    ss.ss_sp = altstack_mem;
    ss.ss_size = sizeof(altstack_mem);
    assert(sigaltstack(&ss, NULL) == 0);

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = sigsys_handler;
    sa.sa_flags = SA_SIGINFO | SA_NODEFER | SA_ONSTACK;
    assert(sigaction(SIGSYS, &sa, NULL) == 0);

    if (getenv("RCLOL_TEST_INHERITED")) {{
        /* Started by execve under an installed filter with the opt-out set:
         * the inherited filter still traps, so setup must detect it and keep
         * SIGSYS deliverable even when the guest blocks every signal. */
        rclol_darwin_syscall_setup();
        assert(rclol_darwin_syscall_active());
        assert(darwin_syscall_probe_hit == 1);
        linux_sigset_t all = rclol_darwin_syscall_mask(~0ull);
        assert(syscall(__NR_rt_sigprocmask, SIG_SETMASK, &all, NULL, sizeof(all)) == 0);
        long rax = 0, rdx = 0; uint8_t cf = 0;
        raw_call(0x02000014U, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
        assert(cf == 0 && rax == 12345);
        return 0;
    }}

    if (getenv("RCLOL_DARWIN_SYSCALL_TRAP") && strcmp(getenv("RCLOL_DARWIN_SYSCALL_TRAP"), "0") == 0) {{
        rclol_darwin_syscall_setup();
        assert(!rclol_darwin_syscall_active());
        long rax = 0, rdx = 0; uint8_t cf = 0;
        raw_call(0x02000014U, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
        assert(rax == -ENOSYS);
        assert(g_sigsys_count == 0);
        return 0;
    }}

    rclol_darwin_syscall_setup();
    if (!rclol_darwin_syscall_active()) {{
        /* Container/kernel refused seccomp filter; skip live assertions. */
        return 77;
    }}

    long rax = 0, rdx = 0;
    uint8_t cf = 0;

    /* 1. BSD getpid + all 6 register arguments (r10 as arg4) */
    raw_call(0x02000014U, 11, 22, 33, 44, 55, 66, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 12345 && rdx == 0);
    assert(g_last_args[0] == 11 && g_last_args[1] == 22 && g_last_args[2] == 33);
    assert(g_last_args[3] == 44 && g_last_args[4] == 55 && g_last_args[5] == 66);

    /* 2. BSD ptrace(PT_DENY_ATTACH=31) -> success (CF=0, rax=0) */
    raw_call(0x0200001aU, 31, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0);

    /* 3. BSD csrctl success + error (CF=1, positive BSD errno) */
    uint32_t cfg = 0xdeadbeefU;
    raw_call(0x020001e3U, 1, (long)&cfg, 4, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0 && cfg == 0);
    raw_call(0x020001e3U, 0, (long)&cfg, 4, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 1 && rax == 1); /* EPERM */

    /* 4. BSD pipe returns fd0 in rax and fd1 in rdx */
    raw_call(0x0200002aU, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 77 && rdx == 88);

    /* 5. Unimplemented BSD slot returns CF=1, BSD ENOSYS (78) */
    raw_call(0x02000257U, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 1 && rax == 78);

    /* 6. Mach trap (class 1) */
    raw_call(0x0100001cU, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0x103);

    /* 7. Machdep trap (class 3), generic long-returning slot */
    raw_call(0x03000005U, 41, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 50);

    /* 7b. Machdep slot 3 (thread_set_tsd_base) returns void: the typed adapter
     *     must run it and report a defined success (rax == 0), not a leaked
     *     register value. */
    g_tsd_ran = 0;
    raw_call(0x03000003U, 0xbeef, 7, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0 && g_tsd_ran == 1 && g_tsd_ptr == 0xbeef && g_tsd_unk == 7);

    /* 8. Normal Linux syscall passes straight through without SIGSYS */
    int before = g_sigsys_count;
    assert(syscall(__NR_getpid) > 0);
    assert(g_sigsys_count == before);

    /* 9. Second setup() detects inherited filter via probe and succeeds */
    rclol_darwin_syscall_setup();
    assert(rclol_darwin_syscall_active());
    assert(darwin_syscall_probe_hit == 1);

    /* 10. Raw sigprocmask changes the caller's mask, not just the handler's,
     *     and the old set is the caller's mask. */
    sigset_t host;
    sigemptyset(&host);
    assert(sigprocmask(SIG_SETMASK, &host, NULL) == 0);
    darwin_sigset_t blk = 1u << (SIGUSR1 - 1), old = 0xffffffffu;
    raw_call(0x02000030U, 1 /* SIG_BLOCK */, (long)&blk, (long)&old, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0 && old == 0);
    assert(sigprocmask(SIG_BLOCK, NULL, &host) == 0);
    assert(sigismember(&host, SIGUSR1) == 1);
    /* SIG_SETMASK of everything keeps SIGSYS deliverable */
    darwin_sigset_t all = 0xffffffffu;
    raw_call(0x02000149U, 3 /* SIG_SETMASK via __pthread_sigmask */, (long)&all, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0);
    assert(sigprocmask(SIG_BLOCK, NULL, &host) == 0);
    assert(sigismember(&host, SIGUSR2) == 1 && sigismember(&host, SIGSYS) == 0);
    raw_call(0x02000030U, 9 /* bad how */, (long)&blk, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 1 && rax == 22);
    sigemptyset(&host);
    assert(sigprocmask(SIG_SETMASK, &host, NULL) == 0);

    /* 11. Raw fork: child sees its own PID in RAX and RDX = 1; parent sees the
     *     child PID in RAX and RDX = 0. */
    raw_call(0x02000002U, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    if (cf == 0 && rdx == 1)
        _exit(rax == getpid() ? 42 : 43);  /* child: RAX must be the child PID */
    assert(cf == 0 && rdx == 0 && rax > 0);
    int st = 0;
    assert(waitpid((pid_t)rax, &st, 0) == (pid_t)rax);
    assert(WIFEXITED(st) && WEXITSTATUS(st) == 42);

    /* 12. Arguments past the sixth come from the user stack */
    g_a7 = g_a8 = 0;
    assert(raw8(1, 2, 3, 4, 5, 6, 0x777, 0x888, 0x02000131) == 0);
    assert(g_a7 == 0x777 && g_a8 == 0x888);
    g_a7 = g_a8 = 0;
    assert(raw8(1, 2, 3, 4, 5, 6, 0x777, 0x888, 0x0200012f) == 0);
    assert(g_a7 == 0x777 && g_a8 == 0); /* 7-arg call reads only one */
    g_a7 = g_a8 = 0;
    assert(raw8(1, 2, 3, 4, 5, 6, 0x777, 0x888, 0x01000020) == 0);
    assert(g_a7 == 0x777 && g_a8 == 0x888);
    /* A six-argument slot must not touch the user stack. Route it through
     * fake_eight (which copies whatever it was handed into g_a7/g_a8) with live
     * sentinels on the stack, so an erroneous stack read becomes observable. */
    g_a7 = 0x1234; g_a8 = 0x5678;
    assert(raw8(1, 2, 3, 4, 5, 6, 0xdead, 0xbeef, 0x02000028) == 0); /* slot 40 */
    assert(g_a7 == 0 && g_a8 == 0);

    /* 13. Indirect BSD syscall (slot 0) resolves the real number from the first
     *     argument and reaches the same handler as the direct form. */
    raw_call(0x02000000U, 20 /* getpid */, 11, 22, 33, 44, 55, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 12345);
    assert(g_last_args[0] == 11 && g_last_args[1] == 22 && g_last_args[2] == 33);
    /* Indirect sigprocmask must reach darwin_raw_sigprocmask, not the plain
     * handler, so the mask change survives the trap return. */
    sigemptyset(&host);
    assert(sigprocmask(SIG_SETMASK, &host, NULL) == 0);
    darwin_sigset_t iblk = 1u << (SIGUSR1 - 1);
    raw_call(0x02000000U, 48 /* sigprocmask */, 1 /* SIG_BLOCK */, (long)&iblk, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 0 && rax == 0);
    assert(sigprocmask(SIG_BLOCK, NULL, &host) == 0 && sigismember(&host, SIGUSR1) == 1);
    sigemptyset(&host);
    assert(sigprocmask(SIG_SETMASK, &host, NULL) == 0);

    /* 14. An out-of-range or nested indirect target is rejected with ENOSYS,
     *     never masked down to a valid slot (0x02000014 must not run getpid). */
    raw_call(0x02000000U, 0x02000014L, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 1 && rax == 78);
    raw_call(0x02000000U, 0, 0, 0, 0, 0, 0, &rax, &rdx, &cf);
    assert(cf == 1 && rax == 78);

    /* 15. Unreadable arguments return EFAULT instead of faulting inside the
     *     SIGSYS handler. Needs process_vm_readv on our own pid. */
    char pv_src[8] = "x", pv_dst[8];
    struct rclol_iovec pv_l, pv_r;
    pv_l.base = pv_dst; pv_l.len = 1;
    pv_r.base = pv_src; pv_r.len = 1;
    if (syscall(__NR_process_vm_readv, getpid(), &pv_l, 1, &pv_r, 1, 0) == 1) {{
        /* sigprocmask with an unmapped set: EFAULT, caller's mask and the
         * old-set buffer left untouched. */
        darwin_sigset_t oldm = 0x5a5a;
        raw_call(0x02000030U, 1 /* SIG_BLOCK */, 8 /* unmapped */, (long)&oldm, 0, 0, 0, &rax, &rdx, &cf);
        assert(cf == 1 && rax == 14);
        assert(oldm == 0x5a5a);
        assert(sigprocmask(SIG_BLOCK, NULL, &host) == 0 && sigismember(&host, SIGUSR1) == 0);

        /* kevent64 (7 args) whose seventh argument sits on an unmapped page:
         * EFAULT with carry set, and the handler never runs. */
        long pg = sysconf(_SC_PAGESIZE);
        char* m = mmap(NULL, 2 * pg, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        assert(m != MAP_FAILED);
        assert(mprotect(m + pg, pg, PROT_NONE) == 0);
        g_a7 = 0x4242;
        long edge = (long)(m + pg - 8);  /* sp+8 is the first PROT_NONE byte */
        assert(raw_on_stack(0x02000171L, edge, 0) == -14);
        assert(g_a7 == 0x4242);

        /* Invalid indirect targets are rejected (ENOSYS) without reading the
         * stack, so an unreadable spill area must not turn them into EFAULT. */
        assert(raw_on_stack(0x02000000L, edge, 0x02000014L) == -78);
        assert(raw_on_stack(0x02000000L, edge, 0) == -78);
        /* A short indirect call (getpid takes no arguments) reads nothing
         * from the stack either. */
        assert(raw_on_stack(0x02000000L, edge, 20 /* getpid */) == 12345);

        /* A readable set with an unwritable oldset: the mask change still
         * applies and the failed copyout is ignored, as in XNU. */
        assert(mprotect(m, pg, PROT_READ) == 0);
        sigemptyset(&host);
        assert(sigprocmask(SIG_SETMASK, &host, NULL) == 0);
        darwin_sigset_t wblk = 1u << (SIGUSR1 - 1);
        raw_call(0x02000030U, 1 /* SIG_BLOCK */, (long)&wblk, (long)m, 0, 0, 0, &rax, &rdx, &cf);
        assert(cf == 0 && rax == 0);
        assert(sigprocmask(SIG_BLOCK, NULL, &host) == 0 && sigismember(&host, SIGUSR1) == 1);
        sigemptyset(&host);
        assert(sigprocmask(SIG_SETMASK, &host, NULL) == 0);
        munmap(m, 2 * pg);
    }}

    /* 17. End to end with process_vm_readv/writev denied (EPERM), as under a
     *     container seccomp profile: a forked child stacks a filter that fails
     *     both, then the unreadable-argument cases must still return EFAULT
     *     (via the /proc/self/maps fallback) instead of faulting. */
    {{
        fflush(stdout);
        pid_t dc = fork();
        if (dc == 0) {{
            struct rclol_sock_filter deny[] = {{
                {{ RCLOL_BPF_LD | RCLOL_BPF_W | RCLOL_BPF_ABS, 0, 0, 0 }},
                {{ RCLOL_BPF_JMP | RCLOL_BPF_JEQ | RCLOL_BPF_K, 2, 0, __NR_process_vm_readv }},
                {{ RCLOL_BPF_JMP | RCLOL_BPF_JEQ | RCLOL_BPF_K, 1, 0, __NR_process_vm_writev }},
                {{ RCLOL_BPF_RET | RCLOL_BPF_K, 0, 0, RCLOL_SECCOMP_RET_ALLOW }},
                {{ RCLOL_BPF_RET | RCLOL_BPF_K, 0, 0, 0x00050000U | EPERM }},
            }};
            struct rclol_sock_fprog dprog;
            dprog.len = (uint16_t) (sizeof(deny) / sizeof(deny[0]));
            dprog.filter = deny;
            if (syscall(__NR_seccomp, RCLOL_SECCOMP_SET_MODE_FILTER, 0, &dprog) != 0)
                _exit(77); /* cannot stack a filter here; nothing to check */
            /* confirm the denial is in effect */
            char s1[4] = "ab", d1[4];
            struct rclol_iovec l1, r1;
            l1.base = d1; l1.len = 1; r1.base = s1; r1.len = 1;
            if (syscall(__NR_process_vm_readv, getpid(), &l1, 1, &r1, 1, 0) != -1 || errno != EPERM)
                _exit(10);
            sigset_t h;
            sigemptyset(&h);
            sigprocmask(SIG_SETMASK, &h, NULL);
            long x, y; uint8_t c;
            darwin_sigset_t om = 0x5a5a, vb = 1u << (SIGUSR1 - 1);
            raw_call(0x02000030U, 1, 8 /* unmapped */, (long)&om, 0, 0, 0, &x, &y, &c);
            if (!(c == 1 && x == 14 && om == 0x5a5a)) _exit(11);
            raw_call(0x02000030U, 1, (long)&vb, (long)&om, 0, 0, 0, &x, &y, &c);
            if (!(c == 0 && x == 0 && om == 0)) _exit(12);  /* valid call still works */
            sigprocmask(SIG_BLOCK, NULL, &h);
            if (sigismember(&h, SIGUSR1) != 1) _exit(13);
            long pg2 = sysconf(_SC_PAGESIZE);
            char* g = mmap(NULL, 2 * pg2, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (g == MAP_FAILED || mprotect(g + pg2, pg2, PROT_NONE) != 0) _exit(14);
            if (raw_on_stack(0x02000171L, (long)(g + pg2 - 8), 0) != -14) _exit(15);

            /* The fallback must have no check-then-access window: while
             * another thread keeps unmapping and remapping the page that
             * holds `set`, every call returns success or EFAULT, never a
             * fault inside the handler (which would kill this child). */
            g_race_page = mmap(NULL, pg2, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (g_race_page == MAP_FAILED) _exit(16);
            pthread_t rt;
            if (pthread_create(&rt, NULL, race_remap, (void*)pg2) != 0) _exit(17);
            for (int i = 0; i < 20000; i++) {{
                raw_call(0x02000030U, 1 /* SIG_BLOCK */, (long)g_race_page, 0, 0, 0, 0, &x, &y, &c);
                if (!((c == 0 && x == 0) || (c == 1 && x == 14))) _exit(18);
            }}
            g_race_stop = 1;
            pthread_join(rt, NULL);
            _exit(0);
        }}
        int dst = 0;
        assert(waitpid(dc, &dst, 0) == dc);
        assert(WIFEXITED(dst) && (WEXITSTATUS(dst) == 0 || WEXITSTATUS(dst) == 77));
    }}

    /* 16. The /proc/self/maps fallback used when process_vm_readv/writev are
     *     denied: decides accessibility without touching the pointer. */
    {{
        long pg = sysconf(_SC_PAGESIZE);
        char* m = mmap(NULL, 3 * pg, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        assert(m != MAP_FAILED);
        assert(mprotect(m + pg, pg, PROT_READ) == 0);
        assert(mprotect(m + 2 * pg, pg, PROT_NONE) == 0);
        assert(darwin_range_accessible((uintptr_t)m, 8, 1) == 1);          /* rw */
        assert(darwin_range_accessible((uintptr_t)(m + pg), 8, 0) == 1);   /* r */
        assert(darwin_range_accessible((uintptr_t)(m + pg), 8, 1) == 0);   /* r, need w */
        assert(darwin_range_accessible((uintptr_t)(m + 2 * pg), 8, 0) == 0); /* none */
        assert(darwin_range_accessible((uintptr_t)(m + pg - 4), 8, 0) == 1); /* spans rw->r */
        assert(darwin_range_accessible((uintptr_t)(m + 2 * pg - 4), 8, 0) == 0); /* into none */
        assert(darwin_range_accessible(8, 4, 0) == 0);                       /* unmapped */
        munmap(m, 3 * pg);
    }}

    /* 13. A child execs with the opt-out under the inherited filter */
    fflush(stdout);
    pid_t child = fork();
    if (child == 0) {{
        setenv("RCLOL_DARWIN_SYSCALL_TRAP", "0", 1);
        setenv("RCLOL_TEST_INHERITED", "1", 1);
        char* argv[] = {{ "trap_test", NULL }};
        execv("/proc/self/exe", argv);
        _exit(99);
    }}
    assert(waitpid(child, &st, 0) == child);
    assert(WIFEXITED(st) && WEXITSTATUS(st) == 0);

    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / 'trap_test.c'
            exe = Path(td) / 'trap_test'
            src.write_text(harness)
            subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(src), '-o', str(exe)], check=True)

            # Normal mode
            r = subprocess.run([str(exe)])
            if r.returncode == 77:
                self.skipTest('seccomp(SECCOMP_SET_MODE_FILTER) unavailable in this environment')
            self.assertEqual(r.returncode, 0)

            # Opt-out mode
            env = dict(os.environ, RCLOL_DARWIN_SYSCALL_TRAP='0')
            r_off = subprocess.run([str(exe)], env=env)
            self.assertEqual(r_off.returncode, 0)


if __name__ == '__main__':
    unittest.main()
