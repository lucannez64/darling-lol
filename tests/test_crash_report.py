"""Crash/hang bundle: process table, log tails, redaction; never starts anything."""
import importlib.util
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/crash-report.py'
SPEC = importlib.util.spec_from_file_location('crash_report', SCRIPT)
crash_report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(crash_report)


def make_process(proc, pid, ppid, state, comm, argv):
    folder = Path(proc) / str(pid)
    folder.mkdir(parents=True)
    (folder / 'stat').write_text('%d (%s) %s %d 0 0 0\n' % (pid, comm, state, ppid))
    (folder / 'comm').write_text(comm + '\n')
    (folder / 'cmdline').write_bytes(b'\0'.join(part.encode() for part in argv) + b'\0')
    return folder


class ProcessSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.proc = Path(self.folder.name)
        make_process(self.proc, 100, 1, 'S', 'systemd', ['/usr/lib/systemd/systemd', '--user'])
        make_process(self.proc, 101, 100, 'S', 'mldr', ['/Volumes/mldr', 'RiotClientServices'])
        make_process(self.proc, 102, 101, 'Z', 'League of Legends', ['/game/League of Legends'])
        (self.proc / 'self').mkdir()
        (self.proc / 'uptime').write_text('1.0 2.0\n')

    def tearDown(self):
        self.folder.cleanup()

    def test_snapshot_parses_stat_with_spaces_in_comm(self):
        rows = crash_report.process_snapshot(self.proc)
        self.assertEqual([row['pid'] for row in rows], [100, 101, 102])
        game = rows[-1]
        self.assertEqual(game['comm'], 'League of Legends')
        self.assertEqual(game['ppid'], 101)
        self.assertEqual(game['state'], 'Z')
        self.assertIn('League of Legends', game['argv'])

    def test_relevant_selects_runtime_client_and_zombies(self):
        rows = crash_report.process_snapshot(self.proc)
        relevant = crash_report.relevant_processes(rows)
        self.assertEqual([row['pid'] for row in relevant], [101, 102])

    def test_format_defaults_to_the_runtime_and_client_tree(self):
        rows = crash_report.process_snapshot(self.proc)
        text = crash_report.format_processes(rows, crash_report.relevant_processes(rows))
        self.assertNotIn('# all processes owned by this user', text)
        self.assertIn('# runtime, client and zombie processes', text)
        self.assertIn('101\t100\tS\tmldr', text)
        self.assertNotIn('100\t1\tS\tsystemd', text)

    def test_thread_states_list_wait_channels_of_live_processes(self):
        task = self.proc / '101' / 'task'
        for tid, state, wchan, comm in ((101, 'S', 'futex_wait_queue', 'mldr'),
                                        (105, 'R', '0', 'CrRendererMain')):
            folder = task / str(tid)
            folder.mkdir(parents=True)
            (folder / 'stat').write_text('%d (%s) %s 100 0 0\n' % (tid, comm, state))
            (folder / 'wchan').write_text(wchan)
            (folder / 'comm').write_text(comm + '\n')
        rows = crash_report.process_snapshot(self.proc)
        text = crash_report.thread_states(crash_report.relevant_processes(rows), self.proc)
        self.assertIn('pid 101 mldr: 2 thread(s)', text)
        self.assertIn('101\tS\tfutex_wait_queue\tmldr', text)
        self.assertIn('105\tR\t-\tCrRendererMain', text)
        self.assertNotIn('pid 102', text)  # zombies have no threads to read

    def test_thread_states_explain_an_empty_session(self):
        text = crash_report.thread_states([], self.proc)
        self.assertIn('while the client is still stuck', text)

    def test_format_includes_everything_on_request(self):
        rows = crash_report.process_snapshot(self.proc)
        text = crash_report.format_processes(rows, crash_report.relevant_processes(rows),
                                             all_processes=True)
        self.assertIn('# all processes owned by this user', text)
        self.assertIn('100\t1\tS\tsystemd', text)


class HelperTests(unittest.TestCase):
    def test_scrub_replaces_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            text = '%s/secret joe on desktop-1' % home
            cleaned = crash_report.scrub(text, home=home, username='joe', hostname='desktop-1')
            self.assertEqual(cleaned, '~/secret <user> on <host>')
            self.assertEqual(crash_report.scrub('', home=home), '')

    def test_read_tail_keeps_last_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'dserver.log'
            log.write_text(''.join('line %d\n' % index for index in range(10)))
            text, error = crash_report.read_tail(log, limit=3)
            self.assertIsNone(error)
            self.assertEqual(text, 'line 7\nline 8\nline 9\n')

    def test_read_tail_reports_missing_file(self):
        text, error = crash_report.read_tail('/nonexistent/dserver.log')
        self.assertIsNone(text)
        self.assertIn('No such file', error)

    def test_mask_argv_hides_credentials(self):
        masked = crash_report.mask_argv([
            'RiotClientServices', '--token', 'abc123', '--password=hunter2',
            'https://user:secret@example.test/path', '--region=EUW',
            'AUTH=topsecret', '--bearer', 'xyz',
        ])
        self.assertNotIn('abc123', masked)
        self.assertNotIn('hunter2', masked)
        self.assertNotIn('secret', masked)
        self.assertNotIn('topsecret', masked)
        self.assertNotIn('xyz', masked)
        self.assertIn('--region=EUW', masked)

    def test_qualified_credential_flags_in_both_formats(self):
        for flag in ('--remoting-auth-token', '--riotclient-auth-token',
                     '--access_token', '--client-password', '--api-key', '--authToken',
                     '--machine-id', '--machineId', '--sessionId', '--remotingAuthToken'):
            for arguments in ([flag + '=synthetic-value'], [flag, 'synthetic-value']):
                with self.subTest(arguments=arguments):
                    masked = crash_report.mask_argv(['LeagueClientUx', *arguments, '--region=EUW'])
                    self.assertNotIn('synthetic-value', masked)
                    self.assertIn('--region=EUW', masked)

    def test_scrub_uses_whole_tokens(self):
        self.assertEqual(
            crash_report.scrub('al and alps at /mnt/al on al-host', home=Path('/mnt/al'),
                               username='al', hostname='not-present'),
            '<user> and alps at ~ on <user>-host')

    def test_window_listing_drops_titles(self):
        listing = crash_report.window_listing(json.dumps([
            {'address': '0x1', 'class': 'Riot Client', 'title': 'inbox - secret subject',
             'initialTitle': 'old secret', 'size': [100, 100]},
        ]))
        self.assertIn('Riot Client', listing)
        self.assertNotIn('secret', listing)

    def test_label_is_restricted(self):
        with self.assertRaises(ValueError):
            crash_report.bundle_name('../../escape')
        with self.assertRaises(ValueError):
            crash_report.bundle_name('hang report')
        self.assertTrue(crash_report.bundle_name('hang-2').endswith('-hang-2.tar.gz'))

    def test_default_launch_log_prefers_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            log = workspace / 'build/desktop-launch.log'
            log.parent.mkdir()
            log.write_text('launcher output\n')
            self.assertEqual(crash_report.default_launch_log({'DARLING_WORKSPACE': folder}), log)

    def test_default_launch_log_takes_newest_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            menu = workspace / 'build/desktop-launch.log'
            terminal = workspace / 'build/lol-launch.log'
            menu.parent.mkdir()
            menu.write_text('menu launch\n')
            terminal.write_text('terminal launch\n')
            os.utime(menu, (1000, 1000))
            os.utime(terminal, (2000, 2000))
            env = {'DARLING_WORKSPACE': folder}
            self.assertEqual(crash_report.default_launch_log(env), terminal)
            os.utime(menu, (3000, 3000))
            self.assertEqual(crash_report.default_launch_log(env), menu)

    def test_human_size(self):
        self.assertEqual(crash_report.human_size(512), '512 B')
        self.assertEqual(crash_report.human_size(2048), '2 KiB')
        self.assertEqual(crash_report.human_size(3 * 1024 ** 2), '3 MiB')

    def test_bundle_name_has_label(self):
        name = crash_report.bundle_name('hang')
        self.assertTrue(name.startswith('lol-report-'))
        self.assertTrue(name.endswith('-hang.tar.gz'))


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.prefix = self.root / 'prefix'
        self.proc = self.root / 'proc'
        self.out = self.root / 'reports'
        self.proc.mkdir()
        make_process(self.proc, 200, 1, 'S', 'darlingserver', ['/usr/libexec/darlingserver'])
        make_process(self.proc, 201, 200, 'Z', 'mldr', ['/mldr'])
        log = self.prefix / 'private/var/log/dserver.log'
        log.parent.mkdir(parents=True)
        log.write_text(str(Path.home()) + '/.darling running\nsecret marker\n')
        self.launch = self.root / 'launch.log'
        self.launch.write_text('launcher line\n')
        self.env = {'USER': 'joe', 'HOME': str(Path.home()), 'SECRET_TOKEN': 'do-not-publish'}
        self.host_tmp = self.root / 'host-tmp'
        self.host_tmp.mkdir()
        # The default launch log falls back to this checkout's build/; never read the real one.
        checkout = patch.object(crash_report, 'CHECKOUT', self.root / 'checkout')
        checkout.start()
        self.addCleanup(checkout.stop)

    def tearDown(self):
        self.folder.cleanup()

    def build(self, **overrides):
        options = dict(prefix=self.prefix, out_dir=self.out, launch_log=self.launch,
                       proc_root=self.proc, which=lambda name: None, env=self.env,
                       host_tmp=self.host_tmp)
        options.update(overrides)
        return crash_report.build(**options)

    def test_bundle_contains_expected_files_and_summary(self):
        archive, manifest = self.build()
        self.assertTrue(archive.is_file())
        self.assertEqual(manifest['processes'], {'total': 2, 'relevant': 2, 'zombies': 1,
                                                  'included': 'runtime-client-zombies'})
        self.assertEqual(manifest['redacted'], True)
        self.assertEqual(manifest['prefix'], '<prefix>')
        with tarfile.open(archive) as tar:
            names = set(tar.getnames())
            self.assertIn('lol-report/README.txt', names)
            self.assertIn('lol-report/report.json', names)
            self.assertIn('lol-report/processes.txt', names)
            self.assertIn('lol-report/threads.txt', names)
            self.assertIn('lol-report/logs/dserver.log.tail', names)
            self.assertIn('lol-report/logs/kernel.txt', names)
            self.assertIn('lol-report/coredumps.txt', names)
            report = json.loads(tar.extractfile('lol-report/report.json').read())
            self.assertEqual(report['doctor']['checks'][0]['id'], 'kernel')

    def test_bundle_redacts_home_and_secrets(self):
        archive, _ = self.build()
        with tarfile.open(archive) as tar:
            combined = ''
            for member in tar.getmembers():
                if member.isfile():
                    combined += tar.extractfile(member).read().decode()
        self.assertNotIn(str(Path.home()), combined)
        self.assertNotIn('do-not-publish', combined)
        self.assertIn('~/.darling running', combined)

    def test_bundle_omits_riot_command_line_tokens(self):
        make_process(self.proc, 202, 200, 'S', 'LeagueClientUx',
                     ['LeagueClientUx', '--remoting-auth-token=synthetic-remote',
                      '--riotclient-auth-token', 'synthetic-riot'])
        archive, _ = self.build()
        with tarfile.open(archive) as tar:
            text = tar.extractfile('lol-report/processes.txt').read().decode()
        self.assertIn('LeagueClientUx', text)
        self.assertNotIn('synthetic-remote', text)
        self.assertNotIn('synthetic-riot', text)

    def test_workspace_paths_are_redacted(self):
        archive, _ = self.build(launch_log=None,
                                env=dict(self.env, DARLING_WORKSPACE=str(self.root / 'work')))
        with tarfile.open(archive) as tar:
            text = tar.extractfile('lol-report/logs/launch.log.tail').read().decode()
        self.assertNotIn(str(self.root), text)
        self.assertIn('<workspace>', text)

    def test_archive_is_private_and_has_no_owner_metadata(self):
        archive, _ = self.build()
        self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                self.assertEqual((member.uid, member.gid, member.uname, member.gname), (0, 0, '', ''))

    def test_all_processes_is_opt_in(self):
        archive, manifest = self.build(all_processes=True)
        self.assertEqual(manifest['processes']['included'], 'all')
        with tarfile.open(archive) as tar:
            text = tar.extractfile('lol-report/processes.txt').read().decode()
        self.assertIn('# all processes owned by this user', text)

    def test_no_redact_keeps_paths(self):
        archive, manifest = self.build(redact=False)
        self.assertEqual(manifest['redacted'], False)
        self.assertEqual(manifest['prefix'], str(self.prefix))
        with tarfile.open(archive) as tar:
            text = tar.extractfile('lol-report/logs/dserver.log.tail').read().decode()
        self.assertIn(str(Path.home()), text)

    def add_client_logs(self):
        riot = self.prefix / 'Users/joe/Library/Logs/Riot Games/Riot Client'
        riot.mkdir(parents=True)
        (riot / 'Riot Client.log').write_text(
            'GET https://auth.test/userinfo Authorization: Bearer abcdefghijkl123456\n'
            'session {"access_token": "synthetic-access", "puuid": "synthetic-puuid"}\n'
            'id_token=eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ4eHh4eHgifQ.c2lnbmF0dXJl\n'
            'mail joe.reporter@example.test region=EUW\n')
        old = riot / 'old.log'
        old.write_text('old\n')
        newer = riot / 'newer.log'
        newer.write_text('newer\n')
        os.utime(old, (1, 1))
        lol = self.prefix / crash_report.LEAGUE_LOGS
        (lol / 'LeagueClient Logs').mkdir(parents=True)
        (lol / 'LeagueClient Logs/2026-11-15T23-39-46_731_LeagueClient.log').write_text('client line\n')
        (lol / 'GameLogs/2026-11-15T23-40-00').mkdir(parents=True)
        (lol / 'GameLogs/2026-11-15T23-40-00/2026-11-15T23-40-00_r3dlog.txt').write_text(
            'Failed to compile shader\n')
        guest_tmp = self.prefix / 'private/tmp'
        guest_tmp.mkdir(parents=True)
        (guest_tmp / 'metal-device.log').write_text('selected name: NVIDIA\n')
        (self.host_tmp / 'rclol-game-decisions.log').write_text('local_semaphores=1\n')

    def read_bundle(self, archive):
        with tarfile.open(archive) as tar:
            return {member.name: tar.extractfile(member).read().decode()
                    for member in tar.getmembers() if member.isfile()}

    def test_client_logs_are_collected(self):
        self.add_client_logs()
        archive, manifest = self.build()
        files = self.read_bundle(archive)
        self.assertIn('lol-report/logs/riot-client/Riot Client.log.tail', files)
        self.assertIn('lol-report/logs/riot-client/newer.log.tail', files)
        self.assertNotIn('lol-report/logs/riot-client/old.log.tail', files)
        self.assertIn('client line', files[
            'lol-report/logs/league-client/2026-11-15T23-39-46_731_LeagueClient.log.tail'])
        self.assertIn('Failed to compile shader', files[
            'lol-report/logs/game/2026-11-15T23-40-00_r3dlog.txt.tail'])
        self.assertIn('NVIDIA', files['lol-report/logs/guest-tmp/metal-device.log.tail'])
        self.assertIn('local_semaphores=1', files['lol-report/logs/host-tmp/rclol-game-decisions.log.tail'])
        self.assertEqual(manifest['client_logs'], 'included')
        self.assertEqual(manifest['client_logs_missing'],
                         [crash_report.LEAGUE_LOGS + '/LeagueClient Logs/*_LeagueClientUx.log'])

    def test_launcher_and_client_logs_mask_identifiers_even_without_path_redaction(self):
        self.add_client_logs()
        lines = (
            "args { machineId: 'synthetic-machine', remotingAuthToken: 'synthetic-auth' }\n"
            'voice remotingAuthToken: "synthetic-voice" sessionId: synthetic-session\n'
            '--session-id=synthetic-flag --machine-id synthetic-split --region=EUW\n'
            + json.dumps({'args': json.dumps({'machineId': 'synthetic-id',
                                               'sessionId': 'synthetic-nested'})}) + '\n'
            'Network service crashed or was terminated\n')
        self.launch.write_text(lines)
        client = self.prefix / 'Users/joe/Library/Logs/Riot Games/Riot Client/Riot Client.log'
        client.write_text(lines)
        for redact in (True, False):
            with self.subTest(redact=redact):
                archive, _ = self.build(redact=redact)
                files = self.read_bundle(archive)
                for name in ('launch.log.tail', 'riot-client/Riot Client.log.tail'):
                    text = files['lol-report/logs/' + name]
                    self.assertNotIn('synthetic-', text)
                    self.assertIn('--region=EUW', text)
                    self.assertIn('Network service crashed or was terminated', text)

    def test_client_log_secrets_are_masked_even_without_redaction(self):
        self.add_client_logs()
        archive, _ = self.build(redact=False)
        text = self.read_bundle(archive)['lol-report/logs/riot-client/Riot Client.log.tail']
        for secret in ('abcdefghijkl123456', 'synthetic-access', 'synthetic-puuid',
                       'eyJhbGciOiJSUzI1NiJ9', 'joe.reporter@example.test'):
            self.assertNotIn(secret, text)
        self.assertIn('region=EUW', text)
        self.assertIn('https://auth.test/userinfo', text)

    def test_escaped_json_account_fields_are_masked(self):
        # Riot logs embed JSON payloads as strings, so keys arrive escaped (#449).
        line = ('Got message {\\"puuid\\":\\"synthetic-puuid-1\\",\\"accountId\\":987654321,'
                '\\"summonerId\\":\\"synthetic-sid\\",\\"gameName\\":\\"Synthetic Name\\",'
                '\\"tagLine\\":\\"SYN1\\",\\"queueId\\":480} '
                'GET /lol-summoner/v2/summoners/by-puuid/synthetic-puuid-2 '
                'double {\\\\\\"riotId\\\\\\":\\\\\\"Synthetic#TAG\\\\\\"}')
        masked = crash_report.mask_log_secrets(line)
        for secret in ('synthetic-puuid-1', '987654321', 'synthetic-sid', 'Synthetic Name',
                       'SYN1', 'synthetic-puuid-2', 'Synthetic#TAG'):
            self.assertNotIn(secret, masked)
        self.assertIn('\\"puuid\\":\\"<redacted>\\"', masked)
        self.assertIn('\\"queueId\\":480', masked)
        self.assertIn('/by-puuid/<redacted>', masked)
        # A bare number takes the key's escape depth, so the outer string stays valid.
        self.assertIn('\\"accountId\\":\\"<redacted>\\"', masked)

    def test_masked_json_stays_valid_at_every_escape_depth(self):
        # Escaped quotes inside a value, and a value that ends in a backslash.
        for name in ('Alpha "SecretSuffix"', 'Alpha SecretSuffix\\', 'A\\"SecretSuffix\\\\'):
            inner = {'displayName': name, 'accountId': 987654321, 'queueId': 480}
            once = json.dumps(inner)
            twice = json.dumps({'payload': once})
            for text in (once, twice, json.dumps({'payload': twice})):
                with self.subTest(name=name, text=text):
                    masked = crash_report.mask_log_secrets(text)
                    self.assertNotIn('SecretSuffix', masked)
                    self.assertNotIn('987654321', masked)
                    decoded = json.loads(masked)
                    while isinstance(decoded, dict) and 'payload' in decoded:
                        decoded = json.loads(decoded['payload'])
                    self.assertEqual(decoded['displayName'], '<redacted>')
                    self.assertEqual(decoded['queueId'], 480)

    def test_unterminated_value_is_masked_to_the_end_of_the_line(self):
        masked = crash_report.mask_log_secrets('puuid="abc SecretTail\nnext line')
        self.assertNotIn('SecretTail', masked)
        self.assertIn('\nnext line', masked)

    def test_bare_values_are_masked_through_backslashes(self):
        for line in ('password=abc\\def', 'password=\\secret'):
            masked = crash_report.mask_log_secrets(line)
            self.assertNotIn('def', masked)
            self.assertNotIn('secret', masked.split('=', 1)[1])

    def test_client_logs_can_be_left_out(self):
        self.add_client_logs()
        archive, manifest = self.build(include_client_logs=False)
        self.assertFalse(any('/riot-client/' in name or '-tmp/' in name
                             for name in self.read_bundle(archive)))
        self.assertIn('omitted', manifest['client_logs'])

    def test_missing_client_logs_are_listed(self):
        _, manifest = self.build()
        self.assertEqual(len(manifest['client_logs_missing']), len(crash_report.CLIENT_LOG_SOURCES))

    def test_missing_logs_are_explained(self):
        archive, manifest = self.build(launch_log=None)
        self.assertIn('logs/launch.log.tail', manifest['files'])
        self.assertEqual(manifest['processes']['included'], 'runtime-client-zombies')
        with tarfile.open(archive) as tar:
            text = tar.extractfile('lol-report/logs/launch.log.tail').read().decode()
        self.assertIn('desktop-launch.log', text)
        self.assertIn('No such file', text)


if __name__ == '__main__':
    unittest.main()
