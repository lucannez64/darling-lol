#!/usr/bin/env bash
set -euo pipefail
: "${DARLING_HOST_UID:?missing Darling user namespace}"
: "${DARLING_WORKSPACE:?missing Darling workspace}"
if [ "${DARLING_SETUP:-0}" != 1 ] && [ "${1:-}" != shutdown ]; then
  python3 "$DARLING_WORKSPACE/scripts/nix-state.py" check || {
    echo 'Rootless runtime readiness missing; run darling-lol --installer in a terminal.' >&2
    exit 1
  }
fi
# This is namespace root (a subordinate host UID), not host root. Keep real
# UID/GID intact so Darling initializes the correct guest account and ownership.
darling="$DARLING_WORKSPACE/usr-local/bin/darling"
# bubblewrap sets no_new_privs, under which older kernels drop an effective UID
# set before exec (issue #383). The preload takes namespace root after exec
# instead; it removes itself from LD_PRELOAD and restores the caller's value.
if [ -n "${DARLING_ROOTLESS_INIT:-}" ] && [ -f "$DARLING_ROOTLESS_INIT" ]; then
  export DARLING_ROOTLESS_SAVED_LD_PRELOAD="${LD_PRELOAD:-}"
  export DARLING_ROOTLESS_INIT_REQUEST=1
  export LD_PRELOAD="$DARLING_ROOTLESS_INIT${LD_PRELOAD:+:$LD_PRELOAD}"
  exec "$darling" "$@"
fi
exec setpriv --euid 0 --egid 0 --keep-groups "$darling" "$@"
