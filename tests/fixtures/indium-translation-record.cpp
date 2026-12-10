// Upstream Indium's translation record against what darling-lol's old shader cache had to survive:
// entries written by another translator and damaged files must be translated again, never loaded.
// Compiled with the pinned src/indium/translation-record.cpp, sha256.cpp, cache-files.cpp and
// translation-cache.cpp (tests/test_indium_translation_cache.py).
#include <indium/translation-record.private.hpp>

#include <cstdio>

using namespace Indium;

static int failures = 0;

static void check(bool ok, const char* what) {
	if (!ok) {
		std::printf("FAIL %s\n", what);
		++failures;
	}
}

int main() {
	TranslationCache::Entry entry;
	// the five words of a SPIR-V header: magic, version 1.0, generator, bound 8, schema
	entry.spirv = {0x03, 0x02, 0x23, 0x07, 0x00, 0x00, 0x01, 0x00, 0, 0, 0, 0, 8, 0, 0, 0, 0, 0, 0, 0};
	entry.outputInfo.functionInfos["main0"].type = Iridium::FunctionType::Fragment;

	// the store keys a record by the translator's id and the AIR (TranslationStore::keyFor)
	auto key = Sha256::of("translator-a|air", 16);
	auto otherTranslator = Sha256::of("translator-b|air", 16);
	auto bytes = TranslationRecord::encode(key, entry, 42);

	TranslationCache::Entry out;
	uint64_t nanos = 0;
	check(TranslationRecord::decode(key, bytes.data(), bytes.size(), out, nanos), "a record decodes for its key");
	check(out.spirv == entry.spirv && nanos == 42 && out.outputInfo.functionInfos.count("main0") == 1 &&
		out.outputInfo.functionInfos["main0"].type == Iridium::FunctionType::Fragment,
		"the decoded record is the encoded one");

	check(!TranslationRecord::decode(otherTranslator, bytes.data(), bytes.size(), out, nanos),
		"a record of another translator is translated again");
	auto damaged = bytes;
	damaged.back() ^= 1;
	check(!TranslationRecord::decode(key, damaged.data(), damaged.size(), out, nanos), "a damaged payload is translated again");
	check(!TranslationRecord::decode(key, bytes.data(), bytes.size() - 1, out, nanos), "a truncated record is translated again");
	auto layout = bytes;
	layout[8] ^= 0xff;
	check(!TranslationRecord::decode(key, layout.data(), layout.size(), out, nanos), "another layout version is translated again");

	std::printf("%s\n", failures ? "FAILED" : "PASS");
	return failures ? 1 : 0;
}
