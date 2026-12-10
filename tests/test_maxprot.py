"""Maximum-protection and mlock compatibility (libsystem_kernel, dyld, darlingserver).

macOS 15 ground truth (tests/security/probe/memory_semantics.c, x86_64):
lowering the maximum to read-only then asking for write fails, raising it
again fails, the main executable's __TEXT (maxprot r-x) cannot be made
writable, a dyld-loaded dylib's __TEXT can, VM_PROT_COPY gives a private copy
with the full maximum, mlock locks PROT_NONE ranges and spans with a guard
page, and a copy remap of r-x code reports cur r-x / max rwx.

The table logic is compiled out of the patched mman.c and run on the host;
the wiring in the trap, dyld and darlingserver is checked in the patches.
"""
import shutil
import unittest

import test_runtime_compatibility as sources

MMAN_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/mman/mman.c'
TRAPS_C = 'darling/src/libsystem_kernel/emulation/src/xnu_syscall/mach/impl/mach_traps.c'


def table_section(mman):
    start = mman.index('#define DC_MAXPROT_ALL')
    end = mman.index('/* After the maximum is lowered')
    return mman[start:end]


HARNESS = r'''
#include <assert.h>
#include <stdio.h>
#define VARIANT_DYLD 1
struct dc_maxprot_save { unsigned long start, end; int max; };
static unsigned long vm_page_size = 4096;
TABLE

#define R 1
#define W 2
#define X 4
#define P 4096ul

int main(void)
{
    unsigned long a = 0x100000;
    /* Off unless DARLING_ENFORCE_MAX_PROTECTION: nothing is capped. */
    assert(__darling_maxprot_lower(a, 4 * P, R) == 0);
    assert(__darling_maxprot_allows(a, 4 * P, R | W | X));
    __darling_maxprot_init(1);
    /* No entry: everything is allowed. */
    assert(__darling_maxprot_allows(a, 4 * P, R | W | X));

    /* Lowering the maximum to read-only. */
    assert(__darling_maxprot_lower(a, 4 * P, R) == 0);
    assert(__darling_maxprot_allows(a, 4 * P, R));
    assert(!__darling_maxprot_allows(a, 4 * P, R | W));
    assert(!__darling_maxprot_allows(a + P, 1, W)); /* rounding to the page */
    /* Raising it again is refused, lowering further is not. */
    assert(__darling_maxprot_lower(a, 4 * P, R | W) == -1);
    assert(__darling_maxprot_lower(a, P, 0) == 0);
    assert(!__darling_maxprot_allows(a, P, R));
    assert(__darling_maxprot_allows(a + P, P, R));

    /* Forgetting a middle page splits the entry. */
    __darling_maxprot_forget(a + 2 * P, P);
    assert(__darling_maxprot_allows(a + 2 * P, P, R | W | X));
    assert(!__darling_maxprot_allows(a + P, P, W));
    assert(!__darling_maxprot_allows(a + 3 * P, P, W));
    /* A range spanning capped and uncapped pages takes the intersection. */
    assert(!__darling_maxprot_allows(a + P, 2 * P, W));

    /* The loader records the main executable's __TEXT maxprot (r-x). */
    unsigned long text = 0x200000;
    __darling_maxprot_record(text, 8 * P, R | X);
    assert(__darling_maxprot_allows(text, 8 * P, R | X));
    assert(!__darling_maxprot_allows(text, P, R | W));
    assert(!__darling_maxprot_allows(text, P, R | W | X));
    /* get() reports the cap so a VM_PROT_COPY path can save and restore it. */
    assert(__darling_maxprot_get(text, P) == (R | X));
    assert(__darling_maxprot_get(0x900000, P) == (R | W | X)); /* uncapped */

    /* save/forget/load restores each subrange's own cap exactly. A range with
     * a capped page and an uncapped page must come back the same, not with the
     * uncapped page newly capped to the intersection. */
    __darling_maxprot_forget(0, ~0ul >> 1);            /* clean slate */
    struct dc_maxprot_save saved[8];
    unsigned long lo = 0x400000;
    __darling_maxprot_record(lo, P, R | X);            /* page 0 capped R|X */
    assert(__darling_maxprot_allows(lo + P, P, R | W | X)); /* page 1 uncapped */
    int n = __darling_maxprot_save(lo, 2 * P, saved, 8);
    assert(n == 1);
    __darling_maxprot_forget(lo, 2 * P);               /* COPY drops caps... */
    assert(__darling_maxprot_allows(lo, P, R | W | X));
    __darling_maxprot_load(saved, n);                  /* ...failed change restores them */
    assert(!__darling_maxprot_allows(lo, P, R | W));       /* page 0 re-capped... */
    assert(__darling_maxprot_allows(lo, P, R | X));        /* ...to exactly R|X */
    assert(__darling_maxprot_allows(lo + P, P, R | W | X)); /* page 1 still uncapped */
    __darling_maxprot_forget(0, ~0ul >> 1);
    /* Full maximum records nothing. */
    __darling_maxprot_record(0x300000, P, R | W | X);
    assert(__darling_maxprot_allows(0x300000, P, R | W | X));

    /* Unmapping everything clears it. */
    __darling_maxprot_forget(0, ~0ul >> 1);
    assert(__darling_maxprot_allows(a, 4 * P, R | W | X));
    assert(__darling_maxprot_allows(text, 8 * P, R | W | X));
    assert(dc_maxprot_storage.count == 0);

    /* Many disjoint entries stay sorted and checkable. */
    for (unsigned long i = 0; i < 100; i++)
        __darling_maxprot_record(0x1000000 + i * 2 * P, P, R);
    assert(dc_maxprot_storage.count == 100);
    for (int i = 1; i < dc_maxprot_storage.count; i++)
        assert(dc_maxprot_storage.e[i - 1].end <= dc_maxprot_storage.e[i].start);
    assert(!__darling_maxprot_allows(0x1000000 + 10 * 2 * P, P, W));
    assert(__darling_maxprot_allows(0x1000000 + 10 * 2 * P + P, P, W));
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
class MaxProtTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c
    patched = sources.CompatibilityChecks.patched

    def test_table_semantics_match_xnu(self):
        mman = self.patched('xnu', MMAN_C)
        self.run_c(HARNESS.replace('TABLE', table_section(mman)))

    def test_mprotect_mmap_munmap_consult_the_table(self):
        mman = self.patched('xnu', MMAN_C)
        mprotect = mman[mman.index('long sys_mprotect('):]
        mprotect = mprotect[:mprotect.index('\n}\n')]
        self.assertIn('__darling_maxprot_allows(', mprotect)
        self.assertIn('return -EACCES;', mprotect)
        self.assertLess(mprotect.index('__darling_maxprot_allows('), mprotect.index('__NR_mprotect'))
        mmap = mman[mman.index('void* sys_mmap('):]
        self.assertIn('__darling_maxprot_forget((unsigned long) ret, len);', mmap[:mmap.index('\n}\n')])
        munmap = mman[mman.index('long sys_munmap('):]
        self.assertIn('__darling_maxprot_forget((unsigned long) addr, len);', munmap[:munmap.index('\n}\n')])

    def test_mlock_retries_lock_on_fault_only_for_enomem(self):
        mman = self.patched('xnu', MMAN_C)
        mlock = mman[mman.index('long sys_mlock('):]
        mlock = mlock[:mlock.index('\n}\n')]
        self.assertIn('if (ret == -LINUX_ENOMEM)', mlock)
        self.assertIn('LINUX_SYSCALL3(__NR_mlock2, addr, len, LINUX_MLOCK_ONFAULT)', mlock)

    def test_shared_table_is_dyld_s_and_opt_in(self):
        # #412: upstream xnu 31198b9c keeps one table in dyld and enforces it only when dyld saw
        # DARLING_ENFORCE_MAX_PROTECTION (tools/run-riot-client.sh sets it); our own-storage fallback
        # for a dyld without the table is gone with it.
        mman = self.patched('xnu', MMAN_C)
        self.assertIn('"__dyld_get_maxprot_table"', mman)
        self.assertIn('return dc_maxprot_shared && dc_maxprot_shared->enabled ? dc_maxprot_shared : NULL;', mman)

    def test_mach_vm_protect_honours_set_maximum_and_copy(self):
        traps = self.patched('xnu', TRAPS_C)
        body = traps[traps.index('kern_return_t _kernelrpc_mach_vm_protect_trap_impl('):]
        body = body[:body.index('\n}\n')]
        self.assertIn('if (enforce && set_maximum) {', body)
        self.assertIn('return KERN_INVALID_ARGUMENT;', body)  # COPY with set_maximum
        self.assertIn('return KERN_PROTECTION_FAILURE;', body)
        self.assertIn('__darling_maxprot_clamp_current(', body)
        # VM_PROT_COPY drops the caps before mprotect, snapshots them, and
        # restores each subrange's own cap if the change fails.
        self.assertIn('__darling_maxprot_save(address, size, saved_entries', body)
        self.assertIn('__darling_maxprot_forget(address, size);', body)
        self.assertIn('__darling_maxprot_load(saved_entries, saved_count);', body)
        self.assertLess(body.index('__darling_maxprot_forget(address, size);'), body.index('ret = mprotect('))
        self.assertLess(body.index('ret = mprotect('), body.index('__darling_maxprot_load(saved_entries, saved_count);'))
        # set_maximum must not fall through to mprotect with the new maximum
        self.assertLess(body.index('if (enforce && set_maximum) {'), body.index('ret = mprotect('))

    def test_dyld_records_only_the_main_executable(self):
        dyld2 = self.patched('dyld', 'src/dyld2.cpp')
        loaded = dyld2[dyld2.index('static ImageLoaderMachO* instantiateFromLoadedImage('):]
        loaded = loaded[:loaded.index('\n}\n')]
        self.assertIn('darlingRecordSegmentMaxProt();', loaded)
        loader = self.patched('dyld', 'src/ImageLoaderMachO.cpp')
        self.assertEqual(loader.count('darlingRecordSegmentMaxProt'), 1)  # definition only
        record = loader[loader.index('void ImageLoaderMachO::darlingRecordSegmentMaxProt() const'):]
        record = record[:record.index('\n}\n')]
        self.assertIn('if (maxprot == 0 ||', record)  # __PAGEZERO-style segments skipped
        apis = self.patched('dyld', 'src/dyldAPIs.cpp')
        self.assertIn('{"__dyld_get_maxprot_table", (void*)__darling_maxprot_table_pointer }', apis)

    def test_copy_remap_keeps_source_protection(self):
        memory = self.patched('darlingserver', 'duct-tape/src/memory.c')
        remap = memory[memory.index('kern_return_t mach_vm_remap_external('):]
        remap = remap[:remap.index('\n};\n')]
        # One protection over exactly the destination allocation, fall back to rw.
        self.assertIn('dtape_hooks->task_change_protection(target_map->dtape_task->context, addr, dest_pages, linux_prot, false)', remap)
        self.assertIn('*cur_protection = uniform ? src_prot : (VM_PROT_READ | VM_PROT_WRITE);', remap)
        self.assertIn('uniform = false; /* could not tighten', remap)  # failed change -> fallback
        self.assertNotIn('rclol_vmquery', memory)


if __name__ == '__main__':
    unittest.main()
