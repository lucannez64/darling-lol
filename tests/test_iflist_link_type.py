"""The guest interface list (NET_RT_IFLIST) must give each link entry its BSD type.

Consumers that look for a hardware address pick the Ethernet link entry by sdl_type;
a zero type makes every interface look like none of them.
"""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_runtime_compatibility as sources  # noqa: E402

FILE = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/misc/sysctl_net.c'


class _Needs:
    def skipTest(self, reason):
        raise unittest.SkipTest(reason)


def added_lines():
    """Lines of the patched sysctl_net.c (#412: upstream xnu 31198b9c types each link entry from
    its ARPHRD; pr201-iflist-no-address keeps non-Ethernet links without an address)."""
    return [line.strip() for line in sources.CompatibilityChecks.patched(_Needs(), 'xnu', FILE).splitlines()]


class InterfaceListLinkType(unittest.TestCase):
    def setUp(self):
        self.lines = added_lines()

    def test_ethernet_gets_type_and_address(self):
        self.assertIn('dl->sdl_type = IFT_ETHER;', self.lines)
        # The address is the per-prefix one (test_hardware_identifiers.py).
        self.assertIn('if (tmp.lifr_hwaddr.sa_family == 1 // ARPHRD_ETHER', self.lines)

    def test_other_links_have_no_address(self):
        self.assertIn('dl->sdl_type = IFT_LOOP;', self.lines)
        self.assertIn('if (dl->sdl_type != IFT_ETHER)', self.lines)
        self.assertIn('dl->sdl_alen = 0;', self.lines)

    def test_interface_data_matches_link_entry(self):
        self.assertIn('ifm->ifm_data.ifi_type = dl->sdl_type;', self.lines)
        self.assertIn('ifm->ifm_data.ifi_addrlen = dl->sdl_alen;', self.lines)


if __name__ == '__main__':
    unittest.main()
