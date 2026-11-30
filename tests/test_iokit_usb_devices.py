"""Tests for iokitd HostUSBDevices discovery and IOKitUser IOUSBDeviceInterface plugin."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
IOKITD_PATCH = ROOT / 'patches/iokitd.patch'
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


class IokitUsbDevicesTests(unittest.TestCase):
    def test_iokitd_and_iokituser_patches_wire_usb_enumeration(self):
        iokitd = IOKITD_PATCH.read_text()
        self.assertIn('+	src/IOUSBHostDevice.mm\n', iokitd)
        self.assertIn('+	IOUSBHostDevice::registerSelf(registry);\n', iokitd)
        mm = new_file_from_patch(IOKITD_PATCH, 'src/IOUSBHostDevice.mm')
        self.assertIn('device->registerInPlane(kIOServicePlane, info.registryName.c_str(), IORegistryEntry::root());', mm)
        self.assertIn('device->registerInPlane(kIOUSBPlane, info.registryName.c_str(), IORegistryEntry::root());', mm)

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
    return 0;
}}
''')
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

            # The same port keeps its locationID after Linux re-enumerates
            # the device at a new address.
            (usb_dir / '1-3' / 'devnum').write_text('7\n')
            subprocess.run([str(exe), '7'], check=True)


if __name__ == '__main__':
    unittest.main()
