// SPDX-License-Identifier: GPL-3.0-only
// Negotiate Vivox client formats without initializing or starting any device.
#include <AudioToolbox/AudioUnit.h>
extern "C" {
#include <vDSP/vDSP.h>
}
#include <cstdio>

static bool negotiate(AudioUnitScope scope, AudioUnitElement bus, double rate)
{
    AudioComponentDescription desc = {kAudioUnitType_Output, kAudioUnitSubType_HALOutput,
                                      kAudioUnitManufacturer_Apple, 0, 0};
    AudioComponent component = AudioComponentFindNext(nullptr, &desc);
    AudioUnit unit = nullptr;
    if (!component || AudioComponentInstanceNew(component, &unit) || !unit)
        return false;
    AudioStreamBasicDescription format = {rate, kAudioFormatLinearPCM,
        kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, 8, 1, 8, 2, 32, 0};
    AudioStreamBasicDescription result = {};
    UInt32 size = sizeof(result);
    OSStatus set = AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat,
                                       scope, bus, &format, sizeof(format));
    OSStatus get = AudioUnitGetProperty(unit, kAudioUnitProperty_StreamFormat,
                                       scope, bus, &result, &size);
    AudioComponentInstanceDispose(unit);
    printf("AUHAL bus=%u rate=%.0f set=%d get=%d\n", bus, rate, (int)set, (int)get);
    return !set && !get && size == sizeof(result) && result.mSampleRate == rate &&
           result.mFormatID == format.mFormatID && result.mFormatFlags == format.mFormatFlags &&
           result.mBytesPerPacket == format.mBytesPerPacket &&
           result.mFramesPerPacket == format.mFramesPerPacket &&
           result.mChannelsPerFrame == 2 && result.mBytesPerFrame == 8 &&
           result.mBitsPerChannel == 32;
}

int main()
{
    float input[480], output[480] = {}, gain = 0.5f;
    for (int i = 0; i < 480; ++i) input[i] = (i % 48 - 24) / 32.0f;
    vDSP_vsmul(input, 1, &gain, output, 1, 480);
    for (int i = 0; i < 480; ++i)
        if (output[i] != input[i] * gain) {
            fprintf(stderr, "vDSP gain mismatch at sample %d\n", i);
            return 1;
        }
    puts("GAIN_PASS");
    if (!negotiate(kAudioUnitScope_Input, 0, 32000) ||
        !negotiate(kAudioUnitScope_Output, 1, 44100))
        return 1;
    puts("FORMATS_PASS");
    return 0;
}
