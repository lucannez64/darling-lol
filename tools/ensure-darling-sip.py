#!/usr/bin/env python3
"""Turn System Integrity Protection on or off in Darling's org.darlinghq.security domain.

Darling's darling-prefsd hands csr-active-config from
/Library/Preferences/org.darlinghq.security.plist to darlingserver (at boot and,
through its WatchPaths job, when the file changes). csrctl() reports it, and
darling-lol's xnu SIP gates refuse writes to protected paths while it lacks
CSR_ALLOW_UNRESTRICTED_FS. Without the key Darling reports SIP as disabled.

usage: ensure-darling-sip.py on|off

`on` writes csr-active-config 0 (SIP enabled, as on a stock Mac). `off` removes
the key only when it holds 0, so a value set by hand is kept. Other keys of the
domain (CodeSigningPolicy, ...) are never touched. darling-prefsd reads the file
only when it is not writable by group or others, so it is written with mode 0644.
darlingserver applies a stricter configuration at once; relaxing it takes a
restart of the prefix.
"""
import os
from pathlib import Path
import plistlib
import sys

KEY = 'csr-active-config'


def domain_path(prefix):
    return Path(prefix) / 'Library/Preferences/org.darlinghq.security.plist'


def wanted(current, enable):
    """The domain with SIP turned on or off, or None when the file needs no change."""
    domain = dict(current)
    if enable:
        if domain.get(KEY) == 0 and type(domain.get(KEY)) is int:
            return None
        domain[KEY] = 0
    else:
        if KEY not in domain or domain[KEY] != 0:
            return None
        del domain[KEY]
    return domain


def ensure(prefix, enable):
    path = domain_path(prefix)
    try:
        with path.open('rb') as handle:
            current = plistlib.load(handle)
    except FileNotFoundError:
        current = {}
    except (plistlib.InvalidFileException, ValueError) as error:
        raise SystemExit(f'{path} is not a readable property list ({error}); SIP setting left alone')
    if not isinstance(current, dict):
        raise SystemExit(f'{path} does not hold a dictionary; SIP setting left alone')
    domain = wanted(current, enable)
    if domain is None:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.darling-lol-next')
    temporary.write_bytes(plistlib.dumps(domain, fmt=plistlib.FMT_XML, sort_keys=True))
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)
    print(f"{'Enabled' if enable else 'Disabled'} Darling SIP ({KEY}) in {path}", flush=True)
    return True


def main(argv):
    if len(argv) != 2 or argv[1] not in ('on', 'off'):
        raise SystemExit(__doc__.strip().split('\n\n')[2])
    prefix = os.environ.get('DPREFIX', str(Path.home() / '.darling'))
    ensure(prefix, argv[1] == 'on')


if __name__ == '__main__':
    main(sys.argv)
