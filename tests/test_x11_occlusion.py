"""Compile the shipped X11 occlusion rule and check when a window counts as hidden.

darling-lol PR #236 added the rule; upstream darling-cocotron carries it as
CoreGraphics/X11.backend/X11Occlusion.h (pinned since df012cca6), so the
harness compiles upstream's functions against the cases the PR fixed.
"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_runtime_compatibility as runtime

OCCLUSION = 'CoreGraphics/X11.backend/X11Occlusion.h'

HARNESS = r'''
#include <assert.h>
#include <stdbool.h>
typedef signed char BOOL;
typedef unsigned long Window;
typedef struct { int x, y; unsigned int width, height; } X11FullscreenRect;
#define YES 1
#define NO 0
// FUNCTIONS
static long rclolStackIndex(const unsigned long *stack, unsigned long count, Window window) {
    return X11OcclusionStackIndex(stack, count, window);
}
static bool rclolForeignWindowOccludes(int x, int y, unsigned w, unsigned h, int cx, int cy, unsigned cw,
                                       unsigned ch, BOOL fullscreen, BOOL opaque, long own, long cover) {
    return X11OcclusionCovers((X11FullscreenRect){x, y, w, h}, (X11FullscreenRect){cx, cy, cw, ch},
                              fullscreen, opaque, own, cover);
}
int main(void) {
    const unsigned long stack[] = {10, 20, 30};
    long client = rclolStackIndex(stack, 3, 20), game = rclolStackIndex(stack, 3, 30);
    long below = rclolStackIndex(stack, 3, 10), missing = rclolStackIndex(stack, 3, 99);
    assert(client == 1 && game == 2 && below == 0 && missing == -1);
    /* A focused fullscreen game above the client and containing it hides it. */
    assert(rclolForeignWindowOccludes(320, 180, 1280, 720, 0, 0, 1920, 1080, YES, YES, client, game));
    /* Same rectangle still covers. */
    assert(rclolForeignWindowOccludes(0, 0, 1920, 1080, 0, 0, 1920, 1080, YES, YES, client, game));
    /* Below the client in the stacking order: a floating client stays visible. */
    assert(!rclolForeignWindowOccludes(320, 180, 1280, 720, 0, 0, 1920, 1080, YES, YES, client, below));
    /* Not fullscreen: a tiled focused window may be drawn under the client. */
    assert(!rclolForeignWindowOccludes(320, 180, 1280, 720, 0, 0, 1920, 1080, NO, YES, client, game));
    /* Translucent or ARGB cover: the client shows through. */
    assert(!rclolForeignWindowOccludes(320, 180, 1280, 720, 0, 0, 1920, 1080, YES, NO, client, game));
    /* Client on the second monitor, or only partly covered. */
    assert(!rclolForeignWindowOccludes(2240, 180, 1280, 720, 0, 0, 1920, 1080, YES, YES, client, game));
    assert(!rclolForeignWindowOccludes(1000, 500, 1280, 720, 0, 0, 1920, 1080, YES, YES, client, game));
    /* Without a stacking position for either window nothing is occluded. */
    assert(!rclolForeignWindowOccludes(320, 180, 1280, 720, 0, 0, 1920, 1080, YES, YES, missing, game));
    assert(!rclolForeignWindowOccludes(320, 180, 1280, 720, 0, 0, 1920, 1080, YES, YES, client, missing));
    /* Empty rectangles never count. */
    assert(!rclolForeignWindowOccludes(0, 0, 0, 0, 0, 0, 1920, 1080, YES, YES, client, game));
    return 0;
}
'''


def inline_function(source, name):
    start = re.search(r'^static inline [\w* ]+\b' + re.escape(name) + r'\(', source, re.M).start()
    return runtime.function(source[start:].replace('static inline ', 'static ', 1), name)


class X11OcclusionChecks(unittest.TestCase):
    def test_occlusion_rule(self):
        if not shutil.which('cc'):
            self.skipTest('C compiler required')
        source = runtime.CompatibilityChecks().patched('cocotron', OCCLUSION)
        functions = (inline_function(source, 'X11OcclusionCovers') +
                     inline_function(source, 'X11OcclusionStackIndex'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'check.c').write_text(HARNESS.replace('// FUNCTIONS', functions))
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-o', str(path / 'check'),
                            str(path / 'check.c')], check=True)
            subprocess.run([str(path / 'check')], check=True)

    def test_occlusion_state_follows_platform(self):
        window = runtime.CompatibilityChecks().patched('cocotron', 'AppKit/NSWindow.m')
        body = window[window.index('- (NSWindowOcclusionState) occlusionState {'):]
        body = body[:body.index('\n}\n')]
        self.assertIn('[_platformWindow isOccluded]', body)
        self.assertIn('![self isVisible]', body)
        connection = runtime.CompatibilityChecks().patched('cocotron', 'CoreGraphics/X11.backend/CGSConnectionX11.m')
        self.assertIn('X11OcclusionCovers(own, cover, coverFullscreen, coverOpaque,', connection)
        self.assertIn('[window setOccludedByWindowSystem: occluded];', connection)


if __name__ == '__main__':
    unittest.main()
