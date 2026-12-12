#!/usr/bin/env python3
"""Disable Krisp voice noise suppression on non-Intel CPUs before launch.

On non-GenuineIntel hosts (such as AMD Ryzen), when LCULocalPreferences.yaml
has lol-premade-voice.data.noiseSuppressionEnabled set to true, Vivox loads
libkrisp-audio-sdk, which bundles macOS x86_64 Intel oneAPI MKL without a
non-Intel BLAS fallback. MKL prints "CPU 0 is not supported." and calls
exit(1) on a worker thread, aborting RiotClientServices with SIGABRT. Because
League auto-rejoins voice on relaunch, affected users hit a crash loop
(issue #443).

Set RCLOL_KRISP_VOICE_GUARD=0 to opt out and keep the saved preference as is.
"""
import argparse
import contextlib
import os
from pathlib import Path
import stat
import sys
import tempfile

SECTION = 'lol-premade-voice'
SUBSECTION = 'data'
KEY = 'noiseSuppressionEnabled'
LCU_PREFERENCES_REL = Path(
    'Applications/League of Legends.app/Contents/LoL/Config/LCULocalPreferences.yaml'
)
TRUE_VALUES = {'true', 'yes', '1'}
FALSE_VALUES = {'false', 'no', '0'}
OPT_OUT_ENV = 'RCLOL_KRISP_VOICE_GUARD'
CPUINFO_ENV = 'RCLOL_CPUINFO_PATH'


def preferences_path(prefix):
    """Return the host path to League's LCULocalPreferences.yaml inside prefix."""
    return Path(prefix) / LCU_PREFERENCES_REL


def cpu_vendor(cpuinfo_path=Path('/proc/cpuinfo')):
    """Return the first vendor_id from /proc/cpuinfo, or '' when unavailable."""
    try:
        text = Path(cpuinfo_path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    for line in text.splitlines():
        key, sep, value = line.partition(':')
        if sep and key.strip() == 'vendor_id':
            vendor = value.strip()
            if vendor:
                return vendor
    return ''


def is_non_intel_cpu(cpuinfo_path=Path('/proc/cpuinfo')):
    """Return True for a known non-GenuineIntel CPU; fail open otherwise."""
    vendor = cpu_vendor(cpuinfo_path)
    return bool(vendor) and vendor != 'GenuineIntel'


def _is_block_key(stripped, name):
    """Return True when stripped is `name:` with no non-comment inline value."""
    prefix = name + ':'
    if not stripped.startswith(prefix):
        return False
    after = stripped[len(prefix):]
    if not after:
        return True
    if not after[0].isspace():
        return False
    rest = after.strip()
    return not rest or rest.startswith('#')


def _parse_bool_value(after_colon):
    """Parse one YAML boolean scalar after `:`; return (bool_or_none, lead_ws, tail)."""
    lead_len = len(after_colon) - len(after_colon.lstrip(' \t'))
    lead_ws = after_colon[:lead_len]
    rest = after_colon[lead_len:]
    if not rest:
        return None, lead_ws, ''
    if rest[0] in ('"', "'"):
        quote = rest[0]
        end = rest.find(quote, 1)
        if end == -1:
            return None, lead_ws, ''
        scalar = rest[1:end]
        tail = rest[end + 1:]
        if tail and not tail[0].isspace():
            return None, lead_ws, ''
        tail_stripped = tail.strip()
        if tail_stripped and not tail_stripped.startswith('#'):
            return None, lead_ws, ''
    else:
        if not lead_ws:
            return None, lead_ws, ''
        comment_at = None
        for index, char in enumerate(rest):
            if char == '#' and (index == 0 or rest[index - 1].isspace()):
                comment_at = index
                break
        before_comment = rest if comment_at is None else rest[:comment_at]
        comment = '' if comment_at is None else rest[comment_at:]
        scalar = before_comment.rstrip(' \t')
        tail = before_comment[len(scalar):] + comment
    lowered = scalar.lower()
    if lowered in TRUE_VALUES:
        return True, lead_ws, tail
    if lowered in FALSE_VALUES:
        return False, lead_ws, tail
    return None, lead_ws, ''


def _scan_noise_suppression(text):
    """Locate lol-premade-voice.data.noiseSuppressionEnabled lines.

    Returns (lines, matches) where each match is
    (line_index, parsed_bool, key_part, lead_ws, tail, eol).
    """
    lines = text.splitlines(keepends=True)
    in_section = False
    section_child_indent = None
    in_data = False
    data_indent = None
    data_child_indent = None
    matches = []

    for index, raw in enumerate(lines):
        body = raw.rstrip('\r\n')
        eol = raw[len(body):]
        check_body = body[1:] if index == 0 and body.startswith('\ufeff') else body
        stripped = check_body.strip()
        if not stripped or stripped.startswith('#'):
            continue
        indent = len(check_body) - len(check_body.lstrip(' \t'))
        if indent == 0:
            if _is_block_key(stripped, SECTION):
                in_section = True
                section_child_indent = None
                in_data = False
                data_indent = None
                data_child_indent = None
            else:
                in_section = False
                section_child_indent = None
                in_data = False
                data_indent = None
                data_child_indent = None
            continue
        if not in_section:
            continue
        if section_child_indent is None:
            section_child_indent = indent
        if in_data and indent <= data_indent:
            in_data = False
            data_indent = None
            data_child_indent = None
        if not in_data:
            if indent == section_child_indent and _is_block_key(stripped, SUBSECTION):
                in_data = True
                data_indent = indent
                data_child_indent = None
            continue
        if data_child_indent is None:
            data_child_indent = indent
        if indent != data_child_indent:
            continue
        key_part, sep, after_colon = body.partition(':')
        if not sep or key_part.strip() != KEY:
            continue
        parsed, lead_ws, tail = _parse_bool_value(after_colon)
        matches.append((index, parsed, key_part, lead_ws, tail, eol))

    return lines, matches


def noise_suppression_enabled_in_text(text):
    """Return True/False for the effective lol-premade-voice.data.noiseSuppressionEnabled, or None."""
    _, matches = _scan_noise_suppression(text)
    if not matches:
        return None
    return matches[-1][1]


def noise_suppression_enabled(path):
    """Read path and return True, False, or None if missing, unreadable or unset."""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        text = path.read_bytes().decode('utf-8')
    except (OSError, UnicodeError):
        return None
    return noise_suppression_enabled_in_text(text)


def disable_noise_suppression_text(text):
    """Rewrite lol-premade-voice.data.noiseSuppressionEnabled from true to false.

    Returns (new_text, changed). Preserves exact indentation, trailing comments,
    and CRLF/LF line endings. Leaves the text untouched when the effective value
    is not true.
    """
    lines, matches = _scan_noise_suppression(text)
    if not matches or matches[-1][1] is not True:
        return text, False
    changed = False
    for index, parsed, key_part, lead_ws, tail, eol in matches:
        if parsed is True:
            space = lead_ws if lead_ws else ' '
            lines[index] = f'{key_part}:{space}false{tail}{eol}'
            changed = True
    return ''.join(lines), changed


def atomic_write_bytes(path, data, mode):
    """Atomically replace path with data, preserving file permissions."""
    fd, temporary = tempfile.mkstemp(
        dir=path.parent, prefix='.' + path.name + '.', suffix='.tmp'
    )
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def guard_preferences(path, *, cpuinfo_path=Path('/proc/cpuinfo'), env=None):
    """Disable Krisp noise suppression on non-Intel CPUs when enabled.

    Returns (changed, vendor). Does nothing safely when opted out, on Intel or
    unknown CPUs, or when the preferences file is missing, unreadable, invalid
    UTF-8, or already disabled. Raises OSError if rewriting fails.
    """
    env = os.environ if env is None else env
    if (env.get(OPT_OUT_ENV) or '1') == '0':
        return False, ''
    vendor = cpu_vendor(cpuinfo_path)
    if not vendor or vendor == 'GenuineIntel':
        return False, vendor
    path = Path(path)
    if not path.is_file():
        return False, vendor
    try:
        target = path.resolve()
        file_mode = stat.S_IMODE(target.stat().st_mode)
        raw = target.read_bytes()
    except OSError:
        return False, vendor
    try:
        text = raw.decode('utf-8')
    except UnicodeError:
        return False, vendor
    updated, changed = disable_noise_suppression_text(text)
    if not changed:
        return False, vendor
    atomic_write_bytes(target, updated.encode('utf-8'), file_mode)
    return True, vendor


def main(argv=None, env=None):
    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--prefix', type=Path,
                        help='Darling prefix (default: DPREFIX or ~/.darling)')
    parser.add_argument('--preferences', type=Path,
                        help='direct path to LCULocalPreferences.yaml (overrides --prefix)')
    parser.add_argument('--cpuinfo', type=Path,
                        default=Path(env.get(CPUINFO_ENV) or '/proc/cpuinfo'),
                        help='path to /proc/cpuinfo (for testing)')
    args = parser.parse_args(argv)
    if args.preferences is not None:
        pref = args.preferences
    else:
        prefix = args.prefix or Path(env.get('DPREFIX') or (Path.home() / '.darling'))
        pref = preferences_path(prefix)
    try:
        changed, vendor = guard_preferences(pref, cpuinfo_path=args.cpuinfo, env=env)
    except OSError as error:
        print(f'krisp-voice-guard: could not update {pref}: {error}', file=sys.stderr)
        return 1
    if changed:
        print(
            f'krisp-voice-guard: disabled {SECTION}.{KEY} in {pref} '
            f'on non-Intel CPU ({vendor}) to avoid Krisp Intel MKL abort '
            f'(issue #443; set {OPT_OUT_ENV}=0 to opt out)',
            file=sys.stderr,
        )
    return 0


if __name__ == '__main__':
    sys.exit(main())
