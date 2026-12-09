"""CGWindowListCopyWindowInfo only reports windows owned by this Darling container.

On macOS, CoreGraphics window lists only contain windows whose owner PIDs belong
to the local system. On Linux X11/XWayland, enumerating the shared display root
without a container marker also returned host desktop windows carrying host PIDs
that do not exist in Darling's PID namespace.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def patched_lines(path):
    """Added and context lines of one file's section in patches/cocotron.patch."""
    patch = patch_file('cocotron').read_text()
    section = patch.split(f'diff --git a/{path} b/{path}\n', 1)[1].split('\ndiff --git ', 1)[0]
    return '\n'.join(
        line[1:]
        for line in section.splitlines()
        if line.startswith(('+', ' ')) and not line.startswith('+++')
    )


class CGWindowListIsolationTests(unittest.TestCase):
    def test_x11_window_tags_darling_owner_with_container_dev(self):
        x11_window = patched_lines('AppKit/X11.backend/X11Window.m')
        self.assertIn('XInternAtom(_display, "_NET_WM_PID", False)', x11_window)
        self.assertIn('XInternAtom(_display, "_DARLING_WINDOW_OWNER", False)', x11_window)
        self.assertIn('stat("/proc", &procStat)', x11_window)
        self.assertIn('(unsigned char *)darlingOwner, 2);', x11_window)

    def test_x11_display_activation_matches_container_owner(self):
        x11_display = patched_lines('AppKit/X11.backend/X11Display.m')
        start = x11_display.index('Atom ownerAtom = XInternAtom(_display, "_DARLING_WINDOW_OWNER", False);')
        block = x11_display[start:start + 1200]
        self.assertIn('stat("/proc", &procStat)', block)
        self.assertIn('((unsigned long *)value)[0] == (unsigned long)processIdentifier', block)
        self.assertIn('((unsigned long *)value)[1] == containerTag', block)

    def test_cgs_window_list_filters_to_live_container_windows_and_handles_reparenting(self):
        cgs = patched_lines('CoreGraphics/X11.backend/CGSConnectionX11.m')
        self.assertIn('XInternAtom(_display, "_DARLING_WINDOW_OWNER", True)', cgs)
        self.assertIn('XInternAtom(_display, "_NET_CLIENT_LIST_STACKING", True)', cgs)
        self.assertIn('parseDarlingWindowOwner((const unsigned long*)ownerData, length, expectedTag, &pid)', cgs)
        self.assertIn('if (kill(pid, 0) != 0 && errno != EPERM)', cgs)
        self.assertIn('XTranslateCoordinates(display, window, root, 0, 0, &rootX, &rootY, &childReturn)', cgs)
        self.assertIn('encoding: NSISOLatin1StringEncoding', cgs)
        self.assertIn('windowListContains(stacking, stackingCount, window)', cgs)
        # Unmanaged override-redirect popups are emitted before managed stacking windows.
        self.assertLess(
            cgs.index('if (XQueryTree(_display, root,'),
            cgs.index('for (long i = (long) stackingCount - 1; i >= 0; i--)'),
        )
        # Host windows only carry _NET_WM_PID; copyWindowDescriptions must not fall back to it.
        self.assertNotIn('XInternAtom(_display, "_NET_WM_PID"', cgs)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_owner_parsing_and_dedup_helpers(self):
        cgs = patched_lines('CoreGraphics/X11.backend/CGSConnectionX11.m')
        start = cgs.index('static BOOL parseDarlingWindowOwner(')
        end = cgs.index('static NSDictionary* describeDarlingWindow(')
        helpers = cgs[start:end]
        harness = f"""
#include <assert.h>
#include <limits.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

typedef bool BOOL;
#define YES true
#define NO false
typedef unsigned long Window;

{helpers}

int main(void)
{{
    pid_t pid = -1;
    const unsigned long tag = 42UL;

    /* Missing or truncated property (host window) is rejected. */
    assert(!parseDarlingWindowOwner(NULL, 2, tag, &pid));
    unsigned long shortProp[1] = {{ 123UL }};
    assert(!parseDarlingWindowOwner(shortProp, 1, tag, &pid));

    /* Window from another Darling container is rejected. */
    unsigned long otherContainer[2] = {{ 123UL, 99UL }};
    assert(!parseDarlingWindowOwner(otherContainer, 2, tag, &pid));

    /* Zero or out-of-range PIDs are rejected. */
    unsigned long zeroPid[2] = {{ 0UL, tag }};
    assert(!parseDarlingWindowOwner(zeroPid, 2, tag, &pid));
    unsigned long hugePid[2] = {{ (unsigned long)INT_MAX + 1UL, tag }};
    assert(!parseDarlingWindowOwner(hugePid, 2, tag, &pid));

    /* Valid window in this container returns the exact guest PID. */
    unsigned long validOwner[2] = {{ 791UL, tag }};
    assert(parseDarlingWindowOwner(validOwner, 2, tag, &pid));
    assert(pid == 791);

    /* Extra trailing cardinals are tolerated. */
    unsigned long extendedOwner[3] = {{ 1659UL, tag, 0UL }};
    assert(parseDarlingWindowOwner(extendedOwner, 3, tag, &pid));
    assert(pid == 1659);

    /* Deduplication between _NET_CLIENT_LIST_STACKING and XQueryTree(root). */
    Window stacking[3] = {{ 0x100UL, 0x200UL, 0x300UL }};
    assert(windowListContains(stacking, 3, 0x100UL));
    assert(windowListContains(stacking, 3, 0x300UL));
    assert(!windowListContains(stacking, 3, 0x400UL));
    assert(!windowListContains(stacking, 0, 0x100UL));
    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'cgwindowlist_owner.c'
            binary = Path(folder) / 'cgwindowlist_owner'
            source.write_text(harness)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
