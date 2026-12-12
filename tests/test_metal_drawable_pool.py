"""Run the patched CAMetalLayer drawable hand-out against a deterministic pool, without a GPU.

A presented drawable returns to the pool only when the compositor block that
queuePresent: sends to the main queue runs. A main thread that asks for a
drawable while the pool is empty cannot run that block, so nextDrawable has to
present the queued drawables itself instead of timing out after one second.

darling-lol PR #20 and the loading-stall fix 03fcf60a3 added that. Upstream
darling-cocotron (pinned since df012cca6) does the same in -nextDrawable: a
main thread with queued presents runs -renderPendingPresents of the layer
context in place, hands back the displayed drawable when the pass left the
pool empty, and -queuePresent: wakes a waiting main thread. These checks run
the upstream loop.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_runtime_compatibility as sources


@unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
class MetalDrawablePoolChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def wait_loop(self):
        source = self.patched('cocotron', 'QuartzCore/CAMetalLayer.mm')
        method = source.split('- (id<CAMetalDrawable>)nextDrawable\n{', 2)[2]
        loop = method[method.index('\twhile (_usableDrawablesBitmap == 0) {'):
                      method.index('\tif (_usableDrawablesBitmap == 0) {\n\t\t// timeout reached')]
        # Translate only the Objective-C message syntax; the loop itself is the shipped code.
        for objc, cpp in (('[NSThread isMainThread]', 'threadIsMain()'),
                          ('[NS_EXTRA(CALayer, self)->_context retain]', 'contextRetain()'),
                          ('CALayerContext* context', 'Context* context'),
                          ('[_drawableCondition unlock]', 'conditionUnlock()'),
                          ('[_drawableCondition lock]', 'conditionLock()'),
                          ('[_drawableCondition waitUntilDate: endTime]', 'conditionWaitUntilDate()'),
                          ('[_drawableCondition wait]', 'conditionWait()'),
                          ('[context renderPendingPresents]', 'contextRender()'),
                          ('[context release]', 'contextRelease(context)'),
                          ('[self releaseDisplayedDrawable]', 'releaseDisplayedDrawable()')):
            self.assertIn(objc, loop)
            loop = loop.replace(objc, cpp)
        self.assertNotIn('[', loop.replace('[]', ''))
        return source, loop

    def test_queue_present_wakes_a_waiting_main_thread_before_unlocking(self):
        source, _ = self.wait_loop()
        body = source.split('- (void)queuePresent: (NSUInteger)drawableID\n{', 1)[1].split('\n}\n', 1)[0]
        lock = body.index('[_drawableCondition lock];')
        queued = body.index('++_queuedDrawableCount;')
        wake = body.index('if (_mainThreadWaitingForDrawable) {')
        broadcast = body.index('[_drawableCondition broadcast];')
        unlock = body.index('[_drawableCondition unlock];')
        self.assertLess(lock, queued)
        self.assertLess(queued, wake)
        self.assertLess(wake, broadcast)
        self.assertLess(broadcast, unlock)
        # The waiter flag is only touched with the condition held.
        loop = source.split('- (id<CAMetalDrawable>)nextDrawable\n{', 2)[2]
        self.assertIn('_mainThreadWaitingForDrawable = YES;', loop)
        self.assertIn('_mainThreadWaitingForDrawable = NO;', loop)

    def test_main_thread_presents_queued_drawables_instead_of_timing_out(self):
        _, loop = self.wait_loop()
        fixture = r'''
#include <atomic>
#include <cassert>
#include <cstdint>
using BOOL = bool;
using NSUInteger = unsigned long;
constexpr bool YES = true, NO = false;
#define nil nullptr

struct Context { int retains = 0; };

// Pool model: three drawables, as in CAMetalLayerInternal.
struct Layer {
    uint8_t _usableDrawablesBitmap = 0;
    NSUInteger _queuedDrawableCount = 0;
    int queued[3] = {};
    int lastPresented = -1;
    bool _allowsNextDrawableTimeout = true;
    bool _mainThreadWaitingForDrawable = false;

    bool mainThread = true, canRender = true, hasContext = true, locked = true;
    int pendingWorkerPresent = -1;   // drawable the submit worker queues while the caller waits
    int mainThreadChecks = 0, renders = 0, handBacks = 0, timedWaits = 0, wakeups = 0;
    Context context;

    bool threadIsMain() { ++mainThreadChecks; return mainThread; }
    void conditionUnlock() { assert(locked); locked = false; }
    void conditionLock() { assert(!locked); locked = true; }
    Context* contextRetain() { if (!hasContext) return nullptr; ++context.retains; return &context; }
    void contextRelease(Context* c) { assert(c == &context && c->retains > 0); --c->retains; }
    void queuePresent(int id) {
        queued[_queuedDrawableCount++] = id;
        if (_mainThreadWaitingForDrawable) ++wakeups;
    }
    // renderPendingPresents: take the oldest queued drawable and display it,
    // recycling the one it replaces on screen.
    BOOL contextRender() {
        assert(!locked);   // releaseDrawable: takes the condition lock
        ++renders;
        if (!canRender || _queuedDrawableCount == 0) return NO;
        int next = queued[0];
        queued[0] = queued[1]; queued[1] = queued[2];
        --_queuedDrawableCount;
        if (lastPresented >= 0) _usableDrawablesBitmap |= 1u << lastPresented;
        lastPresented = next;
        return YES;
    }
    // Recycles the displayed drawable; its content was copied during the pass.
    void releaseDisplayedDrawable() {
        assert(!locked);
        ++handBacks;
        if (lastPresented >= 0) _usableDrawablesBitmap |= 1u << lastPresented;
        lastPresented = -1;
    }
    bool conditionWaitUntilDate() {
        assert(locked);
        ++timedWaits;
        if (pendingWorkerPresent >= 0) {
            // Only a main-thread waiter that registered itself is woken by queuePresent:.
            const int before = wakeups;
            queuePresent(pendingWorkerPresent);
            pendingWorkerPresent = -1;
            return wakeups > before;
        }
        return false;   // one second passed
    }
    void conditionWait() { assert(false); }

    // Returns false on timeout.
    bool waitForDrawable() {
''' + loop + r'''
        assert(locked);
        assert(!_mainThreadWaitingForDrawable && context.retains == 0);
        return _usableDrawablesBitmap != 0;
    }
};

int main() {
    {   // Steady state: a free drawable costs no thread check, render or wait.
        Layer layer; layer._usableDrawablesBitmap = 0b110; layer.lastPresented = 0;
        assert(layer.waitForDrawable());
        assert(layer.mainThreadChecks == 0 && layer.renders == 0 && layer.timedWaits == 0);
    }
    {   // End of loading: one drawable on screen, two queued, main thread asks for a third.
        Layer layer; layer.lastPresented = 0; layer.queuePresent(1); layer.queuePresent(2);
        assert(layer.waitForDrawable());
        assert(layer._usableDrawablesBitmap == 0b001 && layer.lastPresented == 1 && layer._queuedDrawableCount == 1);
        assert(layer.renders == 1 && layer.handBacks == 0 && layer.timedWaits == 0);
    }
    {   // Nothing on screen yet and all three queued: the pass displays the first,
        // and the main thread hands it back itself.
        Layer layer; layer.queuePresent(0); layer.queuePresent(1); layer.queuePresent(2);
        assert(layer.waitForDrawable());
        assert(layer._usableDrawablesBitmap == 0b001 && layer.renders == 1 && layer.handBacks == 1);
        assert(layer.timedWaits == 0 && layer._queuedDrawableCount == 2);
    }
    {   // The submit worker has not queued the presentation yet: wait, get woken by it, then present.
        Layer layer; layer.lastPresented = 0; layer.pendingWorkerPresent = 1;
        assert(layer.waitForDrawable());
        assert(layer.timedWaits == 1 && layer.wakeups == 1 && layer.renders == 1 && layer._usableDrawablesBitmap == 0b001);
    }
    {   // Another thread waits for the main thread and never renders.
        Layer layer; layer.mainThread = false; layer.lastPresented = 0; layer.queuePresent(1); layer.queuePresent(2);
        assert(!layer.waitForDrawable());
        assert(layer.renders == 0 && layer.timedWaits == 1 && layer.wakeups == 0);
    }
    {   // A context that cannot render yet: one attempt, then the timed wait instead of spinning.
        Layer layer; layer.canRender = false; layer.lastPresented = 0; layer.queuePresent(1); layer.queuePresent(2);
        assert(!layer.waitForDrawable());
        assert(layer.renders == 1 && layer.timedWaits == 1);
    }
    {   // No layer context yet: the timed wait, without a render.
        Layer layer; layer.hasContext = false; layer.lastPresented = 0; layer.queuePresent(1);
        assert(!layer.waitForDrawable());
        assert(layer.renders == 0 && layer.timedWaits == 1);
    }
    {   // Nothing queued and nothing arriving: still the one-second timeout.
        Layer layer; layer.lastPresented = 0;
        assert(!layer.waitForDrawable());
        assert(layer.renders == 0 && layer.timedWaits == 1);
    }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path/'check.cpp').write_text(fixture)
            result = subprocess.run(['c++', '-std=c++17', str(path/'check.cpp'), '-o', str(path/'check')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(path/'check')], check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
