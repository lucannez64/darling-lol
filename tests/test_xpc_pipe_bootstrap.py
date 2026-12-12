"""Regressions for direct launchd pipes and Mach-supplied caller identity.

#412: upstream libxpc carries this pipe.m work, so darling-lol no longer patches
it; the checks read src/pipe.m at the submodule revision the pinned Darling
superproject records.
"""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402


def added_pipe():
    return patched_text('libxpc', 'src/pipe.m')


def method(code, signature):
    """An Objective-C method body, from its signature line to the next method."""
    start = code.index(signature)
    end = re.search(r'\n[-+] \(', code[start + 1:])
    return code[start:start + 1 + end.start()] if end else code[start:]


class XPCPipeBootstrapTests(unittest.TestCase):
    def test_bootstrap_destination_uses_the_retained_port_without_checkin(self):
        code = added_pipe()
        branch = re.search(r'if \(MACH_PORT_VALID\((?:bootstrap_)?port\) && port == bootstrap_port\) \{(.*?return self;)',
                           code, re.S)
        self.assertIsNotNone(branch, 'pipes to launchd must not require a connection CHECKIN')
        direct = branch.group(1)
        self.assertIn('this->send_port = port;', direct)
        self.assertIn('this->state = xpc_pipe_state_active;', direct)
        self.assertIn('return self;', direct)
        self.assertNotIn('this->checkin_port = port;', direct)
        self.assertNotIn('xpc_mach_port_create_', direct)

    def test_apple_sync_ipc_override_flag_keeps_its_meaning(self):
        # XPC_PIPE_USE_SYNC_IPC_OVERRIDE is Apple's QoS flag; Libinfo and the
        # syslog shim pass it for ordinary named services that still need the
        # connection handshake, so it must not select the direct mode.
        code = added_pipe()
        self.assertNotRegex(code, r'if\s*\(\s*flags\s*&\s*XPC_PIPE_USE_SYNC_IPC_OVERRIDE')

    def test_only_server_receive_paths_attach_the_kernel_audit_token(self):
        # The two server receive paths (launchd's routines authenticate every
        # request) attach the token; the routine reply path does not, so
        # Libinfo's OpenDirectory reply check sees the same token as before.
        # Upstream attaches xpc_mach_msg_audit_token() (src/util.m), and setAssociatedAuditToken
        # ignores a NULL token (src/dictionary.m), so a message without an audit trailer keeps none.
        code = added_pipe()
        attach = '[dict setAssociatedAuditToken: xpc_mach_msg_audit_token(header)];'
        self.assertEqual(code.count('setAssociatedAuditToken'), 2)
        self.assertIn(attach, method(code, '+ (int)receiveWithPort:'))
        self.assertIn(attach, method(code, '+ (int)tryReceiveWithPort:'))
        routine = method(code, '- (int)sendMessage: (XPC_CLASS(dictionary)*)contents withSynchronousReply:')
        self.assertIn('*reply = [dict retain];', routine)
        self.assertNotIn('setAssociatedAuditToken', routine)

    def test_audit_trailer_validation_and_alignment(self):
        helper = re.search(r'audit_token_t\* xpc_mach_msg_audit_token\([^)]*\) \{.*?\n\}',
                           patched_text('libxpc', 'src/util.m'), re.S)
        self.assertIsNotNone(helper, 'pipe messages must retain their Mach audit trailer')
        compiler = shutil.which('cc')
        if not compiler:
            self.skipTest('C compiler required')
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef struct { uint32_t val[8]; } audit_token_t;
typedef struct { uint32_t msgh_size; uint32_t padding; } mach_msg_header_t;
typedef struct { uint32_t msgh_trailer_type, msgh_trailer_size; } mach_msg_trailer_t;
typedef struct { mach_msg_trailer_t head; audit_token_t msgh_audit; } mach_msg_audit_trailer_t;
#define MACH_MSG_TRAILER_FORMAT_0 0
#define round_msg(size) (((size) + 3) & ~3)
#define pipe_audit_token xpc_mach_msg_audit_token
/* HELPER */
int main(void) {
    union { uint64_t alignment; unsigned char bytes[128]; } storage;
    memset(&storage, 0, sizeof(storage));
    mach_msg_header_t *header = (void *)storage.bytes;
    header->msgh_size = sizeof(*header) + 1;
    mach_msg_audit_trailer_t *trailer = (void *)(storage.bytes + round_msg(header->msgh_size));
    trailer->head.msgh_trailer_type = MACH_MSG_TRAILER_FORMAT_0;
    trailer->head.msgh_trailer_size = sizeof(*trailer);
    trailer->msgh_audit.val[5] = 5;
    assert(pipe_audit_token(header) == &trailer->msgh_audit);
    assert(pipe_audit_token(header)->val[5] == 5);
    trailer->head.msgh_trailer_size = sizeof(*trailer) - 1;
    assert(pipe_audit_token(header) == NULL);
    trailer->head.msgh_trailer_size = sizeof(*trailer);
    trailer->head.msgh_trailer_type = 99;
    assert(pipe_audit_token(header) == NULL);
    return 0;
}
'''.replace('/* HELPER */', helper.group(0))
        with tempfile.TemporaryDirectory(prefix='xpc-pipe-audit-') as folder:
            source, binary = Path(folder) / 'check.c', Path(folder) / 'check'
            source.write_text(harness)
            result = subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror',
                                     str(source), '-o', str(binary)], capture_output=True,
                                    text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
