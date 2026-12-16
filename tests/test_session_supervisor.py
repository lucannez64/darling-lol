"""Session supervisor: attribution, idle decisions and scoped cleanup."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import subprocess
import shutil

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'session_supervisor', ROOT / 'tools/session-supervisor.py')
supervisor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(supervisor)


def fake_process(root, pid, ppid=1, state='S', comm='mldr', environ=b'', ns=None,
                 uid=None, start_ticks=100):
    proc = root / str(pid)
    (proc / 'ns').mkdir(parents=True)
    fields = [state, str(ppid)] + ['0'] * 17 + [str(start_ticks)]
    (proc / 'stat').write_text('%d (%s) %s\n' % (pid, comm, ' '.join(fields)))
    (proc / 'comm').write_text(comm + '\n')
    (proc / 'cmdline').write_bytes(comm.encode() + b'\0')
    if environ is not None:
        (proc / 'environ').write_bytes(environ)
    if ns is not None:
        os.symlink(ns, proc / 'ns/pid')
    return proc


class AttributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.socket = self.prefix / '.darlingserver.sock'
        self.ns = 'pid:[4026532000]'

    def process(self, pid, **kwargs):
        return fake_process(self.root, pid, ns=kwargs.pop('ns', self.ns), **kwargs)

    def test_socket_names_the_owner_prefix(self):
        proc = self.process(10, comm='RiotClientServices',
                            environ=b'__mldr_sockpath=%s\0' % os.fsencode(self.socket))
        self.assertEqual(supervisor.socket_prefix(proc), self.prefix.resolve())
        self.assertEqual(supervisor.prefix_namespace(self.prefix, self.root), self.ns)

    def test_another_prefix_is_not_owned(self):
        proc = self.process(10, comm='RiotClientServices',
                            environ=b'__mldr_sockpath=/elsewhere/.darlingserver.sock\0')
        self.assertFalse(supervisor.owned_by_prefix(proc, self.prefix.resolve()))

    def test_own_namespace_is_refused(self):
        proc = self.process(10)
        self.assertEqual(
            supervisor.namespace_members(self.ns, self.root, own_namespace=self.ns), [])
        self.assertEqual(
            [pid for pid, _proc in supervisor.namespace_members(self.ns, self.root,
                                                                'pid:[1]')], [10])

    def test_unreadable_environ_is_not_owned(self):
        proc = self.process(10, environ=None)
        self.assertFalse(supervisor.owned_by_prefix(proc, self.prefix.resolve()))

    def test_game_is_matched_through_the_prefix_socket(self):
        proc = self.process(10, comm='LeagueofLegends',
                            environ=b'__mldr_sockpath=%s\0' % os.fsencode(self.socket))
        (proc / 'cmdline').write_bytes(b'/Applications/LeagueofLegends\0')
        self.assertTrue(supervisor.game_running(self.prefix, self.root))
        other = self.root / 'other'
        other.mkdir()
        self.assertFalse(supervisor.game_running(other, self.root))


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.ns = 'pid:[4026532000]'
        self.own = 'pid:[4026531000]'
        self.output = io.StringIO()

    def process(self, pid, ppid=1):
        return fake_process(self.root, pid, ppid=ppid, ns=self.ns)

    def test_cleanup_shuts_down_then_terminates_namespace_members(self):
        self.process(10)
        self.process(11, ppid=10)
        calls = []
        killed = []

        def run(command, **_kwargs):
            calls.append(command)

        def kill(pid, signum):
            killed.append((pid, signum))
            if signum == supervisor.signal.SIGTERM:
                import shutil
                shutil.rmtree(self.root / str(pid))

        remaining = supervisor.cleanup(
            self.prefix, '/usr/bin/darling', self.ns, proc_root=self.root,
            run=run, kill=kill, sleep=lambda _seconds: None, out=self.output,
            own_namespace=self.own, term_grace=0, kill_grace=0)
        self.assertEqual(remaining, [])
        self.assertEqual(calls, [['/usr/bin/darling', 'shutdown']])
        # Deepest process first: the child (11) before its parent (10).
        self.assertEqual(killed, [(11, supervisor.signal.SIGTERM),
                                  (10, supervisor.signal.SIGTERM)])
        self.assertIn('guest session stopped', self.output.getvalue())

    def test_pid_reused_during_shutdown_is_never_signalled(self):
        proc = self.process(10)
        def shutdown(*_args, **_kwargs):
            shutil.rmtree(proc)
            fake_process(self.root, 10, ns=self.own, comm='host-editor')
        killed = []
        remaining = supervisor.cleanup(
            self.prefix, 'darling', self.ns, proc_root=self.root,
            run=shutdown, kill=lambda *args: killed.append(args),
            sleep=lambda _: None, out=self.output, own_namespace=self.own,
            term_grace=0, kill_grace=0)
        self.assertEqual(killed, [])
        self.assertEqual(remaining, [])

    def test_pid_reused_after_term_is_not_killed(self):
        proc = self.process(10)
        killed = []
        def kill(pid, signum):
            killed.append(signum)
            fields = (proc / 'stat').read_text().split()
            fields[-1] = '200'
            (proc / 'stat').write_text(' '.join(fields))
        remaining = supervisor.stop_processes(
            [(10, proc)], kill=kill, proc_root=self.root,
            term_grace=0, kill_grace=0)
        self.assertEqual(killed, [signal.SIGTERM])
        self.assertEqual(remaining, [])

    def test_pidfd_is_checked_after_open_and_closed_on_identity_change(self):
        proc = self.process(10)
        identity = supervisor.process_identity(proc)
        def opened(_pid):
            (proc / 'ns/pid').unlink()
            os.symlink(self.own, proc / 'ns/pid')
            return 123
        with mock.patch.object(supervisor.os, 'pidfd_open', side_effect=opened), \
             mock.patch.object(supervisor.signal, 'pidfd_send_signal') as send, \
             mock.patch.object(supervisor.os, 'close') as close:
            supervisor.signal_process(10, proc, identity, signal.SIGTERM)
        send.assert_not_called()
        close.assert_called_once_with(123)

    def test_unavailable_pidfd_never_falls_back_to_numeric_pid(self):
        proc = self.process(10)
        with mock.patch.object(supervisor.os, 'pidfd_open', side_effect=OSError), \
             mock.patch.object(supervisor.signal, 'pidfd_send_signal') as send:
            supervisor.signal_process(10, proc, supervisor.process_identity(proc), signal.SIGTERM)
        send.assert_not_called()

    def test_real_pidfd_stops_only_the_selected_child(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(child.wait)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        proc = Path('/proc') / str(child.pid)
        supervisor.signal_process(child.pid, proc, supervisor.process_identity(proc), signal.SIGTERM)
        self.assertEqual(child.wait(timeout=5), -signal.SIGTERM)

    def test_cleanup_does_nothing_without_attribution(self):
        output = io.StringIO()
        remaining = supervisor.cleanup(
            self.prefix, '/usr/bin/darling', None, proc_root=self.root,
            run=lambda *_a, **_k: self.fail('must not run darling shutdown'),
            kill=lambda *_a: self.fail('must not kill'), sleep=lambda _s: None,
            out=output, own_namespace=self.own, term_grace=0, kill_grace=0)
        self.assertEqual(remaining, [])
        self.assertIn('gone', output.getvalue())

    def test_live_survivor_is_reported(self):
        self.process(10)
        output = io.StringIO()
        remaining = supervisor.cleanup(
            self.prefix, None, self.ns, proc_root=self.root,
            run=lambda *_a, **_k: None, kill=lambda *_a: None,
            sleep=lambda _s: None, out=output, own_namespace=self.own, term_grace=0, kill_grace=0)
        self.assertEqual([pid for pid, _proc in remaining], [10])
        self.assertIn('still present: 10', output.getvalue())


class RuntimeMarkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.proc = self.root / 'proc'
        self.proc.mkdir()
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()

    def server(self, pid=10, argv=None, state='S'):
        proc = fake_process(self.proc, pid, state=state, comm='darlingserver')
        (proc / 'cmdline').write_bytes(
            b'\0'.join(os.fsencode(part) for part in
                       (argv or ['/usr/libexec/darlingserver', str(self.prefix)])) + b'\0')
        (self.prefix / '.init.pid').write_text('%d\n' % pid)
        return proc

    def test_live_server_of_this_prefix_is_recognised(self):
        self.server()
        self.assertTrue(supervisor.runtime_alive(self.prefix, self.proc))

    def test_missing_marker_is_not_a_runtime(self):
        self.assertFalse(supervisor.runtime_alive(self.prefix, self.proc))

    def test_reused_pid_is_not_a_runtime(self):
        self.server()
        proc = self.proc / '10'
        (proc / 'cmdline').write_bytes(b'/usr/bin/other\0\0')
        self.assertFalse(supervisor.runtime_alive(self.prefix, self.proc))

    def test_other_prefix_is_not_ours(self):
        self.server(argv=['/usr/libexec/darlingserver', '/elsewhere/.darling'])
        self.assertFalse(supervisor.runtime_alive(self.prefix, self.proc))

    def test_zombie_server_is_not_a_runtime(self):
        self.server(state='Z')
        self.assertFalse(supervisor.runtime_alive(self.prefix, self.proc))


class ContainerTests(unittest.TestCase):
    """Toolbox container detection and the host-side stop."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.marker = self.root / '.toolboxenv'
        self.containerenv = self.root / '.containerenv'
        self.marker.touch()
        self.handlers = {signum: signal.getsignal(signum)
                         for signum in supervisor.TERMINATION_SIGNALS}
        self.addCleanup(self.restore_handlers)

    def restore_handlers(self):
        for signum, handler in self.handlers.items():
            signal.signal(signum, handler)

    def metadata(self, environ=None):
        return supervisor.container_metadata(self.marker, self.containerenv, environ=environ)

    def test_toolbox_container_is_identified(self):
        self.containerenv.write_text(
            'engine="podman-5.8.9"\n'
            'name="darling-lol"\n'
            'id="612a426929ab8d77263f96facc9c778c667e06583edc5f8a9026e6f5f81e9356"\n')
        self.assertEqual(self.metadata(environ={}), (
            'darling-lol',
            '612a426929ab8d77263f96facc9c778c667e06583edc5f8a9026e6f5f81e9356'))

    def test_distrobox_container_is_identified_via_container_id(self):
        self.containerenv.write_text(
            'engine="podman-5.8.9"\n'
            'name="darling-lol"\n'
            'id="612a426929ab8d77263f96facc9c778c667e06583edc5f8a9026e6f5f81e9356"\n')
        self.marker.unlink()
        self.assertEqual(self.metadata(environ={'CONTAINER_ID': 'darling-lol'}), (
            'darling-lol',
            '612a426929ab8d77263f96facc9c778c667e06583edc5f8a9026e6f5f81e9356'))

    def test_missing_toolbox_marker_is_ignored(self):
        self.containerenv.write_text('name="outer"\nid="abc123"\n')
        self.marker.unlink()
        self.assertIsNone(self.metadata(environ={}))

    def test_missing_metadata_is_ignored(self):
        self.assertIsNone(self.metadata())

    def test_non_hexadecimal_id_is_refused(self):
        self.containerenv.write_text('name="darling-lol"\nid="abc; reboot"\n')
        self.assertIsNone(self.metadata())

    def test_missing_name_falls_back_to_the_id(self):
        self.containerenv.write_text('id="abc123"\n')
        self.assertEqual(self.metadata(), ('abc123', 'abc123'))

    def test_shell_parent_names_an_interactive_session(self):
        fake_process(self.root, 10, comm='bash')
        fake_process(self.root, 20, ppid=10)
        self.assertTrue(supervisor.started_by_shell(self.root, 20))

    def test_login_shell_hyphen_is_not_part_of_the_name(self):
        proc = fake_process(self.root, 10, comm='bash')
        (proc / 'cmdline').write_bytes(b'-bash\0')
        fake_process(self.root, 20, ppid=10)
        self.assertTrue(supervisor.started_by_shell(self.root, 20))

    def test_conmon_parent_names_the_exec_session(self):
        fake_process(self.root, 10, comm='conmon')
        fake_process(self.root, 20, ppid=10)
        self.assertFalse(supervisor.started_by_shell(self.root, 20))

    def test_unreadable_parent_is_not_an_interactive_session(self):
        self.assertFalse(supervisor.started_by_shell(self.root, 99))

    def stop(self, result=None, error=None):
        calls = []
        def run(command, **kwargs):
            calls.append(command)
            if error is not None:
                raise error
            return result(command)
        out = io.StringIO()
        stopped = supervisor.stop_container(('darling-lol', 'abc123'), run=run, out=out)
        return stopped, calls, out.getvalue()

    def test_stop_targets_the_host_user_scope(self):
        stopped, calls, output = self.stop(lambda command: subprocess.CompletedProcess(command, 0))
        self.assertTrue(stopped)
        self.assertEqual(calls, [['systemctl', '--user', '--no-block', 'stop',
                                  'libpod-abc123.scope']])
        self.assertIn('stopping Toolbox container darling-lol', output)

    def test_signaled_systemctl_does_not_count_as_queued(self):
        stopped, _calls, output = self.stop(
            lambda command: subprocess.CompletedProcess(command, -signal.SIGKILL))
        self.assertFalse(stopped)
        self.assertIn('could not stop', output)

    def test_failed_stop_reports_the_manual_command(self):
        stopped, _calls, output = self.stop(
            lambda command: subprocess.CompletedProcess(command, 1))
        self.assertFalse(stopped)
        self.assertIn("podman stop darling-lol", output)

    def test_unavailable_systemctl_reports_the_manual_command(self):
        stopped, _calls, output = self.stop(error=OSError('missing'))
        self.assertFalse(stopped)
        self.assertIn("podman stop darling-lol", output)

    def test_queued_stop_cannot_kill_the_supervisor_early(self):
        def run(command, **_kwargs):
            # The queued scope stop also signals the supervisor.
            os.kill(os.getpid(), signal.SIGTERM)
            return subprocess.CompletedProcess(command, 0)

        stopped = supervisor.stop_container(('darling-lol', 'abc123'),
                                            run=run, out=io.StringIO())
        self.assertTrue(stopped)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)

    def test_failed_stop_restores_the_signal_handlers(self):
        self.stop(lambda command: subprocess.CompletedProcess(command, 1))
        self.assertEqual(signal.getsignal(signal.SIGTERM),
                         self.handlers[signal.SIGTERM])


class ToolboxSessionTests(unittest.TestCase):
    """A Toolbox container is stopped only for the last session that uses it."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()
        self.container = ('darling-lol', 'abc123')
        (self.proc / 'self').mkdir()
        (self.proc / 'self/cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        self.toolbox_init()
        self.handlers = {signum: signal.getsignal(signum)
                         for signum in supervisor.TERMINATION_SIGNALS}
        self.addCleanup(self.restore_handlers)

    def restore_handlers(self):
        for signum, handler in self.handlers.items():
            signal.signal(signum, handler)

    def toolbox_init(self, start_ticks=100):
        init = fake_process(self.proc, 12345, comm='toolbox', start_ticks=start_ticks)
        (init / 'cmdline').write_bytes(b'/usr/bin/toolbox\0init-container\0')
        (init / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        return init

    def launcher_helper(self, pid, name, directory=None):
        directory = supervisor.LAUNCHER_DIR if directory is None else directory
        helper = fake_process(self.proc, pid, comm='python3')
        (helper / 'cmdline').write_bytes(
            b'python3\0' + os.fsencode(directory / name) + b'\0')
        (helper / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        return helper

    def run_supervisor(self, container=None, runtime_at_start=None, remaining=None,
                       stoppable=True):
        remaining = [] if remaining is None else remaining
        with mock.patch.object(supervisor, 'cleanup', return_value=remaining), \
             mock.patch.object(supervisor, 'stop_container') as stop:
            code = supervisor.run_supervised(
                ['true'], self.prefix, None, proc_root=self.proc, poll=0,
                run=lambda *_a, **_k: None, kill=lambda *_a: None,
                sleep=lambda _s: None, out=io.StringIO(),
                runtime_at_start=runtime_at_start, container=container,
                stoppable=stoppable, session_base=self.root)
        return code, stop

    def other_session(self, container_id='abc123'):
        session = supervisor.ContainerSessions(container_id, base=self.root, proc_root=self.proc)
        self.assertTrue(session.register())
        self.addCleanup(session.release)
        return session

    def test_owned_session_stops_the_container(self):
        code, stop = self.run_supervisor(container=self.container)
        self.assertEqual(code, 0)
        self.assertEqual(stop.call_args.args[0], self.container)

    def test_attached_session_leaves_the_container_running(self):
        code, stop = self.run_supervisor(container=self.container,
                                         runtime_at_start='running')
        self.assertEqual(code, 0)
        stop.assert_not_called()

    def test_failed_cleanup_still_stops_the_container(self):
        code, stop = self.run_supervisor(container=self.container, remaining=[1234])
        self.assertEqual(code, 1)
        stop.assert_called_once()

    def test_native_session_stops_nothing(self):
        _code, stop = self.run_supervisor()
        stop.assert_not_called()

    def test_shared_container_survives_while_another_session_is_active(self):
        self.other_session()
        code, stop = self.run_supervisor(container=self.container)
        self.assertEqual(code, 0)
        stop.assert_not_called()

    def test_last_session_stops_the_shared_container(self):
        other = self.other_session()
        other.release()
        code, stop = self.run_supervisor(container=self.container)
        self.assertEqual(code, 0)
        stop.assert_called_once()

    def test_last_attached_session_inherits_shutdown_request(self):
        attached = self.other_session()
        _code, stop = self.run_supervisor(container=self.container,
                                          runtime_at_start='stopped')
        stop.assert_not_called()
        with mock.patch.object(supervisor, 'stop_container', return_value=True) as stop:
            self.assertTrue(attached.finish(
                self.container, request_stop=False, stoppable=True,
                out=io.StringIO()))
        stop.assert_called_once()

    def test_simultaneous_finishers_queue_one_stop(self):
        sessions = [self.other_session() for _ in range(2)]
        barrier = threading.Barrier(2, timeout=5)

        def finish(session):
            barrier.wait()
            return session.finish(self.container, request_stop=True, stoppable=True,
                                  out=io.StringIO())

        with mock.patch.object(supervisor, 'stop_container', return_value=True) as stop:
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual(pool.map(finish, sessions), [True, False])
        stop.assert_called_once()

    def test_new_session_cannot_start_after_shutdown_is_queued(self):
        self.run_supervisor(container=self.container)
        code, stop = self.run_supervisor(container=self.container)
        self.assertEqual(code, 1)
        stop.assert_not_called()

    def test_failed_scope_stop_allows_a_new_session(self):
        session = self.other_session()
        with mock.patch.object(supervisor, 'stop_container', return_value=False):
            self.assertFalse(session.finish(self.container, request_stop=True,
                                            stoppable=True, out=io.StringIO()))
        self.other_session()

    def test_stopped_container_can_register_again_after_restart(self):
        self.run_supervisor(container=self.container)
        marker = supervisor.session_registry('abc123', self.root) / supervisor.STOP_QUEUED
        self.assertEqual(marker.read_text(), '12345:100')
        shutil.rmtree(self.proc / '12345')
        self.toolbox_init(start_ticks=200)
        self.other_session()
        self.assertFalse(marker.exists())

    def test_legacy_mount_namespace_marker_is_discarded(self):
        self.run_supervisor(container=self.container)
        marker = supervisor.session_registry('abc123', self.root) / supervisor.STOP_QUEUED
        marker.write_text('mnt:[4026533541]')
        self.other_session()
        self.assertFalse(marker.exists())

    def test_unknown_toolbox_instance_is_left_running(self):
        shutil.rmtree(self.proc / '12345')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_scope_with_interactive_shell_is_left_running(self):
        shell = fake_process(self.proc, 12346, comm='bash')
        (shell / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope/exec\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_scope_ignores_toolbox_init_and_other_containers(self):
        other = fake_process(self.proc, 12346, comm='bash')
        (other / 'cgroup').write_text('0::/user.slice/libpod-other.scope\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_called_once()

    def test_distrobox_init_and_keepalive_sleep_are_idle(self):
        shutil.rmtree(self.proc / '12345')
        init = fake_process(self.proc, 22345, comm='entrypoint', start_ticks=150)
        (init / 'cmdline').write_bytes(b'/bin/sh\0/usr/bin/entrypoint\0--name\0darling-lol\0')
        (init / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        sleeper = fake_process(self.proc, 22346, comm='sleep', ppid=22345)
        (sleeper / 'cmdline').write_bytes(b'sleep\x0015\x00')
        (sleeper / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_called_once()

    def test_distrobox_interactive_shell_leaves_container_running(self):
        shutil.rmtree(self.proc / '12345')
        init = fake_process(self.proc, 22345, comm='entrypoint', start_ticks=150)
        (init / 'cmdline').write_bytes(b'/bin/sh\0/usr/bin/entrypoint\0--name\0darling-lol\0')
        (init / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        shell = fake_process(self.proc, 22346, comm='bash', ppid=1)
        (shell / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope/exec\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_toolbox_worker_named_entrypoint_keeps_container_running(self):
        worker = fake_process(self.proc, 12346, comm='entrypoint', ppid=1)
        (worker / 'cmdline').write_bytes(b'/opt/worker/entrypoint\0--serve\0')
        (worker / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_distrobox_child_or_exec_entrypoint_keeps_container_running(self):
        shutil.rmtree(self.proc / '12345')
        init = fake_process(self.proc, 22345, comm='entrypoint', start_ticks=150)
        (init / 'cmdline').write_bytes(b'/bin/sh\0/usr/bin/entrypoint\0--name\0darling-lol\0')
        (init / 'cgroup').write_text('0::/user.slice/libpod-abc123.scope\n')
        for pid, ppid, cmd, cgroup in (
            (22346, 22345, b'/opt/worker/entrypoint\0', '0::/user.slice/libpod-abc123.scope\n'),
            (22347, 22345, b'/usr/bin/entrypoint\0--child\0', '0::/user.slice/libpod-abc123.scope\n'),
            (22348, 1, b'/usr/bin/entrypoint\0--exec\0', '0::/user.slice/libpod-abc123.scope/exec\n'),
        ):
            proc = fake_process(self.proc, pid, comm='entrypoint', ppid=ppid)
            (proc / 'cmdline').write_bytes(cmd)
            (proc / 'cgroup').write_text(cgroup)
            _code, stop = self.run_supervisor(container=self.container)
            stop.assert_not_called()
            shutil.rmtree(proc)

    def test_distrobox_private_cgroup_namespace_stops_idle_container(self):
        shutil.rmtree(self.proc / '12345')
        (self.proc / 'self/cgroup').write_text('0::/\n')
        init = fake_process(self.proc, 22345, comm='entrypoint', start_ticks=150)
        (init / 'cmdline').write_bytes(b'/bin/sh\0/usr/bin/entrypoint\0--name\0darling-lol\0')
        (init / 'cgroup').write_text('0::/\n')
        sleeper = fake_process(self.proc, 22346, comm='sleep', ppid=22345)
        (sleeper / 'cmdline').write_bytes(b'sleep\x0015\x00')
        (sleeper / 'cgroup').write_text('0::/\n')
        outside = fake_process(self.proc, 22347, comm='bash', ppid=1)
        (outside / 'cgroup').write_text('0::/../../user.slice/session-1.scope\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_called_once()

    def test_distrobox_private_cgroup_namespace_keeps_busy_container_running(self):
        shutil.rmtree(self.proc / '12345')
        (self.proc / 'self/cgroup').write_text('0::/\n')
        init = fake_process(self.proc, 22345, comm='entrypoint', start_ticks=150)
        (init / 'cmdline').write_bytes(b'/bin/sh\0/usr/bin/entrypoint\0--name\0darling-lol\0')
        (init / 'cgroup').write_text('0::/\n')
        shell = fake_process(self.proc, 22346, comm='bash', ppid=1)
        (shell / 'cgroup').write_text('0::/exec\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_launcher_helpers_do_not_block_the_stop(self):
        for pid, name in enumerate(('close-league-client-in-game.py',
                                    'discord-ipc-relay.py',
                                    'hide-league-client-in-game.py',
                                    'hide-league-splash-window.py'), start=12400):
            self.launcher_helper(pid, name)
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_called_once()

    def test_helper_named_script_from_another_directory_is_other_work(self):
        self.launcher_helper(12400, 'hide-league-client-in-game.py',
                             directory=Path('/opt/darling-lol'))
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_unknown_python_script_is_still_other_work(self):
        self.launcher_helper(12400, 'some-other-tool.py')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_last_session_stops_with_a_launcher_helper(self):
        self.launcher_helper(12400, 'hide-league-client-in-game.py')
        attached = self.other_session()
        _code, stop = self.run_supervisor(container=self.container,
                                          runtime_at_start='stopped')
        stop.assert_not_called()
        with mock.patch.object(supervisor, 'stop_container', return_value=True) as stop:
            self.assertTrue(attached.finish(
                self.container, request_stop=False, stoppable=True,
                out=io.StringIO()))
        stop.assert_called_once()

    def test_unknown_scope_is_left_running(self):
        (self.proc / 'self/cgroup').write_text('0::/user.slice\n')
        _code, stop = self.run_supervisor(container=self.container)
        stop.assert_not_called()

    def test_last_attached_opt_out_clears_deferred_shutdown(self):
        attached = self.other_session()
        self.run_supervisor(container=self.container, runtime_at_start='stopped')
        with mock.patch.object(supervisor, 'stop_container') as stop:
            self.assertFalse(attached.finish(
                self.container, request_stop=False, stoppable=False,
                out=io.StringIO()))
        stop.assert_not_called()
        pending = supervisor.session_registry('abc123', self.root) / supervisor.STOP_REQUESTED
        self.assertFalse(pending.exists())

    def test_opt_out_session_never_stops_the_container(self):
        code, stop = self.run_supervisor(container=self.container, stoppable=False)
        self.assertEqual(code, 0)
        stop.assert_not_called()

    def test_stale_registration_does_not_block_the_stop(self):
        directory = supervisor.session_registry('abc123', self.root)
        directory.mkdir(parents=True)
        (directory / 'session-stale').write_text('')
        code, stop = self.run_supervisor(container=self.container)
        self.assertEqual(code, 0)
        stop.assert_called_once()

    def test_finished_session_unregisters(self):
        self.run_supervisor(container=self.container)
        directory = supervisor.session_registry('abc123', self.root)
        leftovers = [entry.name for entry in directory.iterdir()
                     if entry.name.startswith(supervisor.SESSION_PREFIX)]
        self.assertEqual(leftovers, [])

    def test_other_container_does_not_block_the_stop(self):
        self.other_session('different-container')
        code, stop = self.run_supervisor(container=self.container)
        self.assertEqual(code, 0)
        stop.assert_called_once()

    def test_queued_stop_keeps_the_child_status(self):
        def run(command, **_kwargs):
            if command[:1] == ['systemctl']:
                # The queued scope stop also signals the supervisor.
                os.kill(os.getpid(), signal.SIGTERM)
            return subprocess.CompletedProcess(command, 0)

        with mock.patch.object(supervisor, 'cleanup', return_value=[]):
            code = supervisor.run_supervised(
                ['sh', '-c', 'exit 3'], self.prefix, None, proc_root=self.proc,
                poll=0, run=run, kill=lambda *_a: None, sleep=lambda _s: None,
                out=io.StringIO(), container=self.container,
                session_base=self.root)
        self.assertEqual(code, 3)


class SupervisorModeTests(unittest.TestCase):
    """run_supervised must not end a runtime that another session started."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()

    def run_supervisor(self):
        output = io.StringIO()
        code = supervisor.run_supervised(
            ['true'], self.prefix, None, proc_root=self.proc, poll=0,
            run=lambda *_a, **_k: None, kill=lambda *_a: None,
            sleep=lambda _s: None, out=output)
        self.assertEqual(code, 0)
        return output.getvalue()

    def test_own_session_is_cleaned_up(self):
        self.assertIn('gone', self.run_supervisor())

    def test_attached_session_is_left_running(self):
        proc = fake_process(self.proc, 10, comm='darlingserver')
        (proc / 'cmdline').write_bytes(
            b'/usr/libexec/darlingserver\0' + os.fsencode(self.prefix) + b'\0')
        (self.prefix / '.init.pid').write_text('10\n')
        output = self.run_supervisor()
        self.assertIn('another session owns this runtime', output)
        self.assertNotIn('guest session stopped', output)

    def test_runtime_started_by_startup_helper_is_owned(self):
        proc = fake_process(self.proc, 10, comm='darlingserver')
        (proc / 'cmdline').write_bytes(b'darlingserver\0' + os.fsencode(self.prefix) + b'\0')
        (self.prefix / '.init.pid').write_text('10')
        with mock.patch.object(supervisor, 'cleanup', return_value=[]) as cleanup:
            code = supervisor.run_supervised(
                ['true'], self.prefix, None, proc_root=self.proc, poll=0,
                sleep=lambda _: None, runtime_at_start='stopped')
        self.assertEqual(code, 0)
        cleanup.assert_called_once()

    def test_runtime_existing_before_helpers_is_left_running(self):
        with mock.patch.object(supervisor, 'cleanup') as cleanup:
            supervisor.run_supervised(
                ['true'], self.prefix, None, proc_root=self.proc, poll=0,
                sleep=lambda _: None, out=io.StringIO(), runtime_at_start='running')
        cleanup.assert_not_called()


class RuntimeCrashTests(unittest.TestCase):
    """A mid-session darlingserver crash must stop the launcher instead of hanging."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()
        self.ns = 'pid:[4026532000]'
        self.own_ns = 'pid:[4026531000]'
        self.environ = b'__mldr_sockpath=%s\0' % os.fsencode(self.prefix / '.darlingserver.sock')

    def start_server(self, pid=10):
        proc = fake_process(self.proc, pid, comm='darlingserver')
        (proc / 'cmdline').write_bytes(
            b'/usr/local/bin/darlingserver\0' + os.fsencode(self.prefix) + b'\0')
        (self.prefix / '.init.pid').write_text(f'{pid}\n')
        return proc

    def guest_proc(self, pid, cmdline):
        proc = fake_process(self.proc, pid, comm='mldr', ns=self.ns, environ=self.environ)
        (proc / 'cmdline').write_bytes(cmdline)
        return proc

    def test_dead_darlingserver_stops_stuck_loader_and_cleans_up_without_shutdown(self):
        server = None
        iokitd = self.guest_proc(50, b'/usr/sbin/iokitd\0')
        polls = [0]
        output = io.StringIO()
        run_calls = []
        signals = []

        def sleep(_seconds):
            nonlocal server
            polls[0] += 1
            if polls[0] == 1:
                server = self.start_server(10)
            elif polls[0] == 2 and server is not None:
                shutil.rmtree(server)
                server = None
            time.sleep(0.01)

        def kill(pid, signum):
            signals.append((pid, signum))
            if pid == 50 and iokitd.exists():
                shutil.rmtree(iokitd)

        started = time.monotonic()
        code = supervisor.run_supervised(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            self.prefix, '/usr/local/bin/darling', proc_root=self.proc, poll=0,
            run=lambda *a, **k: run_calls.append(a[0]), kill=kill, sleep=sleep,
            out=output, own_namespace=self.own_ns, league_exit=False,
            league_load=False)
        elapsed = time.monotonic() - started
        self.assertNotEqual(code, 0)
        self.assertLess(elapsed, 5)
        self.assertIn('darlingserver exited unexpectedly; stopping the session', output.getvalue())
        self.assertEqual(run_calls, [], 'cleanup must skip darling shutdown when server is already dead')
        self.assertIn((50, signal.SIGTERM), signals)

    def test_startup_before_darlingserver_appears_does_not_abort_early(self):
        output = io.StringIO()
        code = supervisor.run_supervised(
            [sys.executable, '-c', 'import time; time.sleep(0.05)'],
            self.prefix, None, proc_root=self.proc, poll=0,
            run=lambda *_a, **_k: None, kill=lambda *_a: None,
            sleep=lambda _s: time.sleep(0.01), out=output,
            own_namespace=self.own_ns, league_exit=False, league_load=False)
        self.assertEqual(code, 0)
        self.assertNotIn('darlingserver exited unexpectedly', output.getvalue())

    def test_dead_darlingserver_during_restarted_client_follow_returns_nonzero(self):
        server = self.start_server(10)
        restarted = self.guest_proc(
            93,
            b'/Applications/Riot Client.app/Contents/MacOS/RiotClientServices\0'
            b'--restart-timestamp=514570138\0')
        output = io.StringIO()

        def sleep(_seconds):
            if 'restarted itself' not in output.getvalue():
                time.sleep(0.01)
                return
            if server.exists():
                shutil.rmtree(server)

        with mock.patch.object(supervisor, 'cleanup', return_value=[]) as cleanup:
            code = supervisor.run_supervised(
                ['true'], self.prefix, '/usr/local/bin/darling', proc_root=self.proc,
                poll=0, run=lambda *_a, **_k: None, kill=lambda *_a: None,
                sleep=sleep, out=output, own_namespace=self.own_ns,
                runtime_at_start='stopped', league_exit=False, league_load=False)
        self.assertEqual(code, 1)
        self.assertIn('Riot Client restarted itself', output.getvalue())
        self.assertIn('darlingserver exited unexpectedly', output.getvalue())
        cleanup.assert_called_once()
        self.assertIsNone(cleanup.call_args.args[1])
        self.assertIn('darlingserver exited unexpectedly', cleanup.call_args.kwargs['note'])
        self.assertTrue(restarted.exists())

    def test_attached_session_stops_own_loader_without_cleaning_owned_runtime(self):
        server = self.start_server(10)
        polls = [0]
        output = io.StringIO()

        def sleep(_seconds):
            polls[0] += 1
            if polls[0] == 1 and server.exists():
                shutil.rmtree(server)
            time.sleep(0.01)

        started = time.monotonic()
        with mock.patch.object(supervisor, 'cleanup') as cleanup:
            code = supervisor.run_supervised(
                [sys.executable, '-c', 'import time; time.sleep(30)'],
                self.prefix, '/usr/local/bin/darling', proc_root=self.proc,
                poll=0, run=lambda *_a, **_k: None, kill=lambda *_a: None,
                sleep=sleep, out=output, own_namespace=self.own_ns,
                league_exit=False, league_load=False)
        elapsed = time.monotonic() - started
        self.assertNotEqual(code, 0)
        self.assertLess(elapsed, 5)
        self.assertIn('darlingserver exited unexpectedly', output.getvalue())
        self.assertIn('another session owns this runtime', output.getvalue())
        cleanup.assert_not_called()


class RiotClientRestartTests(unittest.TestCase):
    """Issue #269: a Riot Client self-update restart must not end the session."""

    RESTARTED = (b'/Applications/Riot Client.app/Contents/MacOS/RiotClientServices\0'
                 b'--app-root=/Applications/Riot Client.app\0'
                 b'--restart-timestamp=514570138\0')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()
        self.ns = 'pid:[4026532000]'
        self.environ = b'__mldr_sockpath=%s\0' % os.fsencode(self.prefix / '.darlingserver.sock')

    def client(self, pid, cmdline, state='S'):
        proc = fake_process(self.proc, pid, comm='mldr', state=state, ns=self.ns,
                            environ=self.environ)
        (proc / 'cmdline').write_bytes(cmdline)
        return proc

    def restarted(self):
        return supervisor.restarted_riot_client(self.prefix, self.ns, self.proc,
                                                'pid:[4026531000]')

    def test_relaunched_client_is_recognised(self):
        self.client(93, self.RESTARTED)
        self.assertTrue(self.restarted())

    def test_ordinary_client_is_not_a_restart(self):
        self.client(31, b'/Users/Shared/Riot Games/Riot Client.app/Contents/MacOS/'
                        b'RiotClientServices\0--app-root=/Applications/Riot Client.app\0')
        self.assertFalse(self.restarted())

    def test_exited_restart_is_not_followed(self):
        self.client(93, self.RESTARTED, state='Z')
        self.assertFalse(self.restarted())

    def test_other_program_with_the_flag_is_ignored(self):
        self.client(93, b'/usr/bin/other\0--restart-timestamp=1\0')
        self.assertFalse(self.restarted())

    def supervise(self, command, polls_before_exit):
        restarted = self.client(93, self.RESTARTED)
        polls = []
        output = io.StringIO()

        def sleep(_seconds):
            # Count only the polls made after the loader exited.
            if 'restarted itself' not in output.getvalue():
                return
            polls.append(True)
            if len(polls) == polls_before_exit:
                shutil.rmtree(restarted)

        with mock.patch.object(supervisor, 'cleanup', return_value=[]) as cleanup:
            code = supervisor.run_supervised(
                command, self.prefix, None, proc_root=self.proc, poll=0,
                run=lambda *_a, **_k: None, kill=lambda *_a: None, sleep=sleep,
                out=output, runtime_at_start='stopped', league_exit=False,
                league_load=False)
        return code, output.getvalue(), cleanup, polls

    def test_session_follows_the_relaunched_client_before_cleanup(self):
        code, output, cleanup, polls = self.supervise(['true'], 3)
        self.assertEqual(code, 0)
        self.assertIn('Riot Client restarted itself after an update', output)
        self.assertGreaterEqual(len(polls), 3)
        cleanup.assert_called_once()

    def test_failed_loader_is_not_followed(self):
        code, output, cleanup, _polls = self.supervise(['sh', '-c', 'exit 3'], 100)
        self.assertEqual(code, 3)
        self.assertNotIn('restarted itself', output)
        cleanup.assert_called_once()


class ExitStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()

    def run_supervisor(self, command, remaining):
        previous = supervisor.cleanup
        supervisor.cleanup = lambda *_a, **_k: remaining
        self.addCleanup(setattr, supervisor, 'cleanup', previous)
        return supervisor.run_supervised(
            command, self.prefix, None, proc_root=self.proc, poll=0,
            run=lambda *_a, **_k: None, kill=lambda *_a: None,
            sleep=lambda _s: None, out=io.StringIO())

    def test_child_status_is_kept_when_cleanup_is_clean(self):
        self.assertEqual(self.run_supervisor(['sh', '-c', 'exit 3'], []), 3)

    def test_surviving_processes_force_a_failure_status(self):
        self.assertEqual(self.run_supervisor(['true'], [1234]), 1)

    def test_a_failed_child_stays_failed_with_survivors(self):
        self.assertEqual(self.run_supervisor(['sh', '-c', 'exit 3'], [1234]), 3)


class SignalEscalationTests(unittest.TestCase):
    """A signal must start the TERM grace period, then kill the whole group."""

    CHILD = (
        "import os, signal, subprocess, sys, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "worker = subprocess.Popen([sys.executable, '-c', "
        "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(8)'])\n"
        "with open(sys.argv[1], 'w') as handle:\n"
        "    handle.write('%d %d' % (os.getpid(), worker.pid))\n"
        "time.sleep(30)\n"
    )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()
        self.pids = self.root / 'pids'
        self.script = self.root / 'ignore-term.py'
        self.script.write_text(self.CHILD)
        previous = supervisor.TERM_GRACE
        supervisor.TERM_GRACE = 0.2
        self.addCleanup(setattr, supervisor, 'TERM_GRACE', previous)

    def wait_dead(self, pid, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                state = Path('/proc/%d/stat' % pid).read_text().rsplit(')', 1)[1].split()[0]
            except (OSError, IndexError):
                return True
            if state == 'Z':
                return True
            time.sleep(0.02)
        return False

    def interrupt_when_ready(self):
        deadline = time.monotonic() + 20
        while not self.pids.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        os.kill(os.getpid(), signal.SIGTERM)

    def test_sigterm_reaches_the_grace_period_and_the_group_is_killed(self):
        started = time.monotonic()
        thread = threading.Thread(target=self.interrupt_when_ready, daemon=True)
        thread.start()
        output = io.StringIO()
        try:
            code = supervisor.run_supervised(
                [sys.executable, str(self.script), str(self.pids)], self.prefix, None,
                proc_root=self.proc, poll=0, run=lambda *_a, **_k: None,
                kill=lambda *_a: None, sleep=lambda _s: time.sleep(0.01), out=output)
        finally:
            thread.join(timeout=5)
        parent, worker = (int(part) for part in self.pids.read_text().split())
        elapsed = time.monotonic() - started
        self.assertEqual(code, 137)
        self.assertTrue(self.wait_dead(parent), 'the loader survived the escalation')
        self.assertTrue(self.wait_dead(worker), 'the descendant survived the escalation')
        self.assertLess(elapsed, 8, 'the worker exited only after its sleep completed')
        self.assertIn('interrupted by signal 15', output.getvalue())


class IdleEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.previous = os.environ.get('RCLOL_STOP_AFTER_CLIENT_SECONDS')
        self.addCleanup(self.restore)

    def restore(self):
        if self.previous is None:
            os.environ.pop('RCLOL_STOP_AFTER_CLIENT_SECONDS', None)
        else:
            os.environ['RCLOL_STOP_AFTER_CLIENT_SECONDS'] = self.previous

    def test_absent_value_disables_the_idle_stop(self):
        os.environ.pop('RCLOL_STOP_AFTER_CLIENT_SECONDS', None)
        self.assertEqual(supervisor.env_seconds('RCLOL_STOP_AFTER_CLIENT_SECONDS'), 0)

    def test_valid_value_is_used(self):
        os.environ['RCLOL_STOP_AFTER_CLIENT_SECONDS'] = ' 120 '
        self.assertEqual(supervisor.env_seconds('RCLOL_STOP_AFTER_CLIENT_SECONDS'), 120)

    def test_invalid_value_warns_and_disables_the_idle_stop(self):
        os.environ['RCLOL_STOP_AFTER_CLIENT_SECONDS'] = '5m'
        output = io.StringIO()
        self.assertEqual(supervisor.env_seconds('RCLOL_STOP_AFTER_CLIENT_SECONDS', output), 0)
        self.assertIn("ignoring invalid RCLOL_STOP_AFTER_CLIENT_SECONDS='5m'", output.getvalue())

    def test_empty_value_disables_the_idle_stop(self):
        os.environ['RCLOL_STOP_AFTER_CLIENT_SECONDS'] = ''
        self.assertEqual(supervisor.env_seconds('RCLOL_STOP_AFTER_CLIENT_SECONDS'), 0)


class IdleDecisionTests(unittest.TestCase):
    def test_window_present_resets_the_timer(self):
        self.assertEqual(supervisor.idle_decision(True, 100.0, 200.0, True, False, 60),
                         (True, None, False))

    def test_window_gone_starts_and_then_fires(self):
        seen, since, stop = supervisor.idle_decision(True, None, 100.0, False, False, 60)
        self.assertEqual((seen, since, stop), (True, 100.0, False))
        self.assertEqual(supervisor.idle_decision(True, since, 150.0, False, False, 60),
                         (True, 100.0, False))
        self.assertEqual(supervisor.idle_decision(True, since, 161.0, False, False, 60),
                         (True, 100.0, True))

    def test_game_resets_the_timer(self):
        self.assertEqual(supervisor.idle_decision(True, 100.0, 200.0, False, True, 60),
                         (True, None, False))

    def test_unknown_window_state_never_stops(self):
        self.assertEqual(supervisor.idle_decision(True, 100.0, 200.0, None, False, 60),
                         (True, None, False))

    def test_client_that_was_never_seen_never_stops(self):
        self.assertEqual(supervisor.idle_decision(False, None, 200.0, False, False, 60),
                         (False, None, False))

    def test_disabled_never_stops(self):
        self.assertEqual(supervisor.idle_decision(True, 100.0, 999.0, False, False, 0),
                         (True, None, False))


class ManagedWindowTests(unittest.TestCase):
    def test_client_class_is_detected(self):
        def run(command, **_kwargs):
            output = ('_NET_CLIENT_LIST(WINDOW): window id # 0x1' if '_NET_CLIENT_LIST' in command
                      else 'WM_CLASS(STRING) = "riot client", "Riot Client"')

            class Result:
                stdout = output
            return Result()

        self.assertTrue(supervisor.managed_client_window(run))

    def test_missing_property_is_unknown(self):
        def run(_command, **_kwargs):
            class Result:
                stdout = 'not found'
            return Result()

        self.assertIsNone(supervisor.managed_client_window(run))


def x11_listing(window_class):
    """A fake xprop: one window of window_class, or no window when it is None."""
    def run(command, **_kwargs):
        class Result:
            stdout = ''
        if '_NET_CLIENT_LIST' in command:
            Result.stdout = '_NET_CLIENT_LIST(WINDOW): window id # ' + ('0x1' if window_class else '')
        else:
            Result.stdout = 'WM_CLASS(STRING) = "%s"' % window_class
        return Result()
    return run


class WaylandWindowLockTests(unittest.TestCase):
    """RCLOL_WAYLAND=1 client windows are seen through the shim's flock (issue #436)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock = Path(self.tmp.name) / 'darling-lol-wayland-windows-1.lock'
        self.lock.write_text('')

    def held_by_child(self):
        """Hold a shared flock from another process, like a guest client with a window."""
        child = subprocess.Popen(
            [sys.executable, '-c', 'import fcntl, sys\n'
             'fd = open(sys.argv[1])\nfcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)\n'
             'print("held", flush=True)\nsys.stdin.read()', str(self.lock)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdin.close)
        self.assertEqual(child.stdout.readline().strip(), 'held')
        return child

    def locks_line(self, path, kind='FLOCK', waiter=False):
        info = os.stat(path)
        return '1: %s%s  ADVISORY  READ  4242 %02x:%02x:%d 0 EOF\n' % (
            '-> ' if waiter else '', kind, os.major(info.st_dev), os.minor(info.st_dev), info.st_ino)

    @unittest.skipUnless(Path('/proc/locks').is_file(), 'needs /proc/locks')
    def test_a_held_lock_is_a_window_and_its_release_is_not(self):
        self.assertIs(supervisor.wayland_client_window(self.lock), False)
        child = self.held_by_child()
        self.assertIs(supervisor.wayland_client_window(self.lock), True)
        child.stdin.close()
        child.wait()
        self.assertIs(supervisor.wayland_client_window(self.lock), False)

    def test_only_a_flock_on_this_file_counts(self):
        other = Path(self.tmp.name) / 'other.lock'
        other.write_text('')
        locks = Path(self.tmp.name) / 'locks'
        locks.write_text(self.locks_line(other) + self.locks_line(self.lock, kind='POSIX') +
                         self.locks_line(self.lock, waiter=True))
        self.assertIs(supervisor.wayland_client_window(self.lock, locks), False)
        locks.write_text(self.locks_line(other) + self.locks_line(self.lock))
        self.assertIs(supervisor.wayland_client_window(self.lock, locks), True)

    def test_unreadable_state_is_unknown(self):
        locks = Path(self.tmp.name) / 'locks'
        locks.write_text('')
        self.assertIsNone(supervisor.wayland_client_window(None, locks))
        self.assertIsNone(supervisor.wayland_client_window(Path(self.tmp.name) / 'missing.lock', locks))
        self.assertIsNone(supervisor.wayland_client_window(self.lock, Path(self.tmp.name) / 'no-locks'))

    def test_either_side_with_a_window_counts(self):
        locks = Path(self.tmp.name) / 'locks'
        locks.write_text(self.locks_line(self.lock))
        self.assertIs(supervisor.client_windows(x11_listing(None), self.lock, locks), True)
        locks.write_text('')
        self.assertIs(supervisor.client_windows(x11_listing('riot client'), self.lock, locks), True)
        self.assertIs(supervisor.client_windows(x11_listing(None), self.lock, locks), False)

    def test_an_unknown_side_without_a_window_never_stops(self):
        locks = Path(self.tmp.name) / 'locks'
        locks.write_text('')
        self.assertIsNone(supervisor.client_windows(x11_listing(None), self.lock, Path(self.tmp.name) / 'no'))

        def no_xprop(_command, **_kwargs):
            raise OSError('xprop missing')
        self.assertIsNone(supervisor.client_windows(no_xprop, self.lock, locks))

    def test_without_a_lock_only_x11_is_read(self):
        self.assertIs(supervisor.client_windows(x11_listing(None)), False)
        self.assertIs(supervisor.client_windows(x11_listing('leagueclientux')), True)

    def test_idle_stop_fires_after_the_wayland_window_closes(self):
        locks = Path(self.tmp.name) / 'locks'
        locks.write_text(self.locks_line(self.lock))
        windows = supervisor.client_windows(x11_listing(None), self.lock, locks)
        seen, since, stop = supervisor.idle_decision(False, None, 100.0, windows, False, 60)
        self.assertEqual((seen, since, stop), (True, None, False))
        locks.write_text('')
        windows = supervisor.client_windows(x11_listing(None), self.lock, locks)
        seen, since, stop = supervisor.idle_decision(seen, since, 110.0, windows, False, 60)
        self.assertEqual((since, stop), (110.0, False))
        self.assertTrue(supervisor.idle_decision(seen, since, 171.0, windows, False, 60)[2])

    def test_main_removes_the_lock_file(self):
        with mock.patch.object(supervisor, 'run_supervised', return_value=0) as run:
            self.assertEqual(supervisor.main(['--prefix', self.tmp.name, '--wayland-window-lock',
                                              str(self.lock), '--', 'true']), 0)
        self.assertEqual(run.call_args.kwargs['wayland_lock'], self.lock)
        self.assertFalse(self.lock.exists())




class FailureReportingTests(unittest.TestCase):
    """A crashed client must not look like a clean shutdown (issue #174)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / '.darling'
        self.prefix.mkdir()
        self.proc = self.root / 'proc'
        self.proc.mkdir()
        self.logs = self.root / 'logs'
        self.logs.mkdir()

    def run_supervisor(self, command, guest_log=None):
        previous = supervisor.cleanup
        seen = {}

        def fake_cleanup(*_a, **kwargs):
            seen['note'] = kwargs.get('note')
            return []

        supervisor.cleanup = fake_cleanup
        self.addCleanup(setattr, supervisor, 'cleanup', previous)
        output = io.StringIO()
        code = supervisor.run_supervised(
            command, self.prefix, None, proc_root=self.proc, poll=0,
            run=lambda *_a, **_k: None, kill=lambda *_a: None,
            sleep=lambda _s: None, out=output, guest_log=guest_log)
        return code, output.getvalue(), seen

    def test_abnormal_exit_reports_status_and_last_log_line(self):
        (self.logs / 'Riot Client.log').write_text(
            'booting\n'
            'dyld: Library not loaded: /System/Library/Frameworks/QuickLookUI.framework\n'
            'abort_with_payload: reason: dyld: No shared cache present\n\n')
        code, output, seen = self.run_supervisor(
            ['sh', '-c', 'exit 3'], guest_log=self.logs)
        self.assertEqual(code, 3)
        self.assertIn('client exited with status 3', output)
        self.assertIn('last available guest log line (possibly from an earlier session): abort_with_payload: reason: dyld: '
                      'No shared cache present', output)
        self.assertEqual(seen['note'], ' (client exited with status 3)')

    def test_newest_log_file_is_reported(self):
        old = self.logs / 'old.log'
        old.write_text('old failure\n')
        new = self.logs / 'nested'
        new.mkdir()
        newest = new / 'new.log'
        newest.write_text('newest failure\n')
        os.utime(old, (1, 1))
        os.utime(newest, (2, 2))
        code, output, _seen = self.run_supervisor(
            ['sh', '-c', 'exit 1'], guest_log=self.logs)
        self.assertEqual(code, 1)
        self.assertIn('last available guest log line (possibly from an earlier session): newest failure', output)

    def test_clean_exit_reports_no_failure(self):
        (self.logs / 'run.log').write_text('normal shutdown\n')
        code, output, seen = self.run_supervisor(['true'], guest_log=self.logs)
        self.assertEqual(code, 0)
        self.assertNotIn('client exited with status', output)
        self.assertNotIn('last available guest log line', output)
        self.assertEqual(seen['note'], '')

    def test_missing_log_directory_still_reports_status(self):
        missing = self.root / 'absent'
        code, output, _seen = self.run_supervisor(
            ['sh', '-c', 'exit 2'], guest_log=missing)
        self.assertEqual(code, 2)
        self.assertIn('client exited with status 2', output)
        self.assertNotIn('last available guest log line', output)

    def test_cleanup_gone_message_carries_the_status(self):
        output = io.StringIO()
        remaining = supervisor.cleanup(
            self.prefix, None, 'pid:[4026532000]', proc_root=self.proc,
            own_namespace='pid:[1]', out=output, note=' (client exited with status 3)')
        self.assertEqual(remaining, [])
        self.assertIn('runtime and guest processes are gone (client exited with '
                      'status 3)', output.getvalue())



class LeagueExitTests(unittest.TestCase):
    QUIT = (b'009690.335|  ERROR| LCE-B0D04C69 Failed to send quit message because '
            b'there was no connection. Terminating.\n')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.proc_root = self.root / 'proc'
        self.prefix = self.root / '.darling'
        self.lol = self.prefix / supervisor.LEAGUE_LOL
        self.logs = self.lol / 'Logs/LeagueClient Logs'
        self.logs.mkdir(parents=True)
        self.ns = 'pid:[4026532000]'

    def ux_log(self, name='2026-11-12T14-41-18_717_825_LeagueClientUx.log'):
        return self.logs / name

    def process(self, pid, path, ppid=1):
        proc = fake_process(self.proc_root, pid, ppid=ppid, comm=os.path.basename(path),
                            ns=self.ns)
        (proc / 'cmdline').write_bytes(path.encode() + b'\0--flag\0')
        return proc

    def test_history_does_not_count(self):
        self.ux_log().write_bytes(self.QUIT)
        watch = supervisor.LeagueExitWatch(self.prefix)
        self.assertFalse(watch.poll())

    def test_new_quit_line_counts_once(self):
        log = self.ux_log()
        log.write_bytes(b'000001.000|   OKAY| start\n')
        watch = supervisor.LeagueExitWatch(self.prefix)
        self.assertFalse(watch.poll())
        with open(log, 'ab') as handle:
            handle.write(self.QUIT)
        self.assertTrue(watch.poll())
        self.assertFalse(watch.poll())

    def test_partial_line_waits_for_newline(self):
        watch = supervisor.LeagueExitWatch(self.prefix)
        log = self.ux_log()
        log.write_bytes(self.QUIT[:40])
        self.assertFalse(watch.poll())
        with open(log, 'ab') as handle:
            handle.write(self.QUIT[40:])
        self.assertTrue(watch.poll())

    def test_log_created_after_start_counts(self):
        watch = supervisor.LeagueExitWatch(self.prefix)
        self.ux_log('2026-11-12T15-00-00_1_2_LeagueClientUx.log').write_bytes(self.QUIT)
        self.assertTrue(watch.poll())

    def test_only_league_client_processes_are_selected(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(10, '/Users/Shared/Riot Games/Riot Client.app/Contents/MacOS/RiotClientServices')
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        self.process(21, app + 'League of Legends.app/Contents/MacOS/LeagueClientUx', ppid=20)
        self.process(30, app + 'Game/LeagueofLegends.app/Contents/MacOS/LeagueofLegends')
        found = supervisor.league_client_processes(self.prefix, self.ns, self.proc_root)
        self.assertEqual(sorted(pid for pid, _ in found), [20, 21])

    def test_running_game_is_left_alone(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        # No loader socket in its environment: the session namespace alone must
        # be enough to keep the game safe.
        self.process(30, app + 'Game/LeagueofLegends.app/Contents/MacOS/LeagueofLegends')
        (self.lol / 'lockfile').write_text('LeagueClient:20:44247:secret:https')
        kill, urlopen = mock.Mock(), mock.Mock()
        remaining = supervisor.finish_league_exit(
            self.prefix, self.ns, self.proc_root, kill=kill, sleep=lambda _s: None,
            out=io.StringIO(), urlopen=urlopen, own_namespace='pid:[1]')
        self.assertEqual(remaining, [])
        kill.assert_not_called()
        urlopen.assert_not_called()

    def test_unknown_game_state_is_left_alone(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        kill = mock.Mock()
        with mock.patch.object(supervisor, 'game_running', return_value=None):
            supervisor.finish_league_exit(
                self.prefix, self.ns, self.proc_root, kill=kill, sleep=lambda _s: None,
                out=io.StringIO(), urlopen=mock.Mock(), own_namespace='pid:[1]')
        kill.assert_not_called()

    def test_own_namespace_is_never_scanned(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        self.assertEqual(supervisor.league_client_processes(
            self.prefix, self.ns, self.proc_root, own_namespace=self.ns), [])

    BOOT = b'000015.290| ALWAYS| critical-flow| CF.STARTUP_FRONTEND.CEF.UX_PROCESS_BOOTSTRAP_COMPLETE 6/7\n'
    LOADED = b'000016.000|   OKAY| Ux reports successful load.\n'

    def client_log(self, name='2026-11-15T23-39-46_731_LeagueClient.log'):
        return self.logs / name

    def load_watch(self):
        now = [0.0]
        return supervisor.LeagueLoadWatch(self.prefix, clock=lambda: now[0]), now

    def test_lost_load_report_is_delivered_once(self):
        watch, now = self.load_watch()
        self.ux_log().write_bytes(self.BOOT)  # the UX log never counts
        self.client_log().write_bytes(self.BOOT)
        self.assertFalse(watch.poll())
        now[0] = supervisor.LEAGUE_LOAD_GRACE - 1
        self.assertFalse(watch.poll())
        now[0] = supervisor.LEAGUE_LOAD_GRACE
        self.assertTrue(watch.poll())
        now[0] += 100
        self.assertFalse(watch.poll())

    def test_normal_load_report_needs_nothing(self):
        watch, now = self.load_watch()
        self.client_log().write_bytes(self.BOOT + self.LOADED)
        now[0] = 100
        self.assertFalse(watch.poll())

    def test_load_report_arriving_late_cancels(self):
        watch, now = self.load_watch()
        log = self.client_log()
        log.write_bytes(self.BOOT)
        self.assertFalse(watch.poll())
        with open(log, 'ab') as handle:
            handle.write(self.LOADED)
        now[0] = 100
        self.assertFalse(watch.poll())

    def test_load_history_does_not_count(self):
        self.client_log().write_bytes(self.BOOT)
        watch, now = self.load_watch()
        now[0] = 100
        self.assertFalse(watch.poll())

    def test_load_report_uses_the_local_api(self):
        (self.lol / 'lockfile').write_text('LeagueClient:20:44247:secret:https')
        requests = []

        def urlopen(request, timeout, context):
            requests.append(request)
            return mock.Mock()

        out = io.StringIO()
        self.assertTrue(supervisor.report_league_load(self.prefix, out=out, urlopen=urlopen))
        self.assertEqual(requests[0].full_url,
                         'https://127.0.0.1:44247/riotclient/ux-load-complete')
        self.assertEqual(requests[0].get_method(), 'PUT')
        self.assertIn('delivered it', out.getvalue())

    def test_malformed_lockfile_scheme_is_a_failed_request(self):
        (self.lol / 'lockfile').write_text('LeagueClient:20:44247:secret:')
        self.assertFalse(supervisor.request_league_quit(self.prefix, urlopen=mock.Mock()))

    def test_api_quit_then_stop_leftovers(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        (self.lol / 'lockfile').write_text('LeagueClient:20:44247:secret:https')
        requests = []

        def urlopen(request, timeout, context):
            requests.append(request)
            return mock.Mock()

        signals = []

        def kill(pid, signum):
            signals.append((pid, signum))
            if signum == signal.SIGKILL:
                shutil.rmtree(self.proc_root / str(pid))

        out = io.StringIO()
        clock = iter(range(0, 1000)).__next__
        with mock.patch.object(supervisor, 'game_running', return_value=False):
            remaining = supervisor.finish_league_exit(
                self.prefix, self.ns, self.proc_root, kill=kill, sleep=lambda _s: None,
                out=out, urlopen=urlopen, clock=clock)
        self.assertEqual(remaining, [])
        self.assertEqual(requests[0].full_url,
                         'https://127.0.0.1:44247/process-control/v1/process/quit')
        self.assertEqual(requests[0].get_method(), 'POST')
        self.assertIn((20, signal.SIGKILL), signals)
        self.assertIn('asked it to quit', out.getvalue())

    def test_api_quit_alone_is_enough(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        (self.lol / 'lockfile').write_text('LeagueClient:20:44247:secret:https')

        def urlopen(request, timeout, context):
            shutil.rmtree(self.proc_root / '20')
            return mock.Mock()

        kill = mock.Mock()
        with mock.patch.object(supervisor, 'game_running', return_value=False):
            remaining = supervisor.finish_league_exit(
                self.prefix, self.ns, self.proc_root, kill=kill, sleep=lambda _s: None,
                out=io.StringIO(), urlopen=urlopen)
        self.assertEqual(remaining, [])
        kill.assert_not_called()

    def test_missing_lockfile_falls_back_to_stopping(self):
        self.assertFalse(supervisor.request_league_quit(self.prefix, urlopen=mock.Mock()))

    def test_ux_is_stopped_before_league_client(self):
        app = '/Applications/League of Legends.app/Contents/LoL/'
        self.process(20, app + 'LeagueClient.app/Contents/MacOS/LeagueClient')
        self.process(21, app + 'League of Legends.app/Contents/MacOS/LeagueClientUx', ppid=20)
        (self.lol / 'lockfile').write_text('LeagueClient:20:44247:secret:https')
        signals = []

        def kill(pid, signum):
            signals.append((pid, signum))
            if pid == 21:
                shutil.rmtree(self.proc_root / '21')

        def sleep(_seconds):
            # LeagueClient finishes on its own once the UX is gone.
            if not (self.proc_root / '21').exists() and (self.proc_root / '20').exists():
                shutil.rmtree(self.proc_root / '20')

        with mock.patch.object(supervisor, 'game_running', return_value=False):
            remaining = supervisor.finish_league_exit(
                self.prefix, self.ns, self.proc_root, kill=kill, sleep=sleep,
                out=io.StringIO(), urlopen=lambda *a, **k: mock.Mock())
        self.assertEqual(remaining, [])
        self.assertEqual(signals, [(21, signal.SIGTERM)])
if __name__ == '__main__':
    unittest.main()


class GamePinningTests(unittest.TestCase):
    """RCLOL_GAME_PCORE_AFFINITY: the game, and only the game, on the performance cores."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def cpus_file(self, text):
        path = self.root / 'cpus'
        path.write_text(text)
        return path

    def test_performance_cores_parses_the_kernel_list(self):
        self.assertEqual(supervisor.performance_cores(self.cpus_file('0-15\n')), set(range(16)))
        self.assertEqual(supervisor.performance_cores(self.cpus_file('0-3,8,10-11\n')),
                         {0, 1, 2, 3, 8, 10, 11})
        for bad in ('', 'x', '5-2', '-1'):
            self.assertIsNone(supervisor.performance_cores(self.cpus_file(bad)), bad)
        self.assertIsNone(supervisor.performance_cores(self.root / 'missing'))
        self.assertEqual(supervisor.cpu_list({0, 1, 2, 3, 8, 10, 11}), '0-3,8,10-11')

    def game(self, pid, tids, start_ticks=100, name=b'/Applications/League of Legends.app/'
             b'Contents/LoL/Game/LeagueOfLegends.app/Contents/MacOS/LeagueofLegends'):
        proc = fake_process(self.root, pid, start_ticks=start_ticks)
        (proc / 'cmdline').write_bytes(name + b'\0')
        for tid in tids:
            (proc / 'task' / str(tid)).mkdir(parents=True)
        return proc

    def test_pins_every_game_thread_once_and_catches_new_ones(self):
        calls = []
        out = io.StringIO()
        pinner = supervisor.GamePinner({0, 1, 2, 3}, setaffinity=lambda tid, cpus: calls.append((tid, set(cpus))),
                                       out=out)
        game = self.game(40, [40, 41, 42])
        client = fake_process(self.root, 50)
        (client / 'cmdline').write_bytes(b'/Applications/League of Legends.app/Contents/LoL/'
                                         b'LeagueClient.app/Contents/MacOS/LeagueClientUx\0')
        (client / 'task' / '50').mkdir(parents=True)
        members = [(40, game), (50, client)]
        pinner.poll(members)
        self.assertEqual(sorted(tid for tid, _ in calls), [40, 41, 42])
        self.assertTrue(all(cpus == {0, 1, 2, 3} for _, cpus in calls))
        self.assertIn('pinned the League game (3 threads) to performance cores 0-3', out.getvalue())
        calls.clear()
        (game / 'task' / '43').mkdir()
        pinner.poll(members)
        self.assertEqual(calls, [(43, {0, 1, 2, 3})])
        self.assertEqual(out.getvalue().count('pinned the League game'), 1)

    def test_a_vanished_thread_is_skipped_and_a_reused_pid_is_pinned_again(self):
        calls = []

        def setaffinity(tid, cpus):
            if tid == 41:
                raise ProcessLookupError
            calls.append(tid)

        pinner = supervisor.GamePinner({0}, setaffinity=setaffinity, out=io.StringIO())
        game = self.game(40, [40, 41])
        pinner.poll([(40, game)])
        self.assertEqual(calls, [40])
        shutil.rmtree(game)
        game = self.game(40, [40], start_ticks=999)
        calls.clear()
        pinner.poll([(40, game)])
        self.assertEqual(calls, [40])

    def test_supervised_session_pins_only_when_asked_and_reports_a_non_hybrid_cpu(self):
        source = (ROOT / 'tools/session-supervisor.py').read_text()
        self.assertIn("os.environ.get('RCLOL_GAME_PCORE_AFFINITY', '0') == '1'", source)
        self.assertIn('pinner.poll(session_members(prefix, namespace, proc_root, own_namespace))', source)
        self.assertIn("RCLOL_GAME_PCORE_AFFINITY=1, but this CPU reports no performance cores; '", source)
