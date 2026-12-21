"""A guest socket must answer SIOCGIFCONF.

The request used to fall through to Linux under its Darwin number and fail, and a caller
that does not expect that failure can leave its socket open: the Riot client leaked one
descriptor per call until RLIMIT_NOFILE (#226).
"""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_runtime_compatibility as sources  # noqa: E402

FILE = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/ioctl/socket.c'


class _Needs:
    def skipTest(self, reason):
        raise unittest.SkipTest(reason)


def added_lines():
    """Lines of the patched socket.c (#412: upstream xnu 31198b9c ifconf_from_linux() answers SIOCGIFCONF,
    with its macOS quirks covered by darling tests/src/ioctl_siocgifconf.c)."""
    return [line.strip() for line in sources.CompatibilityChecks.patched(_Needs(), 'xnu', FILE).splitlines()]


class SocketInterfaceList(unittest.TestCase):
    def setUp(self):
        self.lines = added_lines()

    def test_request_is_handled_with_the_linux_number(self):
        self.assertIn('case SIOCGIFCONF:', self.lines)
        self.assertIn('status = __real_ioctl(fd, LINUX_SIOCGIFCONF, &lifc);', self.lines)

    def test_each_interface_gets_a_link_record(self):
        self.assertIn('dl->sdl_family = AF_LINK;', self.lines)
        self.assertIn('dl->sdl_type = IFT_ETHER;', self.lines)
        # The address is the per-prefix one (test_hardware_identifiers.py).
        self.assertIn('ethernet = __real_ioctl(fd, LINUX_SIOCGIFHWADDR, &hw) == 0 && hw.lifr_hwaddr.sa_family == LINUX_ARPHRD_ETHER', self.lines)
        self.assertIn('&& darling_identity_mac(curr->lifr_name, name_len, (const uint8_t*) hw.lifr_hwaddr.sa_data, mac);', self.lines)

    def test_ipv4_record_is_a_darwin_sockaddr(self):
        self.assertIn('ifr->ifr_addr.sa_len = sizeof(struct sockaddr_in);', self.lines)
        self.assertIn('ifr->ifr_addr.sa_family = AF_INET;', self.lines)

    def test_only_whole_records_are_returned(self):
        self.assertIn('if ((size_t) (space - written) < record)', self.lines)
        self.assertIn('if ((size_t) (space - written) <= sizeof(struct ifreq))', self.lines)
        self.assertIn('ifc->ifc_len = written;', self.lines)


if __name__ == '__main__':
    unittest.main()
