/* One operation of the NVOL library, N times: for hardware counters (harness/asm/counters.sh)
 * or, with `time`, for a wall-clock timing where there are no counters (Windows, MSVC:
 * harness/asm/wtime.py). The same source is linked against the C library (GCC, Clang, MSVC)
 * or against NVOL's own assembly (the C glue in asm mode plus the kernels object).
 *
 *     bench OP SIZE N PATH [time]
 *     OP: memchr memrchr memchr2 memchr3 count count_parity first_non_ascii memmem memmem2
 *         byteset byteset_not pair teddy; fft fft_q15 (16 transforms of SIZE points, a power
 *         of two up to 1024) conv13 conv13_q15 (a SIZE x SIZE output, a multiple of 16 up to 256);
 *         gs7_relax gs7_residual gs7_apply (a row of SIZE cells, the same sizes); cossin (SIZE angles, a
 *         multiple of 4 up to 65536); mollify27 mollify27_walls (a row of SIZE cells, gs7's sizes: no
 *         wall near, and every term chosen by masks); transpose transpose_back transpose_square (8 rows
 *         of SIZE f32, SIZE rows of 8, SIZE x SIZE; the same sizes); biquad8_3 biquad8_4 biquad8_5 (eight
 *         cascades of 3, 4 and 5 stages over SIZE rows, the same sizes); rfft_split rfft_merge (16
 *         sequences of SIZE points in one array, fft's sizes); shallow_slopes shallow_deep shallow_dry (a row
 *         of SIZE cells: the limited slopes, the velocities with no cell under the threshold, and with all; gs7's
 *         sizes); convert_to convert_from convert_max (SIZE f32 to Q15, back, and their greatest magnitude, gs7's
 *         sizes; with _16, SIZE rows of 16 columns, a scale each); fwht16 (SIZE vectors of 16);
 *         simdjson's (PENDING 37b): json (stage 1 over SIZE / 64 blocks, the state reset each
 *         call), utf8 (nvol_utf8_valid), digits (SIZE / 8 nvol_parse_eight_digits),
 *         copy_and_find (SIZE / 32 steps)
 *     PATH: -1 autodetect, 0 SSE2/SSSE3, 1 AVX2, 2 SSE4.2 without AVX2 (the test hook)
 *     time: run the N calls 9 times and print the best nanoseconds per call
 *     bench arrays: where the transforms' arrays lie within a page of 4 KiB, which has to be the same in the
 *         twins of this program (harness/rust parbench, harness/odin/parbench); parity.sh compares them
 *
 * Every call scans the whole buffer (nothing matches): the kernels' steady state plus their
 * entry and tail at that size. Built with NVOL_TESTING defined. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef NVOL_BENCH_NO_C_HEADER          /* harness/parity/bench_cpp.cpp: the C++ backend */
#include "nvol.h"
#endif

#ifdef _MSC_VER
#  define ALIGNED64 __declspec(align(64))
#  define ALIGNED_PAGE __declspec(align(4096))
#else
#  define ALIGNED64 __attribute__((aligned(64)))
#  define ALIGNED_PAGE __attribute__((aligned(4096)))
#endif
#ifdef _WIN32
#  include <windows.h>
static double now_ns(void) {
    LARGE_INTEGER t, f;
    QueryPerformanceCounter(&t);
    QueryPerformanceFrequency(&f);
    return (double)t.QuadPart * 1e9 / (double)f.QuadPart;
}
#else
#  include <time.h>
static double now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec * 1e9 + (double)t.tv_nsec;
}
#endif

#ifdef NVOL_BENCH_NO_TEST_HOOK
static void nvol_test_set_avx2(int v) { (void)v; }
#else
void nvol_test_set_avx2(int v);
#endif

ALIGNED64 static uint8_t buf[(1 << 20) + 64];
/* simdjson's operations: a JSON record repeated (an escaped quote, two-byte UTF-8, numbers), a
   run of digits, and the outputs */
static const char REC[] = "{\"id\":12345678,\"name\":\"caf\xc3\xa9 \\\"q\\\"\",\"tags\":[\"a\",\"b\"],\"v\":[1.5,2.25,-3e8]}\n";
ALIGNED64 static uint8_t jbuf[(1 << 20) + 64];
ALIGNED64 static uint8_t dbuf[(1 << 20) + 64];
ALIGNED64 static uint8_t jout[4 * ((1 << 20) + 64)];
static uint8_t jstate[NVOL_JSON_STATE_BYTES];
ALIGNED64 static uint8_t spaces[(1 << 20) + 64];
static uint8_t cls[NVOL_BYTESET_CLASS_BYTES], ws[NVOL_BYTESET_CLASS_BYTES];
static uint8_t pair[NVOL_BYTESET_PAIR_BYTES];
static nvol_memmem_finder fin, fin2;
static uint8_t blob[4096];
static nvol_teddy ted;

/* the transforms: zeros (their time does not depend on the data) and a real bit reversal; the gs7
 * and shallow rows: ones (a division by 0 would end early), each array 64 KiB from the next.
 *
 * Every array lies at a fixed place of one block aligned to a page, the same in the Rust and Odin twins: where the arrays
 * lie changes the time (a load at a store's offset in a page of 4 KiB waits for it, a vector across two lines counts
 * twice), and this compares languages. The output starts 3072 bytes into a page and the input at 0; what a loop also
 * reads or writes lies elsewhere in the page. Only gs7's and mollify27's middle rows are not at a multiple of 64. */
enum { WORK = 1 << 19, OUTPUT = WORK + 3072 };
ALIGNED_PAGE static uint8_t block[2 * WORK + 4096];
static uint8_t *const input = block, *const output = block + OUTPUT;
static uint8_t *const taps = block + (7 << 16) + 1024;                       /* the correlations' */
static uint8_t *const reverse = block + (7 << 16) + 2048;                    /* the FFTs': 1024 u32 */
static uint8_t *const walls = block + (3 << 16) + 1024;                      /* mollify27's: a wall near every cell */
static uint8_t *const coeffs = block + 1024;                                 /* biquad8's, and its state */
static uint8_t *const state = block + OUTPUT + (1 << 16) + 3584;
static uint8_t *const mine = block + (1 << 16) + 1024, *const east = block + (2 << 16) + 2048;       /* shallow's second and third input */
static uint8_t *const scales = block + (1 << 16) + 2048;                     /* convert's */

static uint8_t *gs7_at(size_t n) { return input + 4 * (2 * n + 8); }            /* the rows h = n and hm = 2 n around it */
static uint8_t *mollify27_at(size_t n) { return input + 4 * (4 * (n + 2) + 1); }        /* rows of n + 2, slabs of 3 rows */

static int arrays(void) {
    const uint8_t *a[] = {input, output, taps, reverse, walls, coeffs, state, mine, east, scales,
                          gs7_at(16), gs7_at(64), gs7_at(256), mollify27_at(16), mollify27_at(32), mollify27_at(256)};
    for (size_t i = 0; i < sizeof a / sizeof *a; i++) printf("%d%c", (int)((uintptr_t)a[i] % 4096), i + 1 < sizeof a / sizeof *a ? ' ' : '\n');
    return 0;
}

static int is_transform(const char *op) { return !strncmp(op, "fft", 3) || !strncmp(op, "conv13", 6) || !strncmp(op, "gs7", 3) || !strcmp(op, "cossin") || !strncmp(op, "mollify27", 9) || !strncmp(op, "transpose", 9) || !strncmp(op, "biquad8", 7) || !strncmp(op, "rfft", 4) || !strncmp(op, "shallow", 7) || !strncmp(op, "convert", 7) || !strcmp(op, "fwht16"); }

static int transform_size_ok(const char *op, size_t size) {
    if (op[0] == 'f' || op[0] == 'r') return size >= 2 && size <= 1024 && !(size & (size - 1));
    if (!strcmp(op, "cossin")) return size <= WORK / 8 && size % 4 == 0;
    return size >= 16 && size <= 256 && size % 16 == 0;
}

static size_t gs7(char op, size_t n) {
    const uint8_t *at = gs7_at(n), *w = at + (4 << 16);
    if (op == 'l') return nvol_gs7_relax_row_f32(output, at, at + (1 << 16), at + (2 << 16), w, n, n, 2 * n, 1, n);
    if (op == 's') return nvol_gs7_residual_row_f32(output, at, at + (3 << 16), at + (1 << 16), at + (2 << 16), w, n, n, 2 * n, 1, n);
    return nvol_gs7_apply_row_f32(output, at, at + (3 << 16), at + (2 << 16), w, n, n, 2 * n, 1, n);
}

static size_t mollify27(const uint8_t *near_wall, size_t n) {       /* field and solid, zeros */
    const uint8_t *at = mollify27_at(n);
    return nvol_mollify27_row_f32(output, at, at + (1 << 17), near_wall, n + 2, 3 * (n + 2), n);
}

static size_t shallow(char op, size_t n) {
    if (op == 's') return nvol_minmod_slopes_f32(output, input, mine, east, 0x3F800000, 0x3FA66666, n);
    return nvol_shallow_velocity_f32(output, input, mine, op == 'y' ? 0x40000000 : 0x3F000000, n);       /* h^4 = 1 under 2, over 1/2 */
}

static size_t convert(const char *op, size_t n) {
    const uint8_t *src = input;
    if (strstr(op, "_16")) {
        if (op[8] == 't') return nvol_f32_to_q15_batch(output, src, scales, n, 16);
        if (op[8] == 'f') return nvol_q15_to_f32_batch(output, src, scales, n, 16);
        return nvol_max_abs_f32_batch(output, src, n, 16);
    }
    if (op[8] == 't') return nvol_f32_to_q15(output, src, 0x3F800000, n);
    if (op[8] == 'f') return nvol_q15_to_f32(output, src, 0x3F800000, n);
    return nvol_max_abs_f32(output, src, n);
}

static size_t run(const char *op, size_t size, size_t n) {
    volatile size_t sink = 0;
    const uint8_t *h = buf, *e = buf + size;
    size_t i;
    if (!strcmp(op, "memchr"))               for (i = 0; i < n; i++) sink += nvol_memchr('z', h, size);
    else if (!strcmp(op, "memrchr"))         for (i = 0; i < n; i++) sink += nvol_memrchr('z', h, size);
    else if (!strcmp(op, "memchr2"))         for (i = 0; i < n; i++) sink += nvol_memchr2('y', 'z', h, size);
    else if (!strcmp(op, "memchr3"))         for (i = 0; i < n; i++) sink += nvol_memchr3('x', 'y', 'z', h, size);
    else if (!strcmp(op, "count"))           for (i = 0; i < n; i++) sink += nvol_count('a', h, size);
    else if (!strcmp(op, "count_parity"))    for (i = 0; i < n; i++) sink += nvol_count_parity('a', h, size);
    else if (!strcmp(op, "first_non_ascii")) for (i = 0; i < n; i++) sink += nvol_first_non_ascii(h, size);
    else if (!strcmp(op, "memmem"))          for (i = 0; i < n; i++) sink += nvol_memmem_finder_find(&fin, h, size);
    else if (!strcmp(op, "memmem2"))         for (i = 0; i < n; i++) sink += nvol_memmem_finder_find(&fin2, h, size);
    else if (!strcmp(op, "byteset"))         for (i = 0; i < n; i++) sink += (size_t)nvol_find_byteset_raw(cls, h, e);
    else if (!strcmp(op, "byteset_not"))     for (i = 0; i < n; i++) sink += (size_t)nvol_find_not_byteset_raw(ws, spaces, spaces + size);
    else if (!strcmp(op, "pair"))            for (i = 0; i < n; i++) sink += (size_t)nvol_find_byteset_pair_raw(pair, h, e);
    else if (!strcmp(op, "teddy")) {
        nvol_teddy_match m;
        for (i = 0; i < n; i++) sink += (size_t)nvol_teddy_find_in(&ted, h, 0, size, &m);
    } else if (!strcmp(op, "json")) {
        for (i = 0; i < n; i++) {
            memset(jstate, 0, sizeof jstate);
            sink += nvol_json_index_raw(jstate, jbuf, size / 64, 0, jout);
        }
    } else if (!strcmp(op, "utf8")) {
        for (i = 0; i < n; i++) sink += nvol_utf8_valid(jbuf, size);
    } else if (!strcmp(op, "digits")) {
        for (i = 0; i < n; i++)
            for (size_t j = 0; j < size / 8; j++) sink += nvol_parse_eight_digits(dbuf + 8 * j);
    } else if (!strcmp(op, "copy_and_find")) {
        for (i = 0; i < n; i++)
            for (size_t j = 0; j < size / 32; j++) sink += (size_t)nvol_json_copy_and_find(jbuf + 32 * j, jout + 32 * j);
    }
    else if (!strcmp(op, "fft"))        for (i = 0; i < n; i++) sink += nvol_fft_complex_batch(input, size, 16, reverse, output, 0);
    else if (!strcmp(op, "fft_q15"))    for (i = 0; i < n; i++) sink += nvol_fft_complex_batch_q15(input, size, 16, reverse, output, 0);
    else if (!strcmp(op, "conv13"))     for (i = 0; i < n; i++) sink += nvol_conv13_f32(output, input, taps, size, size);
    else if (!strcmp(op, "conv13_q15")) for (i = 0; i < n; i++) sink += nvol_conv13_q15(output, input, taps, size, size);
    else if (!strcmp(op, "cossin"))     for (i = 0; i < n; i++) sink += nvol_cossin_turns(output, input, size);
    else if (!strcmp(op, "mollify27"))  for (i = 0; i < n; i++) sink += mollify27(input, size);
    else if (!strcmp(op, "mollify27_walls")) for (i = 0; i < n; i++) sink += mollify27(walls, size);
    else if (!strcmp(op, "transpose"))  for (i = 0; i < n; i++) sink += nvol_transpose_f32(output, input, size, 8);
    else if (!strcmp(op, "transpose_back")) for (i = 0; i < n; i++) sink += nvol_transpose_f32(output, input, 8, size);
    else if (!strcmp(op, "transpose_square")) for (i = 0; i < n; i++) sink += nvol_transpose_f32(output, input, size, size);
    else if (!strncmp(op, "biquad8_", 8)) for (i = 0; i < n; i++) sink += nvol_biquad8_f32(output, coeffs, state, (size_t)(op[8] - '0'), size);
    else if (!strcmp(op, "rfft_split")) for (i = 0; i < n; i++) sink += nvol_rfft_split_batch(output, output, input, size, 16);
    else if (!strcmp(op, "rfft_merge")) for (i = 0; i < n; i++) sink += nvol_rfft_merge_batch(output, output, input, size, 16);
    else if (!strncmp(op, "shallow_", 8)) for (i = 0; i < n; i++) sink += shallow(op[8] == 's' ? 's' : op[10], size);
    else if (!strncmp(op, "convert_", 8)) for (i = 0; i < n; i++) sink += convert(op, size);
    else if (!strcmp(op, "fwht16"))     for (i = 0; i < n; i++) sink += nvol_fwht16_f32(output, input, size);
    else if (!strncmp(op, "gs7_", 4))   for (i = 0; i < n; i++) sink += gs7(op[6], size);
    else {
        fprintf(stderr, "unknown op %s\n", op);
        exit(2);
    }
    return sink;
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "arrays")) return arrays();
    if (argc != 5 && !(argc == 6 && !strcmp(argv[5], "time"))) {
        fprintf(stderr, "usage: bench OP SIZE N PATH [time]\n");
        return 2;
    }
    const char *op = argv[1];
    size_t size = strtoul(argv[2], 0, 10), n = strtoul(argv[3], 0, 10);
    if (size > (1 << 20) || (is_transform(op) && !transform_size_ok(op, size))) return 2;
    for (size_t i = 0; i < size && !strncmp(op, "fft", 3); i++) {      /* log2(size) bits reversed */
        uint32_t x = 0;
        for (size_t b = 1, r = size >> 1; r; b <<= 1, r >>= 1) if (i & b) x |= (uint32_t)r;
        memcpy(reverse + 4 * i, &x, 4);
    }
    if (!strcmp(op, "mollify27_walls")) memset(walls, 1, 256);
    const float one = 1;       /* not a compound literal: bench_cpp.cpp compiles this as C++ */
    if (!strncmp(op, "gs7", 3) || !strncmp(op, "shallow", 7)) for (size_t i = 0; i < WORK; i += 4) memcpy(input + i, &one, 4);
    nvol_test_set_avx2(atoi(argv[4]));
    for (size_t i = 0; i < sizeof buf; i++) buf[i] = (uint8_t)('a' + i % 8);   /* a..h */
    memset(spaces, ' ', sizeof spaces);
    for (size_t i = 0; i < sizeof jbuf; i++) jbuf[i] = (uint8_t)REC[i % (sizeof REC - 1)];
    for (size_t i = 0; i < sizeof dbuf; i++) dbuf[i] = (uint8_t)('0' + (i * 7 + i / 8) % 10);
    nvol_byteset_init((const uint8_t *)"xyz0", 4, cls);
    nvol_byteset_init((const uint8_t *)" \t\n\r", 4, ws);
    nvol_byteset_pair_init((const uint8_t *)"xy", 2, (const uint8_t *)"q", 1, 0, 1, pair);
    nvol_memmem_finder_init(&fin, (const uint8_t *)"needle12", 8);
    nvol_memmem_finder_init(&fin2, (const uint8_t *)"zq", 2);           /* ugrep's -c zq */
    static const char *pats[] = {"foo", "bar", "quux", "zebra", "xylo", "jump", "wizard", "yoyo"};
    const uint8_t *pp[8];
    size_t pl[8];
    for (int i = 0; i < 8; i++) { pp[i] = (const uint8_t *)pats[i]; pl[i] = strlen(pats[i]); }
    nvol_teddy_blob_write(blob, pp, pl, 8);
    if (!nvol_teddy_build(&ted, blob)) return 3;
    if (argc == 6) {
        double best = 1e300;
        run(op, size, n);                                  /* warm up */
        for (int r = 0; r < 9; r++) {
            double t0 = now_ns();
            run(op, size, n);
            double t = (now_ns() - t0) / (double)n;
            if (t < best) best = t;
        }
        printf("%.2f\n", best);
        return 0;
    }
    return run(op, size, n) == 12345 ? 1 : 0;
}
