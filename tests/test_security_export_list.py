"""Offline contract for regenerating and relinking Security's export list.

Security.exp-in #includes other .exp-in files. An incremental build must regenerate
Security.<arch>.exp when any of them changes, and must relink Security when the list
changes; otherwise a newly exported symbol is compiled but dropped at link time.
#412: upstream darling-security (d2c38867 gitlink) has SECURITY_EXP_IN_DEPENDS and the
per-architecture LINK_DEPENDS in OSX/CMakeLists.txt; these checks read it.
"""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CMAKE = 'OSX/CMakeLists.txt'


class SecurityExportListTests(unittest.TestCase):
    def test_export_list_depends_on_every_included_file(self):
        source = patched_text('security', CMAKE)
        source = source[source.index('set(SECURITY_EXP_IN_DEPENDS'):]
        source = source[:source.index('\n)\n')]
        for included in (
            '${CMAKE_CURRENT_SOURCE_DIR}/../Security.exp-in',
            '${CMAKE_CURRENT_SOURCE_DIR}/../CSSMOID.exp-in',
            '${CMAKE_CURRENT_SOURCE_DIR}/sec/Security/SecExports.exp-in',
            '${CMAKE_CURRENT_SOURCE_DIR}/sec/Security/SecAccessControlExports.exp-in',
            '${CMAKE_CURRENT_SOURCE_DIR}/../keychain/SecureObjectSync/SOSExports.exp-in',
            # nested: SecExports.exp-in includes the two .list files and SOSViews.exp-in,
            # which includes ViewList.list (SOSExports.exp-in includes SOSViews.exp-in too)
            '${CMAKE_CURRENT_SOURCE_DIR}/sec/Security/SecPolicy.list',
            '${CMAKE_CURRENT_SOURCE_DIR}/sec/Security/SecPolicyChecks.list',
            '${CMAKE_CURRENT_SOURCE_DIR}/../keychain/SecureObjectSync/SOSViews.exp-in',
            '${CMAKE_CURRENT_SOURCE_DIR}/../keychain/SecureObjectSync/ViewList.list',
        ):
            self.assertIn(included, source)

    def test_both_architectures_use_the_full_list(self):
        # one rule per architecture, generated in a loop over DARLING_ARCHS
        source = patched_text('security', CMAKE)
        self.assertRegex(source, r'foreach \(arch IN LISTS DARLING_ARCHS\)\s*darling_arch_triple\([^)]*\)\s*add_custom_command\(\s*'
                                 r'OUTPUT\s*\$\{CMAKE_CURRENT_BINARY_DIR\}/Security\.\$\{arch\}\.exp\s*DEPENDS\s*\$\{SECURITY_EXP_IN_DEPENDS\}')

    def test_security_relinks_when_the_export_list_changes(self):
        # add_dependencies only orders targets; without LINK_DEPENDS the regenerated
        # list never reaches the linked Security.
        self.assertIn('set_property(TARGET Security_${arch}_firstpass Security_${arch}\n'
                      '\t\tAPPEND PROPERTY LINK_DEPENDS ${CMAKE_CURRENT_BINARY_DIR}/Security.${arch}.exp',
                      patched_text('security', CMAKE))


class ManifestTests(unittest.TestCase):
    def test_security_modified_files_matches_the_patch(self):
        import json
        manifest = json.loads((ROOT / 'upstream/manifest.json').read_text())
        entry = next(c for c in manifest['components'] if c.get('patch') == 'patches/security.patch')
        text = (ROOT / 'patches/security.patch').read_text()
        files = set(re.findall(r'^diff --git \w/(\S+) ', text, re.M))
        new = set(entry.get('new_files', []))
        self.assertEqual(entry['modified_files'], len(files - new))


if __name__ == '__main__':
    unittest.main()
