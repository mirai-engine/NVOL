// The references as a line filter, for oracle_diff.py: each stdin line is an operation and its
// hex arguments ("-" for empty); each stdout line is the result in hex ("-" when empty), or
// FAIL when an open refuses. Built by oracle-diff.sh against the clones of setup.sh.
//
//   chacha20_ietf KEY NONCE12 CTR32 MSG        crypto_stream_chacha20_ietf_xor_ic
//   chacha20      KEY NONCE8 CTR64 MSG         crypto_stream_chacha20_xor_ic
//   xchacha20     KEY NONCE24 CTR64 MSG        crypto_stream_xchacha20_xor_ic
//   hchacha20     KEY IN16                     crypto_core_hchacha20
//   poly1305      KEY MSG                      crypto_onetimeauth_poly1305
//   seal_ALG      KEY NONCE AD MSG             ALG's encrypt_detached: CT || TAG
//   open_ALG      KEY NONCE AD CT TAG          ALG's decrypt_detached: MSG or FAIL
//     ALG: chachapoly, xchachapoly, aes256gcm, aegis128l, aegis256 (libsodium);
//          gcm128, gcm192, gcm256 (intel-ipsec-mb, any IV length, the tag length of TAG,
//          or TAGLEN for seal, given as a sixth argument)
//   blake3        MSG OUTLEN | blake3_keyed KEY MSG OUTLEN | blake3_derive CONTEXT MSG OUTLEN
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sodium.h>
#include <intel-ipsec-mb.h>
#include "blake3.h"

static IMB_MGR *mgr;
enum { MAXARG = 8 };
static unsigned char *arg[MAXARG];
static size_t alen[MAXARG];

static void die(const char *m) { fprintf(stderr, "refs: %s\n", m); exit(2); }

static int hexval(int c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    die("bad hex digit");
    return 0;
}

static void parse(char *tok, int i) {
    free(arg[i]);
    size_t n = strcmp(tok, "-") == 0 ? 0 : strlen(tok);
    if (n % 2) die("odd hex length");
    arg[i] = malloc(n / 2 + 1);
    for (size_t k = 0; k < n / 2; k++)
        arg[i][k] = (unsigned char)(hexval(tok[2 * k]) << 4 | hexval(tok[2 * k + 1]));
    alen[i] = n / 2;
}

static void put(const unsigned char *p, size_t n) {
    if (!n) { fputs("-\n", stdout); return; }
    for (size_t k = 0; k < n; k++) printf("%02x", p[k]);
    putchar('\n');
}

static uint64_t le(int i) {   // a little-endian counter argument
    uint64_t v = 0;
    for (size_t k = alen[i]; k-- > 0;) v = v << 8 | arg[i][k];
    return v;
}

static void need(int argc, int want, size_t key, size_t nonce) {
    if (argc != want) die("wrong argument count");
    if (key && alen[1] != key) die("wrong key length");
    if (nonce && alen[2] != nonce) die("wrong nonce length");
}

typedef int (*seal_fn)(unsigned char *, unsigned char *, unsigned long long *,
                       const unsigned char *, unsigned long long, const unsigned char *,
                       unsigned long long, const unsigned char *, const unsigned char *,
                       const unsigned char *);
typedef int (*open_fn)(unsigned char *, unsigned char *, const unsigned char *,
                       unsigned long long, const unsigned char *, const unsigned char *,
                       unsigned long long, const unsigned char *, const unsigned char *);
static const struct { const char *name; seal_fn seal; open_fn open; size_t key, nonce, tag; } SODIUM[] = {
    {"chachapoly", crypto_aead_chacha20poly1305_ietf_encrypt_detached,
     crypto_aead_chacha20poly1305_ietf_decrypt_detached, 32, 12, 16},
    {"xchachapoly", crypto_aead_xchacha20poly1305_ietf_encrypt_detached,
     crypto_aead_xchacha20poly1305_ietf_decrypt_detached, 32, 24, 16},
    {"aes256gcm", crypto_aead_aes256gcm_encrypt_detached,
     crypto_aead_aes256gcm_decrypt_detached, 32, 12, 16},
    {"aegis128l", crypto_aead_aegis128l_encrypt_detached,
     crypto_aead_aegis128l_decrypt_detached, 16, 16, 32},
    {"aegis256", crypto_aead_aegis256_encrypt_detached,
     crypto_aead_aegis256_decrypt_detached, 32, 32, 32},
};

static int sodium_aead(const char *op, int argc) {
    int seal = strncmp(op, "seal_", 5) == 0;
    if (!seal && strncmp(op, "open_", 5) != 0) return 0;
    for (size_t a = 0; a < sizeof SODIUM / sizeof SODIUM[0]; a++) {
        if (strcmp(op + 5, SODIUM[a].name)) continue;
        need(argc, seal ? 5 : 6, SODIUM[a].key, SODIUM[a].nonce);
        size_t n = alen[4];
        unsigned char *out = malloc(n + SODIUM[a].tag + 1);
        if (seal) {
            unsigned long long tl;
            SODIUM[a].seal(out, out + n, &tl, arg[4], n, arg[3], alen[3], NULL, arg[2], arg[1]);
            if (tl != SODIUM[a].tag) die("tag length");
            put(out, n + tl);
        } else if (alen[5] != SODIUM[a].tag) {
            die("wrong tag length");
        } else if (SODIUM[a].open(out, NULL, arg[4], n, arg[5], arg[3], alen[3], arg[2], arg[1])) {
            puts("FAIL");
        } else {
            put(out, n);
        }
        free(out);
        return 1;
    }
    return 0;
}

static int ipsec_gcm(const char *op, int argc) {
    int seal = strncmp(op, "seal_gcm", 8) == 0;
    if (!seal && strncmp(op, "open_gcm", 8) != 0) return 0;
    int bits = atoi(op + 8);
    need(argc, 6, (size_t)bits / 8, 0);
    if (!alen[2]) die("empty IV");
    struct gcm_key_data kd;
    struct gcm_context_data ctx;
    size_t n = alen[4], tl = seal ? (size_t)le(5) : alen[5];
    unsigned char *out = malloc(n + 17), tag[16];
    if (tl < 1 || tl > 16) die("tag length");
    if (bits == 128) {
        IMB_AES128_GCM_PRE(mgr, arg[1], &kd);
        IMB_AES128_GCM_INIT_VAR_IV(mgr, &kd, &ctx, arg[2], alen[2], arg[3], alen[3]);
        if (seal) { IMB_AES128_GCM_ENC_UPDATE(mgr, &kd, &ctx, out, arg[4], n); IMB_AES128_GCM_ENC_FINALIZE(mgr, &kd, &ctx, tag, tl); }
        else { IMB_AES128_GCM_DEC_UPDATE(mgr, &kd, &ctx, out, arg[4], n); IMB_AES128_GCM_DEC_FINALIZE(mgr, &kd, &ctx, tag, tl); }
    } else if (bits == 192) {
        IMB_AES192_GCM_PRE(mgr, arg[1], &kd);
        IMB_AES192_GCM_INIT_VAR_IV(mgr, &kd, &ctx, arg[2], alen[2], arg[3], alen[3]);
        if (seal) { IMB_AES192_GCM_ENC_UPDATE(mgr, &kd, &ctx, out, arg[4], n); IMB_AES192_GCM_ENC_FINALIZE(mgr, &kd, &ctx, tag, tl); }
        else { IMB_AES192_GCM_DEC_UPDATE(mgr, &kd, &ctx, out, arg[4], n); IMB_AES192_GCM_DEC_FINALIZE(mgr, &kd, &ctx, tag, tl); }
    } else if (bits == 256) {
        IMB_AES256_GCM_PRE(mgr, arg[1], &kd);
        IMB_AES256_GCM_INIT_VAR_IV(mgr, &kd, &ctx, arg[2], alen[2], arg[3], alen[3]);
        if (seal) { IMB_AES256_GCM_ENC_UPDATE(mgr, &kd, &ctx, out, arg[4], n); IMB_AES256_GCM_ENC_FINALIZE(mgr, &kd, &ctx, tag, tl); }
        else { IMB_AES256_GCM_DEC_UPDATE(mgr, &kd, &ctx, out, arg[4], n); IMB_AES256_GCM_DEC_FINALIZE(mgr, &kd, &ctx, tag, tl); }
    } else {
        die("GCM key size");
    }
    if (seal) {
        memcpy(out + n, tag, tl);
        put(out, n + tl);
    } else if (sodium_memcmp(tag, arg[5], tl)) {   // ipsec-mb returns the tag; compare it here
        puts("FAIL");
    } else {
        put(out, n);
    }
    free(out);
    return 1;
}

static void blake3_op(const char *op, int argc) {
    blake3_hasher h;
    int m;
    if (!strcmp(op, "blake3")) {
        need(argc, 3, 0, 0); blake3_hasher_init(&h); m = 1;
    } else if (!strcmp(op, "blake3_keyed")) {
        need(argc, 4, 32, 0); blake3_hasher_init_keyed(&h, arg[1]); m = 2;
    } else {
        need(argc, 4, 0, 0); blake3_hasher_init_derive_key_raw(&h, arg[1], alen[1]); m = 2;
    }
    blake3_hasher_update(&h, arg[m], alen[m]);
    size_t n = (size_t)le(m + 1);
    unsigned char *out = malloc(n + 1);
    blake3_hasher_finalize(&h, out, n);
    put(out, n);
    free(out);
}

int main(void) {
    if (sodium_init() < 0) die("sodium_init");
    if (!crypto_aead_aes256gcm_is_available()) die("libsodium's AES-256-GCM needs AES-NI");
    IMB_ARCH arch;
    mgr = alloc_mb_mgr(0);
    if (!mgr) die("ipsec-mb alloc");
    init_mb_mgr_auto(mgr, &arch);
    if (imb_get_errno(mgr)) die("ipsec-mb init");
    static char line[1 << 22];
    while (fgets(line, sizeof line, stdin)) {
        size_t L = strlen(line);
        if (L && line[L - 1] == '\n') line[--L] = 0; else if (L == sizeof line - 1) die("line too long");
        char *tok[MAXARG + 1];
        int argc = 0;
        for (char *t = strtok(line, " "); t; t = strtok(NULL, " ")) {
            if (argc == MAXARG) die("too many arguments");
            tok[argc++] = t;
        }
        if (!argc) die("empty line");
        for (int i = 1; i < argc; i++) parse(tok[i], i);
        const char *op = tok[0];
        unsigned char out[64];
        if (!strcmp(op, "chacha20_ietf") || !strcmp(op, "chacha20") || !strcmp(op, "xchacha20")) {
            int kind = op[0] == 'x' ? 2 : op[8] == '_';
            need(argc, 5, 32, kind == 2 ? 24 : kind ? 12 : 8);
            unsigned char *c = malloc(alen[4] + 1);
            if (kind == 1) crypto_stream_chacha20_ietf_xor_ic(c, arg[4], alen[4], arg[2], (uint32_t)le(3), arg[1]);
            else if (kind == 0) crypto_stream_chacha20_xor_ic(c, arg[4], alen[4], arg[2], le(3), arg[1]);
            else crypto_stream_xchacha20_xor_ic(c, arg[4], alen[4], arg[2], le(3), arg[1]);
            put(c, alen[4]);
            free(c);
        } else if (!strcmp(op, "hchacha20")) {
            need(argc, 3, 32, 16);
            crypto_core_hchacha20(out, arg[2], arg[1], NULL);
            put(out, 32);
        } else if (!strcmp(op, "poly1305")) {
            need(argc, 3, 32, 0);
            crypto_onetimeauth_poly1305(out, arg[2], alen[2], arg[1]);
            put(out, 16);
        } else if (!strncmp(op, "blake3", 6)) {
            blake3_op(op, argc);
        } else if (!sodium_aead(op, argc) && !ipsec_gcm(op, argc)) {
            die("unknown operation");
        }
    }
    fflush(stdout);
    return 0;
}
