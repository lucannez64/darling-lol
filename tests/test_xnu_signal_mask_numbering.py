"""A guest signal handler must run with the mask it asked for, and see the fault address.

sig_masks holds the Darwin-numbered mask given to sigaction(), but sigexc
applied it as a Linux sigset, so the wrong signals were blocked while the
handler ran (SIGUSR2, for one, was not). On x86 the exception state also
reported the instruction address as the fault address; it now carries the
faulting access's address from siginfo, as on macOS. Backport of upstream
darling-xnu ea2abb4.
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
    """The patched file (#412: ea2abb4 is upstream since xnu 31198b9c)."""
    return sources.CompatibilityChecks.patched(_Needs(), 'xnu', path)


class SignalMaskTests(unittest.TestCase):
    def test_handler_mask_is_converted_from_darwin_numbering(self):
        text = new_side(EMU + 'src/linux_premigration/signal/sigexc.c')
        self.assertNotIn('linux_sigset_t set = sig_masks[linux_signum];', text)
        self.assertRegex(text, r'sigset_t bsd_mask = sig_masks\[linux_signum\];\s*linux_sigset_t set;\s*sigset_bsd_to_linux\(&bsd_mask, &set\);')

    def test_x86_fault_address_comes_from_siginfo(self):
        text = new_side(EMU + 'src/conversion/signal/sigaction.c')
        self.assertIn('bc.uc_mcontext->es.faultvaddr = (unsigned long)info->si_addr;', text)


if __name__ == '__main__':
    unittest.main()
