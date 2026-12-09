"""scripts/update.sh spinner status: elapsed time and the step's last log line (issue #417)."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / 'scripts/update.sh'
SH = shutil.which('dash') or shutil.which('sh')


def function(name):
    """The body of one top-level shell function of update.sh."""
    match = re.search(r'^' + name + r'\(\) \{\n.*?^\}\n', UPDATE.read_text(), re.M | re.S)
    assert match, name
    return match.group(0)


class StepStatusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.log = self.folder / 'update.log'

    def status(self, offset, columns=200, start_ago=0, log=True):
        script = '\n'.join(['now_seconds() { printf 10000; }', function('step_status'),
                            'LOG=%s' % ("'%s'" % self.log if log else "''"),
                            'start=$((10000 - %d))' % start_ago,
                            'step_status "Installing the user runtime" "$start" %d %d' % (offset, columns)])
        result = subprocess.run([SH, '-c', script], capture_output=True, text=True, timeout=10,
                                env=dict(os.environ, LC_ALL='C.UTF-8'))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_shows_elapsed_time_and_the_last_line_of_the_step(self):
        self.log.write_text('=== header | Installing the user runtime ===\n'
                            'Presentation runtime installed; launch scripts/run.sh.\n'
                            'run-parallel.sh: finished: python3 tools/build-riot-x11-runtime.py\n\n')
        text = self.status(offset=len('=== header | Installing the user runtime ===\n'), start_ago=125)
        self.assertEqual(text, 'Installing the user runtime (2m05s): '
                               'run-parallel.sh: finished: python3 tools/build-riot-x11-runtime.py')

    def test_a_step_that_logged_nothing_shows_only_the_time(self):
        self.log.write_text('=== header | previous step ===\nold step line\n')
        text = self.status(offset=self.log.stat().st_size)
        self.assertEqual(text, 'Installing the user runtime (0m00s)')

    def test_blank_output_does_not_surface_previous_step_lines(self):
        prefix = '=== header | previous step ===\nold step line\n'
        self.log.write_text(prefix + '\n   \r\n')
        text = self.status(offset=len(prefix))
        self.assertEqual(text, 'Installing the user runtime (0m00s)')

    def test_narrow_terminal_never_wraps_the_spinner_row(self):
        self.log.write_text('building metal\n')
        self.assertEqual(len(self.status(offset=0, columns=15)), 12)
        self.assertEqual(self.status(offset=0, columns=3), '')

    def test_without_a_log_shows_only_the_time(self):
        self.assertEqual(self.status(offset=0, log=False), 'Installing the user runtime (0m00s)')

    def test_fits_one_terminal_row_and_drops_control_bytes(self):
        self.log.write_text('\x1b[1mcompiling\r[ 42%] Building CXX object é' + 'x' * 300 + '\n')
        text = self.status(offset=0, columns=60)
        self.assertEqual(len(text), 57)
        self.assertTrue(text.startswith('Installing the user runtime (0m00s): [ 42%] Building'), text)
        self.assertNotIn('\x1b', text)
        self.assertTrue(text.isascii())

    def test_spinner_clears_the_rest_of_the_row(self):
        self.assertIn('\\033[K', function('spin_line'))


if __name__ == '__main__':
    unittest.main()
