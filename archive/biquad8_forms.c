/* ARCHIVED, not used. The cycles a row of each function that archive/biquad8_forms.py makes; its header says how to
 * build and run this. User-mode cycles by perf_event_open: 400 tries of 16 calls, the best, the copy that
 * puts the samples back each call timed alone and taken off. The coefficients are peaks, stable; the samples are
 * random in [-1, 1]. */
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

typedef size_t (*kernel)(uint8_t *, const uint8_t *, uint8_t *, size_t, size_t);
static const struct { const char *name; kernel f; int stages; } forms[] = {
#define X(name, n) {#name, name, n},
    ALL
};
static _Alignas(64) float x[256 * 8], source[256 * 8], coeffs[8 * 40], state[8 * 16];
static int counter;

static long long cycles(void) {
    long long v;
    if (read(counter, &v, sizeof v) != sizeof v) exit(3);
    return v;
}

static long long best(kernel f, int stages, size_t frames) {
    long long least = 1LL << 60;
    for (int r = 0; r < 400; r++) {
        memset(state, 0, sizeof state);
        const long long start = cycles();
        for (int i = 0; i < 16; i++) {
            memcpy(x, source, frames * 32);
            __asm__ volatile("" : : : "memory");        /* or Clang drops the copy that is timed alone */
            if (f) f((uint8_t *)x, (const uint8_t *)coeffs, (uint8_t *)state, (size_t)stages, frames);
        }
        const long long t = cycles() - start;
        if (t < least) least = t;
    }
    return least;
}

int main(int argc, char **argv) {
    struct perf_event_attr a = {.type = PERF_TYPE_HARDWARE, .size = sizeof a, .config = PERF_COUNT_HW_CPU_CYCLES,
                                .exclude_kernel = 1, .exclude_hv = 1};
    const size_t frames = argc > 1 ? strtoul(argv[1], 0, 10) : 256;
    if (frames < 5 || frames > 256) return 2;
    counter = (int)syscall(SYS_perf_event_open, &a, 0, -1, -1, 0);
    if (counter < 0) { perror("perf_event_open"); return 1; }
    for (int i = 0; i < 256 * 8; i++) source[i] = (float)(rand() / (double)RAND_MAX * 2 - 1);
    for (int k = 0; k < 8; k++)
        for (int f = 0; f < 8; f++) {
            const double w = 2 * M_PI * (0.01 + 0.02 * (f + 3 * (k % 5))), g = pow(10, ((f % 5) - 2.5) / 40);
            const double alpha = sin(w) / 1.6, n = 1 + alpha / g;
            const double c[5] = {(1 + alpha * g) / n, -2 * cos(w) / n, (1 - alpha * g) / n, -2 * cos(w) / n, (1 - alpha / g) / n};
            for (int i = 0; i < 5; i++) coeffs[40 * k + 8 * i + f] = (float)c[i];
        }
    const long long copies = best(0, 0, frames);
    for (size_t i = 0; i < sizeof forms / sizeof *forms; i++)
        printf("%-20s %6.2f\n", forms[i].name, (double)(best(forms[i].f, forms[i].stages, frames) - copies) / 16 / (double)frames);
}
