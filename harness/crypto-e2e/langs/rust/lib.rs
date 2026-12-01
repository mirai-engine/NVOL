//! The generated Rust's ChaCha20 and Poly1305 as C symbols, for bench.c (bench-langs.sh).
#![allow(clippy::missing_safety_doc)]
#[path = "../../../../generated/rust/nvol.rs"]
#[allow(dead_code, unused)]
mod nvol;

#[no_mangle]
pub unsafe extern "C" fn nvol_chacha20_ietf_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8,
                                                nonce: *const u8, counter: u32) -> usize {
    nvol::raw::nvol_chacha20_ietf_xor(out, msg, len, key, nonce, counter)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_xchacha20_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8,
                                            nonce: *const u8, counter: u64) -> usize {
    nvol::raw::nvol_xchacha20_xor(out, msg, len, key, nonce, counter)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_poly1305(out: *mut u8, msg: *const u8, len: usize, key: *const u8) -> usize {
    nvol::raw::nvol_poly1305(out, msg, len, key)
}
