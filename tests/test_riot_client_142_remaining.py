"""Offline contracts for the Riot Client 142 fixes ported from #157.

Upstream (darling ecc27af9, darling-cocotron df012cca6 and the other pinned
components) now carries most of them; the checks read the patched sources, and
the parts upstream lacks are darling-lol's pr175-riot-142-remaining patches of
the cocotron and darling series.
"""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patch_file, patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KERNEL = 'darling/src/libsystem_kernel/emulation/'
SELFUSAGE_NEW = [KERNEL + 'include/xnu_syscall/bsd/impl/misc/thread_selfusage.h',
                 KERNEL + 'src/xnu_syscall/bsd/impl/misc/thread_selfusage.c']


def patched(component, path):
    """The file as upstream and the component's series leave it."""
    import test_runtime_compatibility as sources
    return sources.CompatibilityChecks().patched(component, path)


def added_lines(section):
    return '\n'.join(line[1:] for line in section.splitlines()
                     if line.startswith('+') and not line.startswith('+++'))


def icc_profile():
    """Build the sRGB profile with the cocotron C behind CGColorSpaceCopyICCData.

    darling-lol #157 wrote its own sRGB profile builder; upstream
    darling-cocotron (pinned since df012cca6) synthesizes the profile of every
    named space in Onyx2D/O2ColorICC.m from the O2ColorConversion.m primaries.
    """
    compiler = shutil.which('cc')
    if compiler is None:
        raise unittest.SkipTest('needs a C compiler')
    header = patched('cocotron', 'Onyx2D/include/Onyx2D/O2ColorConversion.h')
    conversion = patched('cocotron', 'Onyx2D/O2ColorConversion.m').replace(
        '#include <Onyx2D/O2ColorConversion.h>', '')
    icc = patched('cocotron', 'Onyx2D/O2ColorICC.m')
    builder = icc[icc.index('typedef struct {\n    unsigned char *bytes;'):icc.index('static uint32_t readWord')]
    program = (
        '#include <stdint.h>\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n#include <math.h>\n'
        'typedef long CFIndex;\n'
        'typedef struct { int unused; } *CFDataRef;\n'
        'static CFDataRef CFDataCreate(void *allocator, const unsigned char *bytes, CFIndex length) {\n'
        '    fwrite(bytes, 1, length, stdout);\n    return (CFDataRef)1;\n}\n'
        + header + conversion + builder +
        'int main(void) {\n    O2ColorProfile profile;\n'
        '    if (!O2ColorProfileForName("kCGColorSpaceSRGB", &profile))\n        return 1;\n'
        '    return O2ColorProfileCopyICCData(&profile, "sRGB IEC61966-2.1") ? 0 : 1;\n}\n')
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / 'icc.c').write_text(program)
        subprocess.run([compiler, '-o', 'icc', 'icc.c', '-lm'], cwd=folder, check=True)
        return subprocess.run([str(Path(folder) / 'icc')], check=True, capture_output=True).stdout


class RiotClient142RemainingTests(unittest.TestCase):
    # Upstream darling (pinned since ecc27af9) carries thread_selfusage and
    # kern.hv_vmm_present itself.
    def test_thread_selfusage_is_implemented(self):
        table = patched('xnu', KERNEL + 'src/xnu_syscall/bsd/bsd_syscall_table.c')
        self.assertIn('[482] = sys_thread_selfusage,', table)
        self.assertIn('thread_selfusage.c', patched('xnu', KERNEL + 'CMakeLists.txt'))
        for path in SELFUSAGE_NEW:
            self.assertIn('thread_selfusage', patched('xnu', path))

    def test_renderer_sysctls_exist(self):
        source = patched('xnu', KERNEL + 'src/xnu_syscall/bsd/helper/misc/sysctl_kern.c')
        self.assertIn('.name = "hv_vmm_present", .handler = handle_hv_vmm_present', source)
        # It mirrors the host's CPUID hypervisor bit rather than a fixed value,
        # and checks the caller's buffer before writing it.
        handler = source.split('static sysctl_handler(handle_hv_vmm_present)\n{', 1)[1].split('\n}', 1)[0]
        self.assertIn('present = (ecx >> 31) & 1;', handler)
        self.assertLess(handler.index('if (*oldlen < sizeof(int))'), handler.index('*(int*) old = present;'))
        # The compat platform profile presents a physical Mac: no hypervisor.
        self.assertLess(handler.index('if (!darling_compat_profile_enabled())'), handler.index('"cpuid"'))
        self.assertIn('#include <darling/emulation/common/cpu_identity.h>', source)

    def test_srgb_has_a_valid_icc_profile(self):
        profile = icc_profile()
        number = lambda offset: struct.unpack_from('>I', profile, offset)[0]
        fixed = lambda offset: struct.unpack_from('>i', profile, offset)[0] / 65536
        self.assertEqual(number(0), len(profile))
        self.assertEqual(profile[12:24], b'mntrRGB XYZ ')
        self.assertEqual(profile[36:40], b'acsp')
        tags = {}
        for index in range(number(128)):
            entry = 132 + index * 12
            offset, size = number(entry + 4), number(entry + 8)
            self.assertLessEqual(offset + size, len(profile))
            tags[profile[entry:entry + 4]] = offset
        for sig in (b'rTRC', b'gTRC', b'bTRC'):
            self.assertEqual(profile[tags[sig]:tags[sig] + 4], b'para')
            self.assertAlmostEqual(fixed(tags[sig] + 12), 2.4, places=3)
        # The D50-adapted primaries add up to the D50 white point.
        for axis in range(3):
            total = sum(fixed(tags[sig] + 8 + axis * 4) for sig in (b'rXYZ', b'gXYZ', b'bXYZ'))
            self.assertAlmostEqual(total, fixed(tags[b'wtpt'] + 8 + axis * 4), places=3)

    def test_named_rgb_spaces_are_not_null(self):
        # Upstream darling-cocotron (pinned since df012cca6) names these spaces in Onyx2D.
        source = patched('cocotron', 'Onyx2D/O2ColorSpace.m')
        for name in ('kCGColorSpaceExtendedSRGB', 'kCGColorSpaceLinearSRGB', 'kCGColorSpaceGenericGray'):
            self.assertIn(f'CFSTR("{name}")', source)

    def test_loaded_bundles_load_again(self):
        # Upstream foundation (pinned since 8b0fe3af): already-loaded code counts as success.
        source = patched('foundation', 'src/NSBundle.m')
        load = source.split('- (BOOL)loadAndReturnError:(NSError **)error', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('Boolean loaded = true;', load)
        self.assertIn('if (![self isLoaded])', load)

    def test_forwarding_clears_return_storage(self):
        # Upstream corefoundation (pinned since 0958a4a0) clears the result in
        # C: the value starts zeroed and every result register, the x87 flag
        # included, is rewritten before the trampoline loads them.
        forwarding = patched('corefoundation', 'NSForwarding.m')
        self.assertIn('unsigned char value[16] = { 0 };', forwarding)
        self.assertIn('__NSSysVReturnToRegisters(value, returnType,', forwarding)
        signature = patched('corefoundation', 'NSMethodSignature.m')
        registers = signature.split('void __NSSysVReturnToRegisters(', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('memset(r, 0, SYSV_RETURN_REGS_SIZE);', registers)
        self.assertIn('movq   %rsp, %rsi', patched('corefoundation', 'CFForwardingPrep.S'))

    def test_forwarding_frame_matches_the_method_signature_layout(self):
        # NSMethodSignature reads stack arguments at frame + 0xe0: the frame
        # handed to ____forwarding___ must end 0x10 below them (saved rbp and
        # return address), so the return storage has to sit below the frame.
        source = patched('corefoundation', 'CFForwardingPrep.S')
        self.assertIn('subq   $0x110, %rsp', source)
        self.assertIn('leaq   0x40(%rsp), %rdi', source)
        self.assertEqual(0x110 - 0x40, 0xe0 - 0x10)
        self.assertIn('movq   %rdi, 0x40(%rsp)', source)
        self.assertIn('movq   0xf0(%rsp), %rax', source)
        self.assertNotIn('subq   $0xf0, %rsp', source)

    def test_struct_returning_window_methods_exist(self):
        # Darling's forwarding has no stret path, so a missing NSRect method
        # crashes instead of raising.
        # Upstream darling-cocotron (pinned since df012cca6) has all of them;
        # NSWindow and NSView answer accessibilityFrame from their
        # NSAccessibility categories.
        window = patched('cocotron', 'AppKit/NSWindow.m')
        for method in ('- (NSRect) contentLayoutRect {',
                       '- (NSRect) backingAlignedRect: (NSRect) rect options: (NSAlignmentOptions) options {'):
            self.assertIn(method, window)
        view = patched('cocotron', 'AppKit/NSView.m')
        self.assertIn('- (NSRect) backingAlignedRect: (NSRect) rect options: (NSAlignmentOptions) options {', view)
        accessibility = patched('cocotron', 'AppKit/NSAccessibilityProtocols.m')
        for category in ('@implementation NSWindow (NSAccessibility)', '@implementation NSView (NSAccessibility)'):
            methods = accessibility.split(category, 1)[1].split('@end', 1)[0]
            self.assertIn('- (NSRect) accessibilityFrame {', methods, category)

    def test_frameless_windows_can_be_dragged(self):
        # Electron drags the window when this private method answers -1.
        # Upstream answers -1 everywhere but the resize bands and corners, as
        # macOS does.
        source = patched('cocotron', 'AppKit/NSWindow.m')
        method = source.split('- (NSInteger) _resizeDirectionForMouseLocation: (NSPoint) location {', 1)[1]
        method = method.split('\n}\n', 1)[0]
        self.assertIn('if (!(NS_EXTRA(NSWindow, self)->_styleMask & NSWindowStyleMaskResizable))\n        return -1;',
                      method)
        self.assertIn('if (!((left || right) && (bottom || top)))\n            return -1;', method)

    def test_url_handlers_and_activation_are_answered(self):
        # The Riot Client asks for its URL handler right after sign-in.
        # Upstream darling-cocotron (pinned since df012cca6) answers all of these.
        workspace = patched('cocotron', 'AppKit/MacWorkspace.m')
        self.assertIn('- (NSURL *) URLForApplicationToOpenURL: (NSURL *) url {', workspace)
        self.assertIn('LSCopyDefaultApplicationURLForURL', workspace)
        self.assertIn('- (NSArray<NSURL *> *) URLsForApplicationsToOpenURL: (NSURL *) url {', workspace)
        running = patched('cocotron', 'AppKit/NSRunningApplication.m')
        self.assertIn('+ (NSRunningApplication *) currentApplication {', running)
        application = patched('cocotron', 'AppKit/NSApplication.m')
        self.assertIn('- (void) yieldActivationToApplicationWithBundleIdentifier: (NSString *) bundleIdentifier {',
                      application)

    def test_tool_tip_rects_hand_chromium_an_owner(self):
        # Chromium captures the owner from -addTrackingRect: and hides its tool
        # tip by sending it mouseExited:; it forgets the owner when AppKit
        # removes the rect through -removeTrackingRect:.
        source = patched('cocotron', 'AppKit/NSView.m')
        self.assertIn('@implementation NSToolTipRectOwner', source)
        self.assertIn('- (void) mouseExited: (NSEvent *) event {', source)
        self.assertIn('owner: [NSToolTipRectOwner sharedOwner]', source)
        add = source.split('- (NSToolTipTag) addToolTipRect: (NSRect) rect', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('registerToolTipRect(self, area);', add)
        for method in ('- (void) removeToolTip: (NSToolTipTag) tag {', '- (void) removeAllToolTips {'):
            body = source.split(method, 1)[1].split('\n}\n', 1)[0]
            self.assertIn('unregisterToolTipRect(self, ', body, method)
        unregister = source.split('static void unregisterToolTipRect(', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('[view removeTrackingRect: [tag integerValue]];', unregister)

    def test_nsview_change_is_a_separate_patch(self):
        # The NSView.m change is its own patch of the cocotron series (#397).
        series = ROOT / 'patches/cocotron/series'
        touching = [line for line in series.read_text().split()
                    if 'diff --git a/AppKit/NSView.m b/AppKit/NSView.m\n' in (series.parent / line).read_text()]
        self.assertEqual(touching, ['pr175-riot-142-remaining.patch'])

    def test_contents_of_url_loaders_accept_a_null_error(self):
        # Upstream corefoundation (pinned since 0958a4a0) passes the error
        # pointer down to the property list loader and checks it in
        # tests/contents-of-url-null-error.m.
        dictionary = patched('corefoundation', 'NSDictionary.m')
        self.assertIn('[NSDictionary newWithContentsOf:url immutable:(self == immutablePlaceholder) error:error]',
                      dictionary)
        array = patched('corefoundation', 'NSArray.m')
        self.assertIn('return [[[self alloc] initWithContentsOfURL:url error:error] autorelease];', array)
        for source in (dictionary, array):
            self.assertNotIn('if (tmp == nil) {', source)
        check = patched('corefoundation', 'tests/contents-of-url-null-error.m')
        self.assertIn('[NSArray arrayWithContentsOfURL:missing error:NULL] == nil', check)

    def test_log2_is_exact_for_powers_of_two(self):
        # Chromium's WebAudio FFT truncates log2 of its size and CHECKs that
        # the power of two matches. Upstream darling 3bbda3223 builds the
        # table-driven log2 of log.S, which returns the exponent of an exact
        # power of two unchanged, instead of the scaled log in xmm_log.c.
        build = patched('darling', 'src/libm/CMakeLists.txt')
        self.assertIn('\n\t\tSource/Intel/log.S\n', build)
        self.assertNotIn('#Source/Intel/log.S', build)

    def test_metal_device_lists_counter_sets(self):
        # Dawn queries this while probing WebGPU; an exception kills the GPU
        # process. Upstream Metal (pinned since 0041872a) lists the device's
        # counter sets.
        source = patched('metal', 'src/Metal/MTLDevice.mm')
        counters = source.split('- (NSArray<id<MTLCounterSet>>*)counterSets\n{', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('NSMutableArray<id<MTLCounterSet>>* result = [NSMutableArray array];', counters)
        self.assertIn('return result;', counters)

    def test_linked_classes_and_constants_are_defined(self):
        # darling-lol #175 answered these with nil stubs; upstream darling
        # (pinned since ecc27af9) and Metal (0041872a) implement the classes.
        classes = {('darling', 'src/frameworks/AVFoundation/constants.m'):
                   ['AVCaptureDeviceDiscoverySession', 'AVCapturePhotoOutput', 'AVCapturePhotoSettings'],
                   ('darling', 'src/frameworks/AVFAudio/src/AVSpeechSynthesis.m'):
                   ['AVSpeechSynthesisVoice', 'AVSpeechUtterance', 'AVSpeechSynthesizer'],
                   ('darling', 'src/frameworks/GameController/src/GCXboxGamepad.m'): ['GCXboxGamepad'],
                   ('darling', 'src/frameworks/GameController/src/GCDualShockGamepad.m'): ['GCDualShockGamepad'],
                   ('darling', 'src/frameworks/GameController/src/GCDualSenseGamepad.m'): ['GCDualSenseGamepad'],
                   ('darling', 'src/CoreAudio/CoreAudio/CATapDescription.m'): ['CATapDescription'],
                   ('metal', 'src/Metal/MTLCounters.mm'): ['MTLCounterSampleBufferDescriptor'],
                   ('metal', 'src/Metal/MTLFunctionConstantValues.mm'): ['MTLFunctionConstantValues'],
                   ('metal', 'src/Metal/MTLIndirectCommandBuffer.mm'): ['MTLIndirectCommandBufferDescriptor']}
        for (component, path), names in classes.items():
            source = patched(component, path)
            for name in names:
                self.assertRegex(source, rf'@implementation {name}\b', path)
        # Not upstream: the WebAuthn constants and CVBufferHasAttachment are
        # darling-lol's (pr175-riot-142-remaining of the darling series).
        authorization = patched('darling', 'src/frameworks/AuthenticationServices/src/ASAuthorization.m')
        for name in ('ASAuthorizationErrorDomain', 'ASAuthorizationPublicKeyCredentialAttestationKindNone',
                     'ASAuthorizationPublicKeyCredentialUserVerificationPreferenceDiscouraged',
                     'ASAuthorizationPublicKeyCredentialUserVerificationPreferencePreferred',
                     'ASAuthorizationPublicKeyCredentialUserVerificationPreferenceRequired'):
            self.assertRegex(authorization, rf'\bconst {name} = @"', name)
        video = patched('darling', 'src/frameworks/CoreVideo/src/CVPixelBuffer.c')
        has = video.split('Boolean CVBufferHasAttachment(CVBufferRef buffer, CFStringRef key)\n{', 1)[1]
        self.assertIn('findAttachmentLocked(buffer, key, NULL) != NULL;', has.split('\n}\n', 1)[0])

    def test_metal_reports_the_device_formats(self):
        # Upstream Metal (pinned since 0041872a) answers these from the
        # Vulkan format support of the device.
        device = patched('metal', 'src/Metal/MTLDevice.mm')
        for query in ('- (BOOL)supports32BitFloatFiltering\n{', '- (BOOL)supportsBCTextureCompression\n{'):
            body = device.split(query, 1)[1].split('\n}\n', 1)[0]
            self.assertIn('_device->supportsPixelFormatSampling(format, ', body, query)
        self.assertIn('- (MTLDeviceLocation)location\n{', device)
        header = patched('metal', 'include/Metal/MTLDevice.h')
        for query in ('@property(readonly) BOOL supports32BitFloatFiltering;',
                      '@property(readonly) BOOL supportsBCTextureCompression;',
                      '@property(readonly) MTLDeviceLocation location;',
                      '@property(readonly, nullable) NSArray<id<MTLCounterSet>>* counterSets;'):
            self.assertIn(query, header)

    def test_certificate_chain_is_null_without_evaluation(self):
        # Upstream security (pinned) copies the evaluated chain only.
        source = patched('security', 'OSX/sec/Security/SecTrust.c')
        function = source.split('CFArrayRef SecTrustCopyCertificateChain(SecTrustRef trust) {', 1)[1].split('\n}', 1)[0]
        self.assertIn('if (trust->_chain) {', function)
        self.assertNotIn('_certificates', function)

    def test_reuse_answers_like_xnu_on_readonly_and_unmapped_pages(self):
        # darling-lol #175 made REUSE fail on a read-only lazily freed page.
        # Upstream darling (pinned since ecc27af9) follows XNU instead, from
        # black-box runs on macOS 26.7.3 (madvise_rounding.c): reuse never
        # faults pages in, so it succeeds where Linux cannot write-prefault
        # (Chromium's PartitionAlloc treats a failure as out of memory), and
        # a range that is not entirely mapped fails with EINVAL.
        import test_runtime_compatibility as helpers
        source = patched('xnu', KERNEL + 'src/xnu_syscall/bsd/impl/mman/madvise.c')
        body = '\n'.join(line for line in source.splitlines() if not line.startswith('#include'))
        program = r"""
#define _GNU_SOURCE
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <errno.h>
#include <assert.h>
#include <stddef.h>
#include <string.h>
#undef MADV_FREE
#undef MADV_ZERO
#define LINUX_ENOMEM ENOMEM
#define LINUX_EINVAL EINVAL
static int errno_linux_to_bsd(int value) { return value; }
/* No transparent huge page policy: the range is passed on whole. */
static int read_string(const char *path, char *buffer, size_t size) { return 0; }
static unsigned long __simple_atoi(const char *string, const char **end) { return 0; }
static long host_syscall(long nr, unsigned long a, unsigned long b, unsigned long c) {
 long result = syscall(nr, a, b, c);
 return result < 0 ? -errno : result;
}
#define LINUX_SYSCALL(nr, a, b, c) host_syscall(nr, (unsigned long) (a), (unsigned long) (b), (unsigned long) (c))
""" + body + r"""
int main(void) {
 unsigned long size = sysconf(_SC_PAGESIZE);
 char *page = mmap(NULL, 2 * size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
 assert(page != MAP_FAILED);
 memset(page, 0x5a, 2 * size);
 assert(sys_madvise(page, size, MADV_FREE_REUSABLE) == 0);
 assert(sys_madvise(page, size, MADV_FREE_REUSE) == 0);
 assert(page[0] == 0x5a);
 assert(mprotect(page, size, PROT_READ) == 0);
 assert(sys_madvise(page, size, MADV_FREE_REUSE) == 0);
 assert(mprotect(page, size, PROT_NONE) == 0);
 assert(sys_madvise(page, size, MADV_FREE_REUSE) == 0);
 assert(mprotect(page, size, PROT_READ | PROT_WRITE) == 0);
 assert(munmap(page + size, size) == 0);
 assert(sys_madvise(page, 2 * size, MADV_FREE_REUSE) == -EINVAL);
 assert(sys_madvise(page, size, MADV_ZERO) == -ENOTSUP);
 assert(munmap(page, size) == 0);
 return 0;
}
"""
        helpers.CompatibilityChecks.run_c(self, program)

    def test_ported_parts_do_not_redefine_what_main_has(self):
        # Upstream provides these classes and functions already; the series
        # must not define them a second time.
        cocotron = added_lines(patch_file('cocotron').read_text())
        for definition in ('@implementation CAEDRMetadata', 'RCLOL_NIL_STUB_CLASS',
                           '\nCGColorSpaceRef CGColorSpaceCreateICCBased(',
                           '\nconst CFStringRef kCGColorSpaceExtendedLinearITUR_2020'):
            self.assertNotIn(definition, cocotron)
        self.assertIn('CGColorSpaceRef CGColorSpaceCreateICCBased(',
                      patched('cocotron', 'CoreGraphics/CGColorSpace.m'))
        corefoundation = added_lines(patch_file('corefoundation').read_text())
        self.assertNotIn('NSString *const NSURLContentTypeKey', corefoundation)
        darling = added_lines(patch_file('darling').read_text())
        self.assertNotIn('RCLOL_NIL_STUB_CLASS', darling)

    def test_gamecontroller_defines_gcmouse_for_1624(self):
        # League 16.24 links GCMouse and its two notifications. Upstream
        # Darling (ecc27af9) implements the class in GCMouse.m, so the
        # #430 stubs are no longer carried.
        source = patched_text('darling', 'src/frameworks/GameController/src/GCMouse.m')
        self.assertIn('NSString *const GCMouseDidConnectNotification =', source)
        self.assertIn('NSString *const GCMouseDidDisconnectNotification =', source)
        self.assertIn('@implementation GCMouse {', source)
        cmake = patched_text('darling', 'src/frameworks/GameController/CMakeLists.txt')
        self.assertIn('src/GCMouse.m', cmake)
        stubs = patched_text('darling', 'src/frameworks/GameController/src/GameController.m')
        self.assertNotIn('RCLOL_NIL_STUB_CLASS(GCMouse)', stubs)


if __name__ == '__main__':
    unittest.main()
