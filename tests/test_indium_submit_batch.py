"""Cross-command-buffer submit batching on upstream Indium's submission threads (#299, #412).

The queue patch pr412-submit-batch adds Indium::SubmitBatcher (src/indium/submit-batch.cpp): committed command
buffers that present nothing and signal nothing observed outside the queue are handed to the graphics queue
together, in one vkQueueSubmit2, after a short window. The compiled tests below run the real batcher against a
fake device and a minimal Vulkan header; the source tests check that every other path to the queue submits the
batch first, so the queue order stays the order of the calls.
"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from patch_sources import patch_text, patched_text
import test_runtime_compatibility as sources

COMPONENT = 'metal--deps--indium'
HEADER = 'private-include/indium/submit-batch.private.hpp'
SOURCE = 'src/indium/submit-batch.cpp'


def new_file(path):
    """A file the series creates, read from the patch itself (no Darling checkout needed)."""
    marker = f'diff --git a/{path} b/{path}\n'
    section = patch_text(COMPONENT).split(marker, 1)[1].split('\ndiff --git ', 1)[0]
    assert 'new file mode' in section.split('@@', 1)[0], path
    body = section.split('\n@@', 1)[1].split('\n', 1)[1]
    return ''.join(line[1:] + '\n' for line in body.splitlines() if line.startswith('+'))


VULKAN = r'''
#pragma once
#include <cstdint>
typedef struct VkDevice_T* VkDevice;
typedef struct VkQueue_T* VkQueue;
typedef struct VkFence_T* VkFence;
typedef struct VkSemaphore_T* VkSemaphore;
typedef struct VkCommandBuffer_T* VkCommandBuffer;
typedef uint64_t VkPipelineStageFlags2;
#define VK_NULL_HANDLE nullptr
enum VkResult { VK_SUCCESS = 0, VK_ERROR_DEVICE_LOST = -4 };
enum VkStructureType { VK_STRUCTURE_TYPE_SUBMIT_INFO_2 = 1000314004 };
struct VkCommandBufferSubmitInfo { VkStructureType sType; const void* pNext; VkCommandBuffer commandBuffer; uint32_t deviceMask; };
struct VkSemaphoreSubmitInfo { VkStructureType sType; const void* pNext; VkSemaphore semaphore; uint64_t value; VkPipelineStageFlags2 stageMask; uint32_t deviceIndex; };
struct VkSubmitInfo2 {
    VkStructureType sType; const void* pNext; uint32_t flags;
    uint32_t waitSemaphoreInfoCount; const VkSemaphoreSubmitInfo* pWaitSemaphoreInfos;
    uint32_t commandBufferInfoCount; const VkCommandBufferSubmitInfo* pCommandBufferInfos;
    uint32_t signalSemaphoreInfoCount; const VkSemaphoreSubmitInfo* pSignalSemaphoreInfos;
};
'''

FAKE_DEVICE = r'''
#pragma once
#include <indium/submit-batch.private.hpp>
#include <mutex>
#include <vector>
namespace Indium {
    struct BinaryRetirementSubmit {
        VkFence fence = VK_NULL_HANDLE;
        std::vector<VkSemaphore> batchPending;
        std::vector<VkSemaphore> destroy;
        bool needsWaitSubmit = false;
    };
    BinaryRetirementSubmit beginBinaryRetirementSubmit(VkDevice device);
    void finishBinaryRetirementSubmit(VkDevice device, VkQueue queue, BinaryRetirementSubmit& submit, bool ok);
    void destroyBinaryRetirementSemaphores(VkDevice device, std::vector<VkSemaphore>& destroy);
    class PrivateDevice {
    public:
        std::mutex queueMutex;
        VkDevice device() { return reinterpret_cast<VkDevice>(0x1); }
        VkQueue graphicsQueue() { return reinterpret_cast<VkQueue>(0x2); }
        std::mutex& graphicsQueueMutex() { return queueMutex; }
    };
};
'''

FAKE_DYNAMIC_VK = r'''
#pragma once
#include <vulkan/vulkan.h>
namespace DynamicVK {
    VkResult vkQueueSubmit2(VkQueue queue, uint32_t count, const VkSubmitInfo2* infos, VkFence fence);
};
'''

HARNESS = r'''
#include <indium/device.private.hpp>
#include <indium/dynamic-vk.hpp>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <string>
#include <thread>

using namespace std::chrono;

struct Call { std::vector<uintptr_t> commandBuffers; std::vector<uintptr_t> waits; std::vector<uintptr_t> signals; VkFence fence; std::thread::id thread; };
static std::mutex callsMutex;
static std::vector<Call> calls;
static std::vector<VkSemaphore> destroyed;
static uintptr_t nextRetired = 100;

VkResult DynamicVK::vkQueueSubmit2(VkQueue queue, uint32_t count, const VkSubmitInfo2* infos, VkFence fence) {
    assert(queue == reinterpret_cast<VkQueue>(0x2));
    std::scoped_lock lock(callsMutex);
    Call call { {}, {}, {}, fence, std::this_thread::get_id() };
    for (uint32_t i = 0; i < count; ++i) {
        assert(infos[i].sType == VK_STRUCTURE_TYPE_SUBMIT_INFO_2);
        for (uint32_t j = 0; j < infos[i].commandBufferInfoCount; ++j)
            call.commandBuffers.push_back(reinterpret_cast<uintptr_t>(infos[i].pCommandBufferInfos[j].commandBuffer));
        for (uint32_t j = 0; j < infos[i].waitSemaphoreInfoCount; ++j)
            call.waits.push_back(reinterpret_cast<uintptr_t>(infos[i].pWaitSemaphoreInfos[j].semaphore));
        for (uint32_t j = 0; j < infos[i].signalSemaphoreInfoCount; ++j)
            call.signals.push_back(reinterpret_cast<uintptr_t>(infos[i].pSignalSemaphoreInfos[j].semaphore));
    }
    calls.push_back(call);
    return VK_SUCCESS;
}
Indium::BinaryRetirementSubmit Indium::beginBinaryRetirementSubmit(VkDevice) {
    BinaryRetirementSubmit submit;
    submit.fence = reinterpret_cast<VkFence>(0xf);
    submit.destroy.push_back(reinterpret_cast<VkSemaphore>(nextRetired++));
    return submit;
}
void Indium::finishBinaryRetirementSubmit(VkDevice, VkQueue, BinaryRetirementSubmit& submit, bool ok) { assert(ok && submit.fence); }
void Indium::destroyBinaryRetirementSemaphores(VkDevice, std::vector<VkSemaphore>& destroy) {
    std::scoped_lock lock(callsMutex);
    destroyed.insert(destroyed.end(), destroy.begin(), destroy.end());
    destroy.clear();
}

static std::string dir;
static void setting(const char* name, const char* text) {
    FILE* f = fopen((dir + "/" + name).c_str(), "w"); assert(f); fputs(text, f); fclose(f);
}
static size_t callCount() { std::scoped_lock lock(callsMutex); return calls.size(); }
static std::vector<Indium::PendingSubmit> submits(std::initializer_list<uintptr_t> handles) {
    std::vector<Indium::PendingSubmit> result;
    for (auto handle: handles) {
        Indium::PendingSubmit submit;
        submit.commandBuffers.push_back({ VkStructureType(0), nullptr, reinterpret_cast<VkCommandBuffer>(handle), 0 });
        submit.waits.push_back({ VkStructureType(0), nullptr, reinterpret_cast<VkSemaphore>(handle + 1000), 1, 0, 0 });
        submit.signals.push_back({ VkStructureType(0), nullptr, reinterpret_cast<VkSemaphore>(handle + 2000), 1, 0, 0 });
        result.push_back(std::move(submit));
    }
    return result;
}

int main(int argc, char** argv) {
    assert(argc == 2);
    dir = argv[1];
    // 2 ms window, 4 submissions per batch; read on the first call
    setting("metal-submit-batch-us", "2000");
    setting("metal-submit-batch-max", "4");
    assert(Indium::SubmitBatcher::readSetting((dir + "/missing").c_str(), 7, 1, 9) == 7);
    setting("probe", "200000");
    assert(Indium::SubmitBatcher::readSetting((dir + "/probe").c_str(), 500, 500, 100000) == 100000);
    setting("probe", "invalid");
    assert(Indium::SubmitBatcher::readSetting((dir + "/probe").c_str(), 16, 1, 256) == 16);

    assert(Indium::SubmitBatcher::enabled());
    Indium::PrivateDevice device;
    {
        Indium::SubmitBatcher batcher(device);

        // 1. below the limit nothing is submitted, flushLocked() submits everything in order in one call
        {
            std::scoped_lock lock(device.queueMutex);
            batcher.appendLocked(submits({ 1, 2 }));
            batcher.appendLocked(submits({ 3 }));
            assert(callCount() == 0);
            batcher.flushLocked();
            assert(callCount() == 1);
            assert((calls[0].commandBuffers == std::vector<uintptr_t> { 1, 2, 3 }));
            assert((calls[0].waits == std::vector<uintptr_t> { 1001, 1002, 1003 }));
            assert((calls[0].signals == std::vector<uintptr_t> { 2001, 2002, 2003 }));
            assert(calls[0].fence == reinterpret_cast<VkFence>(0xf));
            batcher.flushLocked();
            assert(callCount() == 1);
            // the retirement the batch carried is handed out once
            auto retired = batcher.takeRetiredLocked();
            assert(retired.size() == 1 && reinterpret_cast<uintptr_t>(retired[0]) == 100);
            assert(batcher.takeRetiredLocked().empty());
        }

        // 2. reaching the limit submits at once, on the appending thread
        {
            std::scoped_lock lock(device.queueMutex);
            batcher.appendLocked(submits({ 11, 12, 13 }));
            assert(callCount() == 1);
            batcher.appendLocked(submits({ 14 }));
            assert(callCount() == 2);
            assert((calls[1].commandBuffers == std::vector<uintptr_t> { 11, 12, 13, 14 }));
            assert(calls[1].thread == std::this_thread::get_id());
        }

        // 3. otherwise the timer submits once the window has passed, on its own thread
        auto start = steady_clock::now();
        {
            std::scoped_lock lock(device.queueMutex);
            batcher.appendLocked(submits({ 21 }));
        }
        while (callCount() < 3) {
            assert(steady_clock::now() - start < seconds(5));
            std::this_thread::yield();
        }
        assert(steady_clock::now() - start >= microseconds(2000));
        assert((calls[2].commandBuffers == std::vector<uintptr_t> { 21 }));
        assert(calls[2].thread != std::this_thread::get_id());
        // the timer destroys what that batch retired, outside the queue mutex
        while (true) {
            std::scoped_lock lock(callsMutex);
            if (!destroyed.empty()) break;
        }

        // 4. a thread waiting on the CPU submits what is pending, and everything batched while it waits
        {
            std::scoped_lock lock(device.queueMutex);
            batcher.appendLocked(submits({ 31 }));
            assert(callCount() == 3);
        }
        {
            Indium::SubmitBatcher::WaitScope wait(batcher);
            assert(callCount() == 4);
            std::scoped_lock lock(device.queueMutex);
            batcher.appendLocked(submits({ 32 }));
            assert(callCount() == 5);
        }
        {
            std::scoped_lock lock(device.queueMutex);
            batcher.appendLocked(submits({ 33 }));
            assert(callCount() == 5);
        }

        // 5. shutdown stops the timer and submits what is left; nothing is submitted twice afterwards
        batcher.shutdown();
        assert(callCount() == 6);
        assert((calls[5].commandBuffers == std::vector<uintptr_t> { 33 }));
    }
    assert(callCount() == 6);

    // 6. the off switch is re-checked every 512 calls
    setting("metal-no-submit-batch", "");
    bool off = false;
    for (int i = 0; i < 512 && !off; ++i) off = !Indium::SubmitBatcher::enabled();
    assert(off);
    puts("SUBMIT_BATCH ok");
    return 0;
}
'''


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class SubmitBatcherChecks(unittest.TestCase):
    def test_limit_window_cpu_waits_retirement_shutdown_and_switch(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            include = path / 'include'
            (include / 'indium').mkdir(parents=True)
            (include / 'vulkan').mkdir()
            (include / 'vulkan/vulkan.h').write_text(VULKAN)
            (include / 'indium/device.private.hpp').write_text(FAKE_DEVICE)
            (include / 'indium/dynamic-vk.hpp').write_text(FAKE_DYNAMIC_VK)
            (include / 'indium/submit-batch.private.hpp').write_text(new_file(HEADER))
            (path / 'submit-batch.cpp').write_text(new_file(SOURCE))
            (path / 'check.cpp').write_text(HARNESS)
            settings = path / 'settings'
            settings.mkdir()
            build = subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-pthread', '-I', str(include),
                                    f'-DINDIUM_SUBMIT_BATCH_SETTINGS_DIR="{settings}"',
                                    str(path / 'submit-batch.cpp'), str(path / 'check.cpp'), '-o', str(path / 'check')],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(path / 'check'), str(settings)], capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn('SUBMIT_BATCH ok', run.stdout)

    def test_the_default_settings_are_the_guest_tmp_files(self):
        header = new_file(HEADER)
        self.assertIn('#define INDIUM_SUBMIT_BATCH_SETTINGS_DIR "/tmp"', header)
        source = new_file(SOURCE)
        for name, default, low, high in (('metal-submit-batch-us', 500, 500, 100000),
                                         ('metal-submit-batch-max', 16, 1, 256)):
            self.assertIn(f'INDIUM_SUBMIT_BATCH_SETTINGS_DIR "/{name}", {default}, {low}, {high})', source)
        self.assertIn('INDIUM_SUBMIT_BATCH_SETTINGS_DIR "/metal-no-submit-batch"', source)


class SubmitBatchUseChecks(unittest.TestCase):
    def test_only_command_buffers_nothing_outside_observes_join_the_batch(self):
        cmdbuf = patched_text(COMPONENT, 'src/indium/command-buffer.cpp')
        submit = sources.function(cmdbuf, 'Indium::PrivateCommandBuffer::submitReady')
        self.assertIn('bool batchable = end == submission.batches.size() && _drawablesToPresent.empty() && '
                      'Indium::SubmitBatcher::enabled();', submit)
        self.assertIn('batchable = batchable && !sema;', submit)
        self.assertIn('batchable = submission.batches[i].eventSignals.empty();', submit)
        self.assertIn('batcher.appendLocked(std::move(submits));', submit)
        # the others are submitted after the batch, with the retirement fence as before
        alone = submit[submit.index('// submitted on its own, after everything batched before it'):]
        self.assertLess(alone.index('batcher.flushLocked();'),
                        alone.index('vkQueueSubmit2(_privateDevice->graphicsQueue(), infos.size(), infos.data(), '
                                    'retirement.fence)'))
        self.assertLess(submit.index('textureUploader().flushLocked();'), submit.index('bool batchable'))

    def test_a_cpu_wait_flushes_before_taking_the_command_buffer_mutex(self):
        cmdbuf = patched_text(COMPONENT, 'src/indium/command-buffer.cpp')
        wait = sources.function(cmdbuf, 'Indium::PrivateCommandBuffer::waitUntilCompleted')
        self.assertLess(wait.index('Indium::SubmitBatcher::WaitScope batchWait(_privateDevice->submitBatcher());'),
                        wait.index('std::unique_lock lock(_mutex);'))

    def test_every_other_path_to_the_queue_submits_the_batch_first(self):
        sites = {
            'src/indium/texture.cpp': 2,
            'src/indium-kit/layer.cpp': 4,
        }
        for path, count in sites.items():
            text = patched_text(COMPONENT, path)
            locks = [m.end() for m in re.finditer(r'std::lock_guard queueLock\([^)]*graphicsQueueMutex\(\)\);\n', text)]
            self.assertEqual(len(locks), count, path)
            for end in locks:
                self.assertRegex(text[end:end + 200], r'^\s*\w+(->|\.)submitBatcher\(\)\.flushLocked\(\);', path)
        upload = sources.function(patched_text(COMPONENT, 'src/indium/texture-upload.cpp'),
                                  'Indium::TextureUploader::submitPendingLocked')
        self.assertLess(upload.index('_device.submitBatcher().flushLocked();'), upload.index('vkQueueSubmit'))
        device = patched_text(COMPONENT, 'src/indium/device.cpp')
        teardown = device[device.index('Indium::PrivateDevice::~PrivateDevice() {'):]
        self.assertLess(teardown.index('_submitBatcher.shutdown();'),
                        teardown.index('destroyRetiringBinarySemaphores(_device, _graphicsQueue);'))
        self.assertIn('src/indium/submit-batch.cpp', patched_text(COMPONENT, 'CMakeLists.txt'))


if __name__ == '__main__':
    unittest.main()
