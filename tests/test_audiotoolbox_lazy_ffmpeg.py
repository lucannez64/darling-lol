"""AudioToolbox.framework loads native FFmpeg wrappers lazily on AudioConverter use.

#412: upstream Darling (ecc27af9 gitlink) made the FFmpeg wrappers optional
(wrap_elf OPTIONAL, FFmpegAvailability.h), but AudioToolbox still links all four
and an optional wrapper opens its host library in its constructor, so every
process that loads AudioToolbox opened host FFmpeg at startup. The darling queue
carries the lazy loader again (audiotoolbox-lazy-ffmpeg); these checks read the
patched sources.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMPL = 'src/CoreAudio/AudioToolbox/AudioConverterImpl.cpp'
CMAKE = 'src/CoreAudio/AudioToolbox/CMakeLists.txt'

LOADER_FIXTURE = r'''
#include <atomic>
#include <cassert>
#include <cstring>
#include <mutex>
#include <thread>
#include <vector>
#define HAVE_AV_FRAME_ALLOC 1
#define LIBAVCODEC_VERSION_MAJOR 61
#define AV_LOG_QUIET -8
#define RTLD_NOW 2
#define RTLD_LOCAL 4
extern "C" {
@DECLARATIONS@
}
static int opens, closes;
static const char* fail_open;
static const char* missing_symbol;
static const char* unavailable;
static int handles[3];
static int log_level;
static void* fake_dlopen(const char* path, int flags) {
    assert(flags == (RTLD_NOW | RTLD_LOCAL));
    if (fail_open && strstr(path, fail_open)) return nullptr;
    return &handles[opens++ % 3];
}
static int fake_dlclose(void*) { ++closes; return 0; }
static void fake_symbol() {}
static int available() { return 1; }
static int not_available() { return 0; }
static void set_level(int level) { log_level = level; }
static void* fake_dlsym(void*, const char* name) {
    if (missing_symbol && !strcmp(name, missing_symbol)) return nullptr;
    if (!strncmp(name, "darling_", 8))
        return reinterpret_cast<void*>(unavailable && strstr(name, unavailable) ? &not_available : &available);
    if (!strcmp(name, "av_log_set_level")) return reinterpret_cast<void*>(&set_level);
    return reinterpret_cast<void*>(&fake_symbol);
}
#define dlopen fake_dlopen
#define dlclose fake_dlclose
#define dlsym fake_dlsym
@LOADER@
int main() {
    fail_open = "libavcodec";  // A missing wrapper fails, releases the others and publishes nothing.
    assert(!ensureFfmpeg());
    assert(opens == 2 && closes == 2);
    assert(!g_ff_ready.load() && g_ff.av_strerror == nullptr);

    fail_open = nullptr;  // A wrapper without its host library fails the same way.
    unavailable = "swresample";
    opens = closes = 0;
    assert(!ensureFfmpeg());
    assert(opens == 3 && closes == 3);
    assert(!g_ff_ready.load() && g_ff.swr_alloc == nullptr);

    unavailable = nullptr;  // So does a missing symbol.
    missing_symbol = "swr_convert";
    opens = closes = 0;
    assert(!ensureFfmpeg());
    assert(opens == 3 && closes == 3);
    assert(!g_ff_ready.load() && g_ff.av_strerror == nullptr && g_ff.swr_alloc == nullptr);
    assert(log_level == 0);

    missing_symbol = nullptr;  // A later call retries; concurrent first calls load once.
    opens = closes = 0;
    std::vector<std::thread> threads;
    std::atomic<int> loaded{0};
    for (int i = 0; i < 8; ++i)
        threads.emplace_back([&] { if (ensureFfmpeg()) ++loaded; });
    for (auto& thread : threads) thread.join();
    assert(loaded == 8 && opens == 3 && closes == 0);
    assert(g_ff_ready.load() && g_ff.swr_convert != nullptr && g_ff.avcodec_open2 != nullptr);
    assert(g_ff.av_channel_layout_default != nullptr && g_ff.av_frame_alloc != nullptr);
    assert(log_level == AV_LOG_QUIET);
    assert(ensureFfmpeg() && opens == 3);
}
'''


def strip_code(text):
    '''Drops comments, string literals and `#if 0` blocks, which are never compiled.'''
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    text = re.sub(r'//[^\n]*', '', text)
    text = re.sub(r'"(\\.|[^"\\])*"', '""', text)
    out, depth, dead = [], 0, 0
    for line in text.splitlines():
        directive = line.strip()
        if dead:
            if directive.startswith('#if'):
                depth += 1
            elif directive.startswith('#endif'):
                if depth == 0:
                    dead = 0
                else:
                    depth -= 1
            elif directive.startswith(('#else', '#elif')) and depth == 0:
                dead = 0
            continue
        if directive == '#if 0':
            dead, depth = 1, 0
            continue
        out.append(line)
    return '\n'.join(out)


class AudioToolboxLazyFfmpegTests(unittest.TestCase):
    def test_audiotoolbox_cmake_drops_direct_ffmpeg_dependencies(self):
        cmake = patched_text('darling', CMAKE)
        framework = cmake[cmake.index('add_framework(AudioToolbox'):cmake.index('add_framework(AudioUnit')]
        for lib in ('avformat', 'swresample', 'avcodec', 'avutil'):
            self.assertNotRegex(framework, rf'(?m)^\s*{lib}\s*$')

    def test_audioconverter_loads_ffmpeg_lazily_with_rtld_local(self):
        impl = patched_text('darling', IMPL)
        for lib in ('libavutil', 'libavcodec', 'libswresample'):
            self.assertIn(f'dlopen("/usr/lib/native/{lib}.dylib", RTLD_NOW | RTLD_LOCAL)', impl)
        self.assertNotIn('libavformat.dylib', impl)
        self.assertIn('if (!ensureFfmpeg())', impl)
        self.assertNotIn('ffmpegCodecsAvailable()', strip_code(impl))
        for availability in ('darling_avutil_available', 'darling_avcodec_available', 'darling_swresample_available'):
            self.assertIn(f'"{availability}"', impl)

    def test_every_ffmpeg_call_goes_through_the_loaded_table(self):
        # An FFmpeg function upstream starts calling must be added to the table, or AudioToolbox fails to link.
        impl = patched_text('darling', IMPL)
        body = strip_code(impl[impl.index('// http://blinkingblip.wordpress.com/'):])
        calls = set(re.findall(r'\b((?:av|avcodec|swr)_\w+)\s*\(', body))
        redirected = set(re.findall(r'(?m)^#define ((?:av|avcodec|swr)_\w+) g_ff\.\1$', impl))
        self.assertTrue(calls)
        self.assertEqual(sorted(calls - redirected), [])
        loader = impl[impl.index('namespace {'):impl.index('} // namespace')]
        for name in redirected:
            self.assertIn(f'decltype(&::{name}) {name} = nullptr;', loader)
            self.assertIn(f'"{name}", api.{name})', loader)

    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_failed_ffmpeg_load_releases_handles_and_retries(self):
        impl = patched_text('darling', IMPL)
        loader = impl[impl.index('namespace {'):impl.index('} // namespace') + len('} // namespace')]
        self.assertNotIn('call_once', loader)
        names = sorted(set(re.findall(r'decltype\(&::(\w+)\)', loader)))
        self.assertIn('swr_convert', names)
        declarations = '\n'.join('void av_log_set_level(int);' if name == 'av_log_set_level' else f'void {name}();'
                                 for name in names)
        fixture = LOADER_FIXTURE.replace('@DECLARATIONS@', declarations).replace('@LOADER@', loader)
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
