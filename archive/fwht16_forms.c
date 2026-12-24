/* ARCHIVED, not used. The cycles a transform of each function that archive/fwht16_forms.py makes; its header says how to
 * build and run this. User-mode cycles by perf_event_open, the best of 200 laps. "chained": one vector a call, in place, each
 * call on the result of the last, 64 calls a lap. The others: n vectors a call from one array to another, 16 calls a lap. The
 * first call of each checks the bits against the scalar loop. */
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

typedef size_t (*kernel)(uint8_t *, const uint8_t *, size_t);
static const struct { const char *name; kernel f; } forms[] = {
#define X(name) {#name, name},
    ALL
};
static const size_t counts[] = {1, 2, 4, 16, 128};
enum { COUNTS = sizeof counts / sizeof *counts, MOST = 128 };
static _Alignas(4096) float source[MOST][16], out[MOST + 4][16], want[MOST][16];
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
    for (int i = 0; i < MOST; i++) {
        for (int j = 0; j < 16; j++) want[i][j] = source[i][j] = (float)(rand() / (double)RAND_MAX * 2 - 1);
        for (int half = 1; half < 16; half *= 2)
            for (int j = 0; j < 16; j++)
                if (!(j & half)) {
                    const float x = want[i][j], y = want[i][j + half];
                    want[i][j] = x + y;
                    want[i][j + half] = x - y;
                }
        for (int j = 0; j < 16; j++) want[i][j] *= 0.25f;
    }
    float (*to)[16] = out + 4;                              /* no two arrays at one offset of a page */
    printf("%-16s  %8s", "", "chained");
    for (int k = 0; k < COUNTS; k++) printf("  %4s%4zu", "n =", counts[k]);
    puts("");
    for (size_t i = 0; i < sizeof forms / sizeof *forms; i++) {
        forms[i].f((uint8_t *)to, (const uint8_t *)source, MOST);
        if (memcmp(to, want, sizeof want)) { printf("%s differs\n", forms[i].name); return 1; }
        printf("%-16s", forms[i].name);
        for (int k = -1; k < COUNTS; k++) {
            const int calls = k < 0 ? 64 : 16;
            const size_t n = k < 0 ? 1 : counts[k];
            long long least = 1LL << 60;
            for (int r = 0; r < 200; r++) {
                const long long start = cycles();
                if (k < 0) for (int c = 0; c < calls; c++) forms[i].f((uint8_t *)to, (const uint8_t *)to, 1);
                else for (int c = 0; c < calls; c++) forms[i].f((uint8_t *)to, (const uint8_t *)source, n);
                const long long t = cycles() - start;
                if (t < least) least = t;
            }
            printf("  %8.2f", (double)least / (double)(calls * n));
        }
        puts("");
    }
}
