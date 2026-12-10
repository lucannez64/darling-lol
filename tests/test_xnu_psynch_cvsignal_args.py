"""psynch condition signals must pass their 64-bit arguments whole.

XNU declares psynch_cvsignal with 64-bit cvlsgen and mugen words, but the
emulation took them as uint32_t, dropping the upper halves (the S count of the
L/S pair) before they reached darlingserver. psynch_cvbroad also passed mugen
where the mutex address belongs. Backport of upstream darling-xnu 9903e29.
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
    """The patched file (#412: 9903e29 is upstream since xnu 31198b9c)."""
    return sources.CompatibilityChecks.patched(_Needs(), 'xnu', path)


class CvsignalArgumentTests(unittest.TestCase):
    def test_cvsignal_takes_64_bit_sequence_words(self):
        sig = 'long sys_psynch_cvsignal(void* cv, uint64_t cvlsgen, uint32_t cvugen, int thread_port, void* mutex, uint64_t mugen,'
        self.assertIn(sig, new_side(EMU + 'include/xnu_syscall/bsd/impl/psynch/psynch_cvsignal.h'))
        self.assertIn(sig, new_side(EMU + 'src/xnu_syscall/bsd/impl/psynch/psynch_cvsignal.c'))

    def test_cvbroad_passes_the_mutex(self):
        text = new_side(EMU + 'src/xnu_syscall/bsd/impl/psynch/psynch_cvbroad.c')
        self.assertIn('dserver_rpc_psynch_cvbroad(cv, cvlsgen, cvudgen, flags, mutex, mugen, tid, &retval);', text)


if __name__ == '__main__':
    unittest.main()
