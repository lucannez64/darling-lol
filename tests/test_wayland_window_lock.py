"""The Wayland backend tells the session supervisor when a window is up (#436).

X11 lists no Wayland window, so each guest process holds a shared flock on
RCLOL_WAYLAND_WINDOW_LOCK while it has an xdg_toplevel. test_session_supervisor.py
covers the side that reads /proc/locks.
"""
import shutil
import unittest

import test_runtime_compatibility as compat

WINDOW_M = 'AppKit/Wayland.backend/WaylandWindow.m'


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class WaylandWindowLockTests(unittest.TestCase):
    patched = compat.CompatibilityChecks.patched
    run_c = compat.CompatibilityChecks.run_c

    def test_every_toplevel_is_counted_and_released(self):
        source = self.patched('cocotron', WINDOW_M)
        created = source[source.index('- (void) roleCreated {'):]
        created = created[:created.index('\n}\n')]
        self.assertIn('countToplevel(&_countedToplevel, _toplevel != NULL);', created)
        # The only place that forgets the toplevel; -invalidate and -hideWindow go through it.
        self.assertEqual(source.count('_toplevel = _xdgSurface = _layerSurface = NULL;\n'
                                      '    countToplevel(&_countedToplevel, NO);\n'), 1)
        self.assertEqual(source.count(' _toplevel = '), 2)

    def test_the_lock_is_held_from_the_first_window_to_the_last(self):
        source = self.patched('cocotron', WINDOW_M)
        start = source.index('static void countToplevel(')
        helper = source[start:source.index('\n}\n', start) + 3]
        self.run_c(r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
typedef signed char BOOL;
typedef unsigned long NSUInteger;
#define YES 1
#define NO 0
#define NSLog(...) ((void) 0)
static char opened_path[PATH_MAX];
static int opens, locks, unlocks;
static int fake_open(const char* path, int flags) {
	assert((flags & O_NOFOLLOW) && (flags & O_CLOEXEC));
	strcpy(opened_path, path);
	opens++;
	return 42;
}
static int fake_flock(int fd, int op) {
	assert(fd == 42);
	if (op == LOCK_UN) unlocks++;
	else { assert(op == (LOCK_SH | LOCK_NB)); locks++; }
	return 0;
}
#define open fake_open
#define flock fake_flock
''' + helper + r'''
int main(void) {
	setenv("RCLOL_WAYLAND_WINDOW_LOCK", "/run/user/1000/w.lock", 1);
	BOOL a = NO, b = NO;
	countToplevel(&a, NO);               /* a popup or a repeated unmap */
	assert(opens == 0 && locks == 0 && unlocks == 0);
	countToplevel(&a, YES);
	countToplevel(&a, YES);              /* the role is reported again */
	assert(opens == 1 && locks == 1);
	assert(!strcmp(opened_path, "/Volumes/SystemRoot/run/user/1000/w.lock"));
	countToplevel(&b, YES);
	countToplevel(&a, NO);
	assert(locks == 1 && unlocks == 0);  /* one window is still up */
	countToplevel(&b, NO);
	countToplevel(&b, NO);
	assert(unlocks == 1);
	countToplevel(&a, YES);
	assert(opens == 1 && locks == 2);
	return 0;
}
''')


if __name__ == '__main__':
    unittest.main()
