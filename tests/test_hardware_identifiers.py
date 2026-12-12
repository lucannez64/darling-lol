"""Host hardware identifiers stay out of the guest.

A network adapter's MAC address and a monitor's EDID serials are reported
the same way to every OS on the machine. The guest sees per-prefix stand-ins
derived from the identity salt instead: getifaddrs/SIOCGIFCONF link records
(xnu emulation) and the published EDID (iokitd). USB serials are covered in
test_iokit_usb_devices.py.
"""
from pathlib import Path
import ast
import re
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EMULATION = 'darling/src/libsystem_kernel/emulation'


def section(component, path):
    patch = patch_file(component).read_text()
    marker = f'diff --git a/{path} b/{path}\n'
    if marker not in patch:
        raise AssertionError(f'{path} is not in the {component} patch')
    return patch.split(marker, 1)[1].split('\ndiff --git ', 1)[0]


def new_file(component, path):
    body = section(component, path).split('\n@@', 1)[1].split('\n', 1)[1]
    lines = body.splitlines()
    if not all(line.startswith('+') for line in lines if line):
        raise AssertionError(f'{path} is not a new file')
    return '\n'.join(line[1:] for line in lines) + '\n'


def added(component, path):
    return '\n'.join(line[1:] for line in section(component, path).splitlines()
                     if line.startswith('+') and not line.startswith('+++'))


def removed(component, path):
    return '\n'.join(line[1:] for line in section(component, path).splitlines()
                     if line.startswith('-') and not line.startswith('---'))


def apple_ouis():
    source = (ROOT / 'tools/configure-darling-platform.py').read_text()
    block = re.search(r'APPLE_OUIS = tuple\(bytes\.fromhex\(oui\) for oui in \((.*?)\)\)', source, re.S)
    return [bytes.fromhex(oui) for oui in ast.literal_eval('(' + block.group(1) + ')')]


class LinkAddressTests(unittest.TestCase):
    HEADER = f'{EMULATION}/include/common/identity_mac.h'

    def test_both_link_record_paths_use_the_prefix_address(self):
        for path in (f'{EMULATION}/src/xnu_syscall/bsd/helper/misc/sysctl_net.c',
                     f'{EMULATION}/src/xnu_syscall/bsd/helper/ioctl/socket.c'):
            with self.subTest(path=path):
                self.assertIn('#include <darling/emulation/common/identity_mac.h>', added('xnu', path))
                self.assertIn('darling_identity_mac(curr->lifr_name, name_len,', added('xnu', path))
                # The host address is never copied into the record.
                self.assertNotRegex(added('xnu', path), r'memcpy\(LLADDR\(dl\)')
        self.assertIn('\tsrc/common/identity_mac.c\n', section('xnu', f'{EMULATION}/CMakeLists.txt'))
        loader = new_file('xnu', f'{EMULATION}/src/common/identity_mac.c')
        self.assertIn('sys_open(DARLING_IDENTITY_SALT_PATH, BSD_O_RDONLY, 0)', loader)
        self.assertIn('#define DARLING_IDENTITY_SALT_PATH "/private/etc/darling-identity-salt"',
                      new_file('xnu', self.HEADER))

    def test_ouis_match_the_rom_generator(self):
        header = new_file('xnu', self.HEADER)
        table = header[header.index('static const uint8_t apple_ouis[][3] = {'):]
        table = table[:table.index('};')]
        found = [bytes(int(b, 16) for b in group)
                 for group in re.findall(r'\{ 0x(\w\w), 0x(\w\w), 0x(\w\w) \}', table)]
        self.assertEqual(found, apple_ouis())

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_derived_address_is_keyed_stable_and_apple(self):
        ouis = ', '.join('{0x%02x,0x%02x,0x%02x}' % tuple(o) for o in apple_ouis())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'identity_mac.h').write_text(new_file('xnu', self.HEADER))
            (root / 'check.c').write_text('''
#include "identity_mac.h"
#include <assert.h>
#include <string.h>

static const uint8_t ouis[][3] = { %s };

static int apple(const uint8_t mac[6]) {
    for (size_t i = 0; i < sizeof(ouis) / sizeof(ouis[0]); i++)
        if (!memcmp(mac, ouis[i], 3)) return 1;
    return 0;
}

int main(void) {
    // SipHash-2-4 reference vector: key 00..0f, message 00..0e.
    uint8_t key[16], msg[15];
    for (int i = 0; i < 16; i++) key[i] = (uint8_t) i;
    for (int i = 0; i < 15; i++) msg[i] = (uint8_t) i;
    assert(darling_identity_siphash(key, msg, 15) == 0xa129ca6149be45e5ULL);
    assert(darling_identity_siphash(key, msg, 0) == 0x726fdb47dd0e0e31ULL);

    uint8_t salt[32], other[32];
    for (int i = 0; i < 32; i++) { salt[i] = (uint8_t) (i * 7 + 1); other[i] = (uint8_t) (i * 11 + 3); }
    const uint8_t host[6] = { 0xd8, 0x5e, 0xd3, 0x12, 0x34, 0x56 };
    const uint8_t host2[6] = { 0xd8, 0x5e, 0xd3, 0x12, 0x34, 0x57 };
    uint8_t a[6], b[6], c[6], d[6], e[6];
    darling_identity_mac_derive(salt, "enp5s0", 6, host, a);
    darling_identity_mac_derive(salt, "enp5s0", 6, host, b);
    darling_identity_mac_derive(other, "enp5s0", 6, host, c);
    darling_identity_mac_derive(salt, "wlan0", 5, host, d);
    darling_identity_mac_derive(salt, "enp5s0", 6, host2, e);
    assert(!memcmp(a, b, 6));            // stable for one adapter in one prefix
    assert(memcmp(a, c, 6));             // another prefix, another address
    assert(memcmp(a, d, 6));             // another interface, another address
    assert(memcmp(a, e, 6));             // another adapter, another address
    assert(memcmp(a, host, 6));          // never the host's
    assert(apple(a) && apple(c) && apple(d) && apple(e));
    assert(!(a[0] & 3));                 // global unicast, like a Mac's built-in port
    return 0;
}
''' % ouis)
            exe = root / 'check'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', str(root / 'check.c'),
                            '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


class EdidSerialTests(unittest.TestCase):
    def test_published_edid_is_the_rewritten_copy(self):
        mm = added('iokitd', 'src/IODisplayConnectX11.mm')
        self.assertIn('#include "DisplayIdentity.h"', mm)
        helper = mm[mm.index('static NSData* publishedEDID('):]
        helper = helper[:helper.index('\n}\n')]
        self.assertIn('identitySalt(salt)', helper)
        self.assertIn('DisplayIdentity::rewriteSerials(copy.data(), copy.size(),', helper)
        self.assertIn('stream.empty() ? nullptr : stream.data()', helper)
        # The published EDID and the serial number read after it come from the copy.
        self.assertIn('NSData* published = publishedEDID(prop, nitems);', mm)
        self.assertIn('prop = (unsigned char*) [published bytes];', mm)
        self.assertIn('[props setObject: published', mm)
        self.assertIn('[props setObject: [NSData dataWithBytes: prop length: nitems]',
                      removed('iokitd', 'src/IODisplayConnectX11.mm'))

    @unittest.skipUnless(shutil.which('c++'), 'no C++ compiler')
    def test_serials_are_replaced_and_the_checksum_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('DisplayIdentity.h', 'HostUSBDevices.h'):
                (root / name).write_text(new_file('iokitd', f'src/{name}'))
            (root / 'check.cpp').write_text('''
#include "DisplayIdentity.h"
#include <cassert>
#include <cctype>
#include <cstring>
using namespace DisplayIdentity;

static uint8_t checksum(const uint8_t* e) {
    uint8_t s = 0;
    for (int i = 0; i < 128; ++i) s = uint8_t(s + e[i]);
    return s;
}
static void edid(uint8_t* e, bool number, const char* text) {
    memset(e, 0, 128);
    memset(e + 1, 0xff, 6);
    e[8] = 0x10; e[9] = 0xac; e[10] = 0x34; e[11] = 0x12;          // vendor, product
    if (number) { e[12] = 0x4c; e[13] = 0x33; e[14] = 0x30; e[15] = 0x31; }
    e[16] = 12; e[17] = 31;                                         // week, year
    uint8_t* d = e + 90;                                            // third descriptor
    d[3] = 0xff;
    size_t n = strlen(text);
    for (size_t i = 0; i < 13; ++i) d[5 + i] = i < n ? text[i] : (i == n ? 0x0a : 0x20);
    uint8_t* name = e + 108;                                        // a name descriptor stays
    name[3] = 0xfc; memcpy(name + 5, "DELL U2720Q\\n ", 13);
    e[127] = uint8_t(0x100 - checksum(e));
}

int main() {
    uint8_t stream[kStreamLength];
    for (size_t i = 0; i < sizeof(stream); ++i) stream[i] = uint8_t(i * 29 + 7);

    uint8_t real[128], e[128];
    edid(real, true, "7XK2P93");
    memcpy(e, real, 128);
    assert(serialMaterial(e, 128).size() == 8 + 13);
    assert(rewriteSerials(e, 128, stream, sizeof(stream)));
    assert(checksum(e) == 0);
    assert(memcmp(e + 12, real + 12, 4) != 0);                      // number replaced
    assert(!memcmp(e + 8, real + 8, 4) && e[16] == 12 && e[17] == 31); // vendor/product/date kept
    assert(!memcmp(e + 108, real + 108, 18));                       // other descriptors kept
    const uint8_t* t = e + 95;
    assert(memcmp(t, real + 95, 7) != 0);
    assert(isdigit(t[0]) && isupper(t[1]) && isupper(t[2]) && isdigit(t[3]));
    assert(t[7] == 0x0a && t[8] == 0x20 && t[12] == 0x20);

    // A monitor that reports no number keeps 0.
    edid(real, false, "ABC");
    memcpy(e, real, 128);
    assert(rewriteSerials(e, 128, stream, sizeof(stream)));
    assert(!e[12] && !e[13] && !e[14] && !e[15] && checksum(e) == 0);

    // Without a stream (no salt) both serials are cleared.
    edid(real, true, "7XK2P93");
    memcpy(e, real, 128);
    assert(rewriteSerials(e, 128, nullptr, 0));
    assert(!e[12] && !e[13] && !e[14] && !e[15]);
    assert(e[95] == 0x0a && e[96] == 0x20 && checksum(e) == 0);

    // A short EDID is left alone.
    assert(!rewriteSerials(e, 64, stream, sizeof(stream)));
    return 0;
}
''')
            exe = root / 'check'
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', str(root / 'check.cpp'),
                            '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    unittest.main()
