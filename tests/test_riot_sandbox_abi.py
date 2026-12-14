"""Source-level checks for the sandbox ABI that Electron 43 / Chromium 150 uses.

Darling cannot run the guest in CI, so these checks read the patches instead:
the compiled-profile layout and the extension token signatures are the parts
Chromium depends on, and they are easy to drift back to the old placeholders.
"""
import re
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PATCH = patch_file('darling')


def added(path):
    """Lines the patch adds to one file, with the '+' marker removed."""
    text = PATCH.read_text()
    for marker in (f'diff --git i/{path} w/{path}\n', f'diff --git a/{path} b/{path}\n'):
        if marker not in text:
            continue
        section = text.split(marker, 1)[1].split('\ndiff --git ', 1)[0]
        return '\n'.join(line[1:] for line in section.splitlines()
                         if line.startswith('+') and not line.startswith('+++'))
    return ''


class SandboxABITests(unittest.TestCase):
    def test_compiled_profile_has_apple_layout(self):
        source = added('src/libsandbox/src/sandbox.c')
        struct = re.search(r'struct darling_sandbox_profile \{(.*?)\};', source, re.S)
        self.assertIsNotNone(struct, 'compiled profile struct is missing')
        fields = re.findall(r'\b\w+\s*\*?\s*(\w+);', struct.group(1))
        self.assertEqual(['builtin', 'data', 'size'], fields,
                         'Chromium reads {builtin, data, size} in that order')

    def test_compile_entry_points_take_params_and_error(self):
        header = added('src/libsandbox/include/sandbox/sandbox.h')
        for name in ('sandbox_compile_entitlements', 'sandbox_compile_file',
                     'sandbox_compile_named', 'sandbox_compile_string'):
            self.assertRegex(
                header,
                r'void\*\s*%s\([^)]*void\* params,\s*char\*\* error\)' % name,
                '%s must keep Apple\'s params/error parameters' % name)
        self.assertIn('int sandbox_apply(void* profile);', header)

    def test_extension_tokens_match_sandbox_spi(self):
        header = added('src/sandbox/sandbox.h')
        for name, second in (('sandbox_extension_issue_file', 'const char *path'),
                             ('sandbox_extension_issue_mach', 'const char *name')):
            declaration = re.search(r'([^\n]*%s\([^;]*\);)' % name, header)
            self.assertIsNotNone(declaration, name + ' is not declared')
            signature = declaration.group(1)
            self.assertTrue(signature.startswith('char *'), signature)
            self.assertIn('const char *extension_class', signature)
            self.assertIn(second, signature)
            self.assertIn('uint32_t flags', signature)
        self.assertRegex(header, r'int64_t\s+sandbox_extension_consume\(const char \*token\);')
        self.assertRegex(header, r'int\s+sandbox_extension_release\(int64_t handle\);')

    def test_extension_stubs_return_tokens_and_accept_them(self):
        source = added('src/libsandbox/src/sandbox.c')
        self.assertIn('return strdup("darling-lol-stub");', source)
        self.assertRegex(source, r'int64_t\s+sandbox_extension_consume\(const char \*token\)')
        self.assertIn('return token != NULL;', source)
        self.assertNotIn('sandbox_extension_next_token',
                         'integer token counters are not Apple ABI')


    def test_libsystem_sandbox_exports_the_same_extension_abi(self):
        # Client 143 binds these through libSystem instead of libsandbox.
        import subprocess
        import tempfile
        source = added('src/sandbox/sandbox.c')
        bodies = source[source.index('char *sandbox_extension_issue_file'):]
        program = '#include <stdint.h>\n#include <stdlib.h>\n#include <string.h>\n#include <assert.h>\n' + bodies + '\nint main(void) {\n char *file = sandbox_extension_issue_file("test", "/tmp/a", 0);\n char *mach = sandbox_extension_issue_mach("test", "service", 0);\n assert(file && mach);\n assert(sandbox_extension_consume(file) != 0);\n assert(sandbox_extension_consume(NULL) == 0);\n assert(sandbox_extension_release(1) == 0);\n free(file); free(mach);\n}\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'extension.c'
            binary = Path(folder) / 'extension'
            path.write_text(program)
            subprocess.run(['cc', '-std=gnu11', str(path), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
