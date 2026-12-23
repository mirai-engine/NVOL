// The generated C++ header's simdjson kernels as C symbols, so that simdjson and the stage 1 and
// stage 2 benches link them in place of the C (harness/simdjson-e2e/nvol-lib.sh). The header has
// no test hook: only the CPU's own path runs.
#include "nvol.hpp"

extern "C" {
size_t nvol_json_index_raw(uint8_t *state, const uint8_t *blocks, size_t nblocks, size_t idx, uint8_t *out) {
    return nvol::raw::nvol_json_index_raw(state, blocks, nblocks, idx, out);
}
size_t nvol_utf8_valid(const uint8_t *p, size_t len) { return nvol::raw::nvol_utf8_valid(p, len); }
uint32_t nvol_is_eight_digits(const uint8_t *p) { return nvol::raw::nvol_is_eight_digits(p); }
uint32_t nvol_parse_eight_digits(const uint8_t *p) { return nvol::raw::nvol_parse_eight_digits(p); }
uint64_t nvol_json_copy_and_find(const uint8_t *src, uint8_t *dst) { return nvol::raw::nvol_json_copy_and_find(src, dst); }
void nvol_test_set_avx2(int) {}
}
