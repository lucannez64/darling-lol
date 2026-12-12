# Setup and portability

<a id="nixos-package"></a>

## Nix package

See [prerequisites](NIX.md#prerequisites) before starting, and the
[Nix setup guide](NIX.md) for local checkout usage, updates, scripts, and runtime
details.

Run the experimental rootless package on x86_64 Linux:

```sh
nix --extra-experimental-features 'nix-command flakes' run github:lucannez64/darling-lol
```

To install permanently, adding the launcher to your user profile:

```sh
nix profile add github:lucannez64/darling-lol#default
# Older Nix/Lix versions without `profile add`:
# nix profile install github:lucannez64/darling-lol#default
```

Then run `darling-lol` or use the desktop application menu. See
[permanent installation](NIX.md#install-permanently) for details.

First launch builds Darling and guides you through Riot client installation.
NixOS is not required; other Linux distributions with Nix installed are also
supported.

## Recommended identity and compatibility profile

Use a synthetic identity generated for your own prefix, rather than keeping
Darling's base identity or copying another user's serial and UUID. New prefixes
are provisioned during runtime installation. For an existing prefix, follow
[platform provisioning](PLATFORM_IDENTITY.md#recommended-configuration) to replace
shared defaults or create missing identifiers; keep an already custom identity
stable across updates.

`profile=compat` is the default and the recommended configuration. It also
enables the notarization fallback that MVG's own code-signing self-check needs
(issue #31). The runtime installer moves a profile installed while `host` was
the default to `compat` once; after that, `profile=host` in
`<prefix>/private/etc/darling-system.prop` is kept as your choice. The installed
file takes precedence over `tools/system.prop` and is preserved by updates. An
explicit `RCLOL_PLATFORM_PROFILE` environment variable overrides the file.

Provisioning and compat mode are separate steps: provisioning saves your prefix's
serial and UUID, while compat selects the CPU, GPU and memory presentation.
Apply these changes with the game and clients closed, then relaunch through
`scripts/run.sh` (or the packaged launcher). Neither step guarantees full
application support or acceptance by a third-party service; the runtime remains
experimental.

## Native setup notes

The patch manifest pins Darling to `60ba801decee7a00782f74f6be4c8ffb013f79ff` and records every changed submodule's revision. `scripts/prepare.py` checks each revision before applying patches and never resets an existing checkout to make a patch apply. Re-running it accepts an already-applied patch.

Git LFS must be available before fetching the upstream submodules. The pinned `darling-swift` submodule's `.lfsconfig` points at the retired `git-lfs.darlinghq.org`, which no longer accepts connections; `prepare.py` redirects that submodule's LFS requests to GitHub, which still serves the objects. Without that override a fresh `git submodule update` blocks with no output right after `src/external/sqlite` is checked out. The local development checkout had removed prebuilt Swift files from its working directory; that deletion is deliberately not exported. A fresh upstream checkout keeps its original Swift assets and licensing. Do not install Git LFS pointer text as a library.

`configure.py` renders `@PROJECT_ROOT@`, `@HOST_HOME@`, `@GUEST_HOME@`, `@GUEST_USER@`, `@DPREFIX@` and `@DARLING_SDK@` into ignored local copies. A build-directory symlink preserves the original scripts' relative build layout. The public source files remain machine-independent.

```sh
python3 scripts/configure.py --guest-user my-linux-user
# A custom SDK can be rendered for advanced setups:
python3 scripts/configure.py --sdk /usr/local/libexec/darling
```

The normal wrappers currently support the default `~/.darling` prefix and `/usr/local` base installation. The configurator exposes a custom prefix for developers, but several archived tools assume the default layout. Custom prefixes/install locations have not been tested end to end.

The build uses Unix Makefiles because the incremental runtime helpers read CMake `flags.make` and `link.txt`. Ninja is not a drop-in replacement for those helpers.

The supported build is x86-64 only (`TARGET_i386=OFF`). The patched OpenDirectory uses Objective-C ivars that the 32-bit fragile ABI cannot compile. Keep the empty `CMAKE_BUILD_TYPE` used by `scripts/build.sh`: selecting `Release` introduces `NDEBUG` while objc4 defines `OBJC_IS_DEBUG_BUILD=1`, causing a debug-macro mismatch. The base patch requests the macOS 10.15 Objective-C runtime code generation to avoid undefined `__NSArray0__struct` / `__NSDictionary0__struct` symbols with newer Clang. Indium handles both the LLVM 22 and LLVM 23 branch opcode names.

`scripts/build.sh` compiles the whole tree with `-O3 -march=native -mtune=generic`, so the binaries only run on CPUs with the build machine's instruction set. Keep `-mtune=generic`: clang 23 tuning for AMD Zen (`-mtune=native` or `-mtune=znver*`) miscompiles Darwin thread-local variables, which crashes launchd at boot (see [troubleshooting](TROUBLESHOOTING.md#launchd-crashes-at-boot-after-changing-compiler-flags)). Two kernel files keep `-O0` because they depend on the unoptimized stack layout: `bsdthread_register.c` and `sigexc.c`.

Linux 5.14 or newer is required for `MADV_POPULATE_WRITE`, used when Darwin's allocator reuses lazily reclaimable pages. The memory installer checks this requirement; do not bypass it.

The runtime installer requires native `pkg-config` entries for `x11`, `x11-xcb`, `xcb-shm` and `xext`, plus the base Darling SDK.

`scripts/build.sh` and `scripts/install-runtime.sh` start with `scripts/preflight.py`, which checks the host versions the build and the runtime need: Python, CMake, Git LFS, the kernel, LLVM and its command line tools, the Vulkan API level, and the X display. A required check that fails stops immediately with one actionable line; the display check only warns, because a build does not need one. Run it directly with `python3 scripts/preflight.py` (`--json` for a machine-readable report), and set `RCLOL_SKIP_PREFLIGHT=1` to bypass the gate for one run.

Run configuration, builds and the per-user runtime installation as your ordinary account. Use sudo only for the base CMake installation and the incremental server installer. Running the whole build or per-user install under sudo can create root-owned files and configure the wrong guest home. `scripts/install-runtime.sh` initializes the default user prefix and creates `~/.darling/private/tmp` with mode `1777`, so the installer can write guest temporary files. It then shuts down Darling before replacing the paired runtime: first exit the game and both clients manually.

The normal launcher starts neither an Electron inspector nor client API/UI helpers. It clears inherited `DYLD_INSERT_LIBRARIES`, retains Darling runtime library/framework overrides, supplies an absolute log directory to the launcher, and selects the League product. The log-directory/Chromium argument shim, empty-autofill hook and optional native VPX bridge are no longer injected or built by runtime installation. Existing copies on disk are inactive and may remain. Child-process log-directory rewriting and Chromium feature overrides previously supplied by the shim are removed; client startup without those workarounds needs manual validation. The first-time installer uses `--skip-to-install` and omits the installed client's `--app-root`, avoiding an immediate exit or inaccessible intro screen. The project ships no inspector hooks, client API helpers, input automation or client binary patches. Keep account data, logs and captures private.

## Application-menu diagnostics and recovery options

`scripts/create-desktop-entry.sh` creates a `Darling Launcher` application-menu
entry that runs `scripts/desktop-run.sh`, preserving the normal launcher behavior
and saving stdout/stderr in `build/desktop-launch.log` with mode 0600. Logs can
contain private session details; do not attach raw launcher logs to a public
issue. The helper also removes the `league-of-legends.*` entry and icons written
by older versions, but only when it can prove this project created them. The
entry keeps `StartupWMClass=RiotClientServices`: Darling derives `WM_CLASS` from
the basename of `argv[0]`, so that is the window class of the client the entry
starts, while `Riot Client` is only its bundle display name.
Region/locale remain the existing `RCLOL_REGION`/`RCLOL_LOCALE` options.

### Named windows in the GNOME overview (GNOME default)

GNOME names and icons a window from the desktop entry whose `StartupWMClass`
matches the window's `WM_CLASS`. Only the Riot Client startup window
(`RiotClientServices`) matches the launcher, so the League client
(`LeagueClientUx`), the game window (`LeagueofLegends`) and the main Riot Client
window (`Riot Client`) show up under their raw class names. Three hidden entries
(`NoDisplay=true`, `darling-league-client.desktop`,
`darling-league-game.desktop` and `darling-riot-client.desktop`) name the two
League windows `League of Legends` and the Riot Client window `Riot Client` and
give all three the launcher icon, or the custom icon passed with `--icon`; they
also add `LoL`, `League` and `Riot` as search keywords of the launcher.

Because only `gnome-shell` matches a window to an entry by `StartupWMClass`, the
installer and the shortcut helpers create these entries in a GNOME session
(`XDG_CURRENT_DESKTOP` contains `GNOME`) and skip them in every other session.
The choice can be made explicitly either way:

```sh
./scripts/install-native.sh                      # GNOME: entries; other sessions: none
./scripts/install-native.sh --no-window-entries  # never, not even on GNOME
scripts/create-desktop-entry.sh --window-entries # also outside GNOME
DARLING_LOL_WINDOW_ENTRIES=0 scripts/create-desktop-entry.sh   # same as --no-window-entries
```

`scripts/create-shortcuts.sh` still asks before creating them in an interactive
GNOME session, and takes the same two flags to skip the question.

`scripts/update.sh` rebuilds and reinstalls the runtime and never rewrites
shortcuts, so an installation made before these entries existed, or made from
another session, picks them up by running `scripts/create-shortcuts.sh` or
`scripts/create-desktop-entry.sh` once in the GNOME session.

These three files carry third-party product names, so they are only ever
generated locally, never shipped: the launcher entry itself stays neutral and
the repository commits no entry at all (see `docs/COMPLIANCE.md`; the Nix package
and its checks are unchanged). Running the helper again with
`--no-window-entries` removes the three entries it created, and so does running
it in a session that is not GNOME. The helper leaves conflicting files
in place and reports them on stderr when window entries are enabled. The helper never
extracts an icon from the game. Reopen the client after creating the entries:
the shell matches a window to its entry when the window is created.

`RCLOL_CDN_IPV4_ONLY` defaults to `1` in the Riot launcher and can be set to `0`
to disable the CDN-only resolver workaround. `RCLOL_RECOVER_HIDDEN_CLIENT=1`
opts in to Hyprland-only recovery of a default-prefix Riot session with no
visible window; it is off by default. See [troubleshooting](TROUBLESHOOTING.md#riot-exits-and-league-reports-that-it-lost-its-connection)
for the observed failures, recovery guards and NSURLSession limitations.

`RCLOL_RECOVER_STALE_CLIENT=1` opts in to partial runtime recovery before
launch. If `darlingserver` is alive, no game is running, no managed client
window is visible and stale Riot/League/CEF processes at least 60 seconds old
remain, the launcher stops only that client tree and reuses the runtime. It
recognizes `LeagueClientUx`, `Riot Client` and `RiotClientServices` windows and
preserves `darlingserver`, launchd/mldr, sockets and `.init.pid`; if X11/Xwayland
properties cannot be inspected it does nothing. See
[troubleshooting](TROUBLESHOOTING.md#client-remains-running-without-a-window).

`RCLOL_CLEAN_STALE_HELPERS=1` runs a preflight before the match helper starts.
It removes `close-league-client-in-game.py` and
`hide-league-client-in-game.py` processes of this prefix whose parent is
`init`/`systemd`, which means the launcher that started them has exited. A
helper of a live launcher, another prefix, the game, Riot/League/CEF and
`darlingserver` are preserved. It fails closed when a command line,
environment, stat entry or parent cannot be read. See
[troubleshooting](TROUBLESHOOTING.md#multiple-client-in-game-helpers).

`RCLOL_CLIENT_IN_GAME_TRICKS=1` opts in to automatic client handling during a
match. It reads `lol-user-experience` from the installed client's
`LCULocalPreferences.yaml`: it closes the client UI when
`closeLeagueClientDuringGame: true` (even when `potatoModeEnabled` is false, so
the pre-match UX process does not hold CEF's `LOCK` when Riot launches a fresh
UX process after the match), and hides the managed `LeagueClientUx`/`Riot Client`
X11 windows when `closeLeagueClientDuringGame: false` and
`potatoModeEnabled: true`. Missing or invalid preference values, disabled client
optimizations with close disabled, and unreadable files select no action. The
low-level `RCLOL_CLOSE_CLIENT_IN_GAME=1` and
`RCLOL_HIDE_CLIENT_IN_GAME=1` switches remain available when the automatic
switch is not set. The feature is off by default, requires X11/Xwayland, and
does not patch client binaries, CEF or the game. With `RCLOL_WAYLAND` unset, `0` or
`game` the clients still run on Xwayland, so these helpers still apply. With
`RCLOL_WAYLAND=1` the client windows are native Wayland windows that the X11 helpers
cannot see (see the native Wayland section below). The hide helper exits after ten
minutes without a client or match once it has seen one. See
[the troubleshooting measurement](TROUBLESHOOTING.md#automatic-client-handling-during-a-match)
for the measured CPU effect and limitations.

### Experimental native Wayland windows (`RCLOL_WAYLAND`)

`RCLOL_WAYLAND` opts in to a native Wayland path. It has three settings:

| Setting | Windows on native Wayland |
|---|---|
| `0` (default, or unset) | none; everything stays on X11/Xwayland |
| `game` | the League game window only (recommended Wayland mode for daily play); clients stay on Xwayland |
| `1` | the League game window, the League client window and the Riot Client window |

```sh
RCLOL_WAYLAND=game ./scripts/run.sh   # game window only (clients keep GPU-direct Xwayland)
RCLOL_WAYLAND=1 ./scripts/run.sh      # game, League client and Riot Client
```

The game process loads `libDarlingWayland.dylib` from the guest home, next to
`libDarlingXShm.dylib`, and talks to the host compositor (`libdarling-wayland.so`).
It supports xdg-activation focus, fullscreen direct-scanout opaque regions,
native pointer lock, confinement and relative motion, `wp_pointer_warp_v1`,
and native Wayland EGL presentation.

This path is experimental and off (`0`) by default. On GNOME/Mutter with a
discrete NVIDIA GPU (`RCLOL_WAYLAND=game` keeps clients on Xwayland), post-game
reloading and gameplay were exercised; KDE Plasma, Hyprland, Sway, AMD/Intel
Mesa, hybrid NVIDIA (PRIME) laptops, and Nix builds remain untested. GNOME has
no tearing-control protocol (`wp_tearing_control_manager_v1`), so disabling
VSync behaves differently than on unthrottled X11/Xwayland. Windowed (titled)
game windows and the 512x216 splash may stay on X11.

Requirements: a Wayland session whose compositor socket is at an absolute
`$WAYLAND_DISPLAY` or at `$WAYLAND_DISPLAY` under `$XDG_RUNTIME_DIR`. The runtime
build needs the host packages `wayland-devel` (or `libwayland-dev`),
`wayland-protocols`, `libxkbcommon` and `wayland-scanner` (and Wayland EGL headers).
When they are missing, the runtime build skips the library and says so, and the
game stays on X11.

#### Game-only vs full client Wayland (`game` vs `1`)

- **`RCLOL_WAYLAND=game`:** Recommended for everyday play when testing Wayland.
  Only the game window connects directly to Wayland; the Riot Client and League
  client remain on Xwayland so they keep `RCLOL_GPU_DIRECT_PRESENT=1` (no CPU
  readback for client frames) and X11 helpers such as
  `RCLOL_HIDE_RIOT_CLIENT_IN_GAME` and `RCLOL_HIDE_LEAGUE_SPLASH`.
- **`RCLOL_WAYLAND=1`:** Moves the League client and Riot Client windows to
  native Wayland too (`xdg_toplevel` and relative `xdg_popup` menus/tooltips,
  compositor-driven window dragging, `wayland-handoff` activation tokens, and
  `XDG_TOPLEVEL_STATE_SUSPENDED` occlusion notification / remote-frame upload
  pausing while covered on `xdg_wm_base` v6+ compositors). Because Chromium's
  GPU process stays on X11 EGL, client frames use CPU readback plus `wl_shm`
  instead of GPU-direct presentation, and X11 window helpers (`RCLOL_HIDE_CLIENT_IN_GAME`,
  `RCLOL_HIDE_RIOT_CLIENT_IN_GAME`, `RCLOL_HIDE_LEAGUE_SPLASH`) do not see
  Wayland windows. (`RCLOL_CLOSE_CLIENT_IN_GAME` works from the process list and
  still applies.) GNOME still decides focus: a client cannot steal focus without
  recent user input. If clients misbehave, switch to `RCLOL_WAYLAND=game` or `0`.

#### What the launcher prints

When the socket is found, the launcher prints one `wayland:` line. For `1` it is
`wayland: experimental native Wayland for the game and client windows (socket <path>)`;
for `game` it is `wayland: experimental native Wayland for the game window (socket <path>)`.
Otherwise it prints one line saying the game stays on X11 and passes nothing to the
guest. Any other value prints a warning and is treated as `0`. To turn it off, unset
`RCLOL_WAYLAND` (or set it to `0`) and start again.

When reporting a result, include the `wayland:` line, the session type, the
desktop and compositor, the GPU and driver, and the output of
`darling-lol --doctor` (its "Experimental Wayland game window" line). See
[troubleshooting](TROUBLESHOOTING.md#experimental-native-wayland-windows-rclol_wayland)
for what to check and how to compare with X11.

Discord Rich Presence: before each launch the launcher links `discord-ipc-0`…`9`
into the prefix at the guest's `$XDG_RUNTIME_DIR` (or `/private/tmp` when it is
unset), pointing at the host sockets through `/Volumes/SystemRoot`. Native,
Flatpak (`app/com.discordapp.Discord`), Vesktop Flatpak and Snap Discord are
found when running at launch; otherwise native is assumed. Discord must be
running on the host. `RCLOL_DISCORD_RPC=0` skips the links and removes ones
left by an earlier launch.

With the links enabled the launcher also creates
`~/Library/Application Support/discord/games` in the guest home, as a Discord
install leaves it on macOS. The client's Discord SDK writes each product's
launch command there (`<application id>.json`) and does not create the folder,
so without it every registration failed with "Discord failed to register launch
command".

The launcher always creates `~/Library/LaunchAgents` in the guest home, owned
by the user with mode 755, as on macOS. Riot Client's CheckInstalls agent writes
`com.riot.riotclient.checkinstalls.plist` there without creating the folder;
without it the plist cannot be written and `launchctl` cannot load the job.

The guest runs in its own PID namespace, so the process ID a client sends with
its activity is unknown to the host Discord, which then shows no status. While
Discord is running at launch, the slots it serves are linked to a small host
relay (`tools/discord-ipc-relay.py`, sockets in
`$XDG_RUNTIME_DIR/darling-lol-discord-<uid>/<session>`, one per session) that forwards every frame
unchanged except the `pid` argument of `SET_ACTIVITY`, replaced with the
client's host PID. It logs nothing and exits with the session.
`RCLOL_DISCORD_PID_RELAY=0` links straight to the Discord sockets instead.

The Riot Client connects to Discord but never sends an activity: its
server-side configuration keeps the Discord integration off (its log says
"Activity Gateway Discord is disabled"), and Linux Discord cannot detect the
game by process name, since every Darling process runs under the loader. So
while the League game runs, the relay sets the activity Discord's game
detection would show, "Playing League of Legends" with the elapsed time,
through its own connection with Discord's League of Legends application. It
sends only the game's start time, reads nothing from the client and clears the
activity when the game exits; if the client ever sends an activity of its own,
the relay steps aside. `RCLOL_DISCORD_GAME_ACTIVITY=0` turns this off.

`RCLOL_FILTER_HOST_ENV=1` opts in to removing host desktop-session variables before
the guest starts: `WAYLAND_DISPLAY`, `XDG_SESSION_*`, `XDG_CURRENT_DESKTOP`,
GNOME/KDE/GDM, systemd, SSH agent, terminal, toolkit (`QT_*`, `GTK_*`, `GDK_*`),
Flatpak/Snap/AppImage and exported shell functions, and `SHELL` becomes `/bin/zsh`.
It is off by default. Variables that Darling or the host graphics and audio libraries read
are always kept: `DISPLAY`, `XAUTHORITY`, `XDG_RUNTIME_DIR` and the XDG base directories,
D-Bus, PulseAudio/PipeWire/ALSA, `DRI_PRIME`, `MESA_*`, `__GL_*`, `__NV_*`, `VK_*`,
`LD_PRELOAD` and `LD_LIBRARY_PATH`. List names to keep anyway in `RCLOL_KEEP_HOST_ENV`,
for example `RCLOL_KEEP_HOST_ENV=WAYLAND_DISPLAY`. The launcher always closes inherited
file descriptors above stderr before the guest starts.

## Updating an existing runtime

`./scripts/update.sh` updates everything after `git pull`: `build.sh`, then the base install, then `install-runtime.sh` (which syncs canonical prefix overlays and signs the prefix Mach-Os), then base SDK signing and legacy shared-identity replacement. A Toolbox install re-enters its container for these steps and stops it again when the update ends, unless the container was already running for a shell you opened. By default, background steps show progress and write to a per-run log in `~/.cache` (or `$XDG_CACHE_HOME`). The updater prints the log path, and the privileged install keeps the terminal for `sudo` authentication. Stream all steps with `./scripts/update.sh --verbose`. When a pull changes a patch, `prepare.py` finds the earlier version applied in that component (its copy in `build/applied-patches`, or a version from this repository's history), reverts it, and applies the new one. It never resets a repository; if neither version matches, it stops and names the repository with other edits. If you use an additional or custom `DPREFIX`, run `DPREFIX=/path/to/prefix sh scripts/install-runtime.sh` to sync and sign that prefix as well. The steps below update single components instead.

Repeated updates skip work that did not change. The overlay builders run by `install-riot-gpu-runtime.sh` compile through `tools/clang-cache.py`, which skips a compile whose command, compiler, CPU (for `-march=native`) and recorded source and header contents are all unchanged; set `RCLOL_CLANG_CACHE=0` to compile everything. `install-riot-gpu-runtime.sh` also sets `RCLOL_SKIP_PROBES=1` by default so the builders skip standalone regression probe binaries (set `RCLOL_SKIP_PROBES=0` to build them), while `tools/build-riot-libs-runtime.sh` passes `RCLOL_REUSE_CMAKE_CXX=1` so `build-riot-cxx-runtime.py` reuses the `-O3 -march=native -mtune=generic` `libc++.1.dylib`/`libc++abi.dylib` already compiled by `cmake --build` (`RCLOL_REUSE_CMAKE_CXX=0` forces recompiling), and `tools/build-riot-electron43-frameworks.py` builds the five stub frameworks concurrently. The independent builders run concurrently through `tools/run-parallel.sh`, which defaults to the CPU count and accepts `RCLOL_PARALLEL_JOBS` as a cap; the Metal builder still waits for the libindium it links. `scripts/prepare.py` likewise checks and re-applies the component patches in parallel, bounded by `--jobs` (at most 8). `cmake --install` puts unsigned binaries back over the signed SDK, so `tools/sign-darling-runtime.sh` keeps a signed copy of each binary under its unsigned content hash (in `/var/cache/darling-lol/signed` for the SDK, `~/.cache/darling-lol/signed` for the per-user overlays) and restores it instead of signing the same binary again; `--no-cache` and `--force` always sign. The cache is pruned to the binaries each tree still has and is used only when nobody else can write it.

`install-runtime.sh` also skips the whole overlay rebuild when nothing it consumes changed. `tools/runtime-overlay-stamp.py` records (after signing) a digest of the pinned and patched checkout (including the files the patches add), the overlay builder/validation/sync sources under `tools/` (excluding unrelated launchers, diagnostics and standalone check scripts), the configured `flags.make`/`link.txt` files, the CMake artifacts the batch installs, the clang/LLVM versions, the optional Wayland headers, `build/config.json` and every installed overlay file (both per-user and canonical prefix copies); the next update recomputes it and rebuilds only when a section differs. Anything unreadable or missing counts as a change, never as a skip. When the overlay stamp is already current, `install-runtime.sh` also skips `validate-riot-runtime.py` and `sync-canonical-runtime-overlays.py` unless `RCLOL_FORCE_VALIDATE=1` is set (and `check-darwin-tlv-calls.py` runs across binaries in parallel, configurable via `RCLOL_TLV_JOBS`). Signing runs in parallel across Mach-Os (`RCLOL_SIGN_JOBS`, default up to 16) and is skipped when `tools/runtime-sign-stamp.py` finds the overlay roots, and the SDK and trust store of a writable-SDK pass, unchanged since the last successful pass; `RCLOL_FORCE_SIGN=1` signs again. `RCLOL_FORCE_OVERLAY_REBUILD=1` forces the batch. The Electron 43 stubs additionally record their installed digests after signing (`build-riot-electron43-frameworks.py --record-installed`), so a repeated install keeps the signed copy instead of replacing and re-signing an unchanged stub.

The rest of the update uses the same rule. `scripts/build.sh` configures Darling with `RCLOL_DARLING_COMPONENTS` (default `cli,gui_frameworks,gui_stubs`, omitting `python`, `ruby` and `perl`), `RCLOL_SKIP_LEGACY_LIBRESSL=ON`, `RCLOL_SKIP_OPENJDK=ON` and `RCLOL_FAST_STUBS=ON` (compiling pure stub frameworks at `-O0` while keeping real frameworks such as `Accelerate`/`vDSP` at `-O3`); `scripts/prepare.py` skips the matching optional submodules unless those overrides are turned off or `RCLOL_FETCH_ALL_SUBMODULES=1` is set. `scripts/build.sh` runs `cmake -S -B` only when `tools/build-configure-stamp.py` finds that the prepared checkout, the script's own flags, those build-option overrides or `CMakeCache.txt` changed; make still re-runs CMake by itself when a `CMakeLists.txt` changes, and the stamp covers the files a patch adds that a `file(GLOB)` would pick up. `scripts/build.sh` also skips `cmake --build` when `tools/darling-build-stamp.py` confirms that the prepared tree, build script, `CMakeCache.txt`, compiler versions, built outputs (not the `install_manifest*.txt` files `cmake --install` rewrites) and the host libraries and headers named by the make dependency files (such as `/usr/lib/libxml2.so` for darlingserver and mldr) are unchanged since the last completed build (`RCLOL_FORCE_REBUILD=1` forces a build). `update.sh` runs `cmake --install` only when `tools/darling-install-stamp.py` finds that the prepared checkout (the files `install(FILES)` reads), the build outputs, `install_manifest.txt` or the presence of every installed path changed, so an update that changed nothing skips the 33 000-file copy and its sudo prompt. Within a single `update.sh` run, `RCLOL_CHECKOUT_DIGEST_CACHE` shares the checkout digest across the configure, build, install and overlay stamps (and is cleared right after `prepare.py`), while redundant `preflight.py`, `configure.py`, `stop-darling-runtime.py` and CMake subtarget rebuilds are skipped. `scripts/install-native.sh` also shares `RCLOL_CHECKOUT_DIGEST_CACHE`, skips the duplicate `preflight.py`, `configure.py`, CMake subtarget and `darlingserver` passes, prepares the Python environment and signing tools (`dc-codesign`/`rcodesign`) concurrently, and records the install and SDK signing stamps so the first `update.sh` starts warm. The SDK signing pass is skipped the same way: `tools/sdk-sign-stamp.py` records the stat state of `/usr/local/libexec/darling` and the signer after a successful pass, and an SDK nobody touched costs neither the password nor the walk over every binary (signing rewrites each Mach-O, so an install cannot reproduce the recorded timestamps). `scripts/prepare.py` fetches every historical version of a component patch with one `git cat-file --batch` process per component instead of one `git show` per version, which removed about a third of its CPU cost. All stamps are recorded only after the step they cover succeeds, and `RCLOL_FORCE_RECONFIGURE=1` forces the configure step.

These commands assume the pinned, patched source tree and its configured Makefiles already exist. From the repository root, build the two components with one worker to reduce resource contention:

```sh
cmake --build build/darling-src/build --target darlingserver system_kernel --parallel 1
python3 build/runtime/tools/build-riot-kqueue-runtime.py
sudo python3 tools/install-riot-darling-server.py
python3 tools/install-riot-memory-runtime.py
```

These two Python installers derive paths from the checkout/configuration and may be run directly from `tools/`; tokenized framework builders still require their rendered copies. The server installer defaults to `/usr/local/bin/darlingserver`, saves a checksum-named backup under `build/backups/darlingserver`, and preserves active server mappings. The CMake tree is configured without an optimization level, so `build-riot-kqueue-runtime.py` relinks `build/riot-libsystem_kernel.dylib` with the per-call paths rebuilt at `-O2`; the memory installer installs that relink by default into the guest `RuntimeLibraries` and the per-prefix bootstrap copy, and never overwrites it with a different library. It leaves the system SDK alone. Each replacement is staged and verified before installation; the memory installer prepares every destination before replacing any. Replacement is atomic per file, not a transaction across all files.

Memory backups default to **`build/memory-runtime-backups`**, separate from the potentially root-owned directory created by the sudo server installer. If a custom backup directory is unwritable, choose another with `--backup-dir /path/to/writable/backups`. See [permission troubleshooting](TROUBLESHOOTING.md#memory-installer-permission-denied). Neither installer stops or starts any process.

### Real CPU topology and the Foundation overlay

The kernel relink also reports the host's real CPU counts for `hw.*`/`machdep.cpu.*` (previously a fixed 8 logical / 8 physical MacBookPro16,1 configuration, which made the game create 7 worker threads on a 12-thread host). The memory installer above installs that library; no extra step is needed for the sysctl side. The rebuild also produces the commpage fix (`kNumCPUs`, physical/logical counts) as `build/riot-mldr`, whose SDK copy is root-owned:

```sh
sudo install -m755 build/riot-mldr /usr/local/libexec/darling/usr/libexec/darling/mldr
```

The optimized Foundation overlay is built and installed per user:

```sh
python3 build/runtime/tools/build-riot-foundation-runtime.py
python3 tools/install-riot-foundation-runtime.py
```

The installer seeds `~/.darling/Users/<user>/RuntimeFrameworks/Foundation.framework` from the SDK (the same overlay mechanism CoreFoundation/AppKit use), replaces `Versions/C/Foundation` atomically after staging a checksum-named backup in `build/foundation-runtime-backups`, and prints JSON; `--binary`/`--backup-dir` override the defaults. Do not run it while a client is mid-update; a restart is required for activation. To A/B the old fixed CPU counts without reinstalling, run `touch /tmp/rclol-fixed-cpu-count` before starting a guest process and `rm /tmp/rclol-fixed-cpu-count` to go back to the real topology (the flag is read once per process). **The in-game FPS effect of both changes is unmeasured.** The topology change can add worker threads to the clients as well; if clients become busier during matches, use the opt-out flag for a controlled comparison. Rollbacks: `build/memory-runtime-backups` and `build/foundation-runtime-backups` hold the previous libraries; the pre-change kernel artifact is `build/perf-research/impl-cpu/riot-libsystem_kernel.dylib.before`.

### Optimized libc, libm, libc++ and string-primitive overlays

Four more libraries have optimized overlays. They are built from the configured tree without a full CMake rebuild:

```sh
sh build/runtime/tools/build-riot-libs-runtime.sh
python3 build/runtime/tools/install-riot-libs-runtime.py
```

The builders recompile libsystem_c (618 of its 641 objects), libc++ and libc++abi (38 and 18) and the libsystem_platform string primitives at `-O3 -march=native -mtune=generic`, each object with its own configured defines, includes and per-file options, and relink with the configured link line. `-fno-strict-aliasing` is added for this old BSD C and no `-DNDEBUG`, `-ffast-math` or LTO is. Files whose correctness depends on frame layout, on running in a forked child, or on the floating-point environment keep their configured flags: the fork paths and the stack guard handler in libc and the frame-pointer backtrace walker. libsystem_m is not rebuilt: its sources are built at `-O0` upstream, and an `-O2` rebuild made the Riot client UI render a black window. The libkqueue objects libsystem_c also links belong to the kernel library's target and are left alone. Each builder stops while a League game process is running, because compiling would skew the FPS the user measures. `scripts/install-runtime.sh` builds and installs these overlays, then runs `tools/check-darwin-tlv-calls.py` on everything in `RuntimeLibraries` and `RuntimeFrameworks` and fails if any binary has the thread-local miscompile.

The installer writes the four files into `~/.darling/Users/<user>/RuntimeLibraries`, the directory the launcher puts in `DYLD_LIBRARY_PATH`; dyld searches those directories by leaf name before the install path, which is why an overlay there replaces the prefix and SDK copies of `libsystem_c.dylib`, `libc++.1.dylib`, `libc++abi.dylib` and `libsystem_platform.dylib` without touching either. Every replaced file is backed up first (`build/libs-runtime-backups`), the staged file is verified against the built artifact, and the rename is atomic. The installer never stops a process, so a running guest keeps the library it already loaded; exit the game and both clients and restart the namespace for activation. One command restores the previous state:

```sh
python3 build/runtime/tools/install-riot-libs-runtime.py --rollback
```

`--rollback` restores every file this installer replaced and removes the ones it created, so the SDK copy is used again. The policy and the rollback are checked offline by `python3 tools/riot-libs-installer-offline-check.py`, and each artifact is compared with the library it replaces by `python3 tools/riot_overlay_verify.py <artifact> <effective>` (same install name, versions, dependencies, re-exports, segment protections and exported symbols, no new undefined symbol). **The in-game FPS effect of these overlays is unmeasured.** The per-call effect of the string primitives is measured on the host (`build/riot-platform-memory-bench`); see [testing](TESTING.md#optimized-library-overlays-and-string-primitives).

### Metal and Indium overlays

The Metal wrapper and Indium share a private blit interface, so install them as a pair:

```sh
python3 build/runtime/tools/build-riot-indium-runtime.py
python3 build/runtime/tools/build-riot-metal-runtime.py
sh build/runtime/tools/install-riot-metal-pair.sh
```

The installer copies `build/riot-Metal` and `build/riot-libindium.dylib` into the guest `RuntimeFrameworks/Metal.framework` and `RuntimeLibraries`. It backs up the pair it replaces in `build/metal-pair-backups`; a repeated install keeps the older backup. `sh build/runtime/tools/install-riot-metal-pair.sh --rollback` restores that backup. `tools/install-riot-gpu-runtime.sh` still builds and installs the whole GPU set, including these two. Activation needs the namespace restart below.

The hand-off experiments (`metal-present-dispatch-wait`, `metal-deferred-blit` and `metal-worker-lease`) are **off by default**; two matches with them enabled had lower FPS. The table also lists diagnostics and tuning controls with their own defaults. Lazy event-loop wake-ups are **on by default** and `metal-no-lazy-wakeup` disables them. Texture timeline semaphores are **off by default on NVIDIA** and on elsewhere; `metal-texture-timelines` and `metal-no-texture-timelines` override that. Files are read once per game process at startup unless an entry specifies a different refresh interval.

| Guest file | Effect when present |
|---|---|
| `/tmp/metal-present-dispatch-wait` | a presenting commit waits only for its own present dispatch on the submit thread, instead of the whole submit queue |
| `/tmp/metal-deferred-blit` | blit encoders are recorded on the game thread and replayed on the submit thread (only while deferred render encoding is on) |
| `/tmp/metal-worker-lease` | the Vulkan command buffer is set up by the first thread that records into it (the submit thread) instead of when `MTLCommandBuffer` is created |
| `/tmp/metal-skip-cpu-devices` | software Vulkan devices (lavapipe) are skipped while a hardware device exists |
| `/tmp/metal-gpu` | diagnostic: selects the Vulkan device used for Metal by index or case-insensitive name substring instead of the loader's first device. The OpenGL context that presents does not follow it; see [hybrid laptops](TROUBLESHOOTING.md#hybrid-graphics-laptops-amdintel-igpu--nvidia). `METAL_INDIUM_GPU` is the environment equivalent; the file wins |
| `/tmp/metal-all-devices` | a `VkDevice` is created for every supported Vulkan device, as before 2026-10-16. Without it only the selected device gets one; on a machine with lavapipe installed this also drops lavapipe's idle rasterizer threads |
| `/tmp/metal-no-drawable-vram` | drawables of a layer with `framebufferOnly` off (League sets it off) go back to host-visible system RAM, as before 2026-10-16. Without the file they are allocated in GPU memory like `framebufferOnly` drawables; nothing maps drawable memory from the CPU. On the RX 6600 this gave about 20 FPS more in a practice-tool fight and the same FPS when idle, not yet measured in an ARAM. `/tmp/metal-device.log` (with `DARLING_METAL_DEVICE_LOG=1`) shows `drawable-vram=on` and `storage=vram` |
| `/tmp/metal-no-lazy-wakeup` | every completion registration signals the event loop's wake-up semaphore from the CPU again, as before 2026-10-18. The handshake is per device. Without the file a registration signals only while the poller has announced a blocking wait (a spinning poller re-reads the registrations on its next pass, and its spin ends when one arrives). On the NVIDIA proprietary driver each `vkSignalSemaphore` is an RM control ioctl that waits on a driver-wide lock, about 0.3 ms each and ~25 per League frame, and it was the largest kernel cost of the submit worker. Re-read every 256 registrations; the wait log counts `wakeupSignalled` and `wakeupSkipped` |
| `/tmp/metal-texture-timelines` | every texture, texture view and drawable owns a timeline semaphore again, and each command buffer waits on and signals the semaphore of every texture it reads or writes, as on NVIDIA before 2026-11-24. Other vendors still do this by default. On NVIDIA the default is no texture timelines: command buffers already reach the one graphics queue in submission order, so each submission starts with the batch barrier, whose first synchronization scope is everything submitted before it. The NVIDIA kernel module walks a list of semaphore listeners on each non-stall interrupt, inside the interrupt handler, and the cost of an interrupt grew with the number of textures loaded. Wins over `metal-no-texture-timelines` |
| `/tmp/metal-no-texture-timelines` | no texture timelines on any vendor, which is the NVIDIA default. Not measured on AMD or Intel |
| `/tmp/metal-submit-batch-us` | the submit batch window in microseconds (500–100000, default 500); re-read every 256 checks, so it can be changed during a match. A presenting commit and every CPU wait still flush the batch at once. On the NVIDIA proprietary driver every `vkQueueSubmit2` is an RM control ioctl that waits on a driver-wide lock (about 0.4 ms each in a League match); with the default window a frame took about 8.5 submits, with `5000` about 2.5 (RTX 4090: 89 → 113 FPS, same match) |
| `/tmp/metal-submit-batch-max` | command buffers per batch (1–256, default 16), re-read like the window; `64` lets one batch hold a whole frame |
| `/tmp/metal-debug-waits` | diagnostic: counts how often and how long threads block at the hand-off waits and in `nextDrawable`, every 5 s in `/tmp/metal-trace.log`; the first check writes a `waits enabled` line |

Create these files from inside the guest, for example `darling shell touch /tmp/metal-debug-waits`, after Darling has started and before the game starts. Darling empties the guest `/tmp` when it starts, so a file created while Darling is shut down is gone by the time the game looks for it (seen on 2026-11-16: the flags created before `sh scripts/run.sh` produced no diagnostics, and the directory was empty after the next start). The guest `/tmp` is `~/.darling/private/tmp` seen through Darling's overlay mount. A file created on the host in that directory while Darling runs may stay invisible to guest processes that already looked for it; created after the Riot Client had started and before the game, host-side flag files did take effect in the same test. The same applies to removing a file. The older `/tmp/metal-no-present-dispatch-wait`, `/tmp/metal-no-deferred-blit` and `/tmp/metal-no-skip-cpu-devices` files are ignored.

### Game-process switches

The kernel library decides these once when a process starts, and only for the League game process (`.../LeagueofLegends.app/Contents/MacOS/LeagueofLegends`). The Riot and League clients keep the server path. Each switch is a host file, so it takes effect at the next game start without reinstalling:

| Path | Default in the game | Host file |
|---|---|---|
| Local pthread mutexes (first-fit) | on | `/tmp/rclol-no-local-mutex` turns it off |
| Local condition variables | on | `/tmp/rclol-no-local-condvars` turns it off |
| Local Mach semaphores | on | `/tmp/rclol-no-local-semaphores` turns it off |
| Core isolation of the main thread | off | `/tmp/rclol-core-isolation` turns it on (it lowered FPS) |
| Region-query pacing (50 µs) | on | `/tmp/rclol-region-pace-us` overrides the interval |
| Main-thread RPC reply polling | off | `/tmp/rclol-rpc-spin-us` (µs, at most 500) turns it on |

The former opt-in files `/tmp/rclol-local-mutex`, `/tmp/rclol-local-condvars` and `/tmp/rclol-local-semaphores` are ignored. Each game start appends its decisions to `/tmp/rclol-game-decisions.log`, for example `local_semaphores=1` and `core_isolation=0 errno=-1`. `-all` variants (`/tmp/rclol-local-mutex-all` and the like) enable a local path in every process; they exist for probe tests and are not for normal play.

An on-disk update is not activation. Existing processes keep their old executable/library mappings, and Darling's active overlay can expose an old library even to a new guest process. After manually exiting the game and both Riot/League clients, restart the entire namespace:

```sh
darling shutdown
sh scripts/run.sh
```

`darling shutdown` terminates the guest namespace; never run it during a match or while applications have work to save. Reopening only the client is insufficient. `scripts/run.sh` renders the current launcher templates for the next launch. No FPS/RAM improvement has yet been established for these incremental changes; see [status](STATUS.md) and [standalone checks](TESTING.md).

For GL resolvers, multi-window presentation and the LaunchServices crash fix, use the full paired installation from the README after exiting clients. It rebuilds the native GL wrapper and installs both GL library copies, as well as the LaunchServices absolute subframework path used by Electron. Copying only the OpenGL framework or only the flat LaunchServices override leaves an old library reachable.

Build/install steps need substantial time and storage. All 29 component patches were checked against their pinned base indexes. The runtime has been exercised on the new RX 6600 PC and an entirely fresh checkout/build/install was validated on Omarchy (Arch), Ryzen 7 1700X / RX 580 on 2026-12-10; patch applicability alone does not establish distro/driver support. Use `JOBS=2 ./scripts/build.sh` if the default `nproc` parallelism exceeds your available RAM. See [troubleshooting](TROUBLESHOOTING.md) before changing compiler flags or prefix ownership.

## Committing from a new PC

Building does not require a Git author identity, but committing does. If Git reports `Author identity unknown`, configure your own name and email in this repository (use your GitHub noreply address if desired):

```sh
git config user.name "Your Name"
git config user.email "your-commit-email"
```

Omitting `--global` keeps these settings local to this checkout. Commit source patches, tools and docs; keep `build/`, binaries, backups, captures and account data ignored.
