"""A full-window Metal layer presents on the managed X11 window, with VRR and bypass hints.

darling-lol #88 (0415913) let a borderless window's full-size Metal layer draw
into the window's own surface instead of a child window, so the compositor
can apply variable refresh, and set _VARIABLE_REFRESH and
_NET_WM_BYPASS_COMPOSITOR for it. Upstream darling-cocotron (df012cca6) has
the same design: -[X11SubWindow sharedCGLWindow] borrows the parent's drawable,
-[X11Window updateLayerPresentationHints] sets the hints, and
-[CALayerContext updateDrawable] destroys only the drawables it created. Its
policy differs: the hints apply to any window that presents a layer tree (not
only League's) and bypass only while the window is fullscreen. Upstream
requested variable refresh only while the frames do not wait for the display
(displaySyncEnabled is NO); the queue patch x11-vrr-fullscreen-vsync also
requests it for a fullscreen window, so a game with vsync on keeps it as #88
did. These checks compile the patched methods with inert fixtures.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_runtime_compatibility as sources


def body(source, signature):
    opening = signature + ' {' if signature + ' {' in source else signature + '\n{'
    return source.split(opening, 1)[1].split('\n}', 1)[0]


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class VrrChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def run_cpp(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path/'check.cpp').write_text('#include <cstddef>\n' + source)
            result = subprocess.run(['c++', '-std=c++17', str(path/'check.cpp'), '-o', str(path/'check')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(path/'check')], check=True, timeout=10)

    def test_hints_follow_the_presenting_layer_fullscreen_and_display_sync(self):
        source = self.patched('cocotron', 'AppKit/X11.backend/X11Window.m')
        methods = {}
        for name, signature in (
                ('hints', '- (void) updateLayerPresentationHints'),
                ('setHint', '- (void) setCardinalHint: (const char *) name\n                      on: (BOOL) on\n                 current: (BOOL *) current'),
                ('drawable', '- (void *) layerDrawableFor: (id) owner'),
                ('acquire', '- (void) acquireLayerDrawable: (id) owner syncsToDisplay: (BOOL) syncs'),
                ('setSync', '- (void) setLayerDrawable: (id) owner syncsToDisplay: (BOOL) syncs'),
                ('release', '- (void) releaseLayerDrawable: (id) owner')):
            text = body(source, signature)
            for objc, cpp in (('[self setCardinalHint: "_NET_WM_BYPASS_COMPOSITOR"\n                       on: ',
                               'setHint("_NET_WM_BYPASS_COMPOSITOR", '),
                              ('[self setCardinalHint: "_VARIABLE_REFRESH"\n                       on: ',
                               'setHint("_VARIABLE_REFRESH", '),
                              ('\n                  current: ', ', '),
                              ('[_cgsWindow toplevelFullscreenRequested];', 'fullscreenRequested;'),
                              ('];', ');'),
                              ('[_cgsWindow toplevelFullscreenRequested]', 'fullscreenRequested'),
                              ('[self updateLayerPresentationHints)', 'hints()'),
                              ('(const unsigned char *) &value', '&value')):
                text = text.replace(objc, cpp)
            self.assertNotIn('[', text, name)
            methods[name] = text
        self.run_cpp(r'''
#include <cassert>
#include <cstring>
#include <map>
#include <string>
using BOOL=bool;
using id=void*;
constexpr auto nil=nullptr;
constexpr bool YES=true, NO=false;
constexpr int False=0, XA_CARDINAL=6, PropModeReplace=0;
using Atom=const char*;
static std::map<std::string,unsigned long> props;
static int changes;
static Atom XInternAtom(int,const char* name,int) { return name; }
static int XChangeProperty(int,int,Atom name,int type,int bits,int mode,const unsigned long* data,int count) {
    assert(type==XA_CARDINAL && bits==32 && mode==PropModeReplace && count==1);
    props[name]=*data; ++changes; return 0;
}
static int XDeleteProperty(int,int,Atom name) { props.erase(name); ++changes; return 0; }
struct Window {
 int _display=1,_window=1;
 void* _layerDrawableOwner=nullptr; BOOL _layerDrawableSyncs=YES;
 void* _cglWindow=(void*)3; bool _hasAlpha=false, fullscreenRequested=true;
 BOOL _bypassCompositorHint=NO,_variableRefreshHint=NO;
 void setHint(const char* name, BOOL on, BOOL* current) {''' + methods['setHint'] + r'''
 }
 void hints() {''' + methods['hints'] + r'''
 }
 void* drawable(id owner) {''' + methods['drawable'] + r'''
 }
 void acquire(id owner, BOOL syncs) {''' + methods['acquire'] + r'''
 }
 void setSync(id owner, BOOL syncs) {''' + methods['setSync'] + r'''
 }
 void release(id owner) {''' + methods['release'] + r'''
 }
};
int main() {
 Window w; int a,b;
 w.hints(); assert(props.empty() && changes==0);   // nothing presents: no hint
 assert(w.drawable(&a)==(void*)3);
 w.acquire(&a, YES);   // vsync on, fullscreen: bypass and variable refresh (darling-lol)
 assert(props.count("_NET_WM_BYPASS_COMPOSITOR")==1 && props["_NET_WM_BYPASS_COMPOSITOR"]==1 && props["_VARIABLE_REFRESH"]==1);
 assert(!w.drawable(&b));   // one owner at a time
 w.acquire(&b, NO); assert(w._layerDrawableOwner==&a);
 w.fullscreenRequested=false; w.hints();   // windowed with vsync on: fixed rate, compositor kept
 assert(!props.count("_NET_WM_BYPASS_COMPOSITOR") && !props.count("_VARIABLE_REFRESH"));
 w.setSync(&a, NO); assert(props["_VARIABLE_REFRESH"]==1);   // frames no longer wait for the display
 w.setSync(&b, YES); assert(props.count("_VARIABLE_REFRESH"));   // not the owner
 int before=changes; w.hints(); assert(changes==before);   // unchanged hints are not written again
 w.fullscreenRequested=true; w.hints(); assert(props.count("_NET_WM_BYPASS_COMPOSITOR") && props.count("_VARIABLE_REFRESH"));
 w.fullscreenRequested=false; w.hints(); assert(!props.count("_NET_WM_BYPASS_COMPOSITOR") && props.count("_VARIABLE_REFRESH"));
 w.release(&b); assert(w._layerDrawableOwner==&a);
 w.release(&a); assert(props.empty() && !w._layerDrawableOwner && w.drawable(&b)==(void*)3);
 w._hasAlpha=true; assert(!w.drawable(&a));
}
''')

    def test_subwindows_borrow_only_when_visible_borderless_and_covering_parent(self):
        source = self.patched('cocotron', 'AppKit/X11.backend/X11SubWindow.m')
        method = body(source, '- (void *) sharedCGLWindow')
        mapping = body(source, '- (void) updateMapping')
        replacements = {'[_parent frame]': '_parent->frame', '[_parent styleMask]': '_parent->style',
                        '[_metalWindows count]': '_metalWindows',
                        '[_parent layerDrawableFor: self]': '_parent->drawable(this)',
                        '[_parent acquireLayerDrawable: self syncsToDisplay: _syncsToDisplay]': '_parent->acquire(this)',
                        '[_parent releaseLayerDrawable: self]': '_parent->release(this)',
                        '[self updateMapping]': 'updateMapping()'}
        for old, new in replacements.items():
            self.assertIn(old, method if old != '[_metalWindows count]' or old in method else method)
            method = method.replace(old, new)
        self.assertNotIn('[', method)
        self.run_cpp(r'''
#include <cassert>
using BOOL=bool;
constexpr bool YES=true, NO=false;
struct CGSize { double width,height; };
struct CGRect { struct {double x,y;} origin; CGSize size; };
static CGRect CGRectMake(double x,double y,double w,double h) {return {{x,y},{w,h}};}
static bool CGRectEqualToRect(CGRect a,CGRect b) {return a.origin.x==b.origin.x && a.origin.y==b.origin.y && a.size.width==b.size.width && a.size.height==b.size.height;}
constexpr int NSWindowStyleMaskTitled=1;
static bool mapped=true;
static void XMapWindow(int,int) {mapped=true;}
static void XUnmapWindow(int,int) {mapped=false;}
struct Parent {
 CGRect frame=CGRectMake(0,0,800,600); int style=0; bool eligible=true;
 void* owner=nullptr; void* surface=this;
 void* drawable(void* requester) {return eligible && (!owner || owner==requester) ? surface : nullptr;}
 void acquire(void* requester) {assert(!owner); owner=requester;}
 void release(void* requester) {assert(owner==requester); owner=nullptr;}
};
struct Child {
 Parent* _parent; CGRect _drawableFrame=CGRectMake(0,0,800,600);
 BOOL _visible=true,_usingParentDrawable=false,_allowsParentDrawable=true,_mapped=true,_syncsToDisplay=true;
 int _metalWindows=0; int _display=1,_window=2;
 void updateMapping() {''' + mapping + r'''
 }
 void* shared() {''' + method + r'''
 }
};
int main() {
 Parent p; Child a{&p}; Child b{&p};
 assert(a.shared()==p.surface && !mapped && p.owner==&a);
 assert(a.shared()==p.surface);   // a repeated lookup does not acquire again
 assert(b.shared()==nullptr);     // a second view cannot share ownership
 a._visible=false; assert(!a.shared() && !p.owner);
 a._visible=true; assert(a.shared()==p.surface);
 a._drawableFrame.size.width=400;
 assert(!a.shared() && mapped && !p.owner);
 a._drawableFrame=CGRectMake(0,0,800,600); p.style=NSWindowStyleMaskTitled;
 assert(!a.shared() && mapped);
 p.style=0; p.eligible=false; assert(!a.shared() && mapped);
 p.eligible=true; a._allowsParentDrawable=false; assert(!a.shared() && mapped);
 a._allowsParentDrawable=true; a._metalWindows=1; assert(!a.shared() && mapped);   // a Metal child needs this window mapped
 a._metalWindows=0; a._drawableFrame.origin.x=1; assert(!a.shared() && mapped);
 a._drawableFrame.origin.x=0; assert(a.shared()==p.surface && !mapped);
}
''')

    def test_switching_surfaces_destroys_only_owned_child_drawables(self):
        source = self.patched('cocotron', 'QuartzCore/CALayerContext.m')
        method = body(source, '- (void) updateDrawable')
        for objc, cpp in (('[_subwindow setAllowsParentDrawable: interval >= 0]', '_subwindow->allow(interval >= 0)'),
                          ('[_subwindow setSyncsToDisplay: interval != 0]', '_subwindow->syncs = interval != 0'),
                          ('[_subwindow sharedCGLWindow]', '_subwindow->shared'),
                          ('[_subwindow nativeWindow]', '_subwindow->native'),
                          ('CGLSetCurrentContext(NULL)', 'CGLSetCurrentContext(0)')):
            self.assertIn(objc, method)
            method = method.replace(objc, cpp)
        self.assertNotIn('[', method)
        self.run_cpp(r'''
#include <cassert>
using BOOL=bool;
constexpr bool YES=true, NO=false;
using GLint=int;
using CGLContextObj=int;
constexpr auto nil=nullptr;
static int current=0,destroyed=0,created=0;
static void* destroyedSurface;
static int CGLGetCurrentContext() {return current;}
static void CGLSetCurrentContext(int c) {current=c;}
static void CGLDestroyWindow(void* surface) {assert(surface==(void*)10); destroyedSurface=surface; ++destroyed;}
static void* CGLGetWindowForContext(int,void*) {++created; return (void*)10;}
static int metalInterval=1;
static GLint metalLayerSwapInterval(void*) {return metalInterval;}
struct Subwindow {void* shared=nullptr; void* native=(void*)2; bool allowed=false, syncs=true; void allow(bool enabled) {allowed=enabled;} };
struct Context {
 Subwindow* _subwindow; void* _layer=(void*)1; int _glContext=1; void* _cglWindow=nullptr; bool _ownsCglWindow=false;
 int _swapInterval=5;
 void update() {''' + method + r'''
 }
};
int main() {
 Subwindow sub; Context c{&sub};
 c.update(); assert(created==1 && c._ownsCglWindow && c._swapInterval==-1 && sub.allowed && sub.syncs);
 c._swapInterval=5; c.update(); assert(created==1 && destroyed==0 && c._swapInterval==5);
 current=1; sub.shared=(void*)20;
 c.update(); assert(destroyed==1 && destroyedSurface==(void*)10 && !c._ownsCglWindow && current==0);
 c.update(); assert(destroyed==1);
 sub.shared=(void*)30; c.update(); assert(destroyed==1 && c._cglWindow==(void*)30);   // a borrowed drawable is not destroyed
 sub.shared=nullptr; c.update(); assert(created==2 && destroyed==1 && c._ownsCglWindow);
 current=2; sub.shared=(void*)20; c.update(); assert(current==2 && destroyed==2);
 metalInterval=0; c.update(); assert(!sub.syncs);
 metalInterval=-1; c.update(); assert(!sub.allowed);   // no Metal layer: the tree keeps its child window
 c._subwindow=nullptr; c.update(); assert(destroyed==2);
}
''')


if __name__ == '__main__':
    unittest.main()
