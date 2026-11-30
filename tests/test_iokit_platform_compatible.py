"""Check IOPlatformExpertDevice publishes the NUL-terminated compatible property."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class IOPlatformCompatibleChecks(unittest.TestCase):
    def test_platform_expert_device_publishes_compatible(self):
        patch = (ROOT / 'patches/iokitd.patch').read_text()
        _, _, device_section = patch.partition(
            'diff --git a/src/IOPlatformExpertDevice.mm b/src/IOPlatformExpertDevice.mm\n'
        )
        device_body = device_section.split('\ndiff --git ', 1)[0]
        self.assertIn('+		@"compatible": dataForString(@"MacBookPro16,1"),\n', device_body)

        _, _, identity_section = patch.partition(
            'diff --git a/src/PlatformIdentity.h b/src/PlatformIdentity.h\n'
        )
        identity_body = identity_section.split('\ndiff --git ', 1)[0]
        self.assertIn(
            '+    if (result[@"model"] && !result[@"compatible"]) '
            'result[@"compatible"] = result[@"model"];\n',
            identity_body,
        )


if __name__ == '__main__':
    unittest.main()
