"""The guest account files as macOS lays them out for a local user.

Darling wrote passwd, master.passwd and group once, when it created a prefix:
the Linux uid/gid, "Darling User" as the full name and /bin/bash as the shell.
macOS records the user's full name and zsh, and darling now rewrites the files
each time the container starts so existing prefixes follow.
"""
from pathlib import Path
import shutil
import tempfile
import unittest

import test_runtime_compatibility as compat

function = compat.function

DARLING_C = 'src/startup/darling.c'


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class GuestAccountTests(unittest.TestCase):
    patched = compat.CompatibilityChecks.patched
    run_c = compat.CompatibilityChecks.run_c

    def source(self):
        return self.patched('darling', DARLING_C)

    def formatters(self):
        source = self.source()
        return ''.join(function(source, name) for name in
                       ('accountRealName', 'formatPasswd', 'formatGroup'))

    def run_formatters(self, checks):
        self.run_c('''
#include <assert.h>
#include <pwd.h>
#include <stdio.h>
#include <string.h>
#define GUEST_LOGIN_SHELL "/bin/zsh"
''' + self.formatters() + '''
static struct passwd account(char* name, char* gecos) {
	struct passwd pw;
	memset(&pw, 0, sizeof(pw));
	pw.pw_name = name;
	pw.pw_gecos = gecos;
	return pw;
}
int main(void) {
	char buf[4096];
''' + checks + '''
	return 0;
}
''')

    def test_shell_is_zsh(self):
        self.assertIn('#define GUEST_LOGIN_SHELL "/bin/zsh"', self.source())

    def test_passwd_records_full_name_and_zsh(self):
        self.run_formatters(r'''
	struct passwd pw = account("pedro", "Pedro W,,,");
	formatPasswd(buf, sizeof(buf), &pw, 1000, 1000, 0);
	assert(strcmp(buf,
		"root:*:0:0:System Administrator:/var/root:/bin/sh\n"
		"pedro:*:1000:1000:Pedro W:/Users/pedro:/bin/zsh\n") == 0);
	formatPasswd(buf, sizeof(buf), &pw, 1000, 1000, 1);
	assert(strcmp(buf,
		"root:*:0:0::0:0:System Administrator:/var/root:/bin/sh\n"
		"pedro:*:1000:1000::0:0:Pedro W:/Users/pedro:/bin/zsh\n") == 0);
''')

    def test_full_name_falls_back_to_login_and_stays_one_field(self):
        self.run_formatters(r'''
	char name[64];
	struct passwd pw = account("lol", ",,,");
	accountRealName(&pw, name, sizeof(name));
	assert(strcmp(name, "lol") == 0);
	pw = account("lol", NULL);
	accountRealName(&pw, name, sizeof(name));
	assert(strcmp(name, "lol") == 0);
	pw = account("lol", "a:b\nc");
	accountRealName(&pw, name, sizeof(name));
	assert(strcmp(name, "a b c") == 0);
	pw = account("lol", "0123456789");
	accountRealName(&pw, name, 5);
	assert(strcmp(name, "0123") == 0);
''')

    def test_files_are_refreshed_when_the_container_starts(self):
        source = self.source()
        setup = function(source, 'setupPrefix')
        self.assertIn('writeAccountFiles();', setup)
        self.assertNotIn('Darling User', source)

        main = function(source, 'main')
        start = main.index('if (pidInit == 0)')
        self.assertLess(start, main.index('writeAccountFiles();'))
        self.assertLess(main.index('writeAccountFiles();'), main.index('spawnInitProcess();'))

    def test_writes_as_the_user_and_replace_files_atomically(self):
        source = self.source()
        writer = function(source, 'writeAccountFiles')
        self.assertLess(writer.index('seteuid(g_originalUid);'), writer.index('writeFileIfChanged('))
        self.assertIn('seteuid(euid);', writer)
        # A missing Linux account must not stop the container from starting.
        self.assertNotIn('exit(', writer)

    def test_unchanged_files_are_left_alone(self):
        replace = function(self.source(), 'writeFileIfChanged')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'group'
            self.run_c(r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
''' + replace + r'''
int main(void) {
	const char* path = "''' + str(path) + r'''";
	struct stat first, second;
	assert(writeFileIfChanged(path, "wheel:*:0:root\n") == 0);
	assert(stat(path, &first) == 0);
	assert(writeFileIfChanged(path, "wheel:*:0:root\n") == 0);
	assert(stat(path, &second) == 0);
	assert(first.st_ino == second.st_ino);
	assert(writeFileIfChanged(path, "staff:*:20:root\n") == 0);
	assert(stat(path, &second) == 0);
	assert(first.st_ino != second.st_ino);
	return 0;
}
''')
            self.assertEqual(path.read_text(), 'staff:*:20:root\n')
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ['group'])


if __name__ == '__main__':
    unittest.main()
