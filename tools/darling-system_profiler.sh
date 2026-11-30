#!/bin/sh
# system_profiler for the Darling prefix: reports the host's real display and
# network hardware for the data types applications query at startup. The hardware
# and software overviews come from the guest's own IOKit, sysctl and sw_vers, so they
# match what other APIs report (including a configure-darling-platform.py override).
# Installed as /usr/sbin/system_profiler by tools/install-darling-system-profiler.py.
host=${RCLOL_SYSTEM_ROOT:-/Volumes/SystemRoot}
xml=0
types=
while [ $# -gt 0 ]; do
 case "$1" in
  -xml) xml=1;;
  -detailLevel|-timeout) shift;;
  -listDataTypes) printf 'Available Datatypes:\nSPAirPortDataType\nSPDisplaysDataType\nSPEthernetDataType\nSPHardwareDataType\nSPSoftwareDataType\n'; exit 0;;
  SP*DataType) types="$types $1";;
 esac
 shift
done
[ -n "$types" ] || types=" SPHardwareDataType SPSoftwareDataType SPDisplaysDataType SPEthernetDataType SPAirPortDataType"

escape() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

pci_name() { # vendor device (hex without 0x) -> "Vendor Model"
 for ids in "$host/usr/share/hwdata/pci.ids" "$host/usr/share/misc/pci.ids"; do
  [ -r "$ids" ] || continue
  awk -v v="$1" -v d="$2" '
   /^[0-9a-f][0-9a-f][0-9a-f][0-9a-f]  / { found = ($1 == v); if (found) { vendor = $0; sub(/^[0-9a-f]+  /, "", vendor) } next }
   found && /^\t[0-9a-f][0-9a-f][0-9a-f][0-9a-f]  / && $1 == d { model = $0; sub(/^\t[0-9a-f]+  /, "", model); exit }
   END {
    if (v == "1002") vendor = "AMD"; else if (v == "10de") vendor = "NVIDIA"; else if (v == "8086") vendor = "Intel"
    if (match(model, /\[[^]]*\]/)) model = substr(model, RSTART + 1, RLENGTH - 2)
    if (vendor != "" && model != "") print vendor " " model; else if (vendor != "") print vendor " Graphics"
   }' "$ids"
  return
 done
 case "$1" in
  1002) echo 'AMD Graphics';;
  10de) echo 'NVIDIA Graphics';;
  8086) echo 'Intel Graphics';;
  *) echo 'Display';;
 esac
}

valid_vram() { # positive decimal MB, bounded so the shell test cannot overflow
 case "$1" in ''|*[!0-9]*) return 1;; esac
 [ "${#1}" -le 7 ] && [ "$1" -gt 0 ] && [ "$1" -le 1048576 ]
}

card_vram_bytes() { # amdgpu's mem_info_vram_total in bytes, 0 when absent or not a number
 v=$(cat "$1/device/mem_info_vram_total" 2>/dev/null) || v=
 case "$v" in ''|*[!0-9]*) echo 0;; *) echo "$v";; esac
}

# True when the AMD card $1 sits beside the host's discrete GPU: an NVIDIA card, or an
# AMD card with more VRAM (an APU's carve-out is far smaller than a dGPU's memory).
# The mac name then presents it as the MacBookPro16,1's integrated UHD Graphics 630, so
# an APU + dGPU host shows the Mac's pair instead of two Radeon Pro 5500Ms. Same rule as
# presentedAsIntegrated in patches/iokitd.patch and patches/metal.patch.
presented_as_integrated() {
 [ "$(sed 's/^0x//' "$1/device/vendor" 2>/dev/null)" = 1002 ] || return 1
 own_device=$(sed 's/^0x//' "$1/device/device" 2>/dev/null)
 own_vram=$(card_vram_bytes "$1")
 for other in "$host"/sys/class/drm/card[0-9] "$host"/sys/class/drm/card[0-9][0-9]; do
  [ -r "$other/device/vendor" ] && [ -r "$other/device/device" ] || continue
  other_vendor=$(sed 's/^0x//' "$other/device/vendor"); other_device=$(sed 's/^0x//' "$other/device/device")
  [ "$other_vendor" = 1002 ] && [ "$other_device" = "$own_device" ] && continue
  [ "$other_vendor" = 10de ] && return 0
  if [ "$other_vendor" = 1002 ] &&
     awk -v a="$(card_vram_bytes "$other")" -v b="$own_vram" 'BEGIN { exit !(a + 0 > b + 0) }'; then
   return 0
  fi
 done
 return 1
}

vram_text() { # MB -> the unit system_profiler prints: whole gigabytes as GB
 mb=$(printf '%s' "$1" | sed 's/^0*//') # a leading zero would read as octal below
 if [ $((mb % 1024)) -eq 0 ]; then echo "$((mb / 1024)) GB"; else echo "$mb MB"; fi
}

# The rest of what a MacBookPro16,1 lists for its two GPUs after the device ID.
mac_gpu_details() { # $1 = kind; label|xml key|text value|xml value per line
 case "$1" in
  mac_igpu) echo 'Revision ID|spdisplays_revision-id|0x0002|0x0002';;
  mac_dgpu)
   echo 'Revision ID|spdisplays_revision-id|0x0040|0x0040'
   echo 'ROM Revision|spdisplays_rom-revision|113-D3220E-190|113-D3220E-190'
   echo 'VBIOS Version|spdisplays_vbios-version|113-D32206U1-020|113-D32206U1-020'
   echo 'Option ROM Version|spdisplays_optionrom-version|113-D32206U1-020|113-D32206U1-020'
   echo 'EFI Driver Version|spdisplays_efi-version|01.A1.190|01.A1.190';;
  *) return;;
 esac
 echo 'Automatic Graphics Switching|spdisplays_automatic_graphics_switching|Supported|spdisplays_supported'
 echo 'gMux Version|spdisplays_gmux-version|5.0.0|5.0.0'
 echo 'Metal Support|spdisplays_mtlgpufamilysupport|Metal 3|spdisplays_metal3'
}

displays() { # one line per GPU: kind|vendor|device|vram MB or empty|name|bus
 # kind is mac_dgpu or mac_igpu for a card shown as one of the Mac's GPUs, else empty.
 # It comes first so that a host name holding a "|" cannot reach it.
 # HOST reports the host card. COMPAT is the default MacBookPro16,1 presentation,
 # selected by tools/system.prop; it only changes the reported identity, never
 # the host, the driver, or the GPU that actually presents frames. The mac name
 # presents Intel, and an AMD card beside the discrete GPU, as the
 # MacBookPro16,1's UHD Graphics 630 and the discrete
 # vendors (AMD, NVIDIA) as its Radeon Pro 5500M, like iokitd and Metal do: no
 # Mac that runs macOS 14 has an NVIDIA GPU.
 # Run outside the launcher, nothing is handed over: read the installed profile.
 prop=${RCLOL_SYSTEM_PROP:-/private/etc/darling-system.prop}
 if [ -z "${RCLOL_PLATFORM_PROFILE:-}" ] && [ -r "$prop" ]; then
  RCLOL_PLATFORM_PROFILE=$(sed -n 's/^profile=//p' "$prop" | tail -n 1)
  case "$RCLOL_PLATFORM_PROFILE" in host|compat) ;; *) RCLOL_PLATFORM_PROFILE=compat;; esac
  [ -n "${RCLOL_GPU_NAME:-}" ] || RCLOL_GPU_NAME=$(sed -n "s/^$RCLOL_PLATFORM_PROFILE\.gpu\.name=//p" "$prop" | tail -n 1)
  [ -n "${RCLOL_GPU_VRAM_MB:-}" ] || RCLOL_GPU_VRAM_MB=$(sed -n "s/^$RCLOL_PLATFORM_PROFILE\.gpu\.vram=//p" "$prop" | tail -n 1)
 fi
 profile=${RCLOL_PLATFORM_PROFILE:-compat}
 gpu_mode=${RCLOL_GPU_NAME:-}
 if [ -z "$gpu_mode" ]; then
  case "${DARLING_METAL_MAC_GPU_NAME:-}" in '') ;; 0) ;; *) gpu_mode=mac;; esac
 fi
 [ -n "$gpu_mode" ] || gpu_mode=host
 mac_gpu_profile=0
 [ "$gpu_mode" = mac ] && mac_gpu_profile=1
 profile_vram=${RCLOL_GPU_VRAM_MB:-}
 [ -n "$profile_vram" ] || profile_vram=${DARLING_METAL_VRAM_MB:-}
 case "$profile_vram" in host) profile_vram=;; esac
 valid_vram "$profile_vram" || profile_vram=
 host_vram=${RCLOL_HOST_GPU_VRAM_MB:-}
 valid_vram "$host_vram" || host_vram=
 for card in "$host"/sys/class/drm/card[0-9] "$host"/sys/class/drm/card[0-9][0-9]; do
  [ -r "$card/device/vendor" ] || continue
  vendor=$(sed 's/^0x//' "$card/device/vendor"); device=$(sed 's/^0x//' "$card/device/device")
  vram=
  if [ -r "$card/device/mem_info_vram_total" ]; then
   vram=$(awk '{ printf "%d", $1 / 1048576 }' "$card/device/mem_info_vram_total")
  fi
  # The host value comes from nvidia-smi for a single NVIDIA GPU; other cards must not inherit it.
  if [ -z "$vram" ] && [ "$vendor" = 10de ]; then vram=$host_vram; fi
  [ -n "$profile_vram" ] && vram=$profile_vram
  name=; bus=builtin; kind=
  if [ "$vendor" = 10de ] && [ -r "$card/device/uevent" ]; then
   slot=$(sed -n 's/^PCI_SLOT_NAME=//p' "$card/device/uevent" | head -n 1)
   if [ -n "$slot" ] && [ -r "$host/proc/driver/nvidia/gpus/$slot/information" ]; then
    name=$(sed -n 's/^Model:[ \t]*//p' "$host/proc/driver/nvidia/gpus/$slot/information" | head -n 1)
    nv_bus=$(sed -n 's/^Bus Type:[ \t]*//p' "$host/proc/driver/nvidia/gpus/$slot/information" | head -n 1)
    [ "$nv_bus" = PCIe ] && bus=pcie
   fi
  fi
  [ -n "$name" ] || name=$(pci_name "$vendor" "$device"); [ -n "$name" ] || name="Display"
  if [ "$mac_gpu_profile" = 1 ]; then
   [ "$vendor" = 1002 ] && presented_as_integrated "$card" && vendor=8086
   case "$vendor" in
    1002|10de) vendor=1002; device=7340; name='AMD Radeon Pro 5500M'
          valid_vram "$vram" || vram=4096
          bus=pcie; kind=mac_dgpu;;
    8086) vendor=8086; device=3e9b; name='Intel UHD Graphics 630'
          vram=; bus=builtin; kind=mac_igpu;;
   esac
  elif [ "$gpu_mode" != host ]; then
   name=$gpu_mode
  fi
  echo "$kind|$vendor|$device|$vram|$name|$bus"
 done
}

load_platform() { # IOPlatformExpertDevice string properties, "key|value" per line
 # String values print as "value", NUL-terminated data as <"value">; other data is skipped.
 platform_properties=$(ioreg -rd1 -c IOPlatformExpertDevice 2>/dev/null |
  sed -n 's/^[ |]*"\([^"]*\)" = <\{0,1\}"\(.*\)">\{0,1\}$/\1|\2/p')
}
platform() {
 printf '%s\n' "$platform_properties" | awk -v key="$1" 'index($0, key "|") == 1 { print substr($0, length(key) + 2); exit }'
}

machine_name() { # model identifier -> marketing family, as in About This Mac
 case "$1" in
  MacBookPro*) echo 'MacBook Pro';; MacBookAir*) echo 'MacBook Air';; MacBook*) echo 'MacBook';;
  iMacPro*) echo 'iMac Pro';; iMac*) echo 'iMac';; Macmini*) echo 'Mac mini';; MacPro*) echo 'Mac Pro';;
  *) echo 'Mac';;
 esac
}

hardware() { # label|xml key|xml type|value for each known field
 load_platform
 model=$(platform model)
 cores=$(sysctl -n hw.physicalcpu 2>/dev/null)
 memory=$(sysctl -n hw.memsize 2>/dev/null | awk '$1 > 0 { printf "%d GB", $1 / 1073741824 + 0.5 }')
 speed=$(sysctl -n hw.cpufrequency 2>/dev/null | awk '$1 > 0 { printf "%.1f GHz", $1 / 1e9 }')
 l2=$(sysctl -n hw.l2cachesize 2>/dev/null | awk '$1 > 0 { printf "%d KB", $1 / 1024 }')
 l3=$(sysctl -n hw.l3cachesize 2>/dev/null | awk '$1 > 0 { printf "%d MB", $1 / 1048576 }')
 echo "Model Name|machine_name|string|${model:+$(machine_name "$model")}"
 echo "Model Identifier|machine_model|string|$model"
 echo "Processor Name|cpu_type|string|$(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
 echo "Processor Speed|current_processor_speed|string|$speed"
 echo "Number of Processors|packages|integer|$(sysctl -n hw.packages 2>/dev/null)"
 echo "Total Number of Cores|number_processors|integer|$cores"
 echo "L2 Cache (per Core)|l2_cache_core|string|$l2"
 echo "L3 Cache|l3_cache|string|$l3"
 echo "Memory|physical_memory|string|$memory"
 echo "Serial Number (system)|serial_number|string|$(platform IOPlatformSerialNumber)"
 echo "Hardware UUID|platform_UUID|string|$(platform IOPlatformUUID)"
 echo "Provisioning UDID|provisioning_UDID|string|$(platform provisioning_UDID)"
}

software() {
 name=$(sw_vers -productName 2>/dev/null); version=$(sw_vers -productVersion 2>/dev/null)
 build=$(sw_vers -buildVersion 2>/dev/null)
 echo "System Version|os_version|string|${version:+${name:-macOS} $version${build:+ ($build)}}"
 echo "Kernel Version|kernel_version|string|$(uname -sr 2>/dev/null)"
 echo "Boot Volume|boot_volume|string|Macintosh HD"
 echo "Boot Mode|boot_mode|string|normal_boot"
 echo "Computer Name|local_host_name|string|$(hostname -s 2>/dev/null)"
 echo "User Name|user_name|string|${USER:-$(id -un 2>/dev/null)}"
}

overview_xml() { # $1 = _name; fields on stdin; empty values are omitted
 echo '   <dict>'
 echo "    <key>_name</key><string>$1</string>"
 while IFS='|' read -r label key kind value; do
  [ -n "$value" ] || continue
  if [ "$kind" = integer ]; then
   case "$value" in *[!0-9]*) continue;; esac
   echo "    <key>$key</key><integer>$value</integer>"
  else
   echo "    <key>$key</key><string>$(printf '%s' "$value" | escape)</string>"
  fi
 done
 echo '   </dict>'
}

overview_text() { # $1 = section title, $2 = overview title; fields on stdin
 printf '%s:\n\n    %s:\n\n' "$1" "$2"
 while IFS='|' read -r label key kind value; do
  [ "$key" != boot_mode ] || value=Normal
  [ -z "$value" ] || printf '      %s: %s\n' "$label" "$value"
 done
 echo
}

interfaces() { # $1 = wired|wireless; physical host interfaces only
 for path in "$host"/sys/class/net/*; do
  [ -e "$path/device" ] || continue
  if [ -d "$path/wireless" ] || [ -e "$path/phy80211" ]; then kind=wireless; else kind=wired; fi
  [ "$kind" = "$1" ] && basename "$path"
 done
}

if [ "$xml" = 1 ]; then
 echo '<?xml version="1.0" encoding="UTF-8"?>'
 echo '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
 echo '<plist version="1.0">'
 echo '<array>'
 for type in $types; do
  echo ' <dict>'
  echo "  <key>_dataType</key><string>$type</string>"
  echo '  <key>_items</key>'
  echo '  <array>'
  case "$type" in
   SPHardwareDataType) hardware | overview_xml hardware_overview;;
   SPSoftwareDataType) software | overview_xml os_overview;;
   SPDisplaysDataType)
    displays | while IFS='|' read -r kind vendor device vram name bus; do
     name=$(printf '%s' "$name" | escape)
     echo '   <dict>'
     case "$kind" in mac_igpu|mac_dgpu)
      { # the keys macOS uses for this GPU, in the sorted order it writes them
       case "$kind" in
        mac_igpu)
         echo '_name|kHW_IntelUHDGraphics630Item'
         echo '_spdisplays_vram|1536 MB'
         echo 'spdisplays_vendor|Intel'
         echo 'spdisplays_vram_shared|1536 MB'
         echo 'sppci_bus|spdisplays_builtin';;
        mac_dgpu)
         echo '_name|kHW_AMDRadeonPro5500MItem'
         echo 'spdisplays_pcie_width|x16'
         echo 'spdisplays_vendor|sppci_vendor_amd'
         echo "spdisplays_vram|$(vram_text "$vram")"
         echo 'sppci_bus|spdisplays_pcie_device';;
       esac
       echo "spdisplays_device-id|0x$device"
       mac_gpu_details "$kind" | while IFS='|' read -r label key text value; do echo "$key|$value"; done
       echo "sppci_model|$name"
       echo 'sppci_device_type|spdisplays_gpu'
      } | LC_ALL=C sort -t '|' -k 1,1 | while IFS='|' read -r key value; do
       echo "    <key>$key</key><string>$value</string>"
      done;;
     *)
      echo "    <key>_name</key><string>$name</string>"
      echo "    <key>spdisplays_bus</key><string>spdisplays_$bus</string>"
      echo "    <key>spdisplays_device-id</key><string>0x$device</string>"
      echo "    <key>spdisplays_vendor</key><string>${name%% *} (0x$vendor)</string>"
      [ -z "$vram" ] || echo "    <key>spdisplays_vram</key><string>$vram MB</string>"
      echo "    <key>sppci_model</key><string>$name</string>"
      echo '    <key>sppci_device_type</key><string>spdisplays_gpu</string>';;
     esac
     echo '   </dict>'
    done;;
   SPEthernetDataType)
    interfaces wired | while read -r name; do
     echo '   <dict>'
     echo '    <key>_name</key><string>ethernet</string>'
     echo "    <key>spethernet_BSD_Name</key><string>$name</string>"
     echo '   </dict>'
    done;;
   SPAirPortDataType)
    echo '   <dict>'
    echo '    <key>spairport_airport_interfaces</key>'
    echo '    <array>'
    interfaces wireless | while read -r name; do
     echo '     <dict>'
     echo "      <key>_name</key><string>$name</string>"
     echo '      <key>spairport_wireless_card_type</key><string>Wi-Fi</string>'
     echo '     </dict>'
    done
    echo '    </array>'
    echo '   </dict>';;
  esac
  echo '  </array>'
  echo ' </dict>'
 done
 echo '</array>'
 echo '</plist>'
 exit 0
fi

for type in $types; do
 case "$type" in
  SPHardwareDataType) hardware | overview_text Hardware 'Hardware Overview';;
  SPSoftwareDataType) software | overview_text Software 'System Software Overview';;
  SPDisplaysDataType)
   printf 'Graphics/Displays:\n\n'
   displays | while IFS='|' read -r kind vendor device vram name bus; do
    [ "$bus" = pcie ] && bus_text=PCIe || bus_text='Built-In'
    printf '    %s:\n\n      Chipset Model: %s\n      Type: GPU\n      Bus: %s\n' "$name" "$name" "$bus_text"
    case "$kind" in
     mac_igpu) printf '      VRAM (Dynamic, Max): 1536 MB\n      Vendor: Intel\n';;
     mac_dgpu) printf '      PCIe Lane Width: x16\n      VRAM (Total): %s\n      Vendor: AMD (0x1002)\n' "$(vram_text "$vram")";;
     *) [ -z "$vram" ] || printf '      VRAM (Total): %s MB\n' "$vram"
        printf '      Vendor: %s (0x%s)\n' "${name%% *}" "$vendor";;
    esac
    printf '      Device ID: 0x%s\n' "$device"
    mac_gpu_details "$kind" | while IFS='|' read -r label key text value; do
     printf '      %s: %s\n' "$label" "$text"
    done
    echo
   done;;
  SPEthernetDataType)
   printf 'Ethernet Cards:\n\n'
   interfaces wired | while read -r name; do
    printf '    ethernet:\n\n      Type: Ethernet Controller\n      BSD name: %s\n\n' "$name"
   done;;
  SPAirPortDataType)
   printf 'Wi-Fi:\n\n      Interfaces:\n'
   interfaces wireless | while read -r name; do
    printf '        %s:\n          Card Type: Wi-Fi\n\n' "$name"
   done;;
 esac
done
