"""A wheel notch scrolls RCLOL_SCROLL_SPEED lines (#210, ported onto upstream CoreGraphics in #412).

Upstream (darling-cocotron df012cca6) posts one line per notch from CoreGraphics' X11 and Wayland pointers. The
cocotron queue patch pr210-scroll-lines-per-notch adds CoreGraphics/CGSScrollSpeed.h and scales the line scrolls
of a wheel by it in both backends; smooth pixel scrolling is left alone.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from patch_sources import patch_text, patched_text

HEADER = 'CoreGraphics/CGSScrollSpeed.h'

PROGRAM = r'''
#include <stdio.h>
#include "CGSScrollSpeed.h"
int main(void) { printf("%d %d\n", (int) CGSScrollLinesPerNotch(), (int) CGSScrollLinesPerNotch()); return 0; }
'''


def new_file(path):
    marker = f'diff --git a/{path} b/{path}\n'
    section = patch_text('cocotron').split(marker, 1)[1].split('\ndiff --git ', 1)[0]
    assert 'new file mode' in section.split('@@', 1)[0], path
    body = section.split('\n@@', 1)[1].split('\n', 1)[1]
    return ''.join(line[1:] + '\n' for line in body.splitlines() if line.startswith('+'))


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class ScrollSpeedChecks(unittest.TestCase):
    def lines(self, setting):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'CGSScrollSpeed.h').write_text(new_file(HEADER))
            (path / 'check.c').write_text(PROGRAM)
            build = subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(path),
                                    str(path / 'check.c'), '-o', str(path / 'check')], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            env = {'PATH': os.environ.get('PATH', '')}
            if setting is not None:
                env['RCLOL_SCROLL_SPEED'] = setting
            run = subprocess.run([str(path / 'check')], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            first, second = run.stdout.split()
            self.assertEqual(first, second)
            return int(first)

    def test_three_lines_by_default_and_one_to_twenty_when_set(self):
        self.assertEqual(self.lines(None), 3)
        self.assertEqual(self.lines('1'), 1)
        self.assertEqual(self.lines('20'), 20)
        for invalid in ('0', '21', '-2', 'fast', ''):
            self.assertEqual(self.lines(invalid), 3, invalid)


class ScrollSpeedUseChecks(unittest.TestCase):
    def test_both_backends_scale_line_scrolls_only(self):
        x11 = patched_text('cocotron', 'CoreGraphics/X11.backend/CGSX11Pointer.m')
        post = x11[x11.index('- (void) postScrollContinuous: (BOOL) continuous'):]
        post = post[:post.index('\n}\n')]
        self.assertIn('#import "../CGSScrollSpeed.h"', x11)
        self.assertLess(post.index('if (!continuous) {'), post.index('vertical *= CGSScrollLinesPerNotch();'))
        self.assertLess(post.index('horizontal *= CGSScrollLinesPerNotch();'),
                        post.index('CGEventCreateScrollWheelEvent2('))

        wayland = patched_text('cocotron', 'CoreGraphics/Wayland.backend/CGSWaylandPointer.m')
        self.assertIn('#import "../CGSScrollSpeed.h"', wayland)
        post = wayland[wayland.index('- (void) postScrollOfX: (double) unitsX'):]
        post = post[:post.index('\n}\n')]
        lines = post[post.index('} else {'):]
        self.assertLess(lines.index('const int32_t notch = CGSScrollLinesPerNotch();'),
                        lines.index('kCGScrollEventUnitLine'))
        for scaled in ('unitsX *= notch;', 'unitsY *= notch;', 'stepsXValue *= notch;', 'stepsYValue *= notch;'):
            self.assertIn(scaled, lines)
        self.assertNotIn('notch', post[:post.index('} else {')])


if __name__ == '__main__':
    unittest.main()
