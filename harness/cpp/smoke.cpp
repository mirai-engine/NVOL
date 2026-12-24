// C++ smoke test for the generated header-only nvol.hpp
#include "../../generated/cpp/nvol.hpp"
#include <cstdlib>
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <string>
#include <utility>
#include <vector>
// ChaCha: a plain reference from RFC 8439 (2.1-2.4) and the original layout
static std::uint32_t rotl(std::uint32_t x, int n) { return x << n | x >> (32 - n); }
static std::uint32_t word(const std::uint8_t *b) { return b[0] | b[1] << 8 | b[2] << 16 | std::uint32_t(b[3]) << 24; }
static std::vector<std::uint8_t> ref_xor(const std::vector<std::uint8_t> &m, const std::uint32_t k[8],
                                         std::uint32_t c12, std::uint32_t c13, std::uint32_t w14,
                                         std::uint32_t w15, bool carry, int rounds) {
    std::vector<std::uint8_t> out(m.size());
    for (std::size_t at = 0; at < m.size(); at += 64) {
        std::uint32_t s[16] = {0x61707865, 0x3320646E, 0x79622D32, 0x6B206574};
        for (int i = 0; i < 8; i++) s[4 + i] = k[i];
        s[12] = c12; s[13] = c13; s[14] = w14; s[15] = w15;
        std::uint32_t x[16];
        for (int i = 0; i < 16; i++) x[i] = s[i];
        auto qr = [&](int a, int b, int c, int d) {
            x[a] += x[b]; x[d] = rotl(x[d] ^ x[a], 16); x[c] += x[d]; x[b] = rotl(x[b] ^ x[c], 12);
            x[a] += x[b]; x[d] = rotl(x[d] ^ x[a], 8); x[c] += x[d]; x[b] = rotl(x[b] ^ x[c], 7);
        };
        for (int r = 0; r < rounds; r += 2) {
            qr(0, 4, 8, 12); qr(1, 5, 9, 13); qr(2, 6, 10, 14); qr(3, 7, 11, 15);
            qr(0, 5, 10, 15); qr(1, 6, 11, 12); qr(2, 7, 8, 13); qr(3, 4, 9, 14);
        }
        for (std::size_t j = 0; j < 64 && at + j < m.size(); j++)
            out[at + j] = m[at + j] ^ std::uint8_t((x[j / 4] + s[j / 4]) >> (8 * (j % 4)));
        if (++c12 == 0 && carry) c13++;
    }
    return out;
}

// ChaCha20/12/8 in both layouts through the C++ header against the reference (the CPU's own
// path: the C++ has no test hook), and RFC 8439 A.1 #1
static void chacha() {
    using namespace nvol::raw;
    std::uint64_t rs = 0x2545F4914F6CDD1Du;
    auto rnd = [&] { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return std::uint8_t(rs); };
    for (std::size_t n : {0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031, 2049}) {
        for (int r : {8, 12, 20}) {
            std::uint8_t key[32], nonce[24];
            for (auto &b : key) b = rnd();
            for (auto &b : nonce) b = rnd();
            std::vector<std::uint8_t> m(n), got(n + 1);
            for (auto &b : m) b = rnd();
            std::uint32_t k[8];
            for (int i = 0; i < 8; i++) k[i] = word(key + 4 * i);
            std::uint64_t c64 = (std::uint64_t(1) << 32) - 1 - rnd() % 9;   // crosses 2^32: the carry
            nvol_chacha_ietf_xor(got.data(), m.data(), n, key, nonce, 5, std::uint32_t(r));
            assert(std::vector<std::uint8_t>(got.begin(), got.begin() + n) ==
                   ref_xor(m, k, 5, word(nonce), word(nonce + 4), word(nonce + 8), false, r));
            nvol_chacha_xor(got.data(), m.data(), n, key, nonce, c64, std::uint32_t(r));
            assert(std::vector<std::uint8_t>(got.begin(), got.begin() + n) ==
                   ref_xor(m, k, std::uint32_t(c64), std::uint32_t(c64 >> 32), word(nonce), word(nonce + 4), true, r));
        }
    }
    std::uint8_t zk[32] = {}, zn[12] = {}, z[64] = {}, ks[64];
    nvol_chacha20_ietf_xor(ks, z, 64, zk, zn, 0);
    const std::uint8_t a11[8] = {0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90};
    for (int i = 0; i < 8; i++) assert(ks[i] == a11[i]);
}

// Salsa20: a plain reference from the Salsa20 specification (sections 3-10)
static void ref_salsa_block(std::uint32_t x[16], const std::uint32_t s[16], int rounds) {
    for (int i = 0; i < 16; i++) x[i] = s[i];
    auto qr = [&](int a, int b, int c, int d) {
        x[b] ^= rotl(x[a] + x[d], 7); x[c] ^= rotl(x[b] + x[a], 9);
        x[d] ^= rotl(x[c] + x[b], 13); x[a] ^= rotl(x[d] + x[c], 18);
    };
    for (int r = 0; r < rounds; r += 2) {
        qr(0, 4, 8, 12); qr(5, 9, 13, 1); qr(10, 14, 2, 6); qr(15, 3, 7, 11);
        qr(0, 1, 2, 3); qr(5, 6, 7, 4); qr(10, 11, 8, 9); qr(15, 12, 13, 14);
    }
}
static void ref_salsa_state(std::uint32_t s[16], const std::uint32_t k[8], std::uint32_t n0, std::uint32_t n1,
                            std::uint32_t n2, std::uint32_t n3) {
    const std::uint32_t c[4] = {0x61707865, 0x3320646E, 0x79622D32, 0x6B206574};
    const std::uint32_t w[16] = {c[0], k[0], k[1], k[2], k[3], c[1], n0, n1, n2, n3, c[2], k[4], k[5], k[6], k[7], c[3]};
    for (int i = 0; i < 16; i++) s[i] = w[i];
}
static std::vector<std::uint8_t> ref_salsa_xor(const std::vector<std::uint8_t> &m, const std::uint32_t k[8],
                                               std::uint32_t n0, std::uint32_t n1, std::uint64_t c, int rounds) {
    std::vector<std::uint8_t> out(m.size());
    for (std::size_t at = 0; at < m.size(); at += 64, c++) {
        std::uint32_t s[16], x[16];
        ref_salsa_state(s, k, n0, n1, std::uint32_t(c), std::uint32_t(c >> 32));
        ref_salsa_block(x, s, rounds);
        for (std::size_t j = 0; j < 64 && at + j < m.size(); j++)
            out[at + j] = m[at + j] ^ std::uint8_t((x[j / 4] + s[j / 4]) >> (8 * (j % 4)));
    }
    return out;
}

// Salsa20/20/12/8 and XSalsa20 (HSalsa20's subkey: words 0, 5, 10, 15, 6-9 of 20 rounds, no
// final addition) through the C++ header against the reference
static void salsa() {
    using namespace nvol::raw;
    std::uint64_t rs = 0x9E3779B97F4A7C15u;
    auto rnd = [&] { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return std::uint8_t(rs); };
    for (std::size_t n : {0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031, 2049}) {
        for (int r : {8, 12, 20}) {
            std::uint8_t key[32], nonce[24];
            for (auto &b : key) b = rnd();
            for (auto &b : nonce) b = rnd();
            std::vector<std::uint8_t> m(n), got(n + 1);
            for (auto &b : m) b = rnd();
            std::uint32_t k[8];
            for (int i = 0; i < 8; i++) k[i] = word(key + 4 * i);
            std::uint64_t c64 = (std::uint64_t(1) << 32) - 1 - rnd() % 9;   // crosses 2^32: the carry
            nvol_salsa_xor(got.data(), m.data(), n, key, nonce, c64, std::uint32_t(r));
            assert(std::vector<std::uint8_t>(got.begin(), got.begin() + n) ==
                   ref_salsa_xor(m, k, word(nonce), word(nonce + 4), c64, r));
            if (r != 20) continue;
            std::uint32_t s[16], x[16], sub[8];
            ref_salsa_state(s, k, word(nonce), word(nonce + 4), word(nonce + 8), word(nonce + 12));
            ref_salsa_block(x, s, 20);
            const int at[8] = {0, 5, 10, 15, 6, 7, 8, 9};
            for (int i = 0; i < 8; i++) sub[i] = x[at[i]];
            nvol_xsalsa20_xor(got.data(), m.data(), n, key, nonce, c64);
            assert(std::vector<std::uint8_t>(got.begin(), got.begin() + n) ==
                   ref_salsa_xor(m, sub, word(nonce + 16), word(nonce + 20), c64, 20));
        }
    }
}

// Poly1305: a plain reference in radix 2^26 (poly1305-donna-32's arithmetic)
// HChaCha20 (draft-irtf-cfrg-xchacha 2.2): 20 rounds, no final addition, words 0-3 and 12-15
static void ref_hchacha(std::uint32_t out[8], const std::uint8_t *key, const std::uint8_t *n16) {
    std::uint32_t x[16] = {0x61707865, 0x3320646E, 0x79622D32, 0x6B206574};
    for (int i = 0; i < 8; i++) x[4 + i] = word(key + 4 * i);
    for (int i = 0; i < 4; i++) x[12 + i] = word(n16 + 4 * i);
    auto qr = [&](int a, int b, int c, int d) {
        x[a] += x[b]; x[d] = rotl(x[d] ^ x[a], 16); x[c] += x[d]; x[b] = rotl(x[b] ^ x[c], 12);
        x[a] += x[b]; x[d] = rotl(x[d] ^ x[a], 8); x[c] += x[d]; x[b] = rotl(x[b] ^ x[c], 7);
    };
    for (int r = 0; r < 20; r += 2) {
        qr(0, 4, 8, 12); qr(1, 5, 9, 13); qr(2, 6, 10, 14); qr(3, 7, 11, 15);
        qr(0, 5, 10, 15); qr(1, 6, 11, 12); qr(2, 7, 8, 13); qr(3, 4, 9, 14);
    }
    for (int i = 0; i < 4; i++) { out[i] = x[i]; out[4 + i] = x[12 + i]; }
}

static void ref_poly1305(std::uint8_t tag[16], const std::uint8_t *key, const std::uint8_t *m, std::size_t n) {
    const std::uint64_t M = 0x3ffffff;
    auto w = [](const std::uint8_t *b) { return std::uint64_t(word(b)); };
    std::uint64_t r[5] = {w(key) & M, (w(key + 3) >> 2) & 0x3ffff03, (w(key + 6) >> 4) & 0x3ffc0ff,
                          (w(key + 9) >> 6) & 0x3f03fff, (w(key + 12) >> 8) & 0x00fffff};
    std::uint64_t s[5], h[5] = {};
    for (int i = 0; i < 5; i++) s[i] = r[i] * 5;
    for (std::size_t at = 0; at < n; at += 16) {
        std::uint8_t b[17] = {};
        std::size_t k = n - at < 16 ? n - at : 16;
        for (std::size_t i = 0; i < k; i++) b[i] = m[at + i];
        b[k] = 1;
        h[0] += w(b) & M; h[1] += (w(b + 3) >> 2) & M; h[2] += (w(b + 6) >> 4) & M;
        h[3] += (w(b + 9) >> 6) & M; h[4] += (w(b + 12) >> 8) | std::uint64_t(b[16]) << 24;
        std::uint64_t d[5] = {h[0]*r[0] + h[1]*s[4] + h[2]*s[3] + h[3]*s[2] + h[4]*s[1],
                              h[0]*r[1] + h[1]*r[0] + h[2]*s[4] + h[3]*s[3] + h[4]*s[2],
                              h[0]*r[2] + h[1]*r[1] + h[2]*r[0] + h[3]*s[4] + h[4]*s[3],
                              h[0]*r[3] + h[1]*r[2] + h[2]*r[1] + h[3]*r[0] + h[4]*s[4],
                              h[0]*r[4] + h[1]*r[3] + h[2]*r[2] + h[3]*r[1] + h[4]*r[0]};
        std::uint64_t c = 0;
        for (int i = 0; i < 5; i++) { std::uint64_t t = d[i] + c; h[i] = t & M; c = t >> 26; }
        h[0] += c * 5; h[1] += h[0] >> 26; h[0] &= M;
    }
    std::uint64_t c = 0;
    for (int p = 0; p < 2; p++) {
        for (int i = 0; i < 5; i++) { h[i] += c; c = h[i] >> 26; h[i] &= M; }
        h[0] += c * 5; c = 0;
    }
    std::uint64_t g[5];
    c = 5;
    for (int i = 0; i < 5; i++) { g[i] = h[i] + c; c = g[i] >> 26; g[i] &= M; }
    if (c) for (int i = 0; i < 5; i++) h[i] = g[i];
    std::uint64_t lo = h[0] | h[1] << 26 | h[2] << 52, hi = h[2] >> 12 | h[3] << 14 | h[4] << 40;
    std::uint64_t s0 = 0, s1 = 0;
    for (int i = 0; i < 8; i++) { s0 |= std::uint64_t(key[16 + i]) << 8 * i; s1 |= std::uint64_t(key[24 + i]) << 8 * i; }
    std::uint64_t o0 = lo + s0, o1 = hi + s1 + (o0 < lo);
    for (int i = 0; i < 8; i++) { tag[i] = std::uint8_t(o0 >> 8 * i); tag[8 + i] = std::uint8_t(o1 >> 8 * i); }
}

// nvol_poly1305 and the incremental form against the reference: random and all-ones keys and
// messages
static void poly1305() {
    using namespace nvol::raw;
    std::uint64_t rs = 0x9E3779B97F4A7C15u;
    auto rnd = [&] { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return std::uint8_t(rs); };
    for (std::size_t n : {0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 256, 257, 1023, 1031}) {
        for (bool edge : {false, true}) {
            std::uint8_t key[32], want[16], tag[16], st[64];
            std::vector<std::uint8_t> m(n + 1);
            for (auto &b : key) b = edge ? 0xff : rnd();
            for (std::size_t i = 0; i < n; i++) m[i] = edge ? 0xff : rnd();
            ref_poly1305(want, key, m.data(), n);
            nvol_poly1305(tag, m.data(), n, key);
            for (int i = 0; i < 16; i++) assert(tag[i] == want[i]);
            std::size_t whole = n - n % 16, cut = whole / 32 * 16;
            nvol_poly1305_init(st, key);
            nvol_poly1305_blocks(st, m.data(), cut, 1);
            nvol_poly1305_blocks(st, m.data() + cut, whole - cut, 1);
            nvol_poly1305_finish(tag, st, m.data() + whole, n % 16);
            for (int i = 0; i < 16; i++) assert(tag[i] == want[i]);
        }
    }
}

// ChaCha20-Poly1305 (RFC 8439 2.8) and XChaCha20-Poly1305 (its HChaCha20 subkey, then the same
// with nonce 0 || nonce[16..24)) against the references above; a changed tag is refused with
// the output zeroed
// XSalsa20-Poly1305 (NaCl's secretbox) through the C++ header against the Salsa20 and
// Poly1305 references: seal, verify, open, and a changed tag refused with zeros
static void secretbox() {
    using namespace nvol::raw;
    std::uint64_t rs = 0x0123456789ABCDEFu;
    auto rnd = [&] { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return std::uint8_t(rs); };
    for (std::size_t n : {0, 1, 31, 32, 33, 63, 64, 255, 256, 257, 300, 511, 1031, 2049}) {
        std::uint8_t key[32], nonce[24], tag[16], wtag[16];
        for (auto &b : key) b = rnd();
        for (auto &b : nonce) b = rnd();
        std::vector<std::uint8_t> m(n), pad(32 + n, 0), c(n + 1), d(n + 1, 0xAA);
        for (std::size_t i = 0; i < n; i++) pad[32 + i] = m[i] = rnd();
        std::uint32_t k[8], s[16], x[16], sub[8];
        for (int i = 0; i < 8; i++) k[i] = word(key + 4 * i);
        ref_salsa_state(s, k, word(nonce), word(nonce + 4), word(nonce + 8), word(nonce + 12));
        ref_salsa_block(x, s, 20);
        const int at[8] = {0, 5, 10, 15, 6, 7, 8, 9};
        for (int i = 0; i < 8; i++) sub[i] = x[at[i]];
        // the stream of 32 zero bytes then m: its first 32 bytes are the Poly1305 key
        auto st = ref_salsa_xor(pad, sub, word(nonce + 16), word(nonce + 20), 0, 20);
        ref_poly1305(wtag, st.data(), st.data() + 32, n);
        nvol_secretbox_detached(c.data(), tag, m.data(), n, nonce, key);
        assert(std::equal(c.begin(), c.begin() + n, st.begin() + 32) && std::equal(tag, tag + 16, wtag));
        assert(nvol_secretbox_verify(tag, c.data(), n, nonce, key) == 1);
        assert(nvol_secretbox_open_detached(d.data(), c.data(), tag, n, nonce, key) == 0);
        assert(std::equal(d.begin(), d.begin() + n, m.begin()));
        tag[3] ^= 0x10;
        assert(nvol_secretbox_verify(tag, c.data(), n, nonce, key) == 0);
        assert(nvol_secretbox_open_detached(d.data(), c.data(), tag, n, nonce, key) == 1);
        assert(std::all_of(d.begin(), d.begin() + n, [](std::uint8_t b) { return b == 0; }));
    }
}

// AES (FIPS 197, SP 800-38A) through the C++ header: the known answers, and the 8-block step
// against single blocks; without AES-NI (the hook's 3) the same answers through the constant-time fallback
static std::vector<std::uint8_t> hx(const char *s) {
    std::vector<std::uint8_t> v;
    for (; s[0] && s[1]; s += 2) v.push_back(std::uint8_t(std::stoi(std::string(s, 2), nullptr, 16)));
    return v;
}

static void aes() {
    using namespace nvol::raw;
    const char *keys[2] = {"2b7e151628aed2a6abf7158809cf4f3c", "603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4"};
    const char *want[2] = {"874d6191b620e3261bef6864990db6ce9806f66b7970fdff8617187bb9fffdff5ae4df3edbd5d35e5b4f09020db03eab1e031dda2fbe03d1792170a0f3009cee", "601ec313775789a5b7a7f504bbf3d228f443e3ca4d62b59aca84e990cacaf5c52b0930daa23de94ce87017ba2d84988ddfc9c58db67aada613c2dd08457941a6"};
    for (int ki = 0; ki < 2; ki++) {
        auto key = hx(keys[ki]), pt = hx("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e5130c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710"), w = hx(want[ki]);
        std::uint8_t rk[240] = {};
        std::uint32_t rounds = 10 + 4 * ki;
        std::size_t e = ki ? nvol_aes256_expand(rk, key.data()) : nvol_aes128_expand(rk, key.data());
        for (const char *cs : {"f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff", "fffffffffffffffffffffffffffffff5"}) {
            auto ctr = hx(cs);
            std::uint8_t out[300] = {}, zero[300] = {}, ks[300];
            std::size_t r = nvol_aes_ctr_xor(out, pt.data(), 64, rk, rounds, ctr.data());
            assert(e == 0 && r == 0);
            if (ctr[0] == 0xf0) assert(std::equal(out, out + 64, w.begin()));
            nvol_aes_ctr_xor(ks, zero, 300, rk, rounds, ctr.data());
            for (std::size_t j = 0; j < 19; j++) {
                std::uint8_t cj[16], one[16];
                unsigned carry = unsigned(j);
                for (int i = 15; i >= 0; i--) { carry += ctr[i]; cj[i] = std::uint8_t(carry); carry >>= 8; }
                std::size_t n = std::min<std::size_t>(16, 300 - 16 * j);
                nvol_aes_ctr_xor(one, zero, n, rk, rounds, cj);
                assert(std::equal(one, one + n, ks + 16 * j));
            }
        }
    }
}

// AES-GCM through the C++ header: the GCM paper's test cases 4 and 16, a 300-byte text across
// the 8-block GHASH step (tag from the oracle), the round trip and a changed tag
static void aes_gcm() {
    using namespace nvol::raw;
    const char *keys[2] = {"feffe9928665731c6d6a8f9467308308", "feffe9928665731c6d6a8f9467308308feffe9928665731c6d6a8f9467308308"};
    const char *wc[2] = {"42831ec2217774244b7221b784d0d49ce3aa212f2c02a4e035c17e2329aca12e21d514b25466931c7d8f6a5aac84aa051ba30b396a0aac973d58e091", "522dc1f099567d07f47f37a32a84427d643a8cdcbfe5c0c97598a2bd2555d1aa8cb08e48590dbb3da7b08b1056828838c5f61e6393ba7a0abcc9f662"}, *wt[2] = {"5bc94fbc3221a5db94fae95ae7121a47", "76fc6ece0f4e1768cddf8853bb2d551b"};
    const char *lt[2] = {"25d0a1498e9e98324da6a3af7c96553a", "e5d440fa9e82567672190651043bc24d"};
    for (int ki = 0; ki < 2; ki++) {
        auto key = hx(keys[ki]), m = hx("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39"), ad = hx("feedfacedeadbeeffeedfacedeadbeefabaddad2"), iv = hx("cafebabefacedbaddecaf888");
        std::vector<std::uint8_t> st(512, 0), c(m.size(), 0), d(m.size(), 0x55);
        std::uint8_t tag[16] = {};
        auto init = ki ? nvol_aes256gcm_init : nvol_aes128gcm_init;
        auto seal = ki ? nvol_aes256gcm_encrypt : nvol_aes128gcm_encrypt;
        auto open = ki ? nvol_aes256gcm_decrypt : nvol_aes128gcm_decrypt;
        std::size_t e = init(st.data(), key.data());
        std::size_t r = seal(c.data(), tag, m.data(), m.size(), ad.data(), ad.size(), iv.data(), st.data());
        auto want_c = hx(wc[ki]), want_t = hx(wt[ki]);
        assert(e == 0 && r == 0 && c == want_c && std::equal(tag, tag + 16, want_t.begin()));
        assert(open(d.data(), c.data(), c.size(), tag, ad.data(), ad.size(), iv.data(), st.data()) == 0 && d == m);
        tag[5] ^= 4;
        assert(open(d.data(), c.data(), c.size(), tag, ad.data(), ad.size(), iv.data(), st.data()) == 1);
        assert(std::all_of(d.begin(), d.end(), [](std::uint8_t b) { return b == 0; }));
        std::vector<std::uint8_t> lm(300), lc(300), la(20), liv(12), lk(32);
        for (int i = 0; i < 300; i++) lm[i] = std::uint8_t(i * 7 + 3);
        for (int i = 0; i < 20; i++) la[i] = std::uint8_t(i * 5 + 1);
        for (int i = 0; i < 12; i++) liv[i] = std::uint8_t(i);
        for (int i = 0; i < 32; i++) lk[i] = std::uint8_t(i);
        init(st.data(), lk.data());
        auto want_l = hx(lt[ki]);
        assert(seal(lc.data(), tag, lm.data(), 300, la.data(), 20, liv.data(), st.data()) == 0);
        assert(std::equal(tag, tag + 16, want_l.begin()));
    }
}

// AES-XTS through the C++ header: CAVP's XTSGenAES128 and XTSGenAES256 count 1, and 150 bytes
// through the 8-block step and ciphertext stealing (the oracle's), each back again
static void aes_xts() {
    using namespace nvol::raw;
    const char *keys[2] = {"a1b90cba3f06ac353b2c343876081762090923026e91771815f29dab01932f2f", "1ea661c58d943a0e4801e42f4b0947149e7f9f8e3e68d0c7505210bd311a0e7cd6e13ffdf2418d8d1911c004cda58da3d619b7e2b9141e58318eea392cf41b08"}, *tws[2] = {"4faef7117cda59c66e4b92013e768ad5", "adf8d92627464ad2f0428e84a9f87564"};
    const char *pts[2] = {"ebabce95b14d3c8d6fb350390790311c", "2eedea52cd8215e1acc647e810bbc3642e87287f8d2e57e36c0a24fbc12a202e"}, *cts[2] = {"778ae8b43cb98d5a825081d5be471c63", "cbaad0e2f6cea3f50b37f934d46a9b130b9d54f07e34f36af793e86f73c6d7db"};
    const char *longs[2] = {"1fa42084d64e46b55663d4f32ac965d2ac5ffc8867e5077092b433dbf50962fa1830d46afd23b74b44650e4e2e6bf530f84fa0a0b0e07ffdbeb97de13175635ad80324f9ef76f0bcdbd68e33290b7f114604e3cc5048db58ce339d0e71a62e2dcc64a313d8b4bb54889e2b359fb720a9a2ccd5ba8e4199818137fa021d65dd40dbbe448a7963df8a76709ea556359509f11ec3c36da8", "036007a212f8a9d20bce7cd1d9b74b3c28ccd8ea431de8f498296a8bb0fc49be8b20163522ac6774233e159dbed2acf8b9d863ee4db4a8f8fb7076d2e1af85455e9151591cdda43a68ab34dec1ca89b3ea3323907a61b427514c923c1f77a4b6bda838983a7f2cec34b591b29512c3fedf72da8297d9e2587eaebeeee7f570539ef3746a7169eb10793797dcc7c3e5452b6c436884f1"};
    for (int ki = 0; ki < 2; ki++) {
        auto init = ki ? nvol_aes256xts_init : nvol_aes128xts_init;
        auto enc = ki ? nvol_aes256xts_encrypt : nvol_aes128xts_encrypt;
        auto dec = ki ? nvol_aes256xts_decrypt : nvol_aes128xts_decrypt;
        auto key = hx(keys[ki]), tw = hx(tws[ki]), m = hx(pts[ki]), want = hx(cts[ki]);
        std::vector<std::uint8_t> st(768, 0), c(m.size(), 0), d(m.size(), 0);
        std::size_t e = init(st.data(), key.data());
        std::size_t r = enc(c.data(), m.data(), m.size(), tw.data(), st.data());
        assert(e == 0 && r == 0 && c == want);
        assert(dec(d.data(), c.data(), c.size(), tw.data(), st.data()) == 0 && d == m);
        std::vector<std::uint8_t> lm(150), lc(150), ld(150), lk(64), lt(16);
        for (int i = 0; i < 150; i++) lm[i] = std::uint8_t(i * 7 + 3);
        for (int i = 0; i < 64; i++) lk[i] = std::uint8_t(i * 11 + 5);
        for (int i = 0; i < 16; i++) lt[i] = std::uint8_t(i);
        init(st.data(), lk.data());
        assert(enc(lc.data(), lm.data(), 150, lt.data(), st.data()) == 0 && lc == hx(longs[ki]));
        assert(dec(ld.data(), lc.data(), 150, lt.data(), st.data()) == 0 && ld == lm);
    }
}

// AEGIS-128L and AEGIS-256 through the C++ header: the draft's A.2.6 and A.3.6 (both tag
// lengths), 150 bytes with the oracle's 32-byte tag, the round trip and a changed tag
static void aegis() {
    using namespace nvol::raw;
    const char *keys[2] = {"10010000000000000000000000000000", "1001000000000000000000000000000000000000000000000000000000000000"};
    const char *nonces[2] = {"10000200000000000000000000000000", "1000020000000000000000000000000000000000000000000000000000000000"};
    const char *cts[2] = {"b31052ad1cca4e291abcf2df3502e6bdb1bfd6db36798be3607b1f94d34478aa7ede7f7a990fec10", "57754a7d09963e7c787583a2e7b859bb24fa1e04d49fd550b2511a358e3bca252a9b1b8b30cc4a67"};
    const char *t16[2] = {"7542a745733014f9474417b337399507", "ab8a7d53fd0e98d727accca94925e128"}, *t32[2] = {"b91e2947a33da8bee89b6794e647baf0fc835ff574aca3fc27c33be0db2aff98", "a3aca270c006094d71c20e6910b5161c0826df233d08919a566ec2c05990f734"};
    const char *longs[2] = {"16eca0b7fe65eb99aae0aa40631815f9025c15628026c5d7121a28c1a858d294", "01accff052129313c2afffdd7e589a91b1b13e12e0043088dfa524bf7f29c5a0"};
    auto ad = hx("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20212223242526272829"), m = hx("101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f3031323334353637");
    for (int ai = 0; ai < 2; ai++) {
        auto seal = ai ? nvol_aegis256_encrypt : nvol_aegis128l_encrypt;
        auto open = ai ? nvol_aegis256_decrypt : nvol_aegis128l_decrypt;
        auto key = hx(keys[ai]), nonce = hx(nonces[ai]), want = hx(cts[ai]);
        for (std::uint32_t tl : {16u, 32u}) {
            std::vector<std::uint8_t> c(m.size(), 0), d(m.size(), 0x55), tag(tl, 0);
            std::size_t r = seal(c.data(), tag.data(), tl, m.data(), m.size(), ad.data(), ad.size(), nonce.data(), key.data());
            assert(r == 0 && c == want && tag == hx(tl == 16 ? t16[ai] : t32[ai]));
            assert(open(d.data(), c.data(), c.size(), tag.data(), tl, ad.data(), ad.size(), nonce.data(), key.data()) == 0 && d == m);
            tag[3] ^= 8;
            assert(open(d.data(), c.data(), c.size(), tag.data(), tl, ad.data(), ad.size(), nonce.data(), key.data()) == 1);
            assert(std::all_of(d.begin(), d.end(), [](std::uint8_t b) { return b == 0; }));
        }
        std::vector<std::uint8_t> lm(150), lc(150), la(20), lk(32), ln(32), lt(32);
        for (int i = 0; i < 150; i++) lm[i] = std::uint8_t(i * 7 + 3);
        for (int i = 0; i < 20; i++) la[i] = std::uint8_t(i * 5 + 1);
        for (int i = 0; i < 32; i++) { lk[i] = std::uint8_t(i * 11 + 5); ln[i] = std::uint8_t(i); }
        assert(seal(lc.data(), lt.data(), 32, lm.data(), 150, la.data(), 20, ln.data(), lk.data()) == 0 && lt == hx(longs[ai]));
    }
}

// BLAKE3 through the C++ header: test_vectors.json's lengths 0, 1025 and 31744 in the three
// modes (the first 32 bytes), whole and fed 100 bytes at a time
static void blake3() {
    using namespace nvol::raw;
    struct V { std::size_t n; const char *h, *k, *d; };
    const V vs[] = {
        {0, "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262", "92b2b75604ed3c761f9d6f62392c8a9227ad0ea3f09573e783f1498a4ed60d26", "2cc39783c223154fea8dfb7c1b1660f2ac2dcbd1c1de8277b0b0dd39b7e50d7d"},
        {1025, "d00278ae47eb27b34faecf67b4fe263f82d5412916c1ffd97c8cb7fb814b8444", "357dc55de0c7e382c900fd6e320acc04146be01db6a8ce7210b7189bd664ea69", "effaa245f065fbf82ac186839a249707c3bddf6d3fdda22d1b95a3c970379bcb"},
        {31744, "62b6960e1a44bcc1eb1a611a8d6235b6b4b78f32e7abc4fb4c6cdcce94895c47", "efa53b389ab67c593dba624d898d0f7353ab99e4ac9d42302ee64cbf9939a419", "39772aef80e0ebe60596361e45b061e8f417429d529171b6764468c22928e28e"}};
    const std::string key = "whats the Elvish word for friend", ctx = "BLAKE3 2019-12-27 16:29:52 test vectors context";
    for (const V &v : vs) {
        std::vector<std::uint8_t> data(v.n);
        for (std::size_t i = 0; i < v.n; i++) data[i] = std::uint8_t(i % 251);
        for (int mode = 0; mode < 3; mode++) {
            for (std::size_t step : {v.n, std::size_t(100)}) {
                std::vector<std::uint8_t> st(2176), out(32);
                if (mode == 0) nvol_blake3_init(st.data());
                else if (mode == 1) nvol_blake3_init_keyed(st.data(), reinterpret_cast<const std::uint8_t *>(key.data()));
                else nvol_blake3_init_derive_key(st.data(), reinterpret_cast<const std::uint8_t *>(ctx.data()), ctx.size());
                for (std::size_t at = 0; at < v.n; at += step) nvol_blake3_update(st.data(), data.data() + at, std::min(step, v.n - at));
                nvol_blake3_finalize(st.data(), out.data(), 32);
                assert(out == hx(mode == 0 ? v.h : mode == 1 ? v.k : v.d));
            }
        }
    }
}

// BLAKE2b and BLAKE2s through the C++ header: BLAKE2's KAT (the empty input unkeyed, 255 bytes
// under the longest key), whole and fed 7 bytes at a time
static void blake2() {
    using namespace nvol::raw;
    const char *want[2][2] = {{"786a02f742015903c6c6fd852552d272912f4740e15847618a86e217f71f5419d25e1031afee585313896444934eb04b903a685b1448b755d56f701afe9be2ce", "142709d62e28fcccd0af97fad0f8465b971e82201dc51070faa0372aa43e92484be1c1e73ba10906d5d1853db6a4106e0a7bf9800d373d6dee2d46d62ef2a461"}, {"69217a3079908094e11121d042354a7c1f55b6482ca1a51e1b250dfd1ed0eef9", "3fb735061abc519dfe979e54c1ee5bfad0a9d858b3315bad34bde999efd724dd"}};
    std::vector<std::uint8_t> data(255), key(64);
    for (int i = 0; i < 255; i++) data[i] = std::uint8_t(i);
    for (int i = 0; i < 64; i++) key[i] = std::uint8_t(i);
    for (int big = 0; big < 2; big++) {
        std::size_t half = big == 0 ? 64 : 32;
        auto init = big == 0 ? nvol_blake2b_init : nvol_blake2s_init;
        auto update = big == 0 ? nvol_blake2b_update : nvol_blake2s_update;
        auto fin = big == 0 ? nvol_blake2b_final : nvol_blake2s_final;
        for (int keyed = 0; keyed < 2; keyed++) {
            std::size_t n = keyed ? 255 : 0, kl = keyed ? half : 0;
            for (std::size_t step : {std::max<std::size_t>(n, 1), std::size_t(7)}) {
                std::vector<std::uint8_t> st(256), out(half);
                assert(init(st.data(), half, key.data(), kl) == 0);
                for (std::size_t at = 0; at < n; at += step) update(st.data(), data.data() + at, std::min(step, n - at));
                fin(st.data(), out.data());
                assert(out == hx(want[big][keyed]));
            }
        }
    }
}

static void aead() {
    using namespace nvol::raw;
    std::uint64_t rs = 0x2545F4914F6CDD1Du;
    auto rnd = [&] { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return std::uint8_t(rs); };
    for (std::size_t n : {0, 1, 15, 16, 17, 64, 255, 256, 257, 513, 1031}) {
        for (int x = 0; x < 2; x++) {
            std::uint8_t key[32], nonce[24], tag[16];
            for (auto &b : key) b = rnd();
            for (auto &b : nonce) b = rnd();
            std::vector<std::uint8_t> ad(n % 19), m(n + 1), c(n + 1), back(n + 1);
            for (auto &b : ad) b = rnd();
            for (std::size_t i = 0; i < n; i++) m[i] = rnd();
            if (x) nvol_xchacha20_poly1305_ietf_encrypt(c.data(), tag, m.data(), n, ad.data(), ad.size(), nonce, key);
            else nvol_chacha20_poly1305_ietf_encrypt(c.data(), tag, m.data(), n, ad.data(), ad.size(), nonce, key);
            {
                std::uint32_t k[8], w13, w14, w15;
                if (x) { ref_hchacha(k, key, nonce); w13 = 0; w14 = word(nonce + 16); w15 = word(nonce + 20); }
                else {
                    for (int i = 0; i < 8; i++) k[i] = word(key + 4 * i);
                    w13 = word(nonce); w14 = word(nonce + 4); w15 = word(nonce + 8);
                }
                std::vector<std::uint8_t> mm(m.begin(), m.begin() + n), z(32, 0);
                auto want = ref_xor(mm, k, 1, w13, w14, w15, false, 20);
                auto otk = ref_xor(z, k, 0, w13, w14, w15, false, 20);
                for (std::size_t i = 0; i < n; i++) assert(c[i] == want[i]);
                std::vector<std::uint8_t> mac(ad);
                mac.resize((mac.size() + 15) / 16 * 16, 0);
                mac.insert(mac.end(), want.begin(), want.end());
                mac.resize((mac.size() + 15) / 16 * 16, 0);
                for (int i = 0; i < 8; i++) mac.push_back(std::uint8_t(std::uint64_t(ad.size()) >> 8 * i));
                for (int i = 0; i < 8; i++) mac.push_back(std::uint8_t(std::uint64_t(n) >> 8 * i));
                std::uint8_t wt[16];
                ref_poly1305(wt, otk.data(), mac.data(), mac.size());
                for (int i = 0; i < 16; i++) assert(tag[i] == wt[i]);
            }
            auto dec = x ? nvol_xchacha20_poly1305_ietf_decrypt : nvol_chacha20_poly1305_ietf_decrypt;
            auto ver = x ? nvol_xchacha20_poly1305_ietf_verify : nvol_chacha20_poly1305_ietf_verify;
            assert(ver(tag, c.data(), n, ad.data(), ad.size(), nonce, key) == 1);
            assert(dec(back.data(), c.data(), n, tag, ad.data(), ad.size(), nonce, key) == 0);
            for (std::size_t i = 0; i < n; i++) assert(back[i] == m[i]);
            tag[11] ^= 2;
            std::fill(back.begin(), back.end(), std::uint8_t(0xAA));
            assert(ver(tag, c.data(), n, ad.data(), ad.size(), nonce, key) == 0);
            assert(dec(back.data(), c.data(), n, tag, ad.data(), ad.size(), nonce, key) == 1);
            for (std::size_t i = 0; i < n; i++) assert(back[i] == 0);
        }
    }
}

// byte sets against a plain search (audit A24: the header's byteset was never run)
static void byteset() {
    using namespace nvol::raw;
    std::uint64_t rs = 0x9E3779B97F4A7C15u;
    auto rnd = [&] { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return std::uint8_t(rs); };
    auto in = [](const std::uint8_t *s, std::size_t n, std::uint8_t b) {
        for (std::size_t i = 0; i < n; i++) if (s[i] == b) return true;
        return false;
    };
    for (int round = 0; round < 400; round++) {
        std::uint8_t s1[5], s2[3];
        for (auto &b : s1) b = rnd() & 0x3F;
        for (auto &b : s2) b = rnd() & 0x3F;
        std::size_t len = rnd() + (round % 7) * 50, i1 = rnd() % 4, i2 = rnd() % 4;
        std::vector<std::uint8_t> hay(len + 64);
        for (auto &b : hay) b = 0x40 | (rnd() & 0x3F);
        for (int k = 0; k < round % 4; k++) if (len) hay[rnd() % len] = s1[rnd() % 5];
        for (int k = 0; k < round % 3; k++) if (len) hay[rnd() % len] = s2[rnd() % 3];
        std::uint8_t cls[NVOL_BYTESET_CLASS_BYTES], pst[NVOL_BYTESET_PAIR_BYTES];
        nvol_byteset_init(s1, 5, cls);
        nvol_byteset_pair_init(s1, 5, s2, 3, i1, i2, pst);
        const std::uint8_t *a = hay.data(), *e = a + len;
        std::size_t w1 = len, w2 = len;
        for (std::size_t i = 0; i < len; i++) if (in(s1, 5, hay[i])) { w1 = i; break; }
        for (std::size_t p = 0; p + std::max(i1, i2) < len; p++)
            if (in(s1, 5, hay[p + i1]) && in(s2, 3, hay[p + i2])) { w2 = p; break; }
        const std::uint8_t *r1 = nvol_find_byteset_raw(cls, a, e), *r2 = nvol_find_byteset_pair_raw(pst, a, e);
        assert((r1 ? std::size_t(r1 - a) : len) == w1);
        assert((r2 ? std::size_t(r2 - a) : len) == w2);
    }
}

// ---- the batched FFT and the 13x13 correlation, f32 and Q15: a signature of every output byte
// against the scalar oracles' (tests/test_signatures.py computes it)
constexpr std::uint64_t SIGN_FFT = 0x55f905e927dd84d9u;
constexpr std::uint64_t SIGN_CONV = 0xdb55e2460d0ff2cfu;
constexpr std::uint64_t SIGN_FFT16 = 0x921370068d33cf1fu;
constexpr std::uint64_t SIGN_CONV16 = 0x5ebe6d400313fe87u;
constexpr std::uint64_t SIGN_TURNS = 0xb38ed0c56d3526e1u;
constexpr std::uint64_t SIGN_MOLLIFY27 = 0xa5f5afa048da233fu;
constexpr std::uint64_t SIGN_TRANSPOSE = 0x55a89201ff74b3bau;
constexpr std::uint64_t SIGN_BIQUAD8 = 0xbdd786fa576c72d9u;
constexpr std::uint64_t SIGN_RFFT = 0xb8af13a2de6517cbu;
constexpr std::uint64_t SIGN_SHALLOW = 0x3861e20a68881e63u;
constexpr std::uint64_t SIGN_CONVERT = 0x76eb542c41ad46d3u;
constexpr std::uint64_t SIGN_FWHT16 = 0xa7ab85136b8c19c5u;
constexpr std::uint64_t SIGN_GS7 = 0xf47a578ac58544d2u;

struct Draw {
    std::uint64_t s = 0x9E3779B97F4A7C15u;
    std::uint64_t next() { s ^= s << 13; s ^= s >> 7; s ^= s << 17; return s; }
    std::vector<std::uint32_t> f32(std::size_t n) {
        std::vector<std::uint32_t> v(n);
        for (auto &x : v) x = (std::uint32_t(next()) & 0x807FFFFFu) | 0x3F000000u;
        return v;
    }
    std::vector<std::int16_t> i16(std::size_t n, int most) {
        std::vector<std::int16_t> v(n);
        for (auto &x : v) x = std::int16_t(int((next() >> 16) % std::uint64_t(2 * most + 1)) - most);
        return v;
    }
};

template <class T> static std::uint64_t fnv(std::uint64_t h, const std::vector<T> &v) {
    auto *p = reinterpret_cast<const std::uint8_t *>(v.data());
    for (std::size_t i = 0; i < v.size() * sizeof(T); i++) h = (h ^ p[i]) * 0x100000001B3u;
    return h;
}
template <class T> static const std::uint8_t *bytes(const std::vector<T> &v) { return reinterpret_cast<const std::uint8_t *>(v.data()); }
template <class T> static std::uint8_t *bytes(std::vector<T> &v) { return reinterpret_cast<std::uint8_t *>(v.data()); }

template <class A, class B, class K> static std::uint64_t fft_sign(A data, B twiddle, K kernel) {
    std::uint64_t h = 0xCBF29CE484222325u;
    for (std::size_t m : {16, 128})
        for (std::uint32_t inverse : {0u, 1u}) {
            auto batch = data(32 * m);
            const auto tw = twiddle(m);
            std::vector<std::uint32_t> rev(m);
            for (std::size_t i = 0; i < m; i++)
                for (std::size_t b = 1, r = m >> 1; r; b <<= 1, r >>= 1) if (i & b) rev[i] |= std::uint32_t(r);
            const std::size_t rc = kernel(bytes(batch), m, 16, bytes(std::as_const(rev)), bytes(tw), inverse);
            assert(rc == 0); (void)rc;
            h = fnv(h, batch);
        }
    return h;
}

template <class A, class B, class K> static std::uint64_t conv_sign(A source, B taps, K kernel) {
    std::uint64_t h = 0xCBF29CE484222325u;
    for (auto [w, rows] : {std::pair<std::size_t, std::size_t>{16, 3}, {32, 5}}) {
        const auto src = source((w + 12) * (rows + 12));
        const auto t = taps(169);
        std::vector<std::uint32_t> out(w * rows);
        const std::size_t rc = kernel(bytes(out), bytes(src), bytes(t), w, rows);
        assert(rc == 0); (void)rc;
        h = fnv(h, out);
    }
    return h;
}

static void fft() {
    Draw d;
    auto f = [&](std::size_t n) { return d.f32(n); };
    assert(fft_sign(f, f, nvol::raw::nvol_fft_complex_batch) == SIGN_FFT);
}

static void conv() {
    Draw d;
    auto f = [&](std::size_t n) { return d.f32(n); };
    assert(conv_sign(f, f, nvol::raw::nvol_conv13_f32) == SIGN_CONV);
}

// a row of 16 cells of the 7-point operator (tests/test_signatures.py _gs7)
static void gs7() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    const std::size_t at = 33, size = 2 * at + 16;
    for (int op = 0; op < 3; op++)
        for (std::size_t s : {0u, 1u}) {
            auto q = d.f32(size);
            const auto o = d.f32(size), r = d.f32(size), e = d.f32(size);
            auto w = d.f32(6 * size);
            for (auto &x : w) if (!(x >> 20 & 3)) x = 0;
            std::vector<std::uint32_t> out(size);
            const std::uint8_t *po = bytes(o) + 4 * at, *pr = bytes(r) + 4 * at, *pe = bytes(e) + 4 * at,
                               *pw = bytes(std::as_const(w)) + 4 * at, *pq = bytes(std::as_const(q)) + 4 * at;
            std::uint8_t *px = bytes(out) + 4 * at;
            const std::size_t rc = op == 0 ? nvol::raw::nvol_gs7_relax_row_f32(bytes(q) + 4 * at, po, pr, pe, pw, size, 16, 32, s, 16)
                : op == 1 ? nvol::raw::nvol_gs7_residual_row_f32(px, pq, po, pr, pe, pw, size, 16, 32, s, 16)
                : nvol::raw::nvol_gs7_apply_row_f32(px, pq, po, pe, pw, size, 16, 32, s, 16);
            assert(rc == 0); (void)rc;
            h = fnv(h, op == 0 ? q : out);
        }
    assert(h == SIGN_GS7);
}

// 64 angles in turns (tests/test_signatures.py _turns)
static void turns() {
    Draw d;
    std::vector<double> t(64);
    for (auto &x : t) x = double(d.next() >> 11) / 9007199254740992.0;
    std::vector<std::uint32_t> out(128);
    const std::size_t rc = nvol::raw::nvol_cossin_turns(bytes(out), bytes(std::as_const(t)), 64);
    assert(rc == 0); (void)rc;
    assert(fnv(0xCBF29CE484222325u, out) == SIGN_TURNS);
}

// rows of 3, 5, 13 and 32 cells, without walls and with (tests/test_signatures.py _mollify27)
static void mollify27() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    for (std::size_t n : {3u, 5u, 13u, 32u})
        for (bool walls : {false, true}) {
            const std::size_t row = n + 2, slab = 3 * row, at = slab + row + 1;
            const auto field = d.f32(3 * slab);
            std::vector<std::uint32_t> solid(field.size()), out(n);
            for (std::size_t c = 0; c < solid.size(); c++) if (walls && !(field[c] >> 20 & 7)) solid[c] = ~0u;
            std::vector<std::uint8_t> near_wall(n);
            for (std::size_t i = 0; i < n; i++)
                for (std::size_t s = 0; s < 27; s++) if (solid[i + s % 3 + s / 3 % 3 * row + s / 9 * slab]) near_wall[i] = 1;
            const std::size_t rc = nvol::raw::nvol_mollify27_row_f32(bytes(out), bytes(field) + 4 * at,
                bytes(std::as_const(solid)) + 4 * at, near_wall.data(), row, slab, n);
            assert(rc == 0); (void)rc;
            h = fnv(h, out);
        }
    assert(h == SIGN_MOLLIFY27);
}

// random words, NaNs among them, in seven shapes and seven with strides (tests/test_signatures.py _transpose)
static void transpose() {
    Draw d;
    std::uint64_t sign = 0xCBF29CE484222325u;
    constexpr std::size_t shapes[][2] = {{3, 5}, {5, 4}, {8, 8}, {17, 9}, {33, 20}, {256, 8}, {8, 256}};
    for (const auto &[w, h] : shapes) {
        std::vector<std::uint32_t> src(w * h), out(w * h);
        for (auto &x : src) x = std::uint32_t(d.next() >> 32);
        const std::size_t rc = nvol::raw::nvol_transpose_f32(bytes(out), bytes(std::as_const(src)), w, h);
        assert(rc == 0); (void)rc;
        sign = fnv(sign, out);
    }
    constexpr std::size_t strided[][4] = {{3, 5, 7, 4}, {8, 8, 11, 13}, {17, 9, 12, 20}, {4, 8, 8, 256},
                                          {8, 4, 256, 8}, {32, 8, 8, 256}, {8, 32, 256, 8}};
    for (const auto &[w, h, stride_out, stride_src] : strided) {
        std::vector<std::uint32_t> src((h - 1) * stride_src + w), out((w - 1) * stride_out + h, 0xEEEEEEEEu);
        for (auto &x : src) x = std::uint32_t(d.next() >> 32);
        const std::size_t rc = nvol::raw::nvol_transpose_strided_f32(bytes(out), stride_out, bytes(std::as_const(src)), stride_src, w, h);
        assert(rc == 0); (void)rc;
        sign = fnv(sign, out);
    }
    assert(sign == SIGN_TRANSPOSE);
}

// eight cascades of 1 to 11 stages over 1 to 33 rows, the samples and the state (tests/test_signatures.py _biquad8)
static void biquad8() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    constexpr std::size_t shapes[][2] = {{1, 1}, {2, 3}, {3, 32}, {4, 7}, {5, 33}, {6, 9}, {11, 5}};
    for (const auto &[stages, frames] : shapes) {
        auto x = d.f32(8 * frames);
        const auto coeffs = d.f32(40 * stages);
        auto state = d.f32(16 * stages);
        const std::size_t rc = nvol::raw::nvol_biquad8_f32(bytes(x), bytes(coeffs), bytes(state), stages, frames);
        assert(rc == 0); (void)rc;
        h = fnv(fnv(h, x), state);
    }
    assert(h == SIGN_BIQUAD8);
}

// the split and the merge of 1 to 128 points, into another array and in place (tests/test_signatures.py _rfft)
static void rfft() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    constexpr std::size_t shapes[][2] = {{1, 8}, {2, 16}, {16, 24}, {128, 8}};
    for (const auto &[m, count] : shapes)
        for (bool merge : {false, true}) {
            const auto kernel = merge ? nvol::raw::nvol_rfft_merge_batch : nvol::raw::nvol_rfft_split_batch;
            auto x = d.f32(2 * (m + merge) * count);
            const auto post = d.f32(2 * m);
            std::vector<std::uint32_t> out(2 * (m + !merge) * count);
            std::size_t rc = kernel(bytes(out), bytes(std::as_const(x)), bytes(post), m, count);
            assert(rc == 0);
            x.resize(2 * (m + 1) * count);
            rc = kernel(bytes(x), bytes(std::as_const(x)), bytes(post), m, count);
            assert(rc == 0); (void)rc;
            x.resize(out.size());
            assert(x == out);
            h = fnv(h, out);
        }
    assert(h == SIGN_RFFT);
}

// the slopes and the velocities of rows of 3 to 32 cells of shallow water (tests/test_signatures.py _shallow)
static void shallow() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    for (std::size_t n : {3, 5, 13, 32}) {
        const auto west = d.f32(n), mine = d.f32(n), east = d.f32(n);
        std::vector<std::uint32_t> out(n);
        std::size_t rc = nvol::raw::nvol_minmod_slopes_f32(bytes(out), bytes(west), bytes(mine), bytes(east), 0x3C23D70Au, 0x3FA66666u, n);
        assert(rc == 0);
        h = fnv(h, out);
        const auto depth = d.f32(n), flow = d.f32(n);
        rc = nvol::raw::nvol_shallow_velocity_f32(bytes(out), bytes(depth), bytes(flow), 0x3E800000u, n);
        assert(rc == 0); (void)rc;
        h = fnv(h, out);
    }
    assert(h == SIGN_SHALLOW);
}

// f32 to Q15 and back, their greatest magnitudes, and from i32: 3 to 40 values, then batches (tests/test_signatures.py _convert)
static void convert() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    std::size_t rc = 0;
    for (std::size_t n : {3, 5, 13, 40}) {
        const auto x = d.f32(n);
        std::vector<std::uint32_t> top(1), back(n);
        std::vector<std::int16_t> q(n);
        rc |= nvol::raw::nvol_max_abs_f32(bytes(top), bytes(x), n);
        rc |= nvol::raw::nvol_f32_to_q15(bytes(q), bytes(x), 0x46B50400u, n);
        rc |= nvol::raw::nvol_q15_to_f32(bytes(back), bytes(std::as_const(q)), 0x383504F3u, n);
        h = fnv(fnv(fnv(h, top), q), back);
        rc |= nvol::raw::nvol_i32_to_f32(bytes(back), bytes(x), 0x2F800000u, n);
        h = fnv(h, back);
    }
    constexpr std::size_t shapes[][2] = {{1, 16}, {3, 16}, {6, 32}};
    for (const auto &[rows, count] : shapes) {
        const auto x = d.f32(rows * count), down = d.f32(count);
        auto up = down;
        for (auto &w : up) w += 15u << 23;
        std::vector<std::uint32_t> top(count), back(rows * count);
        std::vector<std::int16_t> q(rows * count);
        rc |= nvol::raw::nvol_max_abs_f32_batch(bytes(top), bytes(x), rows, count);
        rc |= nvol::raw::nvol_f32_to_q15_batch(bytes(q), bytes(x), bytes(std::as_const(up)), rows, count);
        rc |= nvol::raw::nvol_q15_to_f32_batch(bytes(back), bytes(std::as_const(q)), bytes(down), rows, count);
        h = fnv(fnv(fnv(h, top), q), back);
    }
    assert(rc == 0); (void)rc;
    assert(h == SIGN_CONVERT);
}

// the Walsh-Hadamard transforms of 1, 2 and 5 vectors of 16, into another array and in place (tests/test_signatures.py _fwht16)
static void fwht16() {
    Draw d;
    std::uint64_t h = 0xCBF29CE484222325u;
    for (std::size_t n : {1, 2, 5}) {
        auto x = d.f32(16 * n);
        std::vector<std::uint32_t> out(16 * n);
        std::size_t rc = nvol::raw::nvol_fwht16_f32(bytes(out), bytes(std::as_const(x)), n);
        rc |= nvol::raw::nvol_fwht16_f32(bytes(x), bytes(std::as_const(x)), n);
        assert(rc == 0); (void)rc;
        assert(x == out);
        h = fnv(h, out);
    }
    assert(h == SIGN_FWHT16);
}

static void fixed() {
    Draw d, e;
    assert(fft_sign([&](std::size_t n) { return d.i16(n, 23170); }, [&](std::size_t n) { return d.i16(n, 32767); },
                    nvol::raw::nvol_fft_complex_batch_q15) == SIGN_FFT16);
    assert(conv_sign([&](std::size_t n) { return e.i16(n, 32767); }, [&](std::size_t n) { return e.i16(n, 387); },
                     nvol::raw::nvol_conv13_q15) == SIGN_CONV16);
}

// ---- simdjson's kernels, on tests/test_signatures.py's inputs: signatures from the oracles
constexpr std::uint64_t SIGN_JSON = 0x602f6021b1455c0bu;
constexpr std::uint64_t SIGN_UTF8 = 0x8789600618c6f66au;
constexpr std::uint64_t SIGN_NUMBERS = 0x3357e2ebb0ab00c2u;
constexpr std::uint64_t SIGN_STRINGS = 0xc67e7d735ab0b7cfu;
constexpr std::uint64_t START = 0xCBF29CE484222325u;
static const char JSON_ALPHABET[] = "{}[]:,\"\\ \t\n\rabc019.-xyz\"\\\\\"true!";
static_assert(sizeof JSON_ALPHABET == 33);

static std::size_t pick(Draw &d, std::uint64_t n) { return std::size_t((d.next() >> 16) % n); }

static std::vector<std::uint8_t> json_bytes(Draw &d, std::size_t n) {
    std::vector<std::uint8_t> v(n);
    for (auto &x : v) x = std::uint8_t(JSON_ALPHABET[pick(d, 32)]);
    return v;
}

static void json() {
    Draw d;
    std::uint64_t h = START;
    for (int doc = 0; doc < 8; doc++) {
        const auto data = json_bytes(d, 512);
        std::vector<std::uint64_t> state(NVOL_JSON_STATE_BYTES / 8);
        std::size_t at = 0;
        for (std::size_t blocks : {3, 5}) {
            std::vector<std::uint32_t> out(64 * blocks);
            const std::uint64_t n = nvol::raw::nvol_json_index_raw(bytes(state), data.data() + 64 * at, blocks, 64 * at, bytes(out));
            out.resize(n);
            h = fnv(fnv(h, std::vector<std::uint64_t>{n}), out);
            at += blocks;
        }
        h = fnv(h, std::vector<std::uint8_t>{std::uint8_t(state[3] != 0)});
    }
    assert(h == SIGN_JSON);
}

static void utf8() {
    static const std::string good[] = {"a", "\xc3\xa9", "\xe2\x82\xac", "\xf0\x9f\x98\x80"};
    static const std::string bad[] = {"\xc3", "\x80", "\xc0\xaf", "\xed\xa0\x80", "\xf4\x90\x80\x80"};
    Draw d;
    std::uint64_t h = START;
    for (int i = 0; i < 128; i++) {
        std::string text;
        for (std::size_t k = pick(d, 90); k; k--) {
            const std::size_t r = pick(d, 64);
            text += r == 0 ? bad[pick(d, 5)] : good[r % 4];
        }
        const std::size_t ok = nvol::raw::nvol_utf8_valid(reinterpret_cast<const std::uint8_t *>(text.data()), text.size());
        h = fnv(h, std::vector<std::uint8_t>{std::uint8_t(ok)});
    }
    assert(h == SIGN_UTF8);
}

static void numbers() {
    Draw d;
    std::uint64_t h = START;
    for (int i = 0; i < 256; i++) {
        std::uint8_t digits[8];
        for (auto &x : digits) x = std::uint8_t('0' + pick(d, 10));
        const std::size_t r = pick(d, 32);
        if (r < 8) digits[r] = std::uint8_t("/:"[pick(d, 2)]);
        const std::uint32_t ok = nvol::raw::nvol_is_eight_digits(digits);
        h = fnv(h, std::vector<std::uint8_t>{std::uint8_t(ok)});
        if (ok) h = fnv(h, std::vector<std::uint32_t>{nvol::raw::nvol_parse_eight_digits(digits)});
    }
    assert(h == SIGN_NUMBERS);
}

static void strings() {
    Draw d;
    std::uint64_t h = START;
    for (int i = 0; i < 64; i++) {
        const auto data = json_bytes(d, 32);
        std::vector<std::uint8_t> out(32);
        const std::uint64_t mask = nvol::raw::nvol_json_copy_and_find(data.data(), out.data());
        h = fnv(fnv(h, std::vector<std::uint64_t>{mask}), out);
    }
    assert(h == SIGN_STRINGS);
}

// NVOL_CASES (harness/verify.sh --family): only these families, or all when it is empty
static bool want(const std::string &name) {
    const char *v = std::getenv("NVOL_CASES");
    return !v || !*v || (" " + std::string(v) + " ").find(" " + name + " ") != std::string::npos;
}

static void all() {
    if (want("chacha")) chacha();
    if (want("salsa")) salsa();
    if (want("poly1305")) poly1305();
    if (want("aead")) aead();
    if (want("aes")) aes();
    if (want("gcm")) aes_gcm();
    if (want("xts")) aes_xts();
    if (want("aegis")) aegis();
    if (want("blake3")) blake3();
    if (want("blake2")) blake2();
    if (want("secretbox")) secretbox();
    if (want("byteset")) byteset();
    if (want("fft")) fft();
    if (want("conv")) conv();
    if (want("gs7")) gs7();
    if (want("turns")) turns();
    if (want("mollify27")) mollify27();
    if (want("transpose")) transpose();
    if (want("biquad8")) biquad8();
    if (want("rfft")) rfft();
    if (want("shallow")) shallow();
    if (want("convert")) convert();
    if (want("fwht16")) fwht16();
    if (want("fixed")) fixed();
    if (want("json")) json();
    if (want("utf8")) utf8();
    if (want("numbers")) numbers();
    if (want("strings")) strings();
}

int main() {
#if defined(NVOL_TESTING) && (defined(__x86_64__) || defined(_M_X64))
    // every x86 path through the header's test hook: SSE2, SSSE3, AVX2, SSE4.2 (audit A24)
    for (int hook : {3, 0, 1, 2}) { nvol::raw::nvol_test_set_avx2(hook); all(); }
    nvol::raw::nvol_test_set_avx2(-1);
#elif defined(NVOL_TESTING) && (defined(__aarch64__) || defined(_M_ARM64))
    // aarch64: without AES and PMULL (the AES families run the fallback), then autodetect
    for (int hook : {3, -1}) { nvol::raw::nvol_test_set_avx2(hook); all(); }
#else
    all();
#endif
    std::string s(10000, 'a'); s[7777] = 'z'; s[9000] = '\n';
    std::span<const std::uint8_t> h(reinterpret_cast<const std::uint8_t*>(s.data()), s.size());
    assert(nvol::memchr('z', h) == 7777u);
    assert(nvol::memrchr('a', h) == 9999u);
    assert(nvol::memchr3('q', '\n', 'z', h) == 7777u);
    assert(!nvol::memchr2('q', 'w', h).has_value());
    assert(nvol::count('a', h) == 9998u);
    assert(!nvol::first_non_ascii(h).has_value());
    std::size_t lines = 0, last = 0;
    for (std::size_t i : nvol::memchr_iter('\n', h)) { lines++; last = i; }
    assert(lines == 1 && last == 9000u);
    nvol::memchr_iter it2('a', 'z', h);
    assert(it2.next_back() == 9999u && it2.next() == 0u);
    assert(nvol::memchr_iter('a', h).count() == 9998u);
    std::string pat = "aZa";
    s[100] = 'a'; s[101] = 'Z'; s[102] = 'a';
    std::span<const std::uint8_t> nd(reinterpret_cast<const std::uint8_t*>(pat.data()), pat.size());
    nvol::memmem::Finder mf(nd);
    assert(mf.find(h) == 100u);
    std::size_t hits = 0; mf.for_each(h, [&](std::size_t) { hits++; });
    assert(hits == 1);
    assert(nvol::memmem::find(h, nd) == 100u);
    std::vector<std::string> pats = {"Zaa", "aZa", "zz"};
    auto ps = nvol::packed::Searcher::build(pats);
    assert(ps.has_value());
    auto pm = ps->find(h);
    assert(pm && pm->pattern == 1 && pm->start == 100u && pm->end == 103u);
    std::size_t nm = 0; ps->for_each(h, [&](const nvol::packed::Match &) { nm++; });
    assert(nm == 1);
    std::puts("cpp smoke ok");
}
