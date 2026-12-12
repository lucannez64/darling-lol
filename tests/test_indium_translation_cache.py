"""Cached shader translations must follow the translator that made them.

darling-lol carried its own translation cache (src/indium/device.cpp) keyed by an
IRIDIUM_SOURCE_HASH identity. #412: upstream Indium (0b82f1118) replaced it with a
translation store (src/indium/translation-store.cpp) keyed by Iridium::translatorId()
(INDIUM_TRANSLATOR_ID, a hash of the Iridium sources, flags and LLVM, written at
build time by cmake/translator-id.cmake) and checked records
(src/indium/translation-record.cpp). These checks run upstream's record encoder and
check that darling-lol's builds outside CMake write the same id headers from the
sources they compile (tools/iridium_identity.py).
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RECORD_SOURCES = ('src/indium/translation-record.cpp', 'src/indium/sha256.cpp', 'src/indium/cache-files.cpp',
                  'src/indium/translation-cache.cpp')
RECORD_HEADERS = ('include/iridium/iridium.hpp', 'private-include/indium/sha256.private.hpp',
                  'private-include/indium/translation-cache.private.hpp',
                  'private-include/indium/cache-files.private.hpp',
                  'private-include/indium/translation-record.private.hpp')


def indium(path):
    return patched_text('metal--deps--indium', path)


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class TranslationCacheChecks(unittest.TestCase):
    def test_other_translators_and_damaged_entries_are_translated_again(self):
        fixture = ROOT / 'tests/fixtures/indium-translation-record.cpp'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            for name in RECORD_SOURCES + RECORD_HEADERS:
                (path / name).parent.mkdir(parents=True, exist_ok=True)
                (path / name).write_text(indium(name))
            build = subprocess.run(['c++', '-std=c++17', '-O1', '-I' + str(path / 'include'),
                                    '-I' + str(path / 'private-include'), str(fixture),
                                    *[str(path / name) for name in RECORD_SOURCES], '-o', str(path / 'check')],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(path / 'check')], capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_records_are_keyed_by_the_translator(self):
        store = indium('src/indium/translation-store.cpp')
        self.assertIn('return deriveKey(translatorId, Sha256::of(data, length));', store)
        self.assertIn('auto key = deriveKey(_translatorId, memoryKey);', store)
        self.assertIn('return Iridium::translatorId() + "+" + INDIUM_RECORD_ID', store)


class TranslatorIdentityChecks(unittest.TestCase):
    def test_concurrent_writers_never_share_a_temporary_file(self):
        files = indium('src/indium/cache-files.cpp')
        write = files[files.index('bool Indium::CacheFiles::writeFileAtomically('):]
        write = write[:write.index('\n};')]
        self.assertIn('static std::atomic<uint32_t> counter { 0 };', write)
        self.assertIn('std::to_string(getpid()) + "." + std::to_string(counter++)', write)
        self.assertIn('O_CREAT | O_EXCL', write)
        self.assertIn('rename(temporary.c_str(), path.c_str())', write)

    def test_the_identity_names_the_sources_and_the_loaded_llvm(self):
        iridium = indium('src/iridium/iridium.cpp')
        self.assertIn('#include <iridium-id.hpp>', iridium)
        self.assertIn('return std::string(INDIUM_TRANSLATOR_ID) + "-llvm" + DynamicLLVM::loadedVersion();', iridium)
        self.assertIn('std::string Iridium::DynamicLLVM::loadedVersion() {', indium('src/iridium/dynamic-llvm.cpp'))

    def test_every_build_of_iridium_hashes_the_sources_it_compiles(self):
        cmake = indium('CMakeLists.txt')
        self.assertIn('indium_generate_id(iridium INDIUM_TRANSLATOR_ID "${indium_iridium_id_header}"', cmake)
        self.assertIn('indium_generate_id(indium INDIUM_RECORD_ID "${indium_record_id_header}"', cmake)
        self.assertIn('-P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/translator-id.cmake"', cmake)
        runtime = (ROOT / 'tools/build-riot-indium-runtime.py').read_text()
        self.assertIn("generated = iridium_identity.write_headers(", runtime)
        self.assertIn("iridium_flags['CXX_INCLUDES'].insert(0, generated)", runtime)
        self.assertIn("flags['CXX_INCLUDES'].insert(0, generated)", runtime)
        self.assertNotIn('IRIDIUM_SOURCE_HASH', runtime)
        native = (ROOT / 'tools/build-riot-air-check.py').read_text()
        self.assertIn("iridium_identity.write_headers(indium, root / 'build/riot-indium-generated')", native)

    def test_the_id_headers_cover_what_cmake_hashes(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('iridium_identity', ROOT / 'tools/iridium_identity.py')
        identity = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(identity)
        cmake = indium('CMakeLists.txt')
        for folder in identity.FOLDERS:
            self.assertIn('${CMAKE_CURRENT_SOURCE_DIR}/' + folder + '/', cmake)
        record = dict((macro, sources) for _, macro, sources in identity.HEADERS)['INDIUM_RECORD_ID']
        for source in record:
            self.assertIn('${CMAKE_CURRENT_SOURCE_DIR}/' + source, cmake)
        self.assertIn('#include <record-id.hpp>', indium('src/indium/translation-store.cpp'))

    def test_the_hash_follows_content_and_names_and_rewrites_a_stale_header(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('iridium_identity', ROOT / 'tools/iridium_identity.py')
        identity = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(identity)
        with tempfile.TemporaryDirectory() as folder:
            indium = Path(folder)
            with self.assertRaises(SystemExit):
                identity.source_hash(indium)
            for name in ('include/iridium/iridium.hpp', 'private-include/iridium/air.hpp',
                         'src/iridium/air.cpp', 'src/indium/device.cpp'):
                (indium / name).parent.mkdir(parents=True, exist_ok=True)
                (indium / name).write_text(name)
            first = identity.source_hash(indium)
            self.assertRegex(first, r'^[0-9a-f]{64}$')
            (indium / 'src/indium/device.cpp').write_text('not part of the translator')
            self.assertEqual(identity.source_hash(indium), first)
            (indium / 'private-include/iridium/air.hpp').write_text('changed')
            second = identity.source_hash(indium)
            self.assertNotEqual(second, first)
            (indium / 'src/iridium/air.cpp').rename(indium / 'src/iridium/air2.cpp')
            third = identity.source_hash(indium)
            self.assertNotEqual(third, second)

            for name in ('src/indium/translation-record.cpp', 'private-include/indium/translation-record.private.hpp'):
                (indium / name).parent.mkdir(parents=True, exist_ok=True)
                (indium / name).write_text(name)
            generated = indium / 'generated'
            generated.mkdir()
            (generated / 'iridium-id.hpp').write_text('#pragma once\n#define INDIUM_TRANSLATOR_ID "' + first + '"\n')
            self.assertEqual(identity.write_headers(indium, generated), '-I' + str(generated))
            self.assertEqual((generated / 'iridium-id.hpp').read_text(),
                             '#pragma once\n#define INDIUM_TRANSLATOR_ID "' + third + '"\n')
            record = identity.source_hash(indium, identity.HEADERS[1][2])
            self.assertEqual((generated / 'record-id.hpp').read_text(),
                             '#pragma once\n#define INDIUM_RECORD_ID "' + record + '"\n')
            # an unchanged id leaves the header alone, as translator-id.cmake does
            before = (generated / 'record-id.hpp').stat().st_mtime_ns
            identity.write_headers(indium, generated)
            self.assertEqual((generated / 'record-id.hpp').stat().st_mtime_ns, before)


if __name__ == '__main__':
    unittest.main()
