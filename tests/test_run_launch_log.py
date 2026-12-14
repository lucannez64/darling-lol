"""Verify run.sh keeps a terminal launch's output without starting Darling."""
import os
from pathlib import Path
import pty
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

LAUNCHER = '#!/bin/sh\nprintf "client stdout\\n"\nprintf "client stderr\\n" >&2\nexit 7\n'


class RunLaunchLogTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='run launch log ')
        self.root = Path(self.folder.name)
        (self.root / 'scripts').mkdir()
        shutil.copy2(ROOT / 'scripts/run.sh', self.root / 'scripts/run.sh')
        (self.root / 'scripts/configure.py').write_text('')
        tools = self.root / 'build/runtime/tools'
        tools.mkdir(parents=True)
        (tools / 'run-riot-client.sh').write_text(LAUNCHER)
        self.log = self.root / 'build/lol-launch.log'
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ('DARLING_WORKSPACE', 'RCLOL_LAUNCH_LOG')}
        self.env['RCLOL_GAMEMODE'] = '0'

    def tearDown(self):
        self.folder.cleanup()

    def run_in_terminal(self, **env):
        """Run run.sh with a pty as stdout; return (exit code, terminal text)."""
        master, slave = pty.openpty()
        try:
            process = subprocess.Popen(['sh', str(self.root / 'scripts/run.sh')],
                                       stdin=subprocess.DEVNULL, stdout=slave, stderr=slave,
                                       env={**self.env, **env})
        finally:
            os.close(slave)
        chunks = []
        try:
            # EOF (EIO on Linux) arrives once run.sh and its background tee closed the pty.
            while True:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    break
                if not data:
                    break
                chunks.append(data)
        finally:
            os.close(master)
        return process.wait(timeout=30), b''.join(chunks).decode().replace('\r\n', '\n')

    def test_terminal_launch_is_logged_privately(self):
        self.log.write_text('previous launch\n')
        status, terminal = self.run_in_terminal()
        self.assertEqual(status, 7)
        # The terminal still shows the output, and the log holds the same lines.
        self.assertIn('client stdout\n', terminal)
        self.assertIn('client stderr\n', terminal)
        self.assertEqual(sorted(self.log.read_text().splitlines()),
                         ['client stderr', 'client stdout'])
        self.assertEqual(stat.S_IMODE(self.log.stat().st_mode), 0o600)
        self.assertEqual(list(self.log.parent.glob('.launch.*')), [])

    def test_previous_link_is_replaced(self):
        target = self.root / 'other'
        target.write_text('untouched')
        self.log.symlink_to(target)
        self.assertEqual(self.run_in_terminal()[0], 7)
        self.assertEqual(target.read_text(), 'untouched')
        self.assertFalse(self.log.is_symlink())
        self.assertIn('client stderr', self.log.read_text())

    def test_redirected_stderr_is_preserved(self):
        master, slave = pty.openpty()
        try:
            result = subprocess.run(['sh', str(self.root / 'scripts/run.sh')],
                                    stdout=slave, stderr=subprocess.PIPE, text=True,
                                    env=self.env, timeout=30)
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(result.stderr, 'client stderr\n')
        self.assertFalse(self.log.exists())

    def test_opt_out_writes_nothing(self):
        status, terminal = self.run_in_terminal(RCLOL_LAUNCH_LOG='0')
        self.assertEqual(status, 7)
        self.assertIn('client stdout', terminal)
        self.assertFalse(self.log.exists())

    def test_redirected_launch_is_not_logged_twice(self):
        # desktop-run.sh and other callers redirect stdout to their own log.
        result = subprocess.run(['sh', str(self.root / 'scripts/run.sh')],
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, 'client stdout\n')
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
