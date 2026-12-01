// The generated C++ header's ChaCha20 and Poly1305 as C symbols, for bench.c (bench-langs.sh).
#include <cstddef>
#include <cstdint>
#include "nvol.hpp"

extern "C" {
size_t nvol_chacha20_ietf_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key,
                              const uint8_t *nonce, uint32_t counter) {
    return nvol::raw::nvol_chacha20_ietf_xor(out, msg, len, key, nonce, counter);
}
size_t nvol_xchacha20_xor(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key,
                          const uint8_t *nonce, uint64_t counter) {
    return nvol::raw::nvol_xchacha20_xor(out, msg, len, key, nonce, counter);
}
size_t nvol_poly1305(uint8_t *out, const uint8_t *msg, size_t len, const uint8_t *key) {
    return nvol::raw::nvol_poly1305(out, msg, len, key);
}
}
