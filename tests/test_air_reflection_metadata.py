"""Exercise the AIR reflection scan with synthetic LLVM metadata.

darling-lol carried its own reflection scan in Iridium::AIR::Function::analyze. #412:
upstream Indium (ecc27af9 gitlink) has airArgumentInfo and airStructMembers
(src/iridium/air.cpp), which read the same keys and keep the vertex-input location rule.
The queue commit pr412-air-reflection-key-values makes a recognized key consume its
value, as the old scan did. This test compiles upstream's two functions against
mocked LLVM calls.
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


def function(source, signature):
    start = source.index(signature)
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


PRELUDE = r'''
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>
struct Node { std::string text; uint64_t number = 0; bool isString = false; std::vector<Node*> operands; bool isInt = false; };
using LLVMValueRef = Node*;
namespace DynamicLLVM {
size_t LLVMGetMDNodeNumOperands(Node* node) { return node->operands.size(); }
void LLVMGetMDNodeOperands(Node* node, Node** output) { for (auto item : node->operands) *output++ = item; }
bool LLVMIsAMDString(Node* node) { return node->isString; }
Node* LLVMIsAConstantInt(Node* node) { return node && node->isInt ? node : nullptr; }
uint64_t LLVMConstIntGetZExtValue(Node* node) { return node->number; }
}
std::string_view llvmMDStringToStringView(Node* node) { return node->text; }
namespace Iridium {
enum class BindingType { Buffer, Texture, Sampler, VertexInput };
struct StructMemberInfo { size_t offset = 0; std::string typeName; std::string name; };
struct ArgumentInfo { BindingType type; size_t index = 0; std::string name; std::string typeName; size_t size = 0;
    size_t alignment = 0; std::vector<StructMemberInfo> members; };
}
'''

MAIN = r'''
static Node str(const char* text) { Node n; n.text = text; n.isString = true; return n; }
static Node num(uint64_t value) { Node n; n.number = value; n.isInt = true; return n; }
int main() {
    Node parameterNumber = num(0), kind = str("air.vertex_input"), locationKey = str("air.location_index");
    Node location = num(7), nameKey = str("air.arg_name"), name = str("air.location_index");
    Node flag = str("air.no_perspective"), typeKey = str("air.arg_type_name"), type = str("float4");
    Node parameter; parameter.operands = {&parameterNumber, &kind, &locationKey, &location, &nameKey, &name, &typeKey, &type, &flag};
    auto result = airArgumentInfo(&parameter);
    if (!result) return 1;
    // a value that spells a key stays a value: the name does not reset the location
    if (result->index != 7 || result->name != "air.location_index" || result->typeName != "float4") return 2;
    Node flagged; flagged.operands = {&parameterNumber, &kind, &locationKey, &location, &flag, &typeKey, &type};
    result = airArgumentInfo(&flagged);
    if (!result || result->typeName != "float4") return 5; // a flag does not swallow the key after it

    Node noLocation; noLocation.operands = {&parameterNumber, &kind, &nameKey, &name};
    if (airArgumentInfo(&noLocation)) return 3; // a vertex input needs its location

    Node bufferKind = str("air.buffer"), membersKey = str("air.struct_type_info");
    Node offset = num(16), size = num(4), count = num(0), memberType = str("float"), memberName = str("alpha");
    Node members; members.operands = {&offset, &size, &count, &memberType, &memberName};
    Node buffer; buffer.operands = {&parameterNumber, &bufferKind, &locationKey, &location, &membersKey, &members};
    result = airArgumentInfo(&buffer);
    if (!result || result->members.size() != 1 || result->members[0].offset != 16 || result->members[0].name != "alpha") return 4;
    return 0;
}
'''


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class AirReflectionMetadataTest(unittest.TestCase):
    def test_values_are_not_reinterpreted_as_keys(self):
        air = patched_text('metal--deps--indium', 'src/iridium/air.cpp')
        operands = function(air, 'static std::vector<LLVMValueRef> airParameterOperands(')
        members = function(air, 'static std::vector<Iridium::StructMemberInfo> airStructMembers(')
        info = function(air, 'static std::optional<Iridium::ArgumentInfo> airArgumentInfo(')
        source = PRELUDE + '\n'.join((operands, members, info)) + MAIN
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'air-test.cpp').write_text(source)
            build = subprocess.run(['c++', '-std=c++17', str(path / 'air-test.cpp'), '-o', str(path / 'air-test')],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(path / 'air-test')], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_flags_stand_alone(self):
        info = function(patched_text('metal--deps--indium', 'src/iridium/air.cpp'),
                        'static std::optional<Iridium::ArgumentInfo> airArgumentInfo(')
        self.assertRegex(info, re.compile(r'\} else \{\s*//[^\n]*\n\s*continue;\s*\}\s*//[^\n]*\n\s*\+\+i;'))


if __name__ == '__main__':
    unittest.main()
