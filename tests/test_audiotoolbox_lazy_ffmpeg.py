"""AudioToolbox.framework loads native FFmpeg wrappers lazily on AudioConverter use."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def darling_patch_section(relpath):
    patch = (ROOT / 'patches/darling.patch').read_text()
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

    def test_audio_runtime_builder_strips_stale_ffmpeg_link_entries(self):
        builder = (ROOT / 'tools/build-riot-audio-runtime.py').read_text()
        for lib in ('libavformat.dylib', 'libswresample.dylib', 'libavcodec.dylib', 'libavutil.dylib'):
            self.assertIn(lib, builder)


if __name__ == '__main__':
    unittest.main()
