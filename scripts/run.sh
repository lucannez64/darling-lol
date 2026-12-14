#!/bin/sh
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo"
if [ -n "${DARLING_WORKSPACE:-}" ] && ! python3 scripts/nix-state.py check; then
  echo 'Rootless runtime readiness is missing or incompatible; run darling-lol --installer in a terminal.' >&2
  exit 1
fi
# Leave redirections (including desktop-run.sh) alone. Replace the log with
# a private file so an old link cannot redirect or expose this launch.
if [ -t 1 ] && [ -t 2 ] && [ "${RCLOL_LAUNCH_LOG:-1}" != 0 ] \
  && command -v tee >/dev/null && mkdir -p build \
  && launch_dir=$(mktemp -d build/.launch.XXXXXXXX); then
  if mkfifo "$launch_dir/out" && (umask 077; : >"$launch_dir/log") \
    && mv -Tf "$launch_dir/log" build/lol-launch.log; then
    # Keep the launcher in the foreground so exec preserves its exit status.
    tee -i -a build/lol-launch.log <"$launch_dir/out" &
    exec >"$launch_dir/out" 2>&1
  fi
  rm -f "$launch_dir/out" "$launch_dir/log"
  rmdir "$launch_dir"
fi
export PATH="${DARLING_RUNNER_DIR:+$DARLING_RUNNER_DIR:}$repo/usr-local/bin:/usr/local/bin:$PATH"
python3 scripts/configure.py >/dev/null
if [ -d build/venv/bin ]; then PATH="$repo/build/venv/bin:$PATH"; export PATH; fi
# darling-lol perf: optionally wrap with gamemoderun for automatic
# CPU governor, nice level, and scheduler optimizations.
if [ "${RCLOL_GAMEMODE:-auto}" != "0" ] && command -v gamemoderun >/dev/null 2>&1; then
  exec gamemoderun sh build/runtime/tools/run-riot-client.sh
fi
exec sh build/runtime/tools/run-riot-client.sh
