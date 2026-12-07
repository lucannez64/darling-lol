#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Patch queue: move a component's patches to and from a Git branch (issue #397).

Like Debian's ``gbp pq``, a component's changes live as one commit per patch on
a branch ``pq/<name>`` that starts at the pinned revision:

* ``split`` builds that branch from this repository's history: one commit for
  each first-parent change to the combined ``patches/<name>.patch``, named
  after the pull request that made it.
* ``import`` builds it from the patches in ``patches/`` (a series is applied
  with ``git am``), in a worktree of the component's repository.
* ``export`` writes the branch back as ``patches/<name>/series`` plus one
  ``git format-patch`` file per commit, and checks that the series rebuilds
  the branch tree exactly.

Moving a pin is then a ``git rebase --onto <new revision>`` of that branch: the
commits upstream already has drop out as empty, and each conflict belongs to
one named change. Nothing here touches the prepared checkout's working tree:
``import`` uses a separate worktree and ``split`` writes Git objects only.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

import patchseries

ROOT = Path(__file__).resolve().parents[1]
NAME_TRAILER = 'Pq-Name'
PQ_IDENTITY = {'GIT_COMMITTER_NAME': 'darling-lol patch queue',
               'GIT_COMMITTER_EMAIL': 'pq@darling-lol.invalid'}
MERGE_RE = re.compile(r'^Merge pull request #(\d+) from [^/\s]+/(\S+)')


class QueueError(Exception):
    """A patch-queue step that cannot go on, with the reason for the user."""


def _env(index: Path | None = None, **extra: str) -> dict[str, str]:
    drop = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
            'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_PREFIX', 'GIT_NAMESPACE')
    env = {k: v for k, v in os.environ.items() if k not in drop}
    for key, value in PQ_IDENTITY.items():
        env.setdefault(key, value)
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
    env.update(extra)
    return env


def git(repo: Path, *args: str, input: str | bytes | None = None, env: dict[str, str] | None = None,
        check: bool = True, binary: bool = False) -> str | bytes:
    result = subprocess.run(['git', '-C', str(repo), *args], input=input, capture_output=True,
                            text=not binary, env=env or _env())
    if check and result.returncode:
        err = result.stderr if isinstance(result.stderr, str) else result.stderr.decode(errors='replace')
        raise QueueError(f"git {' '.join(args[:3])} failed in {repo}: {err.strip()}")
    return result.stdout


def succeeds(repo: Path, *args: str) -> bool:
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, env=_env()).returncode == 0


def slug(text: str, limit: int = 48) -> str:
    words = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')
    return (words[:limit].rstrip('-') or 'change')


def unique(name: str, taken: set[str]) -> str:
    candidate, n = name, 2
    while candidate in taken:
        candidate = f'{name}-{n}'
        n += 1
    taken.add(candidate)
    return candidate


def branch_name(component: dict[str, Any]) -> str:
    return 'pq/' + patchseries.component_name(component)


def tree_with(repo: Path, base: str, patches: Iterable[tuple[str, str]]) -> str:
    """Tree of `base` with patches applied in order, in a private index."""
    with tempfile.TemporaryDirectory(prefix='pq-index-') as tmp:
        env = _env(Path(tmp) / 'index')
        git(repo, 'read-tree', base, env=env)
        for label, text in patches:
            result = subprocess.run(['git', '-C', str(repo), 'apply', '--cached', '--whitespace=nowarn', '-'],
                                    input=text, capture_output=True, text=True, env=env)
            if result.returncode:
                raise QueueError(f'{label} does not apply: {result.stderr.strip()}')
        return str(git(repo, 'write-tree', env=env)).strip()


def _commit(repo: Path, tree: str, parent: str, message: str, author: tuple[str, str, str]) -> str:
    name, email, date = author
    env = _env(GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_AUTHOR_DATE=date,
               GIT_COMMITTER_DATE=date)
    return str(git(repo, 'commit-tree', tree, '-p', parent, '-F', '-', input=message, env=env)).strip()


# ---------------------------------------------------------------- split

def history_changes(component: dict[str, Any], ref: str = 'HEAD', root: Path = ROOT) -> list[dict[str, Any]]:
    """First-parent commits of this repository that changed the combined patch, oldest first."""
    path = patchseries.combined_path(component)
    commits = str(git(root, 'log', '--first-parent', '--reverse', '--format=%H', ref, '--', path)).split()
    changes = []
    for commit in commits:
        parents = str(git(root, 'rev-list', '--parents', '-n1', commit)).split()[1:]
        subject, body = str(git(root, 'log', '-1', '--format=%s%x00%b', commit)).split('\x00', 1)
        merge = MERGE_RE.match(subject)
        author_from = parents[1] if merge and len(parents) > 1 else commit
        author = tuple(str(git(root, 'log', '-1', '--format=%an%x00%ae%x00%aI', author_from)).strip().split('\x00'))
        if merge:
            title = body.strip().splitlines()[0] if body.strip() else merge.group(2)
            name = f'pr{merge.group(1)}-' + slug(merge.group(2).split('/')[-1], 40)
            origin = f'other, darling-lol pull request #{merge.group(1)} (merged as {commit[:12]})'
        else:
            title = subject
            name = slug(subject)
            origin = f'other, darling-lol commit {commit[:12]}'
        text = git(root, 'show', f'{commit}:{path}', check=False)
        changes.append({'commit': commit, 'title': title, 'name': name, 'origin': origin,
                        'author': author, 'text': text})
    return changes


def message(title: str, origin: str, name: str, extra: str = '') -> str:
    body = f'{title}\n\n'
    if extra:
        body += extra.rstrip() + '\n\n'
    return body + f'Origin: {origin}\nForwarded: no\n{NAME_TRAILER}: {name}\n'


def split(component: dict[str, Any], repo: Path, ref: str = 'HEAD', root: Path = ROOT,
          force: bool = False) -> tuple[str, list[str]]:
    """Build pq/<name> from history; returns (tip commit, notes)."""
    base = component['revision']
    branch = branch_name(component)
    if not force and succeeds(repo, 'rev-parse', '--verify', '-q', branch):
        raise QueueError(f'{branch} already exists in {repo}; pass --force to replace it')
    notes: list[str] = []
    tip, tree = base, str(git(repo, 'rev-parse', f'{base}^{{tree}}')).strip()
    taken: set[str] = set()
    pending: list[dict[str, Any]] = []
    for change in history_changes(component, ref, root):
        pending.append(change)
        try:
            new_tree = tree_with(repo, base, [(change['commit'][:12], change['text'])]) \
                if change['text'] else str(git(repo, 'rev-parse', f'{base}^{{tree}}')).strip()
        except QueueError:
            notes.append(f"{change['commit'][:12]} ({change['title']}): patch did not apply; "
                         'folded into the next change')
            continue
        if new_tree == tree:
            pending.clear()
            continue
        last = pending[-1]
        folded = [c for c in pending[:-1]]
        extra = ''.join(f"Also carries {c['origin'].split(', ', 1)[-1]}: {c['title']}\n" for c in folded)
        name = unique(last['name'], taken)
        tip = _commit(repo, new_tree, tip, message(last['title'], last['origin'], name, extra), last['author'])
        tree = new_tree
        pending.clear()
    if pending:
        notes.append('the newest history entries never applied; the branch stops before them')
    if patchseries.is_series(component):
        if (root / component['series']).is_file():
            want = tree_with(repo, base, [('current series', patchseries.component_patch_text(component, root))])
            if want != tree:
                raise QueueError(f'{branch}: history does not rebuild {component["series"]}; '
                                 'commit or stash local edits to it first')
    else:
        current = root / component['patch']
        if current.is_file():
            want = tree_with(repo, base, [('current patch', current.read_text())])
            if want != tree:
                raise QueueError(f'{branch}: history does not rebuild the current {current.name}; '
                                 'commit or stash local edits to it first')
    git(repo, 'update-ref', f'refs/heads/{branch}', tip)
    return tip, notes


# ---------------------------------------------------------------- import

def add_worktree(repo: Path, worktree: Path, branch: str, start: str, force: bool) -> None:
    if worktree.exists() and any(worktree.iterdir()):
        raise QueueError(f'{worktree} is not empty; remove it or choose another --worktree')
    exists = succeeds(repo, 'rev-parse', '--verify', '-q', branch)
    if exists and not force:
        raise QueueError(f'{branch} already exists in {repo}; check it out with '
                         f'`git -C {repo} worktree add {worktree} {branch}` or pass --force to rebuild it')
    git(repo, 'worktree', 'add', '-B' if force else '-b', branch, str(worktree), start)


def import_queue(component: dict[str, Any], repo: Path, worktree: Path, root: Path = ROOT,
                 force: bool = False) -> str:
    """Check the component's patches out as commits on pq/<name> in a new worktree."""
    base = component['revision']
    if not succeeds(repo, 'cat-file', '-e', f'{base}^{{commit}}'):
        raise QueueError(f'{repo} lacks the pinned {base[:12]}; '
                         f'fetch it with `git -C {repo} fetch origin {base}`')
    branch = branch_name(component)
    add_worktree(repo, worktree, branch, base, force)
    if patchseries.is_series(component):
        for path in patchseries.series_entries(root / component['series']):
            result = subprocess.run(['git', '-C', str(worktree), 'am', '--keep-cr', '--quiet',
                                     '--committer-date-is-author-date', str(path)],
                                    capture_output=True, text=True, env=_env())
            if result.returncode:
                subprocess.run(['git', '-C', str(worktree), 'am', '--abort'], capture_output=True, env=_env())
                raise QueueError(f'{path.name} does not apply on {branch}: {result.stderr.strip()}')
            msg = str(git(worktree, 'log', '-1', '--format=%B'))
            if f'\n{NAME_TRAILER}:' not in '\n' + msg:
                git(worktree, 'commit', '--amend', '--quiet', '--no-edit', '--trailer',
                    f'{NAME_TRAILER}: {path.name[:-len(".patch")]}')
    else:
        text = (root / component['patch']).read_text()
        git(worktree, 'apply', '--index', '--whitespace=nowarn', '-', input=text)
        name = patchseries.component_name(component)
        git(worktree, 'commit', '--quiet', '-F', '-',
            input=message(f'{name}: darling-lol combined patch', 'other, darling-lol', name),
            env=_env(GIT_AUTHOR_NAME='darling-lol', GIT_AUTHOR_EMAIL='pq@darling-lol.invalid'))
    return str(git(worktree, 'rev-parse', 'HEAD')).strip()


# ---------------------------------------------------------------- export

SAFE_STEM_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


def validate_stem(stem: str, commit: str) -> str:
    if not SAFE_STEM_RE.fullmatch(stem) or '..' in stem:
        raise QueueError(f'{commit[:12]}: invalid {NAME_TRAILER}: {stem!r}')
    return stem


CONTEXT_FILE = 'context'
WHOLE_FILE = 1000000
SECTION_RE = re.compile(r'(?m)^diff --git a/(\S+) b/')


def context_overrides(folder: Path) -> dict[str, int]:
    """Files written with more than git's three context lines, from <series dir>/context.

    Each line is ``<path> [lines]``; without a number the section holds the
    whole file. Tests that rebuild code from the patch alone (CI has no Darling
    checkout) read these wider sections.
    """
    listing = folder / CONTEXT_FILE
    if not listing.is_file():
        return {}
    found = {}
    for raw in listing.read_text().splitlines():
        fields = raw.split('#', 1)[0].split()
        if fields:
            found[fields[0]] = int(fields[1]) if len(fields) > 1 else WHOLE_FILE
    return found


def measure_context(combined: str) -> dict[str, int]:
    """Context each section of a combined patch was written with, where wider than git's default.

    The context is at least every leading and trailing run of unchanged lines
    and half of every inner run. A wider-than-default section that is one hunk
    from line 1 is kept as the whole file.
    """
    _, files = patchseries.parse_patch(combined, 'combined patch')
    found: dict[str, int] = {}
    for diff in files:
        if diff.kind != 'modify':
            continue
        widest = 0
        for hunk in diff.hunks:
            marks = ''.join(mark for mark, _ in hunk.lines)
            runs = [len(run) for run in re.findall(' +', marks.strip(' '))]
            widest = max([widest, len(marks) - len(marks.lstrip(' ')), len(marks) - len(marks.rstrip(' ')),
                          *((run + 1) // 2 for run in runs)])
        if widest <= patchseries.CONTEXT:
            continue
        one_from_top = len(diff.hunks) == 1 and diff.hunks[0].old_start == 1
        found[diff.path] = WHOLE_FILE if one_from_top else widest
    return found


def write_context(folder: Path, overrides: dict[str, int]) -> None:
    lines = ['# Sections written with more context than git\'s default (docs/PATCH_QUEUE.md).\n']
    for path, lines_ in sorted(overrides.items()):
        lines.append(path + ('' if lines_ >= WHOLE_FILE else f' {lines_}') + '\n')
    (folder / CONTEXT_FILE).write_text(''.join(lines))


def widen(repo: Path, commit: str, mail: str, overrides: dict[str, int]) -> str:
    """Rewrite the listed files' sections of a format-patch mail with their wider context."""
    starts = [(m.start(), m.group(1)) for m in SECTION_RE.finditer(mail)]
    if not set(overrides) & {path for _, path in starts}:
        return mail
    out, last = [], 0
    for n, (start, path) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(mail)
        if path not in overrides:
            continue
        section = mail[start:end]
        wide = str(git(repo, 'diff', '--no-color', '--src-prefix=a/', '--dst-prefix=b/', '--full-index',
                       '--no-renames', f'-U{overrides[path]}', f'{commit}^', commit, '--', path))
        # Keep whatever trailed the last section (format-patch's closing blank line).
        tail = section[len(section.rstrip('\n')) + 1:] if n + 1 == len(starts) else ''
        out += [mail[last:start], wide, tail]
        last = end
    out.append(mail[last:])
    return ''.join(out)


def strip_trailer(mail: str) -> str:
    head, sep, rest = mail.partition('\ndiff --git ')
    head = re.sub(rf'(?m)^{NAME_TRAILER}: .*\n', '', head)
    return head + sep + rest


def export_single(component: dict[str, Any], repo: Path, base: str, branch: str, root: Path) -> str:
    """Write base..branch back as the component's single combined patch, in `git diff` form.

    Sections the old patch wrote with wider context (`resplice --context`) keep that width.
    """
    target = root / component['patch']
    old = target.read_text() if target.is_file() else ''
    overrides = measure_context(old) if old else {}
    # Keep the order the old patch listed its files in (sections were often appended); new files go last.
    order = {diff.path: n for n, diff in enumerate(patchseries.parse_patch(old, target.name)[1])} if old else {}
    paths = [p for p in str(git(repo, 'diff', '--name-only', '--no-renames', '-z', base, branch)).split('\0') if p]
    paths.sort(key=lambda p: order.get(p, len(order)))
    sections = []
    for path in paths:
        width = overrides.get(path, 3)
        sections.append(str(git(repo, 'diff', f'-U{width}', '--no-renames', '--no-color', '--no-ext-diff',
                                '--src-prefix=a/', '--dst-prefix=b/', base, branch, '--', path)))
    text = ''.join(sections)
    if not text:
        raise QueueError(f'{branch} has no changes left; drop the component from the manifest instead')
    if tree_with(repo, base, [('combined patch', text)]) != str(git(repo, 'rev-parse', f'{branch}^{{tree}}')).strip():
        raise QueueError(f'{branch}: the exported patch does not rebuild the branch; nothing written')
    target.write_text(text)
    return target.name


def export(component: dict[str, Any], repo: Path, base: str | None = None, branch: str | None = None,
           root: Path = ROOT, convert: bool = False) -> list[str]:
    """Write pq/<name> back as patches/<name>/series; returns the series entries."""
    base = base or component['revision']
    branch = branch or branch_name(component)
    if not succeeds(repo, 'merge-base', '--is-ancestor', base, branch):
        raise QueueError(f'{branch} does not start from {base[:12]}; pass the right --base')
    commits = str(git(repo, 'rev-list', '--reverse', '--topo-order', f'{base}..{branch}')).split()
    if str(git(repo, 'rev-list', '--merges', f'{base}..{branch}')).strip():
        raise QueueError(f'{branch} has merge commits; a patch queue must be linear')
    name = patchseries.component_name(component)
    if not patchseries.is_series(component) and not convert:
        return [export_single(component, repo, base, branch, root)]
    folder = root / 'patches' / name
    series_rel = f'patches/{name}/series'
    taken: set[str] = set()
    files: list[tuple[str, str]] = []
    if convert and not patchseries.is_series(component) and not (folder / CONTEXT_FILE).exists():
        # Keep the layout the combined patch had, so readers of its sections still match.
        measured = measure_context((root / component['patch']).read_text())
        if measured:
            folder.mkdir(parents=True, exist_ok=True)
            write_context(folder, measured)
    overrides = context_overrides(folder)
    for commit in commits:
        msg = str(git(repo, 'log', '-1', '--format=%B', commit))
        trailer = re.search(rf'(?m)^{NAME_TRAILER}: (\S+)\s*$', msg)
        stem = validate_stem(trailer.group(1), commit) if trailer else slug(msg.splitlines()[0] if msg else commit[:12])
        mail = str(git(repo, 'format-patch', '-1', '--stdout', '--zero-commit', '--no-signature',
                       '--no-stat', '--keep-subject', '--full-index', '--no-renames', '--no-color',
                       '--src-prefix=a/', '--dst-prefix=b/', commit))
        if '\ndiff --git ' not in mail:
            continue  # upstream already has it: the commit is empty
        if overrides:
            mail = widen(repo, commit, mail, overrides)
        files.append((unique(stem, taken) + '.patch', strip_trailer(mail)))
    if not files:
        raise QueueError(f'{branch} has no changes left; drop the component from the manifest instead')
    combined = patchseries.compose(text for _, text in files)
    if tree_with(repo, base, [('composed series', combined)]) != str(git(repo, 'rev-parse', f'{branch}^{{tree}}')).strip():
        raise QueueError(f'{branch}: the exported series does not rebuild the branch; nothing written')
    old = set()
    if (root / series_rel).is_file():
        old = {p.name for p in patchseries.series_entries(root / series_rel)}
    folder.mkdir(parents=True, exist_ok=True)
    for file_name, text in files:
        (folder / file_name).write_text(text)
    for stale in old - {f for f, _ in files}:
        (folder / stale).unlink(missing_ok=True)
    (folder / 'series').write_text(''.join(f + '\n' for f, _ in files))
    return [f for f, _ in files]
