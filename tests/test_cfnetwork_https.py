"""CFNetwork must be able to load an https URL through NSURLSession.

Four defects made such loads fail or crash: the stream offered at most TLS 1.0, a
Set-Cookie header without a Domain attribute dereferenced NULL, transport errors left
NSURLSession outside NSURLErrorDomain where callers cannot classify them, and a body
with a Content-Encoding other than gzip/deflate (for example "utf-8") was failed as
undecodable.

#412: upstream cfnetwork carries all four fixes, so darling-lol no longer
patches it. The checks read the files at the submodule revision the pinned
Darling superproject records. Upstream rewrote two of the paths: NSURLSession
now runs on libcurl and maps transport errors in src/URL/NSURLSessionCurlErrors.m,
and cookies are parsed into properties whose domain falls back to the origin host.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def source(path):
    return [line.strip() for line in patched_text('cfnetwork', path).splitlines()]


def text(path):
    return patched_text('cfnetwork', path)


class CFNetworkHTTPS(unittest.TestCase):
    def test_connect_starts_before_run_loop_registration(self):
        # Scheduling the socket first let its callbacks run on another run loop before the
        # connection attempt had started.
        code = text('src/Stream/CFSocketStream.c')
        connect = code[code.index('_SocketStreamConnect_NoLock(_CFSocketStreamContext* ctxt, CFDataRef address) {'):]
        connect = connect[:connect.index('\n}\n')]
        self.assertEqual(connect.count('_CFTypeScheduleOnMultipleRunLoops('), 1)
        self.assertLess(connect.index('CFSocketConnectToAddress('),
                        connect.index('_CFTypeScheduleOnMultipleRunLoops('))

    def test_negotiated_streams_offer_tls12(self):
        lines = source('src/Stream/CFSocketStream.c')
        self.assertTrue(any('SSLSetProtocolVersionMax(security, kTLSProtocol12)' in line for line in lines))
        self.assertTrue(any('SSLSetProtocolVersionMin(security, kTLSProtocol1)' in line for line in lines))

    def test_cookie_without_domain_does_not_copy_null(self):
        code = text('src/Cookies/CFHTTPCookie.c')
        create = code[code.index('// The domain comes from the Domain property, or else from the host of OriginURL.'):]
        self.assertIn('domain = _CFHTTPCookieCopyHostOfURL(url);', create)
        self.assertRegex(create, r'if \(domain == NULL\) \{\s*return NULL;')
        self.assertIn('if (cookie != NULL) {', source('src/Cookies/CFHTTPCookie.c'))

    def test_transport_errors_use_nsurlerrordomain(self):
        mapping = text('src/URL/NSURLSessionCurlErrors.m')
        for curl, code in (('CURLE_COULDNT_CONNECT', 'NSURLErrorCannotConnectToHost'),
                           ('CURLE_COULDNT_RESOLVE_HOST', 'NSURLErrorCannotFindHost'),
                           ('CURLE_OPERATION_TIMEDOUT', 'NSURLErrorTimedOut'),
                           ('CURLE_PEER_FAILED_VERIFICATION', 'NSURLErrorServerCertificateUntrusted')):
            self.assertRegex(mapping, curl + r':\s*(?:case \w+:\s*)*(?:return ' + code + r'|//)', curl)
        self.assertIn('NSURLErrorSecureConnectionFailed', mapping)
        self.assertIn('[NSError errorWithDomain:NSURLErrorDomain code:code userInfo:info]',
                      text('src/URL/NSCFURLSession.m'))

    def test_unknown_content_encoding_is_passed_through(self):
        lines = source('src/URL/CFURLConnection.c')
        self.assertIn('if (connection->contentEncoding == kContentEncodingGZIP ||', lines)
        self.assertIn('connection->contentEncoding == kContentEncodingDeflate) {', lines)

    def test_inflate_uses_the_connection_stream(self):
        lines = source('src/URL/CFURLConnection.c')
        self.assertIn('z_stream *zStream = connection->zStream;', lines)
        self.assertIn('status = inflate(zStream, Z_BLOCK);', lines)
        self.assertIn('CFDataIncreaseLength(outputData, halfLength > 0 ? halfLength : 1);', lines)

    def test_darling_lol_no_longer_patches_cfnetwork(self):
        manifest = json.loads((ROOT / 'upstream/manifest.json').read_text())
        self.assertFalse(any(c.get('path', '').endswith('/cfnetwork') for c in manifest['components']))
        self.assertFalse((ROOT / 'patches/cfnetwork.patch').exists())


if __name__ == '__main__':
    unittest.main()
