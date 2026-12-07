#!/bin/sh
# Preserve diagnostics when a menu launcher has no terminal attached.
set -eu
umask 077
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
mkdir -p "$repo/build"
log="$repo/build/desktop-launch.log"
touch "$log"
chmod 600 "$log"
exec >>"$log" 2>&1
# The log is appended to across launches; mark where each one starts and when,
# so the time from the click to the client windows can be read back.
printf '==== desktop launch %s ====\n' "$(date '+%Y-%m-%dT%H:%M:%S%z' 2>/dev/null || echo unknown)"
exec "$repo/scripts/run.sh" "$@"
