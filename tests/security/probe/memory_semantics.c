/*
 * memory_semantics.c - how protection, locking and VM calls answer on memory
 * the probe owns.
 *
 * Companion of self_view.c, which records what region queries return. This
 * probe records what the calls that change or pin memory return: mprotect,
 * mlock, vm_protect / mach_vm_protect (including the maximum protection),
 * mach_vm_read / read_overwrite / write / remap / page_info, on an anonymous
 * mapping it creates and on its own __TEXT. Every protection it changes is put
 * back at once; it never writes to code. It reads nothing of other processes,
 * prints no path, host or user identifier, and writes nothing but stdout.
 *
 * The same file runs on a real Mac and, unchanged, inside Darling, so the two
 * JSON outputs can be diffed: any case where the return code or errno differs
 * is a place where the compatibility layer answers differently from XNU.
 *
 * Build (macOS):  clang -O2 -Wall -Wextra -o memory_semantics memory_semantics.c
 *                 (add -arch x86_64 for the Intel slice, also run under Rosetta)
 * Darling:        tools/run-memory-semantics.py
 * Output:         one JSON object; "cases" holds one entry per call, in order.
 */

#include <sys/types.h>
#include <sys/mman.h>
#include <sys/resource.h>

#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>

static int first_case = 1;

static void begin_case_raw(const char *name)
{
	printf("%s\n    {\"case\": \"%s\"", first_case ? "" : ",", name);
	first_case = 0;
}

static void end_case(void)
{
	printf("}");
}

/* A POSIX call: return value and errno. */
static void posix_case_raw(const char *name, int rc, int err)
{
	begin_case_raw(name);
	printf(", \"rc\": %d, \"errno\": %d", rc, rc == 0 ? 0 : err);
	end_case();
}

/* A Mach call: kern_return_t. */
static void mach_case_raw(const char *name, kern_return_t kr)
{
	begin_case_raw(name);
	printf(", \"kr\": %d", kr);
	end_case();
}

/* Process-wide cases keep plain names; the per-image __TEXT cases further
 * down redefine these to add the image prefix. */
#define begin_case(name) begin_case_raw(name)
#define posix_case(name, rc, err) posix_case_raw(name, rc, err)
#define mach_case(name, kr) mach_case_raw(name, kr)

static const char *arch_name(void)
{
#if defined(__x86_64__)
	return "x86_64";
#elif defined(__arm64__) || defined(__aarch64__)
	return "arm64";
#else
	return "other";
#endif
}

static void rlimit_case(void)
{
	struct rlimit rl;
	int rc = getrlimit(RLIMIT_MEMLOCK, &rl);
	int err = errno;
	begin_case("getrlimit_memlock");
	if (rc == 0)
		printf(", \"rc\": 0, \"cur_infinite\": %d, \"max_infinite\": %d, \"cur\": %llu, \"max\": %llu",
		       rl.rlim_cur == RLIM_INFINITY, rl.rlim_max == RLIM_INFINITY,
		       (unsigned long long)rl.rlim_cur, (unsigned long long)rl.rlim_max);
	else
		printf(", \"rc\": %d, \"errno\": %d", rc, err);
	end_case();
}

/* mprotect / mlock on an anonymous mapping of four pages. */
static void anon_cases(size_t page)
{
	size_t len = 4 * page;
	char *r = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
	if (r == MAP_FAILED) {
		posix_case("anon_mmap", -1, errno);
		return;
	}
	memset(r, 1, len);
	int rc;

	rc = mlock(r, page);
	posix_case("mlock_rw_one_page", rc, errno);
	if (rc == 0) munlock(r, page);

	rc = mlock(r + 1, 10);
	posix_case("mlock_unaligned_start", rc, errno);
	if (rc == 0) munlock(r + 1, 10);

	rc = mlock(r, 0);
	posix_case("mlock_len0", rc, errno);

	rc = mprotect(r, len, PROT_NONE);
	posix_case("mprotect_anon_none", rc, errno);
	rc = mlock(r, len);
	posix_case("mlock_on_prot_none", rc, errno);
	if (rc == 0) munlock(r, len);
	rc = mprotect(r, len, PROT_READ | PROT_WRITE);
	posix_case("mprotect_anon_restore_rw", rc, errno);

	rc = mprotect(r + page, page, PROT_NONE);
	posix_case("mprotect_guard_page", rc, errno);
	rc = mlock(r, len);
	posix_case("mlock_span_with_guard_page", rc, errno);
	if (rc == 0) munlock(r, len);
	mprotect(r + page, page, PROT_READ | PROT_WRITE);

	rc = mprotect(r + 1, page, PROT_READ | PROT_WRITE);
	posix_case("mprotect_unaligned", rc, errno);
	rc = mprotect(r, 0, PROT_READ);
	posix_case("mprotect_len0", rc, errno);
	rc = mprotect(r, page, PROT_READ | PROT_EXEC);
	posix_case("mprotect_anon_rx", rc, errno);
	mprotect(r, page, PROT_READ | PROT_WRITE);

	/* A range that was mapped and is no longer. */
	munmap(r + 3 * page, page);
	rc = mprotect(r + 3 * page, page, PROT_READ);
	posix_case("mprotect_unmapped", rc, errno);
	rc = mlock(r + 3 * page, page);
	posix_case("mlock_unmapped", rc, errno);
	rc = mprotect(r + 2 * page, 2 * page, PROT_READ);
	posix_case("mprotect_partly_unmapped", rc, errno);
	mprotect(r + 2 * page, page, PROT_READ | PROT_WRITE);

	/* Maximum protection: lower it to read-only, then ask for write. */
	kern_return_t kr;
	kr = mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)r, page, TRUE, VM_PROT_READ);
	mach_case("mach_vm_protect_set_max_r", kr);
	kr = mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)r, page, FALSE,
	                     VM_PROT_READ | VM_PROT_WRITE);
	mach_case("mach_vm_protect_rw_above_max", kr);
	kr = mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)r, page, TRUE,
	                     VM_PROT_READ | VM_PROT_WRITE);
	mach_case("mach_vm_protect_raise_max", kr);
	rc = mprotect(r, page, PROT_READ | PROT_WRITE);
	posix_case("mprotect_rw_after_max_r", rc, errno);

	kr = vm_protect(mach_task_self(), (vm_address_t)r + page, page, TRUE, VM_PROT_READ);
	mach_case("vm_protect_set_max_r", kr);
	kr = vm_protect(mach_task_self(), (vm_address_t)r + page, page, FALSE, VM_PROT_READ | VM_PROT_WRITE);
	mach_case("vm_protect_rw_above_max", kr);

	/* Page info of a resident and of a never-touched page. */
	vm_page_info_basic_data_t info;
	mach_msg_type_number_t count = VM_PAGE_INFO_BASIC_COUNT;
	memset(&info, 0, sizeof(info));
	kr = mach_vm_page_info(mach_task_self(), (mach_vm_address_t)(uintptr_t)(r + 2 * page),
	                       VM_PAGE_INFO_BASIC, (vm_page_info_t)&info, &count);
	begin_case("mach_vm_page_info_anon_resident");
	printf(", \"kr\": %d, \"disposition\": \"0x%x\"", kr, info.disposition);
	end_case();

	char *fresh = mmap(NULL, page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
	if (fresh != MAP_FAILED) {
		count = VM_PAGE_INFO_BASIC_COUNT;
		memset(&info, 0, sizeof(info));
		kr = mach_vm_page_info(mach_task_self(), (mach_vm_address_t)(uintptr_t)fresh,
		                       VM_PAGE_INFO_BASIC, (vm_page_info_t)&info, &count);
		begin_case("mach_vm_page_info_anon_untouched");
		printf(", \"kr\": %d, \"disposition\": \"0x%x\"", kr, info.disposition);
		end_case();

		kr = mach_vm_write(mach_task_self(), (mach_vm_address_t)(uintptr_t)fresh,
		                   (vm_offset_t)(r + 2 * page), (mach_msg_type_number_t)page);
		mach_case("mach_vm_write_anon", kr);
		munmap(fresh, page);
	}

	munmap(r, 3 * page);

	/* A locked span larger than the 8 MiB default Linux limit. */
	size_t big = 32u << 20;
	char *b = mmap(NULL, big, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
	if (b != MAP_FAILED) {
		rc = mlock(b, big);
		posix_case("mlock_32mib", rc, errno);
		if (rc == 0) munlock(b, big);
		munmap(b, big);
	}
}

/* Case names are "<image>_<case>" ("main_" for the executable, "dylib_" for
 * the dlopen'ed test library) so both images can be told apart in the diff. */
static char case_prefix[16] = "main";
static char case_name_buf[96];
static const char *cn(const char *name)
{
	snprintf(case_name_buf, sizeof(case_name_buf), "%s_%s", case_prefix, name);
	return case_name_buf;
}
#undef begin_case
#undef posix_case
#undef mach_case
#define begin_case(name) begin_case_raw(cn(name))
#define posix_case(name, rc, err) posix_case_raw(cn(name), rc, err)
#define mach_case(name, kr) mach_case_raw(cn(name), kr)

/* Keeps the main executable's __TEXT several pages long even with 16 KiB
 * pages, so there is always a page past the header to test. */
__attribute__((used)) static const unsigned char memory_semantics_text_pad[65536] = { 1 };

/* Calls on an image's __TEXT. Nothing is written to it. */
static void text_cases(size_t page, const struct mach_header *mh)
{
	unsigned long size = 0;
#ifdef __LP64__
	uint8_t *text = getsegmentdata((const struct mach_header_64 *)mh, "__TEXT", &size);
#else
	uint8_t *text = getsegmentdata(mh, "__TEXT", &size);
#endif
	begin_case("text_segment");
	printf(", \"found\": %d, \"pages\": %lu", text != NULL, text ? size / page : 0);
	end_case();
	if (!text || size < 2 * page)
		return;

	int rc;
	kern_return_t kr;

	rc = mlock(text, size);
	posix_case("mlock_text", rc, errno);
	if (rc == 0) munlock(text, size);

	rc = mprotect(text, size, PROT_READ | PROT_EXEC);
	posix_case("mprotect_text_rx_unchanged", rc, errno);

	/* The header page holds no code, so taking access away from it briefly
	 * is safe; access is restored before anything else runs. */
	rc = mprotect(text, page, PROT_NONE);
	int none_errno = errno;
	int back = 0, back_errno = 0;
	if (rc == 0) {
		/* Restore before printing: printing may bind a symbol lazily. */
		back = mprotect(text, page, PROT_READ | PROT_EXEC);
		back_errno = errno;
	}
	posix_case("mprotect_text_header_none", rc, none_errno);
	if (rc == 0)
		posix_case("mprotect_text_header_restore", back, back_errno);
	rc = mprotect(text, page, PROT_READ);
	posix_case("mprotect_text_header_r", rc, errno);
	mprotect(text, page, PROT_READ | PROT_EXEC);

	/* Asking for write on signed code: XNU's maximum protection for __TEXT
	 * is r-x. The protection is put back at once; nothing is written. */
	rc = mprotect(text, page, PROT_READ | PROT_WRITE | PROT_EXEC);
	posix_case("mprotect_text_rwx", rc, errno);
	if (rc == 0) mprotect(text, page, PROT_READ | PROT_EXEC);
	rc = mprotect(text, page, PROT_READ | PROT_WRITE);
	posix_case("mprotect_text_rw", rc, errno);
	if (rc == 0) mprotect(text, page, PROT_READ | PROT_EXEC);

	kr = mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, page, FALSE,
	                     VM_PROT_READ | VM_PROT_WRITE | VM_PROT_EXECUTE);
	mach_case("mach_vm_protect_text_rwx", kr);
	if (kr == KERN_SUCCESS)
		mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, page, FALSE,
		                VM_PROT_READ | VM_PROT_EXECUTE);
	kr = mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, page, FALSE,
	                     VM_PROT_READ | VM_PROT_WRITE | VM_PROT_EXECUTE | VM_PROT_COPY);
	mach_case("mach_vm_protect_text_rwx_copy", kr);
	if (kr == KERN_SUCCESS)
		mach_vm_protect(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, page, FALSE,
		                VM_PROT_READ | VM_PROT_EXECUTE);

	vm_offset_t data = 0;
	mach_msg_type_number_t data_count = 0;
	kr = mach_vm_read(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, page, &data, &data_count);
	begin_case("mach_vm_read_text");
	printf(", \"kr\": %d, \"count\": %u, \"equal\": %d", kr, data_count,
	       kr == KERN_SUCCESS && data_count == page && memcmp((void *)data, text, page) == 0);
	end_case();
	if (kr == KERN_SUCCESS)
		vm_deallocate(mach_task_self(), data, data_count);

	static uint8_t buffer[1 << 16];
	mach_vm_size_t got = 0;
	size_t want = page <= sizeof(buffer) ? page : sizeof(buffer);
	kr = mach_vm_read_overwrite(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, want,
	                            (mach_vm_address_t)(uintptr_t)buffer, &got);
	begin_case("mach_vm_read_overwrite_text");
	printf(", \"kr\": %d, \"size\": %llu, \"equal\": %d", kr, (unsigned long long)got,
	       kr == KERN_SUCCESS && memcmp(buffer, text, want) == 0);
	end_case();

	vm_page_info_basic_data_t info;
	mach_msg_type_number_t count = VM_PAGE_INFO_BASIC_COUNT;
	memset(&info, 0, sizeof(info));
	kr = mach_vm_page_info(mach_task_self(), (mach_vm_address_t)(uintptr_t)text, VM_PAGE_INFO_BASIC,
	                       (vm_page_info_t)&info, &count);
	begin_case("mach_vm_page_info_text");
	/* Only the flag bits: the object id and offset vary per run. */
	printf(", \"kr\": %d, \"disposition\": \"0x%x\"", kr, info.disposition);
	end_case();

	mach_vm_address_t copy = 0;
	vm_prot_t cur = 0, max = 0;
	kr = mach_vm_remap(mach_task_self(), &copy, page, 0, VM_FLAGS_ANYWHERE, mach_task_self(),
	                   (mach_vm_address_t)(uintptr_t)text, TRUE, &cur, &max, VM_INHERIT_NONE);
	begin_case("mach_vm_remap_text_copy");
	printf(", \"kr\": %d", kr);
	if (kr == KERN_SUCCESS)
		printf(", \"cur_prot\": %d, \"max_prot\": %d, \"equal\": %d", cur, max,
		       memcmp((void *)(uintptr_t)copy, text, page) == 0);
	end_case();
	if (kr == KERN_SUCCESS)
		mach_vm_deallocate(mach_task_self(), copy, page);

	copy = 0;
	cur = 0;
	max = 0;
	kr = mach_vm_remap(mach_task_self(), &copy, page, 0, VM_FLAGS_ANYWHERE, mach_task_self(),
	                   (mach_vm_address_t)(uintptr_t)text, FALSE, &cur, &max, VM_INHERIT_NONE);
	begin_case("mach_vm_remap_text_share");
	printf(", \"kr\": %d", kr);
	if (kr == KERN_SUCCESS)
		printf(", \"cur_prot\": %d, \"max_prot\": %d", cur, max);
	end_case();
	if (kr == KERN_SUCCESS)
		mach_vm_deallocate(mach_task_self(), copy, page);
}

int main(int argc, char **argv)
{
	size_t page = (size_t)getpagesize();
	printf("{\n  \"probe\": \"memory_semantics\",\n  \"version\": 2,\n");
	printf("  \"arch\": \"%s\",\n  \"page_size\": %zu,\n  \"vm_page_size\": %lu,\n",
	       arch_name(), page, (unsigned long)vm_page_size);
	printf("  \"cases\": [");
	rlimit_case();
	anon_cases(page);

	strcpy(case_prefix, "main");
	text_cases(page, _dyld_get_image_header(0));

	/* argv[1]: path of memory_semantics_lib.dylib, loaded by dyld. */
	if (argc > 1) {
		strcpy(case_prefix, "dylib");
		void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
		void *marker = lib ? dlsym(lib, "memory_semantics_lib_marker") : NULL;
		Dl_info info;
		int found = marker && dladdr(marker, &info) && info.dli_fbase;
		begin_case("loaded");
		printf(", \"found\": %d", found);
		end_case();
		if (found)
			text_cases(page, (const struct mach_header *)info.dli_fbase);
	}
	printf("\n  ]\n}\n");
	return 0;
}
