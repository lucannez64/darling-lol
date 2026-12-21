#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Move every pin to a newer upstream Darling and carry the patch queues along (#412).

``patchkit.py pq rebase`` reads, at a Darling revision (upstream ``master`` by
default), the revision each pinned component then records: the superproject
gitlink, or the parent component's gitlink for a nested one such as Indium in
Metal. Every component's patches are rebuilt as commits on its current pin and
replayed one by one onto the new revision:

* a patch whose result equals the new revision is already upstream and is
  dropped;
* a patch that does not merge is a conflict, reported with the files it
  touches, and the replay goes on so that one run lists every conflict;
* a component left with no patch at all is removed from the manifest.

Pins only move together (``prepare.py`` requires every component at the
revision the pinned superproject records), so nothing is written unless every
component replays cleanly. The replay uses ``git merge-tree`` and
``commit-tree`` on small cached repositories (two shallow commits each, file
contents fetched only for the paths the patches touch): no Darling checkout is
needed, and the prepared one is never touched.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import patchqueue
import patchseries
from patchqueue import QueueError, git

ROOT = Path(__file__).resolve().parents[1]
GITLINK_MODE = '160000'


@dataclass
class Outcome:
    """What the replay did to one component."""
    name: str
    path: str
    old: str
    new: str
    status: str = 'unchanged'   # unchanged | moved | upstreamed | conflict
    kept: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    tip: str = ''


# ---------------------------------------------------------------- repositories

def _has_object(repo: Path, oid: str) -> bool:
    env = patchqueue._env(GIT_NO_LAZY_FETCH='1')
    return subprocess.run(['git', '-C', str(repo), 'cat-file', '-e', oid], capture_output=True,
                          env=env).returncode == 0


def cache_repo(cache: Path, name: str, url: str) -> Path:
    """A small partial repository for one component, kept between runs."""
    repo = cache / name
    if not (repo / '.git').exists():
        repo.mkdir(parents=True, exist_ok=True)
        git(repo, 'init', '-q')
        git(repo, 'remote', 'add', 'origin', url)
        git(repo, 'config', 'remote.origin.promisor', 'true')
        git(repo, 'config', 'remote.origin.partialclonefilter', 'blob:none')
    elif str(git(repo, 'remote', 'get-url', 'origin')).strip() != url:
        git(repo, 'remote', 'set-url', 'origin', url)
    return repo


def fetch_commits(repo: Path, *revisions: str) -> None:
    missing = [rev for rev in dict.fromkeys(revisions) if not _has_object(repo, rev + '^{commit}')]
    if missing:
        git(repo, 'fetch', '-q', '--no-tags', '--depth', '1', '--filter=blob:none', 'origin', *missing)


def prefetch_paths(repo: Path, revisions: list[str], paths: list[str]) -> None:
    """Fetch, in one request, the file contents the replay will read."""
    if not paths:
        return
    oids = []
    for rev in revisions:
        listing = str(git(repo, 'ls-tree', '-r', '-z', rev, '--', *paths))
        for entry in filter(None, listing.split('\0')):
            mode, kind, oid = entry.split('\t', 1)[0].split()
            if kind == 'blob':
                oids.append(oid)
    missing = [oid for oid in dict.fromkeys(oids) if not _has_object(repo, oid)]
    if missing:
        git(repo, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', '--filter=blob:none',
            '--stdin', 'origin', input=''.join(oid + '\n' for oid in missing))


def resolve_remote(url: str, ref: str) -> str:
    """A full commit id for `ref`: itself when it already is one, else what the remote's branch points at."""
    if len(ref) == 40 and all(c in '0123456789abcdef' for c in ref):
        return ref
    result = subprocess.run(['git', 'ls-remote', url, ref, ref + '^{}'], capture_output=True, text=True,
                            env=patchqueue._env())
    refs = {name: oid for oid, name in (line.split('\t') for line in result.stdout.splitlines() if line)}
    # An annotated tag lists its own object first; the commit it names is the peeled `^{}` entry.
    for name in (ref + '^{}', ref, f'refs/heads/{ref}', f'refs/tags/{ref}^{{}}', f'refs/tags/{ref}'):
        if result.returncode == 0 and name in refs:
            return refs[name]
    raise QueueError(f'{url} has no branch or tag {ref!r}; pass a full commit id')


def gitlink(repo: Path, revision: str, path: str) -> str:
    entry = str(git(repo, 'ls-tree', revision, '--', path)).strip()
    if not entry:
        raise QueueError(f'{path} is not in {revision[:12]} any more; the component was removed upstream')
    mode, kind, oid = entry.split('\t', 1)[0].split()
    if mode != GITLINK_MODE:
        raise QueueError(f'{path} at {revision[:12]} is a {kind}, not a submodule')
    return oid


# ---------------------------------------------------------------- targets

def _submodule_url(repo: Path, revision: str, path: str) -> str:
    """The URL `revision` records for the submodule at `path`; a relative one starts at the repository's own."""
    listing = str(git(repo, 'config', f'--blob={revision}:.gitmodules', '--get-regexp', r'^submodule\..*\.(path|url)$'))
    values = dict(line.split(' ', 1) for line in listing.splitlines() if ' ' in line)
    for key, value in values.items():
        url = values.get(key[:-len('path')] + 'url')
        if key.endswith('.path') and value == path and url:
            if not url.startswith(('./', '../')):
                return url
            base = str(git(repo, 'remote', 'get-url', 'origin')).strip().rstrip('/')
            for part in url.split('/'):
                if part == '..':
                    base = base.rsplit('/', 1)[0]
                elif part != '.':
                    base += '/' + part
            return base
    raise QueueError(f'{path} has no URL in .gitmodules at {revision[:12]}')


def _nested_gitlink(repo: Path, revision: str, path: str, cache: Path, where: str = '') -> str:
    """The gitlink at `path`, read through any submodule on the way that carries no patch of ours.

    `git ls-tree` does not cross a submodule: once Metal has no patch left, Indium's gitlink is
    still in Metal's tree and not in Darling's.
    """
    parts = path.split('/')
    for length in range(1, len(parts)):
        outer = '/'.join(parts[:length])
        entry = str(git(repo, 'ls-tree', revision, '--', outer)).split()
        if not entry:
            break
        if entry[0] == GITLINK_MODE:
            full = where + outer
            inner = cache_repo(cache, 'via--' + full.replace('/', '--'), _submodule_url(repo, revision, outer))
            fetch_commits(inner, entry[2])
            return _nested_gitlink(inner, entry[2], '/'.join(parts[length:]), cache, full + '/')
    return gitlink(repo, revision, path)


def plan_targets(manifest: dict[str, Any], darling: str, repos: dict[str, Path], cache: Path) -> dict[str, str]:
    """The new revision of every component, keyed by path; parents are read before their children.

    A component's gitlink is in the deepest enclosing component, else in Darling. Darling is always
    in the plan, whether or not it still has a patch (and so a manifest entry) of its own.
    """
    targets = {'.': darling}
    fetch_commits(repos['.'], darling)
    paths = [component['path'] for component in manifest['components'] if component['path'] != '.']
    for path in sorted(paths, key=lambda p: p.count('/')):
        parent = max((other for other in targets if path.startswith(other + '/')), key=len, default='.')
        relative = path if parent == '.' else path[len(parent) + 1:]
        fetch_commits(repos[parent], targets[parent])
        targets[path] = _nested_gitlink(repos[parent], targets[parent], relative, cache,
                                        '' if parent == '.' else parent + '/')
    return targets


# ---------------------------------------------------------------- queue

def _mail(repo: Path, mail: str) -> tuple[str, tuple[str, str, str]]:
    """(message, author) of a format-patch mail, as `git am` would read them.

    The patch itself is applied from the mail text: `git apply` skips the mail
    header, and the diff keeps its bytes (carriage returns included).
    """
    with tempfile.TemporaryDirectory(prefix='pq-mail-') as tmp:
        msg, patch = Path(tmp) / 'msg', Path(tmp) / 'patch'
        info = str(git(repo, 'mailinfo', '-k', str(msg), str(patch), input=mail))
        fields = dict(line.split(': ', 1) for line in info.splitlines() if ': ' in line)
        body = msg.read_text()
        subject = fields.get('Subject', '').strip()
        message = subject + ('\n\n' + body.strip() + '\n' if body.strip() else '\n')
        author = (fields.get('Author', 'darling-lol'), fields.get('Email', 'pq@darling-lol.invalid'),
                  fields.get('Date', '1970-01-01T00:00:00+00:00'))
        return message, author


def build_queue(component: dict[str, Any], repo: Path, root: Path) -> list[tuple[str, str]]:
    """The component's patches as commits on its pin, without a worktree: [(name, commit)]."""
    parent = component['revision']
    queue = []
    if patchseries.is_series(component):
        for path in patchseries.series_entries(root / component['series']):
            stem = path.name[:-len('.patch')]
            mail = path.read_text()
            message, author = _mail(repo, mail)
            if f'\n{patchqueue.NAME_TRAILER}:' not in '\n' + message:
                message = message.rstrip('\n') + f'\n\n{patchqueue.NAME_TRAILER}: {stem}\n'
            tree = patchqueue.tree_with(repo, parent, [(path.name, mail)])
            parent = patchqueue._commit(repo, tree, parent, message, author)
            queue.append((stem, parent))
    else:
        name = patchseries.component_name(component)
        tree = patchqueue.tree_with(repo, parent, [(component['patch'], (root / component['patch']).read_text())])
        message = patchqueue.message(f'{name}: darling-lol combined patch', 'other, darling-lol', name)
        parent = patchqueue._commit(repo, tree, parent, message,
                                    ('darling-lol', 'pq@darling-lol.invalid', '1970-01-01T00:00:00+00:00'))
        queue.append((name, parent))
    return queue


def touched_paths(component: dict[str, Any], root: Path) -> list[str]:
    paths = []
    for label, text in patchseries.component_patches(component, root):
        for diff in patchseries.parse_patch(text, label)[1]:
            paths.append(diff.path)
    return list(dict.fromkeys(paths))


def replay(repo: Path, queue: list[tuple[str, str]], old: str, new: str, outcome: Outcome) -> None:
    """Replay the queue onto `new`, filling the outcome; the tip is the last clean commit."""
    base = new
    previous = old
    for stem, commit in queue:
        result = subprocess.run(['git', '-C', str(repo), 'merge-tree', '--write-tree', '--name-only',
                                 '--no-messages', f'--merge-base={previous}', base, commit],
                                capture_output=True, text=True, env=patchqueue._env())
        previous = commit
        lines = result.stdout.splitlines()
        if result.returncode == 1:
            files = [line for line in lines[1:] if line]
            outcome.conflicts.append({'patch': stem, 'files': files,
                                      'after_conflict': bool(outcome.conflicts)})
            continue
        if result.returncode:
            raise QueueError(f'git merge-tree failed on {stem}: {result.stderr.strip()}')
        tree = lines[0]
        if tree == str(git(repo, 'rev-parse', f'{base}^{{tree}}')).strip():
            outcome.dropped.append(stem)
            continue
        name, email, date, message = str(git(repo, 'log', '-1', '--format=%an%x00%ae%x00%aI%x00%B',
                                             commit)).split('\x00', 3)
        base = patchqueue._commit(repo, tree, base, message.rstrip('\n') + '\n', (name, email, date))
        outcome.kept.append(stem)
    outcome.tip = base


# ---------------------------------------------------------------- driver

def rebase_all(root: Path, cache: Path, darling_ref: str = 'master',
               only: set[str] | None = None) -> tuple[str, list[Outcome]]:
    """Replay every component; returns the Darling revision and the outcomes. Writes nothing."""
    import patchkit
    manifest = patchkit.load_manifest(root)
    darling = resolve_remote(manifest['upstream'], darling_ref)
    repos = {'.': cache_repo(cache, 'darling', manifest['upstream'])}
    for component in manifest['components']:
        if component['path'] != '.':
            repos[component['path']] = cache_repo(cache, patchseries.component_name(component), component['repository'])
    targets = plan_targets(manifest, darling, repos, cache)
    outcomes = []
    for component in manifest['components']:
        name = patchseries.component_name(component)
        old, new = component['revision'], targets[component['path']]
        outcome = Outcome(name, component['path'], old, new)
        outcomes.append(outcome)
        if old == new or (only and name not in only):
            continue
        repo = repos[component['path']]
        fetch_commits(repo, old, new)
        prefetch_paths(repo, [old, new], touched_paths(component, root))
        queue = build_queue(component, repo, root)
        replay(repo, queue, old, new, outcome)
        if outcome.conflicts:
            outcome.status = 'conflict'
        elif not outcome.kept:
            outcome.status = 'upstreamed'
        else:
            outcome.status = 'moved'
    return darling, outcomes


def _snapshot(root: Path) -> dict[Path, bytes]:
    files = [root / 'upstream/manifest.json', *(p for p in (root / 'patches').rglob('*') if p.is_file())]
    return {path: path.read_bytes() for path in files}


def _restore(root: Path, before: dict[Path, bytes]) -> None:
    """Put back every file that differs from the snapshot; one that never changed is not touched."""
    for path in (root / 'patches').rglob('*'):
        if path.is_file() and path not in before:
            path.unlink()
    for path, data in before.items():
        if not path.is_file() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def write_results(root: Path, cache: Path, darling: str, outcomes: list[Outcome]) -> None:
    """Export the replayed queues and move every pin; only call when nothing conflicted.

    The manifest and the queues only make sense together, so a failure puts all of them back.
    """
    if any(o.status == 'conflict' for o in outcomes):
        raise QueueError('conflicts remain; nothing written')
    before = _snapshot(root)
    try:
        _publish(root, cache, darling, outcomes)
    except BaseException:
        _restore(root, before)
        raise


def _publish(root: Path, cache: Path, darling: str, outcomes: list[Outcome]) -> None:
    import patchkit
    manifest = patchkit.load_manifest(root)
    by_path = {o.path: o for o in outcomes}
    kept_components = []
    for component in manifest['components']:
        outcome = by_path[component['path']]
        if outcome.status == 'unchanged' and component['revision'] == outcome.new:
            kept_components.append(component)
            continue
        if outcome.status == 'upstreamed':
            for path in patchseries.component_files(component, root):
                path.unlink(missing_ok=True)
            if patchseries.is_series(component):
                folder = (root / component['series']).parent
                (root / component['series']).unlink(missing_ok=True)
                (folder / patchqueue.CONTEXT_FILE).unlink(missing_ok=True)
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            continue
        repo = cache / patchseries.component_name(component)
        branch = 'pq-rebase/' + patchseries.component_name(component)
        git(repo, 'update-ref', f'refs/heads/{branch}', outcome.tip)
        patchqueue.export(component, repo, outcome.new, branch, root)
        component['revision'] = outcome.new
        mod, new_files = patchkit.patch_file_inventory(patchkit.combined_text(component, root) or '')
        if 'modified_files' in component:
            component['modified_files'] = mod
        if 'new_files' in component:
            component['new_files'] = new_files
        kept_components.append(component)
    manifest['components'] = kept_components
    manifest['revision'] = darling
    patchkit.save_manifest(manifest, root)


def report(darling: str, outcomes: list[Outcome]) -> str:
    """A short Markdown summary for a terminal, an issue or a pull request."""
    moved = [o for o in outcomes if o.status != 'unchanged']
    conflicts = [o for o in outcomes if o.status == 'conflict']
    lines = [f'Upstream Darling `{darling[:12]}`: '
             + (f'{len(conflicts)} component(s) conflict, nothing written.' if conflicts
                else f'{len(moved)} component(s) move, every patch replays.'), '']
    if moved:
        lines += ['| component | pin | kept | upstream now has | conflicts |', '|---|---|---:|---|---|']
        for o in moved:
            dropped = ', '.join(f'`{d}`' for d in o.dropped) or '-'
            conflicted = '; '.join(f"`{c['patch']}`{'†' if c['after_conflict'] else ''}"
                                   f" ({', '.join(c['files'][:4])}"
                                   f"{', ...' if len(c['files']) > 4 else ''})"
                                   for c in o.conflicts) or '-'
            lines.append(f'| {o.name} | `{o.old[:10]}` → `{o.new[:10]}` | {len(o.kept)} | {dropped} | {conflicted} |')
        if any(c['after_conflict'] for o in moved for c in o.conflicts):
            lines += ['', '† after an earlier conflict in the same queue: it may only depend on that one.']
    else:
        lines.append('Every pin is already at this revision.')
    return '\n'.join(lines) + '\n'


def outcomes_json(darling: str, outcomes: list[Outcome]) -> str:
    return json.dumps({'darling': darling, 'components': [asdict(o) for o in outcomes]}, indent=2) + '\n'
