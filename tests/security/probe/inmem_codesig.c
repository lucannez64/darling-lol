/* Read-only probe that walks every loaded Mach-O image via dyld's public
 * _dyld_get_image_header / _dyld_get_image_vmaddr_slide / _dyld_get_image_name
 * APIs and checks that LC_CODE_SIGNATURE lies within mapped __LINKEDIT memory
 * and begins with a valid SuperBlob (0xFADE0CC0) containing a CodeDirectory
 * (0xFADE0C02).
 *
 * No game, client, or account is touched. Build for Darwin x86_64/arm64 and
 * run standalone to verify runtime binary signing integrity in memory.
 */
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define CSMAGIC_EMBEDDED_SIGNATURE 0xfade0cc0u
#define CSMAGIC_CODEDIRECTORY      0xfade0c02u
#define CSSLOT_CODEDIRECTORY       0u

static uint32_t read_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8)  |  (uint32_t)p[3];
}

static const char *check_image(const struct mach_header *mh, intptr_t slide)
{
    if (!mh)
        return "null-header";
    if (mh->magic != MH_MAGIC_64)
        return "not-macho64";

    const struct mach_header_64 *mh64 = (const struct mach_header_64 *)mh;
    const uint8_t *cmd_ptr = (const uint8_t *)(mh64 + 1);
    const uint8_t *cmd_end = cmd_ptr + mh64->sizeofcmds;

    const struct segment_command_64 *linkedit = NULL;
    const struct linkedit_data_command *codesig = NULL;

    for (uint32_t i = 0; i < mh64->ncmds; i++) {
        if (cmd_ptr + sizeof(struct load_command) > cmd_end)
            return "truncated-load-commands";
        const struct load_command *lc = (const struct load_command *)cmd_ptr;
        if (lc->cmdsize < sizeof(struct load_command) || cmd_ptr + lc->cmdsize > cmd_end)
            return "invalid-cmdsize";

        if (lc->cmd == LC_SEGMENT_64 && lc->cmdsize >= sizeof(struct segment_command_64)) {
            const struct segment_command_64 *seg = (const struct segment_command_64 *)cmd_ptr;
            if (strncmp(seg->segname, "__LINKEDIT", 16) == 0)
                linkedit = seg;
        } else if (lc->cmd == LC_CODE_SIGNATURE &&
                   lc->cmdsize >= sizeof(struct linkedit_data_command)) {
            codesig = (const struct linkedit_data_command *)cmd_ptr;
        }
        cmd_ptr += lc->cmdsize;
    }

    if (!linkedit)
        return "missing-linkedit";
    if (!codesig || codesig->datasize < 12)
        return "missing-code-signature";
    if (codesig->dataoff < linkedit->fileoff)
        return "codesig-before-linkedit";

    uint64_t rel_off = (uint64_t)codesig->dataoff - linkedit->fileoff;
    if (rel_off > linkedit->filesize || codesig->datasize > linkedit->filesize - rel_off)
        return "codesig-exceeds-linkedit-filesize";
    if (rel_off > linkedit->vmsize || codesig->datasize > linkedit->vmsize - rel_off)
        return "codesig-exceeds-linkedit-vmsize";

    const uint8_t *sig = (const uint8_t *)(uintptr_t)(linkedit->vmaddr + (uint64_t)slide + rel_off);
    uint32_t magic = read_be32(sig);
    uint32_t length = read_be32(sig + 4);
    uint32_t count = read_be32(sig + 8);
    if (magic != CSMAGIC_EMBEDDED_SIGNATURE)
        return "bad-superblob-magic";
    if (length < 12 || length > codesig->datasize)
        return "superblob-length-out-of-bounds";
    if (count > (length - 12) / 8)
        return "superblob-count-out-of-bounds";

    for (uint32_t i = 0; i < count; i++) {
        uint32_t slot_type = read_be32(sig + 12 + i * 8);
        uint32_t slot_off = read_be32(sig + 16 + i * 8);
        if (slot_type == CSSLOT_CODEDIRECTORY) {
            if (slot_off > length - 8)
                return "codedirectory-offset-out-of-bounds";
            if (read_be32(sig + slot_off) != CSMAGIC_CODEDIRECTORY)
                return "bad-codedirectory-magic";
            return "ok";
        }
    }
    return "missing-codedirectory";
}

int main(void)
{
    uint32_t count = _dyld_image_count();
    uint32_t ok_count = 0;
    uint32_t fail_count = 0;

    printf("{\"image_count\": %u, \"failures\": [\n", count);
    for (uint32_t i = 0; i < count; i++) {
        const struct mach_header *mh = _dyld_get_image_header(i);
        intptr_t slide = _dyld_get_image_vmaddr_slide(i);
        const char *name = _dyld_get_image_name(i);
        const char *status = check_image(mh, slide);
        if (strcmp(status, "ok") == 0) {
            ok_count++;
        } else {
            printf("%s  {\"index\": %u, \"status\": \"%s\", \"path\": \"%s\"}\n",
                   fail_count ? "," : "", i, status, name ? name : "");
            fail_count++;
        }
    }
    printf("], \"ok\": %u, \"failed\": %u}\n", ok_count, fail_count);
    return fail_count == 0 ? 0 : 1;
}
