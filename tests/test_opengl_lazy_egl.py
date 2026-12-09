"""OpenGL.framework defers loading /usr/lib/native/libEGL.dylib until CGL use."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

REGISTRATION_FIXTURE = r'''
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
typedef void *EGLDisplay, *EGLConfig, *EGLSurface, *CGLWindowRef;
typedef int EGLint, CGLError;
typedef unsigned EGLBoolean;
typedef void *EGLNativeDisplayType;
#define CGL_EXPORT
#define EGL_NO_DISPLAY ((EGLDisplay) 0)
#define EGL_DEFAULT_DISPLAY ((EGLNativeDisplayType) 0)
#define EGL_OPENGL_API 0x30A2
#define kCGLNoError 0
static EGLDisplay display;
static EGLConfig config;
static int num_config;
static int wayland_mode;
@STATE@
static int displays_a, displays_b, inits;
static void *native_a = &displays_a, *native_b = &displays_b;
static EGLDisplay egl_a = (EGLDisplay) 0xa, egl_b = (EGLDisplay) 0xb;
static EGLDisplay surface_owner = EGL_NO_DISPLAY, destroyed_on = EGL_NO_DISPLAY;
static void ensure_native_egl(void) {}
static EGLBoolean init(EGLDisplay d, EGLint *a, EGLint *b) { (void) d; (void) a; (void) b; ++inits; return 1; }
static EGLBoolean choose(EGLDisplay d, const EGLint *a, EGLConfig *c, EGLint n, EGLint *k) { (void) d; (void) a; (void) c; (void) n; (void) k; return 1; }
static EGLBoolean bind(unsigned api) { (void) api; return 1; }
static EGLDisplay get_display(EGLNativeDisplayType n) { (void) n; return EGL_NO_DISPLAY; }
static EGLBoolean destroy(EGLDisplay d, EGLSurface s) { (void) s; if (d != surface_owner) return 0; destroyed_on = d; return 1; }
static EGLBoolean (*p_eglInitialize)(EGLDisplay, EGLint *, EGLint *) = init;
static EGLBoolean (*p_eglChooseConfig)(EGLDisplay, const EGLint *, EGLConfig *, EGLint, EGLint *) = choose;
static EGLBoolean (*p_eglBindAPI)(unsigned) = bind;
static EGLDisplay (*p_eglGetDisplay)(EGLNativeDisplayType) = get_display;
static EGLBoolean (*p_eglDestroySurface)(EGLDisplay, EGLSurface) = destroy;
static EGLDisplay x11EGLDisplay(EGLNativeDisplayType native) { return native == native_b ? egl_b : egl_a; }
static EGLBoolean chooseDefaultConfig(EGLDisplay d, EGLConfig *out, EGLint *count, const char *where) {
    (void) where; *out = d; *count = 1; return 1;
}
static int CGSMainConnectionID(void) { return 1; }
static void *_CGSNativeDisplay(int cid) { (void) cid; return native_a; }
@FUNCTIONS@
int main(void) {
    ensureDefaultDisplay();                  /* default chosen before AppKit registers */
    assert(display == egl_a && inits == 1);
    CGLRegisterNativeDisplay(native_a);      /* the same connection keeps it */
    assert(display == egl_a && config != NULL);
    ensureDefaultDisplay();
    assert(inits == 1);
    surface_owner = egl_a;                   /* a window surface made on that default */
    CGLRegisterNativeDisplay(native_b);      /* a new connection drops the stale default */
    assert(display == EGL_NO_DISPLAY && config == NULL);
    ensureDefaultDisplay();
    assert(display == egl_b && inits == 2);
    CGLDestroyWindow((CGLWindowRef) 0x51);   /* the old surface is released on its own display */
    assert(destroyed_on == egl_a);
    wayland_mode = 1;                        /* Wayland owns the display once registered */
    CGLRegisterNativeDisplay(native_a);
    assert(display == egl_b);
    return 0;
}
'''


def opengl_patch_section():
    patch = patch_file('darling').read_text()
    start = patch.index('diff --git a/src/frameworks/OpenGL/OpenGL.c b/src/frameworks/OpenGL/OpenGL.c')
    next_diff = patch.find('\ndiff --git ', start + 1)
    return patch[start:] if next_diff == -1 else patch[start:next_diff]


def added_or_context_lines(section):
    lines = []
    for line in section.splitlines():
        if line.startswith(('+++', '---', '@@', 'diff --git', 'index ')):
            continue
        if line.startswith('-'):
            continue
        lines.append(line[1:] if line.startswith(('+', ' ')) else line)
    return '\n'.join(lines)


class OpenGLLazyEGLTests(unittest.TestCase):
    def setUp(self):
        self.section = opengl_patch_section()
        self.text = added_or_context_lines(self.section)

    def _function_body(self, signature_pattern):
        match = re.search(signature_pattern + r'\s*\{', self.text)
        self.assertIsNotNone(match, f'missing function matching {signature_pattern}')
        depth = 1
        pos = match.end()
        while pos < len(self.text) and depth > 0:
            ch = self.text[pos]
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
            pos += 1
        return self.text[match.end():pos - 1]

    def test_constructor_does_not_load_egl(self):
        # Upstream _CGLInitialize does not call ensure_native_egl(); the patch
        # must not add an eager EGL load into the constructor hunk either.
        if '_CGLInitialize' in self.text:
            body = self._function_body(r'static void _CGLInitialize\(void\)')
            self.assertNotIn('ensure_native_egl', body)
        self.assertNotIn('__attribute__((constructor))', self.section)
        source = ROOT / 'build/darling-src/src/frameworks/OpenGL/OpenGL.c'
        if source.is_file():
            src_text = source.read_text()
            match = re.search(r'static void _CGLInitialize\(void\)\s*\{([^}]*)\}', src_text)
            self.assertIsNotNone(match)
            self.assertNotIn('ensure_native_egl', match.group(1))

    def test_register_native_display_defers_egl_load(self):
        body = self._function_body(r'CGLError CGLRegisterNativeDisplay\(void \*native_display\)')
        self.assertNotIn('ensure_native_egl', body)
        self.assertNotIn('p_eglInitialize', body)
        self.assertIn('registered_native_display = native_display;', body)

    def test_ensure_default_display_uses_registered_native_display(self):
        body = self._function_body(r'static void ensureDefaultDisplay\(void\)')
        self.assertIn('ensure_native_egl();', body)
        self.assertIn('registered_native_display', body)
        self.assertIn('default_display_mutex', body)

    def _function(self, signature_pattern):
        match = re.search(signature_pattern + r'\s*\{', self.text)
        self.assertIsNotNone(match, f'missing function matching {signature_pattern}')
        return self.text[match.start():match.end()] + self._function_body(signature_pattern) + '}\n'

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_new_x11_registration_replaces_a_stale_default_display(self):
        start = self.text.index('static void *registered_native_display;')
        end = self.text.index('PTHREAD_MUTEX_INITIALIZER;', start) + len('PTHREAD_MUTEX_INITIALIZER;')
        functions = ''.join(self._function(pattern) for pattern in (
            r'CGLError CGLRegisterNativeDisplay\(void \*native_display\)',
            r'static void ensureDefaultDisplay\(void\)',
            r'CGL_EXPORT void CGLDestroyWindow\(CGLWindowRef window\)',
        ))
        fixture = (REGISTRATION_FIXTURE
                   .replace('@STATE@', self.text[start:end])
                   .replace('@FUNCTIONS@', functions))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'registration.c').write_text(fixture)
            result = subprocess.run(['cc', '-std=c11', '-pthread', str(path / 'registration.c'),
                                     '-o', str(path / 'registration')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            run = subprocess.run([str(path / 'registration')], capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_window_and_context_entry_points_initialize_or_guard_egl(self):
        get_win = self._function_body(r'CGLWindowRef CGLGetWindow\(void \*native_window\)')
        self.assertIn('ensureDefaultDisplay();', get_win)
        get_alpha = self._function_body(
            r'CGLWindowRef CGLGetWindowWithAlpha\(void \*native_window, unsigned long visual_id\)')
        self.assertIn('ensureDefaultDisplay();', get_alpha)
        destroy_win = self._function_body(r'CGL_EXPORT void CGLDestroyWindow\(CGLWindowRef window\)')
        self.assertIn('!p_eglDestroySurface', destroy_win)
        set_cur = self._function_body(r'CGLError CGLSetCurrentContext\(CGLContextObj context\)')
        self.assertLess(
            set_cur.index('if (!context && !old && !currentDisplay)'),
            set_cur.index('ensure_native_egl();'),
        )


if __name__ == '__main__':
    unittest.main()
