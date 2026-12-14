#!/usr/bin/env python3
"""Bundle the diagnostics needed to explain a Darling/League crash or hang.

The bundle never starts or stops anything. It collects the host report from
`doctor.py`, the Riot/Darling process table, the tail of the runtime and
launcher logs, recent kernel messages and the last core dumps, and writes one
gzipped tarball that can be attached to an issue.

Home directory, user name and host name are replaced by placeholders by
default. Environment variables are not collected, and credentials in command
lines are masked.

Usage:
    python3 tools/crash-report.py
    python3 tools/crash-report.py --out ~/reports --prefix ~/.darling
    python3 tools/crash-report.py --no-redact --json
"""
import argparse
from collections import deque
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CHECKOUT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import doctor  # noqa: E402  (same directory as this script)

LOG_TAIL_LINES = 4000
KERNEL_PATTERN = re.compile(
    r'i915|amdgpu|radeon|\bxe\b|drm|vulkan|GPU HANG|out of memory|oom-kill|segfault|traps:', re.I)
PROCESS_NAMES = (
    'darlingserver', 'mldr', 'launchd', 'RiotClientServices', 'LeagueClientUx',
    'LeagueClient', 'League of Legends', 'CrBrowserMain', 'CrGpuMain', 'CrRendererMain',
    'CrUtilityMain', 'wine', 'gamescope', 'Xwayland',
)
# Credential names may be qualified, e.g. --riotclient-auth-token.
SENSITIVE = re.compile(
    r'(?i)(?:^|[-_])(?:pass(?:word|wd)?|token|secret|api[-_]?key|'
    r'auth(?:orization)?|credential|cookie|session|bearer|machine[-_]?id|remotingAuthToken)')
URL_USERINFO = re.compile(r'(://[^/:@\s]+:)[^/@\s]+@')

# Client and diagnostic logs that reporters were asked for one at a time.
# Each entry: bundle folder, directory below the prefix (may hold one glob
# component), file pattern searched recursively, newest files to keep.
LEAGUE_LOGS = 'Applications/League of Legends.app/Contents/LoL/Logs'
CLIENT_LOG_SOURCES = (
    ('riot-client', 'Users/*/Library/Logs/Riot Games/Riot Client', '*.log', 2),
    ('league-client', LEAGUE_LOGS + '/LeagueClient Logs', '*_LeagueClient.log', 1),
    ('league-client', LEAGUE_LOGS + '/LeagueClient Logs', '*_LeagueClientUx.log', 1),
    ('game', LEAGUE_LOGS + '/GameLogs', '*r3dlog*', 1),
)
# Guest /tmp is the prefix's private/tmp; Darling empties it on start, so these
# describe the current or last session.
GUEST_TMP_LOGS = ('metal-device.log', 'metal-errors.log', 'metal-trace.log', 'metal-validation.log',
                  'lolsig.log', 'rclol-input-trace.log', 'rclol-game-decisions.log')
HOST_TMP_LOGS = ('lolsig.log', 'rclol-game-decisions.log', 'rclol-cpuid-trace.log')
CLIENT_LOG_TAIL_LINES = 3000
# Riot logs carry session tokens, account ids and e-mail addresses. These are
# masked even with --no-redact, which only keeps paths and names.
LOG_SECRETS = (
    (re.compile(r'eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*'), '<jwt>'),
    (re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}'), r'\1 <redacted>'),
    (re.compile(r'(?i)(\bpuuid/)[A-Za-z0-9_-]{8,}'), r'\1<redacted>'),
    (re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'), '<email>'),
    (re.compile(r'(://[^/:@\s]+:)[^/@\s]+@'), r'\1<redacted>@'),
)


def read_tail(path, limit=LOG_TAIL_LINES):
    """Mask every log tail before optional path and host redaction."""
    try:
        with open(path, 'r', errors='replace') as handle:
            lines = deque(handle, maxlen=limit)
    except OSError as error:
        return None, str(error)
    return mask_log_secrets(''.join(lines)), None


def mask_argv(arguments):
    """Replace credentials in a command line, without hiding the command itself."""
    masked = []
    hide_next = False
    for argument in arguments:
        if hide_next:
            masked.append('<redacted>')
            hide_next = False
            continue
        name, separator, _value = argument.partition('=')
        if SENSITIVE.search(name):
            if separator:
                masked.append(name + '=<redacted>')
                continue
            masked.append(argument)
            hide_next = True
            continue
        masked.append(URL_USERINFO.sub(r'\1<redacted>@', argument))
    return ' '.join(masked)


def command_arguments(proc):
    try:
        raw = (proc / 'cmdline').read_bytes()
    except OSError:
        return []
    return [part.decode(errors='replace') for part in raw.split(b'\0') if part]


def process_snapshot(proc_root=Path('/proc')):
    """`ps`-like table for this user plus every zombie, without calling ps."""
    rows = []
    uid = os.getuid()
    for entry in Path(proc_root).iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / 'stat').read_text()
            # Field 22 onwards follows the last ')' because comm may contain spaces.
            rest = stat.rsplit(')', 1)[1].split()
            state = rest[0]
            ppid = int(rest[1])
            owner = entry.stat().st_uid
            if owner != uid and state != 'Z':
                continue
            comm = (entry / 'comm').read_text().strip()
            argv = mask_argv(command_arguments(entry)).strip()
        except (OSError, ValueError, IndexError):
            continue
        rows.append({
            'pid': int(entry.name),
            'ppid': ppid,
            'state': state,
            'comm': comm,
            'argv': argv[:300],
        })
    return sorted(rows, key=lambda row: (row['pid']))


def relevant_processes(rows):
    """Processes worth reading first: the runtime, the client and leftovers."""
    selected = []
    for row in rows:
        if row['state'] == 'Z':
            selected.append(row)
        elif any(name in row['comm'] or name in row['argv'] for name in PROCESS_NAMES):
            selected.append(row)
    return selected


def format_processes(rows, relevant, all_processes=False):
    lines = []
    if all_processes:
        lines.append('# all processes owned by this user, plus zombies')
        lines.append('pid\tppid\tstate\tcomm\targv')
        for row in rows:
            lines.append('%s\t%s\t%s\t%s\t%s' % (row['pid'], row['ppid'], row['state'], row['comm'], row['argv']))
        lines.append('')
    lines.append('# runtime, client and zombie processes')
    lines.append('pid\tppid\tstate\tcomm\targv')
    for row in relevant:
        lines.append('%s\t%s\t%s\t%s\t%s' % (row['pid'], row['ppid'], row['state'], row['comm'], row['argv']))
    return '\n'.join(lines) + '\n'


THREADS_PER_PROCESS = 128


def read_proc_text(path):
    try:
        return path.read_text(errors='replace').strip()
    except OSError:
        return None


def thread_states(relevant, proc_root=Path('/proc')):
    """Per-thread state and kernel wait channel of the runtime and client processes.

    Read only from /proc: no ptrace, no debugger and no signal, so a hung client
    is left exactly as it is. A thread that stays in the same wait channel across
    two reports taken a few seconds apart is where a hang sits.
    """
    live = [row for row in relevant if row['state'] != 'Z']
    lines = ['# thread states of the runtime and client processes (read from /proc)']
    if not live:
        lines.append('# no runtime or client process was running; for a hang, create the')
        lines.append('# report while the client is still stuck, before closing it')
        return '\n'.join(lines) + '\n'
    lines.append('# a hang shows as threads that keep the same wait channel across two reports')
    for row in live:
        tasks = Path(proc_root) / str(row['pid']) / 'task'
        try:
            tids = sorted(int(entry.name) for entry in tasks.iterdir() if entry.name.isdigit())
        except OSError as error:
            lines.append('pid %d %s: threads unavailable (%s)' % (row['pid'], row['comm'], error.strerror))
            continue
        lines.append('pid %d %s: %d thread(s)' % (row['pid'], row['comm'], len(tids)))
        lines.append('  tid\tstate\twchan\tcomm')
        for tid in tids[:THREADS_PER_PROCESS]:
            task = tasks / str(tid)
            stat = read_proc_text(task / 'stat')
            try:
                state = stat.rsplit(')', 1)[1].split()[0] if stat else '?'
            except IndexError:
                state = '?'
            wchan = read_proc_text(task / 'wchan')
            comm = read_proc_text(task / 'comm')
            lines.append('  %d\t%s\t%s\t%s' % (tid, state, wchan if wchan not in (None, '', '0') else '-',
                                                comm if comm is not None else '?'))
        if len(tids) > THREADS_PER_PROCESS:
            lines.append('  ... %d more thread(s)' % (len(tids) - THREADS_PER_PROCESS))
    return '\n'.join(lines) + '\n'


def run_command(command, timeout=10):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return None, str(error)
    if result.returncode != 0:
        return (result.stdout or ''), (result.stderr or 'exit %d' % result.returncode).strip()
    return result.stdout, None


def kernel_messages(which):
    if not which('dmesg'):
        return '# dmesg is not installed; kernel messages are unavailable\n'
    output, error = run_command(['dmesg', '--ctime'])
    if error and not output:
        return '# dmesg is not readable: %s\n' % error
    lines = [line for line in output.splitlines() if KERNEL_PATTERN.search(line)]
    return '\n'.join(lines[-300:]) + '\n' if lines else '# no graphics-related kernel messages\n'


def coredumps(which):
    if not which('coredumpctl'):
        return '# coredumpctl is not installed\n'
    output, error = run_command(['coredumpctl', '--no-pager', 'list', '-n', '10'])
    if error and not output:
        return '# coredumpctl failed: %s\n' % error
    return output or '# no core dumps\n'


CLIENT_FIELDS = ('address', 'mapped', 'hidden', 'at', 'size', 'workspace',
                 'floating', 'fullscreen', 'class', 'initialClass', 'pinned',
                 'grouped', 'swallowing', 'monitor')


def window_listing(output):
    """Keep geometry and class from hyprctl; drop titles, which are private."""
    try:
        clients = json.loads(output)
    except ValueError:
        return '# hyprctl clients output could not be parsed\n'
    if not isinstance(clients, list):
        return '# unexpected hyprctl clients output\n'
    visible = [
        {key: client[key] for key in CLIENT_FIELDS if key in client}
        for client in clients if isinstance(client, dict)
    ]
    return json.dumps(visible, indent=2) + '\n'


def display_state(which, env):
    if env.get('WAYLAND_DISPLAY') and which('hyprctl'):
        output, error = run_command(['hyprctl', 'monitors', '-j'])
        clients, client_error = run_command(['hyprctl', 'clients', '-j'])
        listing = window_listing(clients) if clients else '# unavailable: %s\n' % client_error
        return '# hyprctl monitors\n%s\n# hyprctl clients (titles omitted)\n%s' % (
            output or error, listing)
    if which('xrandr') and env.get('DISPLAY'):
        output, error = run_command(['xrandr', '--query'])
        if output:
            return output
    return '# no display tool available; DISPLAY=%r WAYLAND_DISPLAY=%r\n' % (
        env.get('DISPLAY'), env.get('WAYLAND_DISPLAY'))


def replace_token(text, value, placeholder):
    """Replace a whole word, so a short user name cannot hit unrelated text."""
    return re.sub(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])' % re.escape(value),
                  placeholder, text)


def scrub(text, home=None, username=None, hostname=None):
    if not text:
        return text
    text = text.replace(str(home or Path.home()), '~')
    username = username or os.environ.get('USER') or ''
    if username:
        text = replace_token(text, username, '<user>')
    hostname = hostname or socket.gethostname()
    if hostname:
        text = replace_token(text, hostname, '<host>')
    return text


LABEL = re.compile(r'^[A-Za-z0-9._-]{1,64}$')


# A credential or account key, then its separator. Keys may sit inside JSON
# that was itself logged as a string, so a quote can carry escape backslashes
# (\"puuid\":\"...\"); the value that follows is found by quoted_value_end.
SECRET_KEY = re.compile(
    r'(?i)(?:(?P<kesc>\\*)["\'])?\b(?:[a-z_-]*token|password|passwd|secret|api[_-]?key|'
    r'authorization|cookie|ssid|clid|csid|tdid|sub|puuid|account_?id|summoner_?id|'
    r'summoner_?name|game_?name|tag_?line|riot_?id|display_?name|internal_?name|pvpnet_?id|'
    r'email|username|(?:machine|session)[_-]?id)\b(?:\\*["\'])?\s*[:=]\s*'
    r'|--(?:(?:machine|session)[_-]?id|remoting[-_]?auth[-_]?token)[ \t]+')
OPEN_QUOTE = re.compile(r'(\\*)"')
BARE_VALUE = re.compile(r'[^\s,;&}\]]+')
SINGLE_QUOTED = re.compile(r"'[^'\n]*'")


def quoted_value_end(text, start, opening):
    """Index just past the quote that closes a value opened with `opening` backslashes.

    A string escaped k times opens with m = 2**k - 1 backslashes before its
    quote. Inside it, a run of n backslashes before a quote closes the value
    when (n - m) is a multiple of 2(m + 1): the run is then m plus whole
    escaped backslashes, not an escaped quote. Without a closing quote the
    value runs to the end of the line, so nothing after it leaks.
    """
    unit = opening + 1
    power_of_two = unit & (unit - 1) == 0
    index = start
    while index < len(text):
        char = text[index]
        if char == '\n':
            return index
        if char == '\\':
            run_start = index
            while index < len(text) and text[index] == '\\':
                index += 1
            run = index - run_start
            if index < len(text) and text[index] == '"':
                closes = (run >= opening and (run - opening) % (2 * unit) == 0
                          if power_of_two else run == opening)
                if closes:
                    return index + 1
                index += 1
            continue
        if char == '"' and opening == 0:
            return index + 1
        index += 1
    return index


def mask_key_values(text):
    """Mask the value after each credential or account key.

    The mask keeps the value's escape depth (or the key's, for a bare value)
    so a masked JSON string still parses at every level.
    """
    out = []
    position = 0
    while True:
        key = SECRET_KEY.search(text, position)
        if key is None:
            break
        out.append(text[position:key.end()])
        start = key.end()
        quoted = OPEN_QUOTE.match(text, start)
        if quoted is not None:
            escape = quoted.group(1)
            end = quoted_value_end(text, quoted.end(), len(escape))
        else:
            single = SINGLE_QUOTED.match(text, start)
            bare = single or BARE_VALUE.match(text, start)
            if bare is None:
                position = start
                continue
            escape = key.group('kesc') or ''
            end = bare.end()
        out.append('%s"<redacted>%s"' % (escape, escape))
        position = end
    out.append(text[position:])
    return ''.join(out)


def mask_log_secrets(text):
    jwt, bearer = LOG_SECRETS[0], LOG_SECRETS[1]
    for pattern, replacement in (jwt, bearer):
        text = pattern.sub(replacement, text)
    text = mask_key_values(text)
    for pattern, replacement in LOG_SECRETS[2:]:
        text = pattern.sub(replacement, text)
    return text


def newest_files(prefix, directory, pattern, count):
    """The newest `count` files matching pattern below prefix/directory."""
    found = []
    for folder in Path(prefix).glob(directory):
        try:
            found.extend(path for path in folder.rglob(pattern) if path.is_file())
        except OSError:
            continue
    found.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return found[:count]


def client_logs(prefix, host_tmp=Path('/tmp'), limit=CLIENT_LOG_TAIL_LINES):
    """Riot/League client, game and guest diagnostic log tails, secrets masked.

    Returns {bundle name: text} plus a list of what was looked for and missing,
    so a reporter's bundle says which logs did not exist rather than leaving
    the maintainer to ask for them.
    """
    entries, missing = {}, []
    for folder, directory, pattern, count in CLIENT_LOG_SOURCES:
        paths = newest_files(prefix, directory, pattern, count)
        if not paths:
            missing.append('%s/%s' % (directory, pattern))
        for path in paths:
            text, error = read_tail(path, limit)
            stamp = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(path.stat().st_mtime))
            header = '# %s (modified %s, last %d lines)\n' % (path.name, stamp, limit)
            entries['logs/%s/%s.tail' % (folder, path.name)] = header + (
                text if text is not None else '# unavailable: %s\n' % error)
    for folder, root, names in (('guest-tmp', Path(prefix) / 'private/tmp', GUEST_TMP_LOGS),
                                ('host-tmp', Path(host_tmp), HOST_TMP_LOGS)):
        for name in names:
            path = root / name
            if not path.is_file():
                continue
            text, error = read_tail(path, limit)
            entries['logs/%s/%s.tail' % (folder, name)] = (
                text if text is not None else '# unavailable: %s\n' % error)
    return entries, missing


def bundle_name(label=None):
    if label is not None and (not LABEL.match(label) or label in ('.', '..')):
        raise ValueError('label may contain only letters, digits, dot, underscore and dash')
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime())
    return 'lol-report-%s%s.tar.gz' % (stamp, '-' + label if label else '')


def default_launch_log(env):
    """Newest launcher log: desktop-run.sh for menu launches, run.sh for terminal ones.

    The active workspace wins over the checkout; inside one root the most
    recently written log belongs to the launch being reported."""
    roots = []
    workspace = env.get('DARLING_WORKSPACE')
    if workspace:
        roots.append(Path(workspace))
    roots.append(CHECKOUT)
    for root in roots:
        found = [path for path in (root / 'build/desktop-launch.log', root / 'build/lol-launch.log')
                 if path.is_file()]
        if found:
            return max(found, key=lambda path: path.stat().st_mtime)
    return roots[0] / 'build/desktop-launch.log'


def build(prefix, out_dir, launch_log=None, label=None, redact=True, all_processes=False,
          proc_root=Path('/proc'), which=None, env=None, include_client_logs=True,
          host_tmp=Path('/tmp')):
    """Write the bundle and return its path and manifest."""
    env = dict(os.environ if env is None else env)
    which = which or shutil.which
    prefix = Path(prefix or env.get('DPREFIX') or (Path.home() / '.darling')).expanduser()
    out_dir = Path(out_dir).expanduser()
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    archive = out_dir / bundle_name(label)
    launch_log = Path(launch_log).expanduser() if launch_log else default_launch_log(env)

    facts = doctor.gather(prefix=prefix, env=env, proc_root=proc_root, which=which, host_tmp=host_tmp)
    checks = doctor.run_checks(facts)
    rows = process_snapshot(proc_root)
    relevant = relevant_processes(rows)

    dserver_log = Path(prefix) / 'private/var/log/dserver.log'
    log_text, log_error = read_tail(dserver_log)
    launch_text, launch_error = read_tail(launch_log)

    entries = {
        'processes.txt': format_processes(rows, relevant, all_processes),
        'threads.txt': thread_states(relevant, proc_root),
        'logs/dserver.log.tail': (log_text if log_text is not None
                                  else '# unavailable: %s\n' % log_error),
        'logs/launch.log.tail': (launch_text if launch_text is not None
                                 else '# unavailable: %s\n' % launch_error),
        'logs/kernel.txt': kernel_messages(which),
        'display.txt': display_state(which, env),
        'coredumps.txt': coredumps(which),
    }
    missing_logs = []
    if include_client_logs:
        extra, missing_logs = client_logs(prefix, host_tmp)
        entries.update(extra)
    if redact:
        workspace = facts.get('workspace', '')

        def private(text):
            return scrub(doctor.redact_text(text, prefix, workspace), username=env.get('USER'))

        entries = {name: private(text) for name, text in entries.items()}
        checks = [
            dict(check, title=private(check['title']), message=private(check['message']))
            for check in checks
        ]

    manifest = {
        'schema': doctor.SCHEMA,
        'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'host': {key: facts['host'][key] for key in ('distro', 'kernel', 'arch')},
        'python': platform.python_version(),
        'prefix': '<prefix>' if redact else facts['prefix'],
        'redacted': redact,
        'archive': archive.name,
        'doctor': {'summary': doctor.summarize(checks), 'checks': checks},
        'processes': {
            'total': len(rows),
            'relevant': len(relevant),
            'zombies': sum(1 for row in rows if row['state'] == 'Z'),
            'included': 'all' if all_processes else 'runtime-client-zombies',
        },
        'files': sorted(entries),
        'client_logs': ('included' if include_client_logs else 'omitted (--no-client-logs)'),
        'client_logs_missing': missing_logs,
    }
    if redact:
        manifest['host']['distro'] = scrub(facts['host']['distro'], username=env.get('USER'))

    with tempfile.TemporaryDirectory(prefix='lol-report-') as temporary:
        root = Path(temporary)
        (root / 'logs').mkdir()
        (root / 'report.json').write_text(json.dumps(manifest, indent=2) + '\n')
        for name, text in entries.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        (root / 'README.txt').write_text(readme(manifest))
        with tarfile.open(archive, 'w:gz') as tar:
            for path in sorted(root.rglob('*')):
                if path.is_file():
                    add_private(tar, path, str(Path('lol-report') / path.relative_to(root)))

    os.chmod(archive, 0o600)
    return archive, manifest


def add_private(tar, path, name):
    """Add a file without this machine's uid, user name or timestamps."""
    info = tarfile.TarInfo(name)
    info.size = path.stat().st_size
    info.mode = 0o600
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ''
    with open(path, 'rb') as handle:
        tar.addfile(info, handle)


def readme(manifest):
    return '''darling-lol crash report
========================

Created: %(created)s
Host:    %(distro)s, kernel %(kernel)s (%(arch)s)
Prefix:  %(prefix)s
Redacted: %(redacted)s

What is inside:
- report.json: the doctor checks, host summary and process counts
- processes.txt: the Darling runtime, Riot/League client and zombie processes;
  pass --all-processes to include every process owned by this user
- threads.txt: state and kernel wait channel of each of their threads, read
  from /proc; for a hang, create the report while the client is still stuck
- logs/dserver.log.tail: the last %(lines)d lines of the runtime log
- logs/launch.log.tail: the last lines the launcher wrote
- logs/kernel.txt: graphics-related kernel messages
- display.txt: monitors and windows (or an explanation when unavailable)
- coredumps.txt: recent systemd-coredump entries, if any
- logs/riot-client, logs/league-client, logs/game: tails of the newest Riot
  Client, LeagueClient/LeagueClientUx and game (r3dlog) logs
- logs/guest-tmp, logs/host-tmp: Metal, signal, input-trace and game-switch
  logs from /tmp, when they exist
  (report.json lists the client logs that were looked for and not found;
  --no-client-logs leaves all of these out)

Environment variables are not collected. Recognized tokens, machine, session
and account IDs, game names and e-mail addresses in log tails are masked even with
--no-redact. Credentials in command-line arguments
(--token, --password, URL userinfo) are masked. Home directory, user name and
host name are replaced with placeholders unless the bundle was created with
--no-redact. The archive is mode 0600 and carries no owner metadata.
''' % {
        'created': manifest['created'],
        'distro': manifest['host']['distro'],
        'kernel': manifest['host']['kernel'],
        'arch': manifest['host']['arch'],
        'prefix': manifest['prefix'],
        'redacted': manifest['redacted'],
        'lines': LOG_TAIL_LINES,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bundle Darling/League crash and hang diagnostics.')
    parser.add_argument('--prefix', type=Path, help='Darling prefix (default: DPREFIX or ~/.darling)')
    parser.add_argument('--out', type=Path,
                        default=Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'darling-lol/reports',
                        help='directory for the tarball (default: ~/.cache/darling-lol/reports)')
    parser.add_argument('--launch-log', type=Path, help='launcher log to include')
    parser.add_argument('--label', help='short label added to the file name ([A-Za-z0-9._-])')
    parser.add_argument('--all-processes', action='store_true',
                        help='include every process owned by this user, not only the runtime/client tree')
    parser.add_argument('--no-redact', action='store_true', help='keep the real home path, user and host name')
    parser.add_argument('--no-client-logs', action='store_true',
                        help='leave out the Riot/League client, game and /tmp diagnostic logs')
    parser.add_argument('--json', action='store_true', help='print the manifest')
    args = parser.parse_args(argv)

    try:
        archive, manifest = build(
            prefix=args.prefix,
            out_dir=args.out,
            launch_log=args.launch_log,
            label=args.label,
            redact=not args.no_redact,
            all_processes=args.all_processes,
            include_client_logs=not args.no_client_logs,
        )
    except ValueError as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(manifest, indent=2))
        print('Report: %s (%s)' % (archive, human_size(archive.stat().st_size)), file=sys.stderr)
        return 0
    print('Report: %s (%s)' % (archive, human_size(archive.stat().st_size)))
    summary = manifest['doctor']['summary']
    print('%d ok, %d warning(s), %d failure(s); %d zombie process(es)' % (
        summary['ok'], summary['warn'], summary['fail'], manifest['processes']['zombies']))
    print('Attach this file to the issue; environment variables and command-line credentials are omitted.')
    return 0


def human_size(size):
    for unit in ('B', 'KiB', 'MiB'):
        if size < 1024:
            return '%.0f %s' % (size, unit)
        size /= 1024
    return '%.1f GiB' % size


if __name__ == '__main__':
    sys.exit(main())
