"""The guest account files as macOS lays them out for a local user.

Darling wrote passwd, master.passwd and group once, when it created a prefix:
the Linux uid/gid, "Darling User" as the full name and /bin/bash as the shell.
macOS gives the first account 501:20 and records the user's full name and zsh, and darling now rewrites the files
each time the container starts so existing prefixes follow. The group file
lists the groups macOS has, with the user in the ones Setup Assistant gives
the first account, and shellspawn gives each session those groups instead of
the Linux account's.
"""
from pathlib import Path
import re
import shutil
import tempfile
import unittest

import test_runtime_compatibility as compat

function = compat.function

DARLING_C = 'src/startup/darling.c'
SHELLSPAWN_C = 'src/shellspawn/shellspawn.c'

# `id -G` of the first account on macOS 15.5, without the groups that
# Sharing settings add (com.apple.access_*, sharepoint).
MACOS_USER_GROUPS = {20, 12, 61, 79, 80, 81, 98, 33, 100, 204, 250}


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class GuestAccountTests(unittest.TestCase):
    patched = compat.CompatibilityChecks.patched
    run_c = compat.CompatibilityChecks.run_c

    def source(self):
        return self.patched('darling', DARLING_C)

    def formatters(self):
        source = self.source()
        table = re.search(r'^static const struct\n\{.*?^\} macosGroups\[\] = \{.*?^\};\n',
                          source, re.M | re.S).group(0)
        return table + ''.join(function(source, name) for name in
                               ('accountRealName', 'formatPasswd', 'formatGroup'))

    def run_formatters(self, checks):
        self.run_c('''
#include <assert.h>
#include <pwd.h>
#include <stdbool.h>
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

    def group_file(self, gid):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'group'
            self.run_formatters(r'''
	struct passwd pw = account("pedro", "");
	int n = formatGroup(buf, sizeof(buf), &pw, %d);
	assert(n == (int) strlen(buf));
	FILE* f = fopen("%s", "w");
	fputs(buf, f);
	fclose(f);
''' % (gid, out))
            return [line.split(':') for line in out.read_text().splitlines()]

    def test_group_file_has_the_macos_groups_and_membership(self):
        groups = self.group_file(1000)
        by_gid = {int(gid): (name, members.split(',') if members else [])
                  for name, _, gid, members in groups}
        self.assertEqual(by_gid[20], ('staff', ['root', 'pedro']))
        self.assertEqual(by_gid[80], ('admin', ['root', 'pedro']))
        self.assertEqual(by_gid[0], ('wheel', ['root']))
        self.assertEqual(by_gid[-2], ('nobody', []))
        member_of = {gid for gid, (_, members) in by_gid.items() if 'pedro' in members}
        # The Linux primary gid keeps a group named after the user until the
        # account takes macOS's staff group.
        self.assertEqual(member_of, MACOS_USER_GROUPS | {1000})
        self.assertEqual(groups[-1], ['pedro', '*', '1000', 'pedro'])

    def test_a_macos_primary_gid_gets_no_extra_group(self):
        groups = self.group_file(20)
        self.assertNotIn('pedro', [name for name, *_ in groups])
        self.assertEqual(len(groups), len({gid for _, _, gid, _ in groups}))

    def test_session_takes_the_guest_groups_before_dropping_root(self):
        source = self.patched('darling', SHELLSPAWN_C)
        helper = function(source, 'setupSessionGroups')
        self.assertIn('getgrouplist(pw->pw_name, (int) gid, found, &count)', helper)
        self.assertIn('setgroups(unique, groups);', helper)
        case = source.split('case SHELLSPAWN_SETUIDGID:', 1)[1].split('case SHELLSPAWN_SETEXEC:', 1)[0]
        self.assertLess(case.index('setupSessionGroups(ids[0], ids[1]);'), case.index('setuid(ids[0]);'))

    def test_session_groups_are_deduplicated_and_capped(self):
        helper = function(self.patched('darling', SHELLSPAWN_C), 'setupSessionGroups')
        self.run_c(r'''
#include <assert.h>
#define NGROUPS_MAX 16 /* Darwin */
#include <stdbool.h>
#include <string.h>
#include <sys/types.h>
struct passwd { char* pw_name; };
static struct passwd pw = { .pw_name = "pedro" };
static int set_count = -1;
static gid_t set_groups[64];
static int list[40];
static int list_count;
static struct passwd* getpwuid(uid_t uid) { return uid == 501 ? &pw : 0; }
static int getgrouplist(const char* name, int base, int* groups, int* count) {
	int n = list_count < *count ? list_count : *count;
	memcpy(groups, list, n * sizeof(int));
	int full = list_count <= *count;
	*count = list_count;
	return full ? 0 : -1;
}
static int setgroups(int n, const gid_t* groups) {
	set_count = n;
	memcpy(set_groups, groups, n * sizeof(gid_t));
	return 0;
}
''' + helper + r'''
int main(void) {
	int a[] = { 20, 12, 20, 61, 80, 12 };
	memcpy(list, a, sizeof(a)); list_count = 6;
	setupSessionGroups(501, 20);
	assert(set_count == 4);
	assert(set_groups[0] == 20 && set_groups[1] == 12 && set_groups[2] == 61 && set_groups[3] == 80);
	for (int i = 0; i < 40; i++) list[i] = 100 + i;
	list_count = 40;
	setupSessionGroups(501, 20);
	assert(set_count == NGROUPS_MAX);
	set_count = -1;
	setupSessionGroups(1000, 20);
	assert(set_count == -1);
	return 0;
}
''')

    def test_sessions_run_as_uid_501_in_staff(self):
        source = self.source()
        self.assertIn('#define GUEST_UID 501', source)
        self.assertIn('#define GUEST_GID 20', source)
        ids = function(source, 'setupIDs')
        self.assertIn('int ids[2] = { GUEST_UID, GUEST_GID };', ids)
        self.assertNotIn('g_originalUid', ids)

        for name in ('writeAccountFiles', 'refreshAccountFiles'):
            writer = function(source, name)
            self.assertIn('formatGroup(content, sizeof(content), pw, GUEST_GID)', writer)
            self.assertIn('formatPasswd(content, sizeof(content), pw, GUEST_UID, GUEST_GID, files[i].kind)',
                          writer)
            # Files are still read from the Linux account and written as it.
            self.assertIn('getpwuid(g_originalUid)', writer)

    def test_linux_side_keeps_the_linux_ids(self):
        source = self.source()
        init = function(source, 'spawnInitProcess')
        self.assertIn('snprintf(uid_str, sizeof(uid_str), "%d", g_originalUid);', init)
        self.assertIn('snprintf(gid_str, sizeof(gid_str), "%d", g_originalGid);', init)
        self.assertIn('{ "darlingserver", prefix, uid_str, gid_str, pipefd_str,', init)

    def test_failed_refresh_blocks_start_until_retry(self):
        source = self.source()
        helpers = ''.join(function(source, name) for name in
                          ('keepServiceAccounts', 'writeFileIfChanged', 'refreshAccountFiles'))
        with tempfile.TemporaryDirectory() as folder:
            etc = Path(folder) / 'private/etc'
            etc.mkdir(parents=True)
            (etc / 'master.passwd').write_text('x' * 8192)
            (etc / 'group').write_text('_trustd:*:282:\n')
            self.run_c(r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pwd.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#define GUEST_LOGIN_SHELL "/bin/zsh"
#define GUEST_UID 501
#define GUEST_GID 20
static char *prefix = "''' + folder + r'''";
static uid_t g_originalUid;
static gid_t g_originalGid;
static void useInvokingIds(void) {}
static void restoreRootIds(void) {}
''' + self.formatters() + helpers + r'''
int main(void) {
	g_originalUid = getuid();
	g_originalGid = getgid();
	umask(022);
	pid_t child = fork();
	assert(child >= 0);
	if (!child) {
		refreshAccountFiles();
		_exit(0);
	}
	int status;
	assert(waitpid(child, &status, 0) == child);
	assert(WIFEXITED(status) && WEXITSTATUS(status) == EXIT_FAILURE);
	assert(unlink("''' + str(etc / 'master.passwd') + r'''") == 0);
	refreshAccountFiles();
	return 0;
}
''')
            for name in ('passwd', 'master.passwd', 'group'):
                # The guest's service accounts read them.
                self.assertEqual((etc / name).stat().st_mode & 0o777, 0o644)
            for name in ('passwd', 'master.passwd'):
                self.assertIn(':*:501:20:', (etc / name).read_text())
            self.assertIn('_trustd:*:282:\n', (etc / 'group').read_text())

    # #412: upstream Darling (ecc27af9 gitlink) writes the files in this layout only for a new prefix
    # (writeAccountFiles, createFile) and later only appends missing system accounts (ensureSystemAccounts).
    # The darling queue refreshes them at every container start (launcher-refresh-account-files) and gives
    # shellspawn sessions the guest groups (shellspawn-session-groups).
    def test_files_are_refreshed_when_the_container_starts(self):
        source = self.source()
        setup = function(source, 'setupPrefix')
        self.assertIn('writeAccountFiles();', setup)
        self.assertNotIn('Darling User', source)

        main = function(source, 'main')
        start = main.index('if (pidInit == 0)')
        self.assertLess(main.index('ensureSystemAccounts();'), start)
        self.assertLess(start, main.index('refreshAccountFiles();'))
        self.assertLess(main.index('refreshAccountFiles();'), main.index('spawnInitProcess();'))

    def test_writes_as_the_user_and_replace_files_atomically(self):
        source = self.source()
        writer = function(source, 'refreshAccountFiles')
        self.assertLess(writer.index('useInvokingIds();'), writer.index('writeFileIfChanged('))
        self.assertLess(writer.index('writeFileIfChanged('), writer.index('restoreRootIds();'))
        # A link to the host's database (an older prefix) is never changed.
        self.assertLess(writer.index('if (lstat(path, &st) == 0 && !S_ISREG(st.st_mode))'),
                        writer.index('writeFileIfChanged('))
        # A session must not run as an account the files do not have.
        self.assertEqual(writer.count('exit(EXIT_FAILURE);'), 2)

    def test_service_accounts_survive_the_rewrite(self):
        # The launcher adds trustd's account to all three files before Darling starts,
        # and trustd's launchd job runs as that user. Dropping the record at container
        # start left trustd unable to start: the League client then hung on its first
        # certificate check.
        tool = (compat.ROOT / 'tools/ensure-darling-service-accounts.py').read_text()
        added = dict(re.findall(r'"(passwd|master\.passwd|group)": "([^"]+)"', tool))
        self.assertEqual(set(added), {'passwd', 'master.passwd', 'group'})
        self.assertTrue(all(entry.startswith('_trustd:') for entry in added.values()))

        source = self.source()
        writer = function(source, 'refreshAccountFiles')
        self.assertLess(writer.index('keepServiceAccounts(content, sizeof(content), path)'),
                        writer.index('writeFileIfChanged(path, content)'))
        keep = function(source, 'keepServiceAccounts')
        with tempfile.TemporaryDirectory() as folder:
            files = {name: Path(folder) / name for name in added}
            # What a prefix holds after the launcher tool ran on the previous layout.
            files['passwd'].write_text('root:*:0:0:System Administrator:/var/root:/bin/sh\n'
                                       'pedro:*:1000:1000:Darling User:/Users/pedro:/bin/bash\n'
                                       + added['passwd'] + '\n')
            files['master.passwd'].write_text('# comment\n' + added['master.passwd'] + '\n'
                                              + added['master.passwd'] + '\n_cut:*:9')
            files['group'].write_text('wheel:*:0:root,pedro\npedro:*:1000:pedro\n_lpadmin:*:98:old\n'
                                      + added['group'] + '\n')
            self.run_c(r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
''' + keep + r'''
int main(void) {
	char content[256];

	strcpy(content, "root:*:0:0:System Administrator:/var/root:/bin/sh\n"
		"pedro:*:1000:1000:Pedro W:/Users/pedro:/bin/zsh\n");
	assert(keepServiceAccounts(content, sizeof(content), "''' + str(files['passwd']) + r'''") == 0);
	assert(strcmp(content, "root:*:0:0:System Administrator:/var/root:/bin/sh\n"
		"pedro:*:1000:1000:Pedro W:/Users/pedro:/bin/zsh\n"
		"''' + added['passwd'] + r'''\n") == 0);
	/* Already merged: a second start changes nothing, so the file is not rewritten. */
	char again[256];
	strcpy(again, "root:*:0:0:System Administrator:/var/root:/bin/sh\n"
		"pedro:*:1000:1000:Pedro W:/Users/pedro:/bin/zsh\n");
	FILE* f = fopen("''' + str(files['passwd']) + r'''", "w");
	fputs(content, f);
	fclose(f);
	assert(keepServiceAccounts(again, sizeof(again), "''' + str(files['passwd']) + r'''") == 0);
	assert(strcmp(again, content) == 0);

	/* Comments, a repeated record and a cut last line are not carried over. */
	strcpy(content, "root:*:0:0::0:0:System Administrator:/var/root:/bin/sh\n");
	assert(keepServiceAccounts(content, sizeof(content), "''' + str(files['master.passwd']) + r'''") == 0);
	assert(strcmp(content, "root:*:0:0::0:0:System Administrator:/var/root:/bin/sh\n"
		"''' + added['master.passwd'] + r'''\n") == 0);

	/* Records the new layout defines win; old-layout user groups are not resurrected. */
	strcpy(content, "wheel:*:0:root\n_lpadmin:*:98:pedro\n");
	assert(keepServiceAccounts(content, sizeof(content), "''' + str(files['group']) + r'''") == 0);
	assert(strcmp(content, "wheel:*:0:root\n_lpadmin:*:98:pedro\n''' + added['group'] + r'''\n") == 0);

	/* A new prefix has no file yet. */
	strcpy(content, "wheel:*:0:root\n");
	assert(keepServiceAccounts(content, sizeof(content), "''' + str(Path(folder) / 'missing') + r'''") == 0);
	assert(strcmp(content, "wheel:*:0:root\n") == 0);

	/* No room: report it and leave the file to the caller untouched. */
	char small[40];
	strcpy(small, "wheel:*:0:root\n");
	assert(keepServiceAccounts(small, sizeof(small), "''' + str(files['group']) + r'''") == -1);

	/* A file too large to read whole is not rewritten from the part that was read:
	 * the record after the first 8191 bytes would be lost. */
	f = fopen("''' + str(Path(folder) / 'large') + r'''", "w");
	for (int i = 0; i < 700; i++) fprintf(f, "_svc%03d:*:%d:\n", i, 300 + i);
	fputs("''' + added['group'] + r'''\n", f);
	fclose(f);
	/* Room for every record, so only the partial read can be what is refused. */
	static char roomy[32768];
	strcpy(roomy, "wheel:*:0:root\n");
	assert(keepServiceAccounts(roomy, sizeof(roomy), "''' + str(Path(folder) / 'large') + r'''") == -1);
	assert(strcmp(roomy, "wheel:*:0:root\n") == 0);
	return 0;
}
''')

    def test_unchanged_files_are_left_alone(self):
        replace = function(self.source(), 'writeFileIfChanged')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'group'
            self.run_c(r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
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
