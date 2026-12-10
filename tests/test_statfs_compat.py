"""statfs/fstatfs/getfsstat compat normalization tests.

Under profile=compat, guest paths inside the prefix report macOS APFS/devfs
mount metadata (instead of Linux host filesystem types, block devices and host
mount points from /proc/self/mounts), while preserving real block/inode counts
and leaving /Volumes/SystemRoot and profile=host unchanged.
"""
from pathlib import Path
import shutil
import unittest

import test_runtime_compatibility as sources
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GUEST_MOUNT = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/stat/guest_mount.c'


def section(target):
    patch = patch_file('xnu').read_text()
    marker = f'diff --git a/{target} b/{target}\n'
    return patch.split(marker, 1)[1].split('\ndiff --git ', 1)[0]


def added(target):
    return '\n'.join(line[1:] for line in section(target).splitlines()
                     if line.startswith('+') and not line.startswith('+++'))


def compat_guest_mount_helper():
    text = added(GUEST_MOUNT)
    start = text.index('static void guest_mount_apply_compat(')
    end = text.index('\n}\n', start) + 3
    return text[start:end]


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class StatfsCompatTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c

    def test_guest_mount_hooks_apply_compat_before_subtype_in_both_paths(self):
        patch = section(GUEST_MOUNT)
        self.assertIn('+#include <darling/emulation/common/cpu_identity.h>', patch)
        self.assertIn('+static void guest_mount_apply_compat(struct bsd_statfs64* buf)', patch)
        self.assertIn('+\t\tguest_mount_apply_compat(buf);\n \t\tguest_mount_set_subtype(buf);', patch)
        self.assertIn('+\t\tguest_mount_apply_compat(entry);\n \t\tguest_mount_set_subtype(entry);', patch)

    def test_compat_guest_mount_normalizes_root_and_dev_and_preserves_counts(self):
        self.run_c(r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct bsd_statfs64 {
	unsigned int f_bsize;
	int f_iosize;
	long long f_blocks;
	long long f_bfree;
	long long f_bavail;
	long long f_files;
	long long f_ffree;
	unsigned long long f_fsid;
	unsigned int f_owner;
	unsigned int f_type;
	unsigned int f_flags;
	unsigned int f_fssubtype;
	char f_fstypename[16];
	char f_mntonname[1024];
	char f_mntfromname[1024];
	long long f_reserved4[4];
};

static int g_compat = 1;
static int darling_compat_profile_enabled(void) { return g_compat; }

static size_t test_strlcpy(char* dst, const char* src, size_t size)
{
	size_t len = strlen(src);
	if (size > 0) {
		size_t copy = len >= size ? size - 1 : len;
		memcpy(dst, src, copy);
		dst[copy] = '\0';
	}
	return len;
}
#define strlcpy test_strlcpy

''' + compat_guest_mount_helper() + r'''

static struct bsd_statfs64 sample_buf(const char* mnton)
{
	struct bsd_statfs64 buf;
	memset(&buf, 0, sizeof(buf));
	buf.f_bsize = 4096;
	buf.f_blocks = 123456789LL;
	buf.f_bfree = 54321000LL;
	buf.f_bavail = 50000000LL;
	buf.f_files = 999999LL;
	buf.f_ffree = 888888LL;
	strlcpy(buf.f_fstypename, "btrfs", sizeof(buf.f_fstypename));
	strlcpy(buf.f_mntonname, mnton, sizeof(buf.f_mntonname));
	strlcpy(buf.f_mntfromname, "/dev/sdb2", sizeof(buf.f_mntfromname));
	return buf;
}

int main(void)
{
	struct bsd_statfs64 buf;

	/* Guest root -> APFS on /dev/disk1s5s1, counts preserved. */
	buf = sample_buf("/");
	guest_mount_apply_compat(&buf);
	assert(strcmp(buf.f_fstypename, "apfs") == 0);
	assert(strcmp(buf.f_mntonname, "/") == 0);
	assert(strcmp(buf.f_mntfromname, "/dev/disk1s5s1") == 0);
	assert(buf.f_blocks == 123456789LL && buf.f_bavail == 50000000LL);
	assert(buf.f_files == 999999LL && buf.f_ffree == 888888LL);

	/* /dev -> devfs. */
	buf = sample_buf("/dev");
	guest_mount_apply_compat(&buf);
	assert(strcmp(buf.f_fstypename, "devfs") == 0);
	assert(strcmp(buf.f_mntfromname, "devfs") == 0);

	/* /Volumes/SystemRoot stays untouched. */
	buf = sample_buf("/Volumes/SystemRoot");
	guest_mount_apply_compat(&buf);
	assert(strcmp(buf.f_fstypename, "btrfs") == 0);
	assert(strcmp(buf.f_mntfromname, "/dev/sdb2") == 0);

	/* profile=host leaves root untouched. */
	g_compat = 0;
	buf = sample_buf("/");
	guest_mount_apply_compat(&buf);
	assert(strcmp(buf.f_fstypename, "btrfs") == 0);
	assert(strcmp(buf.f_mntfromname, "/dev/sdb2") == 0);
	return 0;
}
''')


if __name__ == '__main__':
    unittest.main()
