# SPDX-License-Identifier: GPL-3.0-only
"""Host coverage of the network and voice suite. Never starts Darling."""
import gzip
import http.client
import importlib.util
import os
import re
from pathlib import Path
import socket
import struct
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import zlib

HERE = Path(__file__).parent / 'network_voice'
sys.path.insert(0, str(HERE.parent))
from patch_sources import patched_text  # noqa: E402
spec = importlib.util.spec_from_file_location('network_voice', HERE / 'run.py')
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


class NetworkVoiceTests(unittest.TestCase):
    def test_voice_peer_drops_exactly_one_packet(self):
        with suite.voice_peer() as port, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(3)
            sock.connect(('127.0.0.1', port))
            sock.send(b'stream')
            for i in range(100):
                if i == 16:
                    continue
                packet = sock.recv(642)
                self.assertEqual(packet[0], i)
                samples = struct.unpack('!320h', packet[1:])
                self.assertEqual(samples, ((1600,) * 16 + (-1600,) * 16) * 10)

    def compile_and_run(self, name, args, library):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / name
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', HERE / (name + '.c'),
                            library, '-o', binary], check=True)
            result = subprocess.run([binary, *args], capture_output=True, text=True, timeout=15)
            self.assertTrue(suite.passed(name, result.returncode, result.stdout),
                            result.stdout + result.stderr)

    def test_trust_and_interrupted_download(self):
        with suite.https() as (port, cert):
            self.compile_and_run('transfer', [str(port), cert], '-lcurl')
        self.assertFalse(cert.exists())

    def test_websocket_reconnect_and_close(self):
        with suite.websocket() as server:
            self.compile_and_run('websocket', [str(server.server_port)], '-lcrypto')
            self.assertTrue(server.closed.wait(2))

    def test_virtual_audio_is_opt_in(self):
        self.assertFalse(suite.passed('loopback', 0, 'Private audio connection verified'))
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'RuntimeFrameworks').mkdir()
            (folder / 'RuntimeLibraries').mkdir()
            with patch.object(suite, 'CHECKS', {'loopback': ('LOOPBACK_PASS',)}), \
                    patch.object(suite, 'virtual_server') as server, \
                    patch.object(suite.subprocess, 'run'):
                suite.run(folder, folder)
                server.assert_not_called()

    def test_refusal_isolated_and_mixed_modes(self):
        self.assertFalse(suite.passed('refusal', 0, 'REFUSAL_PASS'))
        self.assertFalse(suite.passed('refusal', 0, 'FAIL SIGPIPE\nREFUSAL_PASS count=32'))
        self.assertTrue(suite.passed('refusal', 0, 'REFUSAL_PASS count=32'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'RuntimeFrameworks').mkdir()
            (root / 'RuntimeLibraries').mkdir()
            for mixed in (False, True):
                output = root / str(mixed)
                output.mkdir()
                (output / 'session').touch()
                commands = []

                def fake(command, **kwargs):
                    if command[1] == 'shell':
                        commands.append(command)
                    return subprocess.CompletedProcess(command, 0)

                with patch.dict(suite.CHECKS, {k: suite.CHECKS[k] for k in ('session', 'refusal')},
                                clear=True), patch.object(suite.subprocess, 'run', side_effect=fake), \
                        patch('builtins.print'), \
                        self.assertRaisesRegex(SystemExit, 'Failed probes: session, refusal'):
                    suite.run(output, root, mixed_session=mixed)
                self.assertEqual(len(commands), 2)
                self.assertEqual(commands[0][-2].startswith('http://127.0.0.1:'), mixed)
                self.assertEqual(commands[1][-2], '--refusal')
                self.assertTrue(commands[1][-1].startswith('http://127.0.0.1:'))

    def test_patched_voice_formats_and_gain(self):
        # Exercise the actual functions, which upstream carries since ecc27af9 (#412), without
        # the macOS framework headers.
        functions = []
        for signature, path in (
                ('bool AUHAL::ValidFormat', 'src/CoreAudio/CoreAudioComponent/AUHAL.cpp'),
                ('void vDSP_vsmul', 'src/frameworks/Accelerate/vecLib/vDSP/src/arith.c')):
            match = re.search('^' + re.escape(signature) + r'\([^;]+?\)\n\{.*?^\}', patched_text('darling', path),
                              re.MULTILINE | re.DOTALL)
            self.assertIsNotNone(match, signature)
            functions.append(match.group())
        source = """
#include <cassert>
using UInt32 = unsigned;
using AudioUnitScope = unsigned;
using AudioUnitElement = unsigned;
using vDSP_Length = unsigned long;
using vDSP_Stride = long;
enum { kAudioUnitScope_Input=1, kAudioUnitScope_Output=2, kInputBus=1, kOutputBus=0,
       kAudioFormatLinearPCM=1, kAudioFormatFlagIsFloat=1, kAudioFormatFlagIsBigEndian=2,
       kAudioFormatFlagIsSignedInteger=4, kAudioFormatFlagIsNonInterleaved=32,
       kAudioFormatFlagsNativeEndian=0 };
struct CAStreamBasicDescription {
    double mSampleRate;
    UInt32 mFormatID, mFormatFlags, mBytesPerPacket, mFramesPerPacket,
           mBytesPerFrame, mChannelsPerFrame, mBitsPerChannel;
};
struct AUBase {
    bool ValidFormat(AudioUnitScope, AudioUnitElement, const CAStreamBasicDescription&) {
        return false;
    }
};
struct AUHAL : AUBase {
    bool ValidFormat(AudioUnitScope, AudioUnitElement, const CAStreamBasicDescription&);
};
""" + '\n'.join(functions) + """
int main() {
    AUHAL unit;
    CAStreamBasicDescription f = {32000, kAudioFormatLinearPCM, kAudioFormatFlagIsFloat, 8, 1, 8, 2, 32};
    assert(unit.ValidFormat(kAudioUnitScope_Input, 0, f));
    f.mSampleRate = 44100;
    assert(unit.ValidFormat(kAudioUnitScope_Output, 1, f));
    auto invalid = f;
    invalid.mBytesPerPacket = 0;
    assert(!unit.ValidFormat(kAudioUnitScope_Output, 1, invalid));
    invalid = f;
    invalid.mFramesPerPacket = 2;
    assert(!unit.ValidFormat(kAudioUnitScope_Output, 1, invalid));
    f.mBytesPerFrame = 4;
    assert(!unit.ValidFormat(kAudioUnitScope_Output, 1, f));
    f.mBytesPerPacket = 4;
    f.mFormatFlags = 0;
    f.mBitsPerChannel = 16;
    assert(!unit.ValidFormat(kAudioUnitScope_Input, 0, f));
    float samples[] = {-1, 0, 0.5f, 1}, gain = 0.5f, output[4] = {};
    vDSP_vsmul(samples, 1, &gain, output, 1, 4);
    for (int i = 0; i < 4; ++i) assert(output[i] == samples[i] * gain);
}
"""
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'voice'
            subprocess.run(['c++', '-std=c++17', '-x', 'c++', '-', '-o', binary],
                           input=source, text=True, check=True)
            subprocess.run([binary], check=True, timeout=5)

    def test_real_loopback_datagrams(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'datagram'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', HERE / 'datagram.c',
                            '-o', binary], check=True)
            result = subprocess.run([binary], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(suite.passed('datagram', 0, result.stdout))

    def test_response_variants_and_refused_port(self):
        with suite.endpoints() as (success, refused):
            url = urlsplit(success)
            self.assertEqual(url.hostname, '127.0.0.1')
            for encoding in ('gzip', 'deflate', 'utf-8', None, 'gzip'):
                conn = http.client.HTTPConnection(url.hostname, url.port, timeout=3)
                try:
                    conn.request('GET', url.path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader('Content-Encoding'), encoding)
                    self.assertEqual(response.getheader('Set-Cookie'), 'fixture=local; Path=/')
                    data = response.read()
                    if encoding == 'gzip':
                        data = gzip.decompress(data)
                    elif encoding == 'deflate':
                        data = zlib.decompress(data)
                    self.assertEqual(data, b'darling-session-ok')
                finally:
                    conn.close()
            url = urlsplit(refused)
            with self.assertRaises(ConnectionRefusedError):
                socket.create_connection((url.hostname, url.port), timeout=3)

    def test_tls_alert_requires_client_hello(self):
        with suite.tls_alert() as (address, hello):
            url = urlsplit(address)
            context = ssl.create_default_context()
            context.maximum_version = ssl.TLSVersion.TLSv1_2
            self.assertFalse(hello.is_set())
            with socket.create_connection((url.hostname, url.port), timeout=3) as stream:
                with self.assertRaises(ssl.SSLError):
                    context.wrap_socket(stream, server_hostname=url.hostname)
            self.assertTrue(hello.is_set())

    def test_success_requires_each_marker_exactly_once_and_clean_exit(self):
        for name, markers in suite.CHECKS.items():
            with self.subTest(name=name):
                complete = '\n'.join(markers)
                self.assertTrue(suite.passed(name, 0, complete))
                self.assertFalse(suite.passed(name, 1, complete))
                self.assertFalse(suite.passed(name, 0, 'TIMEOUT\n' + complete))
                self.assertFalse(suite.passed(name, 0, complete + '\n' + markers[0]))
                for marker in markers:
                    self.assertFalse(suite.passed(name, 0, complete.replace(marker, '')))

    def test_timeout_only_shuts_down_private_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / 'RuntimeFrameworks').mkdir()
            (output / 'RuntimeLibraries').mkdir()
            (output / 'datagram').touch()
            prefixes = []

            def fake(command, *, env, **kwargs):
                prefix = Path(env['DPREFIX'])
                prefixes.append(prefix)
                self.assertNotEqual(prefix, output)
                self.assertNotIn('DYLD_INSERT_LIBRARIES', env)
                if command == ['darling', 'shutdown']:
                    return subprocess.CompletedProcess(command, 0)
                self.assertEqual(command[:3], ['darling', 'shell', 'env'])
                self.assertFalse(prefix.exists())
                prefix.mkdir()
                raise subprocess.TimeoutExpired(command, kwargs['timeout'])

            with patch.dict(os.environ, DPREFIX=directory, DYLD_INSERT_LIBRARIES='unused'), \
                    patch.object(suite.subprocess, 'run', side_effect=fake):
                with self.assertRaisesRegex(SystemExit, 'Timeout in datagram'):
                    suite.run(output, output)
            self.assertEqual(len(prefixes), 2)
            self.assertEqual(prefixes[0], prefixes[1])
            self.assertFalse(prefixes[0].parent.exists())
            self.assertTrue(output.exists())
