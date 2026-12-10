"""Write the id headers that key cached shaders, for builds of Iridium and Indium outside CMake.

Indium's translation store keys what it keeps on disk by Iridium::translatorId(),
which starts with INDIUM_TRANSLATOR_ID from <iridium-id.hpp>, and by its record
encoder's INDIUM_RECORD_ID from <record-id.hpp>. CMake writes both headers at
build time (cmake/translator-id.cmake in Indium). A build outside CMake writes
them from the sources it compiles and puts them ahead of CMake's: a header left
by an older CMake build would let a translator fix go unnoticed behind shaders
cached by the old translator.
"""
import hashlib
from pathlib import Path

FOLDERS = ('include/iridium', 'private-include/iridium', 'src/iridium')
# (header, macro, the sources it identifies), as Indium's CMakeLists.txt passes them to translator-id.cmake
HEADERS = (
    ('iridium-id.hpp', 'INDIUM_TRANSLATOR_ID', FOLDERS),
    ('record-id.hpp', 'INDIUM_RECORD_ID', ('src/indium/translation-record.cpp',
                                           'private-include/indium/translation-record.private.hpp')),
)


def source_hash(indium, sources=FOLDERS):
    """SHA-256 over the sorted 'relative path:SHA-256 of the file' lines of `sources` (files or folders)."""
    indium = Path(indium)
    names = sorted(path.relative_to(indium).as_posix() for source in sources
                   for path in ((indium / source).rglob('*') if (indium / source).is_dir() else [indium / source])
                   if path.is_file())
    if not names:
        raise SystemExit(f'No Iridium sources found to hash under {indium}')
    lines = ''.join(f'{name}:{hashlib.sha256((indium / name).read_bytes()).hexdigest()}\n'
                    for name in names)
    return hashlib.sha256(lines.encode()).hexdigest()


def write_headers(indium, folder):
    """Write both id headers into `folder` and return the include flag that puts them first.

    A header whose id has not changed is left alone, so what includes it is not rebuilt for nothing.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, macro, sources in HEADERS:
        text = f'#pragma once\n#define {macro} "{source_hash(indium, sources)}"\n'
        path = folder / name
        if not path.is_file() or path.read_text() != text:
            path.write_text(text)
    return '-I' + str(folder)
