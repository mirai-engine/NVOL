/* ARCHIVED, not used. The cycles a complex value (m x count of them) of each function that archive/rfft_forms.py makes;
 * its header says how to build and run this. User-mode cycles by perf_event_open: 400 calls, the best. Each function goes
 * from one array to another, then in place; the samples are random in [-1, 1], the table is mirai's. */
#define _GNU_SOURCE
#include <linux/perf_event.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>
#include "names.h"
#include "nvol.h"

typedef size_t (*kernel)(uint8_t *, const uint8_t *, const uint8_t *, size_t, size_t);
static const struct { const char *name; kernel f; } forms[] = {
#define X(name) {#name, name},
    ALL
};
static const size_t shapes[][2] = {{64, 8}, {256, 8}, {512, 8}, {256, 16}, {512, 16}, {256, 32}};
enum { SHAPES = sizeof shapes / sizeof *shapes, WORDS = 1 << 16 };
static _Alignas(4096) float source[WORDS], work[WORDS + 512], post[1024];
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
    for (int i = 0; i < WORDS; i++) source[i] = (float)(rand() / (double)RAND_MAX * 2 - 1);
    printf("%-26s", "m x sequences");
    for (int s = 0; s < SHAPES; s++) printf("  %4zu x %-2zu", shapes[s][0], shapes[s][1]);
    puts("");
    for (size_t i = 0; i < sizeof forms / sizeof *forms; i++)
        for (int same = 0; same < 2; same++) {
            printf("%-16s %-9s", forms[i].name, same ? "in place" : "apart");
            for (int s = 0; s < SHAPES; s++) {
                const size_t m = shapes[s][0], count = shapes[s][1];
                for (size_t k = 0; k < m; k++) {
                    post[2 * k] = (float)cos(-M_PI * (double)k / (double)m);
                    post[2 * k + 1] = (float)sin(-M_PI * (double)k / (double)m);
                }
                float *out = same ? work : work + 512;      /* no two arrays at one offset of a page */
                long long least = 1LL << 60;
                for (int r = 0; r < 400; r++) {
                    if (same) memcpy(work, source, (m + 1) * count * 8);
                    const long long start = cycles();
                    forms[i].f((uint8_t *)out, (const uint8_t *)(same ? work : source), (const uint8_t *)post, m, count);
                    const long long t = cycles() - start;
                    if (t < least) least = t;
                }
                printf("  %9.3f", (double)least / (double)(m * count));
            }
            puts("");
        }
}
