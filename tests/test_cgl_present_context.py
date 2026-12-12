"""The direct present must make the bound context current instead of rejecting
a foreign committing thread, and must restore the caller's context on every exit.

Extracts the patched CGLPresentIOSurface with inert doubles (compiled as C,
where the function's implicit void*/struct* conversions are legal) and drives the
no-target exit -- the one the Riot Client takes today -- under both thread
states, asserting the make-current/restore contract that CGLReadbackIOSurface
honors for this same surface.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
import test_runtime_compatibility as sources


def function_text(source, signature):
    start = source.index(signature)
    brace = source.index('{', start)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == '{':
            depth += 1
        elif source[i] == '}':
            depth -= 1
            if depth == 0:
                return source[start:i + 1]
    raise AssertionError('unbalanced braces in extracted function')


@unittest.skip('CGLPresentIOSurface belongs to the /dev/shm slot, XShm and direct-present transport that is not in '
               'the #412 rebase: upstream darling-cocotron df012cca6 presents remote Chromium frames through CAContext '
               'and CALayerHost (QuartzCore/CALayerHost.m, CARemoteContextProtocol.h), and upstream OpenGL.c has no '
               'CGLPresentIOSurface. Delete this module with test_client_frame_handoff once a live League client '
               'check confirms it')
@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class CGLPresentCurrentContext(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        checker = sources.CompatibilityChecks('test_unsupported_mach_calls_return_errors_and_initialize_outputs')
        source = checker.patched('darling', 'src/frameworks/OpenGL/OpenGL.c')
        cls.present = function_text(source, 'int CGLPresentIOSurface(IOSurfaceRef surface) {')

    def test_foreign_thread_makes_current_and_restores(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            source = r'''
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <unistd.h>
#include <sys/stat.h>

typedef void* IOSurfaceRef;
typedef unsigned int IOSurfaceID;

static size_t IOSurfaceGetPlaneCount(IOSurfaceRef) { return 1; }
static size_t IOSurfaceGetBytesPerElement(IOSurfaceRef) { return 4; }
static size_t IOSurfaceGetWidth(IOSurfaceRef) { return 512; }
static size_t IOSurfaceGetHeight(IOSurfaceRef) { return 512; }
static IOSurfaceID IOSurfaceGetID(IOSurfaceRef s) { return (IOSurfaceID) (size_t) s; }

#define DARLING_NATIVE_PRESENT_MAGIC 0x4d475444u
struct DarlingNativePresentTarget {
    uint32_t magic, target, width, height, visual, flags;
    uint32_t ready, presenter, sequence;
    uint32_t reserved[8];
};
typedef struct DarlingNativePresentTarget DarlingNativePresentTarget;

typedef void* EGLDisplay, *EGLSurface, *EGLContext, *EGLConfig;
typedef int EGLint;
#define EGL_NO_SURFACE ((EGLSurface) 0)
#define EGL_NO_CONTEXT ((EGLContext) 0)
#define EGL_SURFACE_TYPE 0x3033
#define EGL_WINDOW_BIT 0x0004
#define EGL_RENDERABLE_TYPE 0x3041
#define EGL_OPENGL_BIT 0x0008
#define EGL_NATIVE_VISUAL_ID 0x3323
#define EGL_WIDTH 0x3056
#define EGL_HEIGHT 0x3057
#define EGL_NONE 0x3038
typedef size_t EGLNativeWindowType;

struct CGLCtxRec {
    EGLDisplay egl_display; EGLConfig egl_config; EGLSurface egl_surface; EGLContext egl_context;
    struct DarlingNativePresentTarget *native_present_target;
    unsigned native_present_window, native_present_failed_window;
    unsigned long long native_present_retry_ns, native_next_present_ns;
    EGLSurface native_present_surface; EGLContext native_present_context;
};
typedef struct CGLCtxRec* CGLContextObj;
static struct CGLCtxRec ctx_bound_storage, ctx_caller_storage;
static CGLContextObj ctx_bound = &ctx_bound_storage, ctx_caller = &ctx_caller_storage;

static uint64_t nativeMonotonicNS(void) { return 0; }
static uint64_t nativeRefreshIntervalNS(void) { return 16666667ull; }
static CGLContextObj current_context;
static int setCurrent_calls = 0;
static CGLContextObj setCurrent_last;
static CGLContextObj setCurrent_history[8];
static int retain_calls = 0, release_calls = 0;

#define kCGLNoError 0
static pthread_key_t get_current_context_key(void) { static pthread_key_t key; return key; }
static CGLContextObj CGLGetCurrentContext(void) { return current_context; }
static CGLContextObj CGLRetainContext(CGLContextObj c) { ++retain_calls; return c; }
static void CGLReleaseContext(CGLContextObj c) { if (c) ++release_calls; }
static int CGLSetCurrentContext(CGLContextObj c) {
    if (setCurrent_calls < 8) setCurrent_history[setCurrent_calls] = c;
    setCurrent_last = c;
    ++setCurrent_calls;
    current_context = c;
    return kCGLNoError;
}

struct CGLIOSurfaceBinding { IOSurfaceID surfaceID; CGLContextObj context; unsigned texture, target, plane; };
typedef struct CGLIOSurfaceBinding CGLIOSurfaceBinding;
static pthread_mutex_t ioSurfaceBindingMutex = PTHREAD_MUTEX_INITIALIZER;
static struct CGLIOSurfaceBinding ioSurfaceBindings[2] = { { 7, 0, 3u, 0x0DE1u, 0u }, { 0, 0, 0, 0, 0 } };
static unsigned ioSurfaceBindingCount = 1;

static long __lolsys_syscall(long, long, long, long, long, long, int) { return -1; }
static void stopAsyncPresent(CGLContextObj) {}
static int enqueueAsyncPresent(CGLContextObj, unsigned, unsigned, size_t, size_t) { return 0; }
static int wayland_mode = 0;

static int p_eglQuerySurface(EGLDisplay, EGLSurface, int, int*) { return 0; }
static int p_eglChooseConfig(EGLDisplay, const int*, EGLConfig*, int, int*) { return 0; }
static int p_eglGetConfigAttrib(EGLDisplay, EGLConfig, int, int*) { return 0; }
static EGLSurface p_eglCreateWindowSurface(EGLDisplay, EGLConfig, size_t, const int*) { return EGL_NO_SURFACE; }
static EGLContext p_eglCreateContext(EGLDisplay, EGLConfig, EGLContext, const int*) { return EGL_NO_CONTEXT; }
static void p_eglDestroySurface(EGLDisplay, EGLSurface) {}
static void p_eglDestroyContext(EGLDisplay, EGLContext) {}
static int p_eglMakeCurrent(EGLDisplay, EGLSurface, EGLSurface, EGLContext) { return 0; }
static int p_eglSwapBuffers(EGLDisplay, EGLSurface) { return 0; }
static int p_eglSwapInterval(EGLDisplay, int) { return 0; }

/* GL doubles and every constant the extracted body references. */
typedef void* GLsync;
typedef unsigned GLenum, GLuint, GLint, GLsizei;
enum { GL_SYNC_GPU_COMMANDS_COMPLETE_ = 0x9117, GL_NO_ERROR_ = 0 };
#define GL_SYNC_GPU_COMMANDS_COMPLETE GL_SYNC_GPU_COMMANDS_COMPLETE_
#define GL_NO_ERROR GL_NO_ERROR_
#define GL_TIMEOUT_IGNORED 0xFFFFFFFFu
#define GL_READ_FRAMEBUFFER 0x8CA8
#define GL_DRAW_FRAMEBUFFER 0x8CA9
#define GL_COLOR_ATTACHMENT0 0x8CE0
#define GL_FRAMEBUFFER_COMPLETE 0x8CD5
#define GL_COLOR_BUFFER_BIT 0x4000
#define GL_NEAREST 0x2600
#define GL_BACK 0x0402
#define GL_SCISSOR_TEST 0x0C11
#define GL_FRAMEBUFFER_SRGB 0x8DB9
#define GL_RGBA 0x1908
#define GL_UNSIGNED_BYTE 0x1401
#define GL_FRONT 0x0404
static GLsync glFenceSync(GLenum, GLenum) { return 0; }
static void glDeleteSync(GLsync) {}
static void glFlush(void) {}
static GLenum glGetError(void) { return GL_NO_ERROR; }
static void glWaitSync(GLsync, GLenum, GLuint) {}
static void glDisable(GLenum) {}
static void glGenFramebuffers(GLsizei, GLuint*) {}
static void glDeleteFramebuffers(GLsizei, GLuint*) {}
static void glBindFramebuffer(GLenum, GLuint) {}
static void glFramebufferTexture2D(GLenum, GLenum, GLenum, GLuint, GLint) {}
static GLenum glCheckFramebufferStatus(GLenum) { return 0; }
static void glDrawBuffer(GLenum) {}
static void glReadBuffer(GLenum) {}
static void glBlitFramebuffer(GLint, GLint, GLint, GLint, GLint, GLint, GLint, GLint, GLenum, GLenum) {}
static void glReadPixels(GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, void*) {}

/* Bind the registry entries before main runs. */
__attribute__((constructor)) static void wire_bindings(void) {
    ioSurfaceBindings[0].context = ctx_bound;
}

static int run_present(IOSurfaceID id, CGLContextObj caller, int* calls, CGLContextObj* last) {
    current_context = caller;
    setCurrent_calls = 0;
    setCurrent_last = 0;
    memset(setCurrent_history, 0, sizeof(setCurrent_history));
    int result = CGLPresentIOSurface((IOSurfaceRef) (size_t) id);
    *calls = setCurrent_calls;
    *last = setCurrent_last;
    return result;
}

int main(void) {
    int calls; CGLContextObj last;

    /* 1. The bound context already current: no context switch happens. */
    int result = run_present(7, ctx_bound, &calls, &last);
    if (result != 0) { printf("already-current present result %d\n", result); return 1; }
    if (calls != 0) { printf("already-current thread switched contexts %d times\n", calls); return 2; }
    if (current_context != ctx_bound) { printf("already-current case changed current\n"); return 3; }

    /* 2. A foreign thread: the bound context is made current, and the
     *    no-target exit restores the caller's context. */
    result = run_present(7, ctx_caller, &calls, &last);
    if (result != 0) { printf("foreign present result %d\n", result); return 4; }
    if (calls != 2) { printf("foreign thread context calls %d, expected make + restore\n", calls); return 5; }
    if (setCurrent_history[0] != ctx_bound) { printf("first switch not to the bound context\n"); return 6; }
    if (setCurrent_history[1] != ctx_caller) { printf("exit did not restore the caller's context\n"); return 7; }
    if (current_context != ctx_caller) { printf("current context left on the bound one\n"); return 8; }

    /* 3. Unknown surface: rejected before any context work. */
    result = run_present(99, ctx_caller, &calls, &last);
    if (result != 0) { printf("unknown surface presented\n"); return 9; }
    if (calls != 0) { printf("unknown surface switched contexts\n"); return 10; }

    puts("OK");
    return 0;
}
'''
            # The extracted function references the original binding globals; the
            # fixture defines them above.
            source = source.replace('static int run_present(', self.present + '\nstatic int run_present(', 1)
            (path / 'check.c').write_text(source)
            binary = path / 'check'
            result = subprocess.run(['cc', '-std=gnu11', '-O1', str(path / 'check.c'), '-o', str(binary)],
                                     capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            env = dict(os.environ, RCLOL_GPU_DIRECT_PRESENT='1')
            run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10, env=env)
            self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
            self.assertIn('OK', run.stdout)


if __name__ == '__main__':
    unittest.main()
