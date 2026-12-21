"""Tests for iokitd HostUSBDevices discovery and IOKitUser IOUSBDeviceInterface plugin."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
IOKITD_PATCH = patch_file('iokitd')
IOKITUSER_PATCH = ROOT / 'patches/IOKitUser.patch'


def new_file_from_patch(patch_path, relpath):
    patch = patch_path.read_text()
    section = re.search(
        r'(?ms)^diff --git a/%s b/%s\n.*?^@@ [^\n]*\n(.*?)(?=^diff --git |\Z)'
        % (re.escape(relpath), re.escape(relpath)),
        patch,
    )
    if not section:
        raise AssertionError(f'{relpath} is not a new file in {patch_path}')
    lines = section.group(1).splitlines(keepends=True)
    if not all(line.startswith('+') for line in lines):
        raise AssertionError(f'{relpath} section has non-added lines')
    return ''.join(line[1:] for line in lines)


def added_to_file(patch_path, relpath):
    section = patch_path.read_text().split(f'diff --git a/{relpath} b/{relpath}\n', 1)[1]
    section = section.split('\ndiff --git ', 1)[0]
    return ''.join(line[1:] + '\n' for line in section.splitlines()
                   if line.startswith('+') and not line.startswith('+++'))


class IokitUsbDevicesTests(unittest.TestCase):
    def test_iokitd_and_iokituser_patches_wire_usb_enumeration(self):
        iokitd = IOKITD_PATCH.read_text()
        self.assertIn('+	src/IOUSBHostDevice.mm\n', iokitd)
        self.assertIn('+	IOUSBHostDevice::registerSelf(registry);\n', iokitd)
        mm = new_file_from_patch(IOKITD_PATCH, 'src/IOUSBHostDevice.mm')
        self.assertIn('device->registerInPlane(kIOServicePlane, info.registryName.c_str(), IORegistryEntry::root());', mm)
        self.assertIn('device->registerInPlane(kIOUSBPlane, info.registryName.c_str(), IORegistryEntry::root());', mm)
        # Discovery runs once at startup; if the host sysfs was not visible then,
        # a short re-scan timer in main.mm recovers the devices and stops once any
        # appear. refreshRegistration dedupes by locationID so re-scans never
        # double-register a port.
        self.assertIn('refreshRegistration', mm)
        self.assertIn('registeredPorts.insert(info.sysfsName)', mm)
        self.assertNotIn('registeredLocations', mm)
        # The port is recorded only after the device is published, so a failed
        # publication is retried on the next scan.
        loop = mm[mm.index('if (registeredPorts.count(info.sysfsName))'):]
        self.assertLess(loop.index('registerInPlane(kIOUSBPlane'),
                        loop.index('registeredPorts.insert(info.sysfsName)'))
        # IOService::matches() reads only matchingDictionary(), so descriptor-
        # qualified queries need the descriptor fields there.
        matching = mm[mm.index('NSDictionary* IOUSBHostDevice::matchingDictionary()'):]
        matching = matching[:matching.index('\n}\n')]
        for key in ('@"idVendor": @(m_info.vendorId)', '@"idProduct": @(m_info.productId)',
                    '@"locationID": @(m_info.locationId)', '@"IOProviderClass"'):
            self.assertIn(key, matching)
        self.assertIn('+	scheduleUsbRediscovery(queue);\n', iokitd)
        self.assertIn('dispatch_source_cancel(timer)', iokitd)
        self.assertIn('IOUSBHostDevice::refreshRegistration(ServiceRegistry::instance())', iokitd)

        iokituser = IOKITUSER_PATCH.read_text()
        self.assertIn('CFEqual(pluginType, kIOUSBDeviceUserClientTypeID)', iokituser)
        self.assertIn('_IOUSBCreateDevicePlugInInterface', iokituser)
        self.assertIn('devGetVendor', iokituser)
        self.assertIn('devGetProduct', iokituser)
        self.assertIn('devDeviceRequest', iokituser)
        self.assertIn('devGetManufacturerStringIndex', iokituser)
        self.assertIn('devGetProductStringIndex', iokituser)
        self.assertIn('devGetSerialNumberStringIndex', iokituser)
        self.assertIn('IOObjectRetain(obj->service);', iokituser)
        self.assertIn('IOObjectRelease(obj->service);', iokituser)
        # Every interface version QueryInterface accepts (up to 300) must get
        # a vtable with all of its slots; 320 and later stay unsupported.
        self.assertIn('static IOUSBDeviceInterface300 gUSBDeviceVtbl = {', iokituser)
        self.assertNotIn('static IOUSBDeviceInterface182 gUSBDeviceVtbl', iokituser)
        for slot in ('devReEnumerate,', 'devGetBusMicroFrameNumber,',
                     'devGetIOUSBLibVersion,', 'devGetBusFrameNumberWithTime,'):
            self.assertIn('+    ' + slot + '\n', iokituser)
        self.assertNotIn('kIOUSBDeviceInterfaceID320', iokituser)

    @unittest.skipUnless(shutil.which('c++'), 'no C++ compiler')
    def test_host_usb_sysfs_discovery_filters_root_hubs_and_interfaces(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'HostUSBDevices.h').write_text(
                new_file_from_patch(IOKITD_PATCH, 'src/HostUSBDevices.h')
            )
            usb_dir = root / 'sys/bus/usb/devices'
            usb_dir.mkdir(parents=True)

            def add_dev(name, files):
                d = usb_dir / name
                d.mkdir()
                for k, v in files.items():
                    (d / k).write_text(v + '\n')

            # Real keyboard peripheral
            add_dev('1-3', {
                'idVendor': '258a', 'idProduct': '0016', 'bcdDevice': '0001',
                'bDeviceClass': '00', 'bDeviceSubClass': '00', 'bDeviceProtocol': '00',
                'busnum': '1', 'devnum': '2',
                'manufacturer': 'BY Tech', 'product': 'Usb Gaming Keyboard', 'serial': 'SN123',
            })
            # Real device without string descriptors
            add_dev('1-5', {
                'idVendor': '8087', 'idProduct': '0029', 'bcdDevice': '0001',
                'bDeviceClass': 'e0', 'bDeviceSubClass': '01', 'bDeviceProtocol': '01',
                'busnum': '1', 'devnum': '3',
            })
            # Linux virtual root hub (must be skipped!)
            add_dev('usb1', {
                'idVendor': '1d6b', 'idProduct': '0002', 'bcdDevice': '0703',
                'bDeviceClass': '09', 'busnum': '1', 'devnum': '1',
                'manufacturer': 'Linux xhci-hcd', 'product': 'xHCI Host Controller',
            })
            # Non-usb*-named 0x1d6b root hub (must also be skipped!)
            add_dev('2-0', {
                'idVendor': '1d6b', 'idProduct': '0003',
                'bDeviceClass': '09', 'busnum': '2', 'devnum': '1',
            })
            # Interface entry (must be skipped!)
            add_dev('1-3:1.0', {
                'bInterfaceClass': '03',
            })

            cpp = root / 'check.cpp'
            exe = root / 'check'
            cpp.write_text(f'''
#include "HostUSBDevices.h"
#include <cassert>
#include <cstdlib>

int main(int argc, char** argv) {{
    unsigned expectAddress = argc > 1 ? static_cast<unsigned>(std::atoi(argv[1])) : 2u;
    auto devs = HostUSBDevices::discover("{root}");
    assert(devs.size() == 2);

    assert(devs[0].vendorId == 0x258a);
    assert(devs[0].productId == 0x0016);
    assert(devs[0].busNumber == 1);
    assert(devs[0].deviceAddress == expectAddress);
    assert(devs[0].locationId == 0x01300000u);
    assert(devs[0].manufacturer == "BY Tech");
    assert(devs[0].product == "Usb Gaming Keyboard");
    assert(devs[0].serial == "SN123");
    assert(devs[0].registryName == "Usb Gaming Keyboard@01300000");

    assert(devs[1].vendorId == 0x8087);
    assert(devs[1].productId == 0x0029);
    assert(devs[1].deviceClass == 0xe0);
    assert(devs[1].locationId == 0x01500000u);
    assert(devs[1].manufacturer.empty());
    assert(devs[1].product.empty());
    assert(devs[1].registryName == "IOUSBHostDevice@01500000");

    // locationID names the port chain, never the device address.
    assert(HostUSBDevices::locationIdFromSysfsName("2-1.4.2", 2) == 0x02142000u);
    assert(HostUSBDevices::locationIdFromSysfsName("1-12", 1) == 0x01c00000u);
    assert(HostUSBDevices::locationIdFromSysfsName("1-20", 1) == 0x01f00000u);
    assert(HostUSBDevices::locationIdFromSysfsName("3-1.1.1.1.1.1.1", 3) == 0x03111111u);

    // Ports above 15 saturate the locationID nibble (1-15 and 1-16 both give
    // 0x01f00000), so the registry name must still distinguish them, while a
    // normal (<=15) port keeps the plain Apple-style name.
    assert(HostUSBDevices::sanitizeRegistryName("Hub Dev", 0x01300000u, "1-3") == "Hub Dev@01300000");
    std::string n15 = HostUSBDevices::sanitizeRegistryName("Hub Dev", 0x01f00000u, "1-15");
    std::string n16 = HostUSBDevices::sanitizeRegistryName("Hub Dev", 0x01f00000u, "1-16");
    assert(n15 != n16);
    // Stable: the same port yields the same name regardless of USB address.
    assert(n16 == HostUSBDevices::sanitizeRegistryName("Hub Dev", 0x01f00000u, "1-16"));
    return 0;
}}
''')
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

            # The same port keeps its locationID after Linux re-enumerates
            # the device at a new address.
            (usb_dir / '1-3' / 'devnum').write_text('7\n')
            subprocess.run([str(exe), '7'], check=True)

    def test_published_usb_serial_is_a_salted_stand_in(self):
        # The host serial is a real hardware identifier, so the published
        # device carries a per-prefix stand-in and never the sysfs value.
        mm = new_file_from_patch(IOKITD_PATCH, 'src/IOUSBHostDevice.mm')
        ctor = mm[mm.index('IOUSBHostDevice::IOUSBHostDevice('):]
        ctor = ctor[:ctor.index('\n}\n')]
        self.assertIn('m_info.serial = syntheticSerial(info.vendorId, info.productId, info.serial);', ctor)

        serials = new_file_from_patch(IOKITD_PATCH, 'src/HostSerials.mm')
        synth = serials[serials.index('std::string syntheticSerial('):]
        synth = synth[:synth.index('\n}\n')]
        # No salt, no serial: an unsalted hash of a published algorithm maps
        # back to the real value.
        self.assertRegex(synth, r'if \(!identitySalt\(salt\)\)\s*return \{\};')
        for part in ('CC_SHA256_Update(&ctx, salt, sizeof(salt));',
                     'vendorId >> 8', 'productId >> 8',
                     'CC_SHA256_Update(&ctx, real.data()',
                     'HostUSBDevices::shapeSyntheticSerial(real'):
            self.assertIn(part, synth)
        # The properties read only m_info, which the constructor rewrote.
        props = mm[mm.index('NSDictionary* IOUSBHostDevice::getProperties()'):]
        self.assertNotIn('info.serial', props.replace('m_info.serial', ''))

        # The salt is created when iokitd starts, whatever devices the host has:
        # libsystem_kernel derives the MAC addresses from it too.
        platform = added_to_file(IOKITD_PATCH, 'src/IOPlatformExpertDevice.mm')
        self.assertIn('if (!identitySalt(salt))', platform)
        self.assertIn('bool identitySalt(unsigned char salt[32]);',
                      new_file_from_patch(IOKITD_PATCH, 'src/HostSerials.h'))
        self.assertIn('+\tsrc/HostSerials.mm\n', IOKITD_PATCH.read_text())

    def test_published_hid_serials_are_the_same_stand_ins(self):
        # Upstream's HID services publish the USB serial, or the address of a
        # Bluetooth device, of the same hardware.
        hid = added_to_file(IOKITD_PATCH, 'src/IOHIDHostIdentity.mm')
        helper = hid[hid.index('static void replaceSerial('):]
        helper = helper[:helper.index('\n}\n')]
        self.assertIn('syntheticSerial([props[@"VendorID"] unsignedIntValue],', helper)
        self.assertIn('[props removeObjectForKey: @"SerialNumber"];', helper)
        # Both ways out of IOHIDApplyHostIdentity: with and without a USB identity.
        self.assertEqual(hid.count('\treplaceSerial(props);'), 2)

    @unittest.skipUnless(shutil.which('c++'), 'no C++ compiler')
    def test_synthetic_usb_serial_keeps_the_shape_of_the_real_one(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'HostUSBDevices.h').write_text(
                new_file_from_patch(IOKITD_PATCH, 'src/HostUSBDevices.h')
            )
            cpp = root / 'check.cpp'
            exe = root / 'check'
            cpp.write_text('''
#include "HostUSBDevices.h"
#include <cassert>
#include <cctype>
#include <string>
using HostUSBDevices::shapeSyntheticSerial;

static std::string shape(const std::string& real, unsigned char seed) {
    unsigned char stream[256];
    for (unsigned i = 0; i < sizeof(stream); ++i) stream[i] = (unsigned char)(seed + i * 37);
    return shapeSyntheticSerial(real, stream, sizeof(stream));
}
static bool all(const std::string& s, int (*pred)(int)) {
    for (unsigned char c : s) if (!pred(c)) return false;
    return !s.empty();
}
static int upperHex(int c) { return isdigit(c) || (c >= 'A' && c <= 'F'); }
static int lowerHex(int c) { return isdigit(c) || (c >= 'a' && c <= 'f'); }

int main() {
    // Upper-case hex stays upper-case hex of the same length, and changes.
    std::string hex = shape("0123ABCDEF4567", 1);
    assert(hex.size() == 14 && all(hex, upperHex) && hex != "0123ABCDEF4567");
    // Lower-case hex stays lower-case hex.
    assert(all(shape("a1b2c3d4", 2), lowerHex));
    // Mixed serials keep each character class and the separators.
    std::string mixed = shape("SN-12x.Q9", 3);
    assert(mixed.size() == 9);
    assert(isupper((unsigned char)mixed[0]) && isupper((unsigned char)mixed[1]));
    assert(mixed[2] == '-' && mixed[6] == '.');
    assert(isdigit((unsigned char)mixed[3]) && isdigit((unsigned char)mixed[4]));
    assert(islower((unsigned char)mixed[5]) && isdigit((unsigned char)mixed[8]));
    // The same stream gives the same value; another stream another value.
    assert(shape("SN123456", 4) == shape("SN123456", 4));
    assert(shape("SN123456", 4) != shape("SN123456", 5));
    // Digits only stays digits only, never hex letters.
    std::string numeric = shape("12345678", 7);
    assert(numeric.size() == 8);
    for (unsigned char c : numeric) assert(isdigit(c));
    // A serial with a character that would be copied as is (non-ASCII text,
    // other punctuation) or with no letter or digit gets no stand-in.
    assert(shape("\\xe8\\xae\\xbe\\xe5\\xa4\\x87A1", 8).empty());
    assert(shape("AB#12", 9).empty());
    assert(shape("----", 10).empty());
    assert(shape(std::string("AB\\0" "12", 5), 11).empty());
    // A stream shorter than the serial yields nothing rather than a prefix.
    unsigned char few[2] = {1, 2};
    assert(shapeSyntheticSerial("ABCDEF", few, sizeof(few)).empty());
    assert(shape("", 6).empty());
    return 0;
}
''')
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    @unittest.skipUnless(shutil.which('c++'), 'no C++ compiler')
    def test_discovery_recovers_devices_added_after_an_empty_scan(self):
        # iokitd's refresh loop relies on discover() re-reading sysfs each call,
        # so a device that was not visible at daemon startup is still found by a
        # later scan, and re-scans dedupe by locationID (the add-only set in
        # IOUSBHostDevice::refreshRegistration).
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'HostUSBDevices.h').write_text(
                new_file_from_patch(IOKITD_PATCH, 'src/HostUSBDevices.h')
            )
            cpp = root / 'check.cpp'
            exe = root / 'check'
            cpp.write_text('''
#include "HostUSBDevices.h"
#include <cassert>
#include <fstream>
#include <set>
#include <string>
#include <sys/stat.h>
using namespace HostUSBDevices;

// Mirrors IOUSBHostDevice::refreshRegistration: keyed by sysfs port name.
static std::set<std::string> reg;
static size_t refresh(const std::string& base) {
    for (const auto& i : discover(base)) reg.insert(i.sysfsName);
    return reg.size();
}
static void mkdev(const std::string& devs, const char* name, const char* vid, const char* pid,
                  const char* bus, const char* dev) {
    std::string d = devs + "/" + name;
    mkdir(d.c_str(), 0755);
    auto w = [&](const char* f, const char* v) { std::ofstream(d + "/" + f) << v << "\\n"; };
    w("idVendor", vid); w("idProduct", pid); w("busnum", bus); w("devnum", dev); w("bDeviceClass", "00");
}
int main(int argc, char** argv) {
    std::string root = argv[1];
    std::string devs = root + "/sys/bus/usb/devices";
    // 1) an empty sysfs (iokitd started before the host was visible) finds nothing
    assert(refresh(root) == 0);
    // 2) a device present on a later scan is picked up
    mkdev(devs, "1-3", "258a", "0016", "1", "2");
    assert(refresh(root) == 1);
    // 3) a second device on another port
    mkdev(devs, "1-5", "8087", "0029", "1", "3");
    assert(refresh(root) == 2);
    // 4) re-scanning with no change does not double-register
    assert(refresh(root) == 2);
    // 5) re-enumeration at a new address keeps the same port, no duplicate
    std::ofstream(devs + "/1-3/devnum") << "7\\n";
    assert(refresh(root) == 2);
    // 6) ports 15 and 16 share a nibble-packed locationID; both still register
    mkdev(devs, "1-15", "1234", "0001", "1", "8");
    mkdev(devs, "1-16", "1234", "0001", "1", "9");
    assert(locationIdFromSysfsName("1-15", 1) == locationIdFromSysfsName("1-16", 1));
    assert(refresh(root) == 4);
    return 0;
}
''')
            (root / 'sys/bus/usb/devices').mkdir(parents=True)
            subprocess.run(['c++', '-std=c++17', '-Wall', str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe), str(root)], check=True)


if __name__ == '__main__':
    unittest.main()
