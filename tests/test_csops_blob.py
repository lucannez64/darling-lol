"""csops(CS_OPS_BLOB) returns the process's code signature, as macOS does.

Upstream darling ecc27af9 answered CS_OPS_BLOB with an empty header because
darlingserver did not hand out the signature. The darlingserver queue keeps the
verified SuperBlob and adds cs_copy_signature; libsystem_kernel copies it out.
copy_signature() and put_header() are compiled from the patched csops.c against
a fake RPC.
"""
import shutil
import unittest

import test_runtime_compatibility as sources

CSOPS_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/csops.c'

HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
static const unsigned char superblob[16] = { 0xfa, 0xde, 0x0c, 0xc0, 0, 0, 0, 16, 0, 0, 0, 0 };
static uint64_t have;
static int dserver_rpc_cs_copy_signature(int pid, void* buffer, uint64_t size, uint64_t* length) {
    (void) pid;
    *length = have;
    if (have > size) return -ERANGE;
    memcpy(buffer, superblob, have);
    return 0;
}
static int errno_linux_to_bsd(int e) { return e; }
#define CS_BLOB_HEADER_SIZE 8
PUT_HEADER
COPY_SIGNATURE
int main(void) {
    unsigned char buffer[32];

    have = 16;
    memset(buffer, 0xaa, sizeof(buffer));
    assert(copy_signature(0, buffer, sizeof(buffer)) == 0);
    assert(memcmp(buffer, superblob, 16) == 0 && buffer[16] == 0xaa);

    memset(buffer, 0xaa, sizeof(buffer));
    assert(copy_signature(0, buffer, 8) == -ERANGE);
    assert(buffer[0] == 0 && buffer[3] == 0 && buffer[7] == 16 && buffer[8] == 0xaa);

    have = 0;
    memset(buffer, 0xaa, sizeof(buffer));
    assert(copy_signature(0, buffer, sizeof(buffer)) == 0);
    assert(buffer[0] == 0 && buffer[7] == 0 && buffer[8] == 0xaa);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class CsopsBlobTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c
    patched = sources.CompatibilityChecks.patched

    def test_blob_is_copied_out_like_macos(self):
        source = self.patched('xnu', CSOPS_C)
        harness = HARNESS.replace('PUT_HEADER', sources.function(source, 'put_header'))
        harness = harness.replace('COPY_SIGNATURE', sources.function(source, 'copy_signature'))
        self.run_c(harness)

    def test_blob_operation_asks_darlingserver(self):
        body = sources.function(self.patched('xnu', CSOPS_C), 'csops_common')
        case = body[body.index('case CS_OPS_BLOB:'):body.index('case CS_OPS_IDENTITY:')]
        self.assertIn('return copy_signature(pid, useraddr, usersize);', case)
        self.assertNotIn('put_header(useraddr, 0);', case)

    def test_darlingserver_keeps_and_serves_the_superblob(self):
        rpc = self.patched('darlingserver', 'scripts/generate-rpc-wrappers.py')
        self.assertIn("('cs_copy_signature', [", rpc)
        call = self.patched('darlingserver', 'src/call.cpp')
        handler = call[call.index('void DarlingServer::Call::CsCopySignature::processCall() {'):]
        handler = handler[:handler.index('\n};\n')]
        self.assertIn('image->signature', handler)
        self.assertIn('code = -ERANGE;', handler)
        signing = self.patched('darlingserver', 'src/code-signing.cpp')
        self.assertIn('result.signature.assign(image.signature, image.signature + image.superblob_length);', signing)


if __name__ == '__main__':
    unittest.main()
