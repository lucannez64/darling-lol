"""POSIX_SPAWN_CLOEXEC_DEFAULT must leave Darling's own descriptors alone.

The flag marked every open descriptor close-on-exec, including the child's
darlingserver RPC socket and process lifetime pipe. The lifetime pipe is passed
on to mldr across execve (on kernels without pidfds), so closing it made the
new image fail to start. Descriptors in the guard table, which are exactly
Darling's own, are now skipped. Backport of upstream darling-xnu 814c501.
"""
from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_runtime_compatibility as sources  # noqa: E402

EMU = 'darling/src/libsystem_kernel/emulation/'


class _Needs:
    def skipTest(self, reason):
        raise unittest.SkipTest(reason)


def new_side(path):
    """The patched file (#412: 814c501 is upstream since xnu 31198b9c)."""
    return sources.CompatibilityChecks.patched(_Needs(), 'xnu', path)


class SpawnCloexecDefaultTests(unittest.TestCase):
    def test_guarded_descriptors_keep_their_flags(self):
        text = new_side(EMU + 'src/xnu_syscall/bsd/impl/process/posix_spawn.c')
        self.assertIn('#include <darling/emulation/common/guarded/table.h>', text)
        skip = text.index('if (guard_table_check(fd, guard_flag_prevent_close)) {')
        self.assertLess(skip, text.index('if (desc && desc->factp) {', skip))


if __name__ == '__main__':
    unittest.main()
