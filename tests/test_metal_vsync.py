"""Exercise the patched presentation policy and CGL call order without a GPU.

darling-lol (303db8269, #88) made a Metal layer's displaySyncEnabled choose the
swap interval of the window that shows it, and kept each CGL context's
interval to that context. Upstream (darling ecc27af9, darling-cocotron
df012cca6) does both: CGLSetParameter records the interval per context and
EGL gets it whenever the context is bound, and CALayerContext's flush sets
the interval its Metal layers ask for before the swap.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_runtime_compatibility as sources


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class MetalVSyncChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_explicit_vsync_is_scoped_to_each_cgl_context(self):
        source = self.patched('darling', 'src/frameworks/OpenGL/OpenGL.c')
        # kCGLCPSwapInterval defaults to 0, and binding a context hands EGL that
        # context's own interval, so another window keeps its default.
        self.assertIn('static int default_swap_interval = 0;', source)
        bind = sources.function(source, 'bindCurrentContext')
        self.assertIn('p_eglSwapInterval(context->egl_display, egl_swap_interval(context));', bind)
        self.assertLess(bind.index('pthread_setspecific(get_current_context_key(), context);'),
                        bind.index('p_eglSwapInterval('))
        methods = sources.function(source, 'egl_swap_interval') + sources.function(source, 'CGLSetParameter')
        fixture = r'''
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
typedef int GLint, CGLError, CGLContextParameter, EGLBoolean, EGLDisplay;
typedef void *EGLSurface;
#define EGL_TRUE 1
#define EGL_NO_SURFACE ((EGLSurface) 0)
enum { kCGLNoError, kCGLBadContext, kCGLBadAddress, kCGLBadValue };
enum { kCGLCPSwapInterval = 222, kCGLCPSurfaceOpacity = 236 };
struct Context { EGLDisplay egl_display; _Atomic(EGLSurface) egl_surface; int paced, swap_interval, surface_opacity, held; };
typedef struct Context *CGLContextObj;
static pthread_mutex_t g_bindingMutex = PTHREAD_MUTEX_INITIALIZER;
static CGLContextObj thread_context;
static int threadHoldsBinding(CGLContextObj context) { return context == thread_context && context->held; }
static void remakeWindowSurfaceForOpacity(CGLContextObj context) { (void) context; }
static int applied = -1, calls = 0, fail = 0;
static EGLBoolean p_eglSwapInterval(EGLDisplay display, int value) {
    (void) display; ++calls;
    if (fail) return 0;
    applied = value;
    return 1;
}
''' + methods + r'''
int main(void) {
    struct Context a = {1, (EGLSurface) 1, 0, 0, 1, 1}, b = {1, (EGLSurface) 2, 0, 0, 1, 1};
    int interval = 1;
    thread_context = &a;
    assert(CGLSetParameter(&a, kCGLCPSwapInterval, &interval) == kCGLNoError);
    assert(applied == 1 && calls == 1 && a.swap_interval == 1);
    /* A context this thread does not hold gets its interval when it is bound. */
    assert(CGLSetParameter(&b, kCGLCPSwapInterval, &interval) == kCGLNoError);
    assert(calls == 1 && b.swap_interval == 1 && egl_swap_interval(&b) == 1);
    /* A paced context never waits for a frame callback in EGL. */
    a.paced = 1;
    assert(CGLSetParameter(&a, kCGLCPSwapInterval, &interval) == kCGLNoError);
    assert(applied == 0 && a.swap_interval == 1 && egl_swap_interval(&a) == 0);
    a.paced = 0;
    /* A refused request leaves the interval as it was. */
    fail = 1; interval = 0;
    assert(CGLSetParameter(&a, kCGLCPSwapInterval, &interval) == kCGLBadValue);
    assert(a.swap_interval == 1);
    fail = 0;
    assert(CGLSetParameter(&a, kCGLCPSwapInterval, NULL) == kCGLBadAddress);
    assert(CGLSetParameter(NULL, kCGLCPSwapInterval, &interval) == kCGLBadContext);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path/'check.c').write_text(fixture)
            result = subprocess.run(['cc', '-std=c11', str(path/'check.c'), '-o', str(path/'check'), '-lpthread'],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(path/'check')], check=True, timeout=10)

    def test_nested_layers_toggles_windows_and_context_failures(self):
        source = self.patched('cocotron', 'QuartzCore/CALayerContext.m')
        policy = sources.function(source, 'metalLayerSwapInterval')
        # Translate only Objective-C message/iteration syntax; compile the actual
        # policy and flush body against inert layer and CGL fixtures.
        for objc, cpp in (('[layer isKindOfClass: [CAMetalLayer class]]', 'layer->metal'),
                          ('[(CAMetalLayer *) layer displaySyncEnabled]', 'layer->sync'),
                          ('for (CALayer *child in layer.sublayers)', 'for (CALayer *child : layer->children)')):
            self.assertIn(objc, policy)
            policy = policy.replace(objc, cpp)
        flush = source.split('- (void) flush {', 1)[1].split('\n}\n', 1)[0]
        for objc, cpp in (('[_subwindow requiresMainThreadPresentation] && ![NSThread isMainThread]',
                           'requiresMainThread && !mainThread'),
                          ('[_subwindow respondsToSelector: @selector(refreshMillihertz)]\n'
                           '        ? [_subwindow refreshMillihertz] : 0', 'refreshMillihertz'),
                          ('[_subwindow flush];', '++subwindowFlushes;')):
            self.assertIn(objc, flush)
            flush = flush.replace(objc, cpp)
        self.assertNotIn('[', flush)
        fixture = r'''
#include <cassert>
#include <cstdint>
#include <vector>
using BOOL = bool;
constexpr bool YES = true, NO = false;
using GLint = int;
using CGLContextObj = int;
constexpr int kCGLNoError = 0, kCGLCPSwapInterval = 1;
#include <cstddef>
struct CALayer { bool metal=false, sync=true; std::vector<CALayer*> children; };
struct Context { int interval=-2, swaps=0; unsigned refresh=0; } contexts[3];
static int current=2, attached=0, subwindowFlushes=0;
static bool fail=false, failSwap=false, mainThread=true;
static int CGLGetCurrentContext() { return current; }
static int CGLSetCurrentContext(int context) { current=context; return 0; }
static int CGLContextMakeCurrentAndAttachToWindow(int context, void* window) {
    assert(window != nullptr);
    if(fail) return 1;
    current=context; attached=context; return 0;
}
static int CGLSetParameter(int context, int parameter, const int* interval) {
    assert(current==context && attached==context && parameter==kCGLCPSwapInterval);
    contexts[context].interval=*interval; return 0;
}
static int CGLSetDrawableRefreshRate(int context, unsigned millihertz) {
    contexts[context].refresh=millihertz; return 0;
}
static int CGLFlushDrawable(int context) {
    assert(current==context && attached==context);
    ++contexts[context].swaps; return failSwap ? 1 : 0;
}
'''
        fixture += policy
        fixture += '\nstruct Window { int _glContext=1; void* _cglWindow=(void*)1; CALayer* _layer; int _swapInterval=-1;'
        fixture += '\nbool requiresMainThread=false; unsigned refreshMillihertz=144000;'
        fixture += '\nvoid flush() {' + flush + '\n} };\n'
        fixture += r'''
int main() {
    CALayer root, container, metal, other;
    metal.metal=other.metal=true;
    root.children={&container}; container.children={&metal};
    assert(metalLayerSwapInterval(&root)==1);
    Window a{1,(void*)1,&root};
    a.flush(); assert(contexts[1].interval==1 && current==2 && subwindowFlushes==1);
    assert(contexts[1].refresh==144000);   // paced to the output's refresh rate
    int swaps=contexts[1].swaps;
    contexts[1].interval=-3;
    a.flush(); assert(contexts[1].interval==-3 && contexts[1].swaps==swaps+1); // unchanged: not set again
    metal.sync=false;
    a.flush(); assert(contexts[1].interval==0 && current==2);
    container.children.push_back(&other);
    a.flush(); assert(contexts[1].interval==1);
    other.sync=false;
    a.flush(); assert(contexts[1].interval==0);
    CALayer plain;
    assert(metalLayerSwapInterval(&plain)==-1);
    Window b{2,(void*)2,&plain};
    b.flush(); assert(contexts[2].interval==-2);   // a tree without Metal layers keeps the context's own
    other.sync=true;
    a.flush(); assert(contexts[1].interval==1 && contexts[2].interval==-2);
    a._cglWindow=nullptr;
    swaps=contexts[1].swaps;
    a.flush(); assert(contexts[1].swaps==swaps);
    a._cglWindow=(void*)1; fail=true;
    a.flush(); assert(contexts[1].swaps==swaps);
    fail=false; a.requiresMainThread=true; mainThread=false;
    a.flush(); assert(contexts[1].swaps==swaps);   // presented only on the thread the backend requires
    mainThread=true; current=1;
    a.flush(); assert(current==1 && contexts[1].swaps==swaps+1);
    int flushes=subwindowFlushes; failSwap=true; current=2;
    a.flush(); assert(subwindowFlushes==flushes && current==2);   // a failed swap is not shown
    root.children.clear();
    assert(metalLayerSwapInterval(&root)==-1);
}
'''
        self.run_cpp(fixture)

    def run_cpp(self, fixture):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path/'check.cpp').write_text(fixture)
            result = subprocess.run(['c++', '-std=c++17', str(path/'check.cpp'), '-o', str(path/'check')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(path/'check')], check=True, timeout=10)
