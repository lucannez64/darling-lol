"""A launchd subjob must inherit the parent job's stdout path.

job_new_subjob() copied j->stdinpath into nj->stdoutpath, so a subjob wrote
its output to the parent's input file, and crashed in strdup(NULL) when the
parent had a stdout path but no stdin path. darling-lol backported upstream
darling 3ec1dc01; #412: it is in the ecc27af9 pin, so this reads the file as
the darling queue leaves it.
"""
from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def new_side(path):
    return patched_text('darling', path)


class LaunchdSubjobStdioTests(unittest.TestCase):
    def test_stdout_path_is_copied_from_stdout(self):
        text = new_side('src/launchd/src/core.c')
        self.assertRegex(text, r'if \(j->stdoutpath\) \{\s*nj->stdoutpath = strdup\(j->stdoutpath\);')
        self.assertNotIn('nj->stdoutpath = strdup(j->stdinpath);', text)


if __name__ == '__main__':
    unittest.main()
