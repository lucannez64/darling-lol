"""An unbound vertex buffer falls back to the zero buffer only when every fetch stays inside it.

darling-lol carried validateVertexBufferFallback in src/indium/render-pipeline.cpp. #412:
upstream Indium (ecc27af9 gitlink) plans the vertex input in planVertexInput
(private-include/indium/vertex-plan.private.hpp). A binding is fallbackSafe only when its
stride is zero (a constant step function, whatever its step rate, or a zero-stride layout)
and every attribute's offset plus size fits the fallback buffer, compared without overflow.
Invalid-format attributes are left out of the pipeline. updateBindings
(src/indium/render-command-encoder.cpp) prefers a null descriptor, then the fallback buffer
for a safe binding, and otherwise skips the draw. These checks run the same cases the old
patch had against upstream's planner.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

HEADERS = ('include/indium/base.hpp', 'include/indium/types.hpp', 'include/indium/vertex-descriptor.hpp',
           'private-include/indium/vertex-plan.private.hpp')

HARNESS = r'''
#include <indium/vertex-plan.private.hpp>
#include <limits>

using namespace Indium;

static int safe(const VertexDescriptor& d, size_t length) {
    auto plan = planVertexInput(d, std::nullopt, length);
    for (const auto& binding: plan.bindings) {
        if (binding.metalIndex == 29) return binding.fallbackSafe ? 1 : 0;
    }
    return -1;
}

int main() {
    VertexDescriptor d;
    d.layouts[29] = {32, VertexStepFunction::Constant, 0};
    d.layouts[30] = {16, VertexStepFunction::PerVertex, 1};
    d.attributes[0] = {VertexFormat::Float4, 48, 29};
    d.attributes[1] = {VertexFormat::Float4, 0, 30};
    if (safe(d, 64) != 1) return 1;            // constant step reads one element; the exact end fits
    d.layouts[29].stepRate = 3;                // constant stepping ignores the step rate
    if (safe(d, 64) != 1) return 7;
    if (safe(d, 63) != 0) return 2;            // the fetch crosses the buffer end
    d.attributes[0].offset = std::numeric_limits<size_t>::max();
    if (safe(d, 64) != 0) return 3;            // offset arithmetic must not wrap
    d.attributes[0].offset = 0;
    d.layouts[29] = {0, VertexStepFunction::PerVertex, 1};
    if (safe(d, 64) != 1) return 4;            // an ordinary zero-stride layout is bounded too
    d.layouts[29].stride = 1;
    if (safe(d, 64) != 0) return 5;            // advancing vertex indices cannot use a finite fallback
    d.layouts[29].stride = 0;
    d.attributes[0].format = VertexFormat::Invalid;
    if (safe(d, 64) != -1) return 6;           // an invalid attribute is not fetched at all
    return 0;
}
'''


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class VertexBufferFallbackTest(unittest.TestCase):
    def test_zero_stride_bounds_and_unsupported_fetches(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            for name in HEADERS:
                (path / name).parent.mkdir(parents=True, exist_ok=True)
                (path / name).write_text(patched_text('metal--deps--indium', name))
            (path / 'check.cpp').write_text(HARNESS)
            build = subprocess.run(['c++', '-std=c++17', '-I' + str(path / 'include'),
                                    '-I' + str(path / 'private-include'), str(path / 'check.cpp'),
                                    '-o', str(path / 'check')], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(path / 'check')], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unsafe_unbound_buffers_skip_the_draw(self):
        source = patched_text('metal--deps--indium', 'src/indium/render-command-encoder.cpp')
        body = source.split('bool Indium::PrivateRenderCommandEncoder::updateBindings()', 1)[1]
        body = body.split('\nvoid Indium::', 1)[0]
        null = body.index('_privateDevice->nullDescriptorEnabled()')
        fallback = body.index('} else if (fallbackSafe[vulkanIndex]) {')
        self.assertLess(null, fallback)
        self.assertIn('_privateDevice->fallbackBuffer()', body[fallback:])
        self.assertIn('return false;', body[fallback:])


if __name__ == '__main__':
    unittest.main()
