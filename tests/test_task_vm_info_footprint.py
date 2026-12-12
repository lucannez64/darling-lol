"""task_info(TASK_VM_INFO) reports a footprint in darlingserver.

The game logs the peak phys_footprint as the "Used" half of "Max Memory = Active/Used";
it was 0 because darlingserver only filled the sizes and resident size. Upstream darlingserver
aca01f82 now reports it (Process::memoryInfo() and task.c's TASK_VM_INFO case); these tests
compile that code from the prepared sources.
"""
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile
import unittest

from test_mach_vm_page_and_region import full_patched_file, patch_section, reconstructed_new_text
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import combined_path, patch_file, patched_text  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]


def added(target):
    return '\n'.join(line[1:] for line in patch_section(target).splitlines()
                     if line.startswith('+') and not line.startswith('+++')) + '\n'


def upstream_file(target):
    """The pinned upstream text of a file the patch does not touch (prepared sources present)."""
    manifest = json.loads((ROOT / 'upstream/manifest.json').read_text())
    comp = next(c for c in manifest['components'] if combined_path(c) == 'patches/darlingserver.patch')
    repo = ROOT / 'build/darling-src' / comp['path']
    return subprocess.check_output(['git', '-C', str(repo), 'show', comp['revision'] + ':' + target], text=True)


def compile_and_run(source, compiler, suffix, flags, args=()):
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / ('check' + suffix)
        file.write_text(source)
        binary = Path(folder) / 'check'
        build = subprocess.run([compiler, *flags, str(file), '-o', str(binary)], capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError(build.stderr)
        result = subprocess.run([str(binary), *args], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        return result.stdout


class TaskVmInfoFootprintTests(unittest.TestCase):
    # #412: upstream darlingserver aca01f82 carries the footprint itself: Process::memoryInfo()
    # (src/process.cpp) reads RssAnon/RssShmem/VmSwap/VmHWM, dtape_hook_task_get_memory_info
    # (src/server.cpp) passes phys_footprint and its peak, and task.c's TASK_VM_INFO case fills
    # them per revision. These tests run against that code.
    def test_patch_wires_the_footprint_hook(self):
        types = patched_text('darlingserver', 'duct-tape/include/darlingserver/duct-tape/types.h')
        self.assertIn('uint64_t phys_footprint;', types)
        self.assertIn('uint64_t phys_footprint_peak;', types)
        server = patched_text('darlingserver', 'src/server.cpp')
        self.assertIn('memory_info->phys_footprint = info.physFootprint;', server)
        self.assertIn('memory_info->phys_footprint_peak = info.physFootprintPeak;', server)
        task = patched_text('darlingserver', 'duct-tape/src/task.c')
        self.assertIn('info->phys_footprint = meminfo.phys_footprint;', task)
        self.assertIn('info->ledger_phys_footprint_peak = (int64_t)meminfo.phys_footprint_peak;', task)

    @unittest.skipUnless(shutil.which('c++'), 'C++ compiler required')
    def test_memory_footprint_reads_proc_status(self):
        signature = 'DarlingServer::Process::MemoryInfo DarlingServer::Process::memoryInfo() const {'
        text = patched_text('darlingserver', 'src/process.cpp')
        start = text.index(signature)
        body = text[start:text.index('\n};\n', start) + 4]
        body = body.replace(signature, 'Process::MemoryInfo Process::memoryInfo() const {')
        source = r'''
#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <system_error>
#include <unistd.h>

struct Process {
	struct MemoryInfo {
		uint64_t virtualSize, residentSize, pageSize, regionCount, residentSizePeak;
		uint64_t internalSize, externalSize, swappedSize, physFootprint, physFootprintPeak;
	};
	pid_t _pid;
	bool dead;
	mutable std::atomic<uint64_t> _residentSizePeak{0}, _physFootprintPeak{0};
	Process(pid_t pid, bool isDead): _pid(pid), dead(isDead) {}
	bool isDead() const { return dead; }
	pid_t statisticsPID() const { return _pid; }
	MemoryInfo memoryInfo() const;
};
''' + body + r'''
static unsigned long long field(pid_t pid, const char* name) {
	FILE* file = fopen(("/proc/" + std::to_string(pid) + "/status").c_str(), "r");
	char line[256];
	unsigned long long value = 0, kib;
	std::string format = std::string(name) + ": %llu kB";
	while (file && fgets(line, sizeof(line), file)) {
		if (sscanf(line, format.c_str(), &kib) == 1) value = kib * 1024;
	}
	if (file) fclose(file);
	return value;
}

// Two samples of a live counter agree to within 8 MiB, far less than the 64 MiB block.
static bool near(unsigned long long a, unsigned long long b) {
	return (a > b ? a - b : b - a) <= (8ull << 20);
}

int main() {
	Process self { getpid(), false };
	std::string block(64 << 20, 'x'); // dirty anonymous memory
	Process::MemoryInfo footprint = self.memoryInfo();
	// The block is resident or, on a host under memory pressure, already swapped out.
	if (footprint.residentSizePeak == 0 || footprint.internalSize + footprint.swappedSize < (64ull << 20)) return 1;
	// field() reads /proc again: a later sample, so the kernel's counters may have moved a little.
	if (!near(footprint.internalSize, field(self._pid, "RssAnon") + field(self._pid, "RssShmem"))) return 2;
	if (!near(footprint.swappedSize, field(self._pid, "VmSwap"))) return 3;
	if (footprint.physFootprint != footprint.internalSize + footprint.swappedSize) return 6;
	if (footprint.physFootprintPeak < footprint.physFootprint) return 7;
	if (block[12345] != 'x') return 4;

	Process gone { getpid(), true };
	try {
		gone.memoryInfo();
		return 5;
	} catch (const std::system_error&) {
	}
	return 0;
}
'''
        compile_and_run(source, 'c++', '.cpp', ['-std=c++17', '-O0', '-Wall', '-Werror'])

    @unittest.skipUnless(shutil.which('cc') and shutil.which('patch'), 'C compiler and patch required')
    def test_task_vm_info_case(self):
        task_c = patched_text('darlingserver', 'duct-tape/src/task.c')
        start = task_c.index('case TASK_VM_INFO:\n')
        end = task_c.index('\n\t\t};', start) + len('\n\t\t};')
        case_body = task_c[start:end]
        header = patched_text('darlingserver', 'duct-tape/xnu/osfmk/mach/task_info.h')
        struct = re.search(r'struct task_vm_info \{.*?#define TASK_VM_INFO_REV0_COUNT[^\n]*\n[^\n]*\n', header, re.S).group(0)
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>

typedef int integer_t;
typedef unsigned int natural_t;
typedef uint64_t mach_vm_size_t;
typedef uint64_t mach_vm_address_t;
typedef unsigned int mach_msg_type_number_t;
typedef int kern_return_t;
typedef int task_flavor_t;
typedef int* task_info_t;
#define KERN_SUCCESS 0
#define KERN_INVALID_ARGUMENT 4
#define TASK_VM_INFO 22
#define TASK_VM_INFO_PURGEABLE 23
#pragma pack(push, 4)
''' + struct + r'''
#pragma pack(pop)
typedef struct {
	uint64_t virtual_size, resident_size, page_size, region_count, resident_size_peak;
	uint64_t internal_size, external_size, swapped_size, phys_footprint, phys_footprint_peak;
} dtape_memory_info_t;
typedef struct { void* context; } dtape_task_t;
static _Bool get_info(void* context, dtape_memory_info_t* info) {
	(void)context;
	info->virtual_size = 1ull << 40;
	info->resident_size = 900ull << 20;
	info->page_size = 4096;
	info->region_count = 0;
	info->resident_size_peak = 1100ull << 20;
	info->internal_size = 700ull << 20;
	info->external_size = 150ull << 20;
	info->swapped_size = 50ull << 20;
	info->phys_footprint = 750ull << 20;
	info->phys_footprint_peak = 800ull << 20;
	return 1;
}
static struct { _Bool (*task_get_memory_info)(void*, dtape_memory_info_t*); } hooks = { get_info };
static typeof(hooks)* dtape_hooks = &hooks;

static kern_return_t run(dtape_task_t* task, task_flavor_t flavor, task_info_t task_info_out, mach_msg_type_number_t* task_info_count) {
	switch (flavor) {
''' + case_body + r'''
	default:
		return KERN_INVALID_ARGUMENT;
	}
}

int main(void) {
	dtape_task_t task = { 0 };
	union { task_vm_info_data_t info; natural_t words[TASK_VM_INFO_COUNT + 8]; } out;

	memset(&out, 0xaa, sizeof(out));
	mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
	assert(run(&task, TASK_VM_INFO, (task_info_t)&out, &count) == KERN_SUCCESS);
	assert(count == TASK_VM_INFO_COUNT);
	assert(out.info.resident_size == 900ull << 20);
	assert(out.info.resident_size_peak == 1100ull << 20);
	assert(out.info.internal == 700ull << 20);
	assert(out.info.external == 150ull << 20);
	/* no compressor on Linux: swapped pages count towards the footprint instead */
	assert(out.info.compressed == 0);
	assert(out.info.phys_footprint == 750ull << 20);
	assert(out.info.ledger_phys_footprint_peak == 800ll << 20);

	/* A rev0 caller has no room for phys_footprint: it must stay untouched. */
	memset(&out, 0xaa, sizeof(out));
	count = TASK_VM_INFO_REV0_COUNT;
	assert(run(&task, TASK_VM_INFO, (task_info_t)&out, &count) == KERN_SUCCESS);
	assert(count == TASK_VM_INFO_REV0_COUNT);
	assert(out.info.internal == 700ull << 20);
	assert(out.info.phys_footprint == 0xaaaaaaaaaaaaaaaaull);
	return 0;
}
'''
        compile_and_run(source, 'cc', '.c', ['-std=gnu11', '-O0', '-Wall', '-Wno-unused-variable'])


if __name__ == '__main__':
    unittest.main()
