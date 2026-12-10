"""A hardened program ignores DYLD_INSERT_LIBRARIES whatever the code signing policy (#169, carried in #412).

Upstream dyld applies the hardened-runtime DYLD_* restriction only under the "enforce" policy and then also drops the
path variables the runtime overlays need; patches/dyld.patch keeps only the insertion part, always on.
"""
import unittest
from pathlib import Path

PATCH = Path(__file__).resolve().parents[1] / 'patches' / 'dyld.patch'


def added_lines():
    return '\n'.join(line[1:] for line in PATCH.read_text().splitlines()
                     if line.startswith('+') and not line.startswith('+++'))


class HardenedInsertLibrariesTests(unittest.TestCase):
    def test_hardened_rule_matches_macos(self):
        added = added_lines()
        self.assertIn('(csFlags & CS_RUNTIME) && !(csFlags & CS_GET_TASK_ALLOW)', added)
        self.assertIn('darlingHasTrueEntitlement("com.apple.security.cs.allow-dyld-environment-variables")', added)

    def test_rule_is_decided_before_the_policy_can_return_early(self):
        text = PATCH.read_text()
        decided = text.index('sDarlingIgnoreInsertLibraries = !darlingHasTrueEntitlement')
        config = text.index('dserver_system_config_t config;', decided - 400)
        self.assertLess(decided, config)

    def test_only_insert_libraries_is_skipped(self):
        added = added_lines()
        self.assertIn('if ( sDarlingIgnoreInsertLibraries && strcmp(key, "DYLD_INSERT_LIBRARIES") == 0 )\n'
                      '\t\t\t\t\tcontinue;', added)
        self.assertNotIn('AMFI_DYLD_OUTPUT_ALLOW_PATH_VARS', added)


if __name__ == '__main__':
    unittest.main()
