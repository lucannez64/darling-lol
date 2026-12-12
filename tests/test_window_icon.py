"""Windows publish the application icon from PNG and JPEG 2000 .icns files.

iconutil, Xcode and Icon Composer write .icns entries (ic07-ic14, icp4-icp6)
holding PNG or JPEG 2000 data. Cocotron only decoded the classic RLE bitmaps, so
such an icon decoded to no image, makeWindowIcon() published an empty
_NET_WM_ICON and task bars and switchers showed a generic icon for every window.
JPEG 2000 is decoded with the host's OpenJPEG, loaded through Darling's ELF
bridge on first use.

darling-lol PR #419 fixed both. Upstream darling-cocotron (pinned since
df012cca6) decodes the PNG entries and publishes a bounded _NET_WM_ICON itself;
the JPEG 2000 decoder is still darling-lol's (pr419-icns-jpeg2000).
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import test_runtime_compatibility as sources

# A lossless 4x4 RGBA JP2 written for this test with OpenJPEG: rows of opaque
# red, opaque green, opaque blue and white at alpha 128.
SAMPLE_JP2 = bytes.fromhex(
    '0000000c6a5020200d0a870a00000014667479706a703220000000006a7032200000004f6a703268000000166968647200000004000000040004070700000000000f636f6c720100000000001000000022636465660004000000000001000100000002000200000003000300010000000000d36a703263ff4fff510032000000000004000000040000000000000000000000040000000400000000000000000004070101070101070101070101ff52000c00000001000004040001ff5c00044040ff640025000143726561746564206279204f70656e4a5045472076657273696f6e20322e352e34ff90000a0000000000580001ff93df80a00b890292eac86b876939ce739ce739ce739ce77fdf8088117fb71f3ca5987c64c000000000000000df809810dc35cb19336e77a5a52739ce739ce739ce73cfb41813cdfe6eafefffd9')


def openjpeg_available():
    try:
        import ctypes
        ctypes.CDLL('libopenjp2.so.7')
        return True
    except OSError:
        return False


def patched_lines(path):
    """The file as the cocotron series leaves it."""
    return sources.CompatibilityChecks().patched('cocotron', path)


def between(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first)]


class WindowIconSourceTests(unittest.TestCase):
    def test_icns_decodes_png_entries_through_the_png_source(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        # A truncated element must not read past the file.
        self.assertIn('if (elementLength < 8 || elementLength - 8 > _length - _position) {', icns)
        parse = between(icns, '- (void) parseIcon {', 'uint32_t bitsPerPixel = 0;')
        self.assertIn('uint32_t length = elementLength - 8;', parse)
        self.assertIn('if (isPNGElementType(type) && [self addPNGElementWithLength: length]) {',
                      between(icns, 'uint32_t bitsPerPixel = 0;', 'switch (type) {'))
        add = between(icns, '- (bool) addPNGElementWithLength: (uint32_t) length {', '\n}\n')
        self.assertIn('[O2ImageSource_PNG isPresentInDataProvider: provider]', add)
        self.assertIn('[_images addObject: image];', add)

    def test_window_icon_is_bounded_and_never_empty(self):
        display = patched_lines('AppKit/DarlingDisplay.m')
        pixels = between(display, '- (NSData *) applicationIconPixelsOfSide: (int) side {',
                         '- (void) applicationIconImageChanged {')
        self.assertIn('if (side < 1 || side > 4096)\n        return nil;', pixels)
        self.assertIn('[NSApp _windowApplicationIconImage]', pixels)
        window = patched_lines('CoreGraphics/X11.backend/CGSWindowX11.m')
        icons = between(window, '-(CGError) setToplevelIcons:(NSArray<NSData*>*) icons', '\n}\n')
        # No decodable image publishes no property instead of an empty one.
        self.assertIn('if (property == nil)\n\t\tXDeleteProperty(_display, _window, icon);', icons)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_png_entry_types_and_pixel_conversion(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        window = patched_lines('CoreGraphics/X11.backend/CGSWindowX11.m')
        types = between(icns, 'static bool isPNGElementType(uint32_t type) {', '// Decodes the PNG payload')
        unpremultiply = between(window, 'uint32_t argb = in[p];', 'out[p] = argb;')
        harness = f"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define MIN(a, b) ((a) < (b) ? (a) : (b))

#define BigEndianOSType(a, b, c, d) \\
    ((((uint32_t)(a)) << 24) | (((uint32_t)(b)) << 16) | \\
     (((uint32_t)(c)) << 8) | (((uint32_t)(d)) << 0))

{types}
static unsigned long windowIconPixel(uint32_t pixel) {{
    const uint32_t in[1] = {{pixel}};
    unsigned long p = 0;
    {unpremultiply}
    return argb;
}}

int main(void) {{
    const char *png[] = {{"icp4", "icp5", "icp6", "ic07", "ic08", "ic09",
                          "ic10", "ic11", "ic12", "ic13", "ic14"}};
    for (unsigned i = 0; i < sizeof(png) / sizeof(*png); i++)
        assert(isPNGElementType(BigEndianOSType(png[i][0], png[i][1], png[i][2], png[i][3])));
    const char *classic[] = {{"is32", "il32", "it32", "s8mk", "ICN#", "TOC ", "icnV"}};
    for (unsigned i = 0; i < sizeof(classic) / sizeof(*classic); i++)
        assert(!isPNGElementType(BigEndianOSType(classic[i][0], classic[i][1],
                                              classic[i][2], classic[i][3])));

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
            build = subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-Wno-unused-variable', '-o', str(binary),
                                    str(source)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_jpeg2000_is_loaded_lazily_through_the_elf_bridge(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        loader = between(icns, 'static void icnsLoadOpenJPEG(void) {', 'icnsOpenJPEGLoaded = true;')
        # Non-fatal lookups: a host without OpenJPEG only loses JPEG 2000 icons.
        self.assertIn('_elfcalls->dlopen("libopenjp2.so.7")', loader)
        self.assertIn('_elfcalls->dlsym(library, name)', loader)
        self.assertNotIn('dlopen_fatal', loader)
        self.assertNotIn('dlsym_fatal', loader)
        # #423: concurrent first callers wait for a table filled in full.
        self.assertIn('icnsOpenJPEGAPI = api;', icns)
        lookup = between(icns, 'static const ICNSOpenJPEG *icnsOpenJPEG(void) {', '\n}\n')
        self.assertIn('pthread_once(&icnsOpenJPEGOnce, icnsLoadOpenJPEG);', lookup)
        self.assertNotIn('static int state;', icns)
        parse = between(icns, '- (void) parseIcon {', 'switch (type) {')
        self.assertIn('icnsDecodeJPEG2000(icnsOpenJPEG(), _bytes + _position', parse)
        self.assertIn('[self addRGBAImage: pixels width: jp2Width height: jp2Height];', parse)

    def test_jpeg2000_size_is_bounded_before_and_after_decode(self):
        # #423: the header sizes are checked before decode allocates, and
        # again after decode, which can expand a palette into new components.
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        decode = between(icns, 'static uint8_t *icnsDecodeJPEG2000(', '\n}\n')
        header = decode.index('opj->read_header(')
        bound = decode.index('component->w > kICNSMaxJPEG2000Edge', header)
        decoded = decode.index('opj->decode(codec, stream, image)')
        self.assertLess(bound, decoded)
        self.assertIn('count = image->numcomps;', decode[decoded:])
        self.assertIn('w > kICNSMaxJPEG2000Edge', decode[decoded:])

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    @unittest.skipUnless(openjpeg_available(), 'libopenjp2.so.7 not installed')
    def test_jpeg2000_entry_decodes_to_premultiplied_rgba(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        decoder = between(icns, 'typedef struct ICNSOpenJPEGComponent {',
                          '#ifdef DARLING')
        sample = ', '.join(str(byte) for byte in SAMPLE_JP2)
        harness = f"""
#include <assert.h>
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

{decoder}

static const uint8_t sample[] = {{{sample}}};

int main(void) {{
    void *library = dlopen("libopenjp2.so.7", RTLD_NOW);
    assert(library != NULL);
    ICNSOpenJPEG opj;
#define LOAD(field, name) *(void **) &opj.field = dlsym(library, name); assert(opj.field != NULL);
    LOAD(create_decompress, "opj_create_decompress")
    LOAD(set_default_decoder_parameters, "opj_set_default_decoder_parameters")
    LOAD(setup_decoder, "opj_setup_decoder")
    LOAD(stream_default_create, "opj_stream_default_create")
    LOAD(stream_set_read_function, "opj_stream_set_read_function")
    LOAD(stream_set_skip_function, "opj_stream_set_skip_function")
    LOAD(stream_set_seek_function, "opj_stream_set_seek_function")
    LOAD(stream_set_user_data, "opj_stream_set_user_data")
    LOAD(stream_set_user_data_length, "opj_stream_set_user_data_length")
    LOAD(read_header, "opj_read_header")
    LOAD(decode, "opj_decode")
    LOAD(end_decompress, "opj_end_decompress")
    LOAD(stream_destroy, "opj_stream_destroy")
    LOAD(destroy_codec, "opj_destroy_codec")
    LOAD(image_destroy, "opj_image_destroy")

    uint32_t width = 0, height = 0;
    uint8_t *pixels = icnsDecodeJPEG2000(&opj, sample, sizeof(sample), &width, &height);
    assert(pixels != NULL && width == 4 && height == 4);
    const uint8_t rows[4][4] = {{{{255, 0, 0, 255}}, {{0, 255, 0, 255}},
                                {{0, 0, 255, 255}}, {{128, 128, 128, 128}}}};
    for (int y = 0; y < 4; y++)
        for (int x = 0; x < 4; x++)
            assert(memcmp(pixels + (y * 4 + x) * 4, rows[y], 4) == 0);
    free(pixels);

    /* PNG data, truncated data and garbage are refused without crashing. */
    static const uint8_t png[8] = {{0x89, 'P', 'N', 'G', '\\r', '\\n', 0x1A, '\\n'}};
    assert(icnsDecodeJPEG2000(&opj, png, sizeof(png), &width, &height) == NULL);
    assert(icnsDecodeJPEG2000(&opj, sample, 40, &width, &height) == NULL);
    assert(icnsDecodeJPEG2000(&opj, sample, sizeof(sample) / 2, &width, &height) == NULL);
    return 0;
}}
"""
        with tempfile.TemporaryDirectory(prefix='window-icon-jp2-') as folder:
            source = Path(folder, 'harness.c')
            binary = Path(folder, 'harness')
            source.write_text(harness)
            build = subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-o', str(binary),
                                    str(source), '-ldl'], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
