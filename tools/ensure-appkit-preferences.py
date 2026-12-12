#!/usr/bin/env python3
"""Give the guest user's org.darlinghq.AppKit domain the settings League relies on.

Darling's AppKit reads these with CFPreferencesGetAppBooleanValue in the user's
org.darlinghq.AppKit domain, and both are off when unset:

- ControlKeyActsAsCommand: Control+C, V and X act as Command+C, V and X, so
  copy and paste in the Riot Client and the League client work with the Linux
  shortcuts (the darling-lol AppKit did this unconditionally before ecc27af9).
- ConfinePointerToFullscreenWindows: the pointer stays inside the focused
  fullscreen game window, so edge panning works and a click at the edge of a
  multi-monitor desktop does not reach another monitor (also unconditional
  before ecc27af9).

usage: ensure-appkit-preferences.py GUEST_HOME

GUEST_HOME is the host path of the guest user's home inside the prefix. A key
is added only when the domain lacks it, so a value set by hand (for example
NO, to turn one off) is kept, and the other keys of the domain are never
touched. The file is replaced atomically; a domain that is not a readable
dictionary is left alone.
"""
import os
from pathlib import Path
import plistlib
import sys

DOMAIN = 'org.darlinghq.AppKit'
DEFAULTS = {
    'ControlKeyActsAsCommand': True,
    'ConfinePointerToFullscreenWindows': True,
}


def domain_path(guest_home):
    return Path(guest_home) / 'Library/Preferences' / (DOMAIN + '.plist')


def wanted(current):
    """The domain with the missing defaults added, or None when it needs no change."""
    missing = {key: value for key, value in DEFAULTS.items() if key not in current}
    if not missing:
        return None
    return {**current, **missing}


def ensure(guest_home):
    path = domain_path(guest_home)
    try:
        with path.open('rb') as handle:
            current = plistlib.load(handle)
    except FileNotFoundError:
        current = {}
    except (plistlib.InvalidFileException, ValueError) as error:
        raise SystemExit(f'{path} is not a readable property list ({error}); AppKit settings left alone')
    if not isinstance(current, dict):
        raise SystemExit(f'{path} does not hold a dictionary; AppKit settings left alone')
    domain = wanted(current)
    if domain is None:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.darling-lol-next')
    temporary.write_bytes(plistlib.dumps(domain, fmt=plistlib.FMT_XML, sort_keys=True))
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
    added = ', '.join(sorted(key for key in DEFAULTS if key not in current))
    print(f'Set {added} in {path}', flush=True)
    return True


def main(argv):
    if len(argv) != 2:
        raise SystemExit(next(part for part in __doc__.split('\n\n') if part.startswith('usage:')))
    ensure(argv[1])


if __name__ == '__main__':
    main(sys.argv)
