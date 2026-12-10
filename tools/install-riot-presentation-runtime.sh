#!/bin/sh
# Build and install per-user framework overrides; restart before using them.
set -eu
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
source_dir="$project_dir/build/darling-src"
build_dir="$source_dir/build"
. "$project_dir/tools/runtime-paths.sh"
mkdir -p "$project_dir/build"
presentation_cmake_artifacts_ready() {
  for artifact in \
    "$build_dir/src/external/xnu/darling/src/libsystem_kernel/libsystem_kernel.dylib" \
    "$build_dir/src/external/libplatform/libsystem_platform.dylib" \
    "$build_dir/src/external/corefoundation/CoreFoundation" \
    "$build_dir/src/external/cfnetwork/src/CFNetwork" \
    "$build_dir/src/external/configd/SystemConfiguration.fproj/SystemConfiguration" \
    "$build_dir/src/external/cocotron/QuartzCore/QuartzCore" \
    "$build_dir/src/external/cocotron/AppKit/AppKit" \
    "$build_dir/src/external/cocotron/AppKit/X11"; do
    [ -f "$artifact" ] || return 1
  done
  return 0
}
if [ "${RCLOL_SKIP_CMAKE_SUBTARGETS:-0}" = 1 ] && presentation_cmake_artifacts_ready; then
  :
else
  make -C "$build_dir" -j"${JOBS:-$(nproc 2>/dev/null || echo 8)}" \
    system_kernel platform CoreFoundation_x86_64 CFNetwork \
    SystemConfiguration QuartzCore AppKit X11_backend
fi
cc -shared -fPIC -O3 -march=native -mtune=generic -Wall -Wextra \
  "-Wl,-soname,$project_dir/build/libdarling-xshm.so" \
  "$project_dir/tools/m58f299-xshm.c" -o "$project_dir/build/libdarling-xshm.next.so" \
  -pthread $(pkg-config --cflags --libs x11 x11-xcb xcb-shm xext)
clang -target x86_64-apple-macosx11.0 -fuse-ld=lld -dynamiclib -nostdlib -O3 -march=native -mtune=generic \
  -isysroot "@DARLING_SDK@" \
  -I"$source_dir/src/startup/mldr/elfcalls" \
  "-DDARLING_XSHM_HOST_LIBRARY=\"$project_dir/build/libdarling-xshm.so\"" \
  -Wl,-undefined,dynamic_lookup "-Wl,-install_name,@GUEST_HOME@/libDarlingXShm.dylib" \
  "$project_dir/tools/m58f299-native-wrapper.c" -o "$project_dir/build/libDarlingXShm.next.dylib"
# darling-lol's former Wayland bridge. The launcher no longer loads it (RCLOL_WAYLAND=1 uses
# Darling's own Wayland backend); it is still built until its removal is checked live.
# Optional: the build skips itself when the Wayland development files are missing, and a
# failed build leaves the rest of the runtime install alone.
rm -f "$project_dir/build/libdarling-wayland.next.so" "$project_dir/build/libDarlingWayland.next.dylib"
sh "$project_dir/tools/build-darling-wayland.sh" ||
  echo 'warning: the former Wayland bridge did not build; RCLOL_WAYLAND=1 does not use it' >&2
# Stop before changing the overlay's upper directory, even with atomic writes.
[ "${RCLOL_RUNTIME_STOPPED:-0}" = 1 ] || python3 "$project_dir/tools/stop-darling-runtime.py"
mkdir -p "$guest_home"
mv -f "$project_dir/build/libdarling-xshm.next.so" "$project_dir/build/libdarling-xshm.so"
install -m755 "$project_dir/build/libDarlingXShm.next.dylib" "$guest_home/libDarlingXShm.next.dylib"
mv -f "$guest_home/libDarlingXShm.next.dylib" "$guest_home/libDarlingXShm.dylib"
if [ -f "$project_dir/build/libdarling-wayland.next.so" ] && [ -f "$project_dir/build/libDarlingWayland.next.dylib" ]; then
  mv -f "$project_dir/build/libdarling-wayland.next.so" "$project_dir/build/libdarling-wayland.so"
  install -m755 "$project_dir/build/libDarlingWayland.next.dylib" "$guest_home/libDarlingWayland.next.dylib"
  mv -f "$guest_home/libDarlingWayland.next.dylib" "$guest_home/libDarlingWayland.dylib"
  rm -f "$project_dir/build/libDarlingWayland.next.dylib"
fi
mkdir -p "$guest_home/RuntimeFrameworks"
for framework in AppKit QuartzCore CoreFoundation SystemConfiguration CFNetwork; do
  if [ ! -d "$guest_home/RuntimeFrameworks/$framework.framework" ]; then
    cp -a "@DARLING_SDK@/System/Library/Frameworks/$framework.framework" "$guest_home/RuntimeFrameworks/"
  fi
done
atomic_install() {
  install -m755 "$1" "$2.next"
  mv -f "$2.next" "$2"
}
atomic_install "$build_dir/src/external/cocotron/AppKit/AppKit" "$guest_home/RuntimeFrameworks/AppKit.framework/Versions/C/AppKit"
atomic_install "$build_dir/src/external/cocotron/AppKit/X11" "$guest_home/RuntimeFrameworks/AppKit.framework/Versions/C/Resources/Backends/X11.backend/Contents/MacOS/X11"
atomic_install "$build_dir/src/external/cocotron/QuartzCore/QuartzCore" "$guest_home/RuntimeFrameworks/QuartzCore.framework/Versions/A/QuartzCore"

atomic_install "$build_dir/src/external/corefoundation/CoreFoundation" "$guest_home/RuntimeFrameworks/CoreFoundation.framework/Versions/A/CoreFoundation"

atomic_install "$build_dir/src/external/configd/SystemConfiguration.fproj/SystemConfiguration" "$guest_home/RuntimeFrameworks/SystemConfiguration.framework/Versions/A/SystemConfiguration"

atomic_install "$build_dir/src/external/cfnetwork/src/CFNetwork" "$guest_home/RuntimeFrameworks/CFNetwork.framework/Versions/A/CFNetwork"

mkdir -p "$guest_home/RuntimeLibraries"
atomic_install "$build_dir/src/external/libplatform/libsystem_platform.dylib" "$guest_home/RuntimeLibraries/libsystem_platform.dylib"
atomic_install "$build_dir/src/external/xnu/darling/src/libsystem_kernel/libsystem_kernel.dylib" "$guest_home/RuntimeLibraries/libsystem_kernel.dylib"

# Bootstrap services can start before the app's DYLD_LIBRARY_PATH is applied.
# The prefix overlay is user-owned; install the same corrected kernel there.
mkdir -p "$prefix_dir/usr/lib/system"
atomic_install "$build_dir/src/external/xnu/darling/src/libsystem_kernel/libsystem_kernel.dylib" "$prefix_dir/usr/lib/system/libsystem_kernel.dylib"

echo "Presentation runtime installed; launch scripts/run.sh."
