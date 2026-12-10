"""Check that an idle AppKit event loop blocks instead of polling.

darling-lol PR #237 replaced the X11 backend's 4 ms polling slice with a wait on
the run loop's Mach ports and the X connection. Upstream darling-cocotron
(pinned since df012cca6) rebuilt the event queue on HIToolbox's
ReceiveNextEvent (darling#937 design): -nextEventMatchingMask: hands the
caller's deadline to the run loop, and the X connection is a CFSocket source,
so the port wait and its fallbacks are gone with the polling they replaced.
"""
import unittest

import test_runtime_compatibility as runtime


class AppKitPortWaitChecks(unittest.TestCase):
    def test_event_queue_waits_with_the_callers_deadline(self):
        source = runtime.CompatibilityChecks().patched('cocotron', 'AppKit/NSEventQueue.m')
        body = runtime.function(source, '_NSEventQueueNextEvent')
        self.assertIn('[untilDate timeIntervalSinceNow]', body)
        self.assertIn('_HIReceiveNextEventMatchingWithOptions(nextEventFilter, &filter, (CFStringRef) mode, timeout,',
                      body)

    def test_x11_connection_wakes_the_run_loop_and_nothing_polls(self):
        connection = runtime.CompatibilityChecks().patched('cocotron', 'CoreGraphics/X11.backend/CGSConnectionX11.m')
        self.assertIn('CFSocketCreateWithNative(kCFAllocatorDefault, fd, kCFSocketReadCallBack', connection)
        for path in ('AppKit/X11.backend/X11Display.m', 'CoreGraphics/X11.backend/CGSConnectionX11.m'):
            source = runtime.CompatibilityChecks().patched('cocotron', path)
            for poll in ('nanosleep', 'usleep', '__lolsys_syscall'):
                self.assertNotIn(poll, source, path)


if __name__ == '__main__':
    unittest.main()
