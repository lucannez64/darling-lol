"""sysctl({CTL_KERN, KERN_PROC, ...}) macOS parity tests.

Covers the two XNU sysctl_prochandle behaviors expected by macOS callers:
- `KERN_PROC_ALL` accepts a 3-element MIB `{CTL_KERN, KERN_PROC, KERN_PROC_ALL}`
  (as well as a 4-element MIB with an unused trailing argument), whereas other
  `KERN_PROC_*` selectors (e.g. `KERN_PROC_PID`) still require 4 elements.
- `_sysctl_proc(..., out=NULL, &buflen)` treats `*buflen` as out-only (ignoring
  any non-zero initial value instead of failing with `-EFAULT`) and adds
  XNU's `KERN_PROCSLOP` (`5 * sizeof(struct kinfo_proc)`) headroom on
  multi-process queries so newly spawned processes between the size probe and
  fetch do not immediately fail.
"""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import test_runtime_compatibility as sources
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BSD = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/misc'
SYSCTL_KERN = f'{BSD}/sysctl_kern.c'
SYSCTL_PROC = f'{BSD}/sysctl_proc.c'


def section(target):
    patch = patch_file('xnu').read_text()
    marker = f'diff --git a/{target} b/{target}\n'
    return patch.split(marker, 1)[1].split('\ndiff --git ', 1)[0]


def new_side(target):
    lines = []
    for line in section(target).splitlines():
        if line.startswith('+++') or line.startswith('---') or line.startswith('@@'):
            continue
        if line.startswith('+'):
            lines.append(line[1:])
        elif line.startswith(' '):
            lines.append(line[1:])
    return '\n'.join(lines) + '\n'


def extract_fn(text, start_sig, end_marker='\n}\n'):
    start = text.index(start_sig)
    end = text.index(end_marker, start) + len(end_marker)
    return text[start:end]


def reconstruct_file(target):
    xnu_repo = ROOT / 'build/darling-src/src/external/xnu'
    if not (xnu_repo / '.git').exists():
        return None
    manifest = json.loads((ROOT / 'upstream/manifest.json').read_text())
    comp = next(c for c in manifest['components'] if c['path'] == 'src/external/xnu')
    rev = comp['revision']
    base = subprocess.run(
        ['git', '-C', str(xnu_repo), 'show', f'{rev}:{target}'],
        capture_output=True, text=True, check=True,
    ).stdout
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / Path(target).name
        diff = Path(tmp) / 'file.patch'
        src.write_text(base)
        diff.write_text(f'diff --git a/{target} b/{target}\n' + section(target) + '\n')
        subprocess.run(
            ['patch', '--quiet', '-f', str(src), str(diff)],
            check=True, capture_output=True, text=True,
        )
        return src.read_text()


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class SysctlKernProcTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c

    def test_handle_proc_accepts_3_and_4_element_mib_for_kern_proc_all(self):
        src = reconstruct_file(SYSCTL_KERN)
        if src is not None:
            fn = extract_fn(src, 'sysctl_handler(handle_proc)\n{')
        else:
            hunk = new_side(SYSCTL_KERN)
            if 'sysctl_handler(handle_proc)\n{' not in hunk:
                # Upstream handle_proc accepts both MIB lengths; the patch no longer touches it.
                self.skipTest('prepared Darling sources required (handle_proc is upstream)')
            start = hunk.index('sysctl_handler(handle_proc)\n{')
            end_line = 'return _sysctl_proc(name[2], name[3], (struct kinfo_proc*) old, oldlen);\n'
            end = hunk.index(end_line, start) + len(end_line)
            fn = hunk[start:end] + '}\n'
        self.run_c(r'''
#include <assert.h>
#include <errno.h>
#include <stddef.h>

#define CTL_KERN 1
#define KERN_PROC 14
#define KERN_PROC_ALL 0
#define KERN_PROC_PID 1

struct kinfo_proc { int dummy; };

#define sysctl_handler(_hname) \
    long _hname(const int* name, int nlen, void* old, unsigned long* oldlen, void* _new, unsigned long newlen)

static int last_what = -1;
static int last_flag = -1;
static void* last_out = (void*)1;
static unsigned long* last_buflen = NULL;
static int call_count = 0;

int _sysctl_proc(int what, int flag, struct kinfo_proc* out, unsigned long* buflen)
{
    call_count++;
    last_what = what;
    last_flag = flag;
    last_out = out;
    last_buflen = buflen;
    return 0;
}
''' + fn + r'''
int main(void)
{
    unsigned long len = 0;

    /* 3-element MIB for KERN_PROC_ALL (standard macOS / BSD form) */
    int mib3[3] = { CTL_KERN, KERN_PROC, KERN_PROC_ALL };
    assert(handle_proc(mib3, 3, NULL, &len, NULL, 0) == 0);
    assert(call_count == 1);
    assert(last_what == KERN_PROC_ALL);
    assert(last_flag == 0);
    assert(last_out == NULL);
    assert(last_buflen == &len);

    /* 4-element MIB for KERN_PROC_ALL */
    int mib4[4] = { CTL_KERN, KERN_PROC, KERN_PROC_ALL, 0 };
    assert(handle_proc(mib4, 4, NULL, &len, NULL, 0) == 0);
    assert(call_count == 2);
    assert(last_what == KERN_PROC_ALL);
    assert(last_flag == 0);

    /* 3-element MIB for KERN_PROC_PID must still fail with -ENOENT */
    int mib_pid3[3] = { CTL_KERN, KERN_PROC, KERN_PROC_PID };
    assert(handle_proc(mib_pid3, 3, NULL, &len, NULL, 0) == -ENOENT);
    assert(call_count == 2);

    /* 4-element MIB for KERN_PROC_PID forwards the pid argument */
    int mib_pid4[4] = { CTL_KERN, KERN_PROC, KERN_PROC_PID, 4242 };
    struct kinfo_proc out;
    assert(handle_proc(mib_pid4, 4, &out, &len, NULL, 0) == 0);
    assert(call_count == 3);
    assert(last_what == KERN_PROC_PID);
    assert(last_flag == 4242);
    assert(last_out == &out);

    /* Too-short MIBs fail cleanly without dereferencing name[2] */
    int mib2[2] = { CTL_KERN, KERN_PROC };
    assert(handle_proc(mib2, 2, NULL, &len, NULL, 0) == -ENOENT);
    assert(handle_proc(NULL, 0, NULL, &len, NULL, 0) == -ENOENT);
    assert(call_count == 3);
    return 0;
}
''')

    def test_sysctl_proc_null_out_ignores_input_len_and_adds_slop(self):
        src = reconstruct_file(SYSCTL_PROC)
        if src is None:
            self.skipTest('build/darling-src/src/external/xnu checkout not present')
        fn = extract_fn(src, 'int _sysctl_proc(int what, int flag, struct kinfo_proc* out, unsigned long* buflen)\n{')
        self.run_c(r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#define KERN_PROC_ALL 0
#define KERN_PROC_PID 1
#define BSD_O_RDONLY 0
#define BSD_O_DIRECTORY 0
#define DT_DIR 4
#define isdigit(c) ((c) >= '0' && (c) <= '9')

struct kinfo_proc {
    int pid;
    char pad[644];
};

struct kinfo_proc_chain {
    struct kinfo_proc_chain* next;
    struct kinfo_proc kinfo;
};

/* upstream lists kernel_task (pid 0) itself; this harness leaves it out */
static int kernel_proc_matches(int what, int flag) { (void) what; (void) flag; return 0; }
static struct kinfo_proc_chain* load_kernel_proc(void) { return NULL; }
/* the size probe counts the pids darlingserver knows without loading them */
static int dserver_rpc_task_is_64_bit(int pid, bool* is_64_bit) { (void) pid; *is_64_bit = true; return 0; }
static long long __simple_atoi(const char* s, const char** end) { (void) end; return atoll(s); }
static int host_platform_is_android(void) { return 0; }
#define __simple_sprintf sprintf
#include <stdio.h>

struct bsd_dirent {
    unsigned short d_reclen;
    unsigned char d_type;
    char d_name[32];
};

static int fake_pids[] = { 1, 10, 42 };
static int fake_dir_done;
static int load_proc_calls;

static int sys_open_nocancel(const char* path, int flags, int mode)
{
    (void)path; (void)flags; (void)mode;
    fake_dir_done = 0;
    return 7;
}

static int close_internal(int fd)
{
    assert(fd == 7);
    return 0;
}

static int sys_getdirentries(int fd, char* buf, unsigned int nbytes, long* basep)
{
    (void)fd; (void)basep;
    if (fake_dir_done)
        return 0;
    fake_dir_done = 1;
    int pos = 0;
    const char* names[] = { "self", "1", "10", "42", "uptime" };
    unsigned char types[] = { DT_DIR, DT_DIR, DT_DIR, DT_DIR, 8 };
    for (int i = 0; i < 5; i++) {
        struct bsd_dirent* d = (struct bsd_dirent*)(buf + pos);
        memset(d, 0, sizeof(*d));
        d->d_reclen = sizeof(*d);
        d->d_type = types[i];
        strcpy(d->d_name, names[i]);
        pos += d->d_reclen;
    }
    assert((unsigned int)pos <= nbytes);
    return pos;
}

static struct kinfo_proc_chain* load_proc(const char* name, int what, int flag)
{
    load_proc_calls++;
    int pid = atoi(name);
    if (what == KERN_PROC_PID && pid != flag)
        return NULL;
    struct kinfo_proc_chain* c = calloc(1, sizeof(*c));
    c->kinfo.pid = pid;
    return c;
}

static void free_chain(struct kinfo_proc_chain* chain)
{
    while (chain) {
        struct kinfo_proc_chain* next = chain->next;
        free(chain);
        chain = next;
    }
}
''' + fn + r'''
int main(void)
{
    assert(sizeof(struct kinfo_proc) == 648);

    /* NULL buflen still returns -EFAULT */
    assert(_sysctl_proc(KERN_PROC_ALL, 0, NULL, NULL) == -EFAULT);

    /* out == NULL with uninitialized non-zero *buflen must succeed (no -EFAULT)
     * and include KERN_PROCSLOP (5 extra slots) without loading every proc. */
    unsigned long len = 999999;
    load_proc_calls = 0;
    assert(_sysctl_proc(KERN_PROC_ALL, 0, NULL, &len) == 0);
    assert(load_proc_calls == 0);
    assert(len == (3 + 5) * sizeof(struct kinfo_proc));

    /* Fetch with the probed size succeeds and returns the exact 3 entries */
    struct kinfo_proc* buf = malloc(len);
    assert(_sysctl_proc(KERN_PROC_ALL, 0, buf, &len) == 0);
    assert(len == 3 * sizeof(struct kinfo_proc));
    assert(buf[0].pid == 1 && buf[1].pid == 10 && buf[2].pid == 42);
    free(buf);

    /* Undersized non-NULL buffer returns -ENOMEM (as macOS sysctl does) and reports exact needed bytes */
    struct kinfo_proc small[2];
    len = sizeof(small);
    assert(_sysctl_proc(KERN_PROC_ALL, 0, small, &len) == -ENOMEM);
    assert(len == 3 * sizeof(struct kinfo_proc));

    /* KERN_PROC_PID size probe: one process plus the same slop (upstream xnu 31198b9c, observed on
     * macOS 26.7.3 and 10.14.4: a probe for one process is 6 structures) */
    len = 12345;
    assert(_sysctl_proc(KERN_PROC_PID, 42, NULL, &len) == 0);
    assert(len == (1 + 5) * sizeof(struct kinfo_proc));

    (void)fake_pids;
    return 0;
}
''')


if __name__ == '__main__':
    unittest.main()
