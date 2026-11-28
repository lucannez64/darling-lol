#!/usr/bin/env python3
"""Build and run the host end-to-end check for the VideoToolbox decode session.

Compiles the framework sources (CVPixelBuffer.c, RclolMedia.c, VTDecompression.c,
VTH264Core.c) against the host FFmpeg -- the same libraries the wrap_elf step
maps into the guest -- with a minimal shim for the Apple headers the chain
includes, then decodes a generated stream through the full API path Chromium
takes: parameter sets to format description, session with an output callback,
sample buffer to NV12 pixel buffers. Hardware (VAAPI) is reported; the software
fallback must decode the same stream too.
"""
from pathlib import Path
import glob
import shutil
import subprocess
import sys

project = Path(__file__).resolve().parent.parent
sources_root = project / "build/darling-src/src/frameworks"
core_video = sources_root / "CoreVideo"
core_media = sources_root / "CoreMedia"
video_toolbox = sources_root / "VideoToolbox"
folder = project / "build/logs/vt-session-core"
shim = folder / "host-shim"

for tool in ("cc", "ffmpeg", "pkg-config"):
    if not shutil.which(tool):
        sys.exit(f"{tool} is required")
if not (video_toolbox / "src/VTDecompression.c").is_file():
    sys.exit("Prepared Darling sources required (build/darling-src)")

cflags = subprocess.check_output(["pkg-config", "--cflags", "libavcodec", "libavutil"],
                                 text=True).split()
libs = subprocess.check_output(["pkg-config", "--libs", "libavcodec", "libavutil"],
                               text=True).split()


def write_shim():
    """The minimal Apple header surface the decode chain includes on the host."""
    (shim / "CoreFoundation").mkdir(parents=True, exist_ok=True)
    (shim / "CoreVideo").mkdir(parents=True, exist_ok=True)
    (shim / "CoreMedia").mkdir(parents=True, exist_ok=True)
    (shim / "TargetConditionals.h").write_text("""\
#ifndef HOST_TARGET_CONDITIONALS_SHIM
#define HOST_TARGET_CONDITIONALS_SHIM
#define TARGET_OS_MAC 1
#define TARGET_OS_OSX 1
#define TARGET_OS_IPHONE 0
#define TARGET_OS_SIMULATOR 0
#define TARGET_IPHONE_SIMULATOR 0
#define TARGET_OS_NANO 0
#define TARGET_OS_EMBEDDED 0
#define TARGET_OS_WIN32 0
#define TARGET_RT_64_BIT 1
#define TARGET_RT_LITTLE_ENDIAN 1
#endif
""")
    (shim / "Availability.h").write_text("#ifndef HSA\n#define HSA\n#endif\n")
    (shim / "AvailabilityMacros.h").write_text("#ifndef HSAM\n#define HSAM\n#endif\n")
    (shim / "CoreFoundation" / "CFBase.h").write_text("""\
#ifndef HOST_SHIM_CFBASE
#define HOST_SHIM_CFBASE
#include <stdint.h>
#include <stddef.h>
typedef int32_t OSStatus;
typedef unsigned char Boolean;
typedef long CFIndex;
typedef void *CFTypeRef, *CFAllocatorRef, *CFStringRef, *CFMutableStringRef;
typedef const struct __CFDictionary *CFDictionaryRef;
typedef struct __CFDictionary *CFMutableDictionaryRef;
typedef const struct __CFArray *CFArrayRef;
typedef const struct __CFNumber *CFNumberRef;
typedef const struct __CFBoolean *CFBooleanRef;
typedef uint32_t CFNumberType;
typedef uint32_t CFTypeID;
typedef uint32_t OSType;
typedef uint32_t FourCharCode;
typedef int8_t SInt8; typedef uint8_t UInt8;
typedef int16_t SInt16; typedef uint16_t UInt16;
typedef int32_t SInt32; typedef uint32_t UInt32;
typedef int64_t SInt64; typedef uint64_t UInt64;
#define CF_OPTIONS(type, name) enum name name; enum name
extern const void *kCFNull;
extern const CFBooleanRef kCFBooleanTrue;
extern const CFBooleanRef kCFBooleanFalse;
CFTypeRef CFRetain(CFTypeRef t);
void CFRelease(CFTypeRef t);
Boolean CFEqual(const void *a, const void *b);
#endif
""")
    (shim / "CoreFoundation" / "CFArray.h").write_text("""\
#ifndef HOST_SHIM_CFARRAY
#define HOST_SHIM_CFARRAY
#include <CoreFoundation/CFBase.h>
typedef struct { unsigned version; } CFArrayCallBacks;
extern const CFArrayCallBacks kCFTypeArrayCallBacks;
CFArrayRef CFArrayCreate(CFAllocatorRef alloc, const void **values, CFIndex count, const CFArrayCallBacks *callbacks);
#endif
""")
    (shim / "CoreFoundation" / "CFDictionary.h").write_text("""\
#ifndef HOST_SHIM_CFDICTIONARY
#define HOST_SHIM_CFDICTIONARY
#include <CoreFoundation/CFBase.h>
typedef struct { unsigned version; } CFDictionaryKeyCallBacks;
typedef struct { unsigned version; } CFDictionaryValueCallBacks;
extern const CFDictionaryKeyCallBacks kCFTypeDictionaryKeyCallBacks;
extern const CFDictionaryValueCallBacks kCFTypeDictionaryValueCallBacks;
CFMutableDictionaryRef CFDictionaryCreateMutable(CFAllocatorRef alloc, CFIndex capacity, const CFDictionaryKeyCallBacks *k, const CFDictionaryValueCallBacks *v);
CFMutableDictionaryRef CFDictionaryCreateMutableCopy(CFAllocatorRef alloc, CFIndex capacity, CFDictionaryRef source);
const void *CFDictionaryGetValue(CFDictionaryRef dict, const void *key);
void CFDictionarySetValue(CFMutableDictionaryRef dict, const void *key, const void *value);
#endif
""")
    (shim / "CoreFoundation" / "CFNumber.h").write_text("""\
#ifndef HOST_SHIM_CFNUMBER
#define HOST_SHIM_CFNUMBER
#include <CoreFoundation/CFBase.h>
enum { kCFNumberSInt64Type = 4 };
CFNumberRef CFNumberCreate(CFAllocatorRef alloc, CFNumberType type, const void *value);
Boolean CFNumberGetValue(CFNumberRef number, CFNumberType type, void *value);
#endif
""")
    (shim / "CoreFoundation" / "CFString.h").write_text("""\
#ifndef HOST_SHIM_CFSTRING
#define HOST_SHIM_CFSTRING
#include <CoreFoundation/CFBase.h>
#endif
""")
    (shim / "CoreVideo" / "CVBase.h").write_text("""\
#ifndef HOST_SHIM_CVBASE
#define HOST_SHIM_CVBASE
#include <TargetConditionals.h>
#include <CoreFoundation/CFBase.h>
typedef uint64_t CVOptionFlags;
#endif
""")
    (shim / "CoreVideo" / "CVBuffer.h").write_text("""\
#ifndef HOST_SHIM_CVBUFFER
#define HOST_SHIM_CVBUFFER
#include <CoreFoundation/CFBase.h>
typedef struct __CVBuffer *CVBufferRef;
typedef CVBufferRef CVImageBufferRef;
#endif
""")
    (shim / "CoreVideo" / "CVImageBuffer.h").write_text("""\
#ifndef HOST_SHIM_CVIMAGEBUFFER
#define HOST_SHIM_CVIMAGEBUFFER
#include <CoreVideo/CVBuffer.h>
#include <CoreVideo/CVBase.h>
#endif
""")
    (shim / "CoreVideo" / "CVReturn.h").write_text("""\
#ifndef HOST_SHIM_CVRETURN
#define HOST_SHIM_CVRETURN
enum {
    kCVReturnSuccess = 0,
    kCVReturnFirst = -6660,
    kCVReturnError = kCVReturnFirst,
    kCVReturnInvalidArgument = -6661,
    kCVReturnAllocationFailed = -6662,
};
typedef int CVReturn;
#endif
""")
    (shim / "CoreVideo" / "CVPixelBufferIOSurface.h").write_text("""\
#ifndef HOST_SHIM_CVPBIOS
#define HOST_SHIM_CVPBIOS
#include <CoreFoundation/CFBase.h>
typedef struct __IOSurface *IOSurfaceRef;
#endif
""")
    (shim / "CoreMedia" / "CMTime.h").write_text("""\
#ifndef HOST_SHIM_CMTIME
#define HOST_SHIM_CMTIME
#include <CoreFoundation/CFBase.h>
typedef int64_t CMTimeValue;
typedef int32_t CMTimeScale;
typedef int64_t CMTimeEpoch;
enum {
    kCMTimeFlags_Valid = 1,
    kCMTimeFlags_HasBeenRounded = 2,
    kCMTimeFlags_PositiveInfinity = 4,
    kCMTimeFlags_NegativeInfinity = 8,
    kCMTimeFlags_Indefinite = 16,
};
typedef struct {
    CMTimeValue value;
    CMTimeScale timescale;
    uint32_t flags;
    CMTimeEpoch epoch;
} CMTime;
extern const CMTime kCMTimeInvalid;
extern const CMTime kCMTimeIndefinite;
extern const CMTime kCMTimePositiveInfinity;
extern const CMTime kCMTimeNegativeInfinity;
extern const CMTime kCMTimeZero;
#endif
""")


folder.mkdir(parents=True, exist_ok=True)
write_shim()
binary = folder / "vt-session-check"
subprocess.run(["cc", "-std=gnu11", "-O2",
                "-I", str(shim),
                "-I", str(core_video / "include"),
                "-I", str(core_media / "include"),
                "-I", str(video_toolbox / "include"),
                "-I", str(video_toolbox / "src"),
                str(project / "tools/riot-vt-session-check.c"),
                str(core_video / "src/CVPixelBuffer.c"),
                str(core_media / "src/RclolMedia.c"),
                str(video_toolbox / "src/VTDecompression.c"),
                str(video_toolbox / "src/VTH264Core.c"),
                "-o", str(binary), *cflags, *libs], check=True)
print("Built", binary)

stream = folder / "stream.h264"
subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10",
                "-frames:v", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-f", "h264", str(stream)], check=True)
print("Generated", stream)

# Hardware pass: try every render node; a driver that cannot serve any of them
# still passes below through the software fallback.
hw_served = False
for node in sorted(glob.glob('/dev/dri/renderD*')):
    run = subprocess.run([str(binary), str(stream)], capture_output=True, text=True,
                         env={"RCLOL_VA_DEVICE": node, "PATH": "/usr/bin:/bin"})
    line = run.stdout.strip() or run.stderr.strip()
    if run.returncode == 0 and 'hw=1' in line:
        print(line)
        print(f"VT_SESSION_CHECK hardware served by {node}")
        hw_served = True
        break
if not hw_served:
    print("VT_SESSION_CHECK no render node served hardware decode; relying on the fallback")

sw = subprocess.run([str(binary), str(stream)], capture_output=True, text=True,
                    env={"RCLOL_VT_DISABLE_HW": "1", "PATH": "/usr/bin:/bin"})
print(sw.stdout.strip() or sw.stderr.strip())
if sw.returncode != 0:
    sys.exit(f"software fallback run failed with {sw.returncode}")
if "hw=1" in sw.stdout:
    sys.exit("software fallback reported hardware decode")
print("VT_SESSION_CHECK PASS")
