"""A component's changes as one diff file, whether it is a patch or a series (issue #397).

Tests read the combined diff of a component to check what a change adds. A
component that moved to `patches/<name>/series` no longer has that file, so
`patch_file()` composes the series once per test process into a temporary
file and returns its path; a single-patch component returns its own file.
"""
import atexit
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
import patchseries  # noqa: E402
from patchseries import combined_path  # noqa: E402,F401  manifest entry -> 'patches/<name>.patch'

_cache = {}
_folder = None


def _stem(name):
    stem = Path(str(name)).name
    return stem[:-len('.patch')] if stem.endswith('.patch') else stem


def patch_text(name):
    """Combined diff of a component: 'xnu', 'xnu.patch' or 'patches/xnu.patch'."""
    return patch_file(name).read_text()


def patch_file(name):
    """Path of a file holding the combined diff of a component."""
    global _folder
    stem = _stem(name)
    real = ROOT / 'patches' / (stem + '.patch')
    if real.is_file():
        return real
    if stem not in _cache:
        if _folder is None:
            _folder = Path(tempfile.mkdtemp(prefix='darling-lol-series-'))
            atexit.register(shutil.rmtree, _folder, True)
        path = _folder / (stem + '.patch')
        path.write_text(patchseries.patch_text(stem, ROOT))
        _cache[stem] = path
    return _cache[stem]


def _skip(reason):
    import unittest
    raise unittest.SkipTest(reason)


def upstream_text(name, path):
    """`path` at the component's pinned revision ('' for a file the patches create)."""
    import json
    import subprocess
    stem = _stem(name)
    manifest = json.loads((ROOT / 'upstream/manifest.json').read_text())
    component = next(c for c in manifest['components'] if combined_path(c) == 'patches/' + stem + '.patch')
    if path in component.get('new_files', ()):
        return ''
    repo = ROOT / 'build/darling-src' / component['path']
    if not (repo / '.git').exists():
        _skip('prepared Darling sources required')
    return subprocess.check_output(['git', '-C', str(repo), 'show', component['revision'] + ':' + path]).decode()


def patched_text(name, path):
    """`path` after the component's patches."""
    import test_runtime_compatibility as sources

    class _Needs:
        skipTest = staticmethod(_skip)
    return sources.CompatibilityChecks.patched(_Needs(), _stem(name), path)


def added_text(name, path):
    """The lines the component's patches add to `path` (their own diff against the pinned file)."""
    import difflib
    diff = difflib.unified_diff(upstream_text(name, path).splitlines(), patched_text(name, path).splitlines(),
                                n=0, lineterm='')
    return '\n'.join(line[1:] for line in diff if line.startswith('+') and not line.startswith('+++'))
