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
