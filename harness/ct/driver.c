/* The ct functions of the generated C (or, with -DNVOL_CT_CPP, the C++ header) under valgrind:
 * every input a function takes as secret is marked undefined (poison.c), so memcheck reports a
 * branch, a conditional move or an address computed from it; the results are then checked. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef NVOL_CT_CPP
#  include "nvol.hpp"
using namespace nvol::raw;
extern "C" {
#else
#  include "nvol.h"
#endif
void nvol_ct_secret(const void *p, size_t n);
void nvol_ct_public(const void *p, size_t n);
int nvol_ct_under_valgrind(void);
#ifdef NVOL_CT_CPP
}
#endif

static uint64_t rs = 0x9E3779B97F4A7C15u;
static uint8_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return (uint8_t)rs; }
static int failures;
#define CHECK(c, ...) do { if (!(c)) { failures++; fprintf(stderr, "FAIL " __VA_ARGS__); fputc('\n', stderr); } } while (0)

static uint32_t eq(const uint8_t *a, const uint8_t *b, size_t n) {
    nvol_ct_secret(a, n);
    nvol_ct_secret(b, n);
    uint32_t r = nvol_ct_eq(a, b, n);
    nvol_ct_public(&r, sizeof r);
    nvol_ct_public(a, n);
    nvol_ct_public(b, n);
    return r;
}

int main(void) {
    if (!nvol_ct_under_valgrind()) { fputs("not under valgrind: the check would prove nothing\n", stderr); return 2; }
    static uint8_t a[1100], b[1100], w[1200];
    static const size_t lens[] = {0, 1, 2, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 1024};
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li];
        for (size_t i = 0; i < n; i++) a[i] = b[i] = rnd();
        CHECK(eq(a, b, n) == 1, "ct_eq equal n=%zu", n);
        size_t at[3] = {0, n / 2, n ? n - 1 : 0};
        for (int k = 0; k < 3 && n; k++) {
            uint8_t bit = (uint8_t)(1u << (rnd() & 7));
            b[at[k]] ^= bit;
            CHECK(eq(a, b, n) == 0, "ct_eq differ n=%zu at=%zu", n, at[k]);
            b[at[k]] ^= bit;
        }
        for (size_t off = 0; off < 3; off++) {
            for (size_t i = 0; i < sizeof w; i++) w[i] = (uint8_t)(rnd() | 1);
            nvol_ct_secret(w + 8 + off, n);
            nvol_wipe(w + 8 + off, n);
            size_t bad = 0;
            for (size_t i = 0; i < sizeof w; i++) {
                int inside = i >= 8 + off && i < 8 + off + n;
                if (inside ? w[i] != 0 : w[i] == 0) bad++;
            }
            CHECK(bad == 0, "wipe n=%zu off=%zu: %zu bytes wrong", n, off, bad);
        }
    }
    if (failures) return 1;
    puts("ct functions under valgrind: ok");
    return 0;
}
