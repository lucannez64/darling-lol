"""mldr must map and zero the whole tail of a segment whose vmsize is not page-aligned.

The zero-fill mapping rounded its start down and its size up separately, which
left the segment's last page unmapped whenever vmsize was not page-aligned.
The file mapping also covered its whole last page, so past filesize that page
held whatever followed in the file where the segment must read as zeros (the
start of __bss/__thread_bss), as the XNU loader guarantees. darling-lol
backported upstream darling 7192fa6d; #412: it is in the ecc27af9 pin, so this
reads the file as the darling queue leaves it.
"""
from pathlib import Path
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def new_side(path):
    return patched_text('darling', path)


class SegmentTailTests(unittest.TestCase):
    def setUp(self):
        self.text = new_side('src/startup/mldr/loader.c')

    def test_zero_fill_spans_from_file_end_to_segment_end(self):
        # upstream maps in host pages: the anonymous part starts after the file pages and reaches seg_end
        self.assertIn('size_t file_pages = seg->filesize > 0 ? mldr_page_roundup(seg->filesize, host_ps) : 0;', self.text)
        self.assertIn('uintptr_t bss_addr = seg_addr + file_pages;', self.text)
        self.assertIn('size_t bss_size = mldr_page_roundup(seg_end - (seg_addr + file_pages), host_ps);', self.text)
        self.assertIn('rv = LOADER_MMAP((void*)bss_addr, bss_size, useprot,', self.text)

    def test_file_page_past_filesize_is_zeroed(self):
        start = self.text.index('if (seg->filesize < seg->vmsize)\n')
        block = self.text[start:start + 900]
        self.assertIn('uintptr_t tail = seg_addr + seg->filesize;', block)
        self.assertIn('memset((void*)tail, 0, tail_end - tail);', block)
        self.assertLess(block.index('useprot | PROT_WRITE'), block.index('memset('))


if __name__ == '__main__':
    unittest.main()
