// The generated C++ header's kernels as C symbols, for bench.c (bench-langs.sh).
// Written by harness/crypto-e2e/langs/gen_exports.py from generated/c/nvol.h: do not edit.
#include <cstddef>
#include <cstdint>
#include "nvol.hpp"

extern "C" {
size_t nvol_chacha20_ietf_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key, const uint8_t *nonce, uint32_t counter) {
    return nvol::raw::nvol_chacha20_ietf_xor(out, msg, len, key, nonce, counter);
}
size_t nvol_xchacha20_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key, const uint8_t *nonce, uint64_t counter) {
    return nvol::raw::nvol_xchacha20_xor(out, msg, len, key, nonce, counter);
}
size_t nvol_chacha_ietf_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key, const uint8_t *nonce, uint32_t counter, uint32_t rounds) {
    return nvol::raw::nvol_chacha_ietf_xor(out, msg, len, key, nonce, counter, rounds);
}
size_t nvol_poly1305(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key) {
    return nvol::raw::nvol_poly1305(out, msg, len, key);
}
size_t nvol_chacha20_poly1305_ietf_encrypt(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen, const uint8_t *ad, size_t adlen, const uint8_t *nonce, const uint8_t *key) {
    return nvol::raw::nvol_chacha20_poly1305_ietf_encrypt(c, tag, m, mlen, ad, adlen, nonce, key);
}
size_t nvol_xchacha20_poly1305_ietf_encrypt(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen, const uint8_t *ad, size_t adlen, const uint8_t *nonce, const uint8_t *key) {
    return nvol::raw::nvol_xchacha20_poly1305_ietf_encrypt(c, tag, m, mlen, ad, adlen, nonce, key);
}
size_t nvol_salsa20_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key, const uint8_t *nonce, uint64_t counter) {
    return nvol::raw::nvol_salsa20_xor(out, msg, len, key, nonce, counter);
}
size_t nvol_xsalsa20_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key, const uint8_t *nonce, uint64_t counter) {
    return nvol::raw::nvol_xsalsa20_xor(out, msg, len, key, nonce, counter);
}
size_t nvol_secretbox_detached(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen, const uint8_t *nonce, const uint8_t *key) {
    return nvol::raw::nvol_secretbox_detached(c, tag, m, mlen, nonce, key);
}
size_t nvol_aes128_expand(uint8_t *rk, const uint8_t *key) {
    return nvol::raw::nvol_aes128_expand(rk, key);
}
size_t nvol_aes256_expand(uint8_t *rk, const uint8_t *key) {
    return nvol::raw::nvol_aes256_expand(rk, key);
}
size_t nvol_aes_ctr_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *rk, uint32_t rounds, const uint8_t *ctr) {
    return nvol::raw::nvol_aes_ctr_xor(out, msg, len, rk, rounds, ctr);
}
size_t nvol_aes128gcm_init(uint8_t *st, const uint8_t *key) {
    return nvol::raw::nvol_aes128gcm_init(st, key);
}
size_t nvol_aes128gcm_encrypt(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen, const uint8_t *ad, size_t adlen, const uint8_t *iv, const uint8_t *st) {
    return nvol::raw::nvol_aes128gcm_encrypt(c, tag, m, mlen, ad, adlen, iv, st);
}
size_t nvol_aes256gcm_init(uint8_t *st, const uint8_t *key) {
    return nvol::raw::nvol_aes256gcm_init(st, key);
}
size_t nvol_aes256gcm_encrypt(uint8_t *c, uint8_t *tag, const uint8_t *m, size_t mlen, const uint8_t *ad, size_t adlen, const uint8_t *iv, const uint8_t *st) {
    return nvol::raw::nvol_aes256gcm_encrypt(c, tag, m, mlen, ad, adlen, iv, st);
}
size_t nvol_aes128xts_init(uint8_t *st, const uint8_t *key) {
    return nvol::raw::nvol_aes128xts_init(st, key);
}
size_t nvol_aes128xts_encrypt(uint8_t *out, const uint8_t *inp, size_t len, const uint8_t *tweak, const uint8_t *st) {
    return nvol::raw::nvol_aes128xts_encrypt(out, inp, len, tweak, st);
}
size_t nvol_aes256xts_init(uint8_t *st, const uint8_t *key) {
    return nvol::raw::nvol_aes256xts_init(st, key);
}
size_t nvol_aes256xts_encrypt(uint8_t *out, const uint8_t *inp, size_t len, const uint8_t *tweak, const uint8_t *st) {
    return nvol::raw::nvol_aes256xts_encrypt(out, inp, len, tweak, st);
}
size_t nvol_aegis128l_encrypt(uint8_t *c, uint8_t *tag, uint32_t taglen, const uint8_t *m, size_t mlen, const uint8_t *ad, size_t adlen, const uint8_t *nonce, const uint8_t *key) {
    return nvol::raw::nvol_aegis128l_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce, key);
}
size_t nvol_aegis256_encrypt(uint8_t *c, uint8_t *tag, uint32_t taglen, const uint8_t *m, size_t mlen, const uint8_t *ad, size_t adlen, const uint8_t *nonce, const uint8_t *key) {
    return nvol::raw::nvol_aegis256_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce, key);
}
uint32_t nvol_blake3_init(uint8_t *st) {
    return nvol::raw::nvol_blake3_init(st);
}
uint32_t nvol_blake3_update(uint8_t *st, const uint8_t *inp, size_t len) {
    return nvol::raw::nvol_blake3_update(st, inp, len);
}
uint32_t nvol_blake3_finalize(uint8_t *st, uint8_t *out, size_t outlen) {
    return nvol::raw::nvol_blake3_finalize(st, out, outlen);
}
uint32_t nvol_blake2b_init(uint8_t *st, size_t outlen, const uint8_t *key, size_t keylen) {
    return nvol::raw::nvol_blake2b_init(st, outlen, key, keylen);
}
uint32_t nvol_blake2b_update(uint8_t *st, const uint8_t *inp, size_t len) {
    return nvol::raw::nvol_blake2b_update(st, inp, len);
}
uint32_t nvol_blake2b_final(uint8_t *st, uint8_t *out) {
    return nvol::raw::nvol_blake2b_final(st, out);
}
uint32_t nvol_blake2s_init(uint8_t *st, size_t outlen, const uint8_t *key, size_t keylen) {
    return nvol::raw::nvol_blake2s_init(st, outlen, key, keylen);
}
uint32_t nvol_blake2s_update(uint8_t *st, const uint8_t *inp, size_t len) {
    return nvol::raw::nvol_blake2s_update(st, inp, len);
}
uint32_t nvol_blake2s_final(uint8_t *st, uint8_t *out) {
    return nvol::raw::nvol_blake2s_final(st, out);
}
}
