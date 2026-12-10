"""Composing a patch series without the upstream source (issue #397)."""
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import patchseries  # noqa: E402

GIT = shutil.which('git')


def git_tree(repo, path, text):
    """A tree object holding `path` with `text` (None = an empty tree)."""
    env = {'GIT_INDEX_FILE': str(Path(repo) / 'index.tmp'), 'PATH': '/usr/bin:/bin'}
    subprocess.run([GIT, 'read-tree', '--empty'], cwd=repo, env=env, check=True)
    if text is not None:
        blob = subprocess.run([GIT, 'hash-object', '-w', '--stdin'], cwd=repo, input=text,
                              capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run([GIT, 'update-index', '--add', '--cacheinfo', f'100644,{blob},{path}'],
                       cwd=repo, env=env, check=True)
    return subprocess.run([GIT, 'write-tree'], cwd=repo, env=env, capture_output=True,
                          text=True, check=True).stdout.strip()


def git_diff(folder, path, before, after):
    """`git diff` of one file between two states (None = absent)."""
    repo = Path(folder) / 'repo'
    if not (repo / 'HEAD').exists():
        subprocess.run([GIT, 'init', '-q', '--bare', str(repo)], check=True)
    old, new = git_tree(repo, path, before), git_tree(repo, path, after)
    return subprocess.run([GIT, 'diff', old, new], cwd=repo, capture_output=True,
                          text=True, check=True).stdout


def apply(folder, files, patch):
    """Apply a patch to a {path: text} tree and return the resulting tree."""
    work = Path(folder) / 'apply'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    for path, text in files.items():
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(text)
    if patch:
        result = subprocess.run([GIT, 'apply', '--whitespace=nowarn', '-'], cwd=work,
                                input=patch, capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stderr + '\n' + patch)
    return {str(p.relative_to(work)): p.read_text() for p in work.rglob('*') if p.is_file()}


def mutate(rng, lines):
    lines = list(lines)
    for _ in range(rng.randint(1, 4)):
        choice = rng.random()
        at = rng.randint(0, len(lines))
        if choice < 0.35 or not lines:
            lines[at:at] = [f'new {rng.randint(0, 9)}\n' for _ in range(rng.randint(1, 3))]
        elif choice < 0.7:
            del lines[at:at + rng.randint(1, 3)]
        else:
            at = min(at, len(lines) - 1)
            lines[at] = f'changed {rng.randint(0, 9)}\n'
    return lines


def render(lines, newline=True):
    text = ''.join(lines)
    return text if newline or not text else text[:-1]


@unittest.skipUnless(GIT, 'git required')
class ComposeTests(unittest.TestCase):
    def check_chain(self, states, path='src/f.c'):
        """states: file contents (None = absent) for base, then after each patch."""
        with tempfile.TemporaryDirectory() as folder:
            patches = [git_diff(folder, path, states[i], states[i + 1]) for i in range(len(states) - 1)]
            combined = patchseries.compose(patches)
            base = {} if states[0] is None else {path: states[0]}
            want = {} if states[-1] is None else {path: states[-1]}
            self.assertEqual(apply(folder, base, combined), want, combined)
            return combined

    def test_random_chains_apply_to_the_final_file(self):
        rng = random.Random(397)
        for case in range(300):
            lines = [f'line {n} {rng.randint(0, 3)}\n' for n in range(rng.randint(0, 40))]
            states = [render(lines)]
            for _ in range(rng.randint(2, 4)):
                lines = mutate(rng, lines)
                states.append(render(lines, newline=rng.random() > 0.1))
            with self.subTest(case=case):
                self.check_chain(states)

    def test_new_file_then_edit_stays_a_new_file(self):
        combined = self.check_chain([None, 'a\nb\nc\n', 'a\nB\nc\nd\n'])
        self.assertIn('new file mode 100644', combined)
        self.assertIn('@@ -0,0 +1,4 @@', combined)

    def test_edit_then_delete_is_a_deletion(self):
        combined = self.check_chain(['a\nb\n' + ''.join(f'{n}\n' for n in range(20)), 'a\nB\n', None])
        self.assertIn('deleted file mode 100644', combined)

    def test_new_then_deleted_file_disappears(self):
        with tempfile.TemporaryDirectory() as folder:
            first = git_diff(folder, 'x.c', None, 'a\n')
            second = git_diff(folder, 'x.c', 'a\n', None)
        self.assertEqual(patchseries.compose([first, second]), '')

    def test_change_reverted_later_leaves_no_section(self):
        base = ''.join(f'{n}\n' for n in range(30))
        edited = base.replace('15\n', 'fifteen\n')
        with tempfile.TemporaryDirectory() as folder:
            patches = [git_diff(folder, 'f', base, edited), git_diff(folder, 'f', edited, base)]
        self.assertEqual(patchseries.compose(patches), '')

    def test_single_patch_section_is_kept_byte_for_byte(self):
        base = ''.join(f'{n}\n' for n in range(30))
        with tempfile.TemporaryDirectory() as folder:
            one = git_diff(folder, 'one.c', base, base.replace('3\n', 'three\n'))
            two = git_diff(folder, 'two.c', base, base.replace('9\n', 'nine\n'))
        mail = 'From: someone\nSubject: [PATCH] demo\n\nOrigin: other\n---\n'
        self.assertEqual(patchseries.compose([mail + one, mail + two + '-- \n2.47.0\n\n']), one + two)

    def test_disagreeing_patches_are_rejected(self):
        base = ''.join(f'{n}\n' for n in range(10))
        with tempfile.TemporaryDirectory() as folder:
            first = git_diff(folder, 'f', base, base.replace('4\n', 'four\n'))
            other = git_diff(folder, 'f', base, base.replace('4\n', 'FOUR\n'))
            second = git_diff(folder, 'f', base.replace('4\n', 'FOUR\n'), base)
        self.assertNotEqual(first, other)
        with self.assertRaises(patchseries.CompositionError):
            patchseries.compose([first, second])

    def test_composed_hunks_keep_function_headings_and_wide_context(self):
        base = ''.join(f'line {n}\n' for n in range(60))
        one = base.replace('line 20\n', 'line twenty\n')
        two = one.replace('line 25\n', 'line twenty-five\n')
        with tempfile.TemporaryDirectory() as folder:
            first = re.sub(r'(?m)^(@@ [^@]+ @@).*$', r'\1 int alpha(void)', git_diff(folder, 'f.c', base, one))
            second = git_diff(folder, 'f.c', one, two)
            # Written the way `resplice --context 8` writes a section.
            repo = Path(folder) / 'repo'
            old, new = git_tree(repo, 'f.c', one), git_tree(repo, 'f.c', two)
            wide = subprocess.run([GIT, 'diff', '-U8', old, new], cwd=repo, capture_output=True,
                                  text=True, check=True).stdout
        combined = patchseries.compose([first, second])
        self.assertIn('@@ int alpha(void)\n', combined)
        self.assertEqual(combined.count('\n@@ '), 1)  # 20 and 25 are close enough to share a hunk
        composed_wide = patchseries.compose([first, wide])
        self.assertIn('\n line 33\n', composed_wide)  # eight lines after the last change

    def test_mnemonic_prefixes_parse_like_a_and_b(self):
        patch = ('diff --git i/f.c w/f.c\nindex 1111111..2222222 100644\n--- i/f.c\n+++ w/f.c\n'
                 '@@ -1 +1 @@\n-a\n+b\n')
        _, files = patchseries.parse_patch(patch)
        self.assertEqual(files[0].path, 'f.c')

    def test_series_file_lists_patches_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            series = Path(folder) / 'series'
            series.write_text('# comment\nfirst.patch\n\nsecond.patch  # trailing\n')
            self.assertEqual([p.name for p in patchseries.series_entries(series)],
                             ['first.patch', 'second.patch'])
            series.write_text('../escape.patch\n')
            with self.assertRaises(ValueError):
                patchseries.series_entries(series)


class ManifestTests(unittest.TestCase):
    def test_single_patch_components_read_their_file(self):
        component = {'path': 'src/external/curl', 'patch': 'patches/curl.patch'}
        self.assertEqual(patchseries.component_name(component), 'curl')
        self.assertEqual(patchseries.combined_path(component), 'patches/curl.patch')
        self.assertEqual(patchseries.component_patch_text(component),
                         (ROOT / 'patches/curl.patch').read_text())

    def test_series_components_keep_the_combined_name(self):
        component = {'path': '.', 'series': 'patches/darling/series'}
        self.assertEqual(patchseries.component_name(component), 'darling')
        self.assertEqual(patchseries.combined_path(component), 'patches/darling.patch')

    def test_patch_text_finds_every_manifest_component(self):
        self.assertEqual(patchseries.patch_text('curl.patch'), (ROOT / 'patches/curl.patch').read_text())
        self.assertEqual(patchseries.patch_text('patches/curl.patch'), patchseries.patch_text('curl'))


if __name__ == '__main__':
    unittest.main()
