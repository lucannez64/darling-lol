"""Windows publish the application icon from PNG-only .icns files.

iconutil and Xcode have written .icns files whose entries (ic07-ic14, icp4-icp6)
hold PNG data since OS X 10.7. Cocotron only decoded the classic RLE bitmaps, so
such an icon decoded to no image, makeWindowIcon() published an empty
_NET_WM_ICON and task bars and switchers showed a generic icon for every window.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def patched_lines(path):
    """Added and context lines of one file's section in patches/cocotron.patch."""
    patch = (ROOT / 'patches/cocotron.patch').read_text()
    section = patch.split(f'diff --git a/{path} b/{path}\n', 1)[1].split('\ndiff --git ', 1)[0]
    return '\n'.join(
        line[1:]
        for line in section.splitlines()
        if line.startswith(('+', ' ')) and not line.startswith('+++')
    )


def between(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first)]


class WindowIconSourceTests(unittest.TestCase):
    def test_icns_decodes_png_entries_through_the_png_source(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        parse = between(icns, '- (void) parseIcon {', 'falls through below.')
        self.assertIn('isPNGIconType(type) && length >= sizeof(pngSignature)', icns)
        self.assertIn('memcmp(_bytes + _position, pngSignature, sizeof(pngSignature)) == 0', icns)
        self.assertIn('static const uint8_t pngSignature[8]', parse)
        # A truncated entry must not read past the file.
        self.assertIn('length <= _length - _position', icns)
        add = between(icns, '- (void) addPNGImageWithBytes:', '- (void) parseIcon {')
        self.assertIn('[O2ImageSource newImageSourceWithData:', add)
        self.assertIn('[_images addObject: image];', add)

    def test_window_icon_is_bounded_and_never_empty(self):
        window = patched_lines('AppKit/X11.backend/X11Window.m')
        icon = between(window, 'static NSData *makeWindowIcon() {', '    res = icon;')
        self.assertIn('@"CFBundleIconName"', icon)
        self.assertIn('edge > kMaxWindowIconEdge && i != smallest', icon)
        self.assertIn('[sizes containsIndex: edge]', icon)
        self.assertIn('windowIconPixel(imageData[p])', icon)
        # No decodable image publishes no property instead of an empty one.
        self.assertIn('if ([icon length] == 0) {', icon)
        self.assertIn('enum { kMaxWindowIconEdge = 256 };', window)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_png_entry_types_and_pixel_conversion(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        window = patched_lines('AppKit/X11.backend/X11Window.m')
        types = between(icns, 'static bool isPNGIconType(uint32_t type) {',
                        '- (void) addPNGImageWithBytes:')
        pixel = between(window, 'static unsigned long windowIconPixel(uint32_t argb) {',
                        'static NSData *makeWindowIcon() {')
        harness = f"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>

#define BigEndianOSType(a, b, c, d) \\
    ((((uint32_t)(a)) << 24) | (((uint32_t)(b)) << 16) | \\
     (((uint32_t)(c)) << 8) | (((uint32_t)(d)) << 0))

{types}
{pixel}

int main(void) {{
    const char *png[] = {{"icp4", "icp5", "icp6", "ic07", "ic08", "ic09",
                          "ic10", "ic11", "ic12", "ic13", "ic14"}};
    for (unsigned i = 0; i < sizeof(png) / sizeof(*png); i++)
        assert(isPNGIconType(BigEndianOSType(png[i][0], png[i][1], png[i][2], png[i][3])));
    const char *classic[] = {{"is32", "il32", "it32", "s8mk", "ICN#", "TOC ", "icnV"}};
    for (unsigned i = 0; i < sizeof(classic) / sizeof(*classic); i++)
        assert(!isPNGIconType(BigEndianOSType(classic[i][0], classic[i][1],
                                              classic[i][2], classic[i][3])));

    assert(windowIconPixel(0x00000000u) == 0);
    assert(windowIconPixel(0x00123456u) == 0);
    assert(windowIconPixel(0xFF102030u) == 0xFF102030ul);
    /* Half-transparent premultiplied white is opaque white at alpha 0x80. */
    assert(windowIconPixel(0x80808080u) == 0x80FFFFFFul);
    assert(windowIconPixel(0x80402000u) == 0x807F3F00ul);
    /* Malformed input (color above alpha) saturates instead of overflowing. */
    assert(windowIconPixel(0x10FF0000u) == 0x10FF0000ul);
    return 0;
}}
"""
        with tempfile.TemporaryDirectory(prefix='window-icon-') as folder:
            source = Path(folder, 'harness.c')
            binary = Path(folder, 'harness')
            source.write_text(harness)
            build = subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-o', str(binary),
                                    str(source)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
