# darling-lol → upstream Darling: rebase / drift report

Date: 2026-12-04 · upstream `darlinghq/darling` `master` = `4148f53725cb49e3dee9ba3beb9bd0ab0539a406` · `lucannez64/darling-lol` `main` = `7b033e252` (manifest pin `60ba801decee7a00782f74f6be4c8ffb013f79ff`, 2026-09-06).

Prepared for [lucannez64/darling-lol#412](https://github.com/lucannez64/darling-lol/issues/412).
Everything below is machine-derived. The tooling behind it is analysis-only and not part of this repository: the four scripts (`classify.py`, `rebase.py`, `attribute.py`, `gen_report.py`) and the three JSON files they wrote for this run (`classification.json`, `rebase.json`, `attribution.json`) are in the report gist (https://gist.github.com/celebratedfox9185/e5603177b65ce9b394deb2d71b4bc2d8), so the tables can be checked without running anything. The method is written out in §6b.

## 1. Headline numbers

* upstream drift at the time of writing: **3,685 commits** since the manifest pin (2026-09-06 → 2026-12-04).
* the patch stack holds **33 component patches**, **2,271 hunks**, **94,722 patch lines** (`patches/*.patch`).
* **174 hunks are already upstream verbatim** and **105 more** have their added lines already in the upstream file (context rewritten). **279 hunks (12%) are candidates for removal — but only once the component pins move to revisions that contain them** (see §4).
* 585 hunks still apply as-is, 104 apply after re-anchoring, 1,303 hunks need a real rebase.
* applying every file section of a patch with `git apply --3way` onto today's upstream leaves **4 of 33 components with no conflicts and no failures**; the other 29 have at least one conflicting or failed file (see §5). This is a per-file-section measurement, not a whole-patch `git apply`.
* This is a measurement, not a change: the pins and patches of this tree are untouched, because none of the redundant hunks can be dropped on its own — §4 explains why.

## 2. Per-component summary

| component | patch | hunks | already upstream | still applies | needs rebase | per-file `--3way` run |
|---|---|---:|---:|---:|---:|---|
| `.` | darling.patch | 429 | 60 | 111+27 | 231 | 94 files conflict |
| `src/external/cocotron` | cocotron.patch | 521 | 53 | 76+24 | 368 | 124 files conflict |
| `src/external/xnu` | xnu.patch | 324 | 24 | 122+16 | 162 | 71 files conflict |
| `src/external/metal/deps/indium` | metal--deps--indium.patch | 271 | 20 | 50+13 | 188 | 41 files conflict |
| `src/external/darlingserver` | darlingserver.patch | 226 | 17 | 92+12 | 105 | 35 files conflict |
| `src/external/dyld` | dyld.patch | 27 | 14 | 9+0 | 4 | 3 files conflict |
| `src/external/libkqueue` | libkqueue.patch | 60 | 14 | 13+3 | 30 | 16 files conflict |
| `src/external/iokitd` | iokitd.patch | 75 | 11 | 14+2 | 48 | 31 files conflict |
| `src/external/libnetwork` | libnetwork.patch | 19 | 10 | 1+1 | 7 | 3 files conflict |
| `src/external/security` | security.patch | 51 | 10 | 34+0 | 7 | 6 files conflict |
| `src/external/metal` | metal.patch | 105 | 9 | 21+3 | 72 | 33 files conflict |
| `src/external/corefoundation` | corefoundation.patch | 37 | 8 | 20+0 | 9 | 8 files conflict |
| `src/external/compiler-rt` | compiler-rt.patch | 5 | 5 | 0+0 | 0 | no conflicts |
| `src/external/Libinfo` | Libinfo.patch | 6 | 4 | 1+0 | 1 | 1 file conflicts, none applied |
| `src/external/foundation` | foundation.patch | 25 | 4 | 6+0 | 15 | 7 files conflict |
| `src/external/libplatform` | libplatform.patch | 14 | 4 | 0+0 | 10 | 7 files conflict |
| `src/external/corecrypto` | corecrypto.patch | 15 | 3 | 0+1 | 11 | 4 files conflict, none applied |
| `src/external/cfnetwork` | cfnetwork.patch | 16 | 3 | 0+1 | 12 | 6 files conflict |
| `src/external/objc4` | objc4.patch | 4 | 2 | 1+0 | 1 | 1 file conflicts |
| `src/external/configd` | configd.patch | 6 | 1 | 0+0 | 5 | 2 files conflict, none applied |
| `src/external/libdispatch` | libdispatch.patch | 3 | 1 | 1+0 | 1 | 1 file conflicts |
| `src/external/libpthread` | libpthread.patch | 2 | 1 | 0+0 | 1 | 1 file conflicts |
| `src/external/libxpc` | libxpc.patch | 9 | 1 | 1+1 | 6 | 3 files conflict, none applied |
| `src/external/IOKitUser` | IOKitUser.patch | 6 | 0 | 5+0 | 1 | 1 file conflicts |
| `src/external/OpenDirectory` | OpenDirectory.patch | 2 | 0 | 0+0 | 2 | 1 file conflicts, none applied |
| `src/external/curl` | curl.patch | 2 | 0 | 0+0 | 2 | 1 file conflicts, none applied |
| `src/external/libcxx` | libcxx.patch | 1 | 0 | 1+0 | 0 | no conflicts |
| `src/external/libcxxabi` | libcxxabi.patch | 1 | 0 | 1+0 | 0 | no conflicts |
| `src/external/libmalloc` | libmalloc.patch | 3 | 0 | 3+0 | 0 | no conflicts |
| `src/external/libnotify` | libnotify.patch | 1 | 0 | 0+0 | 1 | 1 file conflicts, none applied |
| `src/external/libresolv` | libresolv.patch | 1 | 0 | 0+0 | 1 | 1 file conflicts, none applied |
| `src/external/libtrace` | libtrace.patch | 2 | 0 | 0+0 | 2 | 1 file conflicts, none applied |
| `src/external/cctools-port` | cctools-port.patch | 2 | 0 | 2+0 | 0 | 2 sections failed to apply |

Column notes: *already upstream* = pre-image gone, post-image present; *still applies* = pre-image found (exact + after re-anchoring); *needs rebase* = neither found.

## 3. Changes upstream already has (removal candidates for the next pin move)

Every entry is a hunk of `patches/<component>.patch` whose effect is already in upstream Darling today. They are candidates for removal only after the component pin moves to a revision where the change is part of the tree — at the September pins they are still required (compiler-rt is the worked example in §4). The upstream commit that did it is cited where the pickaxe found it (`git log -S<line> <pin>..<upstream>`). Rows marked *file-level fallback* have no pickaxe match — the commit shown only proves that the file changed in that range, so those 32 of 279 rows are unattributed until checked by hand.

### `.` — 60 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/CoreAudio/AudioToolbox/ComponentDispatch.h` | `@@ -43,7 +43,12 @@ OSStatus dispatchCall(AudioComponentInstance inUnit, SInt16 sel, Args... args)` | `8c8e7a42cc` 2026-11-05 Lubos Dolezel — CoreAudio: fix float parameters and null pointers in AudioToolbox calls |
| `src/CoreAudio/CoreAudio/AudioHardware.cpp` | `@@ -38,7 +42,7 @@ static void initObjects()` | `43a3444825` 2026-11-04 Lubos Dolezel — CoreAudio: fix object-map key collision between default and event output devices |
| `src/CoreAudio/CoreAudio/AudioHardwareImpl.cpp` | `@@ -33,7 +60,7 @@ AudioHardwareImpl::AudioHardwareImpl(AudioObjectID myId)` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareImplPA.h` | `@@ -49,4 +52,3 @@ private:` | `40a68d0d53` 2026-11-25 Lubos Dolezel — CoreAudio: answer the properties of a device from what the sound server says about it *(file-level fallback — no pickaxe match for this hunk)* |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareStreamPA.h` | `@@ -34,18 +34,17 @@ public:` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareStreamPAInput.cpp` | `@@ -32,25 +59,26 @@ void AudioHardwareStreamPAInput::paStreamReadCB(pa_stream* s, size_t length, voi` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareStreamPAInput.cpp` | `@@ -88,10 +169,19 @@ void AudioHardwareStreamPAInput::start()` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareStreamPAOutput.cpp` | `@@ -105,7 +386,5 @@ void AudioHardwareStreamPAOutput::start()` | `191010260d` 2026-11-06 Lubos Dolezel — CoreAudio: queue less output and report its latency *(file-level fallback — no pickaxe match for this hunk)* |
| `src/CoreAudio/CoreAudio/pulse/PADispatchMainLoop.cpp` | `@@ -266,7 +291,7 @@ void PADispatchMainLoop::time_restart(pa_time_event *e, const struct timeval *tv` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudio/pulse/PADispatchMainLoop.h` | `@@ -50,6 +54,7 @@ private:` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudioComponent/AUHAL.cpp` | `@@ -228,12 +439,12 @@ OSStatus AUHAL::GetProperty(AudioUnitPropertyID inID, AudioUnitScope inScope, Au` | `82e5673295` 2026-11-11 Lubos Dolezel — CoreAudio: answer available stream formats and the output unit run state |
| `src/CoreAudio/CoreAudioComponent/AUHAL.cpp` | `@@ -241,7 +452,11 @@ OSStatus AUHAL::GetProperty(AudioUnitPropertyID inID, AudioUnitScope inScope, Au` | `ad3c0a05f2` 2026-11-05 Lubos Dolezel — CoreAudio: support real client formats and recording in AUHAL |
| `src/CoreAudio/CoreAudioComponent/AUHAL.h` | `@@ -25,6 +25,7 @@ along with Darling.  If not, see <http://www.gnu.org/licenses/>.` | `ad3c0a05f2` 2026-11-05 Lubos Dolezel — CoreAudio: support real client formats and recording in AUHAL |
| `src/CoreAudio/CoreAudioComponent/AUHAL.h` | `@@ -43,7 +48,7 @@ public:` | `ad3c0a05f2` 2026-11-05 Lubos Dolezel — CoreAudio: support real client formats and recording in AUHAL |
| `src/CoreAudio/CoreAudioComponent/CMakeLists.txt` | `@@ -29,6 +29,7 @@ set(component_sources` | `ce1e89e667` 2026-11-05 Lubos Dolezel — CoreAudio: add matrix mixer stock unit |
| `src/CoreAudio/include/CoreAudio/AudioHardwareBase.h` | `@@ -13,12 +13,12 @@ typedef UInt32 AudioObjectPropertySelector;` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/include/CoreAudio/AudioHardwareBase.h` | `@@ -94,4 +102,3 @@ enum` | `fe95ec1f70` 2026-11-26 Lubos Dolezel — Merge remote-tracking branch 'origin/master' into h3-hal-fidelity *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Carbon/HIToolbox/include/HIToolbox/Events.h` | `@@ -19,6 +19,7 @@ OSStatus SetEventParameter(EventRef a, EventParamName b, EventParamType c, UInt3` | `fde1354b55` 2026-11-06 Lubos Dolezel — HIToolbox: add LMGetKbdLast and TISCreateASCIICapableInputSourceList |
| `src/frameworks/Carbon/HIToolbox/include/HIToolbox/TextInputSources.h` | `@@ -1,6 +1,7 @@` | `e789cc523c` 2026-09-17 Fervi (IntinteDAO) — HIToolbox: implement TISCreateInputSourceList and Text Input Sources APIs |
| `src/frameworks/Carbon/HIToolbox/include/HIToolbox/TextInputSources.h` | `@@ -25,6 +26,7 @@ extern TISInputSourceRef TISCopyCurrentKeyboardInputSource(void);` | `fde1354b55` 2026-11-06 Lubos Dolezel — HIToolbox: add LMGetKbdLast and TISCreateASCIICapableInputSourceList |
| `src/frameworks/CoreLocation/src/CLLocationManager.m` | `@@ -21,6 +21,8 @@` | `b66a454393` 2026-11-06 Lubos Dolezel — CoreLocation: make CLLocationManager.delegate a real property |
| `src/frameworks/CoreVideo/include/CoreVideo/CVBuffer.h` | `@@ -8,6 +8,8 @@ __BEGIN_DECLS` | `701735efb2` 2026-10-21 Cristian Magherusan-Stanciu — frameworks: add missing public constants (CoreVideo, VideoToolbox, ImageCaptureCore, MediaAccessibility, CoreLocation) (#1217) |
| `src/frameworks/CoreVideo/include/CoreVideo/CVImageBuffer.h` | `@@ -30,6 +30,7 @@ extern const CFStringRef kCVImageBufferTransferFunction_Linear;` | `701735efb2` 2026-10-21 Cristian Magherusan-Stanciu — frameworks: add missing public constants (CoreVideo, VideoToolbox, ImageCaptureCore, MediaAccessibility, CoreLocation) (#1217) |
| `src/frameworks/CoreVideo/include/CoreVideo/CVImageBuffer.h` | `@@ -43,5 +44,7 @@ extern CFStringRef const kCVImageBufferColorPrimaries_SMPTE_C;` | `701735efb2` 2026-10-21 Cristian Magherusan-Stanciu — frameworks: add missing public constants (CoreVideo, VideoToolbox, ImageCaptureCore, MediaAccessibility, CoreLocation) (#1217) |
| `src/frameworks/CoreVideo/include/CoreVideo/CVPixelBufferPool.h` | `@@ -26,6 +26,7 @@` | `701735efb2` 2026-10-21 Cristian Magherusan-Stanciu — frameworks: add missing public constants (CoreVideo, VideoToolbox, ImageCaptureCore, MediaAccessibility, CoreLocation) (#1217) |
| `src/frameworks/OpenGL/OpenGL.c` | `@@ -69,6 +268,9 @@ static inline int attribute_has_argument(CGLPixelFormatAttribute attr) {` | `bb3e6879bf` 2026-10-29 Fervi (IntinteDAO) — opengl: support Core Profile 3.2/4.1 and 24-bit depth |
| `src/frameworks/OpenGL/OpenGL.c` | `@@ -139,6 +475,8 @@ static struct _CGLDisplay* getCGLDisplay(CGSConnectionID cid)` | `2ad951e085` 2026-11-28 Lubos Dolezel — AGL, CGL: match the references for off-screen depth, viewports, options and error values |
| `src/frameworks/OpenGL/include/OpenGL/CGLTypes.h` | `@@ -64,6 +64,7 @@ enum {` | `bb3e6879bf` 2026-10-29 Fervi (IntinteDAO) — opengl: support Core Profile 3.2/4.1 and 24-bit depth |
| `src/frameworks/OpenGL/include/OpenGL/OpenGL.h` | `@@ -27,6 +28,8 @@ CGL_EXPORT CGLError CGLUnlockContext(CGLContextObj context);` | `c9f91debfb` 2026-11-06 Lubos Dolezel — OpenGL: follow the CGL contract for contexts, pixel formats and renderers |
| `src/frameworks/OpenGL/include/OpenGL/OpenGL.h` | `@@ -40,9 +43,9 @@ CGL_EXPORT CGLError CGLDestroyPixelFormat(CGLPixelFormatObj pixelFormat);` | `c9f91debfb` 2026-11-06 Lubos Dolezel — OpenGL: follow the CGL contract for contexts, pixel formats and renderers |
| `src/frameworks/Vision/include/Vision/VNDetectBarcodesRequest.h` | `@@ -19,6 +19,26 @@` | `d61f4d5e55` 2026-11-07 Lubos Dolezel — Vision: define the barcode symbology constants |
| `src/libsystem_coreservices/dirhelper.c` | `@@ -1,4 +1,5 @@` | `8f53a2a5f6` 2026-11-25 Lubos Dolezel — Build WebKit 7624 in place of the old JavaScriptCore |
| `src/sandbox/sandbox.c` | `@@ -129,7 +167,9 @@ int sandbox_container_path_for_pid(pid_t pid, char *buffer, size_t bufsize)` | `fba78b4f3c` 2026-10-12 lucannez64 — sandbox: stop crashing on a NULL errorbuf and give the extension stubs real signatures |
| `src/shellspawn/shellspawn.c` | `@@ -125,7 +169,7 @@ void spawnShell(int fd)` | `48cd702aae` 2026-11-06 Lubos Dolezel — shellspawn: handle received descriptors that alias standard I/O |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -20,6 +20,7 @@ along with Darling.  If not, see <http://www.gnu.org/licenses/>.` | `806afc2024` 2026-10-15 lucannez64 — LaunchServices: open web and mail links on the host desktop |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -106,7 +107,7 @@ CFArrayRef LSCopyApplicationURLsForBundleIdentifier(CFStringRef inBundleIdentifi` | `c26d303874` 2026-10-13 lucannez64 — LaunchServices: do not dereference a NULL outError in LSInfo lookups |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -116,7 +117,7 @@ CFArrayRef LSCopyApplicationURLsForBundleIdentifier(CFStringRef inBundleIdentifi` | `c26d303874` 2026-10-13 lucannez64 — LaunchServices: do not dereference a NULL outError in LSInfo lookups |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -138,7 +139,7 @@ CFArrayRef LSCopyApplicationURLsForBundleIdentifier(CFStringRef inBundleIdentifi` | `c26d303874` 2026-10-13 lucannez64 — LaunchServices: do not dereference a NULL outError in LSInfo lookups |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -247,7 +248,7 @@ CFURLRef LSCopyDefaultApplicationURLForContentType(CFStringRef inContentType, LS` | `c26d303874` 2026-10-13 lucannez64 — LaunchServices: do not dereference a NULL outError in LSInfo lookups |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -275,7 +276,7 @@ CFURLRef LSCopyDefaultApplicationURLForContentType(CFStringRef inContentType, LS` | `c26d303874` 2026-10-13 lucannez64 — LaunchServices: do not dereference a NULL outError in LSInfo lookups |
| `src/frameworks/CoreServices/src/LaunchServices/LSInfo.m` | `@@ -292,7 +293,7 @@ CFURLRef LSCopyDefaultApplicationURLForURL(CFURLRef inURL, LSRolesMask inRoleMas` | `c26d303874` 2026-10-13 lucannez64 — LaunchServices: do not dereference a NULL outError in LSInfo lookups |
| `src/frameworks/CoreServices/src/CarbonCore/Gestalt.cpp` | `@@ -25,6 +25,9 @@ along with Darling.  If not, see <http://www.gnu.org/licenses/>.` | `4e258d0f03` 2026-10-15 lucannez64 — CarbonCore: stop Gestalt overwriting the system version selectors |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -63,17 +108,11 @@ void* vDSP_biquadm_SetTargetsDouble(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -117,7 +156,6 @@ void* vDSP_fft_zop(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -216,7 +252,6 @@ void* vDSP_vasm(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -364,7 +397,6 @@ void* vDSP_vsdivD(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -374,7 +406,6 @@ void* vDSP_vsmsb(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -439,7 +469,6 @@ void* vDSP_zrvmul(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/frameworks/Accelerate/vecLib/vDSP/include/vDSP/vDSP.h` | `@@ -467,7 +496,6 @@ void* vDSP_zvmmaa(void);` | `3c1c3e98f8` 2026-11-23 Cristian Magherusan-Stanciu — vDSP: implement vDSP_maxvi, vDSP_minvi and the double-precision pair *(file-level fallback — no pickaxe match for this hunk)* |
| `src/startup/mldr/elfcalls/threads.c` | `@@ -67,6 +69,7 @@ struct arg_struct` | `0224d389bf` 2026-11-07 Lubos Dolezel — mldr: keep signals away from threads that cannot handle them |
| `src/startup/mldr/elfcalls/threads.c` | `@@ -244,6 +266,8 @@ static void* darling_thread_entry(void* p)` | `0224d389bf` 2026-11-07 Lubos Dolezel — mldr: keep signals away from threads that cannot handle them |
| `src/startup/mldr/elfcalls/threads.c` | `@@ -329,6 +353,12 @@ int __darling_thread_terminate(void* stackaddr,` | `0224d389bf` 2026-11-07 Lubos Dolezel — mldr: keep signals away from threads that cannot handle them |
| `src/startup/mldr/elfcalls/threads.c` | `@@ -356,12 +386,10 @@ int __darling_thread_terminate(void* stackaddr,` | `0224d389bf` 2026-11-07 Lubos Dolezel — mldr: keep signals away from threads that cannot handle them |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareStreamPAInput.h` | `@@ -21,6 +21,8 @@ along with Darling.  If not, see <http://www.gnu.org/licenses/>.` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/CoreAudio/CoreAudio/pulse/AudioHardwareStreamPAInput.h` | `@@ -30,6 +32,12 @@ private:` | `3363216df1` 2026-11-05 Lubos Dolezel — CoreAudio: run the PulseAudio backend on one queue and fix device I/O |
| `src/launchd/src/core.c` | `@@ -1729,6 +1732,7 @@ job_new_anonymous(jobmgr_t jm, pid_t anonpid)` | `8a47937567` 2026-11-19 Lubos Dolezel — launchd: run applications started for LaunchServices as the calling user |
| `src/launchd/src/core.c` | `@@ -1737,6 +1741,13 @@ job_new_anonymous(jobmgr_t jm, pid_t anonpid)` | `62d5c1b885` 2026-10-12 Fervi (IntinteDAO) — launchd: accept Linux PIDs up to PID_MAX_LIMIT for anonymous jobs (darling#1162) |
| `src/launchd/src/core.c` | `@@ -1989,7 +2000,7 @@ job_new_subjob(job_t j, uuid_t identifier)` | `3ec1dc0120` 2026-11-05 Fervi (IntinteDAO) — launchd: duplicate stdoutpath in job_new_subjob instead of stdinpath |
| `cmake/mig.cmake` | `@@ -54,8 +57,18 @@` | `31066fa815` 2026-11-16 lucannez64 — fix(build): regenerate MIG stubs when an included .defs changes |
| `src/CoreAudio/include/CoreAudio/AudioHardware.h` | `@@ -125,6 +125,7 @@ enum {` | `40a68d0d53` 2026-11-25 Lubos Dolezel — CoreAudio: answer the properties of a device from what the sound server says about it |

### `src/external/cocotron` — 53 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `AppKit/CMakeLists.txt` | `@@ -619,6 +633,7 @@ add_backend(X11` | `edc52f49f8` 2026-12-04 Cristian Magherusan-Stanciu — feat(appkit): add NSStoryboardSegue, _moreVars, progress font, and one-time-code *(file-level fallback — no pickaxe match for this hunk)* |
| `AppKit/NSAccessibility.m` | `@@ -118,6 +120,8 @@ NSString *const NSAccessibilityCancelButtonAttribute =` | `4b3f516c5b` 2026-10-24 Fervi (IntinteDAO) — NSAccessibility: add NSAccessibilityFullScreenButtonAttribute |
| `AppKit/NSApplication.m` | `@@ -666,17 +818,13 @@ NSApplication *NSApp = nil;` | `b44d71a509` 2026-12-04 Lubos Dolezel — Replace application names and guesses in comments by macOS observations *(file-level fallback — no pickaxe match for this hunk)* |
| `AppKit/NSColor.subproj/NSColor.m` | `@@ -21,6 +21,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `60005b2389` 2026-11-06 Lubos Dolezel — AppKit: add the accent colour, control tint and NSColorSpace conversion |
| `AppKit/NSSavePanel.subproj/NSOpenPanel.m` | `@@ -23,6 +23,8 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `3e09b15b7c` 2026-11-06 Lubos Dolezel — AppKit: accept every selected row in an open panel, within what it may choose |
| `AppKit/NSScreen.m` | `@@ -22,6 +22,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `95e261c9c0` 2026-11-06 Lubos Dolezel — AppKit: report screen properties of NSScreen |
| `AppKit/NSSpellChecker.m` | `@@ -28,6 +28,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `1ca89fb22b` 2026-11-07 Lubos Dolezel — AppKit: fill in scroller style, spell checking, voice and touch bar stubs |
| `AppKit/NSSpellChecker.m` | `@@ -345,7 +346,7 @@ static NSSpellChecker *shared = nil;` | `1ca89fb22b` 2026-11-07 Lubos Dolezel — AppKit: fill in scroller style, spell checking, voice and touch bar stubs |
| `AppKit/NSTouchBarItem.m` | `@@ -27,6 +27,8 @@ NSTouchBarItemIdentifier const NSTouchBarItemIdentifierFlexibleSpace =` | `1ca89fb22b` 2026-11-07 Lubos Dolezel — AppKit: fill in scroller style, spell checking, voice and touch bar stubs |
| `AppKit/NSView.m` | `@@ -1100,6 +1179,7 @@ static inline void buildTransformsIfNeeded(NSView *self) {` | `8682676b71` 2026-12-04 Lubos Dolezel — AppKit: lay out the layers of views by the SDK the program was linked against |
| `AppKit/NSWindow.m` | `@@ -27,6 +27,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `0182276b19` 2026-11-08 Lubos Dolezel — AppKit: run drags in-process when the display has no dragging manager |
| `AppKit/NSWindow.m` | `@@ -218,7 +360,8 @@ static BOOL _allowsAutomaticWindowTabbing;` | `8555fd0492` 2026-11-08 Lubos Dolezel — AppKit: add NSWindow title bar, tabbing and window button API |
| `AppKit/NSWindow.m` | `@@ -1234,6 +1472,7 @@ static BOOL _allowsAutomaticWindowTabbing;` | `cf552364b5` 2026-10-12 lucannez64 — fix(appkit): make click-through windows transparent to the X11 pointer |
| `AppKit/NSWindow.m` | `@@ -3459,7 +4109,7 @@ static BOOL _allowsAutomaticWindowTabbing;` | `2872f96dda` 2026-11-07 Lubos Dolezel — AppKit: create the platform window before a subwindow in it |
| `AppKit/X11.backend/X11SubWindow.m` | `@@ -1,6 +1,7 @@` | `8c8a898746` 2026-11-07 Lubos Dolezel — AppKit: present a borderless window's Metal layers in the window itself |
| `AppKit/include/AppKit/AppKit.h` | `@@ -22,6 +22,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `e7e0972d86` 2026-11-07 Lubos Dolezel — AppKit: add accessibility custom actions and action descriptions |
| `AppKit/include/AppKit/AppKit.h` | `@@ -47,6 +48,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `8df53a2c89` 2026-11-06 Lubos Dolezel — AppKit: add NSColorSampler |
| `AppKit/include/AppKit/AppKit.h` | `@@ -101,6 +104,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `515db1646c` 2026-11-07 Lubos Dolezel — AppKit: add menu item views and badges |
| `AppKit/include/AppKit/AppKit.h` | `@@ -152,6 +156,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `e7261b53c5` 2026-11-07 Lubos Dolezel — AppKit: keep symbol configurations immutable and add sharing preview items |
| `AppKit/include/AppKit/NSApplication.h` | `@@ -216,6 +218,7 @@ typedef NS_OPTIONS(NSUInteger, NSApplicationPresentationOptions) {` | `0c75de5f4d` 2026-11-13 Lubos Dolezel — Add cooperative activation calls |
| `AppKit/include/AppKit/NSColor.h` | `@@ -56,6 +64,7 @@ typedef NSString *NSColorSpaceName;` | `60005b2389` 2026-11-06 Lubos Dolezel — AppKit: add the accent colour, control tint and NSColorSpace conversion |
| `AppKit/include/AppKit/NSColor.h` | `@@ -271,6 +281,7 @@ typedef NSString *NSColorSpaceName;` | `60005b2389` 2026-11-06 Lubos Dolezel — AppKit: add the accent colour, control tint and NSColorSpace conversion |
| `AppKit/include/AppKit/NSDisplay.h` | `@@ -47,6 +50,8 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `bb5ffe43e3` 2026-10-15 lucannez64 — fix(appkit): show a cursor hidden until the mouse moves when the pointer moves |
| `AppKit/include/AppKit/NSFont.h` | `@@ -79,6 +79,7 @@ typedef enum {` | `e342239579` 2026-11-06 Lubos Dolezel — CoreText: create fonts by name and descriptor, report font properties |
| `AppKit/include/AppKit/NSImage.h` | `@@ -21,6 +21,7 @@ CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. */` | `12903cf4be` 2026-09-14 Cristian Magherusan-Stanciu — AppKit: add SF Symbols image API with placeholder glyphs |
| `AppKit/include/AppKit/NSNib.h` | `@@ -42,5 +42,6 @@ APPKIT_EXPORT NSString *const NSNibTopLevelObjects;` | `ffaeea8e45` 2026-09-15 Cristian Magherusan-Stanciu — fix(appkit): add NSNib instantiateWithOwner:topLevelObjects: |
| `AppKit/include/AppKit/NSRunningApplication.h` | `@@ -18,6 +18,7 @@` | `fcc5ba80ec` 2026-11-07 Lubos Dolezel — AppKit: implement NSRunningApplication lookup and activation |
| `AppKit/include/AppKit/NSSpellChecker.h` | `@@ -124,7 +124,7 @@ typedef NSInteger NSCorrectionResponse;` | `1ca89fb22b` 2026-11-07 Lubos Dolezel — AppKit: fill in scroller style, spell checking, voice and touch bar stubs |
| `AppKit/include/AppKit/NSTouchBarItem.h` | `@@ -30,6 +30,8 @@ APPKIT_EXPORT NSTouchBarItemIdentifier const` | `1ca89fb22b` 2026-11-07 Lubos Dolezel — AppKit: fill in scroller style, spell checking, voice and touch bar stubs |
| `AppKit/include/AppKit/NSWindow.h` | `@@ -297,6 +312,8 @@ APPKIT_EXPORT const NSNotificationName NSWindowDidExposeNotification;` | `83ad7cbbc7` 2026-11-13 Lubos Dolezel — Add NSScreen safe-area properties and NSWindow layout, alignment and accessibility rects |
| `CoreGraphics/CGColorSpace.m` | `@@ -49,6 +51,8 @@ const CFStringRef kCGColorSpaceExtendedGray =` | `4f0ae56268` 2026-10-28 MintMachineHQ — coregraphics: add kCGColorSpaceExtendedLinearITUR_2020 |
| `CoreGraphics/CGDirectDisplay.m` | `@@ -256,7 +287,7 @@ boolean_t CGDisplayIsInMirrorSet(CGDirectDisplayID display) {` | `ac821067a1` 2026-10-16 lucannez64 — fix(appkit): list the primary monitor first and look displays up by ID |
| `CoreGraphics/CGSConnection.m` | `@@ -94,6 +94,11 @@` | `1cec7f3c51` 2026-11-07 Lubos Dolezel — CoreGraphics: list the windows of Darling processes |
| `CoreGraphics/X11.backend/CGSConnectionX11.h` | `@@ -48,6 +48,7 @@` | `1cec7f3c51` 2026-11-07 Lubos Dolezel — CoreGraphics: list the windows of Darling processes |
| `CoreGraphics/include/CoreGraphics/CGColorSpace.h` | `@@ -9,6 +9,7 @@ THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLI` | `66c0d4b715` 2026-11-06 Lubos Dolezel — CoreGraphics: add the color type ID, color matching and ICC-based spaces |
| `CoreGraphics/include/CoreGraphics/CGColorSpace.h` | `@@ -35,6 +38,7 @@ COREGRAPHICS_EXPORT const CFStringRef kCGColorSpaceExtendedLinearSRGB;` | `4f0ae56268` 2026-10-28 MintMachineHQ — coregraphics: add kCGColorSpaceExtendedLinearITUR_2020 |
| `CoreGraphics/include/CoreGraphics/CGDirectDisplay.h` | `@@ -2,6 +2,8 @@` | `26b974a8bd` 2026-11-07 Lubos Dolezel — CoreGraphics: add display property queries |
| `CoreGraphics/include/CoreGraphics/CGFont.h` | `@@ -36,6 +36,7 @@ COREGRAPHICS_EXPORT CGFontRef CGFontRetain(CGFontRef self);` | `e7576b7222` 2026-11-06 Lubos Dolezel — CoreGraphics: create fonts from data, report PostScript names |
| `CoreGraphics/include/CoreGraphics/CGPDFPage.h` | `@@ -34,6 +34,7 @@ CF_IMPLICIT_BRIDGING_ENABLED` | `f21edf2947` 2026-10-08 Cristian Magherusan-Stanciu — coregraphics: report inherited pdf page rotation values |
| `CoreGraphics/include/CoreGraphics/CGWindow.h` | `@@ -172,6 +173,7 @@ typedef uint32_t CGWindowID;` | `1cec7f3c51` 2026-11-07 Lubos Dolezel — CoreGraphics: list the windows of Darling processes |
| `CoreGraphics/include/CoreGraphics/CoreGraphicsPrivate.h` | `@@ -57,6 +62,9 @@ extern CGError CGSNewWindow(CGSConnectionID conn, CFIndex flags, float, float, c` | `b80f22db1f` 2026-11-06 Lubos Dolezel — CoreGraphics: add CGRegion and more CGS window functions |
| `CoreText/CTFontDescriptor.m` | `@@ -1,6 +1,7 @@` | `bd80d04c82` 2026-11-06 Lubos Dolezel — CoreText: implement font descriptors and collections |
| `CoreText/include/CoreText/CTFontCollection.h` | `@@ -6,3 +6,4 @@ typedef struct __CTFontCollection* CTFontCollectionRef;` | `bd80d04c82` 2026-11-06 Lubos Dolezel — CoreText: implement font descriptors and collections |
| `CoreText/include/CoreText/CTFontDescriptor.h` | `@@ -1,4 +1,4 @@` | `bd80d04c82` 2026-11-06 Lubos Dolezel — CoreText: implement font descriptors and collections |
| `CoreText/include/CoreText/KTFont.h` | `@@ -35,6 +35,7 @@ enum { CGNullGlyph = 0x0 };` | `e342239579` 2026-11-06 Lubos Dolezel — CoreText: create fonts by name and descriptor, report font properties |
| `Onyx2D/O2Font_freetype.m` | `@@ -208,6 +285,7 @@ FT_Face O2FontFreeTypeFace(O2Font_freetype *self) {` | `5cb2ad9439` 2026-11-18 Lubos Dolezel — CoreText: implement CTFontManagerRegisterFontsForURL |
| `Onyx2D/O2Font_freetype.m` | `@@ -217,6 +295,7 @@ FT_Face O2FontFreeTypeFace(O2Font_freetype *self) {` | `2514c1ad8a` 2026-12-04 Cristian Magherusan-Stanciu — CoreText and AppKit: honour font weight and traits in CTFontCreateWithFontDescriptor and NSFont *(file-level fallback — no pickaxe match for this hunk)* |
| `Onyx2D/O2Surface.m` | `@@ -424,6 +436,7 @@ static BOOL initFunctionsForParameters(O2Surface *self, size_t bitsPerComponent,` | `7c344305b1` 2026-11-13 Lubos Dolezel — Onyx2D: support 8-bit gray bitmap contexts, with and without alpha |
| `QuartzCore/CMakeLists.txt` | `@@ -24,6 +24,7 @@ include_directories(` | `bc2bfcb061` 2026-11-07 Lubos Dolezel — QuartzCore: implement CAEDRMetadata |
| `QuartzCore/CMakeLists.txt` | `@@ -100,6 +101,7 @@ add_framework(QuartzCore` | `1c4ce431a5` 2026-11-30 Cristian Magherusan-Stanciu — feat(QuartzCore): check the zero-copy path once with a pixel self-test *(file-level fallback — no pickaxe match for this hunk)* |
| `QuartzCore/CMakeLists.txt` | `@@ -116,7 +118,7 @@ set_target_properties(QuartzCore` | `418e2588fb` 2026-11-07 Lubos Dolezel — QuartzCore: link IOSurface |
| `QuartzCore/include/QuartzCore/CoreAnimation.h` | `@@ -9,6 +9,7 @@` | `bc2bfcb061` 2026-11-07 Lubos Dolezel — QuartzCore: implement CAEDRMetadata |
| `QuartzCore/CAMetalDrawableInternal.h` | `@@ -27,6 +27,8 @@` | `2cd9ada403` 2026-11-18 Lubos Dolezel — QuartzCore: present a CAMetalLayer through a Vulkan swapchain on its own native window |

### `src/external/xnu` — 24 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `darling/src/libsystem_kernel/emulation/CMakeLists.txt` | `@@ -153,6 +157,7 @@ set(xnu_syscall_bsd_sources` | `36185554d0` 2026-11-08 Lubos Dolezel — emulation: implement __mac_syscall for the Sandbox and AMFI policies |
| `darling/src/libsystem_kernel/emulation/CMakeLists.txt` | `@@ -162,6 +167,7 @@ set(xnu_syscall_bsd_sources` | `ca1466ad23` 2026-11-13 Lubos Dolezel — bsd: implement the thread_selfusage syscall (482) |
| `darling/src/libsystem_kernel/emulation/include/linux_premigration/resources/dserver-rpc-defs.h` | `@@ -12,6 +12,7 @@` | `f6de6b18b1` 2026-11-06 Lubos Dolezel — emulation: keep the Linux signal mask intact across server calls |
| `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/misc/ptrace.h` | `@@ -9,6 +9,7 @@` | `3289e99770` 2026-11-06 Lubos Dolezel — emulation: accept PT_DENY_ATTACH in ptrace |
| `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/psynch/ulock_wait.h` | `@@ -5,6 +5,8 @@` | `0cbd09dbcd` 2026-08-25 Fervi (IntinteDAO) — emulation: implement preadv, pwritev, ulock_wait2 and proc_info_extended_id syscalls |
| `darling/src/libsystem_kernel/emulation/src/linux_premigration/signal/sigexc.c` | `@@ -6,6 +6,7 @@` | `ea2abb47fd` 2026-11-11 Lubos Dolezel — signals: honor sa_mask and report the fault address on x86 |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/bsd_syscall_table.c` | `@@ -24,6 +24,7 @@` | `acdad36fa6` 2026-11-04 Cristian Magherusan-Stanciu — emulation: implement change_fdguard_np (syscall 444) |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/bsd_syscall_table.c` | `@@ -44,6 +45,7 @@` | `36185554d0` 2026-11-08 Lubos Dolezel — emulation: implement __mac_syscall for the Sandbox and AMFI policies |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/bsd_syscall_table.c` | `@@ -53,6 +55,7 @@` | `ca1466ad23` 2026-11-13 Lubos Dolezel — bsd: implement the thread_selfusage syscall (482) |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/bsd_syscall_table.c` | `@@ -427,6 +430,7 @@ void* __bsd_syscall_table[600] = {` | `36185554d0` 2026-11-08 Lubos Dolezel — emulation: implement __mac_syscall for the Sandbox and AMFI policies |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/bsd_syscall_table.c` | `@@ -462,6 +466,7 @@ void* __bsd_syscall_table[600] = {` | `acdad36fa6` 2026-11-04 Cristian Magherusan-Stanciu — emulation: implement change_fdguard_np (syscall 444) |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/misc/sysctl_sysctl.c` | `@@ -7,12 +7,15 @@` | `91b85e2048` 2026-11-06 Lubos Dolezel — emulation: add sysctl.proc_translated |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/bsdthread/bsdthread_create.c` | `@@ -69,9 +70,18 @@ long sys_bsdthread_create(void* thread_start, void* arg,` | `b2eff8b58e` 2026-11-12 Lubos Dolezel — bsdthread_create: report a failed native thread creation as EAGAIN |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/proc_info.c` | `@@ -7,6 +7,7 @@` | `f5d5e2da1d` 2026-11-03 Cristian Magherusan-Stanciu — proc_info: list every process in proc_listpids |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/proc_info.c` | `@@ -360,7 +658,7 @@ static long _proc_pidinfo_pidthreadinfo(int32_t pid, uint64_t thread_handle, voi` | `e787375797` 2026-11-19 Lubos Dolezel — libsystem_kernel: proc_pidfdinfo PROC_PIDFDKQUEUEINFO, silent EINVAL for unknown flavors |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/stat/fstatfs.c` | `@@ -31,12 +36,9 @@ long sys_fstatfs(int fd, struct bsd_statfs* buf)` | `63436e8957` 2026-11-15 Luboš Doležel — Merge pull request #112 from darlinghq/fstatfs-iosize *(file-level fallback — no pickaxe match for this hunk)* |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/posix_spawn.c` | `@@ -27,6 +27,7 @@` | `814c501076` 2026-11-07 Lubos Dolezel — posix_spawn: leave Darling's descriptors alone for POSIX_SPAWN_CLOEXEC_DEFAULT |
| `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/psynch/psynch_cvsignal.h` | `@@ -3,7 +3,7 @@` | `9903e29937` 2026-09-21 Cristian Magherusan-Stanciu — fix(psynch): stop truncating the 64-bit cvsignal arguments |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/psynch/psynch_cvbroad.c` | `@@ -10,7 +10,7 @@ long sys_psynch_cvbroad(void* cv, uint64_t cvlsgen, uint64_t cvudgen, uint32_t f` | `9903e29937` 2026-09-21 Cristian Magherusan-Stanciu — fix(psynch): stop truncating the 64-bit cvsignal arguments |
| `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/psynch/psynch_cvsignal.c` | `@@ -6,7 +6,7 @@` | `9903e29937` 2026-09-21 Cristian Magherusan-Stanciu — fix(psynch): stop truncating the 64-bit cvsignal arguments |
| `darling/src/libsystem_kernel/emulation/src/conversion/signal/sigaction.c` | `@@ -40,6 +40,12 @@ void handler_linux_to_bsd(int linux_signum, struct linux_siginfo* info, void* ct` | `ea2abb47fd` 2026-11-11 Lubos Dolezel — signals: honor sa_mask and report the fault address on x86 |
| `gen/bsdsyscalls/___fork.S` | `@@ -53,9 +53,11 @@ LEAF(___fork, 0)` | `c4d6e1fc5f` 2026-11-08 Lubos Dolezel — libsyscall: return -1 and set errno when fork or vfork fails |
| `gen/bsdsyscalls/___fork.S` | `@@ -84,10 +86,12 @@ LEAF(___fork, 0)` | `c4d6e1fc5f` 2026-11-08 Lubos Dolezel — libsyscall: return -1 and set errno when fork or vfork fails |
| `gen/bsdsyscalls/___vfork.S` | `@@ -106,10 +106,12 @@ LEAF(___vfork, 0)` | `c4d6e1fc5f` 2026-11-08 Lubos Dolezel — libsyscall: return -1 and set errno when fork or vfork fails |

### `src/external/metal/deps/indium` — 20 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `include/indium/render-command-encoder.hpp` | `@@ -31,7 +40,7 @@ namespace Indium {` | `aec6c882d2` 2026-11-07 Lubos Dolezel — indium: extend the encoder and device interface |
| `include/iridium/iridium.hpp` | `@@ -1,6 +1,7 @@` | `b8ac30c1f3` 2026-09-26 Cristian Magherusan-Stanciu — [iridium] Add includes that current libstdc++ no longer provides transitively |
| `private-include/indium/command-encoder.private.hpp` | `@@ -1,6 +1,7 @@` | `1d6d09be97` 2026-10-08 Cristian Magherusan-Stanciu — indium: size descriptor address tables by shader bindings |
| `private-include/indium/command-encoder.private.hpp` | `@@ -188,10 +414,4 @@ namespace Indium {` | `5ec66be518` 2026-12-03 Cristian Magherusan-Stanciu — Argument buffers: empty descriptors for unencoded array elements, counted pools, pipeline-wide limits *(file-level fallback — no pickaxe match for this hunk)* |
| `private-include/indium/dynamic-vk.hpp` | `@@ -120,6 +134,7 @@ namespace Indium {` | `b532a5377f` 2026-11-17 Lubos Dolezel — Keep pipelines and translated libraries in caches |
| `private-include/indium/dynamic-vk.hpp` | `@@ -138,6 +153,7 @@ namespace Indium {` | `b532a5377f` 2026-11-17 Lubos Dolezel — Keep pipelines and translated libraries in caches |
| `private-include/indium/dynamic-vk.hpp` | `@@ -169,6 +187,7 @@ namespace Indium {` | `6878c8517a` 2026-11-17 Lubos Dolezel — Submit on a queue thread, call handlers in order on a handler thread and release a command buffer's resources when it retires |
| `private-include/indium/render-command-encoder.private.hpp` | `@@ -53,7 +80,7 @@ namespace Indium {` | `aec6c882d2` 2026-11-07 Lubos Dolezel — indium: extend the encoder and device interface |
| `private-include/indium/texture.private.hpp` | `@@ -102,6 +104,7 @@ namespace Indium {` | `cf649a5b97` 2026-11-07 Lubos Dolezel — indium: fix texture view synchronisation and depth/stencil descriptors |
| `private-include/indium/texture.private.hpp` | `@@ -150,6 +155,7 @@ namespace Indium {` | `cf649a5b97` 2026-11-07 Lubos Dolezel — indium: fix texture view synchronisation and depth/stencil descriptors |
| `private-include/indium/types.private.hpp` | `@@ -187,7 +188,7 @@ namespace Indium {` | `9f1d1cf9c4` 2026-11-15 Lubos Dolezel — Support A8Unorm, stencil-only views and pixel-format views of textures |
| `private-include/iridium/dynamic-llvm.hpp` | `@@ -107,6 +132,7 @@ namespace Iridium {` | `69f758abb4` 2026-11-06 Lubos Dolezel — iridium: emit structured control flow for loops and branches |
| `private-include/iridium/spirv.hpp` | `@@ -372,6 +383,7 @@ struct std::hash<Iridium::SPIRV::Type> {` | `67a3c8257e` 2026-11-06 Lubos Dolezel — iridium: translate more AIR instructions and Metal library functions |
| `private-include/iridium/spirv.hpp` | `@@ -485,7 +498,7 @@ namespace Iridium {` | `f762e9ece4` 2026-12-04 Cristian Magherusan-Stanciu — Iridium: translate convert-to-bool, air.pack, and cube read/write (#138) *(file-level fallback — no pickaxe match for this hunk)* |
| `src/indium/command-buffer.cpp` | `@@ -202,11 +829,13 @@ void Indium::PrivateCommandBuffer::commit() {` | `3ea7f9170f` 2026-11-16 Lubos Dolezel — Add events, shared events and fences |
| `src/iridium/air.cpp` | `@@ -425,7 +1115,7 @@ void Iridium::AIR::Function::analyze(SPIRV::Builder& builder, OutputInfo& output` | `c24e007553` 2026-09-26 Cristian Magherusan-Stanciu — [iridium] Stop dereferencing opaque pointers when analysing AIR |
| `src/iridium/air.cpp` | `@@ -670,7 +1453,7 @@ void Iridium::AIR::Function::analyze(SPIRV::Builder& builder, OutputInfo& output` | `09fa388bcc` 2026-11-19 Lubos Dolezel — iridium: give compute thread builtins the type of the kernel parameter |
| `src/iridium/spirv.cpp` | `@@ -19,6 +20,7 @@ bool Iridium::SPIRV::Type::operator==(const Type& other) const {` | `67a3c8257e` 2026-11-06 Lubos Dolezel — iridium: translate more AIR instructions and Metal library functions |
| `src/iridium/spirv.cpp` | `@@ -934,7 +951,7 @@ void* Iridium::SPIRV::Builder::finalize(size_t& outputSize) {` | `67a3c8257e` 2026-11-06 Lubos Dolezel — iridium: translate more AIR instructions and Metal library functions |
| `include/indium/blit-command-encoder.hpp` | `@@ -28,13 +28,13 @@ namespace Indium {` | `aec6c882d2` 2026-11-07 Lubos Dolezel — indium: extend the encoder and device interface |

### `src/external/darlingserver` — 17 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `duct-tape/pthread/kern_synch.c` | `@@ -1162,8 +1163,19 @@ _psynch_cvwait(__unused proc_t p, user_addr_t cv, uint64_t cvlsgen,` | `b81eb72920` 2026-11-16 Cristian Magherusan-Stanciu — fix(psynch): drop the mutex when a condition wait is already signaled |
| `duct-tape/src/misc.c` | `@@ -48,6 +48,9 @@ ssize_t getrandom(void* buf, size_t buflen, unsigned int flags);` | `7d7c07843c` 2026-11-06 Lubos Dolezel — darlingserver: skip log message formatting for disabled levels |
| `duct-tape/src/stubs.c` | `@@ -144,7 +153,12 @@ boolean_t ml_set_interrupts_enabled(boolean_t enable) {` | `e20b83230a` 2026-11-18 Lubos Dolezel — duct-tape: spin for short delays, as XNU does |
| `duct-tape/src/task.c` | `@@ -585,7 +615,7 @@ kern_return_t task_restartable_ranges_synchronize(task_t task) {` | `4e5187980b` 2026-11-16 designgears — duct-tape: answer every guest-reachable Mach routine instead of dtape_stub_unsafe() |
| `duct-tape/src/thread.c` | `@@ -505,6 +507,15 @@ static void thread_continuation_callback(void* context) {` | `757f25402e` 2026-11-19 Lubos Dolezel — duct-tape: keep waiting when a thread is resumed without a wakeup |
| `duct-tape/src/thread.c` | `@@ -782,7 +822,7 @@ thread_set_state(` | `009614ac2d` 2026-10-17 lucannez64 — thread: forward the widened x86 32-bit debug state |
| `duct-tape/src/thread.c` | `@@ -1293,7 +1389,7 @@ kern_return_t thread_info(thread_t xthread, thread_flavor_t flavor, thread_info_` | `2cc4200e3b` 2026-12-04 Lubos Dolezel — duct-tape: answer x86_EXCEPTION_STATE32 and drop application names from comments |
| `duct-tape/xnu/osfmk/kern/timer_call.c` | `@@ -1003,6 +1010,9 @@ timer_queue_expire_with_options(` | `0dec1ec809` 2026-11-05 Lubos Dolezel — Arm the timer only after a call has reached the queue |
| `internal-include/darlingserver/logging.hpp` | `@@ -91,7 +95,9 @@ namespace DarlingServer {` | `7d7c07843c` 2026-11-06 Lubos Dolezel — darlingserver: skip log message formatting for disabled levels |
| `src/darlingserver.cpp` | `@@ -735,6 +861,12 @@ int main(int argc, char** argv) {` | `14146042f6` 2026-11-06 Lubos Dolezel — darlingserver: don't let SIGPIPE from dead clients kill the server |
| `src/logging.cpp` | `@@ -22,6 +22,8 @@` | `7d7c07843c` 2026-11-06 Lubos Dolezel — darlingserver: skip log message formatting for disabled levels |
| `src/logging.cpp` | `@@ -53,17 +56,22 @@ DarlingServer::Log::Stream::~Stream() {` | `7d7c07843c` 2026-11-06 Lubos Dolezel — darlingserver: skip log message formatting for disabled levels |
| `src/message.cpp` | `@@ -530,7 +744,7 @@ bool DarlingServer::MessageQueue::sendMany(int socket) {` | `14146042f6` 2026-11-06 Lubos Dolezel — darlingserver: don't let SIGPIPE from dead clients kill the server |
| `src/server.cpp` | `@@ -392,6 +525,7 @@ struct DTapeHooks {` | `7d7c07843c` 2026-11-06 Lubos Dolezel — darlingserver: skip log message formatting for disabled levels |
| `src/thread.cpp` | `@@ -43,6 +43,7 @@` | `cb27c1df03` 2026-11-19 Lubos Dolezel — Implement thread_info THREAD_EXTENDED_INFO |
| `src/thread.cpp` | `@@ -85,7 +200,22 @@ DarlingServer::Thread::Thread(std::shared_ptr<Process> process, NSID nsid, void*` | `6aad2ada3c` 2026-11-20 Lubos Dolezel — Creating a thread no longer reads the status of every thread of the process |
| `src/thread.cpp` | `@@ -106,11 +236,15 @@ DarlingServer::Thread::Thread(std::shared_ptr<Process> process, NSID nsid, void*` | `6aad2ada3c` 2026-11-20 Lubos Dolezel — Creating a thread no longer reads the status of every thread of the process |

### `src/external/dyld` — 14 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/dyld2.cpp` | `@@ -1299,7 +1336,9 @@ static void notifyBatchPartial(dyld_image_states state, bool orLater, dyld_image` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/dyld2.cpp` | `@@ -1322,8 +1361,15 @@ static void notifyBatchPartial(dyld_image_states state, bool orLater, dyld_image` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/dyld2.cpp` | `@@ -1333,6 +1379,8 @@ static void notifyBatchPartial(dyld_image_states state, bool orLater, dyld_image` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/dyldAPIsInLibSystem.cpp` | `@@ -2059,6 +2059,13 @@ void _dyld_atfork_prepare()` | `6c8ddff68e` 2026-11-06 Lubos Dolezel — libdyld: keep the global dyld lock usable in the child of a fork |
| `src/dyldAPIsInLibSystem.cpp` | `@@ -2066,6 +2073,9 @@ void _dyld_atfork_parent()` | `6c8ddff68e` 2026-11-06 Lubos Dolezel — libdyld: keep the global dyld lock usable in the child of a fork |
| `src/dyldAPIsInLibSystem.cpp` | `@@ -2074,6 +2084,10 @@ void _dyld_fork_child()` | `6c8ddff68e` 2026-11-06 Lubos Dolezel — libdyld: keep the global dyld lock usable in the child of a fork |
| `src/dyldLock.cpp` | `@@ -56,4 +56,24 @@ void dyldGlobalLockRelease()` | `6c8ddff68e` 2026-11-06 Lubos Dolezel — libdyld: keep the global dyld lock usable in the child of a fork |
| `src/dyldLock.h` | `@@ -64,5 +64,10 @@ extern void dyldGlobalLockInitialize()		__attribute__((visibility("hidden")));` | `6c8ddff68e` 2026-11-06 Lubos Dolezel — libdyld: keep the global dyld lock usable in the child of a fork |
| `src/ImageLoader.cpp` | `@@ -933,7 +933,7 @@ void ImageLoader::recursiveMakeDataReadOnly(const LinkContext& context)` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/ImageLoader.h` | `@@ -614,7 +614,7 @@ public:` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/ImageLoader.h` | `@@ -699,6 +699,7 @@ public:` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/ImageLoaderMachOCompressed.cpp` | `@@ -1209,7 +1209,7 @@ struct ThreadedBindData {` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/ImageLoaderMachOCompressed.cpp` | `@@ -1224,7 +1224,7 @@ void ImageLoaderMachOCompressed::makeDataReadOnly() const` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |
| `src/ImageLoaderMachOCompressed.h` | `@@ -69,7 +69,7 @@ public:` | `467de62003` 2026-09-15 Cristian Magherusan-Stanciu — fix(dyld): keep __DATA_CONST writable while objc maps images |

### `src/external/libkqueue` — 14 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/common/kevent.c` | `@@ -223,9 +237,12 @@ err_path:` | `3813b45dd1` 2026-10-24 Muness Castle — fix(kevent): accept successful receipts without output space |
| `src/common/knote.c` | `@@ -94,7 +104,7 @@ knote_delete(struct filter *filt, struct knote *kn)` | `caa21103b1` 2026-11-06 Lubos Dolezel — libkqueue: support EV_UDATA_SPECIFIC read and write registrations |
| `src/common/kqueue.c` | `@@ -135,6 +138,7 @@ kqueue_free(struct kqueue *kq)` | `83856bf9c4` 2026-11-13 Miguel Mercedes — drop inherited knotes across fork without deleting parent epoll state |
| `src/common/map.c` | `@@ -71,7 +83,7 @@ map_insert(struct map *m, int idx, void *ptr)` | `1b0b56404c` 2026-10-01 Lucas Francesco — Optimize map iteration and bounds checking, cap fd limit to 65536 |
| `src/common/map.c` | `@@ -106,7 +119,7 @@ map_replace(struct map *m, int idx, void *oldp, void *newp)` | `1b0b56404c` 2026-10-01 Lucas Francesco — Optimize map iteration and bounds checking, cap fd limit to 65536 |
| `src/common/map.c` | `@@ -128,7 +142,7 @@ map_delete(struct map *m, int idx)` | `1b0b56404c` 2026-10-01 Lucas Francesco — Optimize map iteration and bounds checking, cap fd limit to 65536 |
| `src/darling/listenregistry.c` | `@@ -32,12 +32,12 @@ void __darling_kqueue_register_listen(int fd)` | `591bef3b72` 2026-10-11 Fervi (IntinteDAO) — listenregistry, kqueue: fix heap allocation bounds, unregister OOB underflow, and add atfork reset |
| `src/linux/platform.c` | `@@ -58,6 +61,7 @@ linux_kqueue_init(struct kqueue *kq)` | `83856bf9c4` 2026-11-13 Miguel Mercedes — drop inherited knotes across fork without deleting parent epoll state |
| `src/linux/read.c` | `@@ -124,14 +130,19 @@ evfilt_read_copyout(struct kevent64_s *dst, struct knote *src, void *ptr)` | `38b08e254e` 2026-11-08 Lubos Dolezel — linux: store the FIONREAD count of a socket as an int |
| `src/linux/user.c` | `@@ -56,37 +56,32 @@ eventfd_raise(int evfd)` | `9f762dfb37` 2026-11-19 Lubos Dolezel — linux: do not block on a lowered EVFILT_USER eventfd in copyout |
| `src/linux/user.c` | `@@ -119,8 +131,8 @@ linux_evfilt_user_knote_create(struct filter *filt, struct knote *kn)` | `9f762dfb37` 2026-11-19 Lubos Dolezel — linux: do not block on a lowered EVFILT_USER eventfd in copyout |
| `src/linux/timer.c` | `@@ -181,7 +181,19 @@ evfilt_timer_copyout(struct kevent64_s *dst, struct knote *src, void *ptr)` | `b0c901f62b` 2026-11-19 Lubos Dolezel — linux: do not block on a timerfd that has no expiration in copyout |
| `src/linux/write.c` | `@@ -23,6 +23,7 @@` | `c2534d2f15` 2026-11-19 Lubos Dolezel — Report free write-buffer space as EVFILT_WRITE data |
| `src/linux/write.c` | `@@ -49,12 +94,8 @@ evfilt_socket_copyout(struct kevent64_s *dst, struct knote *src, void *ptr)` | `c2534d2f15` 2026-11-19 Lubos Dolezel — Report free write-buffer space as EVFILT_WRITE data |

### `src/external/iokitd` — 11 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/IOSurfaceRoot.mm` | `@@ -50,7 +70,8 @@ IOSurfaceRoot::IOSurfaceRoot()` | `277245af37` 2026-10-25 zero — IOSurfaceRoot: do not pass a NULL X display to eglGetPlatformDisplay |
| `src/main.mm` | `@@ -127,6 +141,8 @@ int main(int argc, const char** argv)` | `c5717ca72c` 2026-11-07 Lubos Dolezel — iokitd: add the IOPMrootDomain and follow host sleep through logind |
| `src/stubs.c` | `@@ -325,20 +297,6 @@ kern_return_t is_io_service_add_notification` | `191ca0ab73` 2026-12-03 Cristian Magherusan-Stanciu — Publish the GPUs Vulkan knows as IOAccelerators, findable by registry ID *(file-level fallback — no pickaxe match for this hunk)* |
| `src/stubs.c` | `@@ -439,22 +397,6 @@ kern_return_t is_io_object_get_bundle_identifier` | `191ca0ab73` 2026-12-03 Cristian Magherusan-Stanciu — Publish the GPUs Vulkan knows as IOAccelerators, findable by registry ID *(file-level fallback — no pickaxe match for this hunk)* |
| `src/stubs.c` | `@@ -642,18 +570,6 @@ kern_return_t is_io_server_version` | `191ca0ab73` 2026-12-03 Cristian Magherusan-Stanciu — Publish the GPUs Vulkan knows as IOAccelerators, findable by registry ID *(file-level fallback — no pickaxe match for this hunk)* |
| `src/IOObject.cpp` | `@@ -64,12 +69,15 @@ IOObject::IOObject()` | `0715924b47` 2026-11-06 Lubos Dolezel — iokitd: deliver no-senders notifications to the object's own port |
| `src/IOObject.cpp` | `@@ -113,12 +121,30 @@ boolean_t IOObject::deathNotify(mach_msg_header_t *request, mach_msg_header_t *r` | `0715924b47` 2026-11-06 Lubos Dolezel — iokitd: deliver no-senders notifications to the object's own port |
| `src/IOService.h` | `@@ -23,6 +23,11 @@` | `9c69b832ec` 2026-11-06 Lubos Dolezel — iokitd: implement interest notifications and add_notification_bin_64 |
| `src/IOUserClient.h` | `@@ -28,7 +28,8 @@` | `323393e8a8` 2026-11-06 Lubos Dolezel — iokitd: implement IOServiceOpen, IOServiceClose and matching_service_bin |
| `src/PowerAssertions.mm` | `@@ -19,9 +19,11 @@` | `9fb439fad2` 2026-11-07 Lubos Dolezel — iokitd: back power assertions with host inhibitors |
| `src/IORegistryEntry.h` | `@@ -32,8 +34,8 @@ public:` | `2640b6210a` 2026-11-06 Lubos Dolezel — iokitd: own plane names and detach registry entries on destruction |

### `src/external/libnetwork` — 10 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `include/nw/interface.h` | `@@ -25,6 +25,14 @@` | `8136b613bc` 2026-11-13 Lubos Dolezel — Implement nw_path_monitor and the path query functions |
| `include/nw/path.h` | `@@ -85,7 +94,6 @@ void* nw_path_endpoint_is_always_satisfied(void);` | `ec6dde037c` 2026-11-25 Lubos Dolezel — nw: hide placeholder stubs from SDK users, add tracker-name SPI *(file-level fallback — no pickaxe match for this hunk)* |
| `src/nw/nw.m` | `@@ -76,11 +76,11 @@ void network_release(void* network_object) {` | `8136b613bc` 2026-11-13 Lubos Dolezel — Implement nw_path_monitor and the path query functions |
| `src/nw/path.m` | `@@ -70,7 +150,6 @@ DARLING_NW_STUB(nw_path_endpoint_is_always_satisfied);` | `8754a3c89b` 2026-11-14 Lubos Dolezel — nw: give the connection, endpoint, listener, parameters, path and protocol functions their real prototypes *(file-level fallback — no pickaxe match for this hunk)* |
| `src/nw/path.m` | `@@ -110,7 +189,6 @@ DARLING_NW_STUB(nw_path_get_scoped_interface_index);` | `8754a3c89b` 2026-11-14 Lubos Dolezel — nw: give the connection, endpoint, listener, parameters, path and protocol functions their real prototypes *(file-level fallback — no pickaxe match for this hunk)* |
| `src/nw/path.m` | `@@ -122,7 +200,6 @@ DARLING_NW_STUB(nw_path_ipv6_default_address);` | `8754a3c89b` 2026-11-14 Lubos Dolezel — nw: give the connection, endpoint, listener, parameters, path and protocol functions their real prototypes *(file-level fallback — no pickaxe match for this hunk)* |
| `src/nw/path.m` | `@@ -138,13 +215,6 @@ DARLING_NW_STUB(nw_path_link_quality_abort);` | `8754a3c89b` 2026-11-14 Lubos Dolezel — nw: give the connection, endpoint, listener, parameters, path and protocol functions their real prototypes *(file-level fallback — no pickaxe match for this hunk)* |
| `src/nw/path.m` | `@@ -167,7 +237,6 @@ DARLING_NW_STUB(nw_path_trigger_inactive_cellular_agent_if_necessary);` | `8754a3c89b` 2026-11-14 Lubos Dolezel — nw: give the connection, endpoint, listener, parameters, path and protocol functions their real prototypes *(file-level fallback — no pickaxe match for this hunk)* |
| `src/nw/path.m` | `@@ -177,8 +246,7 @@ int32_t nw_path_get_flow_divert_unit(nw_path_t path) {` | `8136b613bc` 2026-11-13 Lubos Dolezel — Implement nw_path_monitor and the path query functions |
| `src/nw/path.m` | `@@ -202,13 +270,35 @@ bool nw_path_is_expensive(nw_path_t path) {` | `8136b613bc` 2026-11-13 Lubos Dolezel — Implement nw_path_monitor and the path query functions |

### `src/external/security` — 10 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `OSX/libsecurity_codesigning/lib/StaticCode.cpp` | `@@ -1328,8 +1332,14 @@ void SecStaticCode::validateResources(SecCSFlags flags)` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `OSX/libsecurity_codesigning/lib/reqparser.cpp` | `@@ -64,6 +70,7 @@ PluginHost::PluginHost()` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions *(file-level fallback — no pickaxe match for this hunk)* |
| `trust/trustd/SecRevocationNetworking.m` | `@@ -358,6 +358,11 @@ static ValidUpdateRequest *request = nil;` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `trust/trustd/TrustURLSessionCache.m` | `@@ -44,6 +44,15 @@ static NSTimeInterval TrustURLSessionGetResourceTimeout(void) {` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `trust/trustd/TrustURLSessionCache.m` | `@@ -58,6 +67,11 @@ static NSTimeInterval TrustURLSessionGetResourceTimeout(void) {` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `trust/trustd/TrustURLSessionCache.m` | `@@ -82,6 +96,9 @@ static NSTimeInterval TrustURLSessionGetResourceTimeout(void) {` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `trust/trustd/TrustURLSessionDelegate.m` | `@@ -283,6 +283,10 @@ NSString *kSecTrustRequestHeaderUUID = @"X-Apple-Request-UUID";` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `trust/trustd/trustdFileHelper/main.m` | `@@ -12,10 +12,13 @@` | `6fb95d784a` 2026-10-21 Fervi (IntinteDAO) — security: keep trustd running and guard missing url sessions |
| `OSX/CMakeLists.txt` | `@@ -67,8 +83,7 @@ if (BUILD_TARGET_64BIT)` | `13ff0b33d0` 2026-11-21 Lubos Dolezel — build: generate an export list for every slice |
| `OSX/CMakeLists.txt` | `@@ -108,8 +123,7 @@ if (BUILD_TARGET_32BIT)` | `13ff0b33d0` 2026-11-21 Lubos Dolezel — build: generate an export list for every slice |

### `src/external/metal` — 9 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `include/Metal/MTLCommandBuffer.h` | `@@ -16,6 +16,7 @@ METAL_DECLARATIONS_BEGIN` | `5dd5ba49b1` 2026-09-28 Cristian Magherusan-Stanciu — feat(metal): expose MTLBlitCommandEncoder for texture and buffer copies |
| `include/Metal/MTLCommandBuffer.h` | `@@ -25,6 +26,15 @@ typedef NS_ENUM(NSUInteger, MTLDispatchType) {` | `45f656ca4e` 2026-11-15 Lubos Dolezel — Add command buffer status and times, and more ways to make a command buffer |
| `include/Metal/MTLRenderCommandEncoder.h` | `@@ -98,10 +108,10 @@ typedef struct MTLViewport {` | `d7ac0b7c43` 2026-11-06 Lubos Dolezel — Metal: fix MTLScissorRect field order |
| `private-include/Metal/MTLBufferInternal.h` | `@@ -13,7 +13,7 @@` | `d76a7783a5` 2026-11-07 Lubos Dolezel — Metal: read Indium objects without message sends in encoders |
| `private-include/Metal/MTLRenderPipelineInternal.h` | `@@ -39,7 +39,7 @@ METAL_DECLARATIONS_BEGIN` | `d76a7783a5` 2026-11-07 Lubos Dolezel — Metal: read Indium objects without message sends in encoders |
| `private-include/Metal/MTLTextureInternal.h` | `@@ -37,7 +37,7 @@ MTL_EXPORT` | `d76a7783a5` 2026-11-07 Lubos Dolezel — Metal: read Indium objects without message sends in encoders |
| `src/Metal/MTLDevice.mm` | `@@ -133,6 +240,7 @@ void MTLRemoveDeviceObserver(id<NSObject> observer) {` | `6533078043` 2026-11-07 Lubos Dolezel — Metal: let the platform settings choose and describe the GPU |
| `src/Metal/MTLRenderCommandEncoder.mm` | `@@ -96,11 +502,11 @@ MTL_UNSUPPORTED_CLASS` | `d76a7783a5` 2026-11-07 Lubos Dolezel — Metal: read Indium objects without message sends in encoders |
| `src/Metal/MTLRenderCommandEncoder.mm` | `@@ -502,9 +916,9 @@ MTL_UNSUPPORTED_CLASS` | `bc2a516752` 2026-10-08 Cristian Magherusan-Stanciu — metal: create the depth and stencil attachment descriptors on first use |

### `src/external/corefoundation` — 8 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `CFRunLoop.c` | `@@ -2828,6 +2891,10 @@ void CFRunLoopPerformBlock(CFRunLoopRef rl, CFTypeRef mode, void (^block)(void))` | `3818f49837` 2026-10-12 lucannez64 — CFRunLoop: ignore NULL sources in add, remove and contains |
| `CMakeLists.txt` | `@@ -123,6 +123,7 @@ set(cf_sources` | `ac10f56cad` 2026-09-14 Cristian Magherusan-Stanciu — Add NSConstantArray, NSConstantDictionary and empty collection singletons |
| `NSArray.m` | `@@ -1730,7 +1739,7 @@ SINGLETON_RR()` | `e7e8c6f214` 2026-11-13 Lubos Dolezel — NSArray, NSDictionary: accept a NULL error pointer in the ContentsOfURL:error: loaders |
| `NSDictionary.m` | `@@ -509,7 +509,7 @@ SINGLETON_RR()` | `e7e8c6f214` 2026-11-13 Lubos Dolezel — NSArray, NSDictionary: accept a NULL error pointer in the ContentsOfURL:error: loaders |
| `NSDictionary.m` | `@@ -732,7 +732,7 @@ SINGLETON_RR()` | `e7e8c6f214` 2026-11-13 Lubos Dolezel — NSArray, NSDictionary: accept a NULL error pointer in the ContentsOfURL:error: loaders |
| `NSNumber.m` | `@@ -401,6 +493,7 @@ CF_PRIVATE` | `16aebf2c70` 2026-11-07 Lubos Dolezel — CoreFoundation: report equal numbers as equal from _reverseCompare: |
| `NSURL.m` | `@@ -43,6 +43,7 @@ NSString *const NSURLLinkCountKey = @"NSURLLinkCountKey";` | `3db5a97ed3` 2026-09-14 Cristian Magherusan-Stanciu — Add NSURLContentTypeKey, clock/day-change notifications and language confidence keys |
| `NSCalendar.m` | `@@ -15,22 +15,22 @@ extern CFDateRef CFCalendarCopyGregorianStartDate(CFCalendarRef calendar);` | `2f23e2b415` 2026-10-09 Cristian Magherusan-Stanciu — nscalendar: make NSCalendarIdentifier constants the CF identifier strings |

### `src/external/compiler-rt` — 5 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `lib/builtins/CMakeLists.txt` | `@@ -29,8 +29,7 @@ set(GENERIC_SOURCES` | `4b20acca71` 2026-11-21 Lubos Dolezel — build: one object library and archive per enabled slice *(file-level fallback — no pickaxe match for this hunk)* |
| `lib/builtins/atomic.c` | `@@ -159,7 +159,7 @@ static __inline Lock *lock_for_pointer(void *ptr) {` | `64ef6f02b9` 2026-11-06 Lubos Dolezel — compiler-rt: build the __atomic_* library calls |
| `lib/builtins/atomic.c` | `@@ -173,9 +173,9 @@ void __atomic_load_c(int size, void *src, void *dest, int model) {` | `64ef6f02b9` 2026-11-06 Lubos Dolezel — compiler-rt: build the __atomic_* library calls |
| `lib/builtins/atomic.c` | `@@ -190,7 +190,7 @@ void __atomic_store_c(int size, void *dest, void *src, int model) {` | `64ef6f02b9` 2026-11-06 Lubos Dolezel — compiler-rt: build the __atomic_* library calls |
| `lib/builtins/atomic.c` | `@@ -211,7 +211,7 @@ int __atomic_compare_exchange_c(int size, void *ptr, void *expected,` | `64ef6f02b9` 2026-11-06 Lubos Dolezel — compiler-rt: build the __atomic_* library calls |

### `src/external/Libinfo` — 4 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `darling-resolver/resolver.c` | `@@ -58,7 +85,7 @@ dr_hostbyname(si_mod_t *si, const char *name, int af, const char *interface, uin` | `e7dc5728bb` 2026-10-06 ztancrell — darling-resolver: each DNS query has resolver state of its own |
| `darling-resolver/resolver.c` | `@@ -144,7 +171,7 @@ dr_hostbyaddr(si_mod_t *si, const void *addr, int af, const char *interface, uin` | `e7dc5728bb` 2026-10-06 ztancrell — darling-resolver: each DNS query has resolver state of its own |
| `darling-resolver/resolver.c` | `@@ -240,7 +267,7 @@ dr_addrinfo(si_mod_t *si, const void *node, const void *serv, uint32_t family, u` | `e7dc5728bb` 2026-10-06 ztancrell — darling-resolver: each DNS query has resolver state of its own |
| `darling-resolver/resolver.c` | `@@ -279,7 +306,7 @@ dr_addrinfo(si_mod_t *si, const void *node, const void *serv, uint32_t family, u` | `e7dc5728bb` 2026-10-06 ztancrell — darling-resolver: each DNS query has resolver state of its own |

### `src/external/foundation` — 4 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/NSNotificationCenter.m` | `@@ -23,6 +27,7 @@` | `98a996e96c` 2026-10-28 MintMachineHQ — foundation: hold NSNotificationCenter observers as zeroing weak refs |
| `src/NSNotificationCenter.m` | `@@ -35,7 +40,6 @@` | `2cff0262a5` 2026-09-23 Cristian Magherusan-Stanciu — Foundation: expose RunLoop.main, perform(inModes:block:) and NotificationCenter.default *(file-level fallback — no pickaxe match for this hunk)* |
| `src/NSNotificationCenter.m` | `@@ -173,7 +210,7 @@` | `98a996e96c` 2026-10-28 MintMachineHQ — foundation: hold NSNotificationCenter observers as zeroing weak refs |
| `src/NSNotificationCenter.m` | `@@ -188,7 +225,7 @@` | `98a996e96c` 2026-10-28 MintMachineHQ — foundation: hold NSNotificationCenter observers as zeroing weak refs |

### `src/external/libplatform` — 4 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/string/generic/bzero.c` | `@@ -23,6 +23,10 @@` | `190a70470e` 2026-11-07 Lubos Dolezel — libplatform: add AVX2 paths to memmove, memset, memcmp and memchr |
| `src/string/generic/memcmp.c` | `@@ -48,6 +164,8 @@ _platform_memcmp(const void *s1, const void *s2, size_t n)` | `190a70470e` 2026-11-07 Lubos Dolezel — libplatform: add AVX2 paths to memmove, memset, memcmp and memchr *(file-level fallback — no pickaxe match for this hunk)* |
| `src/string/generic/memmove.c` | `@@ -34,6 +34,10 @@` | `190a70470e` 2026-11-07 Lubos Dolezel — libplatform: add AVX2 paths to memmove, memset, memcmp and memchr |
| `src/simple/asl.c` | `@@ -290,7 +290,9 @@ _simple_asl_send(_SIMPLE_STRING __b)` | `5df459e8b9` 2026-11-23 Cristian Magherusan-Stanciu — simple: do not block _simple_asl_send on a full log socket |

### `src/external/corecrypto` — 3 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/ccder.c` | `@@ -333,26 +342,40 @@ const uint8_t *ccder_decode_tag(ccder_tag *tagp, const uint8_t *der, const uint8` | `2a667fb809` 2026-10-12 lucannez64 — corecrypto: bound DER decoding to der_end and check the tag |
| `src/ccder.c` | `@@ -360,6 +383,10 @@ ccder_decode_constructed_tl(ccder_tag expected_tag, const uint8_t **body_end,` | `2a667fb809` 2026-10-12 lucannez64 — corecrypto: bound DER decoding to der_end and check the tag |
| `src/ccder.c` | `@@ -441,6 +469,8 @@ const uint8_t *ccder_decode_bitstring(const uint8_t **bit_string,` | `2a667fb809` 2026-10-12 lucannez64 — corecrypto: bound DER decoding to der_end and check the tag |

### `src/external/cfnetwork` — 3 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/Host/CFHost.c` | `@@ -2221,9 +2221,9 @@ CFHostCancelInfoResolution(CFHostRef theHost, CFHostInfoType info) {` | `890e8778ef` 2026-10-16 Hitalo M. — CFHost: keep the host alive for its cancellation source |
| `src/URL/CFURLConnection.c` | `@@ -455,7 +458,7 @@ static void connectionDecodeData(struct _CFURLConnection *connection, CFDataRef` | `351298f961` 2026-11-13 Lubos Dolezel — CFURLConnection: offer TLS 1.2, inflate on the connection's own stream, pass unknown encodings through |
| `src/URL/NSCFURLSession.m` | `@@ -374,9 +437,7 @@` | `f6da418a5e` 2026-12-04 Lubos Dolezel — NSURLSession: implement getAllTasksWithCompletionHandler: *(file-level fallback — no pickaxe match for this hunk)* |

### `src/external/objc4` — 2 hunks (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `runtime/objc-private.h` | `@@ -886,6 +886,9 @@ inline void* operator new(std::size_t size, const std::nothrow_t&) noexcept(true` | `906ae12fc6` 2026-10-12 lucannez64 — objc: define sized operator delete with the private allocator |
| `runtime/objc-os.h` | `@@ -719,7 +719,12 @@ template <bool Debug> class mutex_tt;` | `efffe2cb10` 2026-11-15 Lubos Dolezel — Make objc lock debugging opt-in with DARLING_OBJC_LOCKDEBUG |

### `src/external/configd` — 1 hunk (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `darling/src/dnsinfo/dnsinfo.c` | `@@ -180,36 +131,3 @@ _dns_configuration_ack		(dns_config_t	*config,` | `2898627a89` 2026-11-07 Lubos Dolezel — dnsinfo: report /etc/resolv.conf through dns_configuration_copy *(file-level fallback — no pickaxe match for this hunk)* |

### `src/external/libdispatch` — 1 hunk (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/queue.c` | `@@ -5355,8 +5356,8 @@ _dispatch_channel_invoke_checks(dispatch_channel_t dch,` | `49e1d6ce03` 2026-11-23 DaniD3v — fix(queue): drain anonymous workloops without the sentinel dereference |

### `src/external/libpthread` — 1 hunk (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/pthread_cond.c` | `@@ -388,15 +388,22 @@ _pthread_psynch_cond_signal(pthread_cond_t *cond, bool broadcast,` | `b60b2cd9bd` 2026-11-16 Cristian Magherusan-Stanciu — fix(cond): repair a persistent S > L state in condition signal |

### `src/external/libxpc` — 1 hunk (+0 whole files) already upstream

| file | hunk | upstream commit |
|---|---|---|
| `src/pipe.m` | `@@ -581,7 +621,7 @@ retry:` | `fc44a29c85` 2026-10-12 lucannez64 — pipe: hand the caller an owned reference to received messages |

## 3b. Added files upstream now carries itself

The patch creates these paths and upstream has a file at the same path with different content — compare before keeping the fork's version:

* `.`: `src/CoreAudio/CoreAudioComponent/MatrixMixerAU.cpp`, `src/frameworks/CoreMedia/include/CoreMedia/CMFormatDescription.h`, `src/frameworks/CryptoTokenKit/src/TKTokenWatcher.m`, `src/frameworks/CoreServices/src/LaunchServices/LSHostOpen.h`, `src/frameworks/CoreServices/src/LaunchServices/LSHostOpen.c`, `src/frameworks/CoreServices/src/LaunchServices/LSHostOpenBus.h`, `src/frameworks/CoreServices/src/LaunchServices/LSHostOpenBus.c`, `src/frameworks/Accelerate/vecLib/vDSP/src/arith.c`, `src/frameworks/Accelerate/vecLib/vDSP/src/fft.c`, `src/shellspawn/shellspawn-fds.h`
* `src/external/cocotron`: `AppKit/NSAccessibilityCustomAction.m`, `AppKit/NSColorSampler.m`, `AppKit/NSMenuItemBadge.m`, `AppKit/NSNextStepFrame.m`, `AppKit/NSPreviewRepresentingActivityItem.m`, `AppKit/include/AppKit/NSAccessibilityCustomAction.h`, `AppKit/include/AppKit/NSColorSampler.h`, `AppKit/include/AppKit/NSMenuItemBadge.h`, `AppKit/include/AppKit/NSPreviewRepresentingActivityItem.h`, `QuartzCore/CAEDRMetadata.m`, `QuartzCore/include/QuartzCore/CAEDRMetadata.h`, `QuartzCore/include/QuartzCore/CATransformLayer.h`
* `src/external/xnu`: `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/guarded/change_fdguard_np.h`, `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/misc/mac_syscall.h`, `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/guarded/change_fdguard_np.c`, `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/mac_syscall.c`, `darling/src/libsystem_kernel/emulation/include/common/dc_mseal.h`, `darling/src/libsystem_kernel/emulation/include/common/dc_image_snapshot.h`, `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/misc/thread_selfusage.h`, `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/thread_selfusage.c`
* `src/external/metal/deps/indium`: `private-include/indium/memory-pool.private.hpp`, `private-include/indium/render-pass-key.private.hpp`
* `src/external/darlingserver`: `duct-tape/src/fileport.c`, `include/darlingserver/dc_entitlements.h`
* `src/external/iokitd`: `src/PowerSources.mm`, `src/IOPlatformExpertDevice.h`, `src/IOPlatformExpertDevice.mm`, `src/IOInterestNotification.h`, `src/IOInterestNotification.mm`, `src/IOPMrootDomain.h`, `src/IOPMrootDomain.mm`, `src/LogindSleep.c`, `src/LogindSleep.h`, `src/HostPowerInhibit.c`, `src/HostPowerInhibit.h`
* `src/external/metal`: `include/Metal/MTLArgument.h`, `include/Metal/MTLBlitCommandEncoder.h`, `private-include/Metal/MTLArgumentInternal.h`, `private-include/Metal/MTLBlitCommandEncoderInternal.h`, `private-include/Metal/MTLDeviceInfo.h`, `private-include/Metal/MTLSamplerStateInternal.h`, `private-include/Metal/MTLVertexDescriptorInternal.h`, `src/Metal/MTLArgument.mm`, `src/Metal/MTLBlitCommandEncoder.mm`
* `src/external/corefoundation`: `NSConstantCollections.m`
* `src/external/libplatform`: `private/platform/string_avx2.h`

## 4. Why none of this can be dropped in place

`scripts/prepare.py` fetches the submodules from the pinned superproject revision and then aborts unless every component's `HEAD` equals the revision the manifest records:

```
Wrong revision for src/external/libcxx: expected <manifest revision>, got <gitlink>
```

For every component that revision is the gitlink of the pinned superproject, so a component pin cannot move on its own and a patch must keep applying to the revision that is pinned. The hunks listed in §3 are redundant relative to **current upstream**, not relative to the revisions this tree builds; they become droppable in the same step that moves the pins (the manifest superproject revision plus every component revision, followed by a re-splice).

`src/external/compiler-rt` is the clearest case: all five hunks exist upstream at `665038654451` (the revision current upstream darling records) but not at the pinned `5fd9bc0`, so `patches/compiler-rt.patch` is still required by this tree.

## 5. What still needs work

`git apply --3way` per file section against the new revisions gives the conflict map below (files where the fork's change and upstream's change touch the same region).

| component | new revision | files applied | already applied | conflict | failed |
|---|---|---:|---:|---:|---:|
| `src/external/cocotron` | `0e9e0990c4ec` | 33 | 2 | 124 | 5 |
| `.` | `4148f53725cb` | 53 | 3 | 94 | 4 |
| `src/external/xnu` | `f47a9512b0e2` | 61 | 2 | 71 | 2 |
| `src/external/metal/deps/indium` | `f762e9ece43f` | 19 | 0 | 41 | 0 |
| `src/external/darlingserver` | `111aba5f6d06` | 18 | 0 | 35 | 0 |
| `src/external/metal` | `7cf3a538e785` | 8 | 0 | 33 | 0 |
| `src/external/iokitd` | `4dbb5fea6cdc` | 12 | 0 | 31 | 0 |
| `src/external/libkqueue` | `472cd5020841` | 1 | 0 | 16 | 0 |
| `src/external/corefoundation` | `8b1f7896983d` | 4 | 0 | 8 | 0 |
| `src/external/foundation` | `7fec3eb3b17e` | 4 | 1 | 7 | 0 |
| `src/external/libplatform` | `b963c7bc677d` | 1 | 0 | 7 | 0 |
| `src/external/security` | `e4a73231c0b1` | 18 | 0 | 6 | 0 |
| `src/external/cfnetwork` | `b3e54d39fcea` | 1 | 0 | 6 | 0 |
| `src/external/corecrypto` | `00f15f513d62` | 0 | 0 | 4 | 0 |
| `src/external/dyld` | `ab752f942491` | 9 | 0 | 3 | 0 |
| `src/external/libnetwork` | `c49b1cac7422` | 1 | 0 | 3 | 0 |
| `src/external/libxpc` | `1e2c26e05e70` | 0 | 0 | 3 | 0 |
| `src/external/configd` | `9188a6c9ccab` | 0 | 0 | 2 | 0 |
| `src/external/IOKitUser` | `10e3f17273f5` | 2 | 0 | 1 | 0 |
| `src/external/Libinfo` | `7e9027281f09` | 0 | 0 | 1 | 0 |
| `src/external/OpenDirectory` | `b17bea0437c6` | 0 | 0 | 1 | 0 |
| `src/external/curl` | `098513685a84` | 0 | 0 | 1 | 0 |
| `src/external/libdispatch` | `820e37e0e793` | 1 | 0 | 1 | 0 |
| `src/external/libnotify` | `c3c3b83d4ae7` | 0 | 0 | 1 | 0 |
| `src/external/libpthread` | `a19a89daeb2d` | 1 | 0 | 1 | 0 |
| `src/external/libresolv` | `03e65dc11814` | 0 | 0 | 1 | 0 |
| `src/external/libtrace` | `733930ed0a93` | 0 | 0 | 1 | 0 |
| `src/external/objc4` | `cd6df9953017` | 3 | 0 | 1 | 0 |
| `src/external/compiler-rt` | `665038654451` | 2 | 0 | 0 | 0 |
| `src/external/libcxx` | `43a964e4aaac` | 1 | 0 | 0 | 0 |
| `src/external/libcxxabi` | `e39adff5ef11` | 1 | 0 | 0 | 0 |
| `src/external/libmalloc` | `396c74102cac` | 2 | 0 | 0 | 0 |
| `src/external/cctools-port` | `538a29944ca9` | 0 | 0 | 0 | 2 |

* `src/external/cocotron` is the one exception: upstream darling records that component at `f9d4e966`, which `darlinghq/darling-cocotron` no longer serves (`upload-pack: not our ref`), so it is measured against `origin/master` (`0e9e0990`) instead. The hunk matches for this component in §3 and the conflict counts above refer to `0e9e0990`, not to the recorded gitlink.

Conflict-heavy files (first few per component):

* `src/external/cocotron`: `AppKit/CMakeLists.txt`, `AppKit/MacWorkspace.m`, `AppKit/NSAccessibility.m`, `AppKit/NSAccessibilityCustomAction.m`, `AppKit/NSAccessibilityRemoteUIElement.m`, `AppKit/NSAppearance.m`, `AppKit/NSApplication.m`, `AppKit/NSColor.subproj/NSColor.m` …
* `.`: `src/CoreAudio/AudioToolbox/AUGraph.cpp`, `src/CoreAudio/AudioToolbox/AudioComponentManager.mm`, `src/CoreAudio/AudioToolbox/AudioConverter.cpp`, `src/CoreAudio/AudioToolbox/AudioConverterImpl.cpp`, `src/CoreAudio/CoreAudio/AudioHardware.cpp`, `src/CoreAudio/CoreAudio/AudioHardwareImpl.cpp`, `src/CoreAudio/CoreAudio/AudioHardwareImpl.h`, `src/CoreAudio/CoreAudio/CMakeLists.txt` …
* `src/external/xnu`: `darling/src/libsystem_kernel/CMakeLists.txt`, `darling/src/libsystem_kernel/emulation/CMakeLists.txt`, `darling/src/libsystem_kernel/emulation/include/linux_premigration/resources/dserver-rpc-defs.h`, `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/guarded/change_fdguard_np.h`, `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/misc/mac_syscall.h`, `darling/src/libsystem_kernel/emulation/include/xnu_syscall/bsd/impl/psynch/ulock_wait.h`, `darling/src/libsystem_kernel/emulation/src/linux_premigration/ext/clock_gettime.c`, `darling/src/libsystem_kernel/emulation/src/linux_premigration/ext/file_handle.c` …
* `src/external/metal/deps/indium`: `include/indium/device.hpp`, `include/indium/library.hpp`, `include/indium/render-command-encoder.hpp`, `include/iridium/iridium.hpp`, `private-include/indium/blit-command-encoder.private.hpp`, `private-include/indium/buffer.private.hpp`, `private-include/indium/command-buffer.private.hpp`, `private-include/indium/command-encoder.private.hpp` …
* `src/external/darlingserver`: `CMakeLists.txt`, `duct-tape/CMakeLists.txt`, `duct-tape/include/darlingserver/duct-tape.h`, `duct-tape/include/darlingserver/duct-tape/hooks.h`, `duct-tape/internal-include/darlingserver/duct-tape/thread.h`, `duct-tape/pthread/kern_synch.c`, `duct-tape/src/fileport.c`, `duct-tape/src/host.c` …
* `src/external/metal`: `CMakeLists.txt`, `include/Metal/MTLCommandBuffer.h`, `include/Metal/MTLComputeCommandEncoder.h`, `include/Metal/MTLDepthStencilDescriptor.h`, `include/Metal/MTLDevice.h`, `include/Metal/MTLRenderCommandEncoder.h`, `include/Metal/MTLSamplerDescriptor.h`, `include/Metal/MTLStencilDescriptor.h` …
* `src/external/iokitd`: `CMakeLists.txt`, `src/IORegistryEntry.mm`, `src/IOSurfaceRoot.mm`, `src/PowerSources.mm`, `src/ServiceRegistry.h`, `src/ServiceRegistry.mm`, `src/main.mm`, `src/stubs-powermanagement.c` …
* `src/external/libkqueue`: `CMakeLists.txt`, `src/common/filter.c`, `src/common/kevent.c`, `src/common/knote.c`, `src/common/kqueue.c`, `src/common/map.c`, `src/common/private.h`, `src/darling/listenregistry.c` …
* `src/external/corefoundation`: `CFForwardingPrep.S`, `CFRunLoop.c`, `CFString.c`, `NSArray.m`, `NSConstantCollections.m`, `NSDictionary.m`, `NSNumber.m`, `NSCalendar.m`
* `src/external/foundation`: `CMakeLists.txt`, `include/Foundation/NSProcessInfo.h`, `include/Foundation/NSUserActivity.h`, `src/NSAppleEventManager.m`, `src/NSNotificationCenter.m`, `src/NSProcessInfo.m`, `src/NSAppleEventDescriptor.m`
* `src/external/libplatform`: `CMakeLists.txt`, `private/platform/string_avx2.h`, `src/string/generic/bzero.c`, `src/string/generic/memchr.c`, `src/string/generic/memcmp.c`, `src/string/generic/memmove.c`, `src/string/generic/memset_pattern.c`
* `src/external/security`: `OSX/libsecurity_codesigning/lib/reqparser.cpp`, `OSX/sec/Security/SecTrust.c`, `trust/trustd/CMakeLists.txt`, `trust/trustd/TrustURLSessionCache.h`, `OSX/CMakeLists.txt`, `OSX/sec/Security/SecECKey.m`
* `src/external/cfnetwork`: `include/CFNetwork/NSCFURLSession.h`, `src/Cookies/CFHTTPCookie.c`, `src/Stream/CFSocketStream.c`, `src/URL/CFURLConnection.c`, `src/URL/NSCFURLSession.m`, `src/URL/NSURLSession.m`
* `src/external/corecrypto`: `src/ccder.c`, `src/ccec.c`, `src/ccn.c`, `src/cczp.c`
* `src/external/dyld`: `src/ImageLoaderMachO.cpp`, `src/dyld2.cpp`, `src/dyldAPIs.cpp`
* `src/external/libnetwork`: `include/nw/interface.h`, `include/nw/path.h`, `src/nw/path.m`
* `src/external/libxpc`: `src/connection.m`, `src/event.m`, `src/pipe.m`
* `src/external/configd`: `darling/src/SystemConfiguration.fproj/stubs.c`, `darling/src/dnsinfo/dnsinfo.c`
* `src/external/IOKitUser`: `IOKitLib.c`
* `src/external/Libinfo`: `darling-resolver/resolver.c`
* `src/external/OpenDirectory`: `memberd-21.1/main.c`
* `src/external/curl`: `curl/lib/sendf.c`
* `src/external/libdispatch`: `src/queue.c`
* `src/external/libnotify`: `notifyd/CMakeLists.txt`
* `src/external/libpthread`: `src/pthread.c`
* `src/external/libresolv`: `res_send.c`
* `src/external/libtrace`: `libsystem_trace/unpack_buffer.m`
* `src/external/objc4`: `runtime/objc-runtime-new.mm`
* `src/external/cctools-port`: `cctools/ld64/src/3rd/strlcpy.h`, `cctools/ld64/src/3rd/strlcat.h`

## 6. Suggested order of work

1. **Move the pins as one step**: `manifest["revision"]` (the darling pin) and every component `revision`, taken from the gitlinks of that darling revision. `scripts/prepare.py` compares `HEAD` with `component['revision']` before it patches anything, so a component pin cannot be bumped on its own (see §4).
   Check that every gitlink of the chosen darling revision is fetchable before moving: darling `master` (`4148f5372`) records `src/external/cocotron` = `f9d4e966`, which `darlinghq/darling-cocotron` no longer serves, so a fresh `prepare.py` run fails fetching that submodule after three retries (`88558ba3`, 2026-12-04 08:28, still records the fetchable `b08d8a52`). Test it the way `prepare.py` will: `git submodule update --init --recursive --depth 1` in a clean checkout of the candidate revision, with the same remote and credentials, or at least `git -C <fresh clone> fetch <remote> <sha>` (the two cases above return 0 and `not our ref` respectively). `git cat-file -e` proves nothing — a cached object outlives the remote's copy — and a GitHub API lookup does not prove fetch access.
2. **Re-splice the patches** with `patchkit.py resplice`, dropping the hunks in §3 during that pass. It only accepts a checkout whose `HEAD` is the pinned revision, rewrites just the sections you name, and then re-applies the whole resulting patch to that pinned revision in a private index and byte-checks the named files. Resolve every non-applying file section in the checkout first, then pass all of those paths to one `resplice` call per component — a partial pass can leave the patch failing that whole-patch check. `resplice` refuses to write an empty patch and leaves the file unchanged (*"resplice would leave … empty (which validate.py rejects)"*), so where a patch ends up empty, delete the patch file and its manifest entry by hand. Checks for that pass: `python3 scripts/validate.py` and `python3 scripts/patchkit.py verify`.
3. **Land the generic fixes upstream first** (`darlinghq/*`) and reference them from the fork: the majority of the still-needed hunks are generic Darwin/macOS parity work (xnu syscall emulation, darlingserver RPC, libkqueue, libplatform, security) rather than League-specific code.
4. League-specific bits (`RCLOL_*`, seccomp plumbing, GPU/VRAM quirks, installer tooling) stay fork-local by design.

## 6b. How this was derived (and how to redo it)

No helper script is required — a clone of upstream darling plus clones of the component repositories are enough:

```sh
# 1. the revision each component has upstream today is the gitlink upstream darling records
git -C darling ls-tree <upstream-master> src/external/<component>
#    a submodule nested inside another one (src/external/metal/deps/indium) needs two steps,
#    because ls-tree cannot descend through a gitlink:
git -C darling ls-tree <upstream-master> src/external/metal   # -> <metal-revision>
git -C metal   ls-tree <metal-revision> deps/indium           # -> <indium-revision>

# 2. per file section of patches/<component>.patch, ask whether the hunk is still needed
git -C <component> show <pin>:<path>    # pre-image of the hunk
git -C <component> show <new>:<path>    # post-image already there => upstream has it
                                        # neither one there => the code moved

# 3. attribute an obsolete hunk to the upstream commit that introduced it
git -C <component> log -S'<an added line>' <pin>..<new> -- <path>

# 4. conflict map: apply each file section onto a worktree of the new revision
git -C <component> worktree add --detach /tmp/wt <new>
git -C /tmp/wt apply --3way --whitespace=nowarn -   # one file section at a time
```

The four scripts used for the bulk of this — `classify.py`, `rebase.py`, `attribute.py` and `gen_report.py` — are analysis-only and are deliberately not part of this repository. They are attached to the report gist (https://gist.github.com/celebratedfox9185/e5603177b65ce9b394deb2d71b4bc2d8) together with the three JSON files of this run and a README that lists the clone layout, the inputs they read and the environment variables that move them, so a maintainer can rerun the pass or audit the tables above.

## 7. Caveats

* *Already upstream* is decided by matching hunk text against the file at the new upstream revision; renamed/moved code can therefore show up as *needs rebase* even when the change is semantically present — the fuzzy column exists exactly for that.
* A clean `git apply --3way` is not a build test; nothing here was compiled.
* The rebase run used `git apply --3way` per file section, so a component marked *conflicted* still has all its non-conflicting files applied (see `rebased/`).

