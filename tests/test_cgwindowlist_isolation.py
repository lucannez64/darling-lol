"""CGWindowListCopyWindowInfo only reports windows owned by Darling processes.

On macOS, CoreGraphics window lists only contain windows whose owner PIDs belong
to the local system. On Linux X11/XWayland, enumerating the shared display root
also returned host desktop windows carrying host PIDs that do not exist in
Darling's PID namespace.

darling-lol PR #379 tagged windows with a container marker. Upstream
darling-cocotron (pinned since df012cca6) solves the same problem with
X11WindowOwner.h: a window publishes the host PID darlingserver reports, and a
listed window must map back to a Darling PID on the same machine, so host
programs' windows are skipped.
"""
import unittest

import test_runtime_compatibility as sources

OWNER = 'CoreGraphics/X11.backend/X11WindowOwner.h'
CONNECTION = 'CoreGraphics/X11.backend/CGSConnectionX11.m'


def block(source, signature):
    start = source.index(signature)
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class CGWindowListIsolationTests(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_windows_publish_the_host_pid_and_machine(self):
        owner = self.patched('cocotron', OWNER)
        publish = block(owner, 'static inline void X11WindowOwnerPublish(Display *display, Window window)')
        self.assertIn('X11WindowOwnerHostPID()', publish)
        self.assertIn('XSetWMClientMachine(display, window, &property);', publish)
        self.assertIn('XInternAtom(display, "_NET_WM_PID", False)', publish)
        window = self.patched('cocotron', 'CoreGraphics/X11.backend/CGSWindowX11.m')
        self.assertGreaterEqual(window.count('X11WindowOwnerPublish(_display, '), 2)

    def test_foreign_windows_map_to_no_owner(self):
        owner = self.patched('cocotron', OWNER)
        lookup = block(owner, 'static inline pid_t X11WindowOwnerPID(Display *display, Window window)')
        # Another machine's PID, or a host PID darlingserver does not know, is no Darling process.
        self.assertIn('if (!sameMachine)\n        return 0;', lookup)
        self.assertIn('if (__darling_pid_for_host_pid(hostPID, &pid) != 0)\n        return 0;', lookup)

    def test_window_list_skips_windows_without_a_darling_owner(self):
        connection = self.patched('cocotron', CONNECTION)
        self.assertIn('query->owner = X11WindowOwnerPID(query->display, query->window);', connection)
        listing = block(connection, '-(NSArray<NSDictionary*>*) copyWindowDescriptions')
        self.assertIn('pid_t owner = ownerOfWindow(_display, client);\n\t\tif (owner <= 0)\n\t\t\tcontinue;',
                      listing)
        self.assertIn('kCGWindowOwnerPID', listing)


if __name__ == '__main__':
    unittest.main()
