"""AudioConverterDispose() frees only converters that AudioConverterNew() handed out.

Upstream Darling (ecc27af9 gitlink) deletes whatever pointer it is given, so a
second dispose of the same converter, or a foreign handle, frees memory twice.
The darling queue keeps a set of live converters
(audiotoolbox-converter-dispose-check). The test compiles the patched
New/Dispose pair against a stand-in converter and counts the deletions.
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

SOURCE = 'src/CoreAudio/AudioToolbox/AudioConverter.cpp'

FIXTURE = r'''
#include <cassert>
typedef int OSStatus;
enum { noErr = 0, paramErr = -50 };
struct AudioStreamBasicDescription { int unused; };
static int deleted;
struct AudioConverter {
    ~AudioConverter() { ++deleted; }
    static OSStatus create(const AudioStreamBasicDescription*, const AudioStreamBasicDescription*, AudioConverter** out) {
        *out = new AudioConverter;
        return noErr;
    }
};
typedef struct OpaqueAudioConverter* AudioConverterRef;
@CODE@
int main() {
    AudioStreamBasicDescription format{};
    AudioConverterRef first = nullptr, second = nullptr;
    assert(AudioConverterNew(&format, &format, &first) == noErr && first);
    assert(AudioConverterNew(&format, &format, &second) == noErr && second);
    assert(AudioConverterDispose(nullptr) == paramErr);
    int foreign;
    assert(AudioConverterDispose(reinterpret_cast<AudioConverterRef>(&foreign)) == paramErr);
    assert(deleted == 0);
    assert(AudioConverterDispose(first) == noErr && deleted == 1);
    assert(AudioConverterDispose(first) == paramErr && deleted == 1);  // a second dispose
    assert(AudioConverterDispose(second) == noErr && deleted == 2);
}
'''


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class AudioConverterDisposeTests(unittest.TestCase):
    def test_only_live_converters_are_deleted(self):
        source = patched_text('darling', SOURCE)
        start = source.index('static std::mutex converterMutex;')
        new = source[source.index('OSStatus AudioConverterNew('):]
        new = new[:new.index('\n}\n') + 3]
        dispose = source[source.index('OSStatus AudioConverterDispose('):]
        dispose = dispose[:dispose.index('\n}\n') + 3]
        state = source[start:source.index('OSStatus AudioConverterNew(')]
        code = '#include <mutex>\n#include <unordered_set>\n' + state + new + dispose
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'dispose.cpp').write_text(FIXTURE.replace('@CODE@', code))
            build = subprocess.run(['c++', '-std=c++17', str(path / 'dispose.cpp'), '-o', str(path / 'dispose')],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            subprocess.run([str(path / 'dispose')], check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
