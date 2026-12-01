// Phase C (docs/CRYPTO_SIMD_INVENTORY.md): single-buffer throughput of libsodium, intel-ipsec-mb
// and BLAKE3 on this machine, built by setup.sh. Each row is the best of 15 runs; a run repeats
// the operation until 20 ms have passed. Columns: op, library, size, MB/s (10^6 bytes per
// second), cycles per byte at the TSC rate. ipsec-mb rows for CTR, ChaCha20 and Poly1305 go
// through the job API (one submit and flush per call: it has no direct API for them).
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <x86intrin.h>
#include <sodium.h>
#include <intel-ipsec-mb.h>
#include "blake3.h"

static uint8_t *src, *dst;
static uint8_t key[32], nonce[24], tag[32];
static size_t len;
static IMB_MGR *mgr;
static double tsc_ghz;

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

typedef void (*op_fn)(void);

static void row(const char *op, const char *lib, op_fn f) {
    double best = 1e30;
    f();
    for (int r = 0; r < 15; r++) {
        long n = 0; double t0 = now(), t;
        do { f(); n++; t = now(); } while (t - t0 < 0.02);
        double per = (t - t0) / n;
        if (per < best) best = per;
    }
    printf("%-22s %-10s %8zu %9.1f %7.3f\n", op, lib, len, len / best / 1e6, best * tsc_ghz * 1e9 / len);
    fflush(stdout);
}

// ---- libsodium
static void s_chacha20(void) { crypto_stream_chacha20_ietf_xor(dst, src, len, nonce, key); }
static void s_poly1305(void) { crypto_onetimeauth_poly1305(tag, src, len, key); }
static void s_chachapoly(void) { unsigned long long ml; crypto_aead_chacha20poly1305_ietf_encrypt_detached(dst, tag, &ml, src, len, NULL, 0, NULL, nonce, key); }
static void s_xchachapoly(void) { unsigned long long ml; crypto_aead_xchacha20poly1305_ietf_encrypt_detached(dst, tag, &ml, src, len, NULL, 0, NULL, nonce, key); }
static crypto_aead_aes256gcm_state gcm_st;
static void s_gcm256(void) { unsigned long long ml; crypto_aead_aes256gcm_encrypt_detached_afternm(dst, tag, &ml, src, len, NULL, 0, NULL, nonce, &gcm_st); }
static void s_aegis128l(void) { unsigned long long ml; crypto_aead_aegis128l_encrypt_detached(dst, tag, &ml, src, len, NULL, 0, NULL, nonce, key); }
static void s_aegis256(void) { unsigned long long ml; crypto_aead_aegis256_encrypt_detached(dst, tag, &ml, src, len, NULL, 0, NULL, nonce, key); }

// ---- intel-ipsec-mb
static struct gcm_key_data gk128, gk256;
static struct gcm_context_data gctx;
static DECLARE_ALIGNED(uint32_t ek128[4 * 15], 16);
static DECLARE_ALIGNED(uint32_t dk128[4 * 15], 16);
static DECLARE_ALIGNED(uint32_t ek256[4 * 15], 16);
static DECLARE_ALIGNED(uint32_t dk256[4 * 15], 16);
static void i_gcm128(void) { IMB_AES128_GCM_ENC(mgr, &gk128, &gctx, dst, src, len, nonce, NULL, 0, tag, 16); }
static void i_gcm256(void) { IMB_AES256_GCM_ENC(mgr, &gk256, &gctx, dst, src, len, nonce, NULL, 0, tag, 16); }
static struct chacha20_poly1305_context_data cctx;
static void i_chachapoly(void) {
    IMB_CHACHA20_POLY1305_INIT(mgr, key, &cctx, nonce, NULL, 0);
    IMB_CHACHA20_POLY1305_ENC_UPDATE(mgr, key, &cctx, dst, src, len);
    IMB_CHACHA20_POLY1305_ENC_FINALIZE(mgr, &cctx, tag, 16);
}
static void job_run(IMB_CIPHER_MODE cm, IMB_HASH_ALG ha, const void *ek, uint64_t klen, uint64_t ivlen) {
    IMB_JOB *j = IMB_GET_NEXT_JOB(mgr);
    memset(j, 0, sizeof *j);
    j->cipher_mode = cm; j->hash_alg = ha;
    j->cipher_direction = IMB_DIR_ENCRYPT; j->chain_order = IMB_ORDER_CIPHER_HASH;
    j->src = src; j->dst = dst;
    j->enc_keys = ek; j->dec_keys = ek; j->key_len_in_bytes = klen;
    j->iv = nonce; j->iv_len_in_bytes = ivlen;
    if (cm != IMB_CIPHER_NULL) j->msg_len_to_cipher_in_bytes = len;
    if (ha == IMB_AUTH_POLY1305) {
        j->u.POLY1305._key = key; j->msg_len_to_hash_in_bytes = len;
        j->auth_tag_output = tag; j->auth_tag_output_len_in_bytes = 16;
    }
    j = IMB_SUBMIT_JOB(mgr);
    while (j == NULL) j = IMB_FLUSH_JOB(mgr);
    if (j->status != IMB_STATUS_COMPLETED) { fprintf(stderr, "ipsec-mb job failed: %d\n", j->status); exit(1); }
}
static void i_ctr128(void) { job_run(IMB_CIPHER_CNTR, IMB_AUTH_NULL, ek128, 16, 16); }
static void i_ctr256(void) { job_run(IMB_CIPHER_CNTR, IMB_AUTH_NULL, ek256, 32, 16); }
static void i_chacha20(void) { job_run(IMB_CIPHER_CHACHA20, IMB_AUTH_NULL, key, 32, 12); }
static void i_poly1305(void) { job_run(IMB_CIPHER_NULL, IMB_AUTH_POLY1305, NULL, 0, 0); }

// ---- BLAKE3
static void b_blake3(void) { blake3_hasher h; blake3_hasher_init(&h); blake3_hasher_update(&h, src, len); blake3_hasher_finalize(&h, tag, 32); }
static void s_blake2b(void) { crypto_generichash(tag, 32, src, len, NULL, 0); }
static void s_xchacha20(void) { crypto_stream_xchacha20_xor(dst, src, len, nonce, key); }

// ---- NVOL (bench-nvol.sh: -DNVOL_LIB="nvol-c" with the generated C, or "nvol-asm" with NVOL's
// assembly and its C glue; bench-langs.sh: -DNVOL_PROTOS with every language's ChaCha20 and
// XChaCha20, Poly1305 and the two AEADs' encrypt, exported as C symbols)
#ifdef NVOL_LIB
#ifdef NVOL_PROTOS
size_t nvol_chacha20_ietf_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key,
                              const uint8_t *nonce, uint32_t counter);
size_t nvol_xchacha20_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key,
                          const uint8_t *nonce, uint64_t counter);
size_t nvol_poly1305(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key);
size_t nvol_chacha20_poly1305_ietf_encrypt(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen,
                                           const uint8_t *ad, size_t adlen, const uint8_t *nonce,
                                           const uint8_t *key);
size_t nvol_xchacha20_poly1305_ietf_encrypt(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen,
                                            const uint8_t *ad, size_t adlen, const uint8_t *nonce,
                                            const uint8_t *key);
#else
#include "nvol.h"
static void n_chacha12(void) { nvol_chacha_ietf_xor(dst, src, len, key, nonce, 0, 12); }
static void n_chacha8(void) { nvol_chacha_ietf_xor(dst, src, len, key, nonce, 0, 8); }
#endif
static void n_chacha20(void) { nvol_chacha20_ietf_xor(dst, src, len, key, nonce, 0); }
static void n_xchacha20(void) { nvol_xchacha20_xor(dst, src, len, key, nonce, 0); }
static void n_poly1305(void) { nvol_poly1305(tag, src, len, key); }
static void n_chachapoly(void) { nvol_chacha20_poly1305_ietf_encrypt(dst, tag, src, len, NULL, 0, nonce, key); }
static void n_xchachapoly(void) { nvol_xchacha20_poly1305_ietf_encrypt(dst, tag, src, len, NULL, 0, nonce, key); }
#endif

int main(int argc, char **argv) {
    if (sodium_init() < 0) return 1;
    { double t0 = now(); uint64_t c0 = __rdtsc(); while (now() - t0 < 0.2) {} tsc_ghz = (__rdtsc() - c0) / (now() - t0) / 1e9; }
    mgr = alloc_mb_mgr(0);
    IMB_ARCH arch;
    init_mb_mgr_auto(mgr, &arch);
    const char *an[] = {"none", "sse", "avx2", "avx512", "avx10"};
    printf("# TSC %.3f GHz; ipsec-mb arch %d (%s), %s; libsodium %s; BLAKE3 %s\n", tsc_ghz, (int)arch,
           arch < 5 ? an[arch] : "?", imb_get_version_str(), sodium_version_string(), blake3_version());
    printf("# aes256gcm available in libsodium: %d\n", crypto_aead_aes256gcm_is_available());
    printf("%-22s %-10s %8s %9s %7s\n", "op", "lib", "bytes", "MB/s", "cyc/B");
    for (int i = 0; i < 32; i++) key[i] = i * 7 + 1;
    for (int i = 0; i < 24; i++) nonce[i] = i * 3 + 2;
    crypto_aead_aes256gcm_beforenm(&gcm_st, key);
    IMB_AES128_GCM_PRE(mgr, key, &gk128);
    IMB_AES256_GCM_PRE(mgr, key, &gk256);
    IMB_AES_KEYEXP_128(mgr, key, ek128, dk128);
    IMB_AES_KEYEXP_256(mgr, key, ek256, dk256);
    size_t sizes[] = {64, 1024, 16384, 1 << 20};
    src = aligned_alloc(64, 1 << 20); dst = aligned_alloc(64, (1 << 20) + 64);
    for (size_t i = 0; i < (1 << 20); i++) src[i] = (uint8_t)(i * 131 + 7);
    const char *only = argc > 1 ? argv[1] : "";
    for (int s = 0; s < 4; s++) {
        len = sizes[s];
#define ROW(op, lib, f) if (!*only || strstr(op, only)) row(op, lib, f)
        ROW("chacha20", "libsodium", s_chacha20);
        ROW("chacha20", "ipsec-mb", i_chacha20);
        ROW("xchacha20", "libsodium", s_xchacha20);
#ifdef NVOL_LIB
        ROW("chacha20", NVOL_LIB, n_chacha20);
        ROW("xchacha20", NVOL_LIB, n_xchacha20);
#ifndef NVOL_PROTOS
        ROW("chacha12", NVOL_LIB, n_chacha12);
        ROW("chacha8", NVOL_LIB, n_chacha8);
#endif
#endif
        ROW("poly1305", "libsodium", s_poly1305);
        ROW("poly1305", "ipsec-mb", i_poly1305);
#ifdef NVOL_LIB
        ROW("poly1305", NVOL_LIB, n_poly1305);
#endif
        ROW("chacha20-poly1305", "libsodium", s_chachapoly);
        ROW("chacha20-poly1305", "ipsec-mb", i_chachapoly);
        ROW("xchacha20-poly1305", "libsodium", s_xchachapoly);
#ifdef NVOL_LIB
        ROW("chacha20-poly1305", NVOL_LIB, n_chachapoly);
        ROW("xchacha20-poly1305", NVOL_LIB, n_xchachapoly);
#endif
        ROW("aes128-ctr", "ipsec-mb", i_ctr128);
        ROW("aes256-ctr", "ipsec-mb", i_ctr256);
        ROW("aes128-gcm", "ipsec-mb", i_gcm128);
        ROW("aes256-gcm", "libsodium", s_gcm256);
        ROW("aes256-gcm", "ipsec-mb", i_gcm256);
        ROW("aegis128l", "libsodium", s_aegis128l);
        ROW("aegis256", "libsodium", s_aegis256);
        ROW("blake3", "BLAKE3", b_blake3);
        ROW("blake2b (context)", "libsodium", s_blake2b);
    }
    free_mb_mgr(mgr);
    return 0;
}
