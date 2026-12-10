"""Compile shipped display-link code with a failed thread start and stops around callbacks.

#412: darling-lol's display link kept its state in a per-process host file
(descriptor, I/O and flock failures, a dispatch pump) to work around guest
threads that did not observe each other's writes, and carried a FrameSink
bridge for Electron 22.3.27 / Chromium 108 only. Upstream Darling (ecc27af9
gitlink: "CoreVideo: run CVDisplayLink callbacks on a timer thread") replaced
it with a CFType link whose state is shared with one detached timer thread per
start, so the host-file failure modes no longer exist; the FrameSink bridge
fails closed on any other Chromium and is not carried. What still matters is
covered by upstream and checked here on the patched source: a failed thread
start leaves the link stopped with its reference released and a later start
retries; a running link is not started twice; a stop waits for a callback in
progress unless the callback itself stops its link. Upstream's guest tests
(tests/src/cvdisplaylink_lifecycle.c, cvdisplaylink_set_paused.c) cover the
timer thread itself.
"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_runtime_compatibility as runtime

SOURCE = 'src/frameworks/CoreVideo/src/CVDisplayLink.mm'

HARNESS = r'''
#include <assert.h>
#include <atomic>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>
using CVReturn = int;
constexpr int kCVReturnSuccess = 0, kCVReturnError = -6660, kCVReturnInvalidArgument = -6661;
constexpr int kCVReturnAllocationFailed = -6662;
using CVDisplayLinkOutputCallback = void *;
using CVDisplayLinkOutputHandler = void *;
#define Block_release(block) ((void)(block))
struct __CVDisplayLink;
using CVDisplayLinkRef = __CVDisplayLink *;
// LINK_STATE
struct __CVDisplayLink { LinkState *state; };
static bool isValidLink(CVDisplayLinkRef link) { return link && link->state; }
static int creates, create_error;
static void *linkThread(void *) { return nullptr; }
static int fake_create(pthread_t *thread, const pthread_attr_t *, void *(*)(void *), void *arg) {
    ++creates;
    if (create_error) return create_error;
    free(arg);  // the stand-in thread never runs
    *thread = pthread_self();
    return 0;
}
'''

MAIN = r'''
static __CVDisplayLink link;
static std::atomic<bool> stopped{false};
static void *stopper(void *) { CVDisplayLinkStop(&link); stopped = true; return nullptr; }

int main() {
    link.state = stateCreate();
    LinkState *state = link.state;
    assert(CVDisplayLinkStart(nullptr) == kCVReturnInvalidArgument);

    // No thread: the start fails, the thread's reference is released and the link stays stopped.
    create_error = EAGAIN;
    assert(CVDisplayLinkStart(&link) == kCVReturnError);
    assert(!state->running && state->refs == 1 && creates == 1);

    // A later start retries; a running link is not started twice.
    create_error = 0;
    assert(CVDisplayLinkStart(&link) == kCVReturnSuccess);
    assert(state->running && state->refs == 2 && creates == 2);
    uint64_t generation = state->generation;
    assert(CVDisplayLinkStart(&link) == kCVReturnSuccess && creates == 2);

    // A callback that stops its own link returns at once; the old thread's generation is retired.
    state->inCallback = true;
    state->callbackThread = pthread_self();
    assert(CVDisplayLinkStop(&link) == kCVReturnSuccess);
    assert(!state->running && state->generation != generation);
    assert(CVDisplayLinkStop(&link) == kCVReturnSuccess);  // stopping a stopped link is fine

    // Another thread's stop waits until the callback in progress returns.
    assert(CVDisplayLinkStart(&link) == kCVReturnSuccess && state->running);
    pthread_t other;
    assert(pthread_create(&other, nullptr, stopper, nullptr) == 0);
    struct timespec pause = {0, 50 * 1000 * 1000};
    nanosleep(&pause, nullptr);
    assert(!stopped);
    pthread_mutex_lock(&state->lock);
    state->inCallback = false;
    pthread_cond_broadcast(&state->cond);
    pthread_mutex_unlock(&state->lock);
    pthread_join(other, nullptr);
    assert(stopped && !state->running);
    return 0;
}
'''


class DisplayLinkFailureChecks(unittest.TestCase):
    def test_failed_thread_start_and_stops_around_callbacks(self):
        if not shutil.which('c++'):
            self.skipTest('C++ compiler required')
        source = runtime.CompatibilityChecks().patched('darling', SOURCE)
        state_start = source.index('struct LinkState\n{')
        state = source[state_start:source.index('\n};', state_start) + 3]
        state = state.replace('_Atomic int32_t refs;', 'std::atomic<int32_t> refs;')
        self.assertIn('std::atomic<int32_t> refs;', state)
        thread_start = source.index('struct ThreadStart\n{')
        state += source[thread_start:source.index('\n};', thread_start) + 3]
        bodies = ''
        for name in ('stateCreate', 'stateRetain', 'stateRelease', 'stopLink', 'CVDisplayLinkStart',
                     'CVDisplayLinkStop'):
            bodies += runtime.function(source, name)
        self.assertEqual(bodies.count('pthread_create('), 1)
        bodies = bodies.replace('pthread_create(', 'fake_create(')
        program = HARNESS.replace('// LINK_STATE', state) + bodies + MAIN
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'probe.cc').write_text(program)
            build = subprocess.run(['c++', '-std=c++17', '-pthread', str(path / 'probe.cc'),
                                    '-o', str(path / 'probe')], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            subprocess.run([str(path / 'probe')], check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
