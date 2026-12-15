#!/usr/bin/env python3
"""Watch Riot Client helper exits from a separate terminal before launch.

Linux x86-64 with PIDFD_INFO_EXIT. Ctrl+C stops only this watcher.
"""
import ctypes
import fcntl
import os
from pathlib import Path
import platform
import select
import struct
import time

# Linux x86-64 UAPI, linux/pidfd.h. Request the 64-byte v0 layout even
# when the host headers know about newer fields.
PIDFD_GET_INFO = 0xc040ff0b
PIDFD_INFO_EXIT = 1 << 3
PIDFD_INFO = struct.Struct('=Q52xi')
INOTIFY_EVENT = struct.Struct('=iIII')
IN_MODIFY = 0x02
IN_Q_OVERFLOW = 0x4000


def report(message):
    print(time.strftime('%H:%M:%S'), message, flush=True)


def role(args):
    if not args[0].endswith(b'/Riot Client Helper.app/Contents/MacOS/Riot Client Helper'):
        return None
    if b'--utility-sub-type=network.mojom.NetworkService' in args:
        return 'network'
    if b'--type=gpu-process' in args:
        return 'gpu'
    return 'utility' if b'--type=utility' in args else 'unknown'


def discover(poller, watched, proc_root):
    # After a quick prefilter, recheck the helper identity with a pidfd open.
    # Never print the command line.
    for proc in proc_root.iterdir():
        if not proc.name.isdigit():
            continue
        fd = None
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            with (proc / 'cmdline').open('rb', buffering=0) as cmd:
                prefix = cmd.read(512)
                if b'Riot Client Helper' not in prefix.split(b'\0', 1)[0]:
                    continue
            try:
                fd = os.pidfd_open(int(proc.name))
            except PermissionError:
                raise SystemExit('Permission denied opening a helper pidfd')
            kind = role((proc / 'cmdline').read_bytes().split(b'\0'))
            if not kind:
                continue
            fields = (proc / 'status').read_text().splitlines()
            pid = next(line.split()[-1] for line in fields if line.startswith('NSpid:'))
            label = f'host={proc.name} guest={pid} role={kind}'
            if label in watched.values():
                continue
            poller.register(fd, select.POLLIN)
            watched[fd] = label
            fd = None
            report(label + ' observed')
        except (FileNotFoundError, ProcessLookupError, StopIteration):
            continue
        except PermissionError:
            if fd is not None:
                report('Permission denied identifying a helper')
        finally:
            if fd is not None:
                os.close(fd)


def outcome(fd):
    request = PIDFD_INFO.pack(PIDFD_INFO_EXIT, 0)
    mask, status = PIDFD_INFO.unpack(fcntl.ioctl(fd, PIDFD_GET_INFO, request))
    if not mask & PIDFD_INFO_EXIT:
        return None
    if os.WIFSIGNALED(status):
        return f'signal={os.WTERMSIG(status)}'
    if os.WIFEXITED(status):
        return f'exit={os.WEXITSTATUS(status)}'
    return 'exit status unavailable'


def log_changed(data, name):
    offset = 0
    while offset < len(data):
        _, mask, _, size = INOTIFY_EVENT.unpack_from(data, offset)
        offset += INOTIFY_EVENT.size
        if mask & IN_Q_OVERFLOW or data[offset:offset + size].rstrip(b'\0') == name:
            return True
        offset += size
    return False


def watch(path, proc_root=Path('/proc')):
    if platform.machine() != 'x86_64' or not hasattr(os, 'pidfd_open'):
        raise SystemExit('Requires Linux x86-64 and Python with pidfd_open')
    # Each helper appends a decision at startup. Watch the directory so the
    # log can be created or replaced after we start. Never open the log.
    libc = ctypes.CDLL(None, use_errno=True)
    changes = libc.inotify_init1(os.O_CLOEXEC)
    if changes < 0:
        raise OSError(ctypes.get_errno(), 'Cannot initialize inotify')
    poller = select.poll()
    watched = {}
    try:
        if libc.inotify_add_watch(changes, os.fsencode(path.parent), IN_MODIFY) < 0:
            raise OSError(ctypes.get_errno(), 'Cannot watch the decisions log directory')
        poller.register(changes, select.POLLIN)
        discover(poller, watched, proc_root)
        report('Watching helper starts and exits')
        while True:
            for fd, event in poller.poll():
                if fd == changes:
                    if log_changed(os.read(changes, 65536), os.fsencode(path.name)):
                        discover(poller, watched, proc_root)
                    continue
                label = watched[fd]
                try:
                    result = outcome(fd)
                except OSError as error:
                    report(label + f' status unavailable errno={error.errno}')
                    poller.unregister(fd)
                    watched.pop(fd)
                    os.close(fd)
                    continue
                if result is not None:
                    report(label + ' ' + result)
                    poller.unregister(fd)
                    watched.pop(fd)
                    os.close(fd)
                    continue
                if event & (select.POLLHUP | select.POLLERR):
                    report(label + ' exit status unavailable')
                    poller.unregister(fd)
                    watched.pop(fd)
                    os.close(fd)
                    continue
                # Linux populates PIDFD_INFO_EXIT when the parent reaps the zombie,
                # which also signals POLLHUP on the pidfd.
                report(label + ' exited; waiting for reap')
                poller.modify(fd, 0)
    finally:
        for fd in watched:
            os.close(fd)
        os.close(changes)


if __name__ == '__main__':
    try:
        watch(Path('/tmp/rclol-game-decisions.log'))
    except KeyboardInterrupt:
        pass
    except OSError as error:
        raise SystemExit(str(error))
