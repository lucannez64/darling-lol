#!/bin/sh
# Launch Riot Client using the Darling runtime, without library injection.
# Darling supplies Xlib Display pointers to EGL, so select X11 explicitly.
set -eu
# Native MangoHud uses the guest PID against the host /proc view and can abort
# in GPU_fdinfo::find_fd (issue #38). Disable inherited implicit activation
# before any helper can start Darling, including first-time installation.
unset MANGOHUD
export DISABLE_MANGOHUD=1
# Native guest crashes created large system core files and exhausted this disk.
# Address-only diagnostics suffice; bound this runner and its new namespace.
if [ "${RCLOL_CORE_DUMPS:-0}" != 1 ]; then
 ulimit -c 0
fi
runner_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$runner_dir/runtime-paths.sh"

# Hardware presentation is selected in one key=value file. The installed copy
# in the prefix wins so users can change it without editing the checkout; the
# repository copy is the fallback before install-runtime.sh has run.
system_prop=${RCLOL_SYSTEM_PROP:-"$prefix_dir/private/etc/darling-system.prop"}
[ -r "$system_prop" ] || system_prop="$runner_dir/system.prop"
profile=compat
host_cpu_brand=host
host_gpu_name=host
host_gpu_vram=host
host_memory_bytes=host
compat_cpu_brand=
compat_gpu_name=
compat_gpu_vram=
compat_memory_bytes=
if [ -r "$system_prop" ]; then
 while IFS='=' read -r key value; do
  case "$key" in
   profile) profile=$value;;
   host.cpu.brand) host_cpu_brand=$value;;
   host.gpu.name) host_gpu_name=$value;;
   host.gpu.vram) host_gpu_vram=$value;;
   host.memory.bytes) host_memory_bytes=$value;;
   compat.cpu.brand) compat_cpu_brand=$value;;
   compat.gpu.name) compat_gpu_name=$value;;
   compat.gpu.vram) compat_gpu_vram=$value;;
   compat.memory.bytes) compat_memory_bytes=$value;;
  esac
 done < "$system_prop"
fi
profile=${RCLOL_PLATFORM_PROFILE:-$profile}
case "$profile" in
 host|compat) ;;
 *) echo "system.prop: invalid profile '$profile'; using compat" >&2; profile=compat;;
esac

host_cpu_brand_default=$(awk -F: '
 /^model name[ \t]*:/ { value=$2; sub(/^[ \t]+/, "", value); print value; exit }
 /^Hardware[ \t]*:/ { value=$2; sub(/^[ \t]+/, "", value); print value; exit }
' /proc/cpuinfo 2>/dev/null || true)
host_memory_bytes_default=$(awk '/^MemTotal:/ { printf "%.0f", $2 * 1024; exit }' /proc/meminfo 2>/dev/null || true)
case "$host_cpu_brand" in host|'') host_cpu_brand=$host_cpu_brand_default;; esac
case "$host_memory_bytes" in host|'') host_memory_bytes=$host_memory_bytes_default;; esac
[ -n "$host_cpu_brand" ] || host_cpu_brand=$(uname -m 2>/dev/null || echo 'Unknown CPU')
case "$host_memory_bytes" in ''|*[!0-9]*) host_memory_bytes=;; esac

case "$profile" in
 compat)
  cpu_brand=$compat_cpu_brand
  gpu_name=$compat_gpu_name
  gpu_vram=$compat_gpu_vram
  memory_bytes=$compat_memory_bytes
  ;;
 host)
  cpu_brand=$host_cpu_brand
  gpu_name=$host_gpu_name
  gpu_vram=$host_gpu_vram
  memory_bytes=$host_memory_bytes
  ;;
esac
export RCLOL_PLATFORM_PROFILE="$profile"
# Enable Darling SIP enforcement (M7/M8) under the compatibility profile unless
# explicitly overridden via DARLING_SIP_ENFORCE or RCLOL_SIP_ENFORCE=0.
if [ "$profile" = compat ] && [ -z "${DARLING_SIP_ENFORCE+x}" ]; then
 if [ "${RCLOL_SIP_ENFORCE:-1}" != 0 ]; then
  export DARLING_SIP_ENFORCE=1
 fi
fi
[ -z "$cpu_brand" ] || export RCLOL_CPU_BRAND="$cpu_brand"
case "$memory_bytes" in ''|*[!0-9]*) ;; *) export RCLOL_MEMORY_BYTES="$memory_bytes";; esac
export RCLOL_GPU_NAME="$gpu_name"
export RCLOL_GPU_VRAM_MB="$gpu_vram"
# The host CPU vendor from a cpuinfo file. $1 replaces /proc/cpuinfo in tests.
rclol_host_cpu_vendor() {
 awk -F': *' '/^vendor_id/ {print $2; exit}' "$1" 2>/dev/null
}
# Prints yes or no for whether the first flags line of a cpuinfo file lists avx2; prints
# nothing when the file has no flags line. The kernel lists avx2 only when the OS also
# saves the YMM state, so this is the usable feature, not just the CPUID bit.
rclol_host_has_avx2() {
 awk '/^flags[ \t]*:/ { for (i = 1; i <= NF; i++) if ($i == "avx2") { print "yes"; exit } print "no"; exit }' "$1" 2>/dev/null
}
# Appends one image name to the dyld deny list.
rclol_deny_image() {
 if [ -n "${RCLOL_DENY_IMAGES:-}" ]; then
  export RCLOL_DENY_IMAGES="${RCLOL_DENY_IMAGES}:$1"
 else
  export RCLOL_DENY_IMAGES="$1"
 fi
}
# Intel MKL, bundled inside some voice SDKs, identifies the CPU with cpuid and ships no
# non-Intel fallback, because macOS never ran on AMD. On a host whose real vendor is not
# GenuineIntel MKL therefore rejects the CPU and leaves the SDK uninitialised; its caller
# ignores that failure and corrupts memory, aborting the process (issue #443). This does not
# depend on which identity the profile presents, so it applies under profile=host as well,
# where the same MKL build fails just the same. Fails open when the vendor cannot be read.
# RCLOL_DENY_IMAGES is the generic mechanism in dyld; image names are policy, so they live
# here.
rclol_host_cpu_vendor_now=$(rclol_host_cpu_vendor "${RCLOL_CPUINFO:-/proc/cpuinfo}") ||
	rclol_host_cpu_vendor_now=
if [ -n "$rclol_host_cpu_vendor_now" ] && [ "$rclol_host_cpu_vendor_now" != GenuineIntel ]; then
 rclol_deny_image libkrisp-audio-sdk
fi
# The Voicemod SDK, which the Riot Client dlopens from RiotGamesApi.framework, runs AVX2
# instructions with no cpuid check, because every Mac that runs the presented macOS has
# AVX2. On a host without it (Sandy Bridge, Ivy Bridge, early AMD FX) RiotClientServices
# dies with SIGILL when Play is clicked and takes the League client down with it (issue
# #447). Darling reports the host's real AVX2 bit in every view (commpage, hw.optional,
# the trapped cpuid leaves), so nothing can make that code run; refusing the load leaves
# the client without voice effects instead. A hardware limit, so it does not depend on the
# profile either. Fails open when the flags cannot be read.
rclol_host_has_avx2_now=$(rclol_host_has_avx2 "${RCLOL_CPUINFO:-/proc/cpuinfo}") ||
	rclol_host_has_avx2_now=
if [ "$rclol_host_has_avx2_now" = no ]; then
 rclol_deny_image libVoicemodUSDK
fi
# True when the host has a DRM card and every card is NVIDIA (vendor 0x10de), so not on
# a hybrid laptop. $1 replaces /sys/class/drm in tests.
host_gpus_all_nvidia() {
 drm_vendors=
 for vfile in "${1:-/sys/class/drm}"/card[0-9]/device/vendor "${1:-/sys/class/drm}"/card[0-9][0-9]/device/vendor; do
  [ -r "$vfile" ] || continue
  v=$(sed 's/^0x//' "$vfile" 2>/dev/null || true)
  case " $drm_vendors " in *" $v "*) ;; *) drm_vendors="${drm_vendors:+$drm_vendors }$v";; esac
 done
 [ "$drm_vendors" = 10de ]
}
# Prints the first readable NVIDIA Vulkan manifest for a 64-bit process in the icd.d
# directories $@. Distributions that ship the 32-bit driver install
# nvidia_icd.i686.json, which sorts before nvidia_icd.x86_64.json; pinning it leaves
# the client with no Vulkan device and League reports no Metal support (issue #385).
nvidia_64bit_icd() {
 for icd_dir in "$@"; do
  for nvicd in "$icd_dir"/nvidia_icd*.json; do
   [ -r "$nvicd" ] || continue
   case "${nvicd##*/}" in *i686*|*i386*|*x86.json|*32.json) continue;; esac
   # Join the lines first: JSON allows newlines between the key and its value.
   icd_arch=$(awk '{ s = s " " $0 } END { if (match(s, /"library_arch"[[:space:]]*:[[:space:]]*"[0-9]+"/)) {
     v = substr(s, RSTART, RLENGTH); sub(/^"library_arch"[[:space:]]*:[[:space:]]*"/, "", v); sub(/"$/, "", v); print v } }' "$nvicd" 2>/dev/null || true)
   [ "$icd_arch" = 32 ] && continue
   printf '%s\n' "$nvicd"
   return 0
  done
 done
 return 1
}
# Prints the VRAM in MB of the only NVIDIA GPU. The profiler applies this one scalar to
# NVIDIA cards, so nothing is printed unless nvidia-smi reports exactly one GPU. Other
# hosts never run nvidia-smi; it gets a time limit because it can hang on a broken driver.
host_nvidia_vram_mb() {
 host_gpus_all_nvidia "${1:-/sys/class/drm}" || return 0
 command -v nvidia-smi >/dev/null 2>&1 || return 0
 if command -v timeout >/dev/null 2>&1; then
  nv_out=$(timeout -k 2 5 nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null) || return 0
 else
  nv_out=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null) || return 0
 fi
 printf '%s\n' "$nv_out" | awk 'NF { n++; v = $1 } END { if (n == 1 && v ~ /^[0-9]+$/) print v }'
}
if [ -z "${RCLOL_HOST_GPU_VRAM_MB:-}" ]; then
 nv_vram=$(host_nvidia_vram_mb)
 [ -z "$nv_vram" ] || export RCLOL_HOST_GPU_VRAM_MB="$nv_vram"
fi
if [ "$profile" = compat ]; then
 # User-supplied DARLING_METAL_* values win over the profile, as in HOST.
 case "$gpu_name" in
  mac) export DARLING_METAL_MAC_GPU_NAME="${DARLING_METAL_MAC_GPU_NAME:-1}";;
  host|'') ;;
  *) export DARLING_METAL_GPU_NAME="${DARLING_METAL_GPU_NAME:-$gpu_name}";;
 esac
 case "$gpu_vram" in ''|*[!0-9]*) ;; *) export DARLING_METAL_VRAM_MB="${DARLING_METAL_VRAM_MB:-$gpu_vram}";; esac
 # The kernel patch defaults to unified memory; 0 is the compatibility value.
 export DARLING_METAL_HOST_UNIFIED_MEMORY="${DARLING_METAL_HOST_UNIFIED_MEMORY:-0}"
 # profile=compat aligns guest cpuid via perf_event_open; Debian and hardened
 # kernels default kernel.perf_event_paranoid > 2 and reject it with EACCES.
 # RCLOL_PERF_EVENT_PARANOID_PATH is a test-only override.
 perf_paranoid_path=${RCLOL_PERF_EVENT_PARANOID_PATH:-/proc/sys/kernel/perf_event_paranoid}
 if [ -r "$perf_paranoid_path" ]; then
  perf_paranoid=$(tr -d '[:space:]' 2>/dev/null < "$perf_paranoid_path" || true)
  case "$perf_paranoid" in
   ''|*[!0-9]*) ;;
   *)
    if [ "$perf_paranoid" -gt 2 ]; then
     perf_paranoid_blocks=1
     echo "WARNING: kernel.perf_event_paranoid=$perf_paranoid blocks unprivileged perf_event_open (EACCES); profile=compat cpuid alignment will be inactive. Set it to 2 or lower: sudo sysctl kernel.perf_event_paranoid=2 (see docs/TROUBLESHOOTING.md)" >&2
    fi
    ;;
  esac
 fi
 # A seccomp filter (Docker, Podman or Flatpak defaults) or a security module can
 # still refuse the syscall; only a real call shows it. The doctor's probe opens
 # and closes one disabled user-only event. RCLOL_PERF_EVENT_OPEN_RESULT is a
 # test-only override of the probe's answer.
 if [ "${perf_paranoid_blocks:-0}" = 0 ]; then
  perf_open=${RCLOL_PERF_EVENT_OPEN_RESULT:-}
  if [ -z "$perf_open" ] && [ -r "$runner_dir/doctor.py" ]; then
   perf_open=$(python3 -c 'import importlib.util, sys
spec = importlib.util.spec_from_file_location("doctor", sys.argv[1])
doctor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doctor)
print(doctor.probe_perf_event_open())' "$runner_dir/doctor.py" 2>/dev/null || true)
  fi
  case "$perf_open" in
   ''|ok|unavailable) ;;
   *) echo "WARNING: perf_event_open is refused ($perf_open) although kernel.perf_event_paranoid allows it: a seccomp filter (container or Flatpak sandbox) or a security module blocks it, so profile=compat cpuid alignment will be inactive (see docs/TROUBLESHOOTING.md)" >&2;;
  esac
 fi
else
 # HOST leaves the Metal name to the real host card and asks it to report the
 # host's memory model. User-supplied DARLING_METAL_* overrides still win.
 export DARLING_METAL_HOST_UNIFIED_MEMORY="${DARLING_METAL_HOST_UNIFIED_MEMORY:-1}"
fi

# Opt-in partial recovery: if Darling is alive but a previous client tree is
# windowless, stop only that client/CEF tree and reuse the runtime. Never
# touches the game, darlingserver or the runtime sockets.
if [ "${RCLOL_RECOVER_STALE_CLIENT:-0}" = 1 ]; then
 python3 "$runner_dir/recover-stale-client.py"
fi
if [ "${RCLOL_RECOVER_HIDDEN_CLIENT:-0}" = 1 ]; then
 python3 "$runner_dir/recover-hidden-riot-client.py"
fi
# Opt-in cleanup of helpers left by an earlier launcher. This runs before the
# current helper is started. It removes only helpers of this prefix whose
# parent is init/systemd, so a helper of a live launcher is not touched.
if [ "${RCLOL_CLEAN_STALE_HELPERS:-0}" = 1 ]; then
 python3 "$runner_dir/clean-stale-helpers.py" --prefix "$prefix_dir" ||
  echo 'clean-stale-helpers: cleanup failed; continuing' >&2
fi
# The bundled downloader rejects IPv6 CONNECT_TO addresses. Only Riot CDN
# AAAA lookups are suppressed; set this to 0 to retain the upstream resolver.
export RCLOL_CDN_IPV4_ONLY="${RCLOL_CDN_IPV4_ONLY:-1}"
# --- NVIDIA Vulkan ICD pin, before any helper can start Darling ---
# Guest services started by ensure-darling-root-certificates.py inherit this environment.
# When NVIDIA is the only active DRM GPU and Mesa's software ICD (lvp_icd) is
# installed alongside nvidia_icd.json, pin the NVIDIA Vulkan ICD so the loader
# cannot enumerate llvmpipe ahead of the presenting GPU (issue #127). Inside
# Toolbox ($1 exists) the driver can live only on the host side, under $2/usr or
# $2/etc; that ICD is pinned whether or not lvp is installed, because the
# container's loader would not see it at all (issue #361). $3 is the container
# root ('' for /) and $4 replaces /sys/class/drm in tests.
pin_nvidia_vulkan_icd() {
 [ -z "${VK_DRIVER_FILES:-}" ] && [ -z "${VK_ICD_FILENAMES:-}" ] || return 0
 host_gpus_all_nvidia "$4" || return 0
 has_sw_icd=0
 for sw in "$3"/usr/share/vulkan/icd.d/lvp_icd*.json "$3"/etc/vulkan/icd.d/lvp_icd*.json; do
  [ -r "$sw" ] && { has_sw_icd=1; break; }
 done
 # nvidia_64bit_icd skips the 32-bit manifests (issue #385).
 pinned=$(nvidia_64bit_icd "$3"/usr/share/vulkan/icd.d "$3"/etc/vulkan/icd.d) || pinned=
 if [ -z "$pinned" ] && [ -f "$1" ]; then
  pinned=$(nvidia_64bit_icd "$2"/usr/share/vulkan/icd.d "$2"/etc/vulkan/icd.d) && has_sw_icd=1 || pinned=
 fi
 [ "$has_sw_icd" = 1 ] && [ -n "$pinned" ] || return 0
 export VK_DRIVER_FILES="$pinned"
 export VK_ICD_FILENAMES="$pinned"
}
# Prints the first library named $1 under the container root $2, then the host root $3.
find_nvidia_library() {
 for libroot in "$2" "$3"; do
  for libdir in usr/lib64 usr/lib/x86_64-linux-gnu usr/lib; do
   [ -r "$libroot/$libdir/$1" ] && { printf '%s\n' "$libroot/$libdir/$1"; return 0; }
  done
 done
 return 1
}
# True when the container root $1 has an NVIDIA glvnd EGL vendor manifest.
nvidia_egl_vendor_manifest() {
 for manifest in "$1"/usr/share/glvnd/egl_vendor.d/*nvidia*.json "$1"/etc/glvnd/egl_vendor.d/*nvidia*.json; do
  [ -r "$manifest" ] && return 0
 done
 return 1
}
# True when the NVIDIA EGL driver in the container root $2 can draw into an X11 window:
# the container has an xcb or xlib platform manifest, or no egl-x11 platform library
# exists in the container or on the host $1 (older drivers handle X11 inside
# libEGL_nvidia). `distrobox create --nvidia` mounts libnvidia-egl-xcb/xlib without
# their 20_nvidia_xcb/xlib.json manifests, and EGL then falls back to llvmpipe.
nvidia_egl_x11_ready() {
 for manifest in "$2"/usr/share/egl/egl_external_platform.d/*.json "$2"/etc/egl/egl_external_platform.d/*.json; do
  case ${manifest##*/} in *xcb*|*xlib*) [ -r "$manifest" ] && return 0 ;; esac
 done
 for platform_library in libnvidia-egl-xcb.so.1 libnvidia-egl-xlib.so.1; do
  find_nvidia_library "$platform_library" "$2" "$1" >/dev/null && return 1
 done
 return 0
}
# --- Toolbox NVIDIA EGL manifests (issue #361) ---
# Inside Toolbox the NVIDIA EGL vendor library can exist only under /run/host. The
# privileged darling executable drops LD_LIBRARY_PATH, so a manifest with a bare library
# name does not load there: OpenGL falls back to llvmpipe and the Vulkan drawable import
# fails on the loading screen. Write private manifests with absolute library paths and
# point glvnd and the NVIDIA platform loader at them. Arguments as in
# pin_nvidia_vulkan_icd; $5 is the private directory for the manifests.
# Nothing changes outside Toolbox, on a host that is not all NVIDIA, when any EGL
# manifest variable is set, or when the container has its own NVIDIA manifest and library
# and can also reach X11 windows with them.
write_nvidia_egl_manifests() {
 [ -f "$1" ] && [ -n "$5" ] || return 0
 [ -z "${__EGL_VENDOR_LIBRARY_FILENAMES:-}" ] && [ -z "${__EGL_VENDOR_LIBRARY_DIRS:-}" ] || return 0
 [ -z "${__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES:-}" ] && [ -z "${__EGL_EXTERNAL_PLATFORM_CONFIG_DIRS:-}" ] || return 0
 host_gpus_all_nvidia "$4" || return 0
 if find_nvidia_library libEGL_nvidia.so.0 "$3" /nonexistent >/dev/null &&
  nvidia_egl_vendor_manifest "$3" && nvidia_egl_x11_ready "$2" "$3"; then
  return 0
 fi
 egl_vendor=$(find_nvidia_library libEGL_nvidia.so.0 "$3" "$2") || return 0
 (umask 077; mkdir -p "$5") || return 0
 printf '{"file_format_version":"1.0.0","ICD":{"library_path":"%s"}}\n' "$egl_vendor" >"$5/vendor.json"
 # The platform list replaces the system one, so it is exported only when it covers the
 # X11 window the game draws into (xcb or xlib); wayland stays in it when found too.
 platforms=
 x11_platform=0
 for platform in wayland:libnvidia-egl-wayland.so.1 xcb:libnvidia-egl-xcb.so.1 xlib:libnvidia-egl-xlib.so.1; do
  platform_library=$(find_nvidia_library "${platform#*:}" "$3" "$2") || continue
  printf '{"file_format_version":"1.0.0","ICD":{"library_path":"%s"}}\n' "$platform_library" >"$5/${platform%%:*}.json"
  platforms="${platforms:+$platforms:}$5/${platform%%:*}.json"
  case $platform in xcb:*|xlib:*) x11_platform=1 ;; esac
 done
 export __EGL_VENDOR_LIBRARY_FILENAMES="$5/vendor.json"
 [ "$x11_platform" = 0 ] || export __EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES="$platforms"
}
pin_nvidia_vulkan_icd /run/.toolboxenv /run/host '' /sys/class/drm
write_nvidia_egl_manifests /run/.toolboxenv /run/host '' /sys/class/drm \
 "${XDG_RUNTIME_DIR:+$XDG_RUNTIME_DIR/darling-lol-nvidia-egl}"
# On GNOME/Mutter Wayland, Xwayland writes its auth cookie under XDG_RUNTIME_DIR
# (.mutter-Xwaylandauth.*), a new one at every login. Export the newest one before any
# helper can start Darling so launchd and iokitd inherit XAUTHORITY. Nothing is copied
# to ~/.Xauthority: a copy outlives the session and then holds a dead cookie.
# Prints the newest readable cookie file in directory $1 that has an entry for display $2.
newest_xwayland_cookie() {
 newest=
 for candidate in "$1"/.mutter-Xwaylandauth.* "$1"/xauth_*; do
  [ -f "$candidate" ] && [ -r "$candidate" ] || continue
  # Without xauth the entries cannot be checked, so every readable file is a candidate.
  # Mutter writes entries with an empty display number, which match any display.
  if command -v xauth >/dev/null 2>&1; then
   display_num=${2##*:}; display_num=${display_num%%.*}
   xauth -f "$candidate" list 2>/dev/null | awk -v n="$display_num" '
    { k = $1; sub(/.*:/, "", k); if (k == n || k == "") found = 1 } END { exit !found }' || continue
  fi
  # The same choice as scripts/preflight.py: the newest file, the later name on a tie.
  if [ -z "$newest" ] || [ ! "$newest" -nt "$candidate" ]; then newest=$candidate; fi
 done
 [ -z "$newest" ] || printf '%s\n' "$newest"
}
if [ -n "${DISPLAY:-}" ] && { [ -z "${XAUTHORITY:-}" ] || [ ! -r "${XAUTHORITY:-}" ]; }; then
 xauth_dir=${XDG_RUNTIME_DIR:-}
 if [ -n "$xauth_dir" ] && [ -d "$xauth_dir" ]; then
  xauth_cookie=$(newest_xwayland_cookie "$xauth_dir" "$DISPLAY")
  if [ -n "$xauth_cookie" ]; then
   XAUTHORITY=$xauth_cookie
   export XAUTHORITY
  fi
 fi
fi
# Capture ownership before the certificate helper can start this session's runtime.
runtime_at_start=$(python3 "$runner_dir/session-supervisor.py" --prefix "$prefix_dir" --probe-runtime)
python3 "$runner_dir/ensure-darling-runtime.py"
python3 "$runner_dir/ensure-darling-service-accounts.py"
python3 "$runner_dir/ensure-league-runtime-layout.py"
# Security's system trust domain (SecTrustSettingsCopyCertificates) needs a root keychain and
# trust record built from the host CA bundle. Only a changed bundle starts Darling; a failure
# is reported but does not stop the launch.
python3 "$runner_dir/ensure-darling-root-certificates.py" ||
 echo 'Continuing without a Darling system root store; TLS clients may report untrusted roots' >&2
# Discard argument-rewriting settings from the former injected shim.
unset RCLOL_APP_ARGS RCLOL_APP_ARGS_SLOT RCLOL_APP_ARG2 RCLOL_APP_ARG2_SLOT
unset RCLOL_APP_ARG3 RCLOL_APP_ARG3_SLOT RCLOL_UX_ARG1 RCLOL_UX_ARG1_SLOT
unset RCLOL_UX_ARG2 RCLOL_UX_ARG2_SLOT
# The paired runtime presents completed GPU textures without CPU readback.
# Explicit 0 or an empty value selects the CPU fallback for diagnostics.
# Metal values come from tools/system.prop: HOST reports the real host GPU;
# COMPAT is the default MacBookPro16,1 presentation.
for option in RCLOL_GPU_DIRECT_PRESENT RCLOL_GPU_DIRECT_ASYNC RCLOL_GPU_DIRECT_VSYNC DARLING_CA_PRESENT_AT_COMMIT DARLING_CA_SKIP_LOCAL_IOSURFACE_RENDER RCLOL_FORWARD_MOUSE_MOVED RCLOL_MOUSE_CONFINEMENT; do
 eval 'value=${'"$option"'-1}'
 case "$value" in 0|'') unset "$option";; *) export "$option=$value";; esac
done
prefix=$prefix_dir
# Resolve the loader before the environment filter replaces PATH with the Mac layout.
darling_bin=$(command -v darling) || {
 echo 'darling loader not found in PATH' >&2
 exit 1
}
# RIOT_GUEST_HOME is host-side; DYLD paths must be relative to the guest root.
case "$guest_home" in
 "$prefix"/*) guest_path=/${guest_home#"$prefix"/} ;;
 *) echo "RIOT_GUEST_HOME must be inside DPREFIX" >&2; exit 1 ;;
esac
# One line naming the desktop session, so a launch log carries it without being
# asked for. The clients and the game reach the host through Xwayland unless
# RCLOL_WAYLAND=1 moves the client windows to the compositor, so a Wayland
# session without an X11 display cannot show them. GNOME is named because its
# window entries (scripts/create-shortcuts.sh) and the Mutter limits below apply
# to it only.
session_desktop=${XDG_CURRENT_DESKTOP:-unknown}
session_type=${XDG_SESSION_TYPE:-unknown}
echo "session: $session_desktop ($session_type)" >&2
if [ "$session_type" = wayland ] && [ -z "${DISPLAY:-}" ] && [ "${RCLOL_WAYLAND:-0}" != 1 ]; then
 echo "WARNING: Wayland session without DISPLAY: the Riot Client and the League client need Xwayland, which GNOME starts by default. Start it, or set RCLOL_WAYLAND=1 for the experimental native Wayland client windows (see docs/SETUP.md)." >&2
fi
case "$session_desktop" in
 *GNOME*|*gnome*)
  if [ "${RCLOL_WAYLAND:-0}" = 1 ]; then
   echo "session: on GNOME a client window cannot take focus without recent user input, and Mutter offers no tearing control, so \"VSync off\" does not reach native Wayland windows. RCLOL_WAYLAND=game keeps the clients on Xwayland." >&2
  fi
  ;;
esac
# Experimental native Wayland, off by default. RCLOL_WAYLAND=1 covers the game window and the
# League client and Riot Client windows (scope all); RCLOL_WAYLAND=game covers the game window
# only (scope game), and the clients stay on Xwayland. The game process loads
# libDarlingWayland.dylib next to libDarlingXShm.dylib and talks to the host compositor socket.
# Native code uses host Linux paths, so the socket is passed unchanged (no /Volumes/SystemRoot).
# Prints the socket for WAYLAND_DISPLAY $1 in XDG_RUNTIME_DIR $2; an absolute $1 is used as it is.
wayland_socket_path() {
 case "$1" in
  /*) printf '%s\n' "$1" ;;
  *) printf '%s/%s\n' "$2" "${1:-wayland-0}" ;;
 esac
}
wayland_mode=${RCLOL_WAYLAND:-0}
case "$wayland_mode" in
 0|'') wayland_mode=0 ;;
 1|game) ;;
 *) echo "wayland: RCLOL_WAYLAND=$wayland_mode is not 0, 1 or game; treating it as 0" >&2; wayland_mode=0 ;;
esac
# Only the values below reach the guest; an inherited value must not survive a launch without them.
unset RCLOL_WAYLAND_SOCKET RCLOL_WAYLAND_ACTIVATION_TOKEN RCLOL_WAYLAND_SCOPE RCLOL_WAYLAND_WINDOW_LOCK
wayland_socket=
wayland_library=
wayland_token=
wayland_scope=
wayland_window_lock=
if [ "$wayland_mode" != 0 ]; then
 wayland_path=$(wayland_socket_path "${WAYLAND_DISPLAY:-}" "${XDG_RUNTIME_DIR:-}")
 if [ -S "$wayland_path" ]; then
  wayland_socket=$wayland_path
  wayland_library=${DARLING_WAYLAND_LIBRARY:-$guest_path/libDarlingWayland.dylib}
  # The activation token is short-lived; it is forwarded for xdg-activation focus and never printed.
  wayland_token=${XDG_ACTIVATION_TOKEN:-}
  if [ "$wayland_mode" = 1 ]; then
   wayland_scope=all
   echo "wayland: experimental native Wayland for the game and client windows (socket $wayland_path)" >&2
   # Wayland windows never appear in X11 _NET_CLIENT_LIST, where the supervisor looks for client windows.
   # The Wayland shim holds a shared flock on this file while its process has a window, and the supervisor
   # reads that from /proc/locks; without it the session would outlive a closed client until a manual
   # `darling shutdown` (#436). $$ becomes the supervisor, which removes the file when the session ends.
   wayland_window_lock="${XDG_RUNTIME_DIR:-}/darling-lol-wayland-windows-$$.lock"
   if [ -z "${XDG_RUNTIME_DIR:-}" ] || ! (umask 077; : >"$wayland_window_lock") 2>/dev/null; then
    wayland_window_lock=
    if [ "${RCLOL_STOP_AFTER_CLIENT_SECONDS:-60}" != 0 ]; then
     echo "wayland: no window lock file in XDG_RUNTIME_DIR; the client-window idle stop is off for this session" >&2
    fi
    RCLOL_STOP_AFTER_CLIENT_SECONDS=0
   fi
  else
   wayland_scope=game
   echo "wayland: experimental native Wayland for the game window (socket $wayland_path)" >&2
  fi
 else
  echo "wayland: RCLOL_WAYLAND=$wayland_mode but no Wayland socket at $wayland_path; the game stays on X11" >&2
 fi
fi
# The client saves its locale in RiotClientSettings.yaml and prefers it over --locale, so
# an explicit RCLOL_LOCALE is ignored once a session has run in another language. The
# in-client language switch needs a self-restart, which closes the client under Darling,
# so sync an explicit RCLOL_LOCALE into the saved settings before the client starts.
# The game keeps its own language in the League product settings; sync that too so the
# client and the game use the same locale. Only `locale:` lines change, not default_locale.
if [ -n "${RCLOL_LOCALE:-}" ]; then
 case "$RCLOL_LOCALE" in
  [a-z][a-z]_[A-Z][A-Z])
   for settings in \
    "$guest_home/Library/Application Support/Riot Games/Riot Client/Config/RiotClientSettings.yaml" \
    "$prefix/Users/Shared/Riot Games/Metadata/league_of_legends.live/league_of_legends.live.product_settings.yaml"; do
    if [ -w "$settings" ]; then
     # The files use CRLF line endings; keep whatever follows the closing quote.
     sed -i "s/^\( *locale: \)\"[A-Za-z_]*\"/\1\"$RCLOL_LOCALE\"/" "$settings"
    fi
   done
   ;;
  *) echo "RCLOL_LOCALE must look like pt_BR; ignoring '$RCLOL_LOCALE'" >&2; unset RCLOL_LOCALE ;;
 esac
fi
# The first-time installer puts the client in /Users/Shared/Riot Games and then
# hands off through LaunchServices, which does not start it under Darling. Link
# the installed client where the normal launch expects it.
client="$prefix/Applications/Riot Client.app"
shared="$prefix/Users/Shared/Riot Games/Riot Client.app"
if [ -z "${RIOT_LAUNCHER_HOST:-}" ] && [ ! -e "$client" ]; then
 if [ ! -d "$shared/Contents/MacOS" ]; then
  echo "Riot Client is not installed in $prefix; run scripts/installer.sh first" >&2
  exit 1
 fi
 if [ -L "$client" ]; then
  # An absolute link (/Users/Shared/...) resolves only inside the guest; the
  # guest still uses it for --app-root, but start the client by its real path.
  client=$shared
 else
  ln -s "../Users/Shared/Riot Games/Riot Client.app" "$client"
 fi
fi
# Opt-in automatic client-in-game handling. Start the watcher only after the
# installed-client check above: a failed installer launch must not leave a
# helper behind. The preference selector returns no action for missing or
# invalid close-during-game values.
if [ -z "${RIOT_LAUNCHER_HOST:-}" ]; then
 if [ "${RCLOL_CLIENT_IN_GAME_TRICKS:-0}" = 1 ]; then
  pref="$prefix_dir/Applications/League of Legends.app/Contents/LoL/Config/LCULocalPreferences.yaml"
  mode=$(python3 "$runner_dir/client-in-game-tricks.py" "$pref" 2>/dev/null || echo none)
  case "$mode" in
   close)
    echo 'client-in-game-tricks: closeLeagueClientDuringGame=true -> close helper' >&2
    python3 "$runner_dir/close-league-client-in-game.py" --detach &
    # Opt-in: the close helper leaves the Riot Client window up, and its Chromium keeps painting (and playing the home
    # screen video) behind the game. Hiding the window is what tells it to stop under Wayland.
    if [ "${RCLOL_HIDE_RIOT_CLIENT_IN_GAME:-0}" = 1 ]; then
     echo 'client-in-game-tricks: RCLOL_HIDE_RIOT_CLIENT_IN_GAME=1 -> also hide the Riot Client window' >&2
     python3 "$runner_dir/hide-league-client-in-game.py" --detach --riot-client-only &
    fi
    ;;
   hide)
    echo 'client-in-game-tricks: closeLeagueClientDuringGame=false -> hide helper' >&2
    python3 "$runner_dir/hide-league-client-in-game.py" --detach &
    ;;
   *)
    echo 'client-in-game-tricks: no action (close-during-game off with client optimizations off, or preferences missing/invalid)' >&2
    ;;
  esac
 elif [ "${RCLOL_CLOSE_CLIENT_IN_GAME:-0}" = 1 ]; then
  python3 "$runner_dir/close-league-client-in-game.py" --detach &
 elif [ "${RCLOL_HIDE_CLIENT_IN_GAME:-0}" = 1 ]; then
  python3 "$runner_dir/hide-league-client-in-game.py" --detach &
 fi
 if [ "${RCLOL_HIDE_LEAGUE_SPLASH:-0}" = 1 ]; then
  python3 "$runner_dir/hide-league-splash-window.py" --detach &
 fi
fi
A=${RIOT_LAUNCHER_HOST:-"$client/Contents/MacOS/RiotClientServices"}
# External XIM (for example Fcitx) consumes keys before Darling forwards them.
# Use Xlib's local input method; allow explicit testing of another modifier.
# Linux C.UTF-8 is not a supported codecvt locale in the macOS client.
# Keep this scoped to the guest; product region/locale arguments remain explicit.
# The first-time installer (RIOT_LAUNCHER_HOST) exits immediately when given --app-root for a
# Riot Client that is not installed yet; only pass it for the installed client.
# Its native intro screen renders image layers with a blue cover and does not take clicks
# under Darling, so start the install directly (the Riot Client UI that follows works).
if [ -n "${RIOT_LAUNCHER_HOST:-}" ]; then
 set -- --skip-to-install --launch-product=league_of_legends --launch-patchline=live
else
 set -- --app-root="/Applications/Riot Client.app"
 # The League login theme (video background, Install/Play button) is only shown when the client
 # is started for a product. RCLOL_LAUNCH_PRODUCT= (empty) starts the bare client instead.
 if [ -n "${RCLOL_LAUNCH_PRODUCT-league_of_legends}" ]; then
  set -- "$@" --launch-product="${RCLOL_LAUNCH_PRODUCT-league_of_legends}" \
    --launch-patchline="${RCLOL_LAUNCH_PATCHLINE-live}"
 fi
fi
# --- darling-lol perf: scheduling & driver latency hints ---
# Refresh rate for display link, async presenter, and frame pacing: the primary monitor's
# current mode (the first monitor without a primary); unset falls back to 60 Hz.
if [ -z "${RCLOL_REFRESH_HZ-}" ] && command -v xrandr >/dev/null 2>&1; then
  RCLOL_REFRESH_HZ=$(xrandr --current 2>/dev/null | awk '
    / connected/ { primary = / primary / }
    /\*/ { for (i = 2; i <= NF; i++) if ($i ~ /\*/) { rate = $i; sub(/[*+]+/, "", rate)
            if (primary) { print int(rate + 0.5); found = 1; exit } else if (first == "") first = int(rate + 0.5) } }
    END { if (!found && first != "") print first }')
fi
if [ -n "${RCLOL_REFRESH_HZ-}" ]; then export RCLOL_REFRESH_HZ; fi
# Cap the Chromium-based clients (Riot Client, LeagueClientUx) at 60 Hz by default on
# high-refresh displays: driving their UI compositing at 144-240 Hz saturates CrRendererMain
# during heavy screens (such as ARAM champ select) and can starve Chromium's audio SyncReader.
# The League game process ignores RCLOL_CLIENT_REFRESH_HZ and keeps RCLOL_REFRESH_HZ.
# Set RCLOL_CLIENT_REFRESH_HZ explicitly (e.g. 30, 144, or empty to follow RCLOL_REFRESH_HZ)
# to override.
if [ -z "${RCLOL_CLIENT_REFRESH_HZ+set}" ]; then
  case "${RCLOL_REFRESH_HZ-}" in
    ''|*[!0-9]*|?????*) ;;
    *)
      if [ "$RCLOL_REFRESH_HZ" -gt 60 ] && [ "$RCLOL_REFRESH_HZ" -le 1000 ]; then
        RCLOL_CLIENT_REFRESH_HZ=60
      fi
      ;;
  esac
fi
if [ -n "${RCLOL_CLIENT_REFRESH_HZ-}" ]; then export RCLOL_CLIENT_REFRESH_HZ; fi
# Vulkan WSI & Mesa optimizations
export MESA_NO_ERROR="${MESA_NO_ERROR:-1}"
# Mesa resolves its shader disk cache below $HOME, which inside the guest is
# /Users/<user>: that path does not exist on the host filesystem, so every process logs
# "Failed to create /Users for shader cache (Permission denied)---disabling" and
# recompiles every shader on start (212 such lines in one launcher log). The host Mesa
# loaded into the guest reads MESA_SHADER_CACHE_DIR verbatim, so point it at a host
# directory; Mesa creates mesa_shader_cache/ and radv_builtin_shaders/ below it.
cache_root=${XDG_CACHE_HOME:-${HOME:-$prefix_dir}/.cache}/darling-lol
MESA_SHADER_CACHE_DIR="${MESA_SHADER_CACHE_DIR:=$cache_root}"
# A directory that cannot be created (root-owned parent, full disk) makes Mesa
# disable the disk cache silently, so every game recompiles every pipeline and
# hitch at first use. Fall back to the default rather than run cache-less.
if ! mkdir -p "$MESA_SHADER_CACHE_DIR" 2>/dev/null || [ ! -w "$MESA_SHADER_CACHE_DIR" ]; then
	echo "run-riot-client: MESA_SHADER_CACHE_DIR=$MESA_SHADER_CACHE_DIR is not writable; using $cache_root" >&2
	MESA_SHADER_CACHE_DIR=$cache_root
	mkdir -p "$MESA_SHADER_CACHE_DIR" 2>/dev/null || true
fi
export MESA_SHADER_CACHE_DIR
# NVIDIA's GL and Vulkan drivers keep their shader cache in __GL_SHADER_DISK_CACHE_PATH,
# else below $XDG_CACHE_HOME or $HOME/.cache/nvidia. Inside the guest $HOME is
# /Users/<user>, so mkdir("/Users/<user>/.cache/nvidia/") fails and the driver silently
# runs without a disk cache: every start recompiles every shader and pipeline. Use the
# same host cache root as Mesa; the driver creates GLCache/ below it. A value set by the
# user is kept.
if [ -z "${__GL_SHADER_DISK_CACHE_PATH-}" ]; then
	__GL_SHADER_DISK_CACHE_PATH=$cache_root/nvidia
	mkdir -p "$__GL_SHADER_DISK_CACHE_PATH" 2>/dev/null || true
fi
export __GL_SHADER_DISK_CACHE_PATH
# NVIDIA proprietary driver: limit pre-rendered frames.
export __GL_MaxFramesAllowed="${__GL_MaxFramesAllowed:-1}"
# Threaded optimizations stay off: with them, NVIDIA 580 (the last branch for
# Pascal GPUs) with egl-x11 1.0.6 rejects the X11 EGLDisplay with EGL_BAD_DISPLAY
# on every thread that has a context current, and the game window stays black.
export __GL_THREADED_OPTIMIZATIONS="${__GL_THREADED_OPTIMIZATIONS:-0}"
export __GL_YIELD="${__GL_YIELD:-NOTHING}"
# Reduce timer slack for tighter scheduling in the game process tree.
if [ -w /proc/self/timerslack_ns ]; then
  echo 1 > /proc/self/timerslack_ns 2>/dev/null || true
fi
# On affected setups Chromium's default temp directory is unusable. Electron
# can copy app.asar entries to temporary files for async reads and report a
# failed copy as "not found". Use a writable guest directory by default.
# Riot's CheckInstalls agent writes its launchd plist here without creating the
# folder. Provide the user-owned directory with the permissions macOS uses.
mkdir -p -m 755 "$prefix_dir$guest_path/Library/LaunchAgents" 2>/dev/null ||
 echo 'run-riot-client: could not create the LaunchAgents folder' >&2
# Discord Rich Presence: the client's Discord SDK looks for discord-ipc-N in the guest's
# $XDG_RUNTIME_DIR (else TMPDIR, which Darling sets to /private/tmp). Those paths resolve
# inside the prefix, so link them to the host sockets; vchroot follows /Volumes/SystemRoot
# out to the host root. Discord itself picks XDG_RUNTIME_DIR, TMPDIR, TMP, TEMP, then /tmp;
# Flatpak/Snap Discord and Vesktop keep the socket in a subdirectory.
# RCLOL_DISCORD_RPC=0 removes links left by an earlier launch instead.
guest_ipc="$prefix${XDG_RUNTIME_DIR:-/private/tmp}"
if [ "${RCLOL_DISCORD_RPC:-1}" != 0 ]; then
 # The Discord SDK registers each Riot product's launch command by writing
 # ~/Library/Application Support/discord/games/<application id>.json. That folder
 # exists on a Mac where Discord was installed and the SDK does not create it, so
 # in a fresh prefix every registration failed ("Discord failed to register launch
 # command"). With the host Discord linked in, keep it as Discord would leave it.
 mkdir -p "$prefix_dir$guest_path/Library/Application Support/discord/games" 2>/dev/null ||
  echo 'discord-rpc: could not create the Discord games folder' >&2
 host_ipc=${XDG_RUNTIME_DIR:-${TMPDIR:-${TMP:-${TEMP:-/tmp}}}}
 discord_found=0
 for dir in "$host_ipc" "$host_ipc/app/com.discordapp.Discord" "$host_ipc/app/dev.vencord.Vesktop" "$host_ipc/snap.discord"; do
  for n in 0 1 2 3 4 5 6 7 8 9; do
   if [ -S "$dir/discord-ipc-$n" ]; then host_ipc=$dir; discord_found=1; break 2; fi
  done
 done
 # The guest has its own PID namespace, so the PID the client sends with SET_ACTIVITY means
 # nothing to the host Discord, which then shows no activity (#286). The relay forwards the
 # slots it prints and swaps that PID for the client's host PID; it exits with this session
 # ($$ becomes the session supervisor below). RCLOL_DISCORD_PID_RELAY=0 links straight to Discord.
 # One directory per session: a relay leaves with its own session, so it is never shared.
 relay_dir="${XDG_RUNTIME_DIR:-/tmp}/darling-lol-discord-$(id -u)/$$"
 relayed=''
 # Without a running Discord there is nothing to relay: keep the direct links for a later start.
 if [ "$discord_found" = 1 ] && [ "${RCLOL_DISCORD_PID_RELAY:-1}" != 0 ]; then
  # The relay also sets the League activity while the game runs, since the client
  # never sends one; RCLOL_DISCORD_GAME_ACTIVITY=0 keeps only the forwarding.
  game_activity_flag=''
  [ "${RCLOL_DISCORD_GAME_ACTIVITY:-1}" != 0 ] || game_activity_flag='--no-game-activity'
  relayed=$(python3 "$runner_dir/discord-ipc-relay.py" --host-dir "$host_ipc" \
   --relay-dir "$relay_dir" --watch-pid "$$" $game_activity_flag) || relayed=''
 fi
 (mkdir -p "$guest_ipc" && for n in 0 1 2 3 4 5 6 7 8 9; do
  target=$host_ipc
  case " $relayed " in *" $n "*) target=$relay_dir ;; esac
  ln -sfn "/Volumes/SystemRoot$target/discord-ipc-$n" "$guest_ipc/discord-ipc-$n" || exit 1
 done) || echo 'discord-rpc: could not link the Discord IPC sockets; continuing without them' >&2
else
 # Only links this launcher made: they point through /Volumes/SystemRoot. The guest searches
 # its XDG_RUNTIME_DIR and TMPDIR, so links elsewhere (an old runtime dir) are unreachable.
 for link in "$guest_ipc"/discord-ipc-[0-9] "$prefix"/private/tmp/discord-ipc-[0-9]; do
  case $(readlink "$link" 2>/dev/null) in
   /Volumes/SystemRoot/*) rm -f "$link" ;;
  esac
 done
fi
# exec-guest.py closes host file descriptors above stderr before starting the guest. A shell
# loop cannot: dash only accepts single-digit descriptors in redirections.
# Keep the launcher as a supervisor: on Ctrl+C/terminal close it stops the
# guest session instead of orphaning launchd/mldr and the client tree. It also
# shuts the runtime down after the loader exits, unless another session already
# owned it. Set RCLOL_CLEAN_ON_EXIT=0 for the previous exec-only behaviour, and
# RCLOL_STOP_AFTER_CLIENT_SECONDS=N to stop once the client window has been
# gone for N seconds with no game running.
export RCLOL_STOP_AFTER_CLIENT_SECONDS="${RCLOL_STOP_AFTER_CLIENT_SECONDS:-60}"

# Prefer canonical prefix overlays (/System/Library/Frameworks, /usr/lib) when
# synced by install-runtime.sh so guest processes run without DYLD_LIBRARY_PATH
# or DYLD_FRAMEWORK_PATH (issue #31). Fall back to RuntimeLibraries/Frameworks
# on unsynced prefixes, explicit DYLD_* overrides, or RCLOL_CANONICAL_OVERLAYS=0.
dyld_library_path=
dyld_framework_path=
if [ "${RCLOL_CANONICAL_OVERLAYS:-1}" = 0 ] ||
   [ -n "${DYLD_LIBRARY_PATH:-}" ] || [ -n "${DYLD_FRAMEWORK_PATH:-}" ] ||
   [ ! -f "$prefix_dir/System/Library/Frameworks/Metal.framework/Versions/A/Metal" ] ||
   [ ! -f "$prefix_dir/usr/lib/darling/libindium.dylib" ]; then
 dyld_library_path=${DYLD_LIBRARY_PATH:-$guest_path/RuntimeLibraries}
 dyld_framework_path=${DYLD_FRAMEWORK_PATH:-$guest_path/RuntimeFrameworks}
fi

exec python3 "$runner_dir/session-supervisor.py" --prefix "$prefix" \
  --darling "${darling_bin:-darling}" --runtime-at-start "$runtime_at_start" \
  --guest-log "$prefix_dir$guest_path/Library/Logs/Riot Games/Riot Client" \
  ${wayland_window_lock:+--wayland-window-lock "$wayland_window_lock"} -- \
  python3 "$runner_dir/exec-guest.py" env -u ELECTRON_RUN_AS_NODE -u DYLD_INSERT_LIBRARIES \
  -u DYLD_LIBRARY_PATH -u DYLD_FRAMEWORK_PATH EGL_PLATFORM=x11 \
  MAC_CHROMIUM_TMPDIR="${MAC_CHROMIUM_TMPDIR:-/private/tmp}" \
  LANG="${RCLOL_GUEST_LOCALE:-en_US.UTF-8}" LC_ALL="${RCLOL_GUEST_LOCALE:-en_US.UTF-8}" \
  mesa_glthread="${RCLOL_MESA_GLTHREAD-${mesa_glthread-false}}" \
  XMODIFIERS="${RCLOL_XMODIFIERS:-@im=none}" DISPLAY="${DISPLAY:-:1}" \
  ${dyld_library_path:+DYLD_LIBRARY_PATH="$dyld_library_path"} \
  ${dyld_framework_path:+DYLD_FRAMEWORK_PATH="$dyld_framework_path"} \
  DARLING_XSHM_LIBRARY="${DARLING_XSHM_LIBRARY:-$guest_path/libDarlingXShm.dylib}" \
  ${wayland_socket:+RCLOL_WAYLAND_SOCKET="$wayland_socket"} \
  ${wayland_socket:+RCLOL_WAYLAND_SCOPE="$wayland_scope"} \
  ${wayland_socket:+DARLING_WAYLAND_LIBRARY="$wayland_library"} \
  ${wayland_token:+RCLOL_WAYLAND_ACTIVATION_TOKEN="$wayland_token"} \
  ${wayland_window_lock:+RCLOL_WAYLAND_WINDOW_LOCK="$wayland_window_lock"} \
  "$darling_bin" "$A" --region="${RCLOL_REGION:-@REGION@}" --locale="${RCLOL_LOCALE:-@LOCALE@}" \
    "$@" \
    --log-dir="$guest_path/Library/Logs/Riot Games/Riot Client"
