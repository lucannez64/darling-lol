"""Compile the patched native-thread signal bridge, completion budget policy and texture timeline policy."""
import shutil
import subprocess
from pathlib import Path
import tempfile
import unittest
import test_runtime_compatibility as sources


class NativeThreadChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched
    run_c = sources.CompatibilityChecks.run_c

    def test_signal_on_a_native_thread_is_handed_to_the_process(self):
        # darling-lol #29 forwarded a resize signal that reached a native driver thread (no darlingserver
        # connection) to the main thread. Upstream xnu (31198b9cc1) does this for every signal that is not a
        # fault of the thread: sigexc_handler calls handle_signal_without_server() when interrupt_enter fails.
        source = self.patched('xnu', 'darling/src/libsystem_kernel/emulation/src/linux_premigration/signal/sigexc.c')
        handler = sources.function(source, 'sigexc_handler')
        failed = handler[handler.index('int status = sigexc_interrupt_enter(false);'):]
        self.assertIn('handle_signal_without_server(linux_signum, info, ctxt);', failed[:failed.index('return;')])
        self.run_c('''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
enum { LINUX_SIGILL=4, LINUX_SIGTRAP=5, LINUX_SIGBUS=7, LINUX_SIGFPE=8, LINUX_SIGSEGV=11, LINUX_SIGSYS=31, LINUX_SIGWINCH=28 };
enum { LINUX_SA_SIGINFO=4, LINUX_SA_RESTORER=0x04000000 };
enum { __NR_getpid=1, __NR_gettid, __NR_tgkill, __NR_kill, __NR_rt_sigqueueinfo, __NR_rt_sigaction, __NR_rt_sigprocmask };
typedef unsigned long long linux_sigset_t;
typedef void linux_sig_handler;
struct linux_siginfo { int si_signo, si_errno, si_code; };
struct linux_ucontext { linux_sigset_t uc_sigmask; };
struct linux_sigaction { linux_sig_handler* sa_sigaction; linux_sigset_t sa_mask; int sa_flags; void (*sa_restorer)(void); };
static void sig_restorer(void) {}
static long tid=101, requeue_result=0;
static int kills, queued, defaults, tgkills;
static long fake_syscall(int number, ...) {
    switch (number) {
    case __NR_getpid: return 100;
    case __NR_gettid: return tid;
    case __NR_kill: ++kills; return requeue_result;
    case __NR_rt_sigqueueinfo: ++queued; return requeue_result;
    case __NR_rt_sigaction: ++defaults; return 0;
    case __NR_tgkill: ++tgkills; return 0;
    default: return 0;
    }
}
#define LINUX_SYSCALL(...) fake_syscall(__VA_ARGS__)
#define LINUX_SYSCALL0(number) fake_syscall(number)
#define SIGEXC_SI_TKILL (-6)
''' + sources.function(source, 'is_thread_fault') + sources.function(source, 'handle_signal_without_server') + '''
int main(void) {
    struct linux_ucontext ctxt = {0};
    struct linux_siginfo resize = {LINUX_SIGWINCH, 0, 0 /* SI_USER */};
    /* a resize on a native thread goes back to the process, blocked here so another thread takes it */
    handle_signal_without_server(LINUX_SIGWINCH, &resize, &ctxt);
    assert(kills==1 && defaults==0 && tgkills==0);
    assert(ctxt.uc_sigmask == 1ull << (LINUX_SIGWINCH - 1));
    /* a queued signal keeps its payload */
    struct linux_siginfo queue = {LINUX_SIGWINCH, 0, -1 /* SI_QUEUE */};
    ctxt.uc_sigmask = 0;
    handle_signal_without_server(LINUX_SIGWINCH, &queue, &ctxt);
    assert(queued==1 && kills==1);
    /* a failed hand-off is not swallowed: the default action applies on this thread */
    requeue_result=-3; ctxt.uc_sigmask = 0;
    handle_signal_without_server(LINUX_SIGWINCH, &resize, &ctxt);
    assert(kills==2 && ctxt.uc_sigmask==0 && defaults==1 && tgkills==1);
    /* the main thread and a thread's own fault are never handed on */
    requeue_result=0; tid=100;
    handle_signal_without_server(LINUX_SIGWINCH, &resize, &ctxt);
    assert(kills==2 && tgkills==2);
    tid=101;
    struct linux_siginfo fault = {LINUX_SIGSEGV, 0, 1 /* SEGV_MAPERR */};
    handle_signal_without_server(LINUX_SIGSEGV, &fault, &ctxt);
    assert(kills==2 && tgkills==3);
}
''')

    def test_native_thread_without_rpc_socket_returns_an_error_instead_of_aborting(self):
        source = self.patched('darling', 'src/startup/mldr/elfcalls/threads.c')
        self.run_c('''
#include <assert.h>
#include <stdlib.h>
#define SYS_gettid 1
static int t_server_socket=-1, __dserver_main_thread_socket_fd=71;
static int tid=101;
static int getpid(void) { return 100; }
static int syscall(int number) { return tid; }
''' + sources.function(source, '__darling_thread_rpc_socket') + '''
int main(void) {
    assert(__darling_thread_rpc_socket()==-1);
    t_server_socket=73; assert(__darling_thread_rpc_socket()==73);
    t_server_socket=-1; tid=100; assert(__darling_thread_rpc_socket()==71);
}
''')

    @unittest.skip('skipLocalRender belonged to the IOSurface readback transport that upstream CAContext/CALayerHost '
                   'replaces (darling-cocotron df012cca6, QuartzCore/CALayerHost.m); see test_client_frame_handoff')
    def test_cpu_readback_skips_cached_surfaces_but_preserves_mixed_metal_trees(self):
        source = self.patched('cocotron', 'QuartzCore/CALayerContext.m')
        self.run_c('''#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdlib.h>
typedef int BOOL;
typedef struct { int metal, full; } CALayer;
typedef struct { int width, height; } CGSize;
static BOOL hasMetalLayer(CALayer* layer) { return layer->metal; }
static BOOL hasFullWindowSurface(CALayer* layer, CGSize size) { return layer->full; }
''' + sources.function(source, 'skipLocalRender') + '''
int main(void) {
    CGSize size={16,16};
    assert(!skipLocalRender(NULL,size));
    for(int shortcut=0;shortcut<=1;++shortcut)
    for(int direct=0;direct<=1;++direct)
    for(int metal=0;metal<=1;++metal)
    for(int full=0;full<=1;++full) {
        CALayer layer={metal,full};
        if(shortcut) setenv("DARLING_CA_SKIP_LOCAL_IOSURFACE_RENDER","1",1);
        else unsetenv("DARLING_CA_SKIP_LOCAL_IOSURFACE_RENDER");
        if(direct) setenv("RCLOL_GPU_DIRECT_PRESENT","1",1);
        else unsetenv("RCLOL_GPU_DIRECT_PRESENT");
        assert(!!skipLocalRender(&layer,size)==(shortcut && !metal && (!direct || full)));
    }
}
''')


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class CompletionBudgetChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_vendor_defaults_disable_clamping_and_malformed_overrides(self):
        header = self.patched('metal--deps--indium', 'private-include/indium/completion-spin.private.hpp')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'budget.hpp').write_text(header)
            (path / 'check.cpp').write_text('''
#include "budget.hpp"
#include <cassert>
#include <string>
int main() {
    using Indium::completionSpinBudget;
    assert(completionSpinBudget(0x1002,nullptr)==0);
    assert(completionSpinBudget(0x10de,nullptr)==2000000);
    assert(completionSpinBudget(0x1002,nullptr)==0);
    assert(completionSpinBudget(0x10de,"0")==0);
    assert(completionSpinBudget(0x1002,"15")==15000);
    assert(completionSpinBudget(0x10de,"10001")==10000000);
    const std::string huge(10000,'9');
    assert(completionSpinBudget(0x10de,huge.c_str())==10000000);
    for(const char* invalid : {"", "-1", "1ms", "18446744073709551616x"}) {
        assert(completionSpinBudget(0x10de,invalid)==2000000);
        assert(completionSpinBudget(0x1002,invalid)==0);
    }
}
''')
            subprocess.run(['c++','-std=c++17',str(path/'check.cpp'),'-o',str(path/'check')], check=True, capture_output=True)
            subprocess.run([str(path/'check')], check=True, capture_output=True, timeout=10)

    def test_polling_preserves_idle_blocking_callbacks_and_timeout_budget(self):
        source = self.patched('metal--deps--indium', 'src/indium/device.cpp')
        poll = sources.function(source, 'Indium::PrivateDevice::pollEvents')
        harness = '''
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cassert>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <limits>
#include <mutex>
#include <vector>
using VkSemaphore = int;
struct VkSemaphoreWaitInfo {
    int sType, flags;
    size_t semaphoreCount;
    const VkSemaphore* pSemaphores;
    const uint64_t* pValues;
};
constexpr int VK_STRUCTURE_TYPE_SEMAPHORE_WAIT_INFO=1, VK_SEMAPHORE_WAIT_ANY_BIT=1;
constexpr int VK_SUCCESS=0, VK_TIMEOUT=1;
static int counterQueries, waitResult=VK_TIMEOUT;
static uint64_t lastTimeout;
static bool ready;
namespace DynamicVK {
int vkGetSemaphoreCounterValue(int, int semaphore, uint64_t* count) {
    ++counterQueries; *count=ready && semaphore==2 ? 1 : 0; return VK_SUCCESS;
}
int vkWaitSemaphores(int, const VkSemaphoreWaitInfo*, uint64_t timeout) {
    lastTimeout=timeout; return waitResult;
}
}
namespace Indium {
class PrivateDevice {
public:
    std::mutex _pollingMutex, _eventLoopMutex, _logicalDeviceMutex;
    std::condition_variable _logicalDeviceCondition;
    std::atomic<bool> _logicalDeviceCreated {true};
    bool _wakeupBeforeCreation=false;
    uint64_t _wakeupsSeen=0;
    int _device=0;
    uint64_t _completionSpinNanoseconds=1000000;
    std::atomic<uint64_t> _eventLoopRegistrations {0};
    std::atomic<unsigned> _eventLoopBlockedPollers {0};
    std::vector<VkSemaphore> _eventLoopSemaphores={1};
    std::vector<uint64_t> _eventLoopWaitValues={1};
    std::vector<std::function<void()>> _eventLoopCallbacks={nullptr};
    void pollEvents(uint64_t timeoutNanoseconds);
};
}
''' + poll + '''
int main() {
    Indium::PrivateDevice device;
    device.pollEvents(2000000);
    assert(counterQueries==0 && lastTimeout==2000000);
    int callbacks=0;
    device._eventLoopSemaphores.push_back(2);
    device._eventLoopWaitValues.push_back(1);
    device._eventLoopCallbacks.push_back([&]{++callbacks;});
    device.pollEvents(2000000);
    assert(counterQueries>0 && lastTimeout<2000000 && callbacks==0);
    ready=true; waitResult=VK_SUCCESS;
    device.pollEvents(2000000);
    assert(lastTimeout==0 && callbacks==1);
    assert(device._eventLoopSemaphores.size()==1);
    counterQueries=0; waitResult=VK_TIMEOUT;
    device._eventLoopSemaphores.push_back(2);
    device._eventLoopWaitValues.push_back(1);
    device._eventLoopCallbacks.push_back(nullptr);
    device.pollEvents(0);
    assert(counterQueries==0 && lastTimeout==0);
    device._completionSpinNanoseconds=0;
    device.pollEvents(2000000);
    assert(counterQueries==0 && lastTimeout==2000000);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'poll.cpp').write_text(harness)
            subprocess.run(['c++', '-std=c++17', '-pthread', str(path/'poll.cpp'), '-o', str(path/'poll')],
                           check=True, capture_output=True)
            subprocess.run([str(path/'poll')], check=True, capture_output=True, timeout=10)


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class TextureTimelineChecks(unittest.TestCase):
    """darling-lol #332 on upstream Indium (pr332-nvidia-texture-order).

    Without texture timelines (NVIDIA by default) a texture records the completion signal of the last submission that
    used it and the next one waits for it; upstream Indium submits from per-queue threads, so the old leading-barrier
    scheme (submission order only) is not used.
    """
    patched = sources.CompatibilityChecks.patched

    def compiled(self, folder, text, name='check'):
        path = Path(folder)
        (path / (name + '.cpp')).write_text(text)
        build = subprocess.run(['c++', '-std=c++17', '-pthread', '-I', str(path), str(path / (name + '.cpp')),
                                '-o', str(path / name)], capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr)
        return str(path / name)

    def test_nvidia_defaults_to_no_texture_timelines_and_the_files_are_read_once(self):
        header = self.patched('metal--deps--indium', 'private-include/indium/texture-sync.private.hpp')
        device = self.patched('metal--deps--indium', 'src/indium/device.cpp')
        start = device.index('bool Indium::PrivateDevice::textureTimelines() const {')
        method = device[start:device.index('\n};\n', start) + 4]
        program = r'''
#include "texture-sync.private.hpp"
#include <cassert>
#include <cstdlib>
#include <cstring>
#define F_OK 0
static bool forceOn, forceOff;
static int lookups;
static int test_access(const char* path, int) {
    ++lookups;
    if (!strcmp(path, "/tmp/metal-texture-timelines")) return forceOn ? 0 : -1;
    if (!strcmp(path, "/tmp/metal-no-texture-timelines")) return forceOff ? 0 : -1;
    return -1;
}
#define access test_access
namespace Indium {
class PrivateDevice {
public:
    struct { uint32_t vendorID; } _properties;
    bool textureTimelines() const;
};
}
''' + method + r'''
int main(int argc, char** argv) {
    using Indium::textureTimelinesWanted;
    assert(!textureTimelinesWanted(0x10de, false, false));
    assert(textureTimelinesWanted(0x1002, false, false) && textureTimelinesWanted(0x8086, false, false));
    assert(textureTimelinesWanted(0x10de, true, false) && textureTimelinesWanted(0x10de, true, true));
    assert(!textureTimelinesWanted(0x1002, false, true) && textureTimelinesWanted(0x1002, true, true));

    assert(argc == 4);
    forceOn = argv[2][0] == '1';
    forceOff = argv[3][0] == '1';
    const bool on = forceOn, off = forceOff;
    Indium::PrivateDevice device, radeon;
    device._properties.vendorID = strtoul(argv[1], nullptr, 16);
    radeon._properties.vendorID = 0x1002;
    assert(device.textureTimelines() == textureTimelinesWanted(device._properties.vendorID, on, off));
    // a texture keeps the choice made when it was created, so the files must not be read again
    forceOn = !forceOn;
    forceOff = !forceOff;
    assert(device.textureTimelines() == textureTimelinesWanted(device._properties.vendorID, on, off));
    assert(radeon.textureTimelines() == textureTimelinesWanted(0x1002, on, off));
    assert(lookups == 2);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'texture-sync.private.hpp').write_text(header)
            check = self.compiled(folder, program)
            for vendor in ('10de', '1002'):
                for on in '01':
                    for off in '01':
                        result = subprocess.run([check, vendor, on, off], capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 0, (vendor, on, off, result.stderr))


    def test_a_texture_without_a_timeline_waits_for_its_last_use(self):
        texture = self.patched('metal--deps--indium', 'src/indium/texture.cpp')

        def method(signature):
            start = texture.index(signature)
            return texture[start:texture.index('\n};\n', start) + 4]

        definitions = ''.join(method(signature) for signature in (
            'const Indium::TimelineSemaphore& Indium::PrivateTexture::acquire(',
            'Indium::TimelineSemaphore Indium::PrivateTexture::acquireOrdered(',
            'void Indium::PrivateTexture::requireTimeline() {'))
        self.assertIn('if (device->textureTimelines()) {\n\t\t_syncSemaphore = device->getWrappedTimelineSemaphore();',
                      texture)
        program = r'''
#include <cassert>
#include <cstdint>
#include <memory>
#include <mutex>
struct VkSemaphore_T;
using VkSemaphore = VkSemaphore_T*;
#define VK_NULL_HANDLE nullptr
namespace Indium {
class PrivateDevice;
struct TimelineSemaphore { std::shared_ptr<PrivateDevice> device; VkSemaphore semaphore; uint64_t count; };
struct BinarySemaphore { std::shared_ptr<PrivateDevice> device; VkSemaphore semaphore; };
static int created;
class PrivateDevice {
public:
    std::shared_ptr<TimelineSemaphore> getWrappedTimelineSemaphore() {
        ++created;
        return std::make_shared<TimelineSemaphore>(TimelineSemaphore { nullptr, reinterpret_cast<VkSemaphore>(uintptr_t(100 + created)), 0 });
    }
};
class PrivateTexture {
public:
    std::mutex _syncMutex;
    std::shared_ptr<TimelineSemaphore> _syncSemaphore;
    VkSemaphore _lastUseSemaphore = VK_NULL_HANDLE;
    uint64_t _lastUseValue = 0;
    std::shared_ptr<BinarySemaphore> _extraWaitSemaphore;
    std::shared_ptr<PrivateDevice> _device = std::make_shared<PrivateDevice>();
    const TimelineSemaphore& acquire(uint64_t& waitValue, std::shared_ptr<BinarySemaphore>& extraWaitSemaphore, uint64_t& signalValue);
    TimelineSemaphore acquireOrdered(VkSemaphore completion, uint64_t completionValue, uint64_t& waitValue, std::shared_ptr<BinarySemaphore>& extraWaitSemaphore, uint64_t& signalValue);
    void requireTimeline();
};
}
''' + definitions + r'''
int main() {
    using namespace Indium;
    const auto queueA = reinterpret_cast<VkSemaphore>(uintptr_t(1)), queueB = reinterpret_cast<VkSemaphore>(uintptr_t(2));
    uint64_t wait = 99, signal = 99;
    std::shared_ptr<BinarySemaphore> extra;

    // no timeline: the first use waits for nothing, and a drawable's acquire semaphore is still handed over once
    PrivateTexture bare;
    bare._extraWaitSemaphore = std::make_shared<BinarySemaphore>();
    TimelineSemaphore first = bare.acquireOrdered(queueA, 7, wait, extra, signal);
    assert(first.semaphore == VK_NULL_HANDLE && wait == 0 && signal == 0);
    assert(extra && !bare._extraWaitSemaphore);
    extra.reset();
    // the next use, from another queue, waits for the first one's completion and signals nothing of its own
    TimelineSemaphore second = bare.acquireOrdered(queueB, 3, wait, extra, signal);
    assert(second.semaphore == queueA && wait == 7 && signal == 0 && !extra);
    TimelineSemaphore third = bare.acquireOrdered(queueA, 8, wait, extra, signal);
    assert(third.semaphore == queueB && wait == 3 && signal == 0);
    assert(created == 0);   // no semaphore was made for the texture

    // with a timeline the values advance exactly as acquire() does
    PrivateTexture owned;
    owned.requireTimeline();
    assert(created == 1);
    TimelineSemaphore timeline = owned.acquireOrdered(queueA, 9, wait, extra, signal);
    assert(timeline.semaphore == owned._syncSemaphore->semaphore && wait == 0 && signal == 1);
    owned.acquireOrdered(queueA, 10, wait, extra, signal);
    assert(wait == 1 && signal == 2 && owned._lastUseSemaphore == VK_NULL_HANDLE);
    owned.requireTimeline();
    assert(created == 1);   // only made once
    // plain acquire() never dereferences a missing timeline
    PrivateTexture late;
    late.acquire(wait, extra, signal);
    assert(created == 2 && wait == 0 && signal == 1);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([self.compiled(folder, program)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_submission_reserves_its_completion_before_acquiring_and_waits_once_per_queue(self):
        commands = self.patched('metal--deps--indium', 'src/indium/command-buffer.cpp')
        prepare = commands[commands.index('void Indium::PrivateCommandBuffer::prepareSubmission() {'):]
        prepare = prepare[:prepare.index('\n};\n')]
        reserve = prepare.index('_privateCommandQueue->nextCompletion(completionSemaphore, _completionValue);')
        lambda_start = prepare.index('const auto handleTextureSemaphores = [&]')
        self.assertLess(reserve, lambda_start)
        self.assertEqual(prepare.count('nextCompletion('), 1)
        handler = prepare[lambda_start:prepare.index('\n\t};\n', lambda_start)]
        self.assertIn('privateTexture->acquireOrdered(completionSemaphore, _completionValue, waitValue, extraWaitSema, signalValue)', handler)
        # the binary acquire semaphore is handed over before a texture without a previous use returns early
        self.assertLess(handler.index('extraWaitSemaphores.push_back(extraWaitSema);'),
                        handler.index('if (sema.semaphore == VK_NULL_HANDLE || waitValue == 0) {'))
        self.assertIn('info.value = std::max(info.value, waitValue);', handler)
        self.assertIn('completionInfo.semaphore = completionSemaphore;', prepare)
        # submissions are prepared under the graphics queue mutex, so last uses are recorded in submission order
        submit = commands[commands.index('bool Indium::PrivateCommandBuffer::submitReady('):]
        self.assertLess(submit.index('std::unique_lock queueLock(_privateDevice->graphicsQueueMutex());'),
                        submit.index('prepareSubmission();'))
        layer = self.patched('metal--deps--indium', 'src/indium-kit/layer.cpp')
        created = layer.index('auto texture = _device->newTexture(descriptor);')
        self.assertIn('privateTexture->requireTimeline();', layer[created:created + 600])
