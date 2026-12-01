// NVOL's ChaCha20 on Windows (Win64), with bench.c's method (each row the best of 15 runs of
// 20 ms): the builds only Windows has (MASM) next to NASM, GNU as and the generated C, for
// bench-win.sh. No references here (libsodium and ipsec-mb are built in WSL: bench-langs.sh).
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <windows.h>

size_t nvol_chacha20_ietf_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key,
                              const uint8_t *nonce, uint32_t counter);

static uint8_t *src, *dst, key[32], nonce[12];
static size_t len;

static double now(void) {
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart / (double)f.QuadPart;
}

int main(int argc, char **argv) {
    const char *lib = argc > 1 ? argv[1] : "nvol";
    size_t sizes[] = {64, 1024, 16384, 1 << 20};
    src = malloc(1 << 20);
    dst = malloc((1 << 20) + 64);
    for (size_t i = 0; i < (1 << 20); i++) src[i] = (uint8_t)(i * 131 + 7);
    for (int i = 0; i < 32; i++) key[i] = (uint8_t)(i * 7 + 1);
    for (int i = 0; i < 12; i++) nonce[i] = (uint8_t)(i * 3 + 2);
    for (int s = 0; s < 4; s++) {
        len = sizes[s];
        double best = 1e30;
        nvol_chacha20_ietf_xor(dst, src, len, key, nonce, 0);
        for (int r = 0; r < 15; r++) {
            long n = 0;
            double t0 = now(), t;
            do { nvol_chacha20_ietf_xor(dst, src, len, key, nonce, 0); n++; t = now(); } while (t - t0 < 0.02);
            if ((t - t0) / n < best) best = (t - t0) / n;
        }
        printf("%-22s %-12s %8zu %9.1f\n", "chacha20", lib, len, len / best / 1e6);
        fflush(stdout);
    }
    return 0;
}
