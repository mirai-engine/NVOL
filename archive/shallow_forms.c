/* ARCHIVED, not used. The cycles a cell of each function that archive/shallow_forms.py makes, beside mirai's scalar
 * loops; its header says how to build and run this. User-mode cycles by perf_event_open, over 256 rows drawn apart, in
 * another order at each pass, so that no branch is learnt from the pass before: the median of 201 passes. Every form is checked
 * against the scalar loop's bits first. The slopes: neighbours whose differences agree in sign half of the time. The
 * velocity: no cell dry; dry from some cell of the row on; dry at both ends, as a row across a round vessel; one cell in
 * 7 at random. */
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

typedef size_t (*slopes)(uint8_t *, const uint8_t *, const uint8_t *, const uint8_t *, uint32_t, uint32_t, size_t);
typedef size_t (*velocity)(uint8_t *, const uint8_t *, const uint8_t *, uint32_t, size_t);
enum { ROWS = 256, N = 32 };
static _Alignas(4096) float west[ROWS * N + 256], mine[ROWS * N + 512], east[ROWS * N + 768], out[ROWS * N + 1024], want[ROWS * N];
static int counter;

static uint32_t bits(float x) { uint32_t u; memcpy(&u, &x, 4); return u; }
static float real(uint32_t u) { float x; memcpy(&x, &u, 4); return x; }
static float draw(void) { return (float)(rand() / (double)RAND_MAX * 2 - 1); }
static float least(float a, float b) { return a < b ? a : b; }
static float most(float a, float b) { return a > b ? a : b; }

__attribute__((noinline, optimize("no-tree-vectorize")))
static size_t scalar_slopes(uint8_t *o, const uint8_t *pw, const uint8_t *pm, const uint8_t *pe, uint32_t udx, uint32_t ut, size_t n) {
    const float *w = (const float *)pw, *m = (const float *)pm, *e = (const float *)pe, dx = real(udx), t = real(ut);
    for (size_t i = 0; i < n; i++) {
        const float a = t * ((m[i] - w[i]) / dx), b = (e[i] - w[i]) / (2 * dx), c = t * ((e[i] - m[i]) / dx);
        ((float *)o)[i] = a > 0 && b > 0 && c > 0 ? least(least(a, b), c) : a < 0 && b < 0 && c < 0 ? most(most(a, b), c) : 0;
    }
    return 0;
}

__attribute__((noinline, optimize("no-tree-vectorize")))
static size_t scalar_velocity(uint8_t *o, const uint8_t *ph, const uint8_t *pq, uint32_t ue, size_t n) {
    const float *h = (const float *)ph, *q = (const float *)pq, eps = real(ue);
    for (size_t i = 0; i < n; i++) {
        const float h4 = h[i] * h[i] * h[i] * h[i];
        ((float *)o)[i] = h4 >= eps ? q[i] / h[i] : 1.41421356f * h[i] * q[i] / sqrtf(h4 + eps);
    }
    return 0;
}

static long long cycles(void) {
    long long v;
    if (read(counter, &v, sizeof v) != sizeof v) exit(3);
    return v;
}

static int by_time(const void *a, const void *b) {
    const long long x = *(const long long *)a, y = *(const long long *)b;
    return (x > y) - (x < y);
}
#define TIME(call) do { static long long times[201]; int order[ROWS]; \
        for (int k = 0; k < ROWS; k++) order[k] = k; \
        for (int r = 0; r < 201; r++) { \
            for (int k = ROWS - 1; k > 0; k--) { const int j = rand() % (k + 1), o = order[k]; order[k] = order[j]; order[j] = o; } \
            const long long start = cycles(); \
            for (int i = 0; i < ROWS; i++) { const int k = order[i]; call; } \
            times[r] = cycles() - start; } \
        qsort(times, 201, sizeof *times, by_time); \
        printf("  %8.3f%s", (double)times[100] / (ROWS * N), memcmp(out, want, sizeof want) ? " WRONG" : ""); } while (0)
#define AT(a) ((uint8_t *)((a) + k * N))

static void time_slopes(const char *name, slopes f) {
    const uint32_t dx = bits(0.2f / 32), theta = bits(1.3f);
    if (f == scalar_slopes) for (int k = 0; k < ROWS; k++) f(AT(want), AT(west), AT(mine), AT(east), dx, theta, N);
    printf("%-24s", name);
    TIME(f(AT(out), AT(west), AT(mine), AT(east), dx, theta, N));
    puts("");
}

int main(void) {
    struct perf_event_attr a = {.type = PERF_TYPE_HARDWARE, .size = sizeof a, .config = PERF_COUNT_HW_CPU_CYCLES,
                                .exclude_kernel = 1, .exclude_hv = 1};
    counter = (int)syscall(SYS_perf_event_open, &a, 0, -1, -1, 0);
    if (counter < 0) { perror("perf_event_open"); return 1; }
    for (int i = 0; i < ROWS * N; i++) {
        west[i] = 0.001f * draw();
        mine[i] = west[i] + 0.001f * draw();
        east[i] = mine[i] + 0.001f * draw();
    }
    puts("cycles a cell, rows of 32");
    time_slopes("scalar (mirai)", scalar_slopes);
#define X(name) time_slopes(#name, name);
    SLOPES
#undef X
    static const struct { const char *name; velocity f; } forms[] = {{"scalar (mirai)", scalar_velocity},
#define X(name) {#name, name},
        VELOCITY
    };
    puts("                          no dry   a shore  the ends    1 in 7  1 row in 8 with a shore");
    const uint32_t eps = bits(1e-4f * 1e-4f * 1e-4f * 1e-4f);
    for (size_t v = 0; v < sizeof forms / sizeof *forms; v++) {
        printf("%-24s", forms[v].name);
        for (int data = 0; data < 5; data++) {
            srand(7);
            for (int k = 0; k < ROWS; k++) {
                const int shore = rand() % N, wall = 16 - (int)sqrt(256 - (k % 32 - 15.5) * (k % 32 - 15.5));
                for (int i = 0; i < N; i++) {
                    const int dry = data == 1 ? i >= shore : data == 2 ? i < wall || i >= N - wall : data == 3 ? rand() % 7 == 0 : data == 4 && k % 8 == 0 && i >= shore;
                    west[k * N + i] = dry ? (rand() % 2 ? 0 : 5e-5f * (1 + draw())) : 0.015f + 0.005f * draw();
                    mine[k * N + i] = dry ? 1e-6f * draw() : 0.001f * draw();
                }
            }
            for (int k = 0; k < ROWS; k++) scalar_velocity(AT(want), AT(west), AT(mine), eps, N);
            TIME(forms[v].f(AT(out), AT(west), AT(mine), eps, N));
        }
        puts("");
    }
}
