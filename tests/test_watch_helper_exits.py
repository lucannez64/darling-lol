"""Host-only exit diagnostics with synthetic helpers and a private log."""
import importlib.util
import os
from pathlib import Path
import platform
import select
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/watch-helper-exits.py'
SPEC = importlib.util.spec_from_file_location('helper_exits', SCRIPT)
watcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(watcher)
HELPER = b'/fixture/Riot Client Helper.app/Contents/MacOS/Riot Client Helper'
NETWORK = b'--utility-sub-type=network.mojom.NetworkService'


class HelperExitTests(unittest.TestCase):
    def test_role_requires_helper_and_exact_switch(self):
        self.assertIsNone(watcher.role([b'/other', NETWORK]))
        self.assertEqual(watcher.role([HELPER, NETWORK]), 'network')
        self.assertEqual(watcher.role([HELPER, b'--type=gpu-process']), 'gpu')
        self.assertEqual(watcher.role([HELPER, b'--type=utility', NETWORK + b'Other']), 'utility')
        self.assertEqual(watcher.role([HELPER]), 'unknown')

    def test_status_requires_exit_flag_and_distinguishes_signals(self):
        for mask, status, expected in ((7, 0, None),
                                       (8, 0, 'exit=0'), (15, 7 << 8, 'exit=7'),
                                       (8, 9, 'signal=9'), (8, 11 | 128, 'signal=11')):
            with self.subTest(mask=mask, status=status):
                data = watcher.PIDFD_INFO.pack(mask, status)
                with patch.object(watcher.fcntl, 'ioctl', return_value=data):
                    self.assertEqual(watcher.outcome(42), expected)

    def test_directory_events_ignore_other_files(self):
        def event(name):
            return watcher.INOTIFY_EVENT.pack(1, 2, 0, len(name)) + name

        other = event(b'other\0\0\0')
        self.assertFalse(watcher.log_changed(other, b'log'))
        self.assertTrue(watcher.log_changed(other + event(b'log\0'), b'log'))

    @unittest.skipUnless(platform.machine() == 'x86_64' and hasattr(os, 'pidfd_open'),
                         'requires x86-64 Linux pidfds')
    def test_watch_new_log_and_reaped_helper_without_printing_arguments(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc = root / 'proc'
            proc.mkdir()
            runner = ('import runpy, pathlib, sys; '
                      'runpy.run_path(sys.argv[1])["watch"](pathlib.Path("log"), pathlib.Path("proc"))')
            with subprocess.Popen([sys.executable, '-c', runner, str(SCRIPT)], cwd=root,
                                  stdout=subprocess.PIPE, bufsize=0) as monitor:
                def read():
                    self.assertTrue(select.select([monitor.stdout], [], [], 5)[0])
                    line = monitor.stdout.readline().decode()
                    self.assertNotIn('private-value', line)
                    return line

                try:
                    self.assertIn('Watching', read())
                    args = [HELPER, '-c', 'read line; exit 7', NETWORK, '--token=private-value']
                    with subprocess.Popen(args, executable='/bin/sh', stdin=subprocess.PIPE) as child:
                        try:
                            (proc / str(child.pid)).symlink_to('/proc/%d' % child.pid)
                            (root / 'log').write_text('fixture\n')
                            self.assertIn('role=network observed', read())
                        finally:
                            child.communicate(b'done\n', timeout=5)
                    # CI kernels without PIDFD_INFO_EXIT still notify the observer.
                    line = read()
                    if 'waiting for reap' in line:
                        line = read()
                    self.assertRegex(line, r'role=network (exit=7|(?:exit )?status unavailable)')
                finally:
                    monitor.terminate()

    @unittest.skipUnless(platform.machine() == 'x86_64' and hasattr(os, 'pidfd_open'),
                         'requires x86-64 Linux pidfds')
    def test_watch_waits_for_parent_reap_before_reading_exit_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc = root / 'proc'
            proc.mkdir()
            runner = ('import runpy, pathlib, sys; '
                      'runpy.run_path(sys.argv[1])["watch"](pathlib.Path("log"), pathlib.Path("proc"))')
            with subprocess.Popen([sys.executable, '-c', runner, str(SCRIPT)], cwd=root,
                                  stdout=subprocess.PIPE, bufsize=0) as monitor:
                def read():
                    self.assertTrue(select.select([monitor.stdout], [], [], 5)[0])
                    line = monitor.stdout.readline().decode()
                    self.assertNotIn('private-value', line)
                    return line

                try:
                    self.assertIn('Watching', read())
                    args = [HELPER, '-c', 'read line; exit 7', NETWORK, '--token=private-value']
                    child = subprocess.Popen(args, executable='/bin/sh', stdin=subprocess.PIPE)
                    try:
                        (proc / str(child.pid)).symlink_to('/proc/%d' % child.pid)
                        (root / 'log').write_text('fixture\n')
                        self.assertIn('role=network observed', read())
                        # Let the child exit into a zombie without reaping it yet.
                        child.stdin.write(b'done\n')
                        child.stdin.close()
                        first = read()
                        if 'waiting for reap' in first:
                            child.wait(timeout=5)
                            self.assertRegex(read(), r'role=network (exit=7|exit status unavailable)')
                        else:
                            child.wait(timeout=5)
                            self.assertRegex(first, r'role=network (exit=7|(?:exit )?status unavailable)')
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.wait(timeout=5)
                finally:
                    monitor.terminate()


if __name__ == '__main__':
    unittest.main()
