"""A parked workqueue worker retires after WQ_PARK_TIMEOUT even under signals.

Upstream's worker_return() restarted the full futex timeout after every EINTR,
so the signals Darling uses for thread control could keep an idle worker parked
forever. The queue waits against a monotonic deadline instead. The wait loop is
compiled from the patched workq_kernreturn.c against a fake clock and a futex
that is always interrupted.
"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_runtime_compatibility as sources

WORKQ_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/bsdthread/workq_kernreturn.c'
START = '\tstruct timespec deadline;'
END = '\n\tlibsimple_lock_lock(&workq_lock);\n\n\tif (me.state == 0)'

HARNESS = r'''
#include <assert.h>
#include <stdarg.h>
#include <time.h>
enum { __NR_clock_gettime = 1, __NR_futex };
#define FUTEX_WAIT 0
#define WQ_PARK_TIMEOUT 15
static long now_ns, waits, woken_after = -1;
static long fake(long nr, ...) {
    va_list ap;
    va_start(ap, nr);
    if (nr == __NR_clock_gettime) {
        (void) va_arg(ap, long);
        struct timespec* ts = va_arg(ap, struct timespec*);
        ts->tv_sec = now_ns / 1000000000L;
        ts->tv_nsec = now_ns % 1000000000L;
        va_end(ap);
        return 0;
    }
    int* state = va_arg(ap, int*);
    (void) va_arg(ap, long);
    (void) va_arg(ap, long);
    struct timespec* ts = va_arg(ap, struct timespec*);
    va_end(ap);
    assert(ts && ts->tv_sec >= 0 && ts->tv_nsec >= 0 && ts->tv_nsec < 1000000000L);
    long left = ts->tv_sec * 1000000000L + ts->tv_nsec;
    ++waits;
    if (woken_after >= 0 && waits > woken_after) {
        __atomic_store_n(state, 1, __ATOMIC_RELEASE);
        return -11;
    }
    // A signal arrives 4.3 s into every wait, or the wait times out first.
    if (left <= 4300000000L) { now_ns += left; return -110; }
    now_ns += 4300000000L;
    return -4;
}
#define LINUX_SYSCALL(...) fake(__VA_ARGS__)
struct parked { int state; };
static int park(struct parked* me_ptr) {
    struct parked me = *me_ptr;
    struct timespec ts = { WQ_PARK_TIMEOUT, 0 };
@LOOP@
    return me.state;
}
int main(void) {
    struct parked me = { 0 };
    now_ns = 123456789L;
    assert(park(&me) == 0);
    assert(now_ns - 123456789L == 15000000000L);
    assert(waits == 4);

    now_ns = 0; waits = 0; woken_after = 2;
    assert(park(&me) == 1);
    assert(waits == 3);
    return 0;
}
'''


class WorkqParkDeadline(unittest.TestCase):
    def loop(self):
        text = sources.CompatibilityChecks.patched(self, 'xnu', WORKQ_C)
        start = text.index(START)
        end = text.index(END, start)
        return text[start:end]

    def test_wait_keeps_a_monotonic_deadline(self):
        loop = self.loop()
        self.assertIn('deadline.tv_sec += WQ_PARK_TIMEOUT;', loop)
        self.assertIn('__NR_clock_gettime, 1 /* CLOCK_MONOTONIC */, &now', loop)

    @unittest.skipUnless(shutil.which('cc'), 'needs a C compiler')
    def test_interrupted_worker_retires_on_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, 'park.c')
            src.write_text(HARNESS.replace('@LOOP@', self.loop()))
            exe = Path(tmp, 'park')
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-o', str(exe), str(src)],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(exe)], check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
