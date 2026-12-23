/* The ct functions of the generated C (or, with -DNVOL_CT_CPP, the C++ header) under valgrind:
 * every input a function takes as secret is marked undefined (poison.c), so memcheck reports a
 * branch or an address computed from it (a conditional move is not reported: its result just
 * becomes undefined); the results are then checked. */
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
#if defined(NVOL_TESTING) && !defined(NVOL_CT_CPP)
void nvol_test_set_avx2(int v);     /* the generated C's test hook (the C++ header declares its own) */
#endif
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

/* ChaCha (nvol/kernels/chacha.py): the key, the seed and the message secret. Each function run
 * twice gives the message back; the deterministic stream is the IETF stream of zeros under the
 * nonce "LibsodiumDRG"; RFC 8439 A.1 #1 (zero key and nonce, counter 0) gives its key stream. */
static void chacha_cases(void) {
    static const size_t lens[] = {0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031};
    static uint8_t key[32], nonce[24], m[1100], c[1100], d[1100], z[1100], sub[32];
    static const uint8_t a11[8] = {0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90};
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li];
        for (size_t i = 0; i < 32; i++) key[i] = rnd();
        for (size_t i = 0; i < 24; i++) nonce[i] = rnd();
        for (size_t i = 0; i < n; i++) m[i] = rnd();
        nvol_ct_secret(key, 32);
        nvol_ct_secret(m, n);
        for (int f = 0; f < 11; f++) {
            static const uint32_t R[3] = {8, 12, 20};
            uint32_t r = R[f % 3];
            for (int pass = 0; pass < 2; pass++) {
                const uint8_t *in = pass ? c : m;
                uint8_t *out = pass ? d : c;
                uint64_t c64 = 0xFFFFFFFEu;          /* crosses 2^32: the carry into word 13 */
                switch (f) {
                case 0: case 1: case 2: nvol_chacha_ietf_xor(out, in, n, key, nonce, 9, r); break;
                case 3: case 4: case 5: nvol_chacha_xor(out, in, n, key, nonce, c64, r); break;
                case 6: nvol_chacha20_ietf_xor(out, in, n, key, nonce, 1); break;
                case 7: nvol_chacha20_xor(out, in, n, key, nonce, c64); break;
                case 8: nvol_xchacha20_xor(out, in, n, key, nonce, c64); break;
                case 9: nvol_xchacha20_xor(out, in, n, key, nonce, 0); break;
                default: nvol_chacha20_xor(out, in, n, key, nonce, 0); break;
                }
            }
            nvol_ct_public(d, n);
            nvol_ct_public(m, n);
            CHECK(!memcmp(d, m, n), "chacha function %d n=%zu: no round trip", f, n);
            nvol_ct_secret(m, n);
        }
        nvol_hchacha20(sub, key, nonce);
        nvol_random_deterministic(d, n, key);
        memset(z, 0, n);
        nvol_chacha20_ietf_xor(c, z, n, key, (const uint8_t *)"LibsodiumDRG", 0);
        nvol_ct_public(c, n);
        nvol_ct_public(d, n);
        CHECK(!memcmp(c, d, n), "random_deterministic n=%zu", n);
        nvol_ct_public(key, 32);
        nvol_ct_public(m, n);
    }
    memset(key, 0, 32);
    memset(nonce, 0, 12);
    memset(z, 0, 64);
    nvol_ct_secret(key, 32);
    nvol_chacha20_ietf_xor(c, z, 64, key, nonce, 0);
    nvol_ct_public(c, 64);
    CHECK(!memcmp(c, a11, 8), "chacha20 RFC 8439 A.1 #1");
}

/* Salsa20 (nvol/kernels/salsa.py): the key and the message secret. Each function run twice
 * gives the message back; XSalsa20 equals Salsa20 under HSalsa20's subkey; the Salsa20
 * specification's section 9 example (key 1..16, 201..216; n = 101..116) gives its expansion. */
static void salsa_cases(void) {
    static const size_t lens[] = {0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031};
    static uint8_t key[32], nonce[24], m[1100], c[1100], d[1100], z[1100], sub[32];
    static const uint8_t spec[8] = {0x45, 0x25, 0x44, 0x27, 0x29, 0x0f, 0x6b, 0xc1};
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li];
        for (size_t i = 0; i < 32; i++) key[i] = rnd();
        for (size_t i = 0; i < 24; i++) nonce[i] = rnd();
        for (size_t i = 0; i < n; i++) m[i] = rnd();
        nvol_ct_secret(key, 32);
        nvol_ct_secret(m, n);
        for (int f = 0; f < 8; f++) {
            static const uint32_t R[3] = {8, 12, 20};
            for (int pass = 0; pass < 2; pass++) {
                const uint8_t *in = pass ? c : m;
                uint8_t *out = pass ? d : c;
                uint64_t c64 = 0xFFFFFFFEu;          /* crosses 2^32: the carry into word 9 */
                switch (f) {
                case 0: case 1: case 2: nvol_salsa_xor(out, in, n, key, nonce, c64, R[f]); break;
                case 3: nvol_salsa20_xor(out, in, n, key, nonce, c64); break;
                case 4: nvol_salsa2012_xor(out, in, n, key, nonce, 0); break;
                case 5: nvol_salsa208_xor(out, in, n, key, nonce, 1); break;
                case 6: nvol_xsalsa20_xor(out, in, n, key, nonce, c64); break;
                default: nvol_xsalsa20_xor(out, in, n, key, nonce, 0); break;
                }
            }
            nvol_ct_public(d, n);
            nvol_ct_public(m, n);
            CHECK(!memcmp(d, m, n), "salsa function %d n=%zu: no round trip", f, n);
            nvol_ct_secret(m, n);
        }
        memset(z, 0, n);
        nvol_hsalsa20(sub, key, nonce);
        nvol_salsa20_xor(c, z, n, sub, nonce + 16, 0);
        nvol_xsalsa20_xor(d, z, n, key, nonce, 0);
        nvol_ct_public(c, n);
        nvol_ct_public(d, n);
        CHECK(!memcmp(c, d, n), "xsalsa20 n=%zu: not salsa20 under hsalsa20", n);
        nvol_ct_public(key, 32);
        nvol_ct_public(sub, 32);
        nvol_ct_public(m, n);
    }
    for (int i = 0; i < 16; i++) { key[i] = (uint8_t)(1 + i); key[16 + i] = (uint8_t)(201 + i); nonce[i] = (uint8_t)(101 + i); }
    memset(z, 0, 64);
    nvol_ct_secret(key, 32);
    uint64_t ctr = 0;
    for (int i = 7; i >= 0; i--) ctr = ctr << 8 | nonce[8 + i];
    nvol_salsa20_xor(c, z, 64, key, nonce, ctr);
    nvol_ct_public(c, 64);
    CHECK(!memcmp(c, spec, 8), "salsa20 specification section 9");
    nvol_ct_public(key, 32);
}

/* Poly1305 (nvol/kernels/poly1305.py): the key and the message secret (the state too, derived
 * from them). The one-shot tag equals the incremental one (blocks in two pieces), and RFC 8439
 * 2.5.2's vector holds. */
static void poly1305_cases(void) {
    static const size_t lens[] = {0, 1, 15, 16, 17, 33, 64, 255, 1031};
    static uint8_t key[32], m[1100], t1[16], t2[16], st[64];
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li], whole = n - n % 16, cut = whole / 32 * 16;
        for (size_t i = 0; i < 32; i++) key[i] = rnd();
        for (size_t i = 0; i < n; i++) m[i] = rnd();
        nvol_ct_secret(key, 32);
        nvol_ct_secret(m, n);
        nvol_poly1305(t1, m, n, key);
        nvol_poly1305_init(st, key);
        nvol_poly1305_blocks(st, m, cut, 1);
        nvol_poly1305_blocks(st, m + cut, whole - cut, 1);
        nvol_poly1305_finish(t2, st, m + whole, n % 16);
        nvol_ct_public(t1, 16);
        nvol_ct_public(t2, 16);
        CHECK(!memcmp(t1, t2, 16), "poly1305 n=%zu: one-shot and incremental differ", n);
        nvol_ct_public(key, 32);
        nvol_ct_public(m, n);
    }
    static const uint8_t k252[32] = {0x85, 0xd6, 0xbe, 0x78, 0x57, 0x55, 0x6d, 0x33, 0x7f, 0x44, 0x52, 0xfe,
        0x42, 0xd5, 0x06, 0xa8, 0x01, 0x03, 0x80, 0x8a, 0xfb, 0x0d, 0xb2, 0xfd, 0x4a, 0xbf, 0xf6, 0xaf,
        0x41, 0x49, 0xf5, 0x1b};
    static const uint8_t tag252[16] = {0xa8, 0x06, 0x1d, 0xc1, 0x30, 0x51, 0x36, 0xc6, 0xc2, 0x2b, 0x8b, 0xaf,
        0x0c, 0x01, 0x27, 0xa9};
    memcpy(key, k252, 32);
    memcpy(m, "Cryptographic Forum Research Group", 34);
    nvol_ct_secret(key, 32);
    nvol_ct_secret(m, 34);
    nvol_poly1305(t1, m, 34, key);
    nvol_ct_public(t1, 16);
    CHECK(!memcmp(t1, tag252, 16), "poly1305 RFC 8439 2.5.2");
    nvol_ct_public(key, 32);
    nvol_ct_public(m, 34);
}

/* ChaCha20-Poly1305 and XChaCha20-Poly1305 (nvol/kernels/aead.py): the key and the plaintext
 * secret. Each encrypts, verifies and decrypts back; a changed tag is refused (decrypt 1,
 * verify 0) with the output zeroed, on the same branch-free path as a match. */
static void aead_cases(void) {
    static const size_t lens[] = {0, 1, 17, 64, 255, 300, 1031};
    static uint8_t key[32], nonce[24], ad[19], m[1100], c[1100], d[1100], tag[16];
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li], na = n % 19;
        for (int x = 0; x < 2; x++) {
            for (size_t i = 0; i < 32; i++) key[i] = rnd();
            for (size_t i = 0; i < 24; i++) nonce[i] = rnd();
            for (size_t i = 0; i < na; i++) ad[i] = rnd();
            for (size_t i = 0; i < n; i++) m[i] = rnd();
            nvol_ct_secret(key, 32);
            nvol_ct_secret(m, n);
            if (x) nvol_xchacha20_poly1305_ietf_encrypt(c, tag, m, n, ad, na, nonce, key);
            else nvol_chacha20_poly1305_ietf_encrypt(c, tag, m, n, ad, na, nonce, key);
            nvol_ct_public(c, n);                 /* the ciphertext and its tag are public */
            nvol_ct_public(tag, 16);
            for (int bad = 0; bad < 2; bad++) {
                if (bad) tag[5] ^= 1;
                uint32_t v = x ? nvol_xchacha20_poly1305_ietf_verify(tag, c, n, ad, na, nonce, key)
                               : nvol_chacha20_poly1305_ietf_verify(tag, c, n, ad, na, nonce, key);
                uint32_t r = x ? nvol_xchacha20_poly1305_ietf_decrypt(d, c, n, tag, ad, na, nonce, key)
                               : nvol_chacha20_poly1305_ietf_decrypt(d, c, n, tag, ad, na, nonce, key);
                nvol_ct_public(&v, sizeof v);
                nvol_ct_public(&r, sizeof r);
                nvol_ct_public(d, n);
                nvol_ct_public(m, n);
                int zero = 1;
                for (size_t i = 0; i < n; i++) zero &= d[i] == 0;
                CHECK(bad ? (v == 0 && r == 1 && zero) : (v == 1 && r == 0 && !memcmp(d, m, n)),
                      "aead x=%d n=%zu bad=%d: v=%u r=%u", x, n, bad, v, r);
                nvol_ct_secret(m, n);
            }
            nvol_ct_public(key, 32);
            nvol_ct_public(m, n);
        }
    }
}

/* XSalsa20-Poly1305 (nvol/kernels/secretbox.py): the key and the plaintext secret. Each seals,
 * verifies and opens back; a changed tag is refused (open 1, all zeros; verify 0). */
static void secretbox_cases(void) {
    static const size_t lens[] = {0, 1, 31, 32, 33, 255, 300, 1031};
    static uint8_t key[32], nonce[24], m[1100], c[1100], d[1100], tag[16];
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li];
        for (size_t i = 0; i < 32; i++) key[i] = rnd();
        for (size_t i = 0; i < 24; i++) nonce[i] = rnd();
        for (size_t i = 0; i < n; i++) m[i] = rnd();
        nvol_ct_secret(key, 32);
        nvol_ct_secret(m, n);
        nvol_secretbox_detached(c, tag, m, n, nonce, key);
        nvol_ct_public(c, n);                 /* the ciphertext and its tag are public */
        nvol_ct_public(tag, 16);
        for (int bad = 0; bad < 2; bad++) {
            if (bad) tag[9] ^= 1;
            uint32_t v = nvol_secretbox_verify(tag, c, n, nonce, key);
            uint32_t r = nvol_secretbox_open_detached(d, c, tag, n, nonce, key);
            nvol_ct_public(&v, sizeof v);
            nvol_ct_public(&r, sizeof r);
            nvol_ct_public(d, n);
            nvol_ct_public(m, n);
            int zero = 1;
            for (size_t i = 0; i < n; i++) zero &= d[i] == 0;
            CHECK(bad ? (v == 0 && r == 1 && zero) : (v == 1 && r == 0 && !memcmp(d, m, n)),
                  "secretbox n=%zu bad=%d: v=%u r=%u", n, bad, v, r);
            nvol_ct_secret(m, n);
        }
        nvol_ct_public(key, 32);
        nvol_ct_public(m, n);
    }
}

/* AES (nvol/kernels/aes.py): the key, the round keys and the message secret. Each key is
 * expanded and CTR runs there and back; without AES-NI (the hook's 3) through the bitsliced fallback. */
static void aes_cases(void) {
    static const size_t lens[] = {0, 1, 15, 16, 17, 127, 128, 129, 300, 1031};
    static uint8_t key[32], rk[240], ctr[16], m[1100], c[1100], d[1100];
    const uint32_t avail = nvol_aes_available();
    for (int bits = 128; bits <= 256; bits += 128) {
        for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
            size_t n = lens[li];
            for (size_t i = 0; i < 32; i++) key[i] = rnd();
            for (size_t i = 0; i < 16; i++) ctr[i] = rnd();
            for (size_t i = 0; i < n; i++) m[i] = rnd();
            nvol_ct_secret(key, 32);
            nvol_ct_secret(m, n);
            const uint32_t rounds = bits == 128 ? 10 : 14;
            size_t e = bits == 128 ? nvol_aes128_expand(rk, key) : nvol_aes256_expand(rk, key);
            size_t r1 = nvol_aes_ctr_xor(c, m, n, rk, rounds, ctr);
            size_t r2 = nvol_aes_ctr_xor(d, c, n, rk, rounds, ctr);
            nvol_ct_public(d, n);
            nvol_ct_public(m, n);
            CHECK(e == 0 && r1 == 0 && r2 == 0 && !memcmp(d, m, n),
                  "aes-%d n=%zu avail=%u: %zu %zu %zu", bits, n, avail, e, r1, r2);
            nvol_ct_public(key, 32);
            nvol_ct_public(rk, sizeof rk);
            nvol_ct_public(c, n);
        }
    }
}

/* AES-GCM (nvol/kernels/gcm.py): the key, the state and the plaintext secret. Each seals,
 * verifies and opens back; a changed tag is refused (open 1, all zeros; verify 0). With
 * AES-NI and without it (the fallback). */
static void gcm_cases(void) {
    static const size_t lens[] = {0, 1, 15, 16, 17, 127, 128, 129, 300, 1031};
    static uint8_t key[32], st[512], iv[12], ad[40], m[1100], c[1100], d[1100], tag[16];
    const uint32_t avail = nvol_aes_available();
    for (int bits = 128; bits <= 256; bits += 128) {
        for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
            size_t n = lens[li], a = lens[li] % 40;
            for (size_t i = 0; i < 32; i++) key[i] = rnd();
            for (size_t i = 0; i < 12; i++) iv[i] = rnd();
            for (size_t i = 0; i < a; i++) ad[i] = rnd();
            for (size_t i = 0; i < n; i++) m[i] = rnd();
            nvol_ct_secret(key, 32);
            nvol_ct_secret(m, n);
            size_t e = bits == 128 ? nvol_aes128gcm_init(st, key) : nvol_aes256gcm_init(st, key);
            size_t r = bits == 128 ? nvol_aes128gcm_encrypt(c, tag, m, n, ad, a, iv, st)
                                   : nvol_aes256gcm_encrypt(c, tag, m, n, ad, a, iv, st);
            nvol_ct_public(c, n);                 /* the ciphertext and its tag are public */
            nvol_ct_public(tag, 16);
            for (int bad = 0; bad < 2; bad++) {
                if (bad) tag[9] ^= 1;
                uint32_t v = bits == 128 ? nvol_aes128gcm_verify(tag, c, n, ad, a, iv, st)
                                         : nvol_aes256gcm_verify(tag, c, n, ad, a, iv, st);
                size_t o = bits == 128 ? nvol_aes128gcm_decrypt(d, c, n, tag, ad, a, iv, st)
                                       : nvol_aes256gcm_decrypt(d, c, n, tag, ad, a, iv, st);
                nvol_ct_public(&v, sizeof v);
                nvol_ct_public(&o, sizeof o);
                nvol_ct_public(d, n);
                nvol_ct_public(m, n);
                int zero = 1;
                for (size_t i = 0; i < n; i++) zero &= d[i] == 0;
                CHECK(bad ? (e == 0 && r == 0 && v == 0 && o == 1 && zero)
                          : (e == 0 && r == 0 && v == 1 && o == 0 && !memcmp(d, m, n)),
                      "aes-%d-gcm n=%zu bad=%d avail=%u: %zu %zu %u %zu", bits, n, bad, avail, e, r, v, o);
                nvol_ct_secret(m, n);
            }
            nvol_ct_public(key, 32);
            nvol_ct_public(st, sizeof st);
            nvol_ct_public(m, n);
        }
    }
}

/* AES-XTS (nvol/kernels/xts.py): the key, the state and the data secret. Each length (with
 * ciphertext stealing) is encrypted and decrypted back; with AES-NI and without it. */
static void xts_cases(void) {
    static const size_t lens[] = {16, 17, 31, 32, 127, 128, 129, 150, 300, 1031};
    static uint8_t key[64], st[768], tw[16], m[1100], c[1100], d[1100];
    const uint32_t avail = nvol_aes_available();
    for (int bits = 128; bits <= 256; bits += 128) {
        for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
            size_t n = lens[li];
            for (size_t i = 0; i < 64; i++) key[i] = rnd();
            for (size_t i = 0; i < 16; i++) tw[i] = rnd();
            for (size_t i = 0; i < n; i++) m[i] = rnd();
            nvol_ct_secret(key, 64);
            nvol_ct_secret(m, n);
            size_t e = bits == 128 ? nvol_aes128xts_init(st, key) : nvol_aes256xts_init(st, key);
            size_t r1 = bits == 128 ? nvol_aes128xts_encrypt(c, m, n, tw, st) : nvol_aes256xts_encrypt(c, m, n, tw, st);
            size_t r2 = bits == 128 ? nvol_aes128xts_decrypt(d, c, n, tw, st) : nvol_aes256xts_decrypt(d, c, n, tw, st);
            nvol_ct_public(d, n);
            nvol_ct_public(m, n);
            CHECK(e == 0 && r1 == 0 && r2 == 0 && !memcmp(d, m, n),
                  "aes-%d-xts n=%zu avail=%u: %zu %zu %zu", bits, n, avail, e, r1, r2);
            nvol_ct_public(key, 64);
            nvol_ct_public(st, sizeof st);
            nvol_ct_public(c, n);
        }
    }
}

/* AEGIS-128L and AEGIS-256 (nvol/kernels/aegis.py): the key and the plaintext secret. Each
 * seals and opens back; a changed tag is refused (1, all zeros). With AES-NI and without it. */
static void aegis_cases(void) {
    static const size_t lens[] = {0, 1, 15, 16, 17, 31, 32, 33, 300, 1031};
    static uint8_t key[32], nonce[32], ad[40], m[1100], c[1100], d[1100], tag[32];
    const uint32_t avail = nvol_aes_available();
    for (int wide = 0; wide < 2; wide++) {
        for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
            size_t n = lens[li], a = lens[li] % 40;
            uint32_t tl = li & 1 ? 32 : 16;
            for (size_t i = 0; i < 32; i++) { key[i] = rnd(); nonce[i] = rnd(); }
            for (size_t i = 0; i < a; i++) ad[i] = rnd();
            for (size_t i = 0; i < n; i++) m[i] = rnd();
            nvol_ct_secret(key, 32);
            nvol_ct_secret(m, n);
            size_t r = wide ? nvol_aegis128l_encrypt(c, tag, tl, m, n, ad, a, nonce, key)
                            : nvol_aegis256_encrypt(c, tag, tl, m, n, ad, a, nonce, key);
            nvol_ct_public(c, n);
            nvol_ct_public(tag, sizeof tag);
            for (int bad = 0; bad < 2; bad++) {
                if (bad) tag[5] ^= 1;
                size_t o = wide ? nvol_aegis128l_decrypt(d, c, n, tag, tl, ad, a, nonce, key)
                                : nvol_aegis256_decrypt(d, c, n, tag, tl, ad, a, nonce, key);
                nvol_ct_public(&o, sizeof o);
                nvol_ct_public(d, n);
                nvol_ct_public(m, n);
                int zero = 1;
                for (size_t i = 0; i < n; i++) zero &= d[i] == 0;
                CHECK(bad ? (r == 0 && o == 1 && zero) : (r == 0 && o == 0 && !memcmp(d, m, n)),
                      "aegis wide=%d n=%zu bad=%d avail=%u: %zu %zu", wide, n, bad, avail, r, o);
                nvol_ct_secret(m, n);
            }
            nvol_ct_public(key, 32);
            nvol_ct_public(m, n);
        }
    }
}

/* BLAKE3 (nvol/kernels/blake3.py): the key and the data secret. keyed_hash whole and fed in
 * pieces of 100 bytes gives the same 64 bytes. */
static void blake3_cases(void) {
    static const size_t lens[] = {0, 1, 64, 65, 1024, 1025, 4097, 9 * 1024 + 5};
    static uint8_t key[32], m[9 * 1024 + 8], st[2176], a[64], b[64];
    for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
        size_t n = lens[li];
        for (size_t i = 0; i < 32; i++) key[i] = rnd();
        for (size_t i = 0; i < n; i++) m[i] = rnd();
        nvol_ct_secret(key, 32);
        nvol_ct_secret(m, n);
        nvol_blake3_init_keyed(st, key);
        nvol_blake3_update(st, m, n);
        nvol_blake3_finalize(st, a, 64);
        nvol_blake3_init_keyed(st, key);
        for (size_t at = 0; at < n; at += 100) nvol_blake3_update(st, m + at, n - at < 100 ? n - at : 100);
        nvol_blake3_finalize(st, b, 64);
        nvol_ct_public(a, 64);
        nvol_ct_public(b, 64);
        CHECK(!memcmp(a, b, 64), "blake3 n=%zu: whole and split differ", n);
        nvol_ct_public(key, 32);
        nvol_ct_public(m, n);
        nvol_ct_public(st, sizeof st);
    }
}

/* BLAKE2b and BLAKE2s (nvol/kernels/blake2.py): the key and the data secret. Keyed hashing whole
 * and fed in pieces of 7 bytes gives the same digest. */
static void blake2_cases(void) {
    static const size_t lens[] = {0, 1, 63, 64, 65, 128, 129, 1000};
    static uint8_t key[64], m[1024], st[256], a[64], b[64];
    for (int big = 0; big < 2; big++) {
        size_t half = big ? 64 : 32;
        for (size_t li = 0; li < sizeof lens / sizeof lens[0]; li++) {
            size_t n = lens[li];
            for (size_t i = 0; i < half; i++) key[i] = rnd();
            for (size_t i = 0; i < n; i++) m[i] = rnd();
            nvol_ct_secret(key, half);
            nvol_ct_secret(m, n);
            for (int split = 0; split < 2; split++) {
                uint8_t *o = split ? b : a;
                if (big) nvol_blake2b_init(st, half, key, half); else nvol_blake2s_init(st, half, key, half);
                for (size_t at = 0; at < n || (!at && !n); at += split ? 7 : n) {
                    size_t k = split ? (n - at < 7 ? n - at : 7) : n;
                    if (big) nvol_blake2b_update(st, m + at, k); else nvol_blake2s_update(st, m + at, k);
                    if (!n) break;
                }
                if (big) nvol_blake2b_final(st, o); else nvol_blake2s_final(st, o);
            }
            nvol_ct_public(a, half);
            nvol_ct_public(b, half);
            CHECK(!memcmp(a, b, half), "blake2 big=%d n=%zu: whole and split differ", big, n);
            nvol_ct_public(key, half);
            nvol_ct_public(m, n);
            nvol_ct_public(st, sizeof st);
        }
    }
}

/* NVOL_CASES (harness/verify.sh --family): only these families, or all when it is empty */
static int want(const char *name) {
    const char *v = getenv("NVOL_CASES");
    size_t n = strlen(name);
    if (!v || !*v) return 1;
    for (const char *p = v; (p = strstr(p, name)); p += n)
        if ((p == v || p[-1] == ' ') && (p[n] == 0 || p[n] == ' ')) return 1;
    return 0;
}

int main(void) {
    if (!nvol_ct_under_valgrind()) { fputs("not under valgrind: the check would prove nothing\n", stderr); return 2; }
#ifdef NVOL_TESTING
    /* every x86 path, SSE2 (3), SSSE3 (0), AVX2 (1): valgrind's CPU has AVX2 */
    static const int paths[] = {3, 0, 1};
    for (int pi = 0; pi < 3; pi++) {
        nvol_test_set_avx2(paths[pi]);
        if (want("chacha")) chacha_cases();
        if (want("salsa")) salsa_cases();
        if (want("poly1305")) poly1305_cases();
        if (want("aead")) aead_cases();
        if (want("aes")) aes_cases();
        if (want("gcm")) gcm_cases();
        if (want("xts")) xts_cases();
        if (want("aegis")) aegis_cases();
        if (want("blake3")) blake3_cases();
        if (want("blake2")) blake2_cases();
        if (want("secretbox")) secretbox_cases();
    }
    nvol_test_set_avx2(-1);
#else
    if (want("chacha")) chacha_cases();
    if (want("salsa")) salsa_cases();
    if (want("poly1305")) poly1305_cases();
    if (want("aead")) aead_cases();
    if (want("secretbox")) secretbox_cases();
    if (want("aes")) aes_cases();
    if (want("gcm")) gcm_cases();
    if (want("xts")) xts_cases();
    if (want("aegis")) aegis_cases();
    if (want("blake3")) blake3_cases();
    if (want("blake2")) blake2_cases();
#endif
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
