/* Host end-to-end check for the VideoToolbox decode session: drives the full
 * API chain the way Chromium does -- a format description from H.264
 * parameter sets, a session with an output callback, sample buffers wrapping
 * the compressed stream, and NV12 frames delivered as CVPixelBuffers -- against
 * the same host libraries the wrap_elf step maps into the guest. CoreFoundation
 * is doubled with the minimal functions the chain uses. Run through
 * tools/build-riot-vt-session-check.py. */
#include <CoreMedia/RclolMedia.h>
#include <CoreVideo/CVPixelBuffer.h>
#include <CoreVideo/CVPixelBufferPool.h>
#include <VideoToolbox/VTDecompressionSession.h>
#include "VTH264Core.h"

#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---- CoreFoundation doubles for the shim headers ---- */
const void *kCFNull = &kCFNull;
const CFBooleanRef kCFBooleanTrue = (CFBooleanRef) 1;
const CFBooleanRef kCFBooleanFalse = (CFBooleanRef) 2;
const CFDictionaryKeyCallBacks kCFTypeDictionaryKeyCallBacks = { 0 };
const CFDictionaryValueCallBacks kCFTypeDictionaryValueCallBacks = { 0 };
const CFArrayCallBacks kCFTypeArrayCallBacks = { 0 };

/* Symbols the framework's other translation units own on the guest. */
const CMTime kCMTimeInvalid = { INT64_MIN, 1, 0, 0 };
const CMTime kCMTimeIndefinite = { 0, 1, kCMTimeFlags_Indefinite, 0 };
const CMTime kCMTimePositiveInfinity = { 0, 1, kCMTimeFlags_PositiveInfinity, 0 };
const CMTime kCMTimeNegativeInfinity = { 0, 1, kCMTimeFlags_NegativeInfinity, 0 };
const CMTime kCMTimeZero = { 0, 1, kCMTimeFlags_Valid, 0 };
const CFStringRef kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder =
    (CFStringRef) "UsingHardwareAcceleratedVideoDecoder";
const CFStringRef kVTDecompressionPropertyKey_RealTime = (CFStringRef) "RealTime";

struct RclolCFDict {
    uint32_t magic;
    size_t count;
    const void *keys[16];
    const void *values[16];
};
#define RCMAGIC_DICT 0xC7D1C7

CFTypeRef CFRetain(CFTypeRef t) { return t; }
void CFRelease(CFTypeRef t) { (void) t; }
Boolean CFEqual(const void *a, const void *b) { return a == b; }

CFArrayRef CFArrayCreate(CFAllocatorRef alloc, const void **values, CFIndex count,
                         const CFArrayCallBacks *callbacks)
{
    (void) alloc; (void) values; (void) callbacks; (void) count;
    return (CFArrayRef) calloc(1, 8);
}

CFMutableDictionaryRef CFDictionaryCreateMutableCopy(CFAllocatorRef alloc, CFIndex capacity,
                                                      CFDictionaryRef source)
{
    (void) alloc; (void) capacity;
    struct RclolCFDict *dict = calloc(1, sizeof(*dict));
    dict->magic = RCMAGIC_DICT;
    if (source && ((const struct RclolCFDict *) source)->magic == RCMAGIC_DICT) {
        const struct RclolCFDict *s = (const struct RclolCFDict *) source;
        dict->count = s->count < 16 ? s->count : 16;
        for (size_t i = 0; i < dict->count; ++i) {
            dict->keys[i] = s->keys[i];
            dict->values[i] = s->values[i];
        }
    }
    return (CFMutableDictionaryRef) dict;
}

CFMutableDictionaryRef CFDictionaryCreateMutable(CFAllocatorRef alloc, CFIndex capacity,
                                                const CFDictionaryKeyCallBacks *keyCallbacks,
                                                const CFDictionaryValueCallBacks *valueCallbacks)
{
    (void) alloc; (void) capacity; (void) keyCallbacks; (void) valueCallbacks;
    struct RclolCFDict *dict = calloc(1, sizeof(*dict));
    dict->magic = RCMAGIC_DICT;
    return (CFMutableDictionaryRef) dict;
}

void CFDictionarySetValue(CFMutableDictionaryRef dict, const void *key, const void *value)
{
    struct RclolCFDict *d = (struct RclolCFDict *) dict;
    if (!d || d->magic != RCMAGIC_DICT)
        return;
    for (size_t i = 0; i < d->count; ++i) {
        if (d->keys[i] == key) { d->values[i] = value; return; }
    }
    if (d->count < 16) {
        d->keys[d->count] = key;
        d->values[d->count] = value;
        d->count += 1;
    }
}

const void *CFDictionaryGetValue(CFDictionaryRef dict, const void *key)
{
    const struct RclolCFDict *d = (const struct RclolCFDict *) dict;
    if (!d || d->magic != RCMAGIC_DICT)
        return NULL;
    for (size_t i = 0; i < d->count; ++i)
        if (d->keys[i] == key)
            return d->values[i];
    return NULL;
}

CFNumberRef CFNumberCreate(CFAllocatorRef alloc, CFNumberType type, const void *value)
{
    (void) alloc; (void) type;
    int64_t *box = malloc(sizeof(int64_t));
    memcpy(box, value, sizeof(int64_t));
    return (CFNumberRef) box;
}

Boolean CFNumberGetValue(CFNumberRef number, CFNumberType type, void *value)
{
    (void) type;
    if (!number)
        return false;
    memcpy(value, number, sizeof(int64_t));
    return true;
}

/* The pixel buffer keys the pool reads (normally in CoreVideo's constants.c). */
const CFStringRef kCVPixelBufferWidthKey = (CFStringRef) "Width";
const CFStringRef kCVPixelBufferHeightKey = (CFStringRef) "Height";
const CFStringRef kCVPixelBufferPixelFormatTypeKey = (CFStringRef) "PixelFormatType";
const CFStringRef kCVPixelBufferIOSurfacePropertiesKey = (CFStringRef) "IOSurfaceProperties";

/* ---- the decode sink ---- */
struct Sink {
    int frames;
    int width, height;
    double meanLuma;
};

static void onFrame(void *refcon, void *source, OSStatus status, VTDecodeInfoFlags flags,
                    CVImageBufferRef image, CMTime pts, CMTime duration)
{
    (void) source; (void) flags; (void) pts; (void) duration;
    struct Sink *sink = refcon;
    if (status != 0 || !image)
        return;
    CVPixelBufferRef buffer = (CVPixelBufferRef) image;
    sink->frames += 1;
    sink->width = (int) CVPixelBufferGetWidth(buffer);
    sink->height = (int) CVPixelBufferGetHeight(buffer);
    if (CVPixelBufferLockBaseAddress(buffer, 0) == kCVReturnSuccess) {
        const uint8_t *y = CVPixelBufferGetBaseAddressOfPlane(buffer, 0);
        const size_t stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0);
        if (y) {
            double sum = 0;
            for (int row = 0; row < sink->height; ++row)
                for (int col = 0; col < sink->width; ++col)
                    sum += y[(size_t) row * stride + col];
            sink->meanLuma = sum / (sink->width * sink->height);
        }
        CVPixelBufferUnlockBaseAddress(buffer, 0);
    }
}

/* Split the stream's leading SPS and PPS out for the format description. */
static int leadingParameterSets(const uint8_t *data, size_t size,
                                const uint8_t *setsOut[], size_t sizesOut[])
{
    int found = 0;
    size_t i = 0;
    while (i + 5 < size && found < 2) {
        while (i + 3 < size && !(data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1))
            ++i;
        if (i + 3 >= size)
            break;
        const uint8_t *nal = data + i + 3;
        size_t nalStart = i + 3;
        size_t j = nalStart;
        while (j + 3 < size && !(data[j] == 0 && data[j + 1] == 0 && data[j + 2] == 1))
            ++j;
        size_t nalSize = (j + 3 <= size && j > nalStart) ? j - (i + 3) : size - (i + 3);
        const int type = nal[0] & 0x1F;
        if (type == 7 || type == 8) {
            setsOut[found] = nal;
            sizesOut[found] = nalSize;
            found += 1;
        }
        i = j;
    }
    return found;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: %s stream.h264\n", argv[0]);
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *data = malloc(size);
    if (fread(data, 1, size, f) != (size_t) size) { fprintf(stderr, "short read\n"); return 2; }
    fclose(f);

    const uint8_t *sets[2];
    size_t setSizes[2];
    if (leadingParameterSets(data, (size_t) size, sets, setSizes) != 2) {
        fprintf(stderr, "VT_SESSION no SPS/PPS found\n");
        return 3;
    }

    CMFormatDescriptionRef format = NULL;
    OSStatus status = CMVideoFormatDescriptionCreateFromH264ParameterSets(
        NULL, 2, sets, setSizes, 4, NULL, &format);
    if (status != 0 || !format) {
        fprintf(stderr, "VT_SESSION format description failed: %d\n", (int) status);
        return 4;
    }
    CMVideoDimensions dims;
    CMVideoFormatDescriptionGetDimensions(format, &dims);
    if (dims.width != 320 || dims.height != 240) {
        fprintf(stderr, "VT_SESSION dimensions %dx%d, expected 320x240\n", dims.width, dims.height);
        return 5;
    }

    VTDecompressionOutputCallback callback = { NULL, onFrame };
    struct Sink sink;
    memset(&sink, 0, sizeof(sink));
    callback.decompressionOutputRefCon = &sink;
    VTDecompressionSessionRef session = NULL;
    status = VTDecompressionSessionCreate(NULL, format, NULL, NULL, &callback, &session);
    if (status != 0 || !session) {
        fprintf(stderr, "VT_SESSION create failed: %d\n", (int) status);
        return 6;
    }

    CFBooleanRef hwFlag = NULL;
    VTDecompressionSessionCopyProperty(session,
                                       kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                       NULL, (void *) &hwFlag);

    /* One sample holding the whole stream: the core's parser splits it. */
    CMBlockBufferRef block = NULL;
    if (!CMBlockBufferCreateWithMemoryBlock(NULL, data, (size_t) size, NULL, NULL, 0,
                                            (size_t) size, 0, &block)) {
        fprintf(stderr, "VT_SESSION block buffer failed\n");
        return 7;
    }
    CMSampleBufferRef sample = NULL;
    CMTime pts = { 0, 90000, kCMTimeFlags_Valid, 0 };
    CMSampleTimingInfo timing = { pts, pts, { 0, 90000, 0, 0 } };
    status = CMSampleBufferCreate(NULL, block, true, NULL, NULL, format, 1, 1, &timing, 0, NULL, &sample);
    if (status != 0 || !sample) {
        fprintf(stderr, "VT_SESSION sample buffer failed: %d\n", (int) status);
        return 8;
    }

    status = VTDecompressionSessionDecodeFrame(session, sample, 0, NULL, NULL);
    if (status != 0) {
        fprintf(stderr, "VT_SESSION decode failed: %d\n", (int) status);
        return 9;
    }
    status = VTDecompressionSessionWaitForAsynchronousFrames(session);
    if (status != 0) {
        fprintf(stderr, "VT_SESSION wait failed: %d\n", (int) status);
        return 10;
    }

    const int hardware = hwFlag == kCFBooleanTrue;
    if (sink.frames < 5) {
        fprintf(stderr, "VT_SESSION too few frames: %d\n", sink.frames);
        return 11;
    }
    if (sink.width != 320 || sink.height != 240) {
        fprintf(stderr, "VT_SESSION frame size %dx%d\n", sink.width, sink.height);
        return 12;
    }
    if (sink.meanLuma < 16.0) {
        fprintf(stderr, "VT_SESSION frames too dark: %.1f\n", sink.meanLuma);
        return 13;
    }

    printf("VT_SESSION frames=%d %dx%d meanLuma=%.1f hw=%d\n",
           sink.frames, sink.width, sink.height, sink.meanLuma, hardware);
    printf("VT_SESSION PASS %s\n", hardware ? "hardware" : "software");
    return 0;
}
