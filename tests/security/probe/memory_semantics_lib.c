/*
 * memory_semantics_lib.c - a tiny dylib that memory_semantics.c loads with
 * dlopen, so the __TEXT cases also run on an image dyld mapped (not only on
 * the main executable, which the kernel or the loader mapped).
 *
 * Build (macOS):  clang -O2 -dynamiclib -o memory_semantics_lib.dylib memory_semantics_lib.c
 *
 * The constant table lands in __TEXT,__const and makes __TEXT span several
 * pages even with 16 KiB pages, so the probe always has a page past the
 * header to work with.
 */

__attribute__((used)) static const unsigned char memory_semantics_lib_pad[65536] = { 1 };

int memory_semantics_lib_marker(void)
{
	return memory_semantics_lib_pad[0] + 41;
}
