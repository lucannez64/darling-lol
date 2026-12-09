"""The pipeline cache is saved by a per-device worker, never on a game or submission thread."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / 'patches/metal--deps--indium.patch'


def section(name):
    marker = f'diff --git a/{name} b/{name}\n'
    return PATCH.read_text().split(marker, 1)[1].split('\ndiff --git ', 1)[0]


def postimages(name):
    # Each hunk separately: never join across a source gap.
    hunks = re.split(r'(?m)^@@ [^\n]*\n', section(name))[1:]
    return [''.join(line[1:] for line in hunk.splitlines(keepends=True)
                    if line.startswith((' ', '+'))) for hunk in hunks]


def device_source():
    return '\n'.join(postimages('src/indium/device.cpp'))


def function(text, signature):
    start = text.index(signature)
    end = text.index('\n}\n', start) + len('\n}\n')
    return text[start:end]


def code_only(text):
    """Comments name the functions they describe; assert on the code, not the prose."""
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


class PipelineCacheSaveChecks(unittest.TestCase):
    def test_the_save_rate_is_limited_to_30_seconds_and_512_pipelines(self):
        note = function(device_source(), 'void Indium::PrivateDevice::notePipelineCreated()')
        self.assertIn('pending >= 512', note)
        self.assertIn('30000000000ULL', note)
        self.assertNotIn('250000000ULL', note)
        self.assertNotIn('pending >= 8', note)

    def test_pipeline_creation_never_writes_the_cache_itself(self):
        # The creating thread is a game thread; a synchronous whole-file write there is
        # the stall this change removes.
        note = code_only(function(device_source(), 'void Indium::PrivateDevice::notePipelineCreated()'))
        self.assertNotIn('savePipelineCache()', note)
        self.assertIn('_pipelineCacheSaveRequested = true;', note)
        self.assertIn('_pipelineCacheSaverCv.notify_all();', note)

    def test_the_pending_count_is_claimed_before_the_snapshot_and_restored_on_failure(self):
        save = function(device_source(), 'void Indium::PrivateDevice::savePipelineCache()')
        claim = save.index('_pipelineCacheUnsaved.exchange(0')
        # The call, not the .isAvailable() guard at the top of the function.
        snapshot = save.index('vkGetPipelineCacheData(_device')
        self.assertLess(claim, snapshot, 'the count must be claimed before the cache is read')
        self.assertNotIn('_pipelineCacheUnsaved.store(0', save)
        # Two early returns plus the write/rename failure path.
        self.assertEqual(save.count('_pipelineCacheUnsaved.fetch_add(claimed'), 3)

    def test_a_failed_flush_does_not_install_a_truncated_cache(self):
        save = function(device_source(), 'void Indium::PrivateDevice::savePipelineCache()')
        self.assertIn('fclose(f) == 0 && ok && rename(', save)
        self.assertNotIn('\t\tfclose(f);\n', save)

    def test_every_device_gets_a_saver_and_it_is_joinable(self):
        source = device_source()
        self.assertIn('globalDeviceList.back()->startPipelineCacheSaver();', source)
        start = function(source, 'void Indium::PrivateDevice::startPipelineCacheSaver()')
        self.assertIn('_pipelineCacheSaver = std::thread(', start)
        self.assertNotIn('.detach()', start)
        header = '\n'.join(postimages('private-include/indium/device.private.hpp'))
        self.assertIn('std::thread _pipelineCacheSaver;', header)

    def test_the_worker_wakes_on_the_interval_a_request_or_a_stop(self):
        start = function(device_source(), 'void Indium::PrivateDevice::startPipelineCacheSaver()')
        self.assertIn('std::chrono::seconds(30)', start)
        self.assertIn('_pipelineCacheSaverStop || _pipelineCacheSaveRequested', start)
        self.assertIn('_pipelineCacheSaveRequested = false;', start)

    def test_shutdown_joins_the_savers_before_the_device_list_is_cleared(self):
        # finit() destroys the Vulkan instance right after this returns, so a saver still
        # running would call into a destroyed instance.
        finit = function(device_source(), 'void Indium::finitGlobalDeviceList()')
        self.assertLess(finit.index('stopPipelineCacheSaver()'), finit.index('globalDeviceList.clear()'))
        stop = function(device_source(), 'void Indium::PrivateDevice::stopPipelineCacheSaver()')
        self.assertIn('_pipelineCacheSaver.join()', stop)
        self.assertIn('savePipelineCache();', stop)

    def test_the_destructor_stops_the_saver_so_a_joinable_thread_cannot_terminate(self):
        # globalDeviceList is a global vector: its static destructor can destroy a device
        # without finit() having run.
        source = device_source()
        destructor = function(source, 'Indium::PrivateDevice::~PrivateDevice()')
        self.assertIn('stopPipelineCacheSaver();', destructor)
        self.assertLess(destructor.index('stopPipelineCacheSaver()'),
                        destructor.index('destroyRetiringBinarySemaphores'))

    def test_the_submission_flush_timer_does_not_save_the_cache(self):
        self.assertNotIn('savePipelineCache', '\n'.join(postimages('src/indium/command-buffer.cpp')))


if __name__ == '__main__':
    unittest.main()
