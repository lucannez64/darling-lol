"""Blit operands must live until the command buffer completes.

Metal retains the buffers and textures a blit uses, so callers may release them right after encoding. Indium has to
hold them too, or the GPU copies from or into memory that was already freed.

#412: upstream Indium (0b82f1118) carries this. A buffer operand goes to
PrivateCommandBuffer::retainResource; a texture operand goes to the encoder's
_readOnlyTextures/_readWriteTextures, and the command buffer keeps its encoders
(_commandEncoders) until retire(), when the GPU is done.
"""
import re
import unittest
import test_runtime_compatibility as sources

PATH = 'src/indium/blit-command-encoder.cpp'
OPERAND = re.compile(r'const std::shared_ptr<(Buffer|Texture)>& (\w+)')


class BlitKeepAlive(unittest.TestCase):
    @staticmethod
    def body(source, opening):
        depth, end = 1, opening + 1
        while depth:
            depth += (source[end] == '{') - (source[end] == '}')
            end += 1
        return source[opening:end]

    def methods(self):
        source = sources.CompatibilityChecks.patched(self, 'metal--deps--indium', PATH)
        found = []
        for match in re.finditer(r'^void Indium::PrivateBlitCommandEncoder::(\w+)\(([^)]*)\)\s*\{', source, re.M):
            body = self.body(source, match.end() - 1)
            found.append((match.group(1), OPERAND.findall(match.group(2)), body))
        return found

    def test_every_operand_is_held(self):
        # methods that only forward to another copy() are covered by the one that records the command
        recording = [(name, operands, body) for name, operands, body in self.methods() if operands and 'vkCmd' in body]
        self.assertGreaterEqual(len(recording), 6)
        for name, operands, body in recording:
            for kind, operand in operands:
                with self.subTest(method=name, operand=operand):
                    if kind == 'Buffer':
                        self.assertRegex(body, rf'auto (\w+) = std::dynamic_pointer_cast<\w+>\({operand}\);'
                                               rf'\s*cmdbuf->retainResource\(\1\);')
                    else:
                        self.assertRegex(body, rf'_read(?:Only|Write)Textures\.push_back\({operand}\);')

    def test_encoders_and_retained_resources_live_until_retire(self):
        buffer = sources.CompatibilityChecks.patched(self, 'metal--deps--indium', 'src/indium/command-buffer.cpp')
        encoder = sources.CompatibilityChecks.patched(self, 'metal--deps--indium', PATH)
        self.assertIn('commandBuffer->endEncoderSegment(_readOnlyTextures, _readWriteTextures);', encoder)
        retire = buffer[buffer.index('void Indium::PrivateCommandBuffer::retire() {'):]
        retire = retire[:retire.index('\n};')]
        self.assertIn('resources.swap(_retainedResources);', retire)
        self.assertIn('encoders.swap(_commandEncoders);', retire)
        self.assertGreaterEqual(buffer.count('_commandEncoders.push_back(encoder);'), 4)

if __name__ == '__main__':
    unittest.main()
