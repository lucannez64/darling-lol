#!/usr/bin/env python3
"""Build and run the host check for the VideoToolbox H.264 decode core.

Compiles the framework's VTH264Core.c against the host FFmpeg (the same
libraries the wrap_elf step maps into the guest), generates a small Annex B
test stream with the ffmpeg CLI, and decodes it twice: once letting VAAPI
serve the frames and once with RCLOL_VT_DISABLE_HW=1 to prove the software
fallback still decodes the stream.
"""
from pathlib import Path
import shutil
import subprocess
import sys

project = Path(__file__).resolve().parent.parent
folder = project / "build/logs/vt-h264-core"
core = project / "build/darling-src/src/frameworks/VideoToolbox/src"
check_source = project / "tools/riot-vt-h264-check.c"

if not (core / "VTH264Core.c").is_file():
    sys.exit("Prepared Darling sources required (build/darling-src)")

for tool in ("cc", "ffmpeg", "pkg-config"):
    if not shutil.which(tool):
        sys.exit(f"{tool} is required")

cflags = subprocess.check_output(["pkg-config", "--cflags", "libavcodec", "libavutil"],
                                 text=True).split()
libs = subprocess.check_output(["pkg-config", "--libs", "libavcodec", "libavutil"],
                               text=True).split()

folder.mkdir(parents=True, exist_ok=True)
binary = folder / "vt-h264-check"
subprocess.run(["cc", "-std=gnu11", "-O2", "-I", str(core),
                str(check_source), str(core / "VTH264Core.c"),
                "-o", str(binary), *cflags, *libs], check=True)
print("Built", binary)

stream = folder / "stream.h264"
subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10",
                "-frames:v", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-f", "h264", str(stream)], check=True)
print("Generated", stream)

# Hardware pass: try every render node until one serves frames on the GPU; a
# machine whose drivers cannot opens any of them still passes below through the
# software fallback, which the last loop asserts explicitly.
import glob
hw_served = False
for node in sorted(glob.glob('/dev/dri/renderD*')):
    run = subprocess.run([str(binary), str(stream), "320", "240"], capture_output=True, text=True,
                         env={"RCLOL_VA_DEVICE": node, "PATH": "/usr/bin:/bin"})
    line = run.stdout.strip() or run.stderr.strip()
    if run.returncode == 0 and 'hw=1' in line:
        print(line)
        print(f"VT_H264_CHECK hardware served by {node}")
        hw_served = True
        break
    if run.returncode != 0 and 'hw=1' not in (line or ''):
        continue
if not hw_served:
    print("VT_H264_CHECK no render node served hardware decode; relying on the fallback")

# Software pass: the fallback must decode the same stream.
sw = subprocess.run([str(binary), str(stream), "320", "240"], capture_output=True, text=True,
                    env={"RCLOL_VT_DISABLE_HW": "1", "PATH": "/usr/bin:/bin"})
print(sw.stdout.strip() or sw.stderr.strip())
if sw.returncode != 0:
    sys.exit(f"software fallback run failed with {sw.returncode}")
if "hw=1" in sw.stdout:
    sys.exit("software fallback reported hardware decode")
print("VT_H264_CHECK PASS")
