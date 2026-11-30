#!/usr/bin/env python3
"""Warn when the host's NVIDIA Vulkan driver is not visible in the Nix FHS.

On distributions other than NixOS the FHS environment has its own /usr, so the
host's NVIDIA Vulkan driver and its manifest are hidden. The loader then only
finds Mesa's llvmpipe, a CPU device the game cannot run on (issue #383). This
check prints a warning with the fix; it never stops the session.
"""
import json
import os
from pathlib import Path
import sys

NVIDIA_PROC = '/proc/driver/nvidia/version'
DOC = 'docs/NIX.md, "NVIDIA on other distributions"'


def manifest_dirs(env):
    dirs = ['/usr/share/vulkan/icd.d', '/usr/local/share/vulkan/icd.d',
            '/etc/vulkan/icd.d', '/run/opengl-driver/share/vulkan/icd.d']
    home = env.get('HOME', '')
    for name, default in (('XDG_CONFIG_HOME', '.config'), ('XDG_DATA_HOME', '.local/share')):
        base = env.get(name) or (os.path.join(home, default) if home else '')
        if base:
            dirs.append(os.path.join(base, 'vulkan/icd.d'))
    for value in env.get('XDG_DATA_DIRS', '').split(':'):
        if value:
            dirs.append(os.path.join(value, 'vulkan/icd.d'))
    for value in env.get('XDG_CONFIG_DIRS', '').split(':'):
        if value:
            dirs.append(os.path.join(value, 'vulkan/icd.d'))
    return dirs


def manifests(env):
    """The ICD manifests the Vulkan loader would read with this environment."""
    explicit = env.get('VK_DRIVER_FILES') or env.get('VK_ICD_FILENAMES')
    found = []
    if explicit:
        candidates = explicit.split(':')
    else:
        candidates = []
        for directory in manifest_dirs(env):
            try:
                candidates += sorted(str(p) for p in Path(directory).glob('*.json'))
            except OSError:
                continue
        # The loader ignores the additions while an override is set.
        candidates += [v for v in env.get('VK_ADD_DRIVER_FILES', '').split(':') if v]
    for item in candidates:
        path = Path(item)
        if path.is_dir():
            found += sorted(path.glob('*.json'))
        elif path.is_file():
            found.append(path)
    return found


def is_nvidia(manifest):
    try:
        library = json.loads(manifest.read_text()).get('ICD', {}).get('library_path', '')
    except (OSError, ValueError, AttributeError):
        library = ''
    return 'nvidia' in manifest.name.lower() or 'nvidia' in str(library).lower()


def warning(env=os.environ, nvidia_proc=NVIDIA_PROC):
    if not Path(nvidia_proc).exists():
        return None
    if any(is_nvidia(item) for item in manifests(env)):
        return None
    return ('Warning: the NVIDIA driver is loaded on this host, but no NVIDIA Vulkan '
            'driver is visible in the Nix environment.\n'
            'The game would run on llvmpipe (CPU) and fail. On distributions other '
            f'than NixOS, start darling-lol through nixGL; see {DOC}.')


def main():
    message = warning()
    if message:
        print(message, file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
