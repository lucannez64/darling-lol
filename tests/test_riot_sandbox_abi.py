"""Checks for the sandbox ABI that Electron 43 / Chromium 150 uses.

Darling cannot run the guest in CI, so these checks read the pinned sources:
the compiled-profile layout and the extension token calls are the parts
Chromium depends on, and they are easy to drift back to placeholders.

Upstream Darling now carries all of it (7304e7f0b, 9b5f970ed, acf2ce1b0):
libsandbox compiles to an empty `{builtin, data, size}` profile and
libsystem_sandbox issues self-contained extension tokens. The Riot Client's
Electron Framework imports `sandbox_compile_string`, `sandbox_create_params`,
`sandbox_set_param`, `sandbox_free_params` and `sandbox_free_profile` from
libsandbox, and the extension calls from libSystem, so these tests compile
the two libraries' sources on the host and drive them as Chromium does.
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

LIBSANDBOX = 'src/libsandbox/src/sandbox.c'
LIBSANDBOX_HEADER = 'src/libsandbox/include/sandbox/sandbox.h'
LIBSYSTEM_SANDBOX = 'src/sandbox/sandbox.c'
LIBSYSTEM_SANDBOX_HEADER = 'src/sandbox/sandbox.h'

# What the Electron Framework in Riot Client 143 binds from libsandbox.
CLIENT_LIBSANDBOX_IMPORTS = ('sandbox_compile_string', 'sandbox_create_params',
                             'sandbox_set_param', 'sandbox_free_params',
                             'sandbox_free_profile')


def build_and_run(folder, sources, program, includes=()):
    """Compile `sources` plus `program` with cc and run the result."""
    folder = Path(folder)
    main = folder / 'main.c'
    main.write_text(program)
    binary = folder / 'program'
    command = ['cc', '-std=gnu11', '-Wall', '-Werror', '-Wno-unused-function']
    command += ['-I' + str(path) for path in includes]
    command += [str(path) for path in sources] + [str(main), '-o', str(binary)]
    subprocess.run(command, check=True, capture_output=True, text=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def function_span(source, start_marker, name):
    """Source from start_marker to the end of function `name`."""
    start = source.index(start_marker)
    body = source.index(name, start)
    end = source.index('\n}\n', body) + 3
    return source[start:end]


class SandboxABITests(unittest.TestCase):
    def test_compiled_profile_has_apple_layout(self):
        source = patched_text('darling', LIBSANDBOX)
        struct = re.search(r'struct sandbox_profile \{(.*?)\};', source, re.S)
        self.assertIsNotNone(struct, 'compiled profile struct is missing')
        fields = re.findall(r'\b\w+\s*\*?\s*(\w+);', struct.group(1))
        self.assertEqual(['builtin', 'data', 'size'], fields,
                         'Chromium reads {builtin, data, size} in that order')

    def test_compile_entry_points_take_params_and_error(self):
        header = patched_text('darling', LIBSANDBOX_HEADER)
        for name in ('sandbox_compile_entitlements', 'sandbox_compile_file',
                     'sandbox_compile_named', 'sandbox_compile_string'):
            self.assertRegex(
                header,
                r'void\*\s*%s\([^)]*void\* params,\s*char\*\* errorbuf\)' % name,
                '%s must keep Apple\'s params/error parameters' % name)
        self.assertIn('int sandbox_apply(void* profile);', header)

    def test_libsandbox_defines_what_the_client_imports(self):
        source = patched_text('darling', LIBSANDBOX)
        for name in CLIENT_LIBSANDBOX_IMPORTS:
            self.assertRegex(source, r'\n\w[\w\s\*]*\b%s\(' % name,
                             name + ' is imported from libsandbox by the client')

    def test_chromium_can_copy_compile_and_apply_a_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            stub = folder / 'darling/emulation/linux_premigration/ext'
            stub.mkdir(parents=True)
            (stub / 'for-sandbox.h').write_text(
                'int __darling_sandbox_mark_applied(void);\n')
            include = folder / 'include/sandbox'
            include.mkdir(parents=True)
            (include / 'sandbox.h').write_text(patched_text('darling', LIBSANDBOX_HEADER))
            library = folder / 'sandbox.c'
            library.write_text(patched_text('darling', LIBSANDBOX))
            program = r'''
#include <sandbox/sandbox.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
static int marked;
int __darling_sandbox_mark_applied(void) { return ++marked; }
struct profile { char *builtin; unsigned char *data; size_t size; };
int main(void) {
    void *params = sandbox_create_params();
    assert(params != NULL);
    assert(sandbox_set_param(params, "USER_HOMEDIR_AS_LITERAL", "/Users/a") == 0);
    assert(sandbox_set_param(params, NULL, "x") == -1);
    char *error = (char *)1;
    struct profile *compiled = sandbox_compile_string("(version 1)", params, &error);
    assert(compiled != NULL && error == NULL);
    assert(sandbox_compile_string("(version 1)", params, NULL) != NULL);
    /* The browser copies data/size into the message it sends the child. */
    char *copy = malloc(compiled->size + 1);
    if (compiled->size) memcpy(copy, compiled->data, compiled->size);
    struct profile child = { NULL, (unsigned char *)copy, compiled->size };
    sandbox_free_profile(compiled);
    sandbox_free_params(params);
    assert(sandbox_apply(&child) == 0);
    assert(marked == 1);
    free(copy);
    return 0;
}
'''
            result = build_and_run(folder, [library], program,
                                   includes=[folder, folder / 'include'])
        self.assertEqual(0, result.returncode, result.stderr)

    def test_extension_tokens_match_sandbox_spi(self):
        header = patched_text('darling', LIBSYSTEM_SANDBOX_HEADER)
        for name, second in (('sandbox_extension_issue_file', 'const char *path'),
                             ('sandbox_extension_issue_mach', 'const char *name')):
            declaration = re.search(r'([^\n]*%s\([^;]*\);)' % name, header)
            self.assertIsNotNone(declaration, name + ' is not declared')
            signature = declaration.group(1)
            self.assertTrue(signature.startswith('char *'), signature)
            self.assertIn('const char *extension_class', signature)
            self.assertIn(second, signature)
            self.assertIn('uint32_t flags', signature)
        self.assertRegex(header, r'int64_t\s+sandbox_extension_consume\(const char \*\w+\);')
        self.assertRegex(header, r'int\s+sandbox_extension_release\(int64_t \w+\);')

    def test_libsystem_sandbox_issues_and_consumes_tokens(self):
        # Chromium's SeatbeltExtension issues a token in the browser and the
        # sandboxed child consumes it, treating a handle above zero as success.
        source = patched_text('darling', LIBSYSTEM_SANDBOX)
        span = function_span(source, '#define SANDBOX_TOKEN_PREFIX',
                             'int sandbox_extension_release(')
        prelude = r'''
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { unsigned int val[8]; } audit_token_t;
typedef pthread_mutex_t os_unfair_lock;
#define OS_UNFAIR_LOCK_INIT PTHREAD_MUTEX_INITIALIZER
#define os_unfair_lock_lock pthread_mutex_lock
#define os_unfair_lock_unlock pthread_mutex_unlock
static bool applied;
static bool sandbox_self_applied(void) { return applied; }
'''
        program = r'''
#include <assert.h>
int main(void) {
    char *file = sandbox_extension_issue_file("com.apple.app-sandbox.read", "/tmp/a", 0);
    char *mach = sandbox_extension_issue_mach("com.apple.app-sandbox.mach", "service", 0);
    assert(file && mach && strcmp(file, mach) != 0);
    assert(sandbox_extension_issue_file(NULL, "/tmp/a", 0) == NULL && errno == EINVAL);

    /* Not sandboxed: any valid token gives handle 0, as on macOS. */
    assert(sandbox_extension_consume(file) == 0);
    assert(sandbox_extension_release(0) == 0);
    errno = 0;
    assert(sandbox_extension_consume(NULL) == -1 && errno == EINVAL);
    assert(sandbox_extension_consume("darling-lol-stub") == -1);

    /* Sandboxed child: a positive handle, shared by repeat consumes. */
    applied = true;
    int64_t handle = sandbox_extension_consume(file);
    assert(handle > 0);
    assert(sandbox_extension_consume(file) == handle);
    assert(sandbox_extension_consume(mach) > 0 && sandbox_extension_consume(mach) != handle);
    assert(sandbox_extension_release(handle) == 0);
    assert(sandbox_extension_release(handle) == 0);
    errno = 0;
    assert(sandbox_extension_release(handle) == -1 && errno == EINVAL);
    assert(sandbox_extension_release(0) == 0);
    free(file);
    free(mach);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as folder:
            result = build_and_run(folder, [], prelude + span + program)
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == '__main__':
    unittest.main()
