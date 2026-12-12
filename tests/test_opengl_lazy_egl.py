"""OpenGL.framework defers loading /usr/lib/native/libEGL.dylib until CGL use.

#412: upstream Darling (ecc27af9 gitlink) loads the host EGL at run time
(native_egl_load) instead of linking it, and _CGLInitialize does not load it.
But CGLRegisterNativeDisplay, which cocotron's X11Display calls in every AppKit
process, loads EGL with its vendor driver and initializes the X11 display at
once. The darling queue (opengl-deferred-x11-registration) notes an X11
registration and makes it on the first use of the registered display; these
checks compile the patched functions with stand-in EGL calls.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import test_runtime_compatibility as runtime

SOURCE = 'src/frameworks/OpenGL/OpenGL.c'

HARNESS = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
typedef void *EGLDisplay, *EGLConfig;
typedef int EGLint, CGLError;
typedef unsigned EGLenum, EGLBoolean;
typedef struct _CGLWindow *CGLWindowRef;
#define EGL_NO_DISPLAY ((EGLDisplay) 0)
#define EGL_OPENGL_API 0x30A2
#define EGL_PLATFORM_X11_KHR 0x31D5
#define EGL_PLATFORM_WAYLAND_KHR 0x31D8
enum { kCGLNoError = 0, kCGLBadPixelFormat = 10002, kCGLBadState = 10008, kCGLBadConnection = 10017 };
static int native_egl_loaded;
static int loads, inits;
static void *vendor_display;
static EGLenum vendor_platform;
static void load_native_egl(void *native_display, EGLenum platform) {
    ++loads; vendor_display = native_display; vendor_platform = platform;
    __atomic_store_n(&native_egl_loaded, 1, __ATOMIC_RELEASE);
}
static EGLDisplay get_platform_display(EGLenum platform, void *native, const void *attributes) {
    (void) platform; (void) attributes; return (EGLDisplay) native;
}
static EGLBoolean initialize(EGLDisplay d, EGLint *a, EGLint *b) {
    (void) d; (void) a; (void) b; ++inits; usleep(20000); return 1;
}
static EGLBoolean bind_api(EGLenum api) { (void) api; return 1; }
static EGLDisplay (*p_eglGetPlatformDisplay)(EGLenum, void *, const void *) = get_platform_display;
static EGLBoolean (*p_eglInitialize)(EGLDisplay, EGLint *, EGLint *) = initialize;
static EGLBoolean (*p_eglBindAPI)(EGLenum) = bind_api;
static int choose_registered_config(EGLDisplay d, EGLConfig *out, int *count) { *out = d; *count = 1; return 1; }
static void log_no_egl_config(EGLDisplay d, const char *where) { (void) d; (void) where; }
static CGLWindowRef createWindow(EGLDisplay owner, EGLConfig config, void *native, int a, int b) {
    (void) config; (void) native; (void) a; (void) b; return (CGLWindowRef) owner;
}
'''

MAIN = r'''
static int A, B, C, W;
static void *reader(void *arg) { (void) arg; return (void *) CGLGetWindow((void *) 1); }

int main(void) {
    /* An X11 registration is only noted: EGL is not loaded and no display is initialized. */
    assert(CGLRegisterNativeDisplay(&A) == kCGLNoError);
    assert(loads == 0 && inits == 0 && display == EGL_NO_DISPLAY);
    assert(CGLRegisterNativeDisplay(NULL) == kCGLBadConnection);

    /* Loading EGL for anything else still picks the vendor of the noted display, without registering it. */
    assert(native_egl_available());
    assert(loads == 1 && vendor_display == &A && vendor_platform == EGL_PLATFORM_X11_KHR);
    assert(inits == 0 && display == EGL_NO_DISPLAY);

    /* The first reader makes the registration, and concurrent first readers all see it made. */
    pthread_t threads[8];
    for (int i = 0; i < 8; i++)
        assert(pthread_create(&threads[i], NULL, reader, NULL) == 0);
    for (int i = 0; i < 8; i++) {
        void *window;
        pthread_join(threads[i], &window);
        assert(window == (void *) &A);
    }
    assert(inits == 1 && display == (EGLDisplay) &A && registered_platform == EGL_PLATFORM_X11_KHR);
    assert(CGLGetWindow((void *) 1) == (CGLWindowRef) &A && inits == 1);

    /* A new connection replaces the registered display on the next use. */
    assert(CGLRegisterNativeDisplay(&B) == kCGLNoError && display == (EGLDisplay) &A);
    assert(CGLGetWindow((void *) 1) == (CGLWindowRef) &B && inits == 2);

    /* A Wayland registration is made at once and drops a noted X11 one. */
    assert(CGLRegisterNativeDisplay(&C) == kCGLNoError);
    assert(CGLRegisterNativeDisplayForPlatform(&W, EGL_PLATFORM_WAYLAND_KHR) == kCGLNoError);
    assert(display == (EGLDisplay) &W && registered_platform == EGL_PLATFORM_WAYLAND_KHR && default_paced);
    assert(CGLGetWindow((void *) 1) == (CGLWindowRef) &W && inits == 3);
    assert(loads == 1);
    return 0;
}
'''


class OpenGLLazyEGLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = runtime.CompatibilityChecks().patched('darling', SOURCE)

    def test_constructor_does_not_load_egl(self):
        match = re.search(r'static void _CGLInitialize\(void\)\s*\{(.*?)\n\}', self.source, re.S)
        self.assertIsNotNone(match)
        self.assertNotIn('native_egl', match.group(1))
        cmake = runtime.CompatibilityChecks().patched('darling', 'src/frameworks/OpenGL/CMakeLists.txt')
        self.assertIn('loads the native EGL at run time instead of linking it', cmake)

    def test_every_reader_of_the_registered_display_completes_a_noted_registration(self):
        for name in ('register_connection_display', 'getCGLDisplay', 'CGLGetWindow', 'CGLGetWindowWithAlpha',
                     'CGLChoosePixelFormat', 'createContext', 'describeHostRenderer'):
            body = runtime.function(self.source, name)
            self.assertIn('complete_deferred_registration();', body, name)
            if 'registration_lock' in body:
                self.assertLess(body.index('complete_deferred_registration();'),
                                body.index('pthread_mutex_lock(&registration_lock);'), name)
        # The registered display is read under registration_lock only: every function that takes it, other than
        # the registration itself, completes a noted registration first. A reader upstream adds fails here.
        lockers = []
        for match in re.finditer(r'^[\w* ]+\b(\w+)\([^;]*?\)\s*\{', self.source, re.M):
            body = runtime.function(self.source, match.group(1))
            if body.startswith(match.group(0)) and 'pthread_mutex_lock(&registration_lock)' in body:
                lockers.append((match.group(1), body))
        self.assertGreaterEqual(len(lockers), 8)
        for name, body in lockers:
            if name == 'register_native_display':
                continue
            self.assertIn('complete_deferred_registration();', body, name)
            self.assertLess(body.index('complete_deferred_registration();'),
                            body.index('pthread_mutex_lock(&registration_lock);'), name)

    def test_making_no_context_current_does_not_load_egl(self):
        body = runtime.function(self.source, 'bindCurrentContext')
        self.assertLess(body.index('if (!context && !__atomic_load_n(&native_egl_loaded, __ATOMIC_ACQUIRE))'),
                        body.index('native_egl_available()'))

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_registration_is_noted_and_made_on_first_use(self):
        source = self.source
        globals_start = source.index('static EGLDisplay display;')
        globals_end = source.index('static pthread_mutex_t registration_lock = PTHREAD_MUTEX_INITIALIZER;')
        globals_end += len('static pthread_mutex_t registration_lock = PTHREAD_MUTEX_INITIALIZER;')
        state_start = source.index('static pthread_mutex_t deferred_registration_lock')
        state_end = source.index('static void *deferred_registration_display(void)')
        code = source[state_start:state_end] + source[globals_start:globals_end] + '\n'
        for name in ('native_egl_load', 'deferred_registration_display', 'native_egl_available',
                     'register_native_display', 'complete_deferred_registration', 'CGLRegisterNativeDisplay',
                     'CGLRegisterNativeDisplayForPlatform', 'CGLGetWindow'):
            code += runtime.function(source, name)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'registration.c').write_text(HARNESS + code + MAIN)
            build = subprocess.run(['cc', '-std=gnu11', '-pthread', str(path / 'registration.c'),
                                    '-o', str(path / 'registration')], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(path / 'registration')], capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
