"""patchkit.py pq rebase: move every pin to a newer upstream Darling (#412).

The fixture is a small upstream: a Darling superproject whose tree records a
component (``src/external/lib``), and that component's tree records a nested
one (``deps/inner``), as Metal records Indium. ``lib`` carries a three-patch
series, ``inner`` a single combined patch and Darling itself a one-patch
series. The repositories are served over file://, so the tool runs exactly as
in CI: shallow fetches by commit id and file contents fetched on demand.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHKIT = ROOT / 'scripts/patchkit.py'
IDENTITY = {'GIT_AUTHOR_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
            'GIT_COMMITTER_NAME': 'Fixture', 'GIT_COMMITTER_EMAIL': 'fixture@example.invalid',
            'GIT_AUTHOR_DATE': '2026-12-01T00:00:00+00:00', 'GIT_COMMITTER_DATE': '2026-12-01T00:00:00+00:00'}


def git(repo: Path, *args: str, input: str | None = None) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(IDENTITY)
    return subprocess.run(['git', '-C', str(repo), *args], input=input, capture_output=True, text=True,
                          check=True, env=env).stdout.strip()


def lines(*items: str) -> str:
    return ''.join(item + '\n' for item in items)


class Upstream:
    """One upstream repository the fixture commits to."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir(parents=True)
        git(path, 'init', '-q', '-b', 'master')
        git(path, 'config', 'uploadpack.allowAnySHA1InWant', 'true')
        git(path, 'config', 'uploadpack.allowFilter', 'true')

    @property
    def url(self) -> str:
        return 'file://' + str(self.path)

    def commit(self, message: str, files: dict[str, str] | None = None,
               gitlinks: dict[str, str] | None = None) -> str:
        for name, text in (files or {}).items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
            git(self.path, 'add', name)
        for name, oid in (gitlinks or {}).items():
            git(self.path, 'update-index', '--add', '--cacheinfo', f'160000,{oid},{name}')
        git(self.path, 'commit', '-q', '--allow-empty', '-m', message)
        return git(self.path, 'rev-parse', 'HEAD')

    def series(self, base: str, changes: list[tuple[str, dict[str, str]]], folder: Path) -> list[str]:
        """Commit `changes` on a side branch from `base` and write them as a patch series."""
        git(self.path, 'checkout', '-q', '-B', 'work', base)
        for _, files in changes:
            self.commit('change', files)
        names = []
        folder.mkdir(parents=True, exist_ok=True)
        for (stem, _), commit in zip(changes, git(self.path, 'rev-list', '--reverse', f'{base}..work').split()):
            mail = git(self.path, 'format-patch', '-1', '--stdout', '--zero-commit', '--no-signature',
                       '--keep-subject', '--full-index', commit)
            (folder / f'{stem}.patch').write_text(mail + '\n')
            names.append(f'{stem}.patch')
        (folder / 'series').write_text(lines(*names))
        git(self.path, 'checkout', '-q', 'master')
        return names


class PqRebaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / 'darling-lol'
        (self.root / 'upstream').mkdir(parents=True)
        self.cache = self.tmp / 'cache'

        self.inner = Upstream(self.tmp / 'up/inner')
        self.i1 = self.inner.commit('inner 1', {'inner.c': lines('one', 'two', 'three')})
        self.lib = Upstream(self.tmp / 'up/lib')
        self.l1 = self.lib.commit('lib 1', {'a.c': lines('a1', 'a2', 'a3'), 'b.c': lines('b1', 'b2', 'b3'),
                                            'c.c': lines('c1', 'c2', 'c3')}, {'deps/inner': self.i1})
        self.darling = Upstream(self.tmp / 'up/darling')
        self.d1 = self.darling.commit('darling 1', {'top.c': lines('t1', 't2', 't3')},
                                      {'src/external/lib': self.l1})

        self.lib.series(self.l1, [('pr1-a', {'a.c': lines('a1', 'A2', 'a3')}),
                                  ('pr2-b', {'b.c': lines('b1', 'B2', 'b3')}),
                                  ('pr3-c', {'c.c': lines('c1', 'c2', 'C3')})], self.root / 'patches/lib')
        self.darling.series(self.d1, [('pr9-top', {'top.c': lines('t1', 'T2', 't3')})],
                            self.root / 'patches/darling')
        git(self.inner.path, 'checkout', '-q', '-B', 'work', self.i1)
        self.inner.commit('inner change', {'inner.c': lines('one', 'TWO', 'three')})
        (self.root / 'patches/inner.patch').write_text(
            git(self.inner.path, 'diff', '--full-index', self.i1, 'work') + '\n')
        git(self.inner.path, 'checkout', '-q', 'master')

        self.manifest = {
            'schema': 1, 'upstream': self.darling.url, 'revision': self.d1, 'omitted': [],
            'components': [
                {'path': '.', 'revision': self.d1, 'repository': self.darling.url,
                 'series': 'patches/darling/series', 'modified_files': 1, 'new_files': []},
                {'path': 'src/external/lib', 'revision': self.l1, 'repository': self.lib.url,
                 'series': 'patches/lib/series', 'modified_files': 3, 'new_files': []},
                {'path': 'src/external/lib/deps/inner', 'revision': self.i1, 'repository': self.inner.url,
                 'patch': 'patches/inner.patch', 'modified_files': 1, 'new_files': []},
            ]}
        self.write_manifest()

    def write_manifest(self):
        (self.root / 'upstream/manifest.json').write_text(json.dumps(self.manifest, indent=2) + '\n')

    def read_manifest(self):
        return json.loads((self.root / 'upstream/manifest.json').read_text())

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def rebase(self, darling: str, *extra: str):
        report = self.tmp / 'report.md'
        outcome = self.tmp / 'outcome.json'
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        result = subprocess.run([sys.executable, str(PATCHKIT), '--root', str(self.root), 'pq', 'rebase',
                                 '--darling', darling, '--cache', str(self.cache), '--report', str(report),
                                 '--json', str(outcome), *extra],
                                capture_output=True, text=True, env=env, timeout=120)
        data = json.loads(outcome.read_text()) if outcome.exists() else None
        return result, (report.read_text() if report.exists() else ''), data

    def upstream_moves(self, lib_files: dict[str, str], inner_files: dict[str, str] | None = None) -> str:
        i2 = self.inner.commit('inner 2', inner_files or {'other.c': lines('new')})
        l2 = self.lib.commit('lib 2', lib_files, {'deps/inner': i2})
        return self.darling.commit('darling 2', {'more.c': lines('m')}, {'src/external/lib': l2})

    def test_every_pin_moves_and_a_patch_upstream_has_is_dropped(self):
        # Upstream takes pr2-b as is, and the nested component takes inner's whole patch.
        d2 = self.upstream_moves({'b.c': lines('b1', 'B2', 'b3'), 'z.c': lines('z')},
                                 {'inner.c': lines('one', 'TWO', 'three')})
        result, report, data = self.rebase(d2)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        manifest = self.read_manifest()
        lib = git(self.darling.path, 'ls-tree', d2, 'src/external/lib').split()[2]
        self.assertEqual(manifest['revision'], d2)
        self.assertEqual([c['revision'] for c in manifest['components']], [d2, lib])
        # inner has nothing left to carry: its entry and its patch are gone
        self.assertNotIn('src/external/lib/deps/inner', [c['path'] for c in manifest['components']])
        self.assertFalse((self.root / 'patches/inner.patch').exists())
        self.assertEqual((self.root / 'patches/lib/series').read_text(), lines('pr1-a.patch', 'pr3-c.patch'))
        self.assertFalse((self.root / 'patches/lib/pr2-b.patch').exists())
        # the exported series still applies on the new revision and keeps its subject
        clone = self.tmp / 'check'
        subprocess.run(['git', 'clone', '-q', self.lib.url, str(clone)], check=True)
        git(clone, 'checkout', '-q', lib)
        for name in ('pr1-a', 'pr3-c'):
            git(clone, 'apply', str(self.root / f'patches/lib/{name}.patch'))
        self.assertEqual((clone / 'a.c').read_text(), lines('a1', 'A2', 'a3'))
        self.assertIn('Subject: change', (self.root / 'patches/lib/pr1-a.patch').read_text())
        self.assertNotIn('Pq-Name:', (self.root / 'patches/lib/pr1-a.patch').read_text())
        self.assertIn('`pr2-b`', report)
        statuses = {c['name']: c['status'] for c in data['components']}
        self.assertEqual(statuses, {'darling': 'moved', 'lib': 'moved', 'inner': 'upstreamed'})
        # a second run finds every pin already there
        again, report, _ = self.rebase(d2)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn('Every pin is already at this revision.', report)

    def test_a_conflict_writes_nothing_and_names_the_patch_and_file(self):
        d2 = self.upstream_moves({'a.c': lines('a1', 'upstream', 'a3')})
        before = self.snapshot()
        result, report, data = self.rebase(d2)
        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        self.assertEqual(self.snapshot(), before)
        lib = next(c for c in data['components'] if c['name'] == 'lib')
        self.assertEqual(lib['status'], 'conflict')
        self.assertEqual(lib['conflicts'], [{'patch': 'pr1-a', 'files': ['a.c'], 'after_conflict': False}])
        # the replay went on past the conflict
        self.assertEqual(lib['kept'], ['pr2-b', 'pr3-c'])
        self.assertIn('`pr1-a` (a.c)', report)
        self.assertIn('nothing written', report)

    def test_dry_run_and_only_never_write(self):
        d2 = self.upstream_moves({'z.c': lines('z')})
        before = self.snapshot()
        for extra in (['--dry-run'], ['--only', 'lib']):
            result, report, data = self.rebase(d2, *extra)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.snapshot(), before, extra)
        statuses = {c['name']: c['status'] for c in data['components']}
        self.assertEqual(statuses['lib'], 'moved')
        self.assertEqual(statuses['darling'], 'unchanged')   # --only lib replays lib alone

    def test_a_branch_name_resolves_on_the_remote(self):
        d2 = self.upstream_moves({'z.c': lines('z')})
        result, _, data = self.rebase('master', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(data['darling'], d2)
        # An annotated tag is its own object; the pin and the replay need the commit it names.
        git(self.darling.path, 'tag', '-a', 'v1', '-m', 'v1', d2)
        git(self.darling.path, 'tag', 'light', d2)
        for tag in ('v1', 'refs/tags/v1', 'light'):
            result, _, data = self.rebase(tag, '--dry-run')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data['darling'], d2, tag)
        result, _, _ = self.rebase('no-such-branch', '--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn("has no branch or tag 'no-such-branch'", result.stderr)

    def drop_component(self, path):
        entry = next(c for c in self.manifest['components'] if c['path'] == path)
        self.manifest['components'].remove(entry)
        self.write_manifest()

    def test_darling_without_a_patch_of_its_own_still_moves_the_others(self):
        self.drop_component('.')
        d2 = self.upstream_moves({'z.c': lines('z')})
        result, _, data = self.rebase(d2)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual({c['name']: c['status'] for c in data['components']}, {'lib': 'moved', 'inner': 'moved'})
        self.assertEqual(self.read_manifest()['revision'], d2)

    def test_a_nested_component_is_found_through_a_parent_without_patches(self):
        # As Indium in Metal once upstream has every Metal patch: relative and absolute URLs.
        self.drop_component('src/external/lib')
        for url in ('../lib', self.lib.url):
            with self.subTest(url=url):
                self.darling.commit('modules', {
                    '.gitmodules': f'[submodule "lib"]\n\tpath = src/external/lib\n\turl = {url}\n'})
                d2 = self.upstream_moves({'z.c': lines('z', url)}, {'other.c': lines('new', url)})
                result, _, data = self.rebase(d2, '--dry-run')
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                inner = next(c for c in data['components'] if c['name'] == 'inner')
                self.assertEqual((inner['status'], inner['new']),
                                 ('moved', git(self.inner.path, 'rev-parse', 'master')))

    def test_a_failed_write_puts_every_queue_and_the_manifest_back(self):
        # inner is upstreamed (its patch is deleted) and lib exported before the manifest is saved.
        self.manifest['components'].reverse()
        self.write_manifest()
        d2 = self.upstream_moves({'b.c': lines('b1', 'B2', 'b3')}, {'inner.c': lines('one', 'TWO', 'three')})
        before = self.snapshot()
        script = ('import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1])\n'
                  'import patchkit, pqrebase\n'
                  'root, cache = Path(sys.argv[2]), Path(sys.argv[3])\n'
                  'darling, outcomes = pqrebase.rebase_all(root, cache, sys.argv[4])\n'
                  'def fail(manifest, where):\n'
                  '    assert not (root / "patches/inner.patch").exists()\n'
                  '    raise PermissionError("manifest")\n'
                  'patchkit.save_manifest = fail\n'
                  'try: pqrebase.write_results(root, cache, darling, outcomes)\n'
                  'except PermissionError: sys.exit(7)\n')
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        result = subprocess.run([sys.executable, '-c', script, str(ROOT / 'scripts'), str(self.root),
                                 str(self.cache), d2], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
