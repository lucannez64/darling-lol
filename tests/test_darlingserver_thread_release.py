"""A thread that exits through `checkout` must be released by darlingserver.

`Checkout::processCall` sends its reply directly through the server, bypassing
`Thread::pushCallReply`, the only place that deactivates a thread's call. A dead
thread is released only once it has no active call, and until then it keeps its
process alive: the process's Mach ports are never destroyed and its peers never
get the dead-name or no-senders notification. The League client UX waits forever
for a GPU helper that had any short-lived thread.
"""
import re
from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import combined_path, patch_file, patched_text  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]


def patched_function(patch, path, name):
    """`name` as the patch leaves `path`: only its hunks (context and added lines)."""
    sections = patch_file(patch).read_text().split('diff --git ')
    section = next(s for s in sections if s.startswith('a/' + path + ' b/'))
    new_side = '\n'.join(line[1:] for line in section.splitlines()
                         if line[:1] in (' ', '+') and not line.startswith('+++'))
    match = re.search(r'^void DarlingServer::' + re.escape(name) + r'\(\) \{[\s\S]*?^\};', new_side, re.M)
    if not match:
        raise AssertionError(f'{name} is not in the {path} patch')
    return match.group()


class CheckoutReleasesThreadTests(unittest.TestCase):
    # #412: upstream darlingserver aca01f82 releases the dying thread's call itself
    # (Call::Checkout::processCall deactivates it, resets _thread, then replies). The queue
    # (rclol-checkout-deactivate-guard) keeps the pre-#412 guard against a mismatched call.
    def setUp(self):
        source = patched_text('darlingserver', 'src/call.cpp')
        match = re.search(r'^void DarlingServer::Call::Checkout::processCall\(\) \{[\s\S]*?^\};', source, re.M)
        self.checkout = match.group()

    def test_dead_thread_call_is_deactivated_after_the_direct_reply(self):
        body = self.checkout
        died = body.index('if (threadDied) {')
        reply = body.index('_sendReply(code);', died)
        self.assertLess(body.index('deactivateCall(self);', died), reply)
        self.assertLess(body.index('_thread.reset();', died), reply)
        # Only the thread that notifyDead() marked dead.
        self.assertRegex(body, r'thread->notifyDead\(\);\s*\n\s*threadDied = true;')

    def test_exec_checkout_keeps_its_thread(self):
        # An exec checkout keeps the thread running in the new image; nothing to release.
        self.assertEqual(len(re.findall(r'threadDied = true;', self.checkout)), 1)
        exec_branch = self.checkout[:self.checkout.index('} else {\n\t\t\t\tthread->notifyDead();')]
        self.assertNotIn('threadDied', exec_branch.split('bool threadDied = false;', 1)[1])

    def test_mismatched_call_does_not_take_the_server_down(self):
        # _deactivateCallLocked throws when the thread was interrupted for a signal
        # with another call saved; that must not abort darlingserver.
        self.assertRegex(self.checkout, r'try \{[^}]*deactivateCall\([^}]*\} catch \(const std::exception&')


if __name__ == '__main__':
    unittest.main()
