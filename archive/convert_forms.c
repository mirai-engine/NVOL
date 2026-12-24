/* ARCHIVED, not used. The cycles a value of each function that archive/convert_forms.py makes; its header says how to build
 * and run this. User-mode cycles by perf_event_open: the best of 200 laps of 16 calls. The batches: 128 rows of 16, then 512 of 64. */
#define _GNU_SOURCE
#include <linux/perf_event.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>
#include "names.h"
#include "nvol.h"

typedef void (*any)(void);
static const struct { const char *name; any f; int kind, batch; } forms[] = {
#define X(name, kind, batch) {#name, (any)name, kind, batch},
    ALL
};
static const size_t shapes[][2] = {{1, 32}, {1, 169}, {1, 1024}, {1, 4096}, {128, 16}, {512, 64}};
enum { SHAPES = sizeof shapes / sizeof *shapes, VALUES = 1 << 15 };
static _Alignas(4096) float source[VALUES + 256], back[VALUES + 512], scales[64 + 768];
static _Alignas(4096) int16_t fixed[VALUES + 1536];
static int counter;

static long long cycles(void) {
    long long v;
    if (read(counter, &v, sizeof v) != sizeof v) exit(3);
    return v;
}

int main(void) {
    struct perf_event_attr a = {.type = PERF_TYPE_HARDWARE, .size = sizeof a, .config = PERF_COUNT_HW_CPU_CYCLES,
                                .exclude_kernel = 1, .exclude_hv = 1};
    counter = (int)syscall(SYS_perf_event_open, &a, 0, -1, -1, 0);
    if (counter < 0) { perror("perf_event_open"); return 1; }
    for (int i = 0; i < VALUES; i++) source[i] = (float)(rand() / (double)RAND_MAX * 2 - 1);
    int16_t *q = fixed + 1024;                              /* no two arrays at one offset of a page */
    float *f = back + 256, *s = scales + 768;
    printf("%-34s", "rows x columns");
    for (int k = 0; k < SHAPES; k++) printf("  %4zu x %-4zu", shapes[k][0], shapes[k][1]);
    puts("");
    for (size_t i = 0; i < sizeof forms / sizeof *forms; i++) {
        printf("%-34s", forms[i].name);
        for (int k = 0; k < SHAPES; k++) {
            const size_t rows = shapes[k][0], count = shapes[k][1], n = rows * count;
            const int batch = forms[i].batch, kind = forms[i].kind;
            if (batch != (k >= 4)) { printf("  %11s", "-"); continue; }
            const float scale = kind == 0 ? 23170.0f : 1 / 23170.0f;
            uint32_t word;
            memcpy(&word, &scale, 4);
            for (int t = 0; t < 64; t++) s[t] = scale;
            for (int j = 0; j < VALUES; j++) q[j] = (int16_t)(source[j] * 23170);
            uint8_t *out = kind == 0 ? (uint8_t *)q : (uint8_t *)f;
            const uint8_t *src = kind == 1 ? (const uint8_t *)q : (const uint8_t *)source, *by = (const uint8_t *)s;
            long long least = 1LL << 60;
            for (int r = 0; r < 200; r++) {
                const long long start = cycles();
                for (int lap = 0; lap < 16; lap++) {
                    if (batch && kind == 2) ((size_t (*)(uint8_t *, const uint8_t *, size_t, size_t))forms[i].f)(out, src, rows, count);
                    else if (batch) ((size_t (*)(uint8_t *, const uint8_t *, const uint8_t *, size_t, size_t))forms[i].f)(out, src, by, rows, count);
                    else if (kind == 2) ((size_t (*)(uint8_t *, const uint8_t *, size_t))forms[i].f)(out, src, n);
                    else ((size_t (*)(uint8_t *, const uint8_t *, uint32_t, size_t))forms[i].f)(out, src, word, n);
                }
                const long long t = cycles() - start;
                if (t < least) least = t;
            }
            printf("  %11.3f", (double)least / (double)(16 * n));
        }
        puts("");
    }
}
