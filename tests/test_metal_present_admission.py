"""A client takes at most one Metal drawable per display tick (#401, ported onto upstream in #412).

Upstream QuartzCore (darling-cocotron df012cca6) composites a Metal layer from a 60 Hz timer, which the drawable
pool turns into backpressure, but a layer alone on its window presents through a Vulkan swapchain, immediately
when display sync is off. The cocotron queue patch pr401-metal-present-admission adds CAMetalPresentAdmission.h
and makes -nextDrawable claim and wait for the next tick on both paths. These tests compile that header on the
host (it is a new file, so no Darling checkout is needed).
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from patch_sources import patch_text, patched_text
import test_runtime_compatibility as sources

HEADER = 'QuartzCore/CAMetalPresentAdmission.h'
GAME_ARGV0 = '/Game/LeagueOfLegends.app/Contents/MacOS/LeagueofLegends'


def new_file(path):
    marker = f'diff --git a/{path} b/{path}\n'
    section = patch_text('cocotron').split(marker, 1)[1].split('\ndiff --git ', 1)[0]
    assert 'new file mode' in section.split('@@', 1)[0], path
    body = section.split('\n@@', 1)[1].split('\n', 1)[1]
    return ''.join(line[1:] + '\n' for line in body.splitlines() if line.startswith('+'))


PRINT_INTERVAL = r'''
#include <stdio.h>
#include "CAMetalPresentAdmission.h"
int main(void) { printf("%llu\n", (unsigned long long) rclolMetalPresentIntervalNS()); return 0; }
'''

TICKS = r'''
#include <assert.h>
#include <stdio.h>
#include "CAMetalPresentAdmission.h"
int main(void) {
    const uint64_t T = 1000;
    uint64_t next = 0;
    /* the first drawable after an idle period runs at once and arms the next tick */
    assert(rclolClaimDrawableTick(&next, 5000, T) == 5000 && next == 6000);
    /* a burst before that tick: one drawable per tick, in order, never two on one tick */
    assert(rclolClaimDrawableTick(&next, 5100, T) == 6000 && next == 7000);
    assert(rclolClaimDrawableTick(&next, 5200, T) == 7000 && next == 8000);
    /* a caller late for the pending tick runs at once and counts from now */
    assert(rclolClaimDrawableTick(&next, 9500, T) == 9500 && next == 10500);
    /* exactly on the tick runs at once */
    assert(rclolClaimDrawableTick(&next, 10500, T) == 10500 && next == 11500);
    /* not paced: always now, nothing armed */
    uint64_t idle = 0;
    assert(rclolClaimDrawableTick(&idle, 42, 0) == 42 && idle == 0);
    puts("TICKS ok");
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and Path('/proc/self/cmdline').exists(), 'C compiler and /proc required')
class PresentAdmissionChecks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)
        (self.path / 'CAMetalPresentAdmission.h').write_text(new_file(HEADER))

    def tearDown(self):
        self.folder.cleanup()

    def build(self, name, source):
        (self.path / f'{name}.c').write_text(source)
        result = subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(self.path),
                                 str(self.path / f'{name}.c'), '-o', str(self.path / name)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return str(self.path / name)

    def interval(self, env, argv0=None):
        binary = self.build('interval', PRINT_INTERVAL)
        result = subprocess.run([argv0 or binary], executable=binary, env={'PATH': os.environ.get('PATH', ''), **env},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return int(result.stdout)

    def test_the_client_rate_comes_first_then_the_display_rate_then_60_hz(self):
        self.assertEqual(self.interval({}), 1000000000 // 60)
        self.assertEqual(self.interval({'RCLOL_REFRESH_HZ': '144'}), 1000000000 // 144)
        self.assertEqual(self.interval({'RCLOL_REFRESH_HZ': '144', 'RCLOL_CLIENT_REFRESH_HZ': '30'}),
                         1000000000 // 30)
        self.assertEqual(self.interval({'RCLOL_CLIENT_REFRESH_HZ': '0', 'RCLOL_REFRESH_HZ': '75'}), 1000000000 // 75)
        self.assertEqual(self.interval({'RCLOL_CLIENT_REFRESH_HZ': '5000'}), 1000000000 // 60)

    def test_the_game_and_the_opt_out_are_never_paced(self):
        self.assertEqual(self.interval({'RCLOL_REFRESH_HZ': '144'}, argv0=GAME_ARGV0), 0)
        self.assertEqual(self.interval({'RCLOL_METAL_PRESENT_PACING': '0'}), 0)
        self.assertEqual(self.interval({'RCLOL_METAL_PRESENT_PACING': '1'}), 1000000000 // 60)

    def test_one_drawable_per_tick(self):
        result = subprocess.run([self.build('ticks', TICKS)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('TICKS ok', result.stdout)


class PresentAdmissionUseChecks(unittest.TestCase):
    def test_next_drawable_waits_for_its_tick_before_either_path_and_without_a_lock(self):
        layer = patched_text('cocotron', 'QuartzCore/CAMetalLayer.mm')
        self.assertIn('#include "CAMetalPresentAdmission.h"', layer)
        # the second -nextDrawable: the first is CAMetalLayer's forwarder to CAMetalLayerInternal
        method = layer[layer.rindex('- (id<CAMetalDrawable>)nextDrawable\n{'):]
        method = method[:method.index('\n}\n')]
        claim = method.index('rclolClaimDrawableTick(&_nextDrawableTickNS, nowNS, admissionNS);')
        unlock = method.index('[_drawableCondition unlock];', claim)
        self.assertLess(unlock, method.index('nanosleep(&wait, &wait)'))
        self.assertLess(method.index('nanosleep(&wait, &wait)'), method.index('if ([self presentsThroughSwapchain]) {'))
        header = patched_text('cocotron', 'QuartzCore/CAMetalLayerInternal.h')
        self.assertIn('uint64_t _nextDrawableTickNS;', header)
        self.assertIsNotNone(sources)

    def test_drawables_go_to_device_memory_unless_the_guest_file_asks_otherwise(self):
        # queue patch drawables-in-device-memory: League turns framebufferOnly off, and nothing maps a drawable
        drawable = patched_text('cocotron', 'QuartzCore/CAMetalDrawable.mm')
        self.assertIn('const bool sharedDrawable = !_framebufferOnly && access("/tmp/metal-no-drawable-vram", F_OK) == 0;',
                      drawable)
        self.assertIn('findImageMemory(reqs, _device, sharedDrawable ? Indium::StorageMode::Shared : '
                      'Indium::StorageMode::Private);', drawable)
        self.assertNotIn('_framebufferOnly ? Indium::StorageMode::Private : Indium::StorageMode::Shared', drawable)


if __name__ == '__main__':
    unittest.main()
