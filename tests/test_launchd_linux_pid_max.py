"""launchd must accept anonymous jobs for every Linux PID.

job_new_anonymous() rejected any PID of 100000 or more, XNU's PID_MAX. Under
Darling the guest PIDs are Linux PIDs, which go up to PID_MAX_LIMIT (4194304)
on 64-bit kernels, the default pid_max of current distributions. Once the host
handed out PIDs past 99999, launchd refused to track processes it had not
started. darling-lol backported upstream darling 62d5c1b8; #412: it is in the
ecc27af9 pin, so this reads the file as the darling queue leaves it.
"""
from pathlib import Path
import re
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def new_side(path):
    return patched_text('darling', path)


class LaunchdPidMaxTests(unittest.TestCase):
    def test_darling_limit_is_linux_pid_max_limit(self):
        text = new_side('src/launchd/src/core.c')
        guard = text.index('#ifndef DARLING\n\tif (anonpid >= 100000) {')
        darling = text[guard:]
        branch = darling[darling.index('#else'):darling.index('#endif')]
        self.assertRegex(branch, r'if \(anonpid >= 4194304\) \{')
        self.assertIsNone(re.search(r'anonpid >= 100000', branch))


if __name__ == '__main__':
    unittest.main()
