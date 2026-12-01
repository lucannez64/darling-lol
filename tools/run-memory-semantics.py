#!/usr/bin/env python3
"""Build/run the memory-semantics probe in a throwaway Darling prefix.

Never touches the game prefix and launches no game or client: it compiles a
small Mach-O and runs it in a fresh private prefix, with the runtime overlays
(RuntimeFrameworks / RuntimeLibraries) of the game prefix, read-only, so the
probe sees the same libsystem_kernel the client does. Differences from macOS
are the measurement, so this never fails on them; it fails only if the probe
produced no report.

    python3 tools/run-memory-semantics.py
    python3 tools/run-memory-semantics.py --overlay-prefix /path/to/test-prefix
    python3 tools/run-memory-semantics.py --diff ground-truth/memory-semantics-macos-15-x86_64.json
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = root / 'tests/security/probe/memory_semantics.c'
out = root / 'build/memory-semantics'


# Compared per case; page-info dispositions and the architecture-dependent
# segment page count are listed by the probe but excluded (they vary by run
# or by the page size, not by Darling vs macOS).
DIFF_KEYS = ('rc', 'errno', 'kr', 'cur_prot', 'max_prot', 'equal', 'found',
             'size', 'count', 'cur_infinite', 'max_infinite')


def diff_reports(darling, macos):
    """Print every case whose result differs from macOS, and any case present
    on only one side. Returns (differing, missing) counts."""
    d_arch, m_arch = darling.get('arch'), macos.get('arch')
    if d_arch and m_arch and d_arch != m_arch:
        print(f'  WARNING: comparing Darling {d_arch} against a macOS {m_arch} baseline; '
              'differences may be architecture, not Darling. Use the matching slice.')
    mac = {c['case']: c for c in macos.get('cases', [])}
    darling_cases = {c['case'] for c in darling.get('cases', [])}
    differing = 0
    for case in darling.get('cases', []):
        ref = mac.get(case['case'])
        if ref is None:
            print(f"  {case['case']:36} only on Darling: {case}")
            continue
        keys = [k for k in DIFF_KEYS if k in case or k in ref]
        changed = [k for k in keys if case.get(k) != ref.get(k)]
        if changed:
            differing += 1
            mine = ', '.join(f'{k}={case.get(k)}' for k in changed)
            theirs = ', '.join(f'{k}={ref.get(k)}' for k in changed)
            print(f"  {case['case']:36} Darling {mine}   macOS {theirs}")
    missing = sorted((mac.keys() - darling_cases) | {c['case'] for c in darling.get('cases', [])
                                                     if c['case'] not in mac})
    for name in mac.keys() - darling_cases:
        print(f'  {name:36} only on macOS: {mac[name]}')
    note = f', {len(missing)} case(s) on only one side' if missing else ''
    print(f'{differing} case(s) differ{note} (page dispositions and segment page '
          'counts are not compared).')
    return differing, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    config_path = root / 'build/config.json'
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    ap.add_argument('--overlay-prefix', default=config.get('prefix', str(Path.home() / '.darling')),
                    help='prefix whose RuntimeFrameworks/RuntimeLibraries overlays to use (read-only)')
    ap.add_argument('--diff', metavar='MACOS_JSON',
                    help='compare the Darling report with a macOS ground-truth report')
    ap.add_argument('--lib-dir', metavar='DIR',
                    help='host directory searched first for libraries (DYLD_LIBRARY_PATH), e.g. one '
                         'holding a freshly built libsystem_kernel.dylib; nothing is installed')
    ap.add_argument('--out', metavar='JSON', help='report path (default build/memory-semantics/darling.json)')
    args = ap.parse_args()
    use_overlays = args.overlay_prefix != 'none'
    report_path = Path(args.out) if args.out else out / 'darling.json'

    out.mkdir(parents=True, exist_ok=True)
    flags = {}
    flags_make = root / 'build/darling-src/build/src/external/cfnetwork/src/CMakeFiles/CFNetwork.dir/flags.make'
    for line in flags_make.read_text().splitlines():
        if line.startswith('C_') and ' = ' in line:
            key, value = line.split(' = ', 1)
            flags[key] = shlex.split(value)
    sdk = config.get('sdk', '/usr/local/libexec/darling')
    subprocess.run(['clang', *flags['C_DEFINES'], *flags['C_INCLUDES'], *flags['C_FLAGS'],
                    '-x', 'c', '-c', str(source), '-o', str(out / 'probe.o')], check=True)
    subprocess.run(['clang', '-target', 'x86_64-apple-macosx11.0', '-fuse-ld=lld', '-nostdlib',
                    '-isysroot', sdk, str(out / 'probe.o'), '-lSystem', '-o', str(out / 'probe')],
                   check=True)
    # The test dylib the probe loads with dlopen, so __TEXT cases also run on
    # an image dyld mapped.
    lib_source = root / 'tests/security/probe/memory_semantics_lib.c'
    subprocess.run(['clang', *flags['C_DEFINES'], *flags['C_INCLUDES'], *flags['C_FLAGS'],
                    '-x', 'c', '-c', str(lib_source), '-o', str(out / 'lib.o')], check=True)
    subprocess.run(['clang', '-target', 'x86_64-apple-macosx11.0', '-fuse-ld=lld', '-nostdlib',
                    '-dynamiclib', '-isysroot', sdk, str(out / 'lib.o'), '-lSystem',
                    '-o', str(out / 'memory_semantics_lib.dylib')], check=True)

    guest_user = config.get('guest_user') or os.environ.get('USER') or os.environ.get('LOGNAME')
    private = Path(tempfile.mkdtemp(prefix='private-', dir=out))
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LOGNAME', 'XDG_RUNTIME_DIR',
           'DBUS_SESSION_BUS_ADDRESS', 'LANG') if k in os.environ}
    env['DPREFIX'] = str(private / 'prefix')
    command = ['darling', 'shell', 'env']
    library_path = []
    if args.lib_dir:
        library_path.append('/Volumes/SystemRoot' + str(Path(args.lib_dir).resolve()))
    if use_overlays:
        runtime = Path(args.overlay_prefix).resolve() / 'Users' / guest_user
        if not (runtime / 'RuntimeLibraries').is_dir():
            print(f'note: no overlays at {runtime}; the probe runs on the installed SDK libraries only')
        command.append('DYLD_FRAMEWORK_PATH=/Volumes/SystemRoot' + str(runtime / 'RuntimeFrameworks'))
        library_path.append('/Volumes/SystemRoot' + str(runtime / 'RuntimeLibraries'))
    if library_path:
        command.append('DYLD_LIBRARY_PATH=' + ':'.join(library_path))
    command += ['/Volumes/SystemRoot' + str(out / 'probe'),
                '/Volumes/SystemRoot' + str(out / 'memory_semantics_lib.dylib')]
    try:
        with (out / 'darling.log').open('w') as log:
            result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=90)
        log_path = out / 'darling.log'
        text = log_path.read_text(errors='replace')
        start = text.find('{\n  "probe"')
        try:
            report, _ = json.JSONDecoder().raw_decode(text[start:]) if start >= 0 else (None, 0)
        except json.JSONDecodeError:
            report = None
        if report is None:
            # A probe killed after printing the header leaves a truncated
            # report; report its exit status rather than only a parse error.
            if result.returncode:
                raise SystemExit(f'Probe exited {result.returncode} with no complete report; '
                                 f'inspect {log_path}')
            raise SystemExit(f'No complete JSON report; inspect {log_path}')
        report['collection'] = {'environment': 'Darling private prefix',
                                'overlay_prefix': str(args.overlay_prefix),
                                'lib_dir': sorted(p.name for p in Path(args.lib_dir).iterdir())
                                           if args.lib_dir else [],
                                'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest()}
        report_path.write_text(json.dumps(report, indent=2) + '\n')
        print(f"wrote {report_path} ({len(report['cases'])} cases)")
        if args.diff:
            diff_reports(report, json.loads(Path(args.diff).read_text()))
        if result.returncode:
            raise SystemExit('Probe process failed; inspect build/memory-semantics/darling.log')
    finally:
        try:
            stopped = subprocess.run(['darling', 'shutdown'], env=env, capture_output=True, timeout=25)
            if stopped.returncode == 0:
                shutil.rmtree(private)
            else:
                print('Private prefix retained:', private)
        except (OSError, subprocess.SubprocessError):
            print('Private prefix retained:', private)


if __name__ == '__main__':
    main()
