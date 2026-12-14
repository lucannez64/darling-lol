#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Ordered patch series for a component, and a composer that needs no source.

A component in upstream/manifest.json names either one combined patch
(``"patch": "patches/xnu.patch"``) or an ordered series
(``"series": "patches/darling/series"``). A series file lists one patch file
per line, relative to its own directory, in the order they apply; blank lines
and ``#`` comments are ignored. Each patch is a ``git format-patch`` mail whose
body carries DEP-3 style trailers (``Origin:``, ``Forwarded:``).

``compose()`` merges the series into the one diff from the pinned revision,
without the upstream source: a file that one patch touches keeps its section
byte for byte, and a file that several patches touch gets its diffs composed
hunk by hunk. ``prepare.py``, ``validate.py`` and the tests read that combined
text exactly as they read a single patch.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = 3
HUNK_RE = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)')
# git's diff.mnemonicPrefix writes i/ w/ c/ o/ instead of a/ b/; git apply accepts any of them.
HEADER_RE = re.compile(r'^diff --git [abciow]/(.+) [abciow]/(.+)$')
NO_NEWLINE = '\\ No newline at end of file\n'


class CompositionError(ValueError):
    """Two patches of a series disagree about the file they share."""


# ---------------------------------------------------------------- series files

def series_entries(series_path: Path) -> list[Path]:
    """The patch files a series file lists, in order."""
    entries = []
    for number, raw in enumerate(series_path.read_text().splitlines(), 1):
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        if len(line.split()) != 1 or '/' in line or line in ('.', '..'):
            raise ValueError(f'{series_path}:{number}: expected one patch file name, got {raw!r}')
        entries.append(series_path.parent / line)
    return entries


def is_series(component: dict[str, Any]) -> bool:
    return 'series' in component


def component_label(component: dict[str, Any]) -> str:
    """The manifest path that owns a component's changes."""
    return component['series'] if is_series(component) else component['patch']


def component_name(component: dict[str, Any]) -> str:
    """Stable short name: the patch stem, or the series directory name."""
    if is_series(component):
        return Path(component['series']).parent.name
    return Path(component['patch']).stem


def combined_path(component: dict[str, Any]) -> str:
    """Where the single combined patch lives (or lived, before a split).

    prepare.py records the last applied text under this file name and reads
    this path's history for earlier versions, so a checkout prepared before a
    component moved to a series still upgrades in place.
    """
    return 'patches/' + component_name(component) + '.patch'


def component_files(component: dict[str, Any], root: Path = ROOT) -> list[Path]:
    """Every tracked file that defines a component's changes."""
    if is_series(component):
        series = root / component['series']
        return [series, *series_entries(series)]
    return [root / component['patch']]


def component_patches(component: dict[str, Any], root: Path = ROOT) -> list[tuple[str, str]]:
    """(label, text) of each patch of a component, in apply order."""
    if is_series(component):
        return [(str(path.relative_to(root)), path.read_text())
                for path in series_entries(root / component['series'])]
    return [(component['patch'], (root / component['patch']).read_text())]


def component_patch_text(component: dict[str, Any], root: Path = ROOT) -> str:
    """The combined diff of a component from its pinned revision (unrendered)."""
    if not is_series(component):
        return (root / component['patch']).read_text()
    return compose([text for _, text in component_patches(component, root)])


def patch_text(name: str, root: Path = ROOT) -> str:
    """Combined diff by name: ``'darling'``, ``'darling.patch'`` or ``'patches/xnu.patch'``."""
    import json
    stem = Path(name).name
    stem = stem[:-len('.patch')] if stem.endswith('.patch') else stem
    manifest = json.loads((root / 'upstream/manifest.json').read_text())
    for component in manifest['components']:
        if component_name(component) == stem:
            return component_patch_text(component, root)
    raise KeyError(name)


# ---------------------------------------------------------------- parsing

def split_lines(text: str) -> list[str]:
    """Lines with their LF kept; a CR stays part of the line."""
    parts = text.split('\n')
    lines = [part + '\n' for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    lines: list[tuple[str, str]]  # (' '|'-'|'+', text including its LF if any)
    heading: str = ''             # what follows the second "@@", such as " int main(void)"


@dataclass
class FileDiff:
    path: str
    text: str                      # the section exactly as written
    kind: str = 'modify'           # 'modify' | 'new' | 'delete'
    mode: str | None = None        # file mode for new/deleted files
    index_mode: str | None = None  # mode on the index line of a modification
    old_hash: str | None = None
    new_hash: str | None = None
    hunks: list[Hunk] = field(default_factory=list)


def _hunk_lines(lines: list[str], start: int, old_len: int, new_len: int,
                label: str) -> tuple[list[tuple[str, str]], int]:
    out: list[tuple[str, str]] = []
    old = new = 0
    i = start
    while old < old_len or new < new_len or (i < len(lines) and lines[i].startswith('\\')):
        if i >= len(lines):
            raise ValueError(f'{label}: hunk ends early')
        line = lines[i]
        i += 1
        mark = line[:1]
        if mark == '\\':
            if not out:
                raise ValueError(f'{label}: "\\" marker without a line')
            prev_mark, prev = out[-1]
            out[-1] = (prev_mark, prev[:-1] if prev.endswith('\n') else prev)
            continue
        if mark == '\n' or line == '':
            mark, line = ' ', ' ' + line  # an empty context line some tools write
        if mark not in ' -+':
            raise ValueError(f'{label}: unexpected hunk line {line!r}')
        out.append((mark, line[1:]))
        old += mark in ' -'
        new += mark in ' +'
        if old > old_len or new > new_len:
            raise ValueError(f'{label}: hunk is longer than its header')
    return out, i


def parse_patch(text: str, label: str = '<patch>') -> tuple[str, list[FileDiff]]:
    """Preamble (mail headers, message) and the file sections of a patch."""
    lines = split_lines(text)
    starts = [i for i, line in enumerate(lines) if line.startswith('diff --git ')]
    preamble = ''.join(lines[:starts[0]]) if starts else text
    files = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        header = HEADER_RE.match(lines[start].rstrip('\n'))
        if not header or header.group(1) != header.group(2):
            raise ValueError(f'{label}: unsupported diff header {lines[start]!r}')
        diff = FileDiff(path=header.group(2), text='')
        i = start + 1
        while i < end and not lines[i].startswith('@@'):
            line = lines[i].rstrip('\n')
            if line.startswith('new file mode '):
                diff.kind, diff.mode = 'new', line.split()[-1]
            elif line.startswith('deleted file mode '):
                diff.kind, diff.mode = 'delete', line.split()[-1]
            elif line.startswith('index '):
                fields = line.split()
                diff.old_hash, diff.new_hash = fields[1].split('..')
                if len(fields) > 2:
                    diff.index_mode = fields[2]
            elif line.startswith(('rename ', 'copy ', 'similarity ', 'old mode ', 'new mode ',
                                  'GIT binary patch', 'Binary files ')):
                raise ValueError(f'{label}: {diff.path}: unsupported diff line {line!r}')
            i += 1
        while i < end and lines[i].startswith('@@'):
            match = HUNK_RE.match(lines[i])
            if not match:
                raise ValueError(f'{label}: bad hunk header {lines[i]!r}')
            old_len = int(match.group(2)) if match.group(2) is not None else 1
            new_len = int(match.group(4)) if match.group(4) is not None else 1
            body, i = _hunk_lines(lines, i + 1, old_len, new_len, f'{label}: {diff.path}')
            diff.hunks.append(Hunk(int(match.group(1)), old_len, int(match.group(3)), new_len, body,
                                   match.group(5).rstrip('\n')))
        # Whatever follows the last hunk (a format-patch signature) is not part of the diff.
        diff.text = ''.join(lines[start:i])
        files.append(diff)
    return preamble, files


# ---------------------------------------------------------------- composition
# A file diff becomes a list of operations over the whole file: ('=', text, n)
# keeps n lines (text is None when the diff never showed them, for n >= 1),
# ('-', text, 1) removes one and ('+', text, 1) adds one. REST stands for the
# unseen remainder of the old file. The fourth field is the heading of the
# hunk a line came from, so a composed hunk keeps its function name.

REST = ('=', None, None, '')


def to_ops(diff: FileDiff) -> list[tuple[str, str | None, int | None, str]]:
    ops: list[tuple[str, str | None, int | None, str]] = []
    position = 1
    for hunk in diff.hunks:
        first = hunk.old_start if hunk.old_len else hunk.old_start + 1
        if first < position:
            raise ValueError(f'{diff.path}: overlapping hunks')
        if first > position:
            ops.append(('=', None, first - position, ''))
        for mark, text in hunk.lines:
            ops.append(('=' if mark == ' ' else mark, text, 1, hunk.heading))
        position = first + hunk.old_len
    if diff.kind == 'modify':
        ops.append(REST)
    return ops


def compose_ops(first: list, second: list, path: str) -> list:
    """Operations from A to C, given A to B and B to C."""
    a, b = deque(first), deque(second)
    out: list = []
    while True:
        if a and a[0][0] == '-':
            out.append(a.popleft())
            continue
        if b and b[0][0] == '+':
            out.append(b.popleft())
            continue
        if not a or not b:
            break
        x, y = a[0], b[0]
        if x[2] is None and y[2] is None:
            out.append(REST)
            a.popleft(), b.popleft()
            break
        count = x[2] if y[2] is None else y[2] if x[2] is None else min(x[2], y[2])
        for queue, op in ((a, x), (b, y)):
            queue.popleft()
            if op[2] is not None and op[2] > count:
                queue.appendleft((op[0], op[1], op[2] - count, op[3]))
            elif op[2] is None:
                queue.appendleft(op)
        if x[1] is not None and y[1] is not None and x[1] != y[1]:
            raise CompositionError(f'{path}: patches disagree about a line: {x[1]!r} vs {y[1]!r}')
        if x[0] == '=' and y[0] == '=':
            out.append(('=', x[1] if x[1] is not None else y[1], count, x[3] or y[3]))
        elif x[0] == '=':                       # kept, then removed
            out.append(('-', y[1] if y[1] is not None else x[1], 1, y[3]))
        elif y[0] == '=':                       # added, then kept
            out.append(('+', x[1], 1, x[3]))
        # added, then removed: nothing
    # Leftovers past the end of one side: only the unseen remainder may stay.
    for queue, side in ((a, 'first'), (b, 'second')):
        for op in queue:
            if op is not REST and not (op[0] == '=' and op[1] is None):
                raise CompositionError(f'{path}: the {side} patch covers lines the other one does not have')
    return out


def _normalize(ops: list) -> list:
    """Removals before additions in each change, minus lines removed and re-added."""
    out: list = []
    i = 0
    while i < len(ops):
        if ops[i][0] == '=':
            out.append(ops[i])
            i += 1
            continue
        j = i
        while j < len(ops) and ops[j][0] != '=':
            j += 1
        removed = [op for op in ops[i:j] if op[0] == '-']
        added = [op for op in ops[i:j] if op[0] == '+']
        head = 0
        while head < min(len(removed), len(added)) and removed[head][1] == added[head][1]:
            head += 1
        tail = 0
        while (tail < min(len(removed), len(added)) - head
               and removed[-1 - tail][1] == added[-1 - tail][1]):
            tail += 1
        out += [('=', op[1], 1, op[3]) for op in removed[:head]]
        out += removed[head:len(removed) - tail] + added[head:len(added) - tail]
        out += [('=', op[1], 1, op[3]) for op in removed[len(removed) - tail:]]
        i = j
    return out


def _hunks(ops: list, context: int = CONTEXT) -> list[Hunk]:
    """Unified hunks from whole-file operations."""
    # Expand to single lines with their old/new numbers; unseen runs stay whole.
    rows = []  # (op, old_line, new_line) ; old/new is the 1-based line it starts at
    old = new = 1
    for op in ops:
        rows.append((op, old, new))
        if op[0] in '=-':
            old += op[2] if op[2] is not None else 0
        if op[0] in '=+':
            new += op[2] if op[2] is not None else 0
    changes = [n for n, (op, _, _) in enumerate(rows) if op[0] != '=']
    if not changes:
        return []
    groups: list[list[int]] = [[changes[0], changes[0]]]
    for n in changes[1:]:
        between = rows[groups[-1][1] + 1:n]
        if all(op[1] is not None for op, _, _ in between) and len(between) <= 2 * context:
            groups[-1][1] = n
        else:
            groups.append([n, n])
    hunks = []
    for first, last in groups:
        start = first
        while start > 0 and first - start < context and rows[start - 1][0][1] is not None:
            start -= 1
        end = last
        while end + 1 < len(rows) and end - last < context and rows[end + 1][0][1] is not None:
            end += 1
        lines = [(' ' if op[0] == '=' else op[0], op[1]) for op, _, _ in rows[start:end + 1]]
        old_len = sum(mark in ' -' for mark, _ in lines)
        new_len = sum(mark in ' +' for mark, _ in lines)
        old_first, new_first = rows[start][1], rows[start][2]
        # The function name of the hunk the first change came from.
        heading = next((op[3] for op, _, _ in rows[first:last + 1] if op[0] != '=' and op[3]), '')
        hunks.append(Hunk(old_first if old_len else old_first - 1, old_len,
                          new_first if new_len else new_first - 1, new_len, lines, heading))
    return hunks


def _context(diffs: list[FileDiff]) -> int:
    """The widest context any input hunk used, at least the git default.

    A section made with a large context (one whole-file hunk) stays that way.
    """
    widest = CONTEXT
    for diff in diffs:
        for hunk in diff.hunks:
            marks = ''.join(mark for mark, _ in hunk.lines)
            widest = max(widest, len(marks) - len(marks.lstrip(' ')), len(marks) - len(marks.rstrip(' ')))
    return widest


def _range(start: int, length: int) -> str:
    return str(start) if length == 1 else f'{start},{length}'


def format_diff(diff: FileDiff) -> str:
    out = [f'diff --git a/{diff.path} b/{diff.path}\n']
    if diff.kind == 'new':
        out.append(f'new file mode {diff.mode}\n')
    elif diff.kind == 'delete':
        out.append(f'deleted file mode {diff.mode}\n')
    if diff.old_hash and diff.new_hash:
        mode = f' {diff.index_mode}' if diff.kind == 'modify' and diff.index_mode else ''
        out.append(f'index {diff.old_hash}..{diff.new_hash}{mode}\n')
    if diff.hunks:
        out.append('--- /dev/null\n' if diff.kind == 'new' else f'--- a/{diff.path}\n')
        out.append('+++ /dev/null\n' if diff.kind == 'delete' else f'+++ b/{diff.path}\n')
    for hunk in diff.hunks:
        out.append(f'@@ -{_range(hunk.old_start, hunk.old_len)} +{_range(hunk.new_start, hunk.new_len)} @@'
                   f'{hunk.heading}\n')
        for mark, text in hunk.lines:
            out.append(mark + text)
            if not text.endswith('\n'):
                out.append('\n' + NO_NEWLINE)
    return ''.join(out)


def compose_file(diffs: list[FileDiff]) -> FileDiff | None:
    """One file's combined diff; None when the file ends where it began."""
    if len(diffs) == 1:
        return diffs[0]
    first, last = diffs[0], diffs[-1]
    ops = to_ops(first)
    for diff in diffs[1:]:
        ops = compose_ops(ops, to_ops(diff), diff.path)
    existed = first.kind != 'new'
    exists = last.kind != 'delete'
    if not existed and not exists:
        return None
    kind = 'modify' if existed and exists else 'new' if exists else 'delete'
    hunks = _hunks(_normalize(ops), _context(diffs))
    if kind == 'modify' and not hunks:
        return None
    # A new file keeps the mode it was created with; a deletion names the mode it removes.
    mode = first.mode if kind == 'new' else last.mode if kind == 'delete' else None
    index_mode = next((d.index_mode for d in reversed(diffs) if d.index_mode), None)
    result = FileDiff(path=first.path, text='', kind=kind, mode=mode, index_mode=index_mode,
                      old_hash=first.old_hash if existed else '0' * len(last.new_hash or '0000000'),
                      new_hash=last.new_hash if exists else '0' * len(first.old_hash or '0000000'),
                      hunks=hunks)
    if kind == 'new' and hunks:
        # A new file is one hunk from line 0, whatever the context grouping did.
        result.hunks = [Hunk(0, 0, 1, sum(len(h.lines) for h in hunks),
                             [line for h in hunks for line in h.lines])]
    result.text = format_diff(result)
    return result


def compose(texts: Iterable[str]) -> str:
    """The combined diff of patches applied in order, from their common base."""
    by_path: dict[str, list[FileDiff]] = {}
    for n, text in enumerate(texts):
        _, files = parse_patch(text, f'patch {n + 1}')
        for diff in files:
            by_path.setdefault(diff.path, []).append(diff)
    out = []
    for diffs in by_path.values():
        result = compose_file(diffs)
        if result is not None:
            out.append(result.text)
    return ''.join(out)
