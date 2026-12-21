"""Lazily built point and line pipelines must not use a render pass saved from an earlier encoder.

#412: upstream Indium (0b82f1118) carries this. A draw asks
PrivateRenderPipelineState::pipelineFor(..., _renderPass) with its own encoder's
render pass; the pipeline state builds missing pipelines under _mutex and keeps
no render pass of its own.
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


class LazyPipelineChecks(unittest.TestCase):
    def test_draws_build_missing_pipelines_with_their_own_render_pass(self):
        encoder = added('src/indium/render-command-encoder.cpp')
        calls = re.findall(r'_privatePSO->pipelineFor\(([^;]*)\);', encoder)
        self.assertTrue(calls)
        for arguments in calls:
            self.assertTrue(arguments.endswith(', _renderPass)') or arguments.endswith(', _renderPass'), arguments)

    def test_the_pipeline_state_keeps_no_render_pass(self):
        # An encoder-owned render pass dies with its encoder once the device cache is full.
        header = added('private-include/indium/render-pipeline.private.hpp')
        source = added('src/indium/render-pipeline.cpp')
        self.assertNotIn('_compatibleRenderPass', header + source)
        lazy = self.pipeline_for(source)
        self.assertIn('passClass.recipe->create(*_privateDevice, topologyClass, false, false, renderPass);', lazy)

    def test_lazy_creation_is_serialised_and_leaves_the_vertex_bindings_alone(self):
        source = added('src/indium/render-pipeline.cpp')
        lazy = self.pipeline_for(source)
        self.assertTrue(lazy.lstrip('{\n\t ').startswith('std::unique_lock lock(_mutex);'))
        self.assertNotIn('_vertexInputBindings', lazy)

    @staticmethod
    def pipeline_for(source):
        start = source.index('VkPipeline Indium::PrivateRenderPipelineState::pipelineFor(')
        body = source[source.index('{', start):]
        return body[:body.index('\n};')]


if __name__ == '__main__':
    unittest.main()
