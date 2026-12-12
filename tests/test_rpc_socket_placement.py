"""A new thread's RPC socket must find a descriptor while the table has room (#216).

mldr hands each thread a slot counted down from RLIMIT_NOFILE - 1 and moves the
socket there with F_DUPFD, which only searches upward. When the slot belonged to
a foreign descriptor and every number above it to our own sockets, F_DUPFD failed
with EMFILE although lower numbers were free; the thread printed "Failed to
create socket" and aborted, taking RiotClientServices and the session down.

#412: upstream Darling (ecc27af9 gitlink) moved the bitmap to
src/startup/mldr/socket_bitmap.{c,h} and fixed the collision itself:
socket_bitmap_place() skips a held slot on EMFILE, the allocation is made once
and never freed, and socket_bitmap_put() ignores a descriptor it never handed
out. Its own host test, tests/mldr/socket_bitmap.c, covers the collision
(test_place_below_held_slots); this module compiles and runs it against the
patched sources, adds the full-table case, and checks the abort message that
the darling queue still carries (pr218-rpc-socket-abort-reason).

The compiled tests need the prepared sources: build/darling-src, or
DARLING_LOL_SOURCE.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

CC = shutil.which('cc') or shutil.which('clang') or shutil.which('gcc')
BITMAP_C = 'src/startup/mldr/socket_bitmap.c'
BITMAP_H = 'src/startup/mldr/socket_bitmap.h'
UPSTREAM_TEST = 'tests/mldr/socket_bitmap.c'
THREADS = 'src/startup/mldr/elfcalls/threads.c'


def patched(path):
    try:
        return patched_text('darling', path)
    except Exception as error:  # the gitlink needs the prepared sources
        raise unittest.SkipTest(f'prepared Darling sources required: {error}')


FULL_TABLE = r'''
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/resource.h>
#include <unistd.h>
#include "socket_bitmap.h"

static int fail(const char* what) { fprintf(stderr, "%s\n", what); return 1; }

int main(void) {
	struct rlimit limit = { 64, 64 };
	if (setrlimit(RLIMIT_NOFILE, &limit) != 0) return fail("setrlimit");
	socket_bitmap_t bitmap = { .mutex = PTHREAD_MUTEX_INITIALIZER, .highest = 63 };

	int sock = open("/dev/null", O_RDONLY);
	if (sock < 0) return fail("open");
	while (dup(sock) >= 0) { }

	/* A really full table: every held slot is skipped down to the socket's own number, which is kept as it is. */
	int placed = socket_bitmap_place(&bitmap, sock);
	if (placed != sock) { fprintf(stderr, "full: placed=%d errno=%d\n", placed, errno); return 1; }
	/* Then the slots run out: the placement fails instead of looping forever or replacing a descriptor. */
	placed = socket_bitmap_place(&bitmap, sock);
	if (placed != -1) { fprintf(stderr, "exhausted: placed=%d errno=%d\n", placed, errno); return 1; }
	for (int fd = 0; fd < 64; ++fd) {
		if (fcntl(fd, F_GETFD) < 0) { fprintf(stderr, "descriptor %d was closed\n", fd); return 1; }
	}

	/* Freeing one number makes the next placement land there. */
	close(40);
	socket_bitmap_t fresh = { .mutex = PTHREAD_MUTEX_INITIALIZER, .highest = 63 };
	placed = socket_bitmap_place(&fresh, sock);
	if (placed != 40) { fprintf(stderr, "after close: placed=%d errno=%d\n", placed, errno); return 1; }

	puts("ok");
	return 0;
}
'''


@unittest.skipUnless(CC, 'no host C compiler')
class RpcSocketBitmapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sources = {name: patched(path) for name, path in
                   (('socket_bitmap.c', BITMAP_C), ('socket_bitmap.h', BITMAP_H), ('upstream_test.c', UPSTREAM_TEST))}
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.dir = Path(cls.tmp.name)
        for name, text in sources.items():
            (cls.dir / name).write_text(text)
        (cls.dir / 'full_table.c').write_text(FULL_TABLE)

    def build_and_run(self, main):
        binary = self.dir / Path(main).stem
        subprocess.run([CC, '-std=gnu11', '-g', '-Wall', '-I', str(self.dir), str(self.dir / main),
                        str(self.dir / 'socket_bitmap.c'), '-o', str(binary), '-lpthread'], check=True)
        return subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)

    def test_upstream_bitmap_test_passes_on_the_patched_sources(self):
        run = self.build_and_run('upstream_test.c')
        self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])
        self.assertIn('socket_bitmap: OK', run.stdout)

    def test_upstream_test_covers_the_216_collision(self):
        test = (self.dir / 'upstream_test.c').read_text()
        self.assertIn('test_place_below_held_slots()', test)
        self.assertIn('int expect[] = { 63, 62, 59, 58, 57 };', test)

    def test_full_table_fails_without_closing_a_descriptor(self):
        run = self.build_and_run('full_table.c')
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])


class RpcSocketAbortMessageTests(unittest.TestCase):
    def test_abort_message_reports_errno_and_limit(self):
        threads = patched(THREADS)
        self.assertIn('Failed to create socket: %s (errno %d, RLIMIT_NOFILE %llu)', threads)
        self.assertIn('#include <sys/resource.h>', threads)
        self.assertIn('getrlimit(RLIMIT_NOFILE, &limit);', threads)


if __name__ == '__main__':
    unittest.main()
