"""The pipeline cache is saved by a saver thread, never on a game thread (#427).

Upstream Indium (the ecc27af9 pins) replaced the old device-level cache with
PipelineCache (src/indium/pipeline-cache.cpp). It already writes the file
atomically, checking close() before rename(), and claims the dirty state
under its mutex. It still rewrote the whole file every 2 s from the thread
that created a pipeline; the queue patch pr427-pipeline-cache-saver moves
that write to a saver thread. These tests compile the patched cache with a
fake Vulkan driver and check which thread writes the file, and when.
"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from patch_sources import patched_text

COMPONENT = 'metal--deps--indium'
HEADERS = ('pipeline-cache.private.hpp', 'sha256.private.hpp', 'dynamic-vk.hpp',
           'hdr-compat.hpp', 'instance.private.hpp', 'cache-files.private.hpp')
SOURCES = ('pipeline-cache.cpp', 'cache-files.cpp', 'sha256.cpp')

HARNESS = r'''
#include <indium/pipeline-cache.private.hpp>
#include <indium/dynamic-vk.hpp>

#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <string>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>

namespace Indium {
	VkInstance globalInstance = reinterpret_cast<VkInstance>(1);
	namespace DynamicVK {
		PFN_vkGetInstanceProcAddr vkGetInstanceProcAddr = nullptr;
		DynamicFunction<PFN_vkCreatePipelineCache> vkCreatePipelineCache("vkCreatePipelineCache");
		DynamicFunction<PFN_vkDestroyPipelineCache> vkDestroyPipelineCache("vkDestroyPipelineCache");
		DynamicFunction<PFN_vkGetPipelineCacheData> vkGetPipelineCacheData("vkGetPipelineCacheData");
		DynamicFunction<PFN_vkMergePipelineCaches> vkMergePipelineCaches("vkMergePipelineCaches");
	}
}

static Indium::PipelineCacheIdentity identity;
static std::thread::id mainThread;
static std::atomic<int> readsOnMain {0};
static std::atomic<int> readsElsewhere {0};

// the first cache made is the live one the test's PipelineCache creates pipelines with
static VkPipelineCache liveCache = VK_NULL_HANDLE;
static std::atomic<int> payloadByte {0x5a};
static std::atomic<bool> failGetData {false};
static std::atomic<int> merges {0};
static std::atomic<int> mergesIntoLive {0};

static VKAPI_ATTR VkResult VKAPI_CALL createCache(VkDevice, const VkPipelineCacheCreateInfo*, const VkAllocationCallbacks*, VkPipelineCache* cache) {
	*cache = reinterpret_cast<VkPipelineCache>(new int(0));
	if (liveCache == VK_NULL_HANDLE) {
		liveCache = *cache;
	}
	return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL destroyCache(VkPipelineCache cache, const VkAllocationCallbacks*) {
	delete reinterpret_cast<int*>(cache);
}

static VKAPI_ATTR void VKAPI_CALL destroyCacheWithDevice(VkDevice, VkPipelineCache cache, const VkAllocationCallbacks* allocator) {
	destroyCache(cache, allocator);
}

// A blob with the Vulkan header the identity names, then some payload.
static VKAPI_ATTR VkResult VKAPI_CALL getData(VkDevice, VkPipelineCache, size_t* size, void* data) {
	const size_t total = 16 + VK_UUID_SIZE + 64;
	if (data == nullptr) {
		*size = total;
		return VK_SUCCESS;
	}
	if (failGetData) {
		return VK_ERROR_OUT_OF_HOST_MEMORY;
	}
	if (std::this_thread::get_id() == mainThread) {
		++readsOnMain;
	} else {
		++readsElsewhere;
	}
	uint8_t* out = static_cast<uint8_t*>(data);
	memset(out, payloadByte, total);
	uint32_t words[4] = { 16 + VK_UUID_SIZE, VK_PIPELINE_CACHE_HEADER_VERSION_ONE, identity.vendorID, identity.deviceID };
	memcpy(out, words, sizeof(words));
	memcpy(out + 16, identity.pipelineCacheUUID.data(), VK_UUID_SIZE);
	*size = total;
	return VK_SUCCESS;
}

// Vulkan: the destination of a merge must be externally synchronized, which the live cache is not.
static VKAPI_ATTR VkResult VKAPI_CALL mergeCaches(VkDevice, VkPipelineCache destination, uint32_t, const VkPipelineCache*) {
	++merges;
	if (destination == liveCache) {
		++mergesIntoLive;
	}
	return VK_SUCCESS;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL procAddr(VkInstance, const char* name) {
	std::string wanted = name;
	if (wanted == "vkCreatePipelineCache") return reinterpret_cast<PFN_vkVoidFunction>(createCache);
	if (wanted == "vkDestroyPipelineCache") return reinterpret_cast<PFN_vkVoidFunction>(destroyCacheWithDevice);
	if (wanted == "vkGetPipelineCacheData") return reinterpret_cast<PFN_vkVoidFunction>(getData);
	if (wanted == "vkMergePipelineCaches") return reinterpret_cast<PFN_vkVoidFunction>(mergeCaches);
	return nullptr;
}

static bool exists(const std::string& path) {
	struct stat st;
	return stat(path.c_str(), &st) == 0;
}

// Waits for a condition the saver thread makes true, failing after a bound.
template<typename Condition>
static bool eventually(Condition condition) {
	auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(10);
	while (!condition()) {
		if (std::chrono::steady_clock::now() > deadline) {
			return false;
		}
		std::this_thread::sleep_for(std::chrono::milliseconds(5));
	}
	return true;
}

int main(int argc, char** argv) {
	assert(argc == 2);
	const std::string directory = argv[1];
	mainThread = std::this_thread::get_id();
	identity.vendorID = 0x1002;
	identity.deviceID = 0x7340;
	identity.pipelineCacheUUID.fill(7);
	identity.deviceUUID.fill(9);
	Indium::DynamicVK::vkGetInstanceProcAddr = procAddr;
	const std::string path = directory + "/cache.indpc";

	{
		Indium::PipelineCache cache(reinterpret_cast<VkDevice>(1), identity, directory, "cache.indpc");
		assert(cache.persistent());

		// One pipeline: nothing is written, least of all on the creating thread.
		cache.noteChanged();
		std::this_thread::sleep_for(std::chrono::milliseconds(200));
		if (exists(path) || readsOnMain != 0 || readsElsewhere != 0) {
			fprintf(stderr, "a single pipeline wrote the cache\n");
			return 1;
		}

		// 512 pending pipelines wake the saver, which writes on its own thread.
		for (int i = 1; i < 512; ++i) {
			cache.noteChanged();
		}
		if (!eventually([&]() { return exists(path) && readsElsewhere > 0; })) {
			fprintf(stderr, "512 pending pipelines did not wake the saver\n");
			return 2;
		}
		if (readsOnMain != 0) {
			fprintf(stderr, "the creating thread read the cache\n");
			return 3;
		}

		// A failed write keeps the cache dirty, so the next save still writes.
		cache.noteChanged();
		chmod(directory.c_str(), 0500);
		bool failed = !cache.save();
		chmod(directory.c_str(), 0700);
		if (!failed) {
			fprintf(stderr, "a save into a read-only directory reported success\n");
			return 4;
		}
		if (!cache.save()) {
			fprintf(stderr, "a failed write lost the pending pipelines\n");
			return 5;
		}

		// A failed read of the cache's data keeps it dirty too.
		cache.noteChanged();
		failGetData = true;
		bool readFailed = !cache.save();
		failGetData = false;
		if (!readFailed) {
			fprintf(stderr, "a failed cache read reported a save\n");
			return 7;
		}
		if (!cache.save()) {
			fprintf(stderr, "a failed cache read lost the pending pipelines\n");
			return 8;
		}

		// What another process saved is merged into a copy, never into the live cache.
		{
			payloadByte = 0x5b;
			Indium::PipelineCache other(reinterpret_cast<VkDevice>(1), identity, directory, "cache.indpc");
			other.noteChanged();
			other.save();
			payloadByte = 0x5a;
		}
		cache.noteChanged();
		if (!cache.save() || merges == 0 || mergesIntoLive != 0) {
			fprintf(stderr, "another process's save was not merged into a copy (merges %d, into the live cache %d)\n",
			        merges.load(), mergesIntoLive.load());
			return 9;
		}

		// What is left is written when the cache goes away, after the saver stopped.
		cache.noteChanged();
		unlink(path.c_str());
		readsOnMain = 0;
	}
	if (!exists(path) || readsOnMain != 1) {
		fprintf(stderr, "the destroyed cache did not write what was left\n");
		return 6;
	}

	// Stopping twice, from two threads, joins the saver once.
	{
		Indium::PipelineCache cache(reinterpret_cast<VkDevice>(1), identity, directory, "other.indpc");
		std::thread other([&]() { cache.stopSaver(); });
		cache.stopSaver();
		other.join();
	}
	return 0;
}
'''


def function(text, signature):
    """A top-level function; upstream Indium closes its members with '};'."""
    start = text.index(signature)
    end = re.compile(r'\n};?\n').search(text, start).end()
    return text[start:end]


class PipelineCacheSaveChecks(unittest.TestCase):
    def source(self):
        return patched_text(COMPONENT, 'src/indium/pipeline-cache.cpp')

    def test_the_save_rate_is_limited_to_30_seconds_and_512_pipelines(self):
        source = self.source()
        self.assertIn('constexpr auto saveInterval = std::chrono::seconds(30);', source)
        self.assertIn('constexpr uint32_t saveBatch = 512;', source)
        self.assertNotIn('std::chrono::seconds(2);', source)

    def test_pipeline_creation_never_writes_the_cache_itself(self):
        note = function(self.source(), 'void Indium::PipelineCache::noteChanged()')
        self.assertNotIn('saveLocked()', note)
        self.assertNotIn('save()', note)
        self.assertNotIn('_mutex', note.replace('_saverMutex', ''))
        self.assertIn('requestSave();', note)

    def test_the_exit_flush_and_the_destructor_stop_the_saver_first(self):
        source = self.source()
        flush = function(source, 'void flushAll()')
        self.assertLess(flush.index('cache->stopSaver();'), flush.index('cache->save();'))
        destructor = function(source, 'Indium::PipelineCache::~PipelineCache()')
        self.assertLess(destructor.index('unregisterCache(this);'), destructor.index('stopSaver();'))
        self.assertLess(destructor.index('stopSaver();'), destructor.index('save();'))
        self.assertNotIn('.detach()', source)

    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_the_saver_thread_writes_the_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            include = root / 'include/indium'
            include.mkdir(parents=True)
            for name in HEADERS:
                (include / name).write_text(patched_text(COMPONENT, 'private-include/indium/' + name))
            sources = []
            for name in SOURCES:
                path = root / name
                path.write_text(patched_text(COMPONENT, 'src/indium/' + name))
                sources.append(str(path))
            harness = root / 'harness.cpp'
            harness.write_text(HARNESS)
            binary = root / 'harness'
            build = subprocess.run(
                ['c++', '-std=c++17', '-O1', '-pthread', '-I', str(root / 'include'),
                 str(harness), *sources, '-o', str(binary)],
                capture_output=True, text=True)
            if build.returncode != 0 and 'vulkan/vulkan.h' in build.stderr:
                self.skipTest('Vulkan headers not installed')
            self.assertEqual(build.returncode, 0, build.stderr)
            cache = root / 'cache'
            cache.mkdir(mode=0o700)
            result = subprocess.run([str(binary), str(cache)], capture_output=True, text=True,
                                    timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
