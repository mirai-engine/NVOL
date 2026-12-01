// C++ smoke test for the generated header-only nvol.hpp
#include "../../generated/cpp/nvol.hpp"
#include <cassert>
#include <cstdio>
#include <string>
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

int main() {
    chacha();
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
