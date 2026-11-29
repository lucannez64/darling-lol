"""Verify the in-memory LC_CODE_SIGNATURE SuperBlob bounds check logic."""
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]

MH_MAGIC_64 = 0xfeedfacf
LC_SEGMENT_64 = 0x19
LC_CODE_SIGNATURE = 0x1d
CSMAGIC_EMBEDDED_SIGNATURE = 0xfade0cc0
CSMAGIC_CODEDIRECTORY = 0xfade0c02
CSSLOT_CODEDIRECTORY = 0


def check_macho_linkedit_codesig(data):
    """Mirror tests/security/probe/inmem_codesig.c on a 64-bit Mach-O byte buffer."""
    if len(data) < 32:
        return 'truncated-header'
    magic = struct.unpack_from('<I', data, 0)[0]
    if magic != MH_MAGIC_64:
        return 'not-macho64'
    ncmds, sizeofcmds = struct.unpack_from('<II', data, 16)
    pos = 32
    cmd_end = 32 + sizeofcmds
    if cmd_end > len(data):
        return 'truncated-load-commands'

    linkedit = None
    codesig = None
    for _ in range(ncmds):
        if pos + 8 > cmd_end:
            return 'truncated-load-commands'
        cmd, cmdsize = struct.unpack_from('<II', data, pos)
        if cmdsize < 8 or pos + cmdsize > cmd_end:
            return 'invalid-cmdsize'
        if cmd == LC_SEGMENT_64 and cmdsize >= 72:
            segname = data[pos + 8:pos + 24].split(b'\0', 1)[0]
            if segname == b'__LINKEDIT':
                linkedit = struct.unpack_from('<QQQQ', data, pos + 24)
        elif cmd == LC_CODE_SIGNATURE and cmdsize >= 16:
            codesig = struct.unpack_from('<II', data, pos + 8)
        pos += cmdsize

    if linkedit is None:
        return 'missing-linkedit'
    if codesig is None or codesig[1] < 12:
        return 'missing-code-signature'

    _vmaddr, vmsize, fileoff, filesize = linkedit
    dataoff, datasize = codesig
    if dataoff < fileoff:
        return 'codesig-before-linkedit'
    rel_off = dataoff - fileoff
    if rel_off + datasize > filesize:
        return 'codesig-exceeds-linkedit-filesize'
    if rel_off + datasize > vmsize:
        return 'codesig-exceeds-linkedit-vmsize'
    if dataoff + datasize > len(data):
        return 'truncated-file'

    sb_magic, sb_len, sb_count = struct.unpack_from('>III', data, dataoff)
    if sb_magic != CSMAGIC_EMBEDDED_SIGNATURE:
        return 'bad-superblob-magic'
    if sb_len < 12 or sb_len > datasize:
        return 'superblob-length-out-of-bounds'
    if sb_count > (sb_len - 12) // 8:
        return 'superblob-count-out-of-bounds'

    for i in range(sb_count):
        slot_type, slot_off = struct.unpack_from('>II', data, dataoff + 12 + i * 8)
        if slot_type == CSSLOT_CODEDIRECTORY:
            if slot_off > sb_len - 8:
                return 'codedirectory-offset-out-of-bounds'
            if struct.unpack_from('>I', data, dataoff + slot_off)[0] != CSMAGIC_CODEDIRECTORY:
                return 'bad-codedirectory-magic'
            return 'ok'
    return 'missing-codedirectory'


def make_synthetic_macho64(*, include_sig=True, vmsize=None, superblob_magic=CSMAGIC_EMBEDDED_SIGNATURE,
                           cd_magic=CSMAGIC_CODEDIRECTORY):
    cd_blob = struct.pack('>II', cd_magic, 8)
    superblob = struct.pack('>IIIII', superblob_magic, 20 + len(cd_blob), 1,
                            CSSLOT_CODEDIRECTORY, 20) + cd_blob
    linkedit_off = 256
    linkedit_filesize = len(superblob)
    linkedit_vmsize = linkedit_filesize if vmsize is None else vmsize

    seg_cmd = struct.pack('<II16sQQQQIIII',
                          LC_SEGMENT_64, 72, b'__LINKEDIT'.ljust(16, b'\0'),
                          0x10000, linkedit_vmsize, linkedit_off, linkedit_filesize,
                          1, 1, 0, 0)
    cmds = seg_cmd
    ncmds = 1
    if include_sig:
        cmds += struct.pack('<IIII', LC_CODE_SIGNATURE, 16, linkedit_off, len(superblob))
        ncmds += 1

    header = struct.pack('<IIIIIIII', MH_MAGIC_64, 0x01000007, 3, 6, ncmds, len(cmds), 0, 0)
    blob = header + cmds
    blob += b'\0' * (linkedit_off - len(blob))
    blob += superblob
    return blob


class InMemCodeSigProbeTests(unittest.TestCase):
    def test_probe_source_exists_and_checks_linkedit_and_superblob(self):
        src = (ROOT / 'tests/security/probe/inmem_codesig.c').read_text()
        for needle in (
            '_dyld_image_count()',
            '_dyld_get_image_header(',
            '_dyld_get_image_vmaddr_slide(',
            '_dyld_get_image_name(',
            '__LINKEDIT',
            'LC_CODE_SIGNATURE',
            '0xfade0cc0u',
            '0xfade0c02u',
        ):
            self.assertIn(needle, src)

    def test_valid_macho_passes(self):
        self.assertEqual('ok', check_macho_linkedit_codesig(make_synthetic_macho64()))

    def test_unsigned_macho_fails(self):
        self.assertEqual('missing-code-signature',
                         check_macho_linkedit_codesig(make_synthetic_macho64(include_sig=False)))

    def test_signature_past_linkedit_vmsize_fails(self):
        self.assertEqual('codesig-exceeds-linkedit-vmsize',
                         check_macho_linkedit_codesig(make_synthetic_macho64(vmsize=8)))

    def test_bad_superblob_and_codedirectory_magic_fail(self):
        self.assertEqual('bad-superblob-magic',
                         check_macho_linkedit_codesig(make_synthetic_macho64(superblob_magic=0x12345678)))
        self.assertEqual('bad-codedirectory-magic',
                         check_macho_linkedit_codesig(make_synthetic_macho64(cd_magic=0x87654321)))


if __name__ == '__main__':
    unittest.main()
