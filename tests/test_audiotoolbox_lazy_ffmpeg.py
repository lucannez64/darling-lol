"""AudioToolbox.framework loads native FFmpeg wrappers lazily on AudioConverter use."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

LOADER_FIXTURE = r'''
#include <atomic>
#include <cassert>
#include <cstring>
#include <mutex>
#include <thread>
#include <vector>
#define HAVE_AV_FRAME_ALLOC 1
#define RTLD_NOW 2
#define RTLD_LOCAL 4
extern "C" {
@DECLARATIONS@
}
static int opens, closes;
static const char* fail_open;
static const char* missing_symbol;
static int handles[3];
static void* fake_dlopen(const char* path, int) {
    if (fail_open && strstr(path, fail_open)) return nullptr;
    return &handles[opens++ % 3];
}
static int fake_dlclose(void*) { ++closes; return 0; }
static void fake_symbol() {}
static void* fake_dlsym(void*, const char* name) {
    if (missing_symbol && !strcmp(name, missing_symbol)) return nullptr;
    return reinterpret_cast<void*>(&fake_symbol);
}
#define dlopen fake_dlopen
#define dlclose fake_dlclose
#define dlsym fake_dlsym
@LOADER@
int main() {
    fail_open = "libavcodec";  // A missing library fails, releases the others and publishes nothing.
    assert(!ensureFfmpeg());
    assert(opens == 2 && closes == 2);
    assert(!g_ff_ready.load() && g_ff.av_strerror == nullptr);

    fail_open = nullptr;  // A missing symbol fails the same way.
    missing_symbol = "swr_convert";
    opens = closes = 0;
    assert(!ensureFfmpeg());
    assert(opens == 3 && closes == 3);
    assert(!g_ff_ready.load() && g_ff.av_strerror == nullptr && g_ff.swr_alloc == nullptr);

    missing_symbol = nullptr;  // A later call retries; concurrent first calls load once.
    opens = closes = 0;
    std::vector<std::thread> threads;
    std::atomic<int> loaded{0};
    for (int i = 0; i < 8; ++i)
        threads.emplace_back([&] { if (ensureFfmpeg()) ++loaded; });
    for (auto& thread : threads) thread.join();
    assert(loaded == 8 && opens == 3 && closes == 0);
    assert(g_ff_ready.load() && g_ff.swr_convert != nullptr && g_ff.avcodec_open2 != nullptr);
    assert(ensureFfmpeg() && opens == 3);
}
'''


def darling_patch_section(relpath):
    patch = patch_file('darling').read_text()
    header = f'diff --git a/{relpath} b/{relpath}'
    start = patch.index(header)
    next_diff = patch.find('\ndiff --git ', start + 1)
    return patch[start:] if next_diff == -1 else patch[start:next_diff]


class AudioToolboxLazyFfmpegTests(unittest.TestCase):
    def test_audiotoolbox_cmake_drops_direct_ffmpeg_dependencies(self):
        section = darling_patch_section('src/CoreAudio/AudioToolbox/CMakeLists.txt')
        for lib in ('avformat', 'swresample', 'avcodec', 'avutil'):
            self.assertIn(f'-\t\t{lib}', section)

    def test_audioconverter_loads_ffmpeg_lazily_with_rtld_local(self):
        section = darling_patch_section('src/CoreAudio/AudioToolbox/AudioConverterImpl.cpp')
        self.assertIn('dlopen("/usr/lib/native/libavutil.dylib", RTLD_NOW | RTLD_LOCAL)', section)
        self.assertIn('dlopen("/usr/lib/native/libavcodec.dylib", RTLD_NOW | RTLD_LOCAL)', section)
        self.assertIn('dlopen("/usr/lib/native/libswresample.dylib", RTLD_NOW | RTLD_LOCAL)', section)
        self.assertNotIn('libavformat.dylib', section)
        self.assertIn('if (!ensureFfmpeg())', section)

    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_failed_ffmpeg_load_releases_handles_and_retries(self):
        section = darling_patch_section('src/CoreAudio/AudioToolbox/AudioConverterImpl.cpp')
        added = '\n'.join(line[1:] for line in section.splitlines()
                          if line.startswith('+') and not line.startswith('+++'))
        loader = added[added.index('namespace {'):added.index('} // namespace') + len('} // namespace')]
        self.assertNotIn('call_once', loader)
        names = sorted(set(re.findall(r'decltype\(&::(\w+)\)', loader)))
        self.assertIn('swr_convert', names)
        fixture = (LOADER_FIXTURE
                   .replace('@DECLARATIONS@', '\n'.join(f'void {name}();' for name in names))
                   .replace('@LOADER@', loader))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'loader.cpp').write_text(fixture)
            result = subprocess.run(['c++', '-std=c++17', '-pthread', str(path / 'loader.cpp'),
                                     '-o', str(path / 'loader')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(path / 'loader')], check=True, timeout=10)

    def test_audio_runtime_builder_strips_stale_ffmpeg_link_entries(self):
        builder = (ROOT / 'tools/build-riot-audio-runtime.py').read_text()
        for lib in ('libavformat.dylib', 'libswresample.dylib', 'libavcodec.dylib', 'libavutil.dylib'):
            self.assertIn(lib, builder)


if __name__ == '__main__':
    unittest.main()
