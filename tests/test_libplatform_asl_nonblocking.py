"""_simple_asl_send must not block on a full log socket.

It wrote each message to the syslog datagram socket with a plain blocking
sendto. When something holds /var/run/syslog (launchd does) and nobody drains
it, the queue fills (10 datagrams by default on Linux) and every later caller
sleeps in sendto forever: any process that logs through libplatform
(libdispatch, libxpc and others) hangs. Logging is best effort, so the send is
now MSG_DONTWAIT and a full queue drops the message. Backport of upstream
darling-libplatform 5df459e.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402



def new_side(path):
    """`path` as built. #412: upstream carries this libplatform change, so darling-lol no longer patches it
    and the file is read at the submodule revision the pinned Darling superproject records."""
    return patched_text('libplatform', path)


class AslNonblockingTests(unittest.TestCase):
    def test_log_send_does_not_wait(self):
        text = new_side('src/simple/asl.c')
        self.assertIn('__sendto(asl_fd, cp, strlen(cp), MSG_DONTWAIT, NULL, 0);', text)
        self.assertNotIn('__sendto(asl_fd, cp, strlen(cp), 0, NULL, 0);', text)


if __name__ == '__main__':
    unittest.main()
