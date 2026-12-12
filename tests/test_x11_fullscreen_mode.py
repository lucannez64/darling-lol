"""League's smaller exclusive fullscreen mode fills the monitor instead of stretching.

darling-lol #331 (18c580c, issue #126) emulated CGDisplaySetDisplayMode: the
X11 backend recorded the requested size, reported it as the NSScreen frame,
resized the game window and kept EWMH fullscreen to windows that covered the
physical monitor, because the backend could not switch the host mode ("TODO:
Use XRRSetCrtcConfig"). Upstream darling-cocotron (df012cca6) switches it:
-[CGSConnectionX11 setMode:forScreen:] sets the output's CRTC to the RandR
mode with the requested size and nearest rate and reads the screens again, so
the monitor, the NSScreen frame the game places its window from, and the
window all have the mode size; CGDisplaySetDisplayMode keeps the mode the
display had and restores it at exit. These checks run the upstream fullscreen
policy and read the switch; the result on a real monitor is a live check.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_runtime_compatibility as sources


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class FullscreenModeChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_a_window_is_fullscreen_when_asked_or_untitled_on_a_monitor(self):
        darling = self.patched('cocotron', 'AppKit/DarlingFullscreenPolicy.h')
        x11 = self.patched('cocotron', 'AppKit/X11.backend/X11FullscreenPolicy.h')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'DarlingFullscreenPolicy.h').write_text(darling)
            (path / 'X11.backend').mkdir()
            (path / 'X11.backend/X11FullscreenPolicy.h').write_text(x11)
            (path / 'check.c').write_text(r'''
#include <assert.h>
#include "X11.backend/X11FullscreenPolicy.h"
int main(void) {
    /* The game's exclusive style asks for fullscreen; after a mode switch the
     * monitor has the mode size, so holding the window to it is right. */
    assert(X11FullscreenWanted(false, true, false, false));
    assert(X11FullscreenWanted(false, true, true, false));
    /* An untitled window that covers a monitor is promoted, a titled one never. */
    assert(X11FullscreenWanted(false, false, false, true));
    assert(!X11FullscreenWanted(false, false, true, true));
    assert(!X11FullscreenWanted(false, false, false, false));
    /* Override-redirect windows are not the window manager's. */
    assert(!X11FullscreenWanted(true, true, false, true));
    return 0;
}
''')
            result = subprocess.run(['cc', '-std=c11', '-I', str(path), str(path / 'check.c'),
                                     '-o', str(path / 'check')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(path / 'check')], check=True, timeout=10)

    def test_the_window_policy_asks_the_physical_monitor(self):
        source = self.patched('cocotron', 'AppKit/X11.backend/X11Window.m')
        method = source.split('- (BOOL) wantsFullscreenWithStyleMask: (NSUInteger) mask frame: (O2Rect) frame {', 1)[1]
        method = method.split('\n}\n', 1)[0]
        self.assertIn('[_cgsWindow toplevelFrameCoversDisplay: NSRectToCGRect(frame)]', method)
        self.assertIn('X11FullscreenWanted(_overrideRedirect, styleFullScreen, titled,', method)

    def test_a_display_mode_request_switches_the_monitor_and_rereads_the_screens(self):
        source = self.patched('cocotron', 'CoreGraphics/X11.backend/CGSConnectionX11.m')
        method = source.split('-(BOOL) setMode:(NSDictionary*)mode forScreen:(int)screenIndex\n{', 1)[1]
        method = method.split('\n}\n', 1)[0]
        for needle in ('[mode objectForKey: @"PixelWidth"]', '[mode objectForKey: @"RefreshRate"]',
                       'XRRSetCrtcConfig(_display, resources, oinfo->crtc, CurrentTime, crtc->x, crtc->y,',
                       'ok = (status == RRSetConfigSuccess);'):
            self.assertIn(needle, method)
        # The game reads [NSScreen frame] right after the switch to place its window.
        success = method[method.rindex('if (ok)'):]
        self.assertIn('[self invalidateScreens];', success)

    def test_the_mode_a_process_changed_is_restored_at_exit(self):
        source = self.patched('cocotron', 'CoreGraphics/CGDirectDisplay.m')
        setter = sources.function(source, 'CGDisplaySetDisplayMode')
        self.assertIn('changeBackendMode(displayID, [modes objectAtIndex: index], YES)', setter)
        self.assertIn('atexit(restoreAllDisplayModes);', sources.function(source, 'createDisplayState'))


if __name__ == '__main__':
    unittest.main()
