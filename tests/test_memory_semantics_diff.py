"""tools/run-memory-semantics.py: the Darling-vs-macOS diff of probe reports.

Host-only: exercises the report comparison, not the probe (which needs macOS
or a Darling prefix).
"""
import contextlib
import importlib.util
import io
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('run_memory_semantics', ROOT / 'tools/run-memory-semantics.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def diff(darling, macos):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        runner.diff_reports({'cases': darling}, {'cases': macos})
    return buf.getvalue()


class MemorySemanticsDiffTests(unittest.TestCase):
    def test_identical_cases_report_no_difference(self):
        cases = [{'case': 'mlock_rw_one_page', 'rc': 0, 'errno': 0},
                 {'case': 'mach_vm_protect_text_rwx', 'kr': 2}]
        self.assertIn('0 case(s) differ', diff(cases, cases))

    def test_errno_and_kr_differences_are_listed(self):
        darling = [{'case': 'mlock_on_prot_none', 'rc': -1, 'errno': 12},
                   {'case': 'mach_vm_protect_text_rwx', 'kr': 0}]
        macos = [{'case': 'mlock_on_prot_none', 'rc': 0, 'errno': 0},
                 {'case': 'mach_vm_protect_text_rwx', 'kr': 2}]
        out = diff(darling, macos)
        self.assertIn('2 case(s) differ', out)
        self.assertIn('mlock_on_prot_none', out)
        self.assertIn('Darling rc=-1, errno=12   macOS rc=0, errno=0', out)
        self.assertIn('Darling kr=0   macOS kr=2', out)

    def test_page_info_disposition_is_not_compared(self):
        darling = [{'case': 'mach_vm_page_info_text', 'kr': 0, 'disposition': '0x1'}]
        macos = [{'case': 'mach_vm_page_info_text', 'kr': 0, 'disposition': '0x109'}]
        self.assertIn('0 case(s) differ', diff(darling, macos))

    def test_cases_missing_on_one_side_are_named(self):
        out = diff([{'case': 'only_darling', 'rc': 0}], [{'case': 'only_mac', 'rc': 0}])
        self.assertIn('only on Darling', out)
        self.assertIn('only on macOS', out)


if __name__ == '__main__':
    unittest.main()
