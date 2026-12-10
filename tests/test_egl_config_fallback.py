"""#253: CGL must find an X11 window config when EGL has no GLES1 configs.

darling-lol #248 (34e1ffe) retried the default config query with an OpenGL
window config when EGL had no GLES1 configs. Upstream darling (ecc27af9) asks
for EGL_OPENGL_BIT in every config query it makes for a window-system display
(choose_config in src/frameworks/OpenGL/OpenGL.c), so the retry is gone;
darling-lol keeps the one stderr line that says what the host EGL offers when
no config fits (pr248-egl-no-config-log).

The host harness compiles the shipped config choice against the host libEGL
and an X11 display, with eglChooseConfig wrapped to act like a Mesa built
with -Dgles1=disabled. It never starts Darling.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import test_runtime_compatibility as runtime

PATH = 'src/frameworks/OpenGL/OpenGL.c'


def source():
    return runtime.CompatibilityChecks().patched('darling', PATH)


class EGLConfigFallbackText(unittest.TestCase):
    def test_every_window_system_query_asks_for_opengl(self):
        text = source()
        chooser = runtime.function(text, 'choose_config')
        tiers = re.findall(r'EGLint const attrs_\w+\[\] = \{(.*?)\};', chooser, re.S)
        self.assertEqual(len(tiers), 3)
        for tier in tiers:
            self.assertIn('EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT', tier)
            self.assertIn('EGL_SURFACE_TYPE, surface_type', tier)
        registered = runtime.function(text, 'choose_registered_config')
        self.assertIn('EGL_WINDOW_BIT | EGL_PBUFFER_BIT', registered)
        self.assertIn('choose_config(dpy, EGL_WINDOW_BIT, 1,', registered)
        for caller in ('register_native_display', 'getCGLDisplay'):
            body = runtime.function(text, caller)
            self.assertIn('choose_registered_config(', body, caller)
            failure = body[body.index('choose_registered_config('):]
            failure = failure[:failure.index('return')]
            self.assertIn('log_no_egl_config(', failure, caller)
        table = text[text.index('#define CGL_EGL_FUNCTIONS(X)'):]
        table = table[:table.index('\n\n')]
        for symbol in ('eglGetConfigs', 'eglQueryString', 'eglGetError'):
            self.assertIn('X(%s)' % symbol, table)

    def test_failure_line_names_what_steers_egl(self):
        log = runtime.function(source(), 'log_no_egl_config')
        for needle in ('EGL_VENDOR', 'EGL_VERSION', 'EGL_CLIENT_APIS', 'eglGetConfigs=',
                       'EGL_PLATFORM', '__EGL_VENDOR_LIBRARY_FILENAMES', 'LIBGL_ALWAYS_SOFTWARE',
                       'MESA_LOADER_DRIVER_OVERRIDE', 'DISPLAY'):
            self.assertIn(needle, log)


HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>

static EGLBoolean (*p_eglChooseConfig)(EGLDisplay, const EGLint *, EGLConfig *, EGLint, EGLint *);
static EGLBoolean (*p_eglGetConfigAttrib)(EGLDisplay, EGLConfig, EGLint, EGLint *);
static EGLBoolean (*p_eglGetConfigs)(EGLDisplay, EGLConfig *, EGLint, EGLint *);
static const char *(*p_eglQueryString)(EGLDisplay, EGLint);
static EGLint (*p_eglGetError)(void);

/* mode 0: host EGL as is; 1: no GLES1 configs (a query without
 * RENDERABLE_TYPE matches nothing); 2: no configs match at all. */
static int mode;
static EGLBoolean chooseShim(EGLDisplay d, const EGLint *attrs, EGLConfig *out, EGLint size, EGLint *count) {
    int renderable = 0;
    for (const EGLint *a = attrs; a && *a != EGL_NONE; a += 2)
        renderable |= a[0] == EGL_RENDERABLE_TYPE;
    if (mode == 2 || (mode == 1 && !renderable)) { *count = 0; return EGL_TRUE; }
    return eglChooseConfig(d, attrs, out, size, count);
}

SHIPPED

int main(int argc, char **argv) {
    (void) argc;
    mode = atoi(argv[1]);
    p_eglChooseConfig = chooseShim;
    p_eglGetConfigAttrib = eglGetConfigAttrib;
    p_eglGetConfigs = eglGetConfigs;
    p_eglQueryString = eglQueryString;
    p_eglGetError = eglGetError;
    Display *x = XOpenDisplay(NULL);
    if (!x) return 77;
    /* Same display call as register_native_display() on the X11 platform. */
    EGLDisplay d = eglGetPlatformDisplay(EGL_PLATFORM_X11_KHR, x, NULL);
    if (d == EGL_NO_DISPLAY || !eglInitialize(d, NULL, NULL)) return 77;

    EGLConfig cfg = NULL; int n = 0;
    EGLBoolean ok = choose_registered_config(d, &cfg, &n);
    if (!ok) log_no_egl_config(d, "harness");
    if (mode == 2) { printf("result ok=%d n=%d\n", ok, n); return ok ? 1 : 0; }
    if (!ok || n < 1 || !cfg) { printf("no config\n"); return 1; }
    /* What cocotron does with it: CGLGetWindow + CGLCreateContext + attach. */
    EGLint visual = 0;
    eglGetConfigAttrib(d, cfg, EGL_NATIVE_VISUAL_ID, &visual);
    XVisualInfo tmpl; memset(&tmpl, 0, sizeof tmpl); tmpl.visualid = visual;
    int nv = 0; XVisualInfo *vi = XGetVisualInfo(x, VisualIDMask, &tmpl, &nv);
    if (!vi) { printf("config has no X visual\n"); return 1; }
    XSetWindowAttributes swa; memset(&swa, 0, sizeof swa);
    swa.colormap = XCreateColormap(x, DefaultRootWindow(x), vi->visual, AllocNone);
    Window w = XCreateWindow(x, DefaultRootWindow(x), 0, 0, 32, 32, 0, vi->depth, InputOutput,
                             vi->visual, CWColormap | CWBorderPixel, &swa);
    EGLSurface s = eglCreateWindowSurface(d, cfg, (EGLNativeWindowType) w, NULL);
    if (s == EGL_NO_SURFACE) { printf("surface failed 0x%x\n", eglGetError()); return 1; }
    if (!eglBindAPI(EGL_OPENGL_API)) return 1;
    EGLContext c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, NULL);
    if (c == EGL_NO_CONTEXT) { printf("context failed 0x%x\n", eglGetError()); return 1; }
    if (!eglMakeCurrent(d, s, s, c) || !eglSwapBuffers(d, s)) { printf("current/swap failed\n"); return 1; }
    eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(d, c); eglDestroySurface(d, s);
    XDestroyWindow(x, w); XFree(vi);
    eglTerminate(d); XCloseDisplay(x);
    printf("window ok\n");
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('pkg-config'), 'C compiler and pkg-config required')
class EGLConfigFallbackHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get('DISPLAY'):
            raise unittest.SkipTest('X11 display required')
        if subprocess.run(['pkg-config', '--exists', 'egl', 'x11']).returncode:
            raise unittest.SkipTest('EGL and X11 development files required')
        text = source()
        shipped = ''.join(runtime.function(text, name) for name in (
            'pick_config', 'choose_config', 'choose_registered_config', 'egl_env_value', 'log_no_egl_config'))
        cls.folder = tempfile.TemporaryDirectory()
        c_file = Path(cls.folder.name) / 'egl_fallback.c'
        c_file.write_text(HARNESS.replace('SHIPPED', shipped))
        cls.binary = Path(cls.folder.name) / 'egl_fallback'
        flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'egl', 'x11'], text=True).split()
        subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', str(c_file), '-o', str(cls.binary)] + flags,
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_mode(self, mode):
        result = subprocess.run([str(self.binary), str(mode)], capture_output=True, text=True, timeout=60)
        if result.returncode == 77:
            self.skipTest('host EGL X11 display unavailable')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_working_egl_gets_a_window_config_silently(self):
        result = self.run_mode(0)
        self.assertIn('window ok', result.stdout)
        self.assertNotIn('darling-lol EGL', result.stderr)

    def test_egl_without_gles1_gets_a_window_config(self):
        result = self.run_mode(1)
        self.assertIn('window ok', result.stdout)
        self.assertNotIn('darling-lol EGL', result.stderr)

    def test_no_config_logs_one_diagnostic_line(self):
        result = self.run_mode(2)
        lines = [l for l in result.stderr.splitlines() if 'darling-lol EGL: no usable config' in l]
        self.assertEqual(len(lines), 1, result.stderr)
        for needle in ('EGL_VENDOR="', 'EGL_VERSION="', 'EGL_CLIENT_APIS="', 'eglGetConfigs=',
                       'window+opengl=', 'EGL_PLATFORM='):
            self.assertIn(needle, lines[0])
        self.assertNotRegex(lines[0], r'eglGetConfigs=(-1|0) ')


if __name__ == '__main__':
    unittest.main()
