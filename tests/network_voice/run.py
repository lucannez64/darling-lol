#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in networking and voice probes for an installed Darling runtime."""
import argparse
import base64
import gzip
import hashlib
import json
import os
import shlex
import shutil
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer, UDPServer
import struct
import ssl
import subprocess
import tempfile
import time
import zlib
from contextlib import contextmanager, ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS = ROOT / 'tools'
TARGET = ['-target', 'x86_64-apple-macosx11.0']
CFNETWORK = 'external/cfnetwork/src/CMakeFiles/CFNetwork.dir'
COREAUDIO = 'CoreAudio/CoreAudio/CMakeFiles/CoreAudio.dir'
CHECKS = {
    'datagram': ('DATAGRAM_PASS',),
    'returns': ('SOCKET_RETURN_PASS',),
    'media': ('IFMEDIA_CHECK failures=0',),
    'formats': ('GAIN_PASS', 'FORMATS_PASS'),
    'transfer': ('HTTPS_PASS', 'RECOVERY_PASS'),
    'websocket': ('WEBSOCKET_PASS',),
    'loopback': ('VOICE_STREAM_PASS', 'LOOPBACK_PASS'),
    'cancel': ('CFHOST_CANCEL_CHECK cancel callback lifetime repeated pass=1',),
    'session': ('URLSESSION_PASS:', 'SHARED_SESSION_PASS:', 'QUEUE_PASS:', 'LIFECYCLE_PASS:', 'TLS_ALERT_PASS'),
    'refusal': ('REFUSAL_PASS count=32',),
}


def build(source, sdk, output, virtual_audio=False):
    headers = source / 'Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk'
    if not (headers / 'usr/include/sys/socket.h').is_file():
        raise SystemExit('Missing configured Darling SDK headers under ' + str(source))
    link = [*TARGET, '-fuse-ld=lld', '-nostdlib', '-isysroot', sdk, '-lSystem']
    for name, path in [('datagram', HERE / 'datagram.c'),
                       ('transfer', HERE / 'transfer.c'),
                       ('websocket', HERE / 'websocket.c'),
                       ('returns', TOOLS / 'riot-sendto-rdx-check.c'),
                       ('media', TOOLS / 'riot-ifmedia-check.c')]:
        obj = output / (name + '.o')
        subprocess.run(['clang', *TARGET, '-D__DARWIN_UNIX03=0', '-isysroot', headers,
                        '-c', path, '-o', obj], check=True)
        libs = {'transfer': ['-lcurl'], 'websocket': ['-lcrypto']}.get(name, [])
        subprocess.run(['clang', *link, obj, *libs, '-o', output / name], check=True)

    def compile_probe(name, path, directory, libraries):
        cpp = path.suffix == '.cpp'
        compiler = 'clang++' if cpp else 'clang'
        lang = 'CXX' if cpp else 'C'
        flags = {}
        for line in (source / 'build/src' / directory / 'flags.make').read_text().splitlines():
            if line.startswith(lang + '_') and ' = ' in line:
                key, value = line.split(' = ', 1)
                flags[key] = shlex.split(value)
        obj = output / (name + '.o')
        subprocess.run([compiler, *flags[lang + '_DEFINES'], *flags[lang + '_INCLUDES'],
                        *flags[lang + '_FLAGS'], '-Wno-macro-redefined',
                        '-I', source / 'src/frameworks/Accelerate/vecLib/vDSP/include', '-c', path,
                        '-o', obj], check=True)
        subprocess.run([compiler, *link, obj, *libraries, '-o', output / name], check=True)

    cf = ['-framework', 'Foundation', '-framework', 'CFNetwork', '-framework', 'CoreFoundation', '-lobjc']
    compile_probe('session', TOOLS / 'riot-urlsession-check.m', CFNETWORK, cf)
    compile_probe('cancel', TOOLS / 'riot-cfhost-cancel-check.c', CFNETWORK, cf)
    compile_probe('formats', HERE / 'formats.cpp', COREAUDIO,
                  ['-lc++', '-framework', 'CoreAudio', '-framework', 'AudioToolbox', '-lvDSP'])
    if virtual_audio:
        compile_probe('loopback', HERE / 'loopback.cpp', COREAUDIO,
                      ['-lc++', '-framework', 'CoreAudio', '-framework', 'AudioToolbox',
                       sdk / 'usr/lib/native/libpulse.dylib'])


class Responses(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/payload':
            self.send_error(404)
            return
        # The session probe performs five sequential GETs before testing cancellation.
        encoding = next(self.server.encodings, None)
        body = b'darling-session-ok'
        self.send_response(200)
        self.send_header('Set-Cookie', 'fixture=local; Path=/')
        if encoding:
            self.send_header('Content-Encoding', encoding)
            if encoding == 'gzip':
                body = gzip.compress(body)
            elif encoding == 'deflate':
                body = zlib.compress(body)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *unused):
        pass


class WebSocket(Responses):
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        self.close_connection = True
        self.connection.settimeout(5)
        key = self.headers.get('Sec-WebSocket-Key', '')
        if (self.path not in ('/drop', '/retry') or self.headers.get('Upgrade') != 'websocket'
                or self.headers.get('Connection') != 'Upgrade'
                or self.headers.get('Sec-WebSocket-Version') != '13' or len(key) != 24):
            self.send_error(400)
            return
        digest = hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()
        self.send_response(101)
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', base64.b64encode(digest).decode())
        self.end_headers()
        frame = self.rfile.read(10)
        if (len(frame) != 10 or frame[:2] != b'\x82\x84' or
                bytes(a ^ b for a, b in zip(frame[2:6], frame[6:])) != b'ping'):
            return
        if self.path == '/drop':
            self.wfile.write(b'\x82\x04po')
            return
        self.wfile.write(b'\x82\x04pong\x88\x00')
        close = self.rfile.read(6)
        if len(close) == 6 and close.startswith(b'\x88\x80'):
            self.server.closed.set()


class SecureServer(ThreadingHTTPServer):
    def process_request_thread(self, request, address):
        request.settimeout(5)
        try:
            tls = self.context.wrap_socket(request, server_side=True)
        except OSError:
            request.close()
            return  # The default trust check must reject the fixture certificate.
        super().process_request_thread(tls, address)


class SecureResponses(Responses):
    def do_GET(self):
        if self.path not in ('/complete', '/cut', '/retry'):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Length', '11')
        self.end_headers()
        self.wfile.write(b'voice-' if self.path == '/cut' else b'voice-ready')
        # End TLS cleanly so libcurl reports a truncated HTTP body, not a TLS reset.
        try:
            self.connection.unwrap().close()
        except OSError:
            pass  # Some clients close immediately after reading the declared size.


@contextmanager
def https():
    with tempfile.TemporaryDirectory(prefix='dl-tls-') as folder:
        cert = Path(folder) / 'localhost.pem'
        key = Path(folder) / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=localhost',
                        '-addext', 'subjectAltName=IP:127.0.0.1'], check=True,
                       stderr=subprocess.PIPE, timeout=15)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server = SecureServer(('127.0.0.1', 0), SecureResponses)
        server.context = context
        with serving(server):
            yield server.server_port, cert


@contextmanager
def websocket():
    server = ThreadingHTTPServer(('127.0.0.1', 0), WebSocket)
    server.closed = Event()
    with serving(server):
        yield server


@contextmanager
def serving(server):
    with server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def tls_alert():
    # No certificate or trust-store changes. Abort deliberately once OpenSSL
    # accepts a compatible ClientHello, before certificate selection.
    hello = Event()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2

    def reject(connection, name, ctx):
        hello.set()
        return ssl.ALERT_DESCRIPTION_HANDSHAKE_FAILURE

    context.sni_callback = reject

    class Handshake(BaseRequestHandler):
        def handle(self):
            self.request.settimeout(3)
            try:
                context.wrap_socket(self.request, server_side=True).close()
            except OSError:
                pass  # Expected fatal alert. The guest checks the delivered error.

    with serving(ThreadingTCPServer(('127.0.0.1', 0), Handshake)) as server:
        yield f'https://127.0.0.1:{server.server_address[1]}/', hello


@contextmanager
def endpoints():
    with socket.socket() as refused:
        refused.bind(('127.0.0.1', 0))
        server = ThreadingHTTPServer(('127.0.0.1', 0), Responses)
        server.encodings = iter(['gzip', 'deflate', 'utf-8', None, 'gzip'])
        with serving(server):
            yield (f'http://127.0.0.1:{server.server_port}/payload',
                   f'http://127.0.0.1:{refused.getsockname()[1]}/payload')


def passed(name, code, text):
    lines = text.splitlines()
    if any(line.startswith(('FAIL ', 'TIMEOUT', 'LIFECYCLE_FAIL', 'SHARED_SESSION_FAIL', 'QUEUE_FAIL'))
           for line in lines):
        return False
    return code == 0 and all(
        sum(line.startswith(marker) if marker.endswith(':') else line == marker
            for line in lines) == 1 for marker in CHECKS[name])


def guest(path):
    return '/Volumes/SystemRoot' + str(path.resolve(strict=True))


class VoicePeer(BaseRequestHandler):
    """Send one second of synthetic mono audio in 10 ms datagrams."""
    def handle(self):
        request, sock = self.request
        if request != b'stream' or self.client_address[0] != '127.0.0.1':
            return
        # 1 kHz at 32 kHz, signed 16-bit network byte order.
        pcm = struct.pack('!32h', *([1600] * 16 + [-1600] * 16)) * 10
        start = time.monotonic()
        for sequence in range(100):
            if sequence == 16:
                continue
            if self.server.stop.wait(max(0, start + sequence / 100 - time.monotonic())):
                return
            sock.sendto(bytes([sequence]) + pcm, self.client_address)


@contextmanager
def voice_peer():
    server = UDPServer(('127.0.0.1', 0), VoicePeer)
    server.stop = Event()
    with serving(server):
        try:
            yield server.server_address[1]
        finally:
            server.stop.set()


@contextmanager
def virtual_server(output):
    # A separate runtime directory and policy-only WirePlumber profile prevent
    # enumeration of physical devices and any change to desktop routing.
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='dl-audio-') as folder, ExitStack() as stack:
        path = Path(folder)
        pulse = path / 'pulse/native'
        env = dict(PATH=os.environ['PATH'], HOME=folder, XDG_RUNTIME_DIR=folder,
                   XDG_CONFIG_HOME=folder, XDG_STATE_HOME=folder, PIPEWIRE_RUNTIME_DIR=folder,
                   PULSE_SERVER='unix:' + str(pulse), LANG='C')
        log = stack.enter_context((output / 'audio-server.log').open('xb'))

        def start(*cmd):
            proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
            def stop():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            stack.callback(stop)
            return proc

        def ready(process, check):
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and process.poll() is None:
                if check():
                    return
                try:
                    process.wait(timeout=0.05)
                except subprocess.TimeoutExpired:
                    continue
            raise SystemExit(f'Private audio server not ready, inspect {log.name}')

        def devices(kind, expected):
            result = subprocess.run(['pactl', 'list', 'short', kind], env=env,
                                    capture_output=True, text=True, timeout=3)
            return result.returncode == 0 and [row.split()[1] for row in result.stdout.splitlines()] == [expected]

        ready(start('pipewire'), (path / 'pipewire-0').is_socket)
        start('wireplumber', '-p', 'policy')
        ready(start('pipewire-pulse'), lambda: pulse.is_socket() and
              devices('sinks', 'auto_null') and devices('sources', 'auto_null.monitor'))
        yield 'unix:' + str(pulse)


def run(output, runtime, virtual_audio=False, mixed_session=False):
    overlays = ['DYLD_FRAMEWORK_PATH=' + guest(runtime / 'RuntimeFrameworks'),
                'DYLD_LIBRARY_PATH=' + guest(runtime / 'RuntimeLibraries')]
    # Darling appends its UNIX socket name. Deep worktree paths can exceed sun_path.
    parent = Path(tempfile.mkdtemp(prefix='dl-net-', dir='/tmp'))
    prefix = parent / 'prefix'
    work = parent / 'prefix.workdir'
    work.mkdir()
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LOGNAME', 'XDG_RUNTIME_DIR')
           if k in os.environ}
    env.update(DPREFIX=str(prefix), LC_ALL='en_US.UTF-8')
    failed = []
    try:
        for name in CHECKS:
            if name == 'loopback' and not virtual_audio:
                continue
            with ExitStack() as stack:
                binary = 'session' if name == 'refusal' else name
                command = ['darling', 'shell', 'env', *overlays, guest(output / binary)]
                process_env = env.copy()
                if name == 'loopback':
                    server = stack.enter_context(virtual_server(output))
                    process_env['PULSE_SERVER'] = server
                    command[-1:-1] = ['PULSE_SERVER=' + server, 'PULSE_SINK=auto_null',
                                      'PULSE_SOURCE=auto_null.monitor']
                    command.extend([server, str(stack.enter_context(voice_peer()))])
                if name == 'transfer':
                    port, cert = stack.enter_context(https())
                    command.extend([str(port), guest(cert)])
                if name == 'websocket':
                    ws = stack.enter_context(websocket())
                    command.append(str(ws.server_port))
                if name == 'session':
                    success, refused = stack.enter_context(endpoints())
                    tls_url, hello = stack.enter_context(tls_alert())
                    command.extend([success, refused if mixed_session else '--', tls_url])
                if name == 'refusal':
                    _, refused = stack.enter_context(endpoints())
                    command.extend(['--refusal', refused])
                log = output / (name + '.log')
                with log.open('xb') as stream:
                    try:
                        result = subprocess.run(command, cwd=output, env=process_env, timeout=60,
                                                stdout=stream, stderr=subprocess.STDOUT)
                    except subprocess.TimeoutExpired as error:
                        raise SystemExit(f'Timeout in {name}, inspect {log}') from error
                ok = passed(name, result.returncode, log.read_text(errors='replace'))
                if name == 'websocket' and not ws.closed.wait(2):
                    print('Missing WebSocket close response')
                    ok = False
                if name == 'session' and not hello.is_set():
                    print('Session did not reach a compatible TLS ClientHello, see', log)
                    ok = False
                print('PASS' if ok else f'FAIL (exit {result.returncode})', name, flush=True)
                if not ok:
                    failed.append(name)
    finally:
        # Never delete an overlay while its namespace may still be mounted.
        try:
            subprocess.run(['darling', 'shutdown'], env=env, cwd=output, timeout=25,
                           check=True, stdout=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            print('Private prefix retained after shutdown failure:', parent)
            raise
        nested = work / 'work'
        if nested.exists():
            nested.rmdir()
        shutil.rmtree(parent)
    if failed:
        raise SystemExit('Failed probes: ' + ', '.join(failed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'build/darling-src')
    parser.add_argument('--runtime', type=Path, help='Directory containing RuntimeFrameworks and RuntimeLibraries')
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--build-only', action='store_true')
    parser.add_argument('--virtual-audio', action='store_true', help='Run isolated PipeWire duplex test')
    parser.add_argument('--mixed-session', action='store_true',
                        help='Also exercise refusal immediately after cancellation in the same guest')
    args = parser.parse_args()
    config_path = ROOT / 'build/config.json'
    config = json.loads(config_path.read_text()) if config_path.is_file() else {}
    runtime = args.runtime
    if not args.build_only and not runtime:
        if not config:
            parser.error('configure first or specify --runtime')
        runtime = Path(config['prefix']) / config['guest_home'].lstrip('/')
    sdk = args.sdk or Path(config.get('sdk', '/usr/local/libexec/darling'))
    (ROOT / 'build').mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix='network-voice-', dir=ROOT / 'build'))
    print('Probe binaries and logs:', output, flush=True)
    build(args.source.resolve(), sdk, output, args.virtual_audio)
    if not args.build_only:
        run(output, runtime, args.virtual_audio, args.mixed_session)


if __name__ == '__main__':
    main()
