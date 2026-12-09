"""Windows publish the application icon from PNG and JPEG 2000 .icns files.

iconutil, Xcode and Icon Composer write .icns entries (ic07-ic14, icp4-icp6)
holding PNG or JPEG 2000 data. Cocotron only decoded the classic RLE bitmaps, so
such an icon decoded to no image, makeWindowIcon() published an empty
_NET_WM_ICON and task bars and switchers showed a generic icon for every window.
JPEG 2000 is decoded with the host's OpenJPEG, loaded through Darling's ELF
bridge on first use.
"""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# A lossless 4x4 RGBA JP2 written for this test with OpenJPEG: rows of opaque
# red, opaque green, opaque blue and white at alpha 128.
SAMPLE_JP2 = bytes.fromhex(
    '0000000c6a5020200d0a870a00000014667479706a703220000000006a7032200000004f6a703268000000166968647200000004000000040004070700000000000f636f6c720100000000001000000022636465660004000000000001000100000002000200000003000300010000000000d36a703263ff4fff510032000000000004000000040000000000000000000000040000000400000000000000000004070101070101070101070101ff52000c00000001000004040001ff5c00044040ff640025000143726561746564206279204f70656e4a5045472076657273696f6e20322e352e34ff90000a0000000000580001ff93df80a00b890292eac86b876939ce739ce739ce739ce77fdf8088117fb71f3ca5987c64c000000000000000df809810dc35cb19336e77a5a52739ce739ce739ce73cfb41813cdfe6eafefffd9')

# A lossless 2048x1 gray JP2 written for this test: wider than the decoder's
# 1024 px limit, so it must be refused from its header, before decoding.
WIDE_JP2 = bytes.fromhex(
    '0000000c6a5020200d0a870a00000014667479706a703220000000006a7032200000002d6a703268000000166968647200000001000008000001070700000000000f636f6c7201000000000011000006d16a703263ff4fff510029000000000800000000010000000000000000000008000000000100000000000000000001070101ff52000c00000001000004040001ff5c00044040ff640025000143726561746564206279204f70656e4a5045472076657273696f6e20322e352e34ff90000a00000000065f0001ff93feff7037bed2cd7d44ff5a6bff606f7da59afa89ff34d7ff7037bed2cd7d44ff5a6bff606f7da59afa89ff34d7ff7c0defb4b35f513fed35ff7037bed2cd7d44ff5a6bff781bdf6966bea27fda6bff606f7da59afa89ff34d407f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d521200000000000307f6275739c49d60308f8bcd9c9b569fb11cd816bab84eb7d6d2ead8dbe6f9be6f9be6f9be6266739ce739ce739ce7548480000000000107f627348aa4a7ce5096bd00fd6d23648e8bc8f9be6f9be6f9bed7118e739ce739ce739fe4a94000000000074ceca1f9f072ee66695bd06cd0712c03ea7979797973c5562aaaaaaaaaac15080000000000007f02aff21e6018483c66d00c0829ed28f3605aeae13adf5b4bab636f9be6f9be6f9be6f98999ce739ce739ce739d5212000000000003ffd9')

# A lossless 4x1 J2K codestream of one 8-bit component holding the indices 0-3.
INDEX_J2K = bytes.fromhex(
    'ff4fff510029000000000004000000010000000000000000000000040000000100000000000000000001070101ff52000c00000001000004040001ff5c00044040ff640025000143726561746564206279204f70656e4a5045472076657273696f6e20322e352e34ff90000a0000000000170001ff93df8030065ea9b3787fffd9')


def jp2_box(kind, payload):
    return struct.pack('>I', 8 + len(payload)) + kind + payload


def palette_jp2(codestream, width, height, entries):
    """A JP2 whose single index component maps to RGB through pclr and cmap."""
    ihdr = jp2_box(b'ihdr', struct.pack('>IIHBBBB', height, width, 1, 7, 7, 0, 0))
    colr = jp2_box(b'colr', struct.pack('>BBBI', 1, 0, 0, 16))
    pclr = jp2_box(b'pclr', struct.pack('>HB', len(entries), 3) + bytes([7, 7, 7]) +
                   b''.join(bytes(rgb) for rgb in entries))
    cmap = jp2_box(b'cmap', b''.join(struct.pack('>HBB', 0, 1, channel) for channel in range(3)))
    return (bytes.fromhex('0000000c6a5020200d0a870a') +
            jp2_box(b'ftyp', b'jp2 ' + bytes(4) + b'jp2 ') +
            jp2_box(b'jp2h', ihdr + colr + pclr + cmap) + jp2_box(b'jp2c', codestream))


def openjpeg_available():
    try:
        import ctypes
        ctypes.CDLL('libopenjp2.so.7')
        return True
    except OSError:
        return False


def patched_lines(path):
    """Added and context lines of one file's section in patches/cocotron.patch."""
    patch = patch_file('cocotron').read_text()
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
    def test_parse_icon_dispatches_each_entry_kind(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        parse = between(icns, '- (void) parseIcon {', 'uint32_t bitsPerPixel = 0;')
        self.assertIn('switch (icnsModernEntryKind(type, payload, length, available)) {', parse)
        png = between(parse, 'case kICNSEntryPNG:', 'case kICNSEntryJPEG2000:')
        self.assertIn('[self addPNGImageWithBytes: payload length: length];', png)
        jp2 = between(parse, 'case kICNSEntryJPEG2000:', 'case kICNSEntrySkip:')
        self.assertIn('icnsDecodeJPEG2000(opj, payload, length, &width, &height)', jp2)
        self.assertIn('[self addRGBAImage: pixels width: width height: height];', jp2)
        # Undecodable modern data is stepped over, never past the end of the file.
        skip = parse[parse.index('case kICNSEntrySkip:'):]
        self.assertIn('_position += length <= available ? length : available;', skip)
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

    def test_window_icon_skips_a_rendition_without_pixels(self):
        window = patched_lines('AppKit/X11.backend/X11Window.m')
        icon = between(window, 'static NSData *makeWindowIcon() {', '    res = icon;')
        self.assertIn('if (context == nil) {', icon)
        self.assertIn('if (imageData == NULL) {', icon)
        # A size is taken only once its rendition has been appended in full.
        self.assertLess(icon.index('[icon appendData: data];'), icon.index('[sizes addIndex: edge];'))
        self.assertLess(icon.index('if (imageData == NULL) {'), icon.index('[sizes addIndex: edge];'))

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_png_entry_types_and_pixel_conversion(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        window = patched_lines('AppKit/X11.backend/X11Window.m')
        signatures = between(icns, 'static const uint8_t kICNSPNGSignature[8]',
                             'typedef struct ICNSJPEG2000Stream {')
        types = between(icns, 'static bool isModernIconType(uint32_t type) {',
                        '- (void) addPNGImageWithBytes:')
        pixel = between(window, 'static unsigned long windowIconPixel(uint32_t argb) {',
                        'static NSData *makeWindowIcon() {')
        harness = f"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define BigEndianOSType(a, b, c, d) \\
    ((((uint32_t)(a)) << 24) | (((uint32_t)(b)) << 16) | \\
     (((uint32_t)(c)) << 8) | (((uint32_t)(d)) << 0))

{signatures}
{types}
{pixel}

static size_t put(uint8_t *at, const char *type, const uint8_t *payload, uint32_t length) {{
    uint32_t total = length + 8;
    memcpy(at, type, 4);
    at[4] = total >> 24; at[5] = total >> 16; at[6] = total >> 8; at[7] = total;
    memcpy(at + 8, payload, length);
    return total;
}}

/* Walks entries with parseIcon's arithmetic and records each entry's kind. */
static int walk(const uint8_t *bytes, size_t length, ICNSEntryKind *kinds, int max) {{
    size_t position = 8;
    int count = 0;
    while (position + 8 <= length && count < max) {{
        uint32_t type = BigEndianOSType(bytes[position], bytes[position + 1],
                                        bytes[position + 2], bytes[position + 3]);
        uint32_t entry = ((uint32_t) bytes[position + 4] << 24) | (bytes[position + 5] << 16) |
                         (bytes[position + 6] << 8) | bytes[position + 7];
        position += 8;
        uint32_t size = entry - 8;
        size_t available = length - position;
        kinds[count++] = icnsModernEntryKind(type, bytes + position, size, available);
        position += size <= available ? size : available;
    }}
    return count;
}}

int main(void) {{
    const char *png[] = {{"icp4", "icp5", "icp6", "ic07", "ic08", "ic09",
                          "ic10", "ic11", "ic12", "ic13", "ic14"}};
    for (unsigned i = 0; i < sizeof(png) / sizeof(*png); i++)
        assert(isModernIconType(BigEndianOSType(png[i][0], png[i][1], png[i][2], png[i][3])));
    const char *classic[] = {{"is32", "il32", "it32", "s8mk", "ICN#", "TOC ", "icnV"}};
    for (unsigned i = 0; i < sizeof(classic) / sizeof(*classic); i++)
        assert(!isModernIconType(BigEndianOSType(classic[i][0], classic[i][1],
                                              classic[i][2], classic[i][3])));

    assert(windowIconPixel(0x00000000u) == 0);
    assert(windowIconPixel(0x00123456u) == 0);
    assert(windowIconPixel(0xFF102030u) == 0xFF102030ul);
    /* Half-transparent premultiplied white is opaque white at alpha 0x80. */
    assert(windowIconPixel(0x80808080u) == 0x80FFFFFFul);
    assert(windowIconPixel(0x80402000u) == 0x807F3F00ul);
    /* Malformed input (color above alpha) saturates instead of overflowing. */
    assert(windowIconPixel(0x10FF0000u) == 0x10FF0000ul);

    /* A synthetic .icns: garbage in a modern entry, then PNG, JPEG 2000 (JP2
     * and raw codestream), a classic bitmap, and a modern entry running past
     * the file. The malformed entry must not stop the walk. */
    static const uint8_t garbage[16] = {{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16}};
    uint8_t pngEntry[16] = {{0}}, jp2Entry[16] = {{0}}, j2kEntry[8] = {{0}}, rle[8] = {{0}};
    memcpy(pngEntry, kICNSPNGSignature, 8);
    memcpy(jp2Entry, kICNSJP2Signature, 12);
    memcpy(j2kEntry, kICNSJ2KSignature, 4);
    uint8_t file[256];
    size_t at = 8;
    at += put(file + at, "ic08", garbage, sizeof(garbage));
    at += put(file + at, "ic07", pngEntry, sizeof(pngEntry));
    at += put(file + at, "ic09", jp2Entry, sizeof(jp2Entry));
    at += put(file + at, "ic10", j2kEntry, sizeof(j2kEntry));
    at += put(file + at, "is32", rle, sizeof(rle));
    at += put(file + at, "ic14", pngEntry, sizeof(pngEntry));
    at -= 4; /* the last entry claims 4 bytes more than the file holds */
    memcpy(file, "icns", 4);
    file[4] = at >> 24; file[5] = at >> 16; file[6] = at >> 8; file[7] = at;
    ICNSEntryKind kinds[8];
    int count = walk(file, at, kinds, 8);
    const ICNSEntryKind expected[] = {{kICNSEntrySkip, kICNSEntryPNG, kICNSEntryJPEG2000,
                                       kICNSEntryJPEG2000, kICNSEntryClassic, kICNSEntrySkip}};
    assert(count == 6);
    for (int i = 0; i < count; i++)
        assert(kinds[i] == expected[i]);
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

    def test_jpeg2000_is_loaded_lazily_through_the_elf_bridge(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        loader = between(icns, 'static void icnsLoadOpenJPEG(void) {',
                         'static const ICNSOpenJPEG *icnsOpenJPEG(void) {')
        getter = between(icns, 'static const ICNSOpenJPEG *icnsOpenJPEG(void) {', '\n}\n')
        # Concurrent first callers wait for one completed lookup.
        self.assertIn('pthread_once(&icnsOpenJPEGOnce, icnsLoadOpenJPEG);', getter)
        self.assertIn('static pthread_once_t icnsOpenJPEGOnce = PTHREAD_ONCE_INIT;', icns)
        # The shared table is published only after every symbol resolved.
        self.assertLess(loader.index('opj_image_destroy'), loader.index('icnsOpenJPEGLoaded = true;'))
        # Non-fatal lookups: a host without OpenJPEG only loses JPEG 2000 icons.
        self.assertIn('_elfcalls->dlopen("libopenjp2.so.7")', loader)
        self.assertIn('_elfcalls->dlsym(library, name)', loader)
        self.assertNotIn('dlopen_fatal', loader)
        self.assertNotIn('dlsym_fatal', loader)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    @unittest.skipUnless(openjpeg_available(), 'libopenjp2.so.7 not installed')
    def test_jpeg2000_entry_decodes_to_premultiplied_rgba(self):
        icns = patched_lines('Onyx2D/O2ImageSource_ICNS.m')
        decoder = between(icns, 'typedef struct ICNSOpenJPEGComponent {',
                          '#ifdef DARLING')
        sample = ', '.join(str(byte) for byte in SAMPLE_JP2)
        wide = ', '.join(str(byte) for byte in WIDE_JP2)
        palette = ', '.join(str(byte) for byte in palette_jp2(
            INDEX_J2K, 4, 1, [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]))
        harness = f"""
#include <assert.h>
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

{decoder}

static const uint8_t sample[] = {{{sample}}};
static const uint8_t wide[] = {{{wide}}};
static const uint8_t palette[] = {{{palette}}};

static int (*real_decode)(void *, void *, ICNSOpenJPEGImage *);
static int decodes;
static int counting_decode(void *codec, void *stream, ICNSOpenJPEGImage *image) {{
    decodes++;
    return real_decode(codec, stream, image);
}}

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
    (void) kICNSPNGSignature; /* used by the entry classifier, not by this harness */
    real_decode = opj.decode;
    opj.decode = counting_decode;

    uint32_t width = 0, height = 0;
    uint8_t *pixels = icnsDecodeJPEG2000(&opj, sample, sizeof(sample), &width, &height);
    assert(pixels != NULL && width == 4 && height == 4);
    assert(decodes == 1);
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

    /* A palette (pclr) expands one index component into RGB during decode, which
     * replaces image->comps and image->numcomps: the colors must survive. */
    pixels = icnsDecodeJPEG2000(&opj, palette, sizeof(palette), &width, &height);
    assert(pixels != NULL && width == 4 && height == 1);
    const uint8_t mapped[16] = {{255, 0, 0, 255,  0, 255, 0, 255,  0, 0, 255, 255,
                                 255, 255, 255, 255}};
    assert(memcmp(pixels, mapped, sizeof(mapped)) == 0);
    free(pixels);

    /* Oversized: refused from the header, before OpenJPEG decodes anything. */
    decodes = 0;
    assert(icnsDecodeJPEG2000(&opj, wide, sizeof(wide), &width, &height) == NULL);
    assert(decodes == 0);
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


class PNGAlphaTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_png_alpha_is_premultiplied_not_clamped(self):
        png = patched_lines('Onyx2D/O2ImageSource_PNG.m')
        # The hunk ends with the loop.
        loop = png[png.index('    int i;\n    for (i = 0; i < bytesPerRow * height; i += 4) {'):]
        self.assertNotIn('MIN(r, a)', loop)
        harness = f"""
#include <assert.h>
#include <string.h>

int main(void) {{{{
    int bytesPerRow = 16, height = 1;
    unsigned char pixels[16] = {{{{64, 255, 0, 128,   10, 20, 30, 255,   200, 100, 50, 0,
                                  255, 255, 255, 1}}}};
{{loop}}
    const unsigned char expected[16] = {{{{32, 128, 0, 128,   10, 20, 30, 255,   0, 0, 0, 0,
                                          1, 1, 1, 1}}}};
    assert(memcmp(pixels, expected, sizeof(expected)) == 0);
    return 0;
}}}}
"""
        with tempfile.TemporaryDirectory(prefix='png-alpha-') as folder:
            source = Path(folder, 'harness.c')
            binary = Path(folder, 'harness')
            source.write_text(harness.format(loop=loop))
            build = subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-o', str(binary),
                                    str(source)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
