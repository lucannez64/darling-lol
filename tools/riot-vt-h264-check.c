/* Host check for the VideoToolbox H.264 core: decodes a generated Annex B
 * stream end to end and reports whether hardware (VAAPI) or software decode
 * served the frames. Run through tools/build-riot-vt-h264-check.py, which
 * compiles this file together with the framework's VTH264Core.c against the
 * same host libraries the wrap_elf step maps into the guest. */
#include "VTH264Core.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct result {
    int frames;
    int hardware;
    int width, height;
    double mean_first, mean_last;
    int64_t pts_first, pts_last;
};

static void on_frame(void *ctx, int64_t pts, int width, int height,
                     const uint8_t *y, int y_stride,
                     const uint8_t *uv, int uv_stride, int hardware)
{
    struct result *res = ctx;
    (void) uv;
    (void) uv_stride;
    if (res->frames == 0) {
        res->width = width;
        res->height = height;
        res->pts_first = pts;
        double sum = 0;
        for (int row = 0; row < height; ++row)
            for (int col = 0; col < width; ++col)
                sum += y[(size_t) row * y_stride + col];
        res->mean_first = sum / (width * height);
    }
    res->frames++;
    res->hardware = hardware;
    double sum = 0;
    for (int row = 0; row < height; ++row)
        for (int col = 0; col < width; ++col)
            sum += y[(size_t) row * y_stride + col];
    res->mean_last = sum / (width * height);
    res->pts_last = pts;
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 4) {
        fprintf(stderr, "usage: %s stream.h264 [width height]\n", argv[0]);
        return 2;
    }
    const int want_w = argc >= 4 ? atoi(argv[2]) : 64;
    const int want_h = argc >= 4 ? atoi(argv[3]) : 48;
    FILE *f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 2;
    }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *data = malloc(size > 0 ? (size_t) size : 1);
    if (!data || fread(data, 1, (size_t) size, f) != (size_t) size) {
        fprintf(stderr, "short read\n");
        return 2;
    }
    fclose(f);

    struct rclol_vt_decoder *decoder = NULL;
    int hardware_used = -1;
    enum rclol_vt_status st = rclol_vt_decoder_create(&decoder, &hardware_used);
    if (st != RCLOL_VT_OK) {
        fprintf(stderr, "VT_CHECK create failed: %d\n", (int) st);
        return 3;
    }

    /* One byte-stream submission: the parser splits the access units. */
    struct result res;
    memset(&res, 0, sizeof(res));
    int delivered = rclol_vt_decoder_decode(decoder, data, (size_t) size, 0, on_frame, &res);
    rclol_vt_decoder_destroy(decoder);
    free(data);

    if (delivered < 5) {
        fprintf(stderr, "VT_CHECK too few frames: %d\n", delivered);
        return 5;
    }
    if (res.width != want_w || res.height != want_h) {
        fprintf(stderr, "VT_CHECK dimensions: %dx%d\n", res.width, res.height);
        return 6;
    }
    if (res.hardware != hardware_used) {
        fprintf(stderr, "VT_CHECK hardware flag changed mid-stream\n");
        return 7;
    }
    if (res.mean_first < 16.0 || res.mean_last < 16.0) {
        fprintf(stderr, "VT_CHECK frames too dark: %.1f %.1f\n", res.mean_first, res.mean_last);
        return 8;
    }
    printf("VT_CHECK frames=%d hw=%d %dx%d mean_first=%.1f mean_last=%.1f pts=%lld..%lld\n",
           res.frames, res.hardware, res.width, res.height, res.mean_first, res.mean_last,
           (long long) res.pts_first, (long long) res.pts_last);
    printf("VT_CHECK PASS %s\n", res.hardware ? "hardware" : "software");
    return 0;
}
