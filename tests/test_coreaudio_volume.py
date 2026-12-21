"""CoreAudio devices keep and report their volume and mute.

darling-lol stored the volume and mute of a device in AudioHardwareImpl, which only
returned 1.0 and ignored writes. #412: upstream darling (ecc27af9) implements them
in both backends against the sound server: AudioHardwareImplPADevice for PulseAudio
(src/CoreAudio/CoreAudio/pulse) and AudioHardwareImplPW for PipeWire, which keeps a
local value when there is no server (src/CoreAudio/CoreAudio/pipewire). These checks
read those files as the darling queue leaves them.
"""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

PULSE = 'src/CoreAudio/CoreAudio/pulse/AudioHardwareImplPADevice.cpp'
PIPEWIRE = 'src/CoreAudio/CoreAudio/pipewire/AudioHardwareImplPW.cpp'


def method(text, name):
    start = text.index(name)
    opening = text.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


class CoreAudioVolumeMuteTests(unittest.TestCase):
    def test_header_declares_the_decibel_range(self):
        header = patched_text('darling', 'src/CoreAudio/include/CoreAudio/AudioHardware.h')
        self.assertIn("kAudioDevicePropertyVolumeRangeDecibels = 'vdb#',", header)

    def test_pulseaudio_devices_read_and_write_the_server_volume(self):
        text = patched_text('darling', PULSE)
        get = method(text, 'OSStatus AudioHardwareImplPADevice::getPropertyData(')
        self.assertRegex(get, r'case kAudioDevicePropertyVolumeScalar:\s*case kAudioDevicePropertyVolumeDecibels:')
        self.assertIn('case kAudioDevicePropertyVolumeRangeDecibels:', get)
        self.assertRegex(get, r'case kAudioDevicePropertyMute:[\s\S]*?replyUInt32\(ioDataSize, outData, s\.mute \? 1 : 0\);')
        put = method(text, 'OSStatus AudioHardwareImplPADevice::setPropertyData(')
        self.assertRegex(put, r'return setVolume\(inAddress->mSelector, inAddress->mScope, inAddress->mElement, \*static_cast<const Float32\*>\(inData\)\);')
        self.assertIn('return setMute(*static_cast<const UInt32*>(inData) != 0);', put)
        self.assertRegex(put, r'if \(inDataSize != sizeof\(Float32\) \|\| !inData\)\s*return kAudioHardwareBadPropertySizeError;')

    def test_pipewire_devices_keep_a_volume_without_a_server(self):
        text = patched_text('darling', PIPEWIRE)
        get = method(text, 'OSStatus AudioHardwareImplPW::devicePropertyData(')
        self.assertIn('Float32 volume = m_volume.load(std::memory_order_relaxed);', get)
        self.assertIn('UInt32 muted32 = m_mute.load(std::memory_order_relaxed);', get)
        put = method(text, 'OSStatus AudioHardwareImplPW::setPropertyData(')
        for selector in ('kAudioDevicePropertyVolumeScalar', 'kAudioDevicePropertyMute'):
            self.assertRegex(put, r'case %s:[\s\S]*?notifyPropertyChanged\(%s,' % (selector, selector))


if __name__ == '__main__':
    unittest.main()
