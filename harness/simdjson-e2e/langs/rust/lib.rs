//! The generated Rust's simdjson kernels as C symbols, so that simdjson and the stage 1 and
//! stage 2 benches link them in place of the C (harness/simdjson-e2e/nvol-lib.sh).
#![allow(clippy::missing_safety_doc)]
#[path = "../../../../generated/rust/nvol.rs"]
#[allow(dead_code, unused)]
mod nvol;

#[no_mangle]
pub unsafe extern "C" fn nvol_json_index_raw(state: *mut u8, blocks: *const u8, nblocks: usize, idx: usize, out: *mut u8) -> usize {
    nvol::raw::nvol_json_index_raw(state, blocks, nblocks, idx, out)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_utf8_valid(p: *const u8, len: usize) -> usize {
    nvol::raw::nvol_utf8_valid(p, len)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_is_eight_digits(p: *const u8) -> u32 {
    nvol::raw::nvol_is_eight_digits(p)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_parse_eight_digits(p: *const u8) -> u32 {
    nvol::raw::nvol_parse_eight_digits(p)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_json_copy_and_find(src: *const u8, dst: *mut u8) -> u64 {
    nvol::raw::nvol_json_copy_and_find(src, dst)
}

/// The test hook (RUSTFLAGS=--cfg nvol_testing: every call then looks its path up again, so a
/// build for speed leaves it out and only runs the CPU's own path).
#[no_mangle]
pub extern "C" fn nvol_test_set_avx2(_v: i32) {
    #[cfg(nvol_testing)]
    nvol::raw::nvol_test_set_avx2(_v);
}
