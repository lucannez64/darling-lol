# Troubleshooting

## Before reporting a problem

Run the host checks first; they start nothing and work while a client is open:

```sh
darling-lol --doctor
```

It reports the GPU/driver, Vulkan, display session, memory, disk, overlay layer
and prefix state, and ends with the checks that need attention. If you open an
issue, attach the machine-readable report and a crash bundle instead of a
hand-copied log:

```sh
darling-lol --doctor --report doctor.json
darling-lol --report                # ~/.cache/darling-lol/reports/*.tar.gz
darling-lol --perf                  # frame pacing from the game's own logs
```

The crash bundle contains the doctor checks, the runtime/client/zombie process
table, the runtime and launcher log tails, graphics kernel messages, display
state and recent core dumps. It also includes the tails of the newest Riot
Client, LeagueClient/LeagueClientUx and game (`r3dlog`) logs, and the Metal,
signal, input-trace and game-switch logs from `/tmp` when they exist;
`report.json` lists the client logs it looked for and did not find. Pass
`--no-client-logs` to leave all of those out. It does not collect environment
variables, masks credential-shaped command-line values, masks session tokens,
account ids, game names and e-mail addresses in the client logs (even with
`--no-redact`), and replaces your home directory, user name and host name
unless you pass `--no-redact`. Other log text is copied verbatim, so skim the
bundle before sharing it.

The doctor also warns about diagnostic switches left on (for example
`/tmp/rclol-input-trace`, `/tmp/metal-debug-waits` or `RCLOL_*_TRACE`
variables), non-default tuning files, `kernel.perf_event_paranoid > 2`, a
sandbox that refuses `perf_event_open`, a prefix without its own platform
identity, an unsigned runtime, and hybrid graphics started without
complete PRIME offload variables. See
[compatibility](COMPATIBILITY.md) for what the performance numbers mean and
for verified machines.

## Update still reports a duplicate NSWindow member

An update after the Electron 43 patches can fail compiling `SecSharedCredential.m`
with `duplicate member '_collectionBehavior'` in `AppKit/NSWindow.h`. The source
fix removed an obsolete declaration, but older updater versions could mistake
that older header for an already updated one.

Pull the updater fix, then rerun your normal update command. Preparation checks
recorded patches and repository history, replaces a compatible older patch, and
preserves unrelated edits. It also recovers when an earlier update already
recorded the new patch without removing the old declaration. You do not need to
delete the build tree or the Darling prefix. If preparation reports conflicting
local edits, inspect the named checkout before changing them.

## NixOS launcher fails before Riot opens

A message saying Darling must be setuid root is not fixed by running `sudo`
inside `buildFHSEnv`: bubblewrap enables `no_new_privs`, so setuid elevation is
ignored there. Use the package's rootless launcher with subordinate UID/GID
mapping enabled. Never make a mutable workspace executable host-setuid-root.

If a newly installed client aborts with `Cannot load libavformat.so.62 (ELF)`,
check the FHS runtime dependencies. The generated Darling wrappers use FFmpeg 8
SONAMEs, so an unversioned nixpkgs `ffmpeg` dependency can break them when its
major changes. The package pins `ffmpeg_8`; do not create fake ABI symlinks.

Older packages used `cp -n` and never refreshed already-copied tools. The current
launcher replaces packaged source files while retaining compiled/runtime data.
An incomplete prefix can be backed up by renaming it with Darling stopped;
never delete a populated Riot/game prefix just to repair the launcher.


Use the [setup instructions](SETUP.md) from the repository root as your ordinary user. Exit the game and both clients manually before a full installation or Darling restart. Incremental server/memory installers can replace files without interrupting processes, but their changes need a later full restart to activate.

## Setup stops at preflight

`scripts/build.sh` and `scripts/install-runtime.sh` now run `scripts/preflight.py` before the source fetch, the build and the per-user install. Host versions that cannot build or run the result fail in seconds with one actionable line instead of after the long steps ([#137](https://github.com/lucannez64/darling-lol/issues/137), [#138](https://github.com/lucannez64/darling-lol/issues/138), [#143](https://github.com/lucannez64/darling-lol/issues/143)):

- **python** 3.10 or newer. The per-user installers hash files with a streaming helper instead of `hashlib.file_digest`, which only exists from Python 3.11, so the Ubuntu 22.04 default no longer fails at the end of the install.
- **cmake** 3.20 or newer. The bundled indium CMakeLists requires it.
- **git-lfs** 2.13 or newer. The pinned submodules ship libraries as LFS objects.
- **lfs-pointer**: when `build/darling-src` is already prepared, small `.dylib`, `.a`, `.so` and `.o` files are checked for Git LFS pointer text. A pointer file links but crashes the guest, so this is a required check rather than a warning. It passes before the first fetch, when there is nothing to inspect yet.
- **kernel** 5.14 or newer for `MADV_POPULATE_WRITE`.
- **llvm** 16 or newer; 22 or 23 is what the patches are tested with. Iridium calls `LLVMGetVersion`, which LLVM 15 does not export, so an LLVM 15 runtime aborts as soon as Riot creates a Metal device ([#139](https://github.com/lucannez64/darling-lol/issues/139)). LLVM 16-21 builds with a warning.
- **llvm-tools**: `llvm-objdump` and `llvm-nm`. They are now resolved as an unversioned name, as `llvm-<tool>-<N>`, or from `llvm-config --bindir`, so Ubuntu's `llvm-15-dev` no longer needs symlinks in `/usr/local/bin`.
- **clang**: the C and C++ compilers must be clang 11 or newer, as Darling's `clang_version_check` requires. `CC`/`CXX` win when set; otherwise `clang`/`clang++` are resolved like the LLVM tools (including `clang-<N>`). `scripts/build.sh` passes the result to CMake as `CMAKE_C_COMPILER`/`CMAKE_CXX_COMPILER`, and drops a `CMakeCache.txt` configured with another compiler, so a host whose `cc` is GCC (Debian, Ubuntu) no longer fails with `Not running on a clang compiler!` ([#409](https://github.com/lucannez64/darling-lol/issues/409)).
- **vulkan** API 1.3 and timeline semaphores. Indium rejects older devices, so this stops the setup unless one device reports both the version and the semaphores, as `vulkaninfo` shows per GPU. An installed `vulkaninfo` that fails or times out is also required to be fixed, because the loader or the ICD files are then broken; without `vulkaninfo` at all it only warns, because the tool may be missing even when the driver is fine.
- **x11** only warns: `DISPLAY` is probed with `xdpyinfo`, and the GL/EGL vendor is reported when a probe is installed. An inaccessible display is what made `iokitd` restart in a loop before [#140](https://github.com/lucannez64/darling-lol/issues/140); export `XAUTHORITY` from servers and SSH sessions. A build without a display is still valid.

Run the same checks by hand, from the checkout:

```sh
python3 scripts/preflight.py
python3 scripts/preflight.py --json
```

If a required check is stricter than your setup, `RCLOL_SKIP_PREFLIGHT=1 ./scripts/build.sh` (and the same for `scripts/install-runtime.sh`) skips the gate for that run. Include the preflight output when reporting a setup failure, and keep `--json` output when a tool needs to parse it.

## Debian 13 (trixie) and the FFmpeg major

A native install needs Debian 13 (trixie) or newer; Debian 12 (bookworm) ships
FFmpeg 5, which the AudioToolbox audio converter cannot build against, and the
installer stops with `Debian 13 (trixie) or newer is required (FFmpeg 7, 8 or
9)`. Use `bash scripts/install-native.sh --toolbox` on an older release.

Three FFmpeg majors are accepted, each as a consistent ABI set:

| FFmpeg | `libavcodec`/`libavformat`/`libavutil`/`libswresample` | Ships on |
|---|---|---|
| 7 | 61/61/59/5 | Debian 13 (trixie) |
| 8 | 62/62/60/6 | Fedora 44, Debian 14 (forky), Ubuntu 26.04 |
| 9 | 63/63/61/7 | Arch Linux, Fedora 45+ |

A mixed set (for example an FFmpeg 7 `libavcodec` next to an FFmpeg 8
`libavutil`, from an interrupted partial upgrade) is refused with
`Incompatible or mismatched FFmpeg libraries detected`. Align the four
development packages instead of downgrading unrelated system packages.

Darling generates its `/usr/lib/native/libav*.dylib` wrappers from the
`DT_SONAME` of the libraries present at build time, so a build on FFmpeg 7 binds
`libavcodec.so.61` and friends. After a host FFmpeg major upgrade — a Debian
trixie to forky upgrade, for example — the client aborts with
`Cannot load libavformat.so.61 (ELF)`. Rebuild the wrappers against the new
libraries:

```sh
git pull
bash scripts/update.sh
```

Never create fake ABI symlinks such as `libavformat.so.61 -> libavformat.so.62`:
the two ABIs differ and the guest crashes later instead of sooner. On a native
install, `scripts/install-native.sh` prints the pinned major once when it is not
the newest supported one, and `scripts/update.sh` names the SONAMEs each rebuild
binds (`FFmpeg 7 detected: this update rebuilds the Darling AV wrappers against
libav*.so.61 and friends`). The update warns and continues when the installed
majors are not one supported set, so a partial upgrade is visible before the
build rather than after it. The rootless Nix path builds against the FFmpeg the
flake pins and is unaffected.

Debian's own package names changed across releases (the Mesa stubs became
`libgl-dev`, `libegl-dev` and `libglu-dev`; `libfreetype6-dev` became
`libfreetype-dev`), so the installer carries both names per entry and keeps the
one `apt-cache policy` can install. A release that renames another package fails
in `apt-get install` with that package named; add its new name next to the old
one in `scripts/install-native.sh`.

## GNOME sessions

- **The session line.** Every launch prints one `session: <desktop> (<type>)`
  line on stderr, for example `session: ubuntu:GNOME (wayland)`. Include it when
  reporting a window, focus or input problem.
- **Named client windows.** The hidden window entries are opt-in
  (`--window-entries`) and only help GNOME, because only `gnome-shell` matches a
  window to a desktop entry by `StartupWMClass`. See
  [setup](SETUP.md#named-windows-in-the-gnome-overview-opt-in).
  `darling-lol --doctor` reports them under *Desktop environment*, and warns
  when entries are installed in a session that cannot use them; remove them with
  `scripts/create-shortcuts.sh --no-window-entries`.
- **Xwayland.** The clients and the game use X11 unless `RCLOL_WAYLAND=1` moves
  the client windows to the compositor. GNOME starts Xwayland by default; in a
  Wayland session without `DISPLAY` the launcher warns, because the clients
  cannot appear. Reopen the client after creating window entries: the shell
  matches a window to its entry when the window is created.
- **Mutter limits with `RCLOL_WAYLAND=1`.** A client window cannot take focus
  without recent user input, and GNOME implements no tearing control, so "VSync
  off" does not reach native Wayland windows. The launcher prints both as one
  `session:` note. `RCLOL_WAYLAND=game` keeps the clients on Xwayland and is the
  recommended Wayland mode; see
  [experimental native Wayland](#experimental-native-wayland-windows-rclol_wayland).

## Build stops because clang itself crashed

A compiler that dies with a signal while compiling one file is not a source failure. With clang 23.1 this happened once in the inliner (`cgscc(devirt<4>(inline,...))`) on `src/external/security/OSX/libsecurity_keychain/lib/Item.cpp` at `-O3 -march=native`; the same file compiled cleanly when retried, and the full `./scripts/build.sh` at `JOBS=10` then finished. Finished objects are kept, so running `./scripts/build.sh` again resumes where it stopped. If the same file crashes every time, retry with `JOBS=2`, then report the file and the compiler's stack trace.

## Toolbox install fails with an old Fedora container

With `--toolbox`, the installer validates the distribution and the FFmpeg libraries inside the container, and requires Fedora 44 or newer there. Two ways the created container can end up older than that:

- **Non-Fedora hosts:** `toolbox` cannot infer a default Fedora release when the requested distribution does not match the host, so the installer pins `--release 44` (the minimum supported Fedora, overridable with `DARLING_LOL_TOOLBOX_RELEASE`). When 44 stops being the minimum, update the installer constant or set the variable.
- **Old toolbox packages:** some Ubuntu and Debian releases ship outdated `toolbox` builds that can pull an old default image even on their own; the inner check then fails with `Fedora 44 or newer is required (FFmpeg 8 or 9)` after the container already exists.

Either way, recreate the container from a current image:

```sh
toolbox rm --force darling-lol
toolbox create --distro fedora --release 44 darling-lol
bash scripts/install-native.sh --toolbox
```

If `toolbox` keeps pulling an old image, create the container from an explicit registry tag (for example `toolbox create --image registry.fedoraproject.org/fedora-toolbox:44 darling-lol`). The same requirements apply when you enter a Toolbx container manually later: run `DARLING_LOL_TOOLBOX=1 bash scripts/install-native.sh` from the checkout inside the container. (For Distrobox, see the next section.)

## Toolbox install fails on openSUSE or with an incompatible `toolbox` command

`--toolbox` uses **Toolbx** (`containers/toolbox`, packaged as `toolbox` on Fedora and Arch Linux and as `podman-toolbox` on Debian and Ubuntu), and automatically falls back to **Distrobox** when Toolbx is unavailable.

The Distrobox path requires Podman. Every Distrobox call runs with `DBX_CONTAINER_MANAGER=podman`, and the scripts look the container up with `podman`, so a Docker-only Distrobox setup is not supported.

On openSUSE (Tumbleweed, Leap, MicroOS), `zypper install toolbox` installs `microos-toolbox`, a different script that uses an incompatible set of CLI flags. If `distrobox` and `podman` are installed, `scripts/install-native.sh --toolbox` skips `microos-toolbox` and uses Distrobox automatically; if `distrobox` is not installed yet, it fails before starting the install and tells you how to install it:

```sh
sudo zypper install distrobox podman
podman rm -f darling-lol   # remove the container if microos-toolbox created one earlier
bash scripts/install-native.sh --toolbox
```

Once installed with Distrobox, `scripts/update.sh`, `scripts/clean-prefix.sh`, `scripts/uninstall.sh`, the desktop shortcuts, and the session supervisor all detect `build/toolbox-backend` and re-enter the Distrobox container automatically. You can also enter a Fedora 44 Distrobox container manually (`distrobox create --name darling-lol --image registry.fedoraproject.org/fedora-toolbox:44`, then `distrobox enter darling-lol` and `DARLING_LOL_TOOLBOX=1 bash scripts/install-native.sh`).

## Update says the Toolbox container is not reachable

After a hot pull, `./scripts/update.sh` re-enters the Toolbox container recorded at install time. A stopped container is started. When the update ends, a container the update started (or restarted) is stopped again, so a one-shot update leaves nothing running behind; a container that was already running stays up because it may hold a shell you opened. If `podman ps` still lists the container as running but every `toolbox run` fails — typically after a host suspend/resume or a container whose init process outlived its runtime — the updater offers to stop and start it again, then retries. When `podman stop` itself is refused (`operation not permitted` against a container whose user namespace outlived a suspend), it signals the container's recorded init PID before starting it. The restart is skipped while a Riot Client or League process is running, because it would end that session. The check refuses the restart when it cannot read the command line of a process owned by you (for example under a restricted `/proc`) instead of assuming no client is running. Answering `n` exits and prints `podman restart darling-lol` for the same recovery by hand. A restart keeps everything installed inside the container; `toolbox rm` would delete it.

## Darling does not start: `Failed to bind socket: Read-only file system`

The installer or launcher prints a chain of errors that look unrelated:

```
Darling system root certificates were not installed: guest keychain build failed (exit 1)
terminate called after throwing an instance of 'std::system_error'
  what():  Failed to bind socket: Read-only file system
*** 1:1: dserver_rpc_explicit_checkin: BAD SEND STATUS: -2 ***
Failed to checkin with darlingserver
Cannot open mnt namespace file: No such file or directory
```

They all follow from the first server failure. `darlingserver` mounts an overlay
on the prefix (upper layer: the prefix, work directory: `<prefix>.workdir`, for
example `~/.darling.workdir`) and only then creates `<prefix>/.darlingserver.sock`.
When the kernel cannot create the work directory it does not fail the mount; it
mounts the overlay **read-only** and only logs a warning, so the socket `bind()`
fails with `EROFS`. The certificate and `mnt namespace` messages are
consequences of the dead server, and retrying never helps.

A work directory left by an earlier run under a different user mapping (the host,
another container, `sudo`) is the usual cause. With no Darling running
(`pgrep -a darlingserver` prints nothing), move it aside and start again:

```sh
mv ~/.darling.workdir ~/.darling.workdir.bak   # add sudo if this is denied
```

Only the work directory next to the prefix is scratch space; do not touch the
prefix itself. Delete the `.bak` once Darling starts. The kernel names the reason
in its log (`journalctl -k -b | grep -i overlay` on the host).

If there is no `<prefix>.workdir`, check the filesystem that holds the prefix: it
must be writable, support extended attributes and report `d_type`. Check that
its filesystem version and configuration support an OverlayFS upper layer;
otherwise set `DPREFIX` to a directory on a supported filesystem.
`scripts/installer.sh` recognises this error, stops retrying and prints these steps.

## The Darling Launcher shortcut does nothing

The menu/desktop shortcut runs `scripts/launch-shortcut.sh` (or `toolbox run -c <container> .../scripts/launch-shortcut.sh` in Toolbox mode). It checks for the Riot Client and, when it is missing, sends a desktop notification and runs `scripts/installer.sh` with the region recorded in `build/config.json`. Both outcomes write to `build/desktop-launch.log`, so read that file when a launch appears to do nothing:

- `Riot Client is not installed in ...; launching scripts/installer.sh <region>` followed by installer output means the auto-install started; it can take several minutes without any on-screen progress.
- Without `notify-send` (or a session DBus) the notification is skipped silently; the log is the only feedback channel.
- The installer is retried when it fails to install the client. Its native UI
  has crashed mid-install under Darling (`LOLSIGFAIL`, `sig=11`, right after
  `CGLCreateContext`), leaving a partial `Riot Client.app` (no
  `Contents/MacOS`) and a partial `Metadata/Riot Client` database.
  `installer.sh` removes that partial state and reruns the installer up to
  three times in total; a complete installation is never removed. Desktop
  notifications report each retry, the final failure, and the install success
  before the client starts.
- Ctrl-C (or a `SIGTERM` to `installer.sh`) stops the installer without a
  retry and without removing what the interrupted attempt wrote; the next run
  cleans it up.
- `A Riot Client install is already running (pid N)` means a second launch
  reached the installer while the first one was still working; it exits
  without touching anything. The lock is `build/installer.lock`, and one left
  by a killed installer is detected as stale and replaced on the next run.

## Memory installer: permission denied

An earlier sudo server installation can create root-owned `build/backups`. The old memory installer tried to create `build/backups/memory-runtime` there and failed at `backup_folder.mkdir(...)`. The corrected default is a separate user-owned `build/memory-runtime-backups` directory:

```sh
python3 tools/install-riot-memory-runtime.py
```

For an explicitly chosen backup location:

```sh
python3 tools/install-riot-memory-runtime.py --backup-dir "$HOME/darling-memory-backups"
```

If the destination library itself is root-owned, inspect the named path and its ownership before retrying with sudo. Do not run all setup/build steps as root or recursively change ownership of the system SDK. Backups and binaries are ignored by Git and must stay local.

## Riot Client 142 replaces itself and then crashes (#154)

Riot Client 142 ships Electron 43, which asks Darling for frameworks the runtime
does not provide yet (`QuickLookUI`, `MediaPlayer`, `CoreHaptics`, `CoreML`,
`ScreenCaptureKit` and others). The client downloads the update in the
background and swaps it in on the next launch, so a working install turns into
one that cannot open after a restart. Nothing in the prefix records the update:
the bundle's `CFBundleShortVersionString` is still `1.0`.

Until the runtime grows those frameworks, stay on the last release that runs:
**141.0.7.5129**, release id `42E1358C87FB3ABC`. Check what is installed:

```sh
python3 tools/riot-client-pin.py --status
```

Run it from the repository, or use the rendered copy at
`build/runtime/tools/riot-client-pin.py`; `--status` also shows whether self-update
is on, which staged `.partial-*` bundle waits to replace it, and whether the
client is running. `--json` prints the same state as JSON.

To keep the installed client, with both clients and the game closed:

```sh
python3 tools/riot-client-pin.py --backup "$HOME/darling-backups" --pin --discard-partial
```

`--backup` copies the bundle and its `Metadata/Riot Client` release marker to
`DIR/<release>` (with `cp --reflink=auto`, so it shares blocks where the
filesystem supports it). `--pin` sets `enable_self_update: false` in
`Contents/Resources/system.yaml`, the only line it rewrites, and `--discard-partial`
removes the staged update so its next launch cannot resume. Add `--dry-run` to see
the plan without changing anything.

If a launch already installed 142, restore the kept bundle:

```sh
python3 tools/riot-client-pin.py --restore "$HOME/darling-backups/42E1358C87FB3ABC" --pin --discard-partial
```

Backup and restore run before pinning or discarding staged updates, so `--pin`
applies to the restored bundle. The backup keeps the settings as they were before
pinning. Restore also works in a fresh prefix. It stages the saved bundle and
metadata before replacing either installed path; copy failures preserve the
installation, and a failed swap rolls back both paths.

The replaced bundle is renamed aside as `Riot Client.app.replaced-<timestamp>`,
never deleted. Its release metadata is kept alongside it with a `.metadata`
suffix, and the saved metadata is restored with the saved bundle. When a release
that runs becomes available, `--unpin` turns
self-update back on. Every write refuses to run while a Riot Client process is
alive, because it would race the updater. `--discard-partial` deletes a
directory, so it is accepted only together with `--pin` or `--unpin`.

Pinning only keeps the macOS client. League itself keeps patching normally, and
a game update that needs a newer client still has to wait for the 142 work.

## Check a new Riot Client release for missing imports

When a client update stops in dyld (`Symbol not found`, `Library not loaded`),
dyld only names the first gap. `tools/check-guest-imports.py` lists the gaps in
the bundle's own images at once, without starting the guest:

```sh
python3 tools/check-guest-imports.py
python3 tools/check-guest-imports.py "$HOME/darling-backups/<release>/Riot Client.app"
python3 tools/check-guest-imports.py --json report.json
```

With no argument it checks `<prefix>/Users/Shared/Riot Games/Riot Client.app`
(`prefix` from `build/config.json`, or `DPREFIX`). It resolves each library the
way the launcher's guest does: `RuntimeFrameworks` and `RuntimeLibraries` in the
guest home first, then the prefix, then the installed SDK. It follows
`LC_REEXPORT_DYLIB`, and resolves `@rpath` through the whole load chain. Every
gap goes into one of three groups:

- **error**: a missing library, or a missing symbol bound at load, in an image
  reached from any executable in the bundle. Images with `LC_DYLD_CHAINED_FIXUPS`
  (built for macOS 12 or later, such as Riot Client 143's Electron) bind every
  import at load. Every executable is a starting point, helpers included, so an
  error stops the process that loads that image. When that image is the client's
  own, as with 143's Electron Framework, the client stops before its first
  window. When it is a helper the client starts later (an updater or a crash
  handler), the failure only comes when that helper runs.
- **lazy (fails only if called)**: a symbol an older image binds on first call.
  A working client can have several of these. Riot Client 141's Electron
  references Carbon and AudioToolbox functions it never calls.
- **dlopen only**: images nothing in the bundle links to, such as the Krisp and
  Voicemod voice SDKs. They only matter when the client opens them.

The exit status is 1 when there is at least one error. If an LLVM tool fails on
an image, the check stops with that tool's error instead of reporting the image
as clean.

A clean report does not prove the client runs:

- Only images inside the bundle are checked. The imports of the runtime
  libraries they resolve to (Darling's frameworks, the `RuntimeFrameworks`
  stubs) are not, so a missing dependency there can still stop dyld.
- A missing Objective-C method only shows up at run time, as an
  `unrecognized selector` exception (see `MediaPlayer` in
  `tools/riot-electron43-frameworks`).

## Updated library or server still behaves like the old version

Atomic replacement preserves active process mappings. Darling also uses an overlay filesystem; updating its backing prefix from the host can leave an old file visible inside the active namespace. A fresh standalone guest check continued to report the old memory behavior despite the host path having the new checksum. Reopening only Riot does not replace this namespace.

After exiting the game and both clients manually:

```sh
darling shutdown
sh scripts/run.sh
```

Do not run these commands during a match. Use the independent reclamation probe in [testing](TESTING.md) to verify the new guest behavior after activation. An installer result with `installed: true` and `restart_performed: false` confirms the disk update, not activation.

## Around 5 GB of RAM with just the clients open

The observed proportional resident footprint was roughly 4.3 GiB across Riot, League and Darling, including 50 crash-handler processes. Roughly 3 GiB came from private anonymous mappings/native heaps; graphics mappings accounted for about 238 MiB. Large virtual address reservations are not equivalent to resident RAM, and summed RSS double-counts shared pages. Use proportional set size (PSS), swap and host memory pressure to assess the actual footprint.

The old kernel library returned success for Darwin allocator free/reuse hints without making any pages reclaimable. The replacement maps free/reusable hints to Linux `MADV_FREE`, and reuse to `MADV_POPULATE_WRITE`. The standalone 4 MiB buffer becomes reclaimable and returns to normal on reuse while preserving surviving data. This fixes a demonstrated runtime behavior, but does not explain all client allocations or prove a specific RAM reduction. Linux may retain lazily reclaimable pages in RSS while RAM is available. A five-minute idle observation did not show rapid client memory growth.

Build/install the kernel library using [the incremental update steps](SETUP.md#updating-an-existing-runtime), then perform the manual restart when finished playing. Linux 5.14+ is required. Do not kill client helpers as an attempted memory optimization during play.

## Guest resource limits differ from macOS (#154)

Linux reports an unlimited resource as `~0ULL`, while Darwin uses
`0x7FFFFFFFFFFFFFFF` (`RLIM_INFINITY` in `<sys/resource.h>`). The kernel library
passed the Linux value straight through, so a guest that compares a limit
against its own `RLIM_INFINITY` never matched, and any guest that casts the
value to a signed 64-bit integer saw `-1`: Chromium's
`gin::IsolateHolder::getDefaultIsolateParams` does `checked_cast<int64_t>` on
`rlim_cur`, which traps with `SIGILL` during image initialization. The Riot
Client 142 Electron build dies there before its first window, every launch.

`getrlimit`/`setrlimit` now translate both directions, keep the descriptor-count
adjustment below a representable value (an unlimited `RLIMIT_NOFILE` used to be
decremented into `0x7FFFFFFFFFFFFFFE`), and refuse a guest request above
Darwin's maximum with `EINVAL` instead of silently truncating it.

`python3 tools/build-riot-rlimit-check.py` compiles the shipped `getrlimit.c`,
`setrlimit.c` and `errno.c` for the host with the syscall trampoline shimmed to
`prlimit64`, and asserts the conversions without starting a guest. It needs the
prepared source tree; the run prints one line per case and `PASS rlimit
conversion`.

Rebuild and install the kernel library using [the incremental update
steps](SETUP.md#updating-an-existing-runtime); guest processes must restart
before the new library is mapped.

## Shaders are recompiled on every start

Mesa resolves its shader disk cache below `$HOME`. Inside the guest, `$HOME` is
`/Users/<user>`, which does not exist on the host filesystem, so Mesa cannot create the
cache and disables it, once per process:

```
Failed to create /Users/<user> for shader cache (Permission denied)---disabling
```

One launcher log without the fix contained 212 of these lines, and no shader compiled by
one process was reused by another process or by the next start: the client and the game
recompiled every shader, on every launch. Mesa is host code loaded into the guest and
reads `MESA_SHADER_CACHE_DIR` verbatim, so the launcher now passes a host directory:

```sh
MESA_SHADER_CACHE_DIR=${XDG_CACHE_HOME:-${HOME:-$prefix_dir}/.cache}/darling-lol   # launcher default
```

Mesa creates `mesa_shader_cache/` (client and game shaders) and `radv_builtin_shaders/`
below it. With the change, one client start logged no shader-cache failure and wrote 434
files / 5.6 MB, still growing while the client ran (Radeon RX 550, radv). Set
`MESA_SHADER_CACHE_DIR` yourself to move the cache, for example to another disk: the
launcher preserves a non-empty value, and a directory that cannot be created leaves the
previous behaviour. Reusing the cache removes the repeated compilation; the startup-time
gain has not been measured separately. Cache entries are keyed by driver and GPU, so a
driver update recompiles once and caches again.

The NVIDIA proprietary driver has the same problem, silently: its GL and Vulkan
drivers keep their cache in `__GL_SHADER_DISK_CACHE_PATH`, else below `$XDG_CACHE_HOME`
or `$HOME/.cache/nvidia`. With the guest `$HOME`, `strace` shows
`mkdir("/Users/<user>/.cache/nvidia/")` failing with `ENOENT` and no cache file is
written, so every start recompiled every shader and pipeline. The launcher now sets

```sh
__GL_SHADER_DISK_CACHE_PATH=${XDG_CACHE_HOME:-$HOME/.cache}/darling-lol/nvidia   # launcher default
```

and the driver creates `GLCache/` below it. A value you export yourself is kept.

## Installer exits, cannot write temporary files, or Install appears idle

Use `sh scripts/installer.sh euw` (or your supported region). The first-time launcher must omit the installed client's `--app-root` and pass `--skip-to-install`; the normal wrapper now does this. It also selects `league_of_legends` so the product installation UI appears after login.

The installer window closing on its own, followed by `subprocess exit`, is usually a successful install: Riot's installer puts the client in `/Users/Shared/Riot Games/Riot Client.app` and exits, and its LaunchServices hand-off to that client does not start it under Darling. `scripts/installer.sh` now launches the installed client itself, and the runner links it to `/Applications/Riot Client.app` when that link is missing. If the client was not installed, the wrapper prints the installer's log directory; check the end of the newest `Launcher` log there. A bundle without `Contents/MacOS` is a partial install left by a crashed attempt, not an installed client: the shortcut and the runner only treat the installation as present when that directory exists, and `installer.sh` removes the partial bundle before retrying.

If logs report guest `/private/tmp` permission errors, the default prefix needs its own temporary directory. The corrected full runtime installer creates it. To repair just this default-prefix directory as your ordinary user:

```sh
mkdir -p "$HOME/.darling/private/tmp"
chmod 1777 "$HOME/.darling/private/tmp"
```

The installer fetcher no longer treats a missing archive `Info.plist` or the informational `unzip | head` listing as a fatal download failure. Download and extraction errors still fail. The wrapper invokes this fetcher with Bash, since its `pipefail` setting is unsupported by some `/bin/sh` implementations.

There is also a separate known compatibility gap: native LaunchAgent watch registration can return HTTP 409 after the League install path is accepted, leaving the download idle. A historical inspector hook handles this and interrupted `pending_verify` states in 28 mock cases, but that hook is disabled in normal launches and excluded from the manual workflow. There is no verified runtime-only replacement for that handoff in this snapshot. Do not assume the native permission and launcher fixes resolve every idle Install case, or enable debugger/API automation to work around it.

### Fresh install of the Riot software

To remove every trace of the Riot Client (and by default the game) from the
prefix so `scripts/installer.sh <region>` can reinstall from scratch, run:

```sh
sh scripts/uninstall.sh
```

Close the game and both clients first: the script refuses to run while a Riot
Client or League process is running. It lists what it will remove and keep and
asks for confirmation (`--yes` skips the question, and is required when there
is no terminal), then stops the runtime, saves the Riot logs under
`build/uninstall-log-backups/`, removes the client, its metadata and settings,
and keeps the Darling runtime (overlays, certificate store) and the Mesa shader
cache. `--keep-game` keeps the game and its product metadata instead of
removing it, and `--all` removes the whole prefix. Only a Darling prefix is
accepted; any other directory is refused. On a Toolbox install, run it from the
host as usual: it finds the recorded container (`build/toolbox-container`) and
runs itself inside it with the same options.

### Remove darling-lol completely

To remove the prefix with the runtime, the Riot Client and the game, run from
the checkout (on the host, also for a Toolbox install):

```sh
sh scripts/uninstall.sh --all
```

A Toolbox install also keeps Darling and the build tools in its container.
Remove the container after the prefix (the default name is `darling-lol`; the
one in use is in `build/toolbox-container`):

```sh
toolbox rm --force darling-lol
```

Then remove the shortcuts with `sh scripts/create-shortcuts.sh --remove` and
delete the checkout.

### Clean prefix logs, local state and platform identity

To reset local Riot/League logs, `machine.cfg`, Riot Client / Electron / CEF
profiles, unsent crash reports, local League client config/webcache, the
League `lockfile`, the product `update-status.json` session id, client
caches, stale runtime markers, and the prefix's synthetic platform identity
without reinstalling the Riot Client or redownloading the game:

```sh
sh scripts/clean-prefix.sh
```

Close the game and both clients first: the script refuses to run while a Riot
Client or League process is running, stops the runtime, archives removed logs,
`machine.cfg`, client profiles, crash reports, config files and previous
identity files into a mode-`0600` tarball under `build/prefix-cleanup-backups/`
(override with `--backup-dir`), removes stale `.before-platform-change` identity
copies, and regenerates the synthetic per-prefix identifiers via
`tools/configure-darling-platform.py --regenerate --no-backup --write` (so no
copy of the previous identity stays in `private/etc/`). Pass `--keep-identity`
to keep `darling-platform.plist` and `darling-smbios.conf` unchanged,
`--keep-game-settings` to preserve `Config/game.cfg`, `Config/input.ini` and
`Config/LCULocalPreferences.yaml`,
and `--yes` to skip the confirmation prompt. A checkout installed with
`--toolbox` is detected automatically and the cleanup re-enters its recorded
container, so the host run can stop the container's runtime. The Darling
runtime, `Riot Client.app`, `League of Legends.app`, product metadata and the
Mesa shader cache are kept.

The script only touches the prefix. The guest's `Documents`, `Pictures` and
other home folders are links to your Linux home, so League saves replays to
`~/Documents/League of Legends/Replays` on the host. Every `.rofl` holds the
account ids of all players in that match: move them out before a new account
logs in.

## Riot exits and League reports that it lost its connection

Check the launcher stderr or `build/desktop-launch.log` when launched through
the generated application-menu entry. The following Objective-C exceptions
were observed immediately before RiotClientServices aborted:

```
-[NSURLSessionDataTask initWithRequest:completionHandler:]: unrecognized selector
-[NSURLSession finishTasksAndInvalidate]: unrecognized selector
```

League then reports localhost connection refusal and loses its external-client
authorization. Restarting temporarily clears the broken session, but does not
implement the missing methods. The CFNetwork patch now supplies a minimal
completion-handler data-task implementation, uses the existing NSURLConnection
transport on a worker, and tracks outstanding tasks while a session finishes
or cancels. Session factories create the concrete CFNetwork session so its
delegate-queue storage is not confused with the public class's synthesized
properties. The URL convenience method also preserves GET rather than forcing POST.

Rebuild and install the base and paired runtime with both clients and the game
closed. Run the standalone NSURLSession regression in [testing](TESTING.md#nsurlsession-lifecycle-regression).
This is partial NSURLSession compatibility: in-flight cancellation reports the
cancellation once but does not interrupt the synchronous transport already in
progress. Completion handlers use a global worker queue rather than the
session's delegate queue. Delegate-only data tasks, suspension, background
sessions, downloads and uploads are not established by these tests.

### Client remains running without a window

New launches can exit with `Client already running, exiting` when a stale Riot
session has no visible window. After exiting the game and clients, `darling
shutdown` followed by `scripts/run.sh` recovers this case without deleting game
files. For a dedicated Riot installation in the default prefix, Hyprland users
can opt in to automatic recovery:

```sh
RCLOL_RECOVER_HIDDEN_CLIENT=1 ./scripts/run.sh
```

The helper requires an owned Riot process in the default prefix and a successful
Hyprland window query. It preserves a running game, any visible Riot/League
window, foreign-owned processes and custom prefixes, and takes no action when
ownership or window information cannot be read. A hidden background client or
download is restarted when recovery is enabled. Other desktop environments are
not supported by this helper; recovery is off by default.

For a live Darling runtime with no visible client window but stale Riot/League/
CEF processes at least 60 seconds old, `RCLOL_RECOVER_STALE_CLIENT=1` performs a
partial recovery before the next launch. It keeps `darlingserver`, launchd/mldr,
sockets and `.init.pid`, stops only the stale client process tree, and then lets
the normal launcher start the product again. It recognizes `LeagueClientUx`,
`Riot Client` and `RiotClientServices` windows, does nothing while a game process
is running or when a managed client window is visible, and fails closed when
X11/Xwayland properties are missing or unreadable. This saves the Darling
bootstrap but not the Riot Client/CEF startup itself. The stale tree is signalled
deepest-first so live parents can still reap their own children. Guest launchd
periodically reaps untracked orphaned zombie children. Recovery reports the PID,
state and parent of each process still present after SIGKILL; a surviving live
process or a zombie owned by another parent may require further investigation.
If processes remain or no window appears afterward, use a full runtime
shutdown/restart.

### Multiple client-in-game helpers

The close/hide helper is a long-lived watcher. If an earlier launcher exits
while it remains, the next launch can start another copy; list them with:

```sh
pgrep -af 'close-league-client-in-game.py|hide-league-client-in-game.py'
```

To remove the orphaned copies before the next helper starts:

```sh
RCLOL_CLEAN_STALE_HELPERS=1 ./scripts/run.sh
```

Only helpers of the current prefix whose parent is `init`/`systemd` are
terminated. Helpers whose launcher is still alive, other prefixes, the game,
Riot/League/CEF, `darlingserver` and the runtime are never touched. A dry run
is available from the configured tools directory:

```sh
RCLOL_CLEAN_STALE_HELPERS=1 python3 build/runtime/tools/clean-stale-helpers.py --dry-run
```

## Launcher stays attached after closing the client

`scripts/run.sh` keeps a supervisor between the terminal and Darling. It exists
because the Riot Client does not exit when its window closes, and because a
loader that dies before `darlingserver` can leave launchd/mldr and its client
tree running. The supervisor:

- forwards `Ctrl+C`, terminal close and `SIGTERM` to the loader, then shuts the
  runtime down and stops anything still inside the guest PID namespace. A
  process is only stopped when it carries this prefix's `__mldr_sockpath` and
  the same user, and a namespace equal to the host's is refused, so another
  prefix or a host process is never touched.
- shuts the runtime down after the loader exits normally. If a second launch
  attached to a runtime that was already running, that runtime is left alone.
- stops the Toolbox container when the launcher was started by `toolbox run`
  (a menu entry or `toolbox run -c <container> ...`). `toolbox run` leaves the
  container running after its command exits, and `podman stop` is unavailable
  inside the container, so the supervisor stops the container's host systemd
  user scope after the guest session is gone. If multiple Darling-LoL sessions
  share the container, the runtime owner can pass the shutdown request to the
  last eligible session. The supervisor ignores the launcher's own detached
  helpers, and leaves the container running when an interactive `toolbox enter`
  shell or other work remains in that scope, or when it cannot verify the
  scope. Set `RCLOL_STOP_TOOLBOX=0` on a launch to
  keep the container running when that session finishes last.
- leaves everything as it was with `RCLOL_CLEAN_ON_EXIT=0`, which is the old
  `exec` behaviour.

Runtime ownership is captured before startup helpers run, so a certificate refresh that starts Darling still belongs to this launcher. Leftover process cleanup checks the original start time, UID and PID namespace and sends signals through pidfds; if a process cannot be pinned, it is left alone and a surviving process is reported as a cleanup failure.

Closing the client window is not the same as quitting the client. The window is
gone but `RiotClientServices`, `LeagueClientUx` and their CEF helpers stay
resident, and `xwininfo` can still list their windows. If closing the window
should end the session, opt in to an idle stop:

```sh
RCLOL_STOP_AFTER_CLIENT_SECONDS=120 ./scripts/run.sh
```

The session stops after no managed League/Riot window and no game process have
been seen for that many seconds, but only after a client window was seen. It
never stops while a game runs, and it never stops when the window state cannot
be read (for example a missing display or `xprop`), so a Wayland session without
Xwayland still has to quit the client normally. The default is off.

Quit the Riot Client itself (tray icon, then Quit) to end the session in every
setup. If the launcher was killed with `SIGKILL`, or the whole terminal was
terminated without a signal reaching the supervisor, the runtime still has to
be stopped with `darling shutdown` as described below.

### Client window stays black after a match

The League client keeps its Chromium/CEF UI (`LeagueClientUx` and its helpers)
alive during a match. Riot's own "Close client during game" option closes that UI
on Windows, but under Darling the pre-match instance keeps running: the client the
backend starts when the match ends is a second CEF instance on the same
`--user-data-dir`, and its window never paints. Its DOM and audio work and the
window stays black. Closing the client by hand during the match leaves the same
state for the same reason.

An opt-in helper closes that UI itself, from the host, and only while a match
runs, so the client that appears afterwards is the only instance:

```sh
RCLOL_CLOSE_CLIENT_IN_GAME=1 ./scripts/run.sh
```

This is not a memory measure: the UI is closed because it competes with the game
for CPU during the match. Measured on a four-core host with a Radeon RX 550, a
practice match reported roughly 120 FPS with the client UI running and roughly
180 FPS with it closed. On that host a local supervisor using the same detection
closed 13 client processes (2027 MiB resident) when a practice match started, and
the client came back as one instance with a painted window when it ended; the
helper described here has not been through a live match yet. Riot's own option is
the equivalent on Windows, so leave either one disabled if the in-client chat is
wanted during a match.

The helper is off by default and fails closed: it attributes both the game and the
client to the launcher's prefix through the loader's `__mldr_sockpath` (guest
processes do not carry `DPREFIX`), never closes a client younger than 60 seconds
(the one the backend starts after a match), leaves the Riot client, the League
backend and the game untouched, and takes no action when ownership, the
environment or the stat fields cannot be read. The client UI is recognised by the
name of its executable, not by the command line: `LeagueCrashHandler` processes
carry the client UI name in their arguments only, so they are left alone. It
leaves by itself ten minutes after the last client or match is gone (the clock does
not run before the first client appears, so a long patch or login is fine). Diagnose it in one
observation, without waiting for a match:

```sh
python3 tools/close-league-client-in-game.py --once --dry-run
```

### Automatic client handling during a match

A single opt-in switch reads the client's own preferences and chooses the mode:

```sh
RCLOL_CLIENT_IN_GAME_TRICKS=1 ./scripts/run.sh
```

It reads `lol-user-experience` from the installed client's
`LCULocalPreferences.yaml`:

| Client preference | Launcher action |
|---|---|
| `closeLeagueClientDuringGame: true` | close the client UI |
| `potatoModeEnabled: true`, `closeLeagueClientDuringGame: false` | hide the client windows |
| `potatoModeEnabled: false` or unreadable, `closeLeagueClientDuringGame: false` | no action |
| close preference missing, invalid or unreadable | no action |

The hide path unmaps the `LeagueClientUx` and `Riot Client` X11 windows and maps
them again when the game process ends. The client is not closed, the League
backend and Riot client keep running, and the game window is never hidden. The
close path uses the UI-close helper described above. The hide helper exits after
ten minutes without a client or match once it has seen one; a missing or invalid
close preference selects no helper.

The low-level `RCLOL_HIDE_CLIENT_IN_GAME=1` and
`RCLOL_CLOSE_CLIENT_IN_GAME=1` switches remain available when the automatic
switch is not set. All modes are off by default. The helpers are
window-management only: they do not patch client binaries, CEF, anti-cheat or
DRM. They attribute the game to this prefix through the loader's
`__mldr_sockpath`, and fail closed when ownership, proc state, environment or
window information cannot be read. The hide helper requires an X11 or Xwayland
desktop; on a native Wayland window manager without Xwayland it cannot find the
windows.

On a CPU-bound host the hide effect appears after CEF has been hidden for a few
seconds. In a local 30-second test on an i5-3470 with a Radeon RX 550, hiding
`LeagueClientUx` reduced the summed CPU of the matched client/CEF processes from
120.7% to 93.4% (about 23%, or 27 percentage points, of one core); showing the
window returned it to 119.9%. This is not a universal FPS or percentage claim:
a game that is GPU-bound, a client with no active UI work, or a different
desktop may show less benefit. The hidden window can also need a moment to
repaint after it is shown.

With close-during-game enabled, the close
helper remains the more aggressive option when in-client chat during the match
is not needed.

The close helper ends only the `LeagueClientUx` UI; the Riot Client window stays
mapped, and its Chromium keeps painting (and playing the home-screen video)
behind the game. Under GNOME Wayland, Xwayland reports every window as
unobscured whatever covers it, so an unmapped window is the only occlusion
signal an X11 client gets; AppKit turns it into an occlusion change and
Chromium stops painting. To hide the Riot Client window as well while a match
runs:

```sh
RCLOL_CLIENT_IN_GAME_TRICKS=1 RCLOL_HIDE_RIOT_CLIENT_IN_GAME=1 ./scripts/run.sh
```

This starts the hide helper with `--riot-client-only` next to the close helper.
The window is shown again when the match ends. In a 5-minute uncapped match on
an Alienware m16 R2 (Core Ultra 9 185H, RTX 4070 Laptop) the whole Riot Client
tree then used about 12% of one core.

Diagnose the match detector without changing any window:

```sh
python3 tools/hide-league-client-in-game.py --once
```

### League splash window appears over the client

The League client can create a borderless, override-redirect `512x216` window
with `WM_CLASS` `LeagueClient/LeagueClient` that shows the League of Legends
splash overlay. It is not managed by the window manager, does not appear in
`_NET_CLIENT_LIST`, and may appear at random during a session. It is not the
main client window and should not be presented. See the observed properties in
[the splash window note](notes/league-splash-window-512x216.md).

A splash that stays after startup usually means LeagueClient never received
the UX's load report: its `LeagueClient.log` stops at
`UX_PROCESS_BOOTSTRAP_COMPLETE 6/7` and has no `Ux reports successful load`,
because LeagueClientUx dropped its link (close code 1003, "Unsupported Data
Type") first. The launcher's session supervisor delivers that report over the
client's local API (`PUT /riotclient/ux-load-complete`) after 3 seconds, and
LeagueClient hides the splash itself. It is on by default;
`RCLOL_FINISH_LEAGUE_LOAD=0` turns it off.

If the splash still comes back, an opt-in helper polls the X11 tree every five seconds and unmaps only windows
that match the class, the fixed `512x216` size and the override-redirect flag.

Use the standalone wrapper from a terminal (Ctrl+C stops it):

```sh
./scripts/hide-league-splash-window.sh
```

Or enable it for the whole launcher run:

```sh
RCLOL_HIDE_LEAGUE_SPLASH=1 ./scripts/run.sh
```

Hiding is an unmap, not a destroy, so the client keeps running and the window
stays hidden. The helper never matches the managed `LeagueClientUx`,
`RiotClientServices` or `Riot Client` windows and never touches the game. It is
off by default, fails closed when `DISPLAY` or ownership cannot be read, and
exits after two minutes without a client session. Diagnose one observation
without changing any window:

```sh
python3 tools/hide-league-splash-window.py --once
```

The helper requires X11 or Xwayland. On a native Wayland compositor without
Xwayland it cannot enumerate the windows. Stale helpers left by an earlier
launcher are removed by `RCLOL_CLEAN_STALE_HELPERS=1`.

This is local window management only. It is off by default and does not patch
client binaries, CEF, anti-cheat or DRM, and it never hides the game window.

### Riot reports NO INTERNET FOUND while the host is online

Older base runtimes ship Google DNS servers (`8.8.8.8` and `8.8.4.4`), which
some mobile and managed networks block. The base resolver now links to the
host's `/etc/resolv.conf` through `/Volumes/SystemRoot`, including when the host
file is a symlink into `/run` for systemd-resolved or NetworkManager. File and
symlink replacements remain visible without copying the resolver on launch.

Exit Riot and League, then run `./scripts/update.sh` to rebuild and install both
the base link and the host symlink handling correction. Existing prefix DNS
overrides in `$DPREFIX/private/etc/resolv.conf` (normally
`~/.darling/private/etc/resolv.conf`) remain in effect; remove a previous manual
override with Darling stopped if you want to follow the host instead. A custom
prefix `/etc` directory can also shadow the base `/etc -> private/etc` link.

Check resolution inside the guest with:

```sh
darling shell curl --noproxy '*' https://clientconfig.rpg.riotgames.com/
```

An HTTP response establishes that resolution succeeded even if that endpoint
rejects the request. This change follows the host resolver configuration;
already-running clients may cache DNS settings until restarted.

### Downloads repeatedly fail with an IPv6 CONNECT_TO error

The bundled downloader was observed retrying CDN chunks with:

```
Use of IPv6 in *_CONNECT_TO without IPv6 support built-in
```

The launcher now defaults `RCLOL_CDN_IPV4_ONLY=1`. The Libinfo resolver suppresses
AAAA queries only for subdomains of `riotcdn.net`, retaining IPv4 DNS rotation,
TLS and the normal resolver for all other names. It does not pin CDN addresses
or disable IPv6 on the Linux host. Opt out with:

```sh
RCLOL_CDN_IPV4_ONLY=0 ./scripts/run.sh
```

The resolver change requires a rebuilt/installed base runtime. The environment
flag alone cannot alter an older Libinfo binary.

## Riot closes after a network lookup is cancelled

Two local crashes were traced to `CFNetwork::_HostCancel` calling `CFRetain(NULL)`.
`CFHostCancelInfoResolution` scheduled its cancellation callback with an empty
context, so processing that source triggered `SIGTRAP` in CoreFoundation and
terminated RiotClientServices. The UI helpers then exited as a consequence.

The CFNetwork patch supplies the host and retains it until the cancellation source
is invalidated. The standalone `riot-cfhost-cancel-check` reproduces the old trap
and passes 100 cancellations with the fix, including releasing the caller's host
reference before callback delivery. This establishes the cancellation fix; a long
Riot session still needs confirmation. With both clients and the game closed,
run `./scripts/update.sh` to install it, then `sh scripts/run.sh`.

## League and Riot UIs crash after clicking Play

The League UX processes and then the Riot Client renderer stop with `SIGTRAP`
a few seconds after the lobby opens. The renderer prints
`Check failed: kr == KERN_SUCCESS. mach_make_memory_entry_64: (os/kern) resource shortage (6)`
from `platform_shared_memory_region_mac.cc`. darlingserver backs every named
memory entry with a memfd, and its open descriptors peak at about 1100 when the
lobby opens. Under the rootless NixOS launcher darlingserver cannot raise its
hard `RLIMIT_NOFILE` to `nr_open`, so it used to keep the soft limit it
inherited. When that limit was 1024 (several Electron apps and desktop launchers
pass it on), `memfd_create` failed with `EMFILE`.

darlingserver now raises its soft limit to the inherited hard limit when it
cannot raise the hard one. A failed named-entry creation also logs
`MEMDIAG … failed errno=… nofile=soft/hard` to `dserver.log`, and every 1024th
memfd logs `MEMDIAG descriptors live=…` so a leak would show as a growing `live`
count. With a 1024 soft limit the old server reproduced the crash and logged
`errno=24 nofile=1024/524288`. With the fix, the server reports a 524288 soft
limit under the same launch. To check a running server, read the `Max open files`
line of `/proc/$(pgrep -x darlingserver)/limits`.

## UI crashes after a button opens an external link

LaunchServices dereferenced a nullable error-output pointer in six paths. The patch checks the pointer itself and populates supplied outputs; the standalone regression covers missing handlers and null outputs. Electron opens LaunchServices through an absolute CoreServices subframework path, so the paired installer also replaces that binary in the stopped guest prefix. Updating only `RuntimeFrameworks/LaunchServices.framework` can leave the crash unfixed.

LaunchServices now opens `http`, `https` and `mailto` links on the Linux desktop itself. It loads the host's `libsystemd.so.0` and asks `xdg-desktop-portal` (`org.freedesktop.portal.OpenURI`) on the user session bus to open the link, so your default browser starts outside Darling and survives `darling shutdown`. Without a portal, it starts `xdg-open` in a transient systemd user unit instead. It also reports a handler for these schemes, since Electron checks for one before opening a link. Other schemes, control characters and URLs over 4096 bytes are rejected. If a link still does nothing, check the client's stderr for a `LaunchServices:` line and that `busctl --user status org.freedesktop.portal.Desktop` works on the host. Both LaunchServices and AppKit must be rebuilt. The hand-off passed the host-side D-Bus regression and opened the host browser from a guest through both `open(1)` and `NSWorkspace`; a link clicked in the Riot client is not yet confirmed. The null-pointer fix does not explain every unrelated button crash.

## Google or another social sign-in never comes back from the browser

Social sign-in opens in the host browser and finishes at a `riotclient://auth/...` link. On macOS, LaunchServices hands that link to the running Riot Client as a `kAEGetURL` Apple event. Under Darling it was lost twice:

- The host had no handler for `riotclient://`.
- Darling had no Apple event delivery: `NSAppleEventManager` only printed `STUB`, and LaunchServices rejected every scheme except `http`, `https`, `mailto` and `file`.

The link now reaches the client:

- `scripts/create-desktop-entry.sh` installs `darling-url-handler.desktop`, which declares `x-scheme-handler/riotclient`. It is hidden from menus and is not added as a desktop shortcut. It is used only while no other application claims the scheme; your own choices in `mimeapps.list` take precedence.
- When the browser opens such a link, `scripts/open-guest-url.sh` forwards it with `darling shell /usr/bin/open`. It only forwards into a Darling session that is already running and never starts one. It accepts only `riotclient://` links of at most 4096 bytes without control characters. The outcome goes to `build/open-url.log`; the link itself is never logged, because it carries a sign-in token.
- In the guest, every app that declares URL schemes in `CFBundleURLTypes` serves one `CFMessagePort` per scheme, named `org.darlinghq.url-event.<scheme>`. LaunchServices (`open`, `LSOpenCFURLRef`, `NSWorkspace`) sends the URL there.
- The app checks the URL again: the scheme must be one it declares, and the URL must be at most 4096 bytes with no control characters. It then delivers the URL to its registered `kAEGetURL` handler, or else to `-application:openURLs:`.
- If no running app serves a scheme, LaunchServices still returns `kLSApplicationNotFoundErr`; an app is not launched for it.

If sign-in still does not complete, check `build/open-url.log` and that `xdg-mime query default x-scheme-handler/riotclient` names `darling-url-handler.desktop`. The guest side is covered by `tools/riot-url-event-check.m`: build it with `tools/build-riot-url-event-check.py`, then run `build/RiotURLEventCheck.app/Contents/MacOS/RiotURLEventCheck` inside the guest with `DISPLAY` set.

The packaged (Nix) desktop entry does not install the link handler yet.

## Riot client shows "Not Found" instead of its UI

On affected setups, including the reported NixOS installation, the client window opens but only shows `Not Found`, and its log has `ENOENT, dist/renderer/index.html not found in …/app.asar` although the archive contains that file. Electron's asynchronous file opening can copy an archive entry to a temporary file first (`copyFileOut`), and a failed copy can be reported as "not found". Chromium checks `MAC_CHROMIUM_TMPDIR` before falling back to `NSTemporaryDirectory()`; an unusable default temporary directory can therefore produce this symptom even while synchronous archive reads work.

The launcher defaults `MAC_CHROMIUM_TMPDIR` to `/private/tmp`, preserving a non-empty override. `scripts/install-runtime.sh` creates that guest directory with mode `1777`. Verify directory creation and temporary-file writes with a standalone guest probe, then launch the client normally and check whether its UI loads. Do not run diagnostic scripts through Riot's executable. This workaround addresses temporary-file failures; an actually missing or damaged archive needs separate investigation.

## Riot Client window stays black (X11) or white (Wayland) from the first launch

The client starts, takes focus and mouse input, and its log reaches `AppRouter: isAppReady -> true`, but the window never shows anything ([issue #404](https://github.com/lucannez64/darling-lol/issues/404)). Check `/usr/local/libexec/darling/dev` (in a Nix workspace, `usr-local/libexec/darling/dev`): Darling's install makes it a link to `/Volumes/SystemRoot/dev`, the host `/dev`. When it is a real directory instead, Darling has no `/dev/shm`, and the IOSurfaces that carry each frame from the client's GPU process to its window fall back to memory only one process can see; without `/dev/dri` Mesa cannot use the GPU either. The same directory explains an installer that fails with `random_device got EOF`. Reinstalling does not repair it, because the install's symlink step does not replace an existing directory.

`darling-lol --doctor` reports it under "Darling /dev". The client log also shows `IOSurface: no shared memory under /dev/shm` once per process. With the clients closed:

```sh
sudo rm -rf /usr/local/libexec/darling/dev
sudo ln -s /Volumes/SystemRoot/dev /usr/local/libexec/darling/dev
```

If the installer still stops with `random_device got EOF` after the relink ([issue #432](https://github.com/lucannez64/darling-lol/issues/432)), the prefix holds its own `dev` from the time the link was broken. Darling mounts the prefix over `libexec/darling`, so that directory still hides the link, and `/dev/urandom` reads as an empty file. Outside Darling, the active prefix (`~/.darling` by default, or the path configured with `--set-prefix`) shows only what the guest wrote; Darling never writes a `dev` there itself. The doctor reports the exact path under "Darling /dev". With the clients closed (replacing `~/.darling` with your active prefix if moved):

```sh
sudo rm -rf -- ~/.darling/dev
```

## Task bar shows a generic X11 icon for the Riot and League windows

Each window publishes the icon of its own application bundle as `_NET_WM_ICON`, read from the bundle's `CFBundleIconFile` at run time, as macOS does; nothing is extracted or written to disk. Cocotron used to decode only the classic `.icns` bitmaps, while the Riot Client and League bundles carry modern entries: PNG (`RiotClientServices`) or JPEG 2000 (the `Riot Client` window, `LeagueClientUx` and the game). Those decoded to no image, so KDE, GNOME and other task bars fell back to a generic icon.

PNG entries are decoded by Onyx2D itself. Only JPEG 2000 entries need the host's OpenJPEG (`libopenjp2.so.7`: `libopenjp2-7` on Debian/Ubuntu, `openjpeg2` on Fedora and Arch), loaded through Darling's ELF bridge the first time such an icon is read; FFmpeg already depends on it on these distributions. Without it, a bundle that also carries a PNG or classic bitmap entry still gets that icon, and one with only JPEG 2000 entries keeps the generic icon; nothing else changes. To check a window, run `xprop _NET_WM_ICON` and click it. `not found` only says that the window has no icon property: a missing OpenJPEG is one possible cause, others are a bundle without `CFBundleIconFile`/`CFBundleIconName` or an icon file in a format Onyx2D does not decode. The opt-in `--window-entries` desktop entries described in [SETUP](SETUP.md#named-windows-in-the-gnome-overview-opt-in) still take precedence where a shell matches windows by `StartupWMClass`.

## Language dropdown closes Riot, or client resize leaves a clipped UI

The [report in issue #1](https://github.com/lucannez64/darling-lol/issues/1#issuecomment-6194498757) contains an Electron renderer abort with `Symbol not found: _CTFontDescriptorCreateMatchingFontDescriptors`. CoreText now exports font-descriptor matching and localized-attribute lookup, and enumerates installed font families through fontconfig instead of returning a null stub. Localized lookup currently falls back to canonical font names. The standalone font-list check exercises Chromium's sequence, including mandatory family matching and retained results.

AppKit also left backing-layer geometry at the old size until a coordinate conversion occurred. It now updates that geometry during frame/bounds changes, and invalidates parent transforms before child resize callbacks. Native parent geometry is updated before resizing child windows, whose Y positions depend on the parent's current height. Standalone regressions reproduce both stale-size defects and pass with the corrections. A follow-up test confirmed that the language dropdown is fixed, but League still displays a 1280×720 image inside a 1600×900 window. The geometry regressions alone do not establish a fix for that remaining resize failure.

Rebuild and install the runtime using the [update instructions](SETUP.md#updating-an-existing-runtime), with the game and both clients closed. CoreText is now included in the GPU/runtime installer alongside AppKit; existing installations need this new override too. Until then, a locale can be selected at launch, for example `RCLOL_REGION=BR RCLOL_LOCALE=pt_BR ./scripts/run.sh`.

Live inspection subsequently confirmed a 1600×900 outer League window with both its CoreAnimation child and presentation target still at 1280×720. `NSThemeFrame` selected the last non-menu/toolbar child as the content view. A standalone reproduction showed that an overlay added after the real content received the resize instead. Frame layout now identifies the window's actual content owner (including a containing wrapper), and applies ordinary autoresizing masks to other decorations. A hidden-window regression reproduces the old behavior with an overlay sibling and passes after the fix. The user retested with this build loaded; League still failed to resize. This correction therefore does not resolve the remaining client failure.

The subsequent file trace showed the browser view reaching the new frame size without a renderer resize, and a later shrink left `RenderWidgetHostViewCocoa` at 1600×900 inside 1280×720 parents. Darling's `NSView setFrame:` directly updated geometry without dispatching `setFrameSize:`. [Chromium's Cocoa implementation](https://chromium.googlesource.com/chromium/src/+/114a1ef9e848ccebec516681bcf1786f85b5cbd6/content/browser/renderer_host/render_widget_host_view_mac.mm#2273) explicitly relies on this dispatch to notify the renderer. AppKit now calls the component setters for changed origins/sizes, with a private geometry updater to avoid recursion. A standalone subclass regression failed before this correction (one callback from four size changes) and passes after it (four callbacks, including parent autoresizing in both directions). The user retested with this AppKit build loaded and still saw clipping. Passive inspection then showed the native CoreAnimation child and a published frame at 1600×900, with the presentation target remaining at 1280×720.

The X11 presentation selector also retained a software publisher across popup updates even after the window outgrew its old presentation target. If that publisher switched to a small popup and a different publisher supplied the resized main frame, the selector kept following the popup slot and never resized the presentation child. It now retains that owner only while the old presentation dimensions still match a native target. A two-publisher standalone pixel regression reproduces the black enlarged area on the old backend; the new backend passes 1280×720 → 1600×900 → 1024×576 → 1280×720 with and without the shared-memory transport. After installing this backend locally, the user confirmed that League window resizing works (2026-10-15).

For the AppKit and X11 corrections, exit the game and both clients manually, then use the small update instead of rebuilding the entire runtime:

```sh
python3 scripts/configure.py
python3 build/runtime/tools/build-riot-appkit-runtime.py
python3 build/runtime/tools/build-riot-x11-runtime.py
darling shutdown
sh build/runtime/tools/install-riot-appkit-runtime.sh
sh scripts/run.sh
```

The installer requires the existing per-user AppKit overlay, saves a checksum-named backup under `build/appkit-runtime-backups`, and atomically replaces each binary, including the paired X11 backend. It does not stop processes or change the system SDK. After launch, change League between 1280×720 and 1600×900 and verify both the rendered extent and click alignment.

The installer previously preferred an existing `build/riot-QuartzCore` over its newly built `build/m336-QuartzCore`. It now installs the artifact it just rebuilt, and that builder recompiles all patched compositor and Metal presentation objects. This avoids silently installing an older optional probe build.

If resize clipping recurs, launch with size-only runtime tracing and resize the client manually:

```sh
mkdir -p build
env DARLING_UI_GEOMETRY_TRACE=1 sh scripts/run.sh 2>&1 \
  | rg --line-buffered '^UI_GEOMETRY ' | tee build/ui-geometry.log
```

Change from 1280×720 to 1600×900 and leave the client open at the broken size. AppKit also writes a bounded window/view hierarchy to the guest `/tmp/darling-ui-geometry.log` (host `~/.darling/private/tmp/darling-ui-geometry.log`). Read that file as well as `build/ui-geometry.log`: League redirects stderr, so the terminal capture alone can omit all of its resize events. The traces record window/view classes, identities, dimensions and autoresizing masks, layer scale and IOSurface dimensions at size changes. Tracing is disabled on ordinary launches. It uses the runtime's own geometry setters and surface publisher, with no debugger, client API access or input automation.

The practice-tool exit in the same report remains unresolved: the supplied League client log records the game starting and exiting about two seconds later, but contains no game-process crash reason. These font and resize fixes do not establish a fix for that exit. Further diagnosis needs the game's own log/crash report or stderr from the affected machine.

## Client reports macOS 10.10 and VAN -101

The legacy CarbonCore `Gestalt` implementation read a Darwin kernel release as though it were a macOS product version, then fell through into `gestaltSysArchitecture`, overwriting every result with `gestaltIntel` (10). The standalone probe reproduced `gestalt=10.10.10` even though `kern.osproductversion` was already `14.7`. Version selectors now read that existing product version, return before the architecture case, initialize missing patch versions to zero and implement the documented packed-BCD limits. Null outputs and unknown selectors return errors.

After installing this correction and restarting locally, the client reported macOS 14.7 and the user confirmed that Play became available. Later launches failed again, including a launch without `DARLING_UI_GEOMETRY_TRACE`. The running client was verified to have the corrected CarbonCore binary loaded. Both successful and failed sessions reported macOS 14.7; successful sessions logged `MvgState: 0`, while failed sessions logged `MvgState: 5`, despite `MvgInit` and `MvgRegisterLogin` returning zero in both. These state values are observations, not a diagnosis of their undocumented meaning. The version correction is therefore insufficient to resolve VAN -101, and tracing is not required to reproduce the failure. Entering a match remains unverified. [Riot describes VAN -101](https://support.riotgames.com/en-us/riot/performance/error-van--101) as an unsupported system configuration and recommends a supported operating system or a support ticket with logs. No verified Darling compatibility fix for this failure is available in this snapshot. A temporary test rollback of commit `ac4a832` restores `proc_listpids` returning `ENOTSUP`; it was followed by both a successful launch and another VAN failure, so it has not established that commit as the cause. Tracing was enabled on the latter launch; its contribution remains unproven.

Build the small update with `python3 build/runtime/tools/build-riot-carboncore-runtime.py`. After manually exiting the game and both clients:

```sh
darling shutdown
sh build/runtime/tools/install-riot-carboncore-runtime.sh
sh scripts/run.sh
```

The installer adds a CarbonCore framework override and the matching absolute CoreServices subframework binary in the guest prefix, with checksum-named backups in `build/carboncore-runtime-backups`. It does not modify the SDK or restart processes. Both forms are needed because framework lookup and explicit subframework loading can take different paths. Ordinary full runtime installation includes this update too.

## `LOLSIGFAIL … addr=0x143` every 10 seconds

`iokitd` crashed in host glibc's `pthread_mutex_lock` and launchd restarted it every 10 seconds. It called `eglGetDisplay()` with an Xlib display, so Mesa picked the platform from `EGL_PLATFORM`. Wayland sessions often set that to `wayland`, and the first `darling` command passes its environment to every guest service, including `iokitd`. `scripts/run.sh` sets `EGL_PLATFORM=x11` and was unaffected, but `darling shell` from a Wayland terminal (including the one in `scripts/install-runtime.sh`) started the loop. `iokitd` now requests the X11 platform explicitly. The fix is part of the base install (`sudo cmake --install`); until then, start Darling with `EGL_PLATFORM=x11`.

## `iokitd` restarts when the X display is not accessible

`DISPLAY` can name an X server that rejects the connection, which is what an unset or stale `XAUTHORITY` does on a server, over SSH, or in a `sudo` session that dropped the cookie. `iokitd` opens `DISPLAY` and then falls back to `:0`, so the display is missing only when both fail. Previously it still called into EGL with a null display, so the process faulted and launchd restarted it in a loop while `/tmp/lolsig.log` filled with frames ([#140](https://github.com/lucannez64/darling-lol/issues/140)).

`iokitd` now checks the display before EGL. When neither `DISPLAY` nor the `:0` fallback can be opened it prints one line (`iokitd: cannot open X display … or its :0 fallback; X11 surface acceleration disabled`) and keeps running, so `darling shell` starts instead of crash-looping. Surfaces then fail with `KERN_FAILURE`, which means the guest has no GPU rendering: export a cookie the user running Darling can read and start again, for example:

```sh
export XAUTHORITY=/run/user/$(id -u)/xauth
# or, from a server install that keeps its cookie elsewhere:
XAUTHORITY=$(ls /var/run/sddm/* | head -1) DISPLAY=:0 EGL_PLATFORM=x11 darling shell echo hola
```

`bash tools/env-check.sh` now probes the display with `xdpyinfo` in the environment Darling inherits, tries the `:0` fallback that `iokitd` uses, and warns only when both fail. That check is advisory: without X11/EGL the runtime still boots, but the game cannot render.

## Blocky video or flickering startup logo

The first dynamically resolved GL call could lose floating-point arguments during ELF symbol lookup. Chromium's linear sampler request then failed and left nearest sampling. The generated resolver now preserves those registers. Install both the rebuilt native `libGL.dylib` in `RuntimeLibraries` and the OpenGL framework's library copy using the paired runtime installer; the framework alone is insufficient.

A separate multi-window path stopped the active async presenter when another differently sized surface was drawn in the same context. Such surfaces now use readback without stopping it. Native regressions cover both fixes; user confirmation of the startup splash remains pending. See [testing](TESTING.md) for the first-call sampler and interleaved-window probes.

## Build fails on a new compiler or runs out of memory

- **objc4 debug macro mismatch:** use the empty build type from `scripts/build.sh`, rather than `Release`/`NDEBUG`.
- **OpenDirectory 32-bit ivar errors:** keep `TARGET_i386=OFF`; the supported client is x86-64.
- **Undefined empty Objective-C collection symbols:** retain the patched macOS 10.15 Objective-C runtime code generation.
- **LLVM branch opcode errors:** retain the Indium LLVM 22/23 compatibility patch; do not replace its branch handling with an unconditional version-specific opcode.
- **Scalar float errors or opcode 71 after updating:** `Unsupported LLVM value: float 0.000000e+00` (also `1.000000e+00`) and `Unhandled instruction opcode: 71` can result from compiling Iridium with LLVM 22 headers and loading LLVM 23. The LLVM C API changed enum values between those majors. The build now selects headers and the shared library together; initialization rejects a mismatched major with `Iridium LLVM version mismatch`. Close the game and both clients, then run `git pull` and `./scripts/update.sh` to rebuild and reinstall both the base runtime and per-user overrides. If the same errors persist, include the update's `Iridium LLVM headers:` line and a newly generated `metal-errors.log` with the report.
- **Every game shader fails to compile on LLVM 23** (r3dlog full of `Failed to compile shader`, then `Material Missing Pipeline` and a crash before the loading screen; `/tmp/metal-errors.log` shows `Unsupported LLVM value: <3 x float> zeroinitializer`): LLVM 23 represents vector splats as vector-typed `ConstantFP`/`ConstantInt`, which Iridium did not translate. Indium now splats them itself. Rebuild and reinstall the Metal/Indium pair ([setup](SETUP.md#metal-and-indium-overlays)). The offline check `python3 tools/build-riot-air-check.py --native` translates shader libraries without the game.
- **Build process killed:** lower parallelism, for example `JOBS=2 ./scripts/build.sh` or `--parallel 1` for an incremental component build.
- **Incremental helper cannot find `flags.make` or `link.txt`:** use Unix Makefiles, not Ninja.
- **Prebuilt Swift file contains Git LFS pointer text:** install Git LFS and fetch the original upstream assets; pointer text is not a usable library.
- **Submodule fetch stops with no output right after `src/external/sqlite`:** the next submodule is `src/external/swift`, whose pinned `.lfsconfig` points at the retired `git-lfs.darlinghq.org`. The checkout is blocked on that host, not on sqlite. `prepare.py` redirects that submodule's LFS requests to GitHub. To finish a fetch that was interrupted before any patches were applied, run `git -C build/darling-src -c lfs.url=https://github.com/darlinghq/darling-swift.git/info/lfs submodule update --init --recursive --progress`, then re-run `./scripts/build.sh`. Do not run that submodule update once `prepare.py` has applied patches: it resets every submodule working tree to the pinned revision and discards the patches.

## Checkout moved to another path or account

`build/config.json`, the generated helpers and the CMake cache record absolute paths, so a checkout that was moved (for example from `/root/darling-lol` to `/home/<user>/darling-lol`, or renamed while staying in the same account) keeps pointing at the old location ([issue #142](https://github.com/lucannez64/darling-lol/issues/142)). `scripts/configure.py` now repairs the parts it owns and reports the rest on stderr:

- **Prefix:** a saved prefix that was exactly `<previous home>/.darling` follows the new host home. A prefix you chose yourself is kept, and a prefix inside the previous home prints a reminder to pass `--prefix` explicitly.
- **`build/runtime/build`:** recreated as a relative link, so it survives later moves. An absolute or dangling leftover is replaced; a real directory at that path is reported and left untouched.
- **CMake cache:** a `build/darling-src/build/CMakeCache.txt` whose `CMAKE_HOME_DIRECTORY` names a different checkout is reported, together with the path to remove. It is never deleted automatically because it can hold local build state.

After moving a checkout, run:

```sh
python3 scripts/configure.py
```

If the warning names another source directory, the cache still holds object files and dependency lists for the old path, and the build fails with `Permission denied` or `No such file or directory` against it. Remove it and rebuild (as the same user that owns the checkout):

```sh
rm -rf build/darling-src/build
./scripts/build.sh
```

A checkout reached through a symlink (for example `~/dev` pointing at `~/Development`) is not a move: `scripts/build.sh` configures CMake with the checkout's physical path however it was started. It used the path it was reached through, and CMake writes that into every target's flags, so building once through the symlink and once without recompiled everything. The first build after this change does that one last time if the existing cache holds the symlinked path.

Patches are rendered at `scripts/prepare.py` time, so `@PROJECT_ROOT@` in a patched file keeps the old path until it runs again. `./scripts/build.sh` and `./scripts/update.sh` both do that; do not run `prepare.py` by hand while the checkout has other edits in `build/darling-src`, because it refuses rather than resetting them.

The opt-in RenderDoc capture bridge (`RCLOL_RENDERDOC_CAPTURE=1`) is a developer diagnostic, not part of the installer. It expects `build/renderdoc/capture-bridge.so` and a RenderDoc build under `build/renderdoc/`, and neither setup script creates them. Without those files the capture is skipped and the game runs normally; the absolute path baked into the Indium patch is refreshed by the same `prepare.py` run.

## launchd crashes at boot after changing compiler flags

`darling shell` fails with `Error connecting to shellspawn` and `/tmp/lolsig.log` shows `LOLSIGFAIL pid=1 sig=11 code=1 addr=0x0` in `memmove`, called from `snprintf` in libkqueue's `epoll_event_dump`. The binaries were tuned for AMD Zen: clang 23 with `-mtune=znver*` (also selected by `-march=native` or `-mtune=native` on Zen) loads a thread-local variable's descriptor into a register other than `%rdi`, but dyld's `tlv_get_addr` reads `%rdi`, so every `__thread` and `thread_local` access returns NULL. Rebuild with `-mtune=generic` (the default in `scripts/build.sh` and the overlay builders), and check any binary with:

```sh
python3 tools/check-darwin-tlv-calls.py <binary>...
```

It prints each thread-local access that calls its thunk without the descriptor in `%rdi` and exits 1. A plain `darling shell` boot does not load the `RuntimeLibraries` overlays; to boot the way the launcher does, run `env DYLD_LIBRARY_PATH=/Users/<user>/RuntimeLibraries DYLD_FRAMEWORK_PATH=/Users/<user>/RuntimeFrameworks darling shell /usr/bin/true`.

## Base install refuses to continue while Darling is not running

`sudo cmake --install` prints `Darling currently running for <user>, shutting it down...` several times and then `Darling launchd PID … remains alive after shutdown`. A guest launchd outlived its darlingserver, so `darling shutdown` sees no container to stop. Automatic cleanup by process name is disabled because guest names and UIDs do not prove prefix ownership (killing by name risks terminating an active launchd from an unrelated prefix or session). The launcher supervisor stops such leftovers when the session ends through `Ctrl+C`, a closed terminal or a normal client exit. If setup is already blocked, shut down the original Darling session from its own namespace (`darling shutdown`), or inspect the leftover PID under `/proc/<PID>` before terminating it manually.

## Lower fight FPS than Windows

The game code itself runs natively under Darling: the x86-64 slice of the universal binary executes unchanged, picks its instruction-set paths with `cpuid` on the real CPU, and sizes its worker pool from the real logical CPU count. What differs from Windows is the path around it. Every Metal call goes through Objective-C, the Metal wrapper, Indium and Vulkan instead of a native Direct3D driver, and kernel services go through the emulation and darlingserver. In an ARAM fight the game's own code now takes most of a frame; see [status](STATUS.md#game-fps-2026-10-1314) for measurements.

If FPS drops back towards the 10-13 morning numbers (75–85 on Hexgate):

1. Make sure the current kernel library, Metal and Indium overlays are installed and active: exit the game and both clients, then `darling shutdown` and `sh scripts/run.sh` ([setup](SETUP.md#game-process-switches)).
2. Check the game's line in `/tmp/rclol-game-decisions.log`: it should read `local_semaphores=1` and `core_isolation=0`. No `/tmp/rclol-no-local-*` file should exist unless you created it on purpose.
3. A server wait above about 0.5 ms per frame means one of the local paths is off. A runqueue wait above a few percent on the main thread means the CPU is oversubscribed, for example by `/tmp/rclol-core-isolation` or background load.

Compare matches on the same map: Bilgewater runs a few percent below Hexgate.

On Hyprland, also check that direct scanout is off (`hyprctl getoption render:direct_scanout` prints `int: 0`). The first match with it off ran about 16 FPS faster than the previous one on the same build; see the next section.

On the NVIDIA proprietary driver, check the submit worker's kernel time: a thread of the game process spending most of its time in the kernel (`/proc/<pid>/task/<tid>/stat` system time, or `perf trace -s -p <pid>`) points at driver calls. Each `vkQueueSubmit2` and each CPU-side `vkSignalSemaphore` is an RM control ioctl (command `0xc020462a`) that queues on a driver-wide lock. Before 2026-10-18 every command buffer signalled the event loop's wake-up semaphore, ~25 times per frame; with lazy wake-ups (default) and a 5 ms batch window (`/tmp/metal-submit-batch-us` = `5000`, `/tmp/metal-submit-batch-max` = `64`) an RTX 4090 ran at 206–552 FPS against 91–147 FPS with `/tmp/metal-no-lazy-wakeup`, in alternating 20 s phases of one match (the later phases with wake-ups on were capped at 240 FPS) (see [setup](SETUP.md#metal-and-indium-overlays)).

The NVIDIA performance figures above were reported on an earlier runtime base;
they have not been remeasured after integration with current `main`. On `bcb3245` an RTX 5060 Laptop reported ~200–215 FPS in Practice Tool ([#53](https://github.com/lucannez64/darling-lol/issues/53)). On a hybrid laptop, check the GPU mode first: PRIME render offload measured at less than half the frame rate of the MUX's discrete-only mode ([hybrid graphics](#prime-render-offload-halves-the-frame-rate)).

Also on NVIDIA, check the CPU that takes the GPU interrupt. `/proc/interrupts` shows which one on its `nvidia` line; read that CPU's `hi` share in `top` (press `1` for per-CPU lines) or the sixth value of its line in `/proc/stat`. A CPU that spends most of a match in hard interrupts means the handler's list of semaphore listeners has grown with the textures loaded. Since 2026-11-24 NVIDIA devices run without texture timelines for that reason, and `/tmp/metal-texture-timelines` brings them back for a comparison ([setup](SETUP.md#game-process-switches)).

On a hybrid Intel CPU (12th generation and later), check where the game's main
thread runs. In a Swiftplay match on an i9-12900KF (2026-11-26) it spent 24% of
100 samples on efficiency cores and visited 21 of the 24 CPUs, while Windows keeps
a foreground game on the performance cores. `RCLOL_GAME_PCORE_AFFINITY=1` has the
session supervisor pin every game thread to the performance cores the kernel lists
in `/sys/devices/cpu_core/cpus` when the game starts; the clients keep every core.
On a CPU without that file it logs that it has nothing to pin. Its FPS effect has
not been measured over a whole match yet.

## GameMode is used but changes nothing ("Not authorized")

`scripts/run.sh` starts the launcher under `gamemoderun` whenever it is installed (`RCLOL_GAMEMODE=auto`). gamemoded then switches the CPU governor and disables the split-lock mitigation through `pkexec` helpers. GameMode's own polkit policy denies those helpers even to the active session (`allow_active` is `no`), and its `gamemode.rules` allows them only for a privileged group, `gamemode` by default (as packaged on Ubuntu 26.04). The doctor check looks for that rule in `/etc/polkit-1/rules.d` and `/usr/share/polkit-1/rules.d`. A user outside that group gets, in `journalctl --user -u gamemoded`:

```
Error executing command as another user: Not authorized
ERROR: Failed to update cpu governor policy
ERROR: Failed to update split_lock_mitigate
```

The game still runs under GameMode, but none of those changes happen. `darling-lol --doctor` (or `python3 tools/doctor.py`) reports it as the GameMode check. Fix it once:

```sh
sudo usermod -aG gamemode "$USER"   # then log out and back in
```

or set `RCLOL_GAMEMODE=0` to run without GameMode. The `LD_PRELOAD cannot be preloaded` line for `libgamemodeauto.so.0` in `build/desktop-launch.log` is unrelated: processes inside the Darling namespace cannot see the host library path, and GameMode registers the host launcher processes instead.

## Clients use CPU the game needs

The Riot Client and the League client keep compositing and decoding video while the
game runs. On a CPU with few cores this competes with the game.

| Variable | Effect |
|---|---|
| `RCLOL_CLIENT_REFRESH_HZ=<1-1000>` | display rate the clients pace their display link, GL presenter and Metal presents to. The game ignores it and keeps `RCLOL_REFRESH_HZ`, the display rate the launcher detects. `30` roughly halved the Riot Client's video decode load on a 4-core i5-3470. Default: capped at `60` when `RCLOL_REFRESH_HZ` is above `60` (so high-refresh displays do not drive `LeagueClientUx` at 144–240 Hz and starve Chromium's audio `SyncReader` during heavy UI screens); set `RCLOL_CLIENT_REFRESH_HZ=` (empty) to let the clients follow `RCLOL_REFRESH_HZ` instead. |
| `RCLOL_METAL_PRESENT_PACING=0` | turn off the Metal present admission in the clients. With it on (the default), a client that presents faster than the display rate is held to one present per display tick; the first present after an idle period is not delayed. The game is never paced by it. |

With `RCLOL_GPU_DIRECT_VSYNC=1` the GL presenter follows the real display and does not
apply `RCLOL_CLIENT_REFRESH_HZ`.

Set either one in the environment of `scripts/run.sh`. If a client window animates
unevenly or stops updating after this change, try `RCLOL_METAL_PRESENT_PACING=0`
first and report which client it was.

## darlingserver message loop and idle-wait switches

darlingserver runs its message loop on io_uring when the build target's kernel
headers provide what it uses (checked by CMake; no liburing needed) and the
running kernel allows it. One thread receives every call, runs the microthreads
and sends every reply, with one `io_uring_enter` per pass; replies go out as a
linked chain, and a full socket sends the rest of the chain again in order. The
server prints `darlingserver: using the io_uring message loop` at start, or why
it uses the epoll loop instead.

| Variable | Effect |
|---|---|
| `DSERVER_IO_URING=0` | use the previous epoll loop and worker thread |
| `DSERVER_PCORE_AFFINITY=1` | keep the server's threads on the performance cores of a hybrid Intel CPU |
| `RCLOL_GAME_PCORE_AFFINITY=1` | keep the League game's threads on the performance cores of a hybrid Intel CPU; the session supervisor pins each game thread when it appears and leaves the clients alone |
| `DSERVER_CALL_STATS=<file>` | every 5 s, append request counts per call, per thread, and (`kinds:` blocks) per message id, wait type, timer distance and busiest object; costs a few percent of one core and a short stall of the loop per flush, so not for normal play |

AppKit retains the port wait already shipped on main (`RCLOL_APPKIT_PORT_WAIT=0`
restores polling). Its latency and wake-up probes are described in [testing](TESTING.md).

## NVIDIA

With the window visual and compositor draw buffer fixes (#22) and the RPC socket fix (#25), the game renders and runs on these NVIDIA GPUs:

| GPU | Driver | Report | Result |
|---|---|---|---|
| GTX 1060 6GB | 580.178.04 | [below](#nvidia-580-pascal-and-older-black-game-window) | client and tutorial |
| RTX 2070 SUPER | 615.78, proprietary | [#55](https://github.com/lucannez64/darling-lol/issues/55) | tutorials, Co-op vs AI, Swiftplay and Draft games; no crashes |
| RTX 3060 | 615.71 | [below](#nvidia-resize-signals-cpu-readback-and-completion-latency) | custom matches through CPU readback |
| RTX 5060 Laptop | 615.71.09, open modules | [#53](https://github.com/lucannez64/darling-lol/issues/53) | Practice Tool at ~200–215 FPS on `bcb3245`; MUX set to discrete, PRIME variables set |
| RTX 5070 | 615.78.08, open modules | [#69](https://github.com/lucannez64/darling-lol/issues/69) | tutorial |

If the game window stays black on NVIDIA, check `metal-device.log` as described in [Check which GPU rendered](#check-which-gpu-rendered).

If a match ends with `NVRM: Xid … 31 … MMU Fault` and 5 s frames ([#252](https://github.com/lucannez64/darling-lol/issues/252)), run one match with `INDIUM_POISON_FREED_MAPPINGS=1 ./scripts/run.sh` (or `darling shell touch /tmp/metal-poison-freed-mappings` before launching; works on AMD too): every resource gets its own allocation, a CPU write to freed Indium memory then crashes at that address instead of passing silently while the address stays reserved, and the guest `/tmp/indium-poison.log` lists each freed mapping with the code that created it, recycled handles, and semaphore destroys deferred because a signal was still pending. The crash is not guaranteed: a freed mapping logged `NOT-reserved` (the reservation failed) is not protected, and only the newest 16384 reservations are kept, so a match without a crash does not rule out a lifetime bug; check the log for `reserved-no-access` versus `NOT-reserved`. It is slower; do not keep it on.

On an RTX 3060 with driver 615.78.08, a practice game rejected a Metal
constant vertex layout (`stepFunction=Constant`, `stepRate=0`). Indium now
maps this layout to a zero-stride Vulkan vertex binding, so every vertex reads
the same element. That stopped the immediate failure, but the window remained
black: the game repeatedly queried vertex attributes and received `nil`, and
the vertex streams used by the shader were not bound. Iridium now preserves the
AIR vertex-input names, indices and types, and Metal exposes them through
`vertexAttributes` and `stageInputAttributes`. The reporter confirmed that
the practice game renders after installing both changes. A separate warning
about an unbound constant buffer at slot 29 remains and needs investigation;
this successful observation does not establish that every scene works.

### NVIDIA in Toolbox

In a Toolbox container the NVIDIA userspace driver can exist only on the host
side, under `/run/host/usr`. The privileged `darling` executable drops
`LD_LIBRARY_PATH`, so EGL manifests that name the library without a path do
not load there: OpenGL falls back to Mesa `llvmpipe` while Vulkan runs on the
NVIDIA GPU, and League aborts on the loading screen when the drawable import
fails (`0x505`, [issue #361](https://github.com/lucannez64/darling-lol/issues/361)).

When `/run/.toolboxenv` exists, every DRM card is NVIDIA and the container has
no NVIDIA EGL manifest and library of its own, the launcher writes manifests
with absolute library paths to `$XDG_RUNTIME_DIR/darling-lol-nvidia-egl/` and
exports `__EGL_VENDOR_LIBRARY_FILENAMES` (for `libEGL_nvidia.so.0`) and
`__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES` (for the `libnvidia-egl-wayland`,
`-xcb` and `-xlib` platform libraries it finds). It looks in `usr/lib64`,
`usr/lib/x86_64-linux-gnu` and `usr/lib` of the container first, then of
`/run/host`. The platform list replaces the system one, so it is exported
only when an xcb or xlib platform library was found. When the container has
no NVIDIA Vulkan ICD, the host's 64-bit
`/run/host/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json` (or
`nvidia_icd.json`) is pinned as well, so Vulkan and OpenGL stay on the same
GPU; a 32-bit `nvidia_icd.i686.json` is never pinned.

The manifests only fix where the first library is found. NVIDIA's own
libraries (`libEGL_nvidia.so.0` and the Vulkan ICD's `libGLX_nvidia.so.0`)
load their other NVIDIA libraries by bare name, and the darling executable
drops `LD_LIBRARY_PATH`, so a driver that exists only under `/run/host` is
not enough: install the NVIDIA userspace libraries of the host's exact driver
version inside the container as well. Setting any of
`__EGL_VENDOR_LIBRARY_FILENAMES`, `__EGL_VENDOR_LIBRARY_DIRS`,
`__EGL_EXTERNAL_PLATFORM_CONFIG_FILENAMES` or
`__EGL_EXTERNAL_PLATFORM_CONFIG_DIRS` turns the EGL part off, and
`VK_ICD_FILENAMES` or `VK_DRIVER_FILES` the Vulkan part. `darling-lol --doctor`
reports, under "Toolbox NVIDIA EGL", whether the vendor library was found in
the container (with or without its own manifest), only on the host side, or
not at all. Check the result with the `presenting GL` line described in
[Vulkan device or ICD selection](#vulkan-device-or-icd-selection).

`--toolbox` does not force Distrobox: the installer uses Toolbx when it is
installed, even if Distrobox is available too, and falls back to Distrobox
only when Toolbx is missing or `toolbox` is a different tool (see
[Toolbox install fails on openSUSE or with an incompatible `toolbox` command](#toolbox-install-fails-on-opensuse-or-with-an-incompatible-toolbox-command)).
The rest of this section applies to Distrobox-backed installs only
(`build/toolbox-backend` contains `distrobox`).

On a host with an NVIDIA GPU, a Distrobox-backed install creates its container
with `distrobox create --nvidia`, which mounts the host's NVIDIA userspace
libraries into the container. Without it the container has only Mesa and the
Riot Client stops on its first window with
`Failed to create GL context, CGL error 10017`. A Distrobox container created
earlier without `--nvidia` is reused as it is: remove it
(`podman rm -f darling-lol`) and run the installer again, or create it yourself
with
`distrobox create --nvidia --name darling-lol --image registry.fedoraproject.org/fedora-toolbox:44`
first.

In a Distrobox container, `--nvidia` mounts `libnvidia-egl-xcb.so.1` and `libnvidia-egl-xlib.so.1` but
not their `20_nvidia_xcb.json` and `20_nvidia_xlib.json` platform manifests.
EGL then cannot use the NVIDIA driver on the game's X11 window, OpenGL falls
back to `llvmpipe`, the `presenting GL` line reports `MISMATCH`, and the game
closes on a black loading screen. When the container has its own NVIDIA
vendor manifest but no xcb or xlib platform manifest while an egl-x11 library
exists, the launcher writes the same private manifests described above.

## Vulkan device or ICD selection

The Metal wrapper renders with Vulkan and hands each frame to an OpenGL (EGL)
context. If the machine has more than one Vulkan ICD, or a software Vulkan
device such as lavapipe, the loader can enumerate a device that does not match
the presenting GPU. The client may then stop with a Metal device or version
error even though the runtime built correctly ([#127](https://github.com/lucannez64/darling-lol/issues/127)).

Check what the loader reports and what Metal selected:

```sh
ls -l /usr/share/vulkan/icd.d/
vulkaninfo --summary
```

The device log is opt-in and append-only. With the game and both clients closed,
clear the old log and enable logging for one reproduction:

```sh
rm -f "${DPREFIX:-$HOME/.darling}/private/tmp/metal-device.log"
DARLING_METAL_DEVICE_LOG=1 sh scripts/run.sh
```

After reproducing, inspect the `physical`, `selected` and `presenting` lines
for the same process ID:

```sh
grep -E 'physical name|selected name|presenting GL' "${DPREFIX:-$HOME/.darling}/private/tmp/metal-device.log"
```

If the selected device is wrong, restrict Vulkan to the intended driver's ICD:

```sh
DARLING_METAL_DEVICE_LOG=1 VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/radeon_icd.x86_64.json sh scripts/run.sh
```

The filename is distribution and driver specific (`radeon_icd.x86_64.json`,
`nvidia_icd.json` and `intel_icd.x86_64.json` are common). Choose the JSON for
the GPU you want, and set this per launch; do not install it globally in a shell
profile. `VK_ICD_FILENAMES` changes the Vulkan side only. If the log reports
`MISMATCH`, the presenting OpenGL context is on another GPU; use the PRIME or
EGL variables in [hybrid graphics](#hybrid-graphics-laptops-amdintel-igpu--nvidia)
as well. If `physical name` shows `llvmpipe` or another CPU device, select the
hardware ICD or enable [`/tmp/metal-skip-cpu-devices`](SETUP.md#metal-and-indium-overlays).

This workaround selects an ICD/driver, which can expose several physical GPUs.
It does not guarantee a particular GPU or a match with the OpenGL presenting
GPU, and it does not make unsupported Metal features available. Include the `physical`, `selected` and `presenting` lines from
`metal-device.log` when reporting the failure.

## Hybrid graphics laptops (AMD/Intel iGPU + NVIDIA)

Metal renders with Vulkan, and each finished frame is handed to an OpenGL (EGL) context that presents it. The hand-off uses opaque file descriptors, which only work when Vulkan and OpenGL run on the same GPU. Indium takes the first Vulkan device the loader lists, and on a hybrid laptop both that device and the EGL context are normally the integrated GPU, so the discrete GPU stays idle. A report in [issue #3](https://github.com/lucannez64/darling-lol/issues/3) (Ryzen 9 5900HS, RTX 3060 Laptop) measured 60-70 FPS in ARAM on the integrated GPU; on the NVIDIA GPU the game showed a black screen, since fixed (see [NVIDIA](#nvidia)).

### Run on the discrete GPU

Start the launcher with PRIME render offload so that both Vulkan and OpenGL move to the NVIDIA GPU:

```sh
prime-run sh scripts/run.sh
```

`prime-run` sets `__NV_PRIME_RENDER_OFFLOAD=1`, `__VK_LAYER_NV_optimus=NVIDIA_only` and `__GLX_VENDOR_LIBRARY_NAME=nvidia`. `darling` copies the caller's environment into the guest, and guest processes inherit it; whether the Riot client passes all of it to the game has not been checked; the log below shows the result. Darling's OpenGL uses EGL, so if the log below still shows the integrated GPU as the presenting renderer, also set `__EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/10_nvidia.json`. On two Mesa GPUs, `DRI_PRIME=1` does the same. The RTX 5060 Laptop in [#53](https://github.com/lucannez64/darling-lol/issues/53) rendered with all four variables set:

```sh
__NV_PRIME_RENDER_OFFLOAD=1 __VK_LAYER_NV_optimus=NVIDIA_only __GLX_VENDOR_LIBRARY_NAME=nvidia \
__EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/10_nvidia.json sh scripts/run.sh
```

The guest file `/tmp/metal-gpu` (a device index or part of its name, for example `nvidia`) moves only the Vulkan side. Use it for diagnosis: on its own it splits the two sides across GPUs, and frames cannot be presented.

### PRIME render offload halves the frame rate

PRIME render offload works, but it costs frames: the NVIDIA GPU renders, the integrated GPU drives the panel, and every
frame is handed across before it can be shown. On a laptop with a MUX switch, setting the firmware's GPU mode to
discrete only (NVIDIA drives the panel) avoids that hand-off.

Measured on 2026-11-16 on an Alienware m16 R2 (Core Ultra 9 185H, RTX 4070 Laptop, driver 620.70.06, openSUSE
Tumbleweed, kernel 7.3.3, GNOME on Wayland with Xwayland 24.1.14, 1920×1080 at 320 Hz). Practice Tool, the same jungle
route, borderless, frame cap and VSync off. One match per row, so treat the numbers as indicative:

| | hybrid, PRIME offload | discrete only (MUX) |
|---|---|---|
| average FPS (whole match) | 122.7 | 284.5 |
| frame time p50 / p99 | 7.1 / 16.6 ms | 3.1 / 6.2 ms |
| `eglSwapBuffers` in the present block, p50 | 2.31 ms | 0.05 ms |
| whole present block (composite + swap), p50 | 3.46 ms | 0.53 ms |
| game main thread | 49% running; waiting 25% in `drm_syncobj_array_wait_timeout`, 17% in `os_acquire_rwlock_write` (NVIDIA kernel module) | 84% running |
| NVIDIA GPU busy | 34% | 35% |

The present block runs on the game's main thread, and in every captured frame the game started its next frame only
after the swap had returned, so the swap's wait came straight off the frame rate. With offload the GPU is mostly idle and
no CPU thread is saturated; in discrete-only mode the main thread becomes the limit. Fullscreen and borderless gave the
same result with offload (122.3 and 122.7 FPS). A native EGL program with the same per-frame calls and a 1080p composite
swapped in 0.02 ms under PRIME offload on the same machine, so the cost appears only with Darling's present path; why
is not known yet. The RTX 5060 Laptop result in [#53](https://github.com/lucannez64/darling-lol/issues/53) was also
taken with the MUX set to discrete.

Measured with Indium's existing diagnostics: `/tmp/metal-debug-waits`, `/tmp/metal-frame-interval-capture` (worker and
present timestamps in `/tmp/metal-frame-intervals.csv` and `/tmp/metal-present-intervals*.csv`) and the per-1024-frame
lines of `/tmp/indium-submit-stats.log`, plus the host's `/proc/<pid>/task/<tid>/wchan` sampled about 500 times a second.

In discrete-only mode the NVIDIA GPU is the default, so launch without PRIME offload. `switcherooctl` numbers the GPUs
by default first: with the NVIDIA GPU as default it becomes device 0, and `switcherooctl launch -g 1` then selects the
integrated GPU, including `VK_LOADER_DRIVERS_SELECT=*intel*`, while `__EGL_VENDOR_LIBRARY_FILENAMES` still forces
NVIDIA's EGL, which splits Vulkan and OpenGL across GPUs. Pick the device by its `Discrete: yes` line rather than by
index, or check the result with `DARLING_METAL_DEVICE_LOG=1` as described below.

### Check which GPU rendered

With `DARLING_METAL_DEVICE_LOG=1` in the launcher environment, each process that uses Metal appends to guest `/tmp/metal-device.log` (host `~/.darling/private/tmp/metal-device.log`): every Vulkan device the loader reported, the selected one and why, and the renderer of the presenting OpenGL context with both device UUIDs. The log is off by default because the guest can read it and it names the host GPU:

```
[MetalDevice] pid=… physical name="NVIDIA GeForce RTX 3060 Laptop GPU" type=discrete vendorID=0x10de … supported=yes
[MetalDevice] pid=… selected name="NVIDIA GeForce RTX 3060 Laptop GPU" type=discrete … reason=loader-first
[MetalDevice] pid=… created VkDevice for 1 of 1 supported device(s) (selected only)
[MetalDevice] pid=… presenting GL renderer="…" vendor="NVIDIA Corporation" … match=yes
```

`MISMATCH` on the presenting line means Vulkan and OpenGL are on different GPUs. `match=unknown` means the OpenGL driver reports no device UUID. Include this file with performance reports.

The log also lists the selected device's memory heaps and types, and one line the first time each kind of resource (`buffer`, `texture`, `drawable`, `drawable-internal`) gets a storage mode and memory type:

```
[MetalDevice] pid=… memory heap=0 size=6144MiB deviceLocal=yes
[MetalDevice] pid=… memory type=0 flags=0x0(none) heap=1
[MetalDevice] pid=… memory alloc kind=texture storage=private typeBits=0x… type=1 flags=0x1(DEVICE_LOCAL) heap=0 heapDeviceLocal=yes firstFit=0 flags=0x0(none) heap=1 heapDeviceLocal=no changed=yes
```

Resources only the GPU uses (`private`, `memoryless`, and drawables, including League's `framebufferOnly`-off ones unless `/tmp/metal-no-drawable-vram` exists) take the first allowed `DEVICE_LOCAL` type. Before 2026-10-16 they took the first allowed type (`firstFit`), which on NVIDIA can be system RAM; `changed=yes` marks where the two differ. `shared` and `managed` resources keep the first host-visible type. On the RX 6600 (RADV) type 0 is `DEVICE_LOCAL`, so nothing changes there.

The first import of a drawable into the presenting OpenGL context, and the first semaphore import, are logged too; later ones only when they fail (at most five):

```
[MetalDevice] pid=… drawable GL import (first) dedicated=yes size=… 1920x1080 memoryType=1 vkTiling=linear glTiling=linear dedicated_error=0x0 import_error=0x0 setup_error=0x0 storage_error=0x0 query_error=0x0 ok
[MetalDevice] pid=… drawable GL semaphore (first) import_error=0x0 wait_error=0x0 ok (checked for the first 600 imports)
```

A non-zero error or `FAILED` means the frames cannot reach the window. Before 2026-10-16 the import did not mark the memory as dedicated, which the extension requires; Mesa ignores it. It was suspected of causing the NVIDIA black screen; the causes found later were the window visual and the draw buffer (#22). An NVIDIA log of 2026-10-16 showed `glTiling=optimal` with `setup_error=0x501 storage_error=0x501 FAILED`: NVIDIA's GL rejects `GL_LINEAR_TILING_EXT`, so the linear Vulkan image could not be imported. Since then the internal image and the GL texture use optimal tiling when `GL_VENDOR` contains NVIDIA (`vkTiling=optimal glTiling=optimal ok` is the expected line); everything else keeps linear. If the game shows a black screen on NVIDIA, report it with this file.

An additional NVIDIA report on `68f816d` showed successful optimal-tiling import but repeated `Metal Device timed out giving us a Drawable to present` messages. Its [presentation trace](https://github.com/lucannez64/darling-lol/issues/3#issuecomment-6214732591) shows all three drawables queued and all three main-thread presentation callbacks running, followed by timeouts with three frames still queued. The compositor only prepared a Metal layer when it was the root layer, skipping nested Metal layers. It now prepares Metal layers throughout the tree. A standalone nested-layer reproduction exhausts the pool before this correction and passes ten presentations with pixel readback after it; the root-layer probe also passes. Issue #3 has since been closed, and the game renders on NVIDIA (see [NVIDIA](#nvidia)).

### NVIDIA resize signals, CPU readback and completion latency

The EGL-compatible window visual, compositor back buffer and collision-safe RPC
socket allocation fixes are already part of the runtime. The remaining NVIDIA
work covers these independent paths:

- A terminal resize can deliver `SIGWINCH` to a native driver thread without a
  Darling RPC socket. The runtime forwards that resize notification to the guest
  main thread; it keeps the existing handling for other signals and faults.
- With `RCLOL_GPU_DIRECT_PRESENT=0`, Chromium frames arrive through CPU readback.
  The local compositor skips non-Metal trees to avoid covering the live client
  with stale cached textures. Mixed trees still prepare and present Metal layers.
- NVIDIA timeline waits can wake late after GPU completion. Each device now polls
  briefly while completions are pending before blocking: 2000 microseconds by
  default on NVIDIA and zero on other vendors. An idle device blocks immediately.
  The guest file `/tmp/metal-wait-spin-us` overrides the budget when the device is
  created; `0` disables polling. Values are capped at 10000 microseconds and
  malformed values use the vendor default. Restart Darling to change the budget.

The contributor reported custom matches on a single-GPU RTX 3060, driver 615.71,
with sway/Xwayland using CPU readback. The initial polling change improved their
reported rate from about 20 to 27 FPS. Those observations predate the narrowed
integration; they do not establish hybrid-GPU or general NVIDIA support.

### NVIDIA 580 (Pascal and older): black game window

Driver 580 is the last branch for Pascal (GTX 10-series) and older GPUs. With
`__GL_THREADED_OPTIMIZATIONS=1`, this driver with egl-x11 1.0.6 rejects the X11
`EGLDisplay` with `EGL_BAD_DISPLAY` on every thread that has a context current.
The display stays valid on other threads, and `eglReleaseThread()` makes it work
again on the failing one. A small native EGL program outside Darling shows the
same: `eglQueryString(display, EGL_VENDOR)` after `eglMakeCurrent` returns
`NVIDIA` without the variable and fails with `EGL_BAD_DISPLAY` with it.

In the Riot client the main thread loses EGL right after its first window frame;
`CGLCreateContext` then fails with CGL error 10004 and, if another display is
opened, glvnd hands it to Mesa's software renderer, which cannot present the
game's NVIDIA Vulkan frames. The launcher therefore leaves threaded optimizations
off (`__GL_THREADED_OPTIMIZATIONS=0`). Setting the variable to `1` before launch
restores the old behaviour.

Tested on a GTX 1060 6GB with driver 580.178.04 on NixOS, Hyprland and Xwayland:
the client and the tutorial match render on the NVIDIA GPU. Newer drivers were not
retested with the option off.

### Metal device name and memory budget

`MTLDevice` reports the host GPU: its Vulkan name in macOS style (for example
`AMD Radeon RX 6800 XT (RADV NAVI21)` becomes `AMD Radeon RX 6800 XT`) and a working set
(`recommendedMaxWorkingSetSize`) from the GPU's Vulkan memory heaps. Apps size their GPU
allocations from the working set, so only override it to match the card's real memory.
Both can be overridden per launch:

```sh
DARLING_METAL_GPU_NAME='AMD Radeon Pro 5500M' DARLING_METAL_VRAM_MB=4096 ./scripts/run.sh
```

The launcher reads one hardware-presentation file,
`$DPREFIX/private/etc/darling-system.prop` (falling back to the checkout's
`tools/system.prop`). It defaults to `profile=compat`, the MacBookPro16,1
presentation. To report the real host card name and VRAM for one run:

```sh
RCLOL_PLATFORM_PROFILE=host ./scripts/run.sh
```

Or set `profile=host` in the installed `system.prop`. In COMPAT, AMD and NVIDIA
become `AMD Radeon Pro 5500M` and Intel becomes `Intel UHD Graphics 630`, the
MacBookPro16,1's two GPUs; set `compat.gpu.name=host` to keep the real card name
with the rest of the compat profile. NVIDIA-specific runtime tuning keys on the
real Vulkan vendor, not on the reported name.
A device named as the 5500M reports `compat.gpu.vram` (4096 MB by default) as its
working set, and one named as the UHD 630 reports 1536 MB, the shared memory that
model lists for it; `compat.gpu.vram=host` keeps the host's working set for the
5500M. `DARLING_METAL_MAC_GPU_NAME=0` and
`DARLING_METAL_GPU_NAME` remain lower-level per-process overrides.

`registryID` is a non-zero value derived from the card's PCI IDs; iokitd publishes
the matching `IOGraphicsAccelerator2` entry for every host card.

### Host-side checks

These are host settings, not game settings. Run on AC power, and use a performance power profile (`powerprofilesctl set performance`, or `asusctl profile -P Performance` on ASUS laptops). On the tested desktop the game is limited mostly by its own main thread on the CPU, not by the GPU (see [status](STATUS.md#game-fps-2026-10-1314)), so laptop CPU power limits matter as much as the GPU choice.

## Mouse latency despite good FPS

[Issue #10](https://github.com/lucannez64/darling-lol/issues/10) reports mouse latency with FPS comparable to Windows. FPS alone does not measure input-to-display latency, and the report does not yet identify which stage adds the delay.

The X11 backend previously called `XSync` after every cursor-shape update, waiting for an X server reply on the input thread. It now uses `XFlush` to send the change immediately without waiting. This removes an avoidable round trip during cursor updates. A local manual retest on 2026-10-16 found that the mouse problem no longer occurred with VSync enabled. Input-to-display latency has not been measured, and confirmation from the original reporter is still pending. Rebuild and install with `./scripts/update.sh` after exiting the game and both clients.

A later input trace showed League setting the cursor about 190 times and unhiding it about 100 times per second, each time sending the same cursor to the X server. The backend now skips the update when the window already has that cursor. The effect on latency has not been measured.

The backend's relative mouse mode (`CGAssociateMouseAndMouseCursorPosition(false)`) previously warped the pointer to the window center, treated the game's own cursor warps as motion and reported `deltaY` upside down. It now follows macOS: the cursor stays where it is, events carry the physical motion as deltas (positive `deltaY` downwards, also for ordinary motion), the game's warps move the cursor without a delta, and `+[NSEvent mouseLocation]` returns that cursor. On Xwayland a warp takes effect only while the cursor is hidden, so with a visible cursor the pointer is not held in place. `python3 tools/riot-input-offline-check.py` checks the shipped patch on the host without fetching Darling. Add `--xvfb /path/to/Xvfb` to exercise real Xorg protocol on an isolated virtual display; it never uses your desktop display. For Xorg/XLibre (issue #17), relative capture now starts from a fresh `XQueryPointer` snapshot and ignores older queued motion. Warp echoes match both their X request serial and position, so a real motion crossing the anchor cannot be mistaken for an echo. Application warp targets are clipped to the grabbed window in root coordinates, including on a secondary monitor; events, `mouseLocation`, and rewarps share that target. Queued motion before a pending warp does not generate another rewarp. A failed pointer query leaves relative capture suspended, and focus loss releases the grab until the window receives keyboard focus again. Host regression tests cover these paths, but League on the tested Hyprland setup never enters this mode; in-game confirmation on XLibre is still required.

For a manual comparison, keep the scene, FPS cap, display refresh and compositor settings the same. Record whether the delay affects the cursor itself, camera movement, or actions after clicking, and compare the in-game VSync setting on and off. Include the desktop/compositor, X11 or Xwayland session, GPU/driver, monitor refresh and fullscreen/windowed mode in the report. Do not automate game input. The fullscreen cursor-shape problem below is a separate known symptom.

## Click offset grows towards the bottom of the screen

A growing vertical offset has been reported on KDE Plasma/Wayland with Xwayland.
The cause is unconfirmed, including whether it is related to commit `426fb75`.
The borderless fullscreen request has been restored separately; retest alignment
once the game covers the panel.

If it persists, enable the passive input trace before the next manual game launch:

```sh
darling shell touch /tmp/rclol-input-trace
```

The flag is checked once per process, so enable it before launching the game.
During a short manual test, compare clicks near the top, middle and bottom, and
note the direction and approximate size of the error. Include the in-game
resolution and window mode, Plasma's scale setting for each monitor, and the
host output of `xrandr --listmonitors`. Collect the guest log with:

```sh
darling shell cat /tmp/rclol-input-trace.log > rclol-input-trace.log
darling shell rm -f /tmp/rclol-input-trace
```

Removing the flag disables tracing for subsequently started processes. The log
records motion, warps, pointer-position queries and relative-mode transitions;
it can establish whether the relative path is active, but cannot by itself
establish where the game rendered a clicked target. If practical, compare the
same resolution in a smaller window and in borderless fullscreen.

## Cursor stops changing shape in fullscreen

On Hyprland the game's cursor can keep its first shape (for example, it never switches to the attack cursor) until you leave and re-enter fullscreen. Darling sends every change to the X server; what freezes the shape on screen is Hyprland's direct scanout of the fullscreen Xwayland window. Turn it off in `hyprland.conf`:

```
render {
    direct_scanout = 0
}
```

`hyprctl keyword render:direct_scanout 0` applies it until Hyprland restarts.

### Black layer over a running Metal game

The X11 Chromium presenter searches shared Core Animation frame slots by surface size. Native League game windows now bypass that presenter, so a same-size client frame cannot create a presentation child over the game's Metal drawable. This also disables the remote-frame polling timer for the game while preserving Chromium client presentation.

`tools/riot-remote-frame-ownership-check.m` exercises the cached-frame path without creating a display or window. `tools/build-riot-x11-runtime.py` builds this probe. For an unidentified overlay, `python3 tools/trace-riot-windows.py --output build/riot-window-trace.jsonl` passively records Riot/League windows, including unmanaged windows and child stacking, for one hour. It requires the host `python-xlib` package and does not send input.

If a black fullscreen game has only its normal Metal child and becomes visible after removing and restoring fullscreen, inspect the initial fullscreen transition. Automatic fullscreen now requires the window to cover an active monitor, so temporary 1x1 startup windows and ordinary windowed sizes are not promoted. Explicit Cocoa fullscreen requests are preserved for ordinary windows; a game window that keeps the exclusive-fullscreen style but resizes below the monitor now drops EWMH fullscreen instead, so the window, framebuffer and pointer share the requested size. `CGDisplaySetDisplayMode` emulates an exclusive mode change the same way on the X11 backend: the target `NSScreen` reports the mode's frame, so a game that reads `[NSScreen frame]` after the mode change places its own window at the requested size (the native Wayland path keeps scaling into the fullscreen surface). A window that already fills the monitor is also resized directly, but a window the game has not mapped or sized yet is left to the game, and a request for the monitor's own mode never touches it. Because the host mode is not switched, a smaller emulated mode leaves the game window smaller than the monitor and the desktop and panel stay visible around it; that is the emulated mode, not a presentation fault, and the game still renders one framebuffer pixel per window pixel with the pointer in the same coordinate space. While the focused game window keeps the mode's frame, the pointer is confined to it as it is to a window that covers the monitor, so edge panning works and clicks do not reach the desktop around it; leaving the mode, resizing, unmapping or losing focus releases it. `riot-fullscreen-geometry-check` (built by the X11 builder) checks the monitor-coverage policy against active XRandR geometry using only read requests; the next game launch is still required to validate the startup sequence.

### Visible cursor while relative on Xwayland (PR #18)

When Xwayland does not honour warps, the virtual cursor follows real pointer motion and application warps leave it in place. Expected warp echoes are still discarded using their request serial and coordinates. This keeps clicks and camera edge panning aligned with the visible cursor on GNOME/gamescope. The contributor confirmed this path in a gamescope practice-tool session; plain GNOME and NVIDIA still require manual verification.

Recovery requires every matching client to be at least 60 seconds old and a
complete Hyprland window record (`class`, `title`, `mapped`, `hidden`). A second
process scan after window inspection must find the same client identities and
no game. Missing information or shutdown failure leaves normal launch in charge.

## Experimental native Wayland windows (`RCLOL_WAYLAND`)

This opt-in path is experimental (`0` by default); the setup, requirements and
scopes (`game` vs `1`) are in
[setup](SETUP.md#experimental-native-wayland-windows-rclol_wayland). `RCLOL_WAYLAND=game`
moves only the game window and is recommended when you still want
`RCLOL_GPU_DIRECT_PRESENT` and X11 helpers for the clients. `RCLOL_WAYLAND=1`
also moves the League client and Riot Client windows to native Wayland.

### Client windows with `RCLOL_WAYLAND=1`

- Popups, menus and tooltips are Wayland popups positioned relative to their
  window.
- Windows are moved by the compositor: drag the title area.
- When covered on a compositor with `xdg_wm_base` v6+ (`XDG_TOPLEVEL_STATE_SUSPENDED`),
  Wayland client windows report occlusion to AppKit and pause `wl_shm` remote-frame
  uploads until visible again.
- X11 window helpers cannot see Wayland windows and do nothing for them:
  `RCLOL_HIDE_CLIENT_IN_GAME`, `RCLOL_HIDE_RIOT_CLIENT_IN_GAME`,
  `RCLOL_HIDE_LEAGUE_SPLASH`, and the X11 occlusion of client windows. Client
  frames also use CPU readback + `wl_shm` rather than `RCLOL_GPU_DIRECT_PRESENT`.
  The process-based `RCLOL_CLOSE_CLIENT_IN_GAME` helper still works.
- The client-window idle stop (`RCLOL_STOP_AFTER_CLIENT_SECONDS`) still works
  in this scope. X11 cannot list Wayland windows, so each client process holds
  a shared lock on `$XDG_RUNTIME_DIR/darling-lol-wayland-windows-<pid>.lock`
  while it has a window, and the supervisor reads it from `/proc/locks`. Before
  this the idle stop was off, so a closed client kept the old session running
  and the next launch reused it until `darling shutdown`
  ([#436](https://github.com/lucannez64/darling-lol/issues/436)). Without
  `XDG_RUNTIME_DIR` the launcher says so and the idle stop is off again; Ctrl+C
  in the launcher terminal stops the session. A client window drawn with GL
  stays on screen when hidden and keeps the session up.
- GNOME still decides focus. A client cannot take focus by itself (for example
  when a match is found) without a recent user interaction. Expect a "ready"
  notification instead of the client coming to the front.
- If a client misbehaves (missing popups, wrong focus, stuck windows, heavier
  lobby CPU), use `RCLOL_WAYLAND=game` for the game window alone, or
  `RCLOL_WAYLAND=0`, and start again. Include the scope and the symptom in any
  report.

### The game stays on X11

Start with the launcher's first `wayland:` line:

- `wayland: RCLOL_WAYLAND=1 but no Wayland socket at <path>` (or `=game`): the path
  is not a socket. Check `echo "$WAYLAND_DISPLAY" "$XDG_RUNTIME_DIR"` in the terminal
  you launch from. A shell or menu entry without the desktop session variables
  resolves a different path.
- `wayland: RCLOL_WAYLAND=<value> is not 0, 1 or game; treating it as 0`: the
  value is misspelled. Only `0`, `1` and `game` are recognised, and any other value
  is treated as `0`.
- No `wayland:` line: the launcher did not see `RCLOL_WAYLAND=1` or `game`. Shortcut
  entries need it in the entry, for example
  `scripts/create-shortcuts.sh --env RCLOL_WAYLAND=game`.
- The socket line appears but the game still runs on X11: the library may be
  missing. `darling-lol --doctor` reports whether `build/libdarling-wayland.so`
  exists; without it, install the host packages listed in
  [setup](SETUP.md#experimental-native-wayland-windows-rclol_wayland) and
  rebuild the runtime.

Search the launch output and the guest logs for lines that start with
`darling-wayland:`. Those lines come from the guest library. If the socket line
appears and no such line is logged, the game process did not load the library;
include that in the report.

### Known limits

- With `RCLOL_WAYLAND=game` only the game window is native; the Riot Client and
  League client stay on Xwayland. With `RCLOL_WAYLAND=1` the client windows are
  native too, with the limits in the client section above.
- Windowed (titled) game windows and the 512x216 splash may stay on X11.
- GNOME has no tearing control (`wp_tearing_control_manager_v1`), so "VSync off"
  does not behave as it does on X11 there.
- KDE Plasma, Hyprland and sway, AMD/Intel Mesa, hybrid NVIDIA (PRIME) laptops
  and Nix builds are untested.

### Comparing with X11

Make the two runs as alike as you can: the same Practice Tool scene, the same
FPS cap, the same display refresh and the same fullscreen or windowed mode. Do
one run with `RCLOL_WAYLAND` unset and one with `RCLOL_WAYLAND=game` (or `1`),
then record the session type, GPU, driver, compositor and the frame times each
run reports. Do not automate input during either run.

## Variable refresh rate (VRR)

Full-window borderless game layers now use the opaque managed X11 parent
surface for presentation. Previously they swapped an independent child while
the managed parent remained static. Using one surface lets the compositor
track the game's updates for VRR and avoids scanning out an empty parent.
Partial views, titled windows and other applications retain child drawables.
The child fallback retains the compositor-bypass prohibition that prevents
black screens. The fullscreen parent path advertises `_VARIABLE_REFRESH=1`;
leaving fullscreen clears that request. Desktop/driver policy still decides
whether to enable adaptive sync.

With the game and both clients closed, rebuild with `./scripts/update.sh`;
CoreGraphics, QuartzCore and the X11 backend must be updated together. Enable
VRR in the desktop and monitor, and compare the monitor's live refresh reading
to a frame cap below its maximum refresh, initially with VSync off. VRR and
VSync are separate: this change does not implement an in-game frame limiter.
See [the VRR probe and manual checks](TESTING.md#vrr-presentation-regression-46).

Standalone child, parent and nested-parent presentation probes passed locally;
monitor-level VRR and the reporter's in-game behavior still need confirmation.

## VSync and frame caps (#46)

The Metal layer's `displaySyncEnabled` property previously had no effect on
the window swap interval. A game that delegates pacing to VSync could run
uncapped when VSync was enabled. The compositor now applies that property to
the window before swapping, including nested Metal layers and setting changes.
If several Metal layers share a window, any layer requesting VSync enables it
for that window. Other windows retain independent swap settings.

Exit the game and both clients, then run `./scripts/update.sh` to rebuild and
install the QuartzCore and OpenGL changes. Until updated, disable in-game
VSync to use the game's frame cap, as the issue reporter confirmed. Physical
scanout timing still depends on the driver and desktop compositor; the fix
has standalone regression coverage but needs an in-game timing retest.

## Installer aborts on `/proc/<pid>/fdinfo`

[Issue #38](https://github.com/lucannez64/darling-lol/issues/38) reports an
uncaught `ghc::filesystem::filesystem_error` with `Permission denied` on
`/proc/<pid>/fdinfo`. `ghc::filesystem` is a C++ filesystem library, not evidence
that the Riot installer is written in Haskell.

An independent guest/native Vulkan probe reproduced this exact exception with
MangoHud 0.8.4 enabled on 2026-10-18. MangoHud's `GPU_fdinfo::find_fd()` builds
`/proc/<getpid()>/fdinfo` and uses a throwing directory iterator. Inside Darling,
the native library's PID is in the guest PID namespace while its native `/proc`
view can still refer to host processes: the probe's native PID 35 resolved to an
inaccessible host process. The same probe completed Vulkan instance, device and
swapchain creation with MangoHud disabled. This does not establish the cause of
every installer abort; confirmation from the original reporter remains pending.

The normal launcher now unsets `MANGOHUD` and exports `DISABLE_MANGOHUD=1` before
runtime helpers start, including first-time installation. This disables inherited
implicit MangoHud activation for the launched session without changing the host
configuration. Do not wrap the launcher in `mangohud` or explicitly force its
Vulkan layer. Updating these launcher scripts needs no Darling rebuild. For an
older checkout, use:

```sh
env -u MANGOHUD DISABLE_MANGOHUD=1 ./scripts/installer.sh euw
```

Do not run the installer as root or change `/proc` permissions. If it still
fails, include the exception and whether a host overlay was enabled; redact
account tokens from logs.

Upstream source: [MangoHud 0.8.4 fdinfo scan](https://github.com/flightlessmango/MangoHud/blob/v0.8.4/src/gpu_fdinfo.cpp#L9).

## Riot Client 142 fails to launch: Electron 43 frameworks and constant literals

Riot Client 142 (`142.0.1.5150`, Electron 43, Chromium 150) needs two things
Darling did not provide at the time. Either one stops the process in dyld before
the first window, with the client's own crash handler reporting the reason:

```
dyld: Symbol not found: _OBJC_CLASS_$_QLPreviewPanel         (QuickLookUI)
dyld: Symbol not found: _OBJC_CLASS_$_NSConstantIntegerNumber (Foundation)
dyld: Symbol not found: ___NSArray0__struct                  (CoreFoundation)
```

The framed symbols are non-weak imports: the Electron Framework binds them
whether the feature is used or not, so they cannot be left absent
(ScreenCaptureKit and QuickLookThumbnailing are weak imports, and Chromium
disables those features when they are missing).

**Framework stubs.** `tools/build-riot-electron43-frameworks.py` builds and can
install QuickLookUI, MediaPlayer, CoreML, CoreHaptics and Accessibility into the
guest `RuntimeFrameworks` overlay, using the AppKit target's configured flags.
Each source implements only the classes and constants the Electron Framework
binds, with local state and no backing service: a media key does nothing, a
haptic pattern never plays, CoreML refuses to load a model, and the Quick Look
panel is empty.

```sh
python3 tools/build-riot-electron43-frameworks.py --install
python3 tools/build-riot-electron43-frameworks.py \
  --check '/path/to/Riot Client.app/Contents/Frameworks/Electron Framework.framework/Electron Framework'
```

`--check` lists every non-weak import of the given Mach-O that the stubs do not
define and exits non-zero, so a later Electron update surfaces missing symbols as
a build failure instead of a dyld abort. Replacing the stubs with real
implementations would need a window server, a media pipeline and GPU compute;
none of that is in scope here.

**Constant literals.** Clang targeting macOS 11 or newer compiles `@42` and
`@[@"a"]` into statically allocated objects rather than calls. Numbers bind to
`NSConstantIntegerNumber`, `NSConstantDoubleNumber` or `NSConstantFloatNumber`;
collections bind to `NSConstantArray` or `NSConstantDictionary`, and an empty
`@[]`/`@{}` is a reference to the object `__NSArray0__struct` or
`__NSDictionary0__struct`. Darling only had `__NSArray0__`/`__NSDictionary0__`,
so the classes and objects are added by `patches/foundation.patch` and
`patches/corefoundation.patch`.

The instance layouts are exactly what clang emits (see `CGObjCMac.cpp`,
`GenerateConstantNSArray`/`GenerateConstantNSDictionary`), so the classes need no
special magic: they are ordinary `NSArray`, `NSDictionary` and `NSNumber`
subclasses reading their own `_count`/`_objects`/`_encoding`/`_value` fields.
The instances live in the calling image's read-only data for the lifetime of the
process, so `retain`/`release` are no-ops, `copy` returns the same object, and
`dealloc` never runs.

A created number must also compare equal to a literal from either side.
`__NSCFNumber -compare:` used to hand every argument to `CFNumberCompare`, which
reads a CF runtime header; a constant literal has a plain object header, so the
comparison returned an arbitrary order and `[NSNumber numberWithLongLong:42]
isEqualToNumber:@42]` was false while the reverse was true. Non-CF numbers now
compare through the `NSNumber` accessors (double, unsigned or signed as the
encodings require), and the constant classes implement `_reverseCompare:`.

Rebuild and install both overlays, then exit any guest process so the new
libraries are mapped:

```sh
python3 build/runtime/tools/build-riot-corefoundation-runtime.py
python3 build/runtime/tools/build-riot-foundation-runtime.py
python3 tools/install-riot-foundation-runtime.py
sh tools/install-riot-gpu-runtime.sh   # installs build/riot-CoreFoundation
python3 tools/check-riot-constant-literals.py
```

The last command builds `tools/riot-electron43-frameworks/constant-literal-check.m`,
checks that the installed overlay exports the constant classes, and runs the
check inside the guest. It prints one `ok` line per property, then
`PASS constant literals`; a missing class prints the overlay path and the symbol
instead of failing later at a client's launch. The check must run with the
overlay in `DYLD_FRAMEWORK_PATH`, which it sets itself. It is not part of
`scripts/validate.py`: it needs a prepared tree, an installed prefix and a
running Darling.

**Current state.** With the stubs, the constant classes and the AppKit/CoreText
additions above, 142 resolves every dyld import, starts the Electron main
process and renders its UI. Its local page load used to fail with
`ERR_NETWORK_CHANGED`; the cause was the BSD syscall return register, described
below. With that fix the page loads, the client's config RPC answers, and the
login window appears. Everything after sign-in and League patching is still
untested. 141 (`42E1358C87FB3ABC`) still runs with the same runtime.

**The syscall return register.** Chromium 150's
`WORK_AROUND_CRBUG_40064248` (`net/socket/socket_apple.h`) treats a nonzero
secondary syscall return register (`%rdx` on x86-64) after a successful
`sendto`, `send` or `write` as proof of crbug 40064248 and returns
`ERR_NETWORK_CHANGED`. XNU clears `%rdx` for every BSD syscall except
`pipe()`. Darling's `__darling_bsd_syscall` left it holding the `size`
argument, so every non-empty send looked bogus. The `%rdx` hunk in
`patches/xnu/` clears it before the shared return and keeps it only for
`SYS_pipe`.

`tools/riot-sendto-rdx-check.c` reports the value and secondary return register
for `sendto`, `send` and `write`; on a pre-fix library it prints `rdx=0x5`
after a five-byte send, and `rdx=0x0` with the fix.
`tests/test_riot_client_syscall_return.py` fails if the clearing is dropped.
`tools/riot-socket-errno-check.c` and
`tools/build-riot-network-change-check.py` rule out the other candidates:
socket errno values and `poll`/`SO_ERROR` behave normally, and
SystemConfiguration raises no reachability or dynamic-store notification. The
`libnetwork` path monitor from #162 is not needed for this failure either.

**Diagnostic noise on Omarchy.** Every guest crash is announced by Omarchy's
crash watcher (`omarchy-crash-watch.service`), which reads systemd-coredump's
journal entries, so a crashing 142 produces one notification per launch attempt.
The watcher honours `OMARCHY_CRASH_IGNORE`, an extended regex matched against
the executable's basename, which suppresses one program without touching
anything else. To silence `mldr` only:

```sh
mkdir -p ~/.config/systemd/user/omarchy-crash-watch.service.d
printf '[Service]\nEnvironment=OMARCHY_CRASH_IGNORE=^mldr$\n' \
  > ~/.config/systemd/user/omarchy-crash-watch.service.d/mldr-ignore.conf
systemctl --user daemon-reload
systemctl --user restart omarchy-crash-watch.service
```

`mldr` is the Darling loader that hosts the guest, so this hides guest crashes
as well as loader crashes. Remove the drop-in, then `daemon-reload` and restart
the unit, to announce them again. Do not use `omarchy-toggle-crash-capture` for
this: it disables crash notifications for the whole session.

## Riot Client appears to ignore clicks or stops scrolling (#203)

CoreVideo previously kept one display-link callback and running state for the
entire process. Chromium 150 creates separate display links on its GPU and Viz
threads, even for one monitor. The second registration replaced the first, so
rendering ticks continued while presentation callbacks stopped. Chromium then
reached its two-pending-swap limit and stopped updating the window. Input could
still reach the page while the displayed controls stayed unchanged.

Display links now keep independent callback, retain and running state. Native
regression checks cover two links to the same display, independent stop/release,
slot reuse and callback-side stop. The offline Electron 43 terms fixture
previously stopped scrolling before Accept enabled; it reaches the bottom and
accepts with the corrected CoreVideo, with hardware acceleration enabled and
without disabling frame-rate limiting. In the actual signed-out Riot Client 143,
the previously frozen language list now scrolls to the end and the dialog closes
visibly with hardware acceleration enabled. This addresses the reproduced frame
stall; the reporter's exact authenticated ToS case and normal window-close
event still need confirmation.

After the base build, compile CoreVideo and the native regression without
installing them, from the configured runtime workspace:

```sh
cd build/runtime
python3 tools/build-m58f341-corevideo.py
```

This produces `build/riot-display-link-isolation-check`. After selecting an
idle test prefix with the corrected CoreVideo installed, run from the same
workspace:

```sh
python3 tools/run-riot-native-check.py riot-display-link-isolation-check
```

The probe does not launch Riot or League.

## Debian and hardened kernels block cpuid alignment (`kernel.perf_event_paranoid > 2`)

Under the default `profile=compat`, the guest aligns the game's direct `cpuid`
sites with the compatibility CPU identity (`sysctl`/`host_info`/`iokitd`) using
hardware execute breakpoints opened through `perf_event_open`. Upstream Linux
allows unprivileged `perf_event_open` at `kernel.perf_event_paranoid <= 2`, but
Debian kernels and hardened kernels (such as `linux-hardened`) ship a patch that
defaults `kernel.perf_event_paranoid` to `3` or `4`, causing `perf_event_open`
to fail with `EACCES` (`-13`).

When blocked, `/tmp/rclol-cpuid-trace.log` (if diagnostic tracing is enabled)
records:

```text
cpuid-trace: ARM FAILED cookie=0x... runtime=0x... err=-13
cpuid-trace: armed 0 site(s) fake=1
```

Both `darling-lol --doctor` and `scripts/run.sh` warn when
`/proc/sys/kernel/perf_event_paranoid` is greater than `2`. Lower it to `2` for
the current boot:

```sh
sudo sysctl kernel.perf_event_paranoid=2
```

To keep the setting across reboots:

```sh
printf 'kernel.perf_event_paranoid = 2\n' | sudo tee /etc/sysctl.d/99-darling-lol.conf
sudo sysctl --system
```

Verify with `cat /proc/sys/kernel/perf_event_paranoid` (should print `2` or
lower) and `python3 tools/doctor.py`. Note that lowering
`kernel.perf_event_paranoid` relaxes a host hardening setting for unprivileged
users; granting `CAP_PERFMON` to the relevant account or loader is a narrower
alternative if you prefer to keep `perf_event_paranoid` restricted.

### Experimental: fault mode (`fault=1`)

The breakpoints cover a few `cpuid` sites of the game; every other `cpuid`
instruction in the process still returns the host's words. On a CPU and kernel
with CPUID faulting (`grep -m1 -o cpuid_fault /proc/cpuinfo` prints the flag:
Intel CPUs, and recent AMD ones on recent kernels) the tracer can trap every
`cpuid` of the process instead. It needs neither `perf_event_open` nor per-version site addresses. It
is off by default. To try it:

```sh
echo 'fault=1' > /tmp/rclol-cpuid-trace
```

Only the exact token `fault=1` turns it on. Every client and game process that
starts while the file is in this `/tmp` reads it, so it is a diagnostic for
short test sessions: remove the file when you are done. The file is read when a
process starts: to go back to the breakpoints, remove it and restart the client
and the game. `/tmp/rclol-cpuid-trace.log` then has
`cpuid-trace: fault mode on` and one `cpuid-fault ... rip=0x...` line for each
of the first 4096 `cpuid` instructions. Each distinct address (up to 512) also
gets one `cpuid-site rip=0x... off=0x... guest file=<name>` line naming the
mapped file that holds it, which shows where the process runs them. Sites
marked `host` (the host's own ELF libraries, such as the GPU driver) and
`emulation` (the sysctl code, which applies the compat view itself) keep the
host's answer; only `guest` sites get the compat view. Without CPUID faulting,
or where a sandbox refuses the `arch_prctl` call, the log says
`fault mode unavailable` and the breakpoints are armed as usual.

Known limits: a thread that runs `cpuid` while it has `SIGSEGV` blocked is
killed by the kernel, and the process with it. Guest signal masks, including
the mask a guest signal handler runs with, are kept clear of `SIGSEGV` in this
mode, but a host library thread that blocks every signal and then runs `cpuid`
is not protected. If the kernel refuses to turn faulting back on for a thread
after serving one of its `cpuid` instructions, the log says
`cannot restore faulting tid=...` once, and that thread's later `cpuid`
instructions return the host's values. That is why the mode is opt-in.

### A sandbox refuses `perf_event_open`

`perf_event_paranoid` is not the only gate. The default seccomp profiles of
Docker, Podman and Flatpak, and some security modules, refuse `perf_event_open`
with `EPERM` whatever the sysctl says, with the same `armed 0 site(s)` result.
`darling-lol --doctor` and `scripts/run.sh` open and close one disabled
user-only event to find out, and warn when that fails while
`perf_event_paranoid` allows it. Start the launcher outside that sandbox, or
allow `perf_event_open` in its seccomp profile (Podman/Docker:
`--security-opt seccomp=` with a profile that permits it).

## Noise suppression does nothing on a non-Intel host

The launcher asks dyld to refuse `libkrisp-audio-sdk` when the host CPU vendor is not
`GenuineIntel`, because its bundled Intel MKL has no non-Intel fallback — macOS never
shipped on AMD — so MKL rejects the CPU, the SDK stays uninitialised, and the caller
corrupts memory (issue #443). This applies under either presentation profile, not only
the compatibility identity. The toggle stays visible and enabled, but no noise filtering
is applied and voice chat otherwise works normally.

This is intentional and only applies where the SDK cannot work: on an Intel host the
variable is never set, the SDK loads, and noise suppression behaves as usual. A crash
here would mean the refusal stopped being applied, so `Intel MKL ERROR: CPU 0 is not
supported` in the client's stderr is the signal to look for.

## Voice effects are missing on a CPU without AVX2

On a host CPU without AVX2 (Intel Sandy Bridge and Ivy Bridge, AMD FX and older) the
launcher also asks dyld to refuse `libVoicemodUSDK`. That SDK, which the Riot Client
loads when Play is clicked, runs AVX2 instructions without checking for them first,
because every Mac that runs the presented macOS has AVX2. Darling reports the host's
real AVX2 support everywhere, so nothing can make that code run: loading it killed
`RiotClientServices` with `SIGILL` and the League client with it (issue #447). This is
a hardware limit, so it applies under either presentation profile.

With the refusal the client no longer loads the SDK, so voice-changer effects are
unavailable; that the rest of the client, voice chat included, then works normally has
not yet been confirmed on such a host. The launcher reads the `avx2` flag from
`/proc/cpuinfo` and never sets the refusal on a CPU that lists it. A
`LOLSIGFAIL ... sig=4` line naming `libVoicemodUSDK.dylib` would mean the refusal
stopped being applied.
