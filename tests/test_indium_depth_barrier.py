"""Metal render-target barriers must flush depth writes, so effects that sample scene depth see it (issue #213).

#412: upstream Indium's memoryBarrier() flushes depth writes into attachment
access; the indium queue (pr229-render-target-shader-read) adds the shader read
that texture sampling needs.
"""
from pathlib import Path
import re
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def added(name):
    """`name` as built. #412: upstream Indium carries this change, so the whole patched file is checked."""
    return patched_text('metal--deps--indium', name)


def flags(text, prefix):
    return set(re.findall(rf'\b{prefix}[A-Z_]+_BIT\b', text))


def memory_barrier():
    """The fragment-to-fragment path of memoryBarrier(), the only one recorded with render targets."""
    encoder = added('src/indium/render-command-encoder.cpp')
    body = encoder.split('void Indium::PrivateRenderCommandEncoder::memoryBarrier(', 1)[1]
    body = body.split('\n};\n', 1)[0]
    return body.split('} else if (before == RenderStages::Fragment) {', 1)[1].split('} else {', 1)[0]


def self_dependency():
    encoder = added('src/indium/render-command-encoder.cpp')
    body = encoder.split('auto& fragment = dependencies.emplace_back();', 1)[1]
    return body.split('auto& vertex = dependencies.emplace_back();', 1)[0]


class DepthBarrierChecks(unittest.TestCase):
    def render_target_lines(self, text):
        block = text.split('if (!!(scope & BarrierScope::RenderTargets)) {', 1)[1]
        return block.split('\n\t\t}\n', 1)[0]

    def test_render_target_scope_flushes_depth_into_texture_reads(self):
        targets = self.render_target_lines(memory_barrier())
        self.assertIn('VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT', targets)
        self.assertIn('VK_ACCESS_SHADER_READ_BIT', targets)
        self.assertIn('VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT', targets)
        self.assertIn('VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT', targets)

    def test_barrier_fits_the_render_pass_self_dependency(self):
        # Vulkan: a barrier recorded inside a render pass may only use stages and access the self-dependency declares.
        barrier, dependency = memory_barrier(), self_dependency()
        self.assertLessEqual(flags(barrier, 'VK_PIPELINE_STAGE_'), flags(dependency, 'VK_PIPELINE_STAGE_'))
        self.assertLessEqual(flags(barrier, 'VK_ACCESS_'), flags(dependency, 'VK_ACCESS_'))
        self.assertIn('VK_DEPENDENCY_BY_REGION_BIT', barrier)
        self.assertIn('VK_DEPENDENCY_BY_REGION_BIT', dependency)


if __name__ == '__main__':
    unittest.main()
