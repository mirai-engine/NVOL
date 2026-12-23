//! The generated Rust's kernels as C symbols, for bench.c (bench-langs.sh).
//! Written by harness/crypto-e2e/langs/gen_exports.py from generated/c/nvol.h: do not edit.
#![allow(clippy::missing_safety_doc)]
#[path = "../../../../generated/rust/nvol.rs"]
#[allow(dead_code, unused)]
mod nvol;

#[no_mangle]
pub unsafe extern "C" fn nvol_chacha20_ietf_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8, nonce: *const u8, counter: u32) -> usize {
    nvol::raw::nvol_chacha20_ietf_xor(out, msg, len, key, nonce, counter)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_xchacha20_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8, nonce: *const u8, counter: u64) -> usize {
    nvol::raw::nvol_xchacha20_xor(out, msg, len, key, nonce, counter)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_chacha_ietf_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8, nonce: *const u8, counter: u32, rounds: u32) -> usize {
    nvol::raw::nvol_chacha_ietf_xor(out, msg, len, key, nonce, counter, rounds)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_poly1305(out: *mut u8, msg: *const u8, len: usize, key: *const u8) -> usize {
    nvol::raw::nvol_poly1305(out, msg, len, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_chacha20_poly1305_ietf_encrypt(c: *mut u8, tag: *mut u8, m: *const u8, mlen: usize, ad: *const u8, adlen: usize, nonce: *const u8, key: *const u8) -> usize {
    nvol::raw::nvol_chacha20_poly1305_ietf_encrypt(c, tag, m, mlen, ad, adlen, nonce, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_xchacha20_poly1305_ietf_encrypt(c: *mut u8, tag: *mut u8, m: *const u8, mlen: usize, ad: *const u8, adlen: usize, nonce: *const u8, key: *const u8) -> usize {
    nvol::raw::nvol_xchacha20_poly1305_ietf_encrypt(c, tag, m, mlen, ad, adlen, nonce, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_salsa20_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8, nonce: *const u8, counter: u64) -> usize {
    nvol::raw::nvol_salsa20_xor(out, msg, len, key, nonce, counter)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_xsalsa20_xor(out: *mut u8, msg: *const u8, len: usize, key: *const u8, nonce: *const u8, counter: u64) -> usize {
    nvol::raw::nvol_xsalsa20_xor(out, msg, len, key, nonce, counter)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_secretbox_detached(c: *mut u8, tag: *mut u8, m: *const u8, mlen: usize, nonce: *const u8, key: *const u8) -> usize {
    nvol::raw::nvol_secretbox_detached(c, tag, m, mlen, nonce, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes128_expand(rk: *mut u8, key: *const u8) -> usize {
    nvol::raw::nvol_aes128_expand(rk, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes256_expand(rk: *mut u8, key: *const u8) -> usize {
    nvol::raw::nvol_aes256_expand(rk, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes_ctr_xor(out: *mut u8, msg: *const u8, len: usize, rk: *const u8, rounds: u32, ctr: *const u8) -> usize {
    nvol::raw::nvol_aes_ctr_xor(out, msg, len, rk, rounds, ctr)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes128gcm_init(st: *mut u8, key: *const u8) -> usize {
    nvol::raw::nvol_aes128gcm_init(st, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes128gcm_encrypt(c: *mut u8, tag: *mut u8, m: *const u8, mlen: usize, ad: *const u8, adlen: usize, iv: *const u8, st: *const u8) -> usize {
    nvol::raw::nvol_aes128gcm_encrypt(c, tag, m, mlen, ad, adlen, iv, st)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes256gcm_init(st: *mut u8, key: *const u8) -> usize {
    nvol::raw::nvol_aes256gcm_init(st, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes256gcm_encrypt(c: *mut u8, tag: *mut u8, m: *const u8, mlen: usize, ad: *const u8, adlen: usize, iv: *const u8, st: *const u8) -> usize {
    nvol::raw::nvol_aes256gcm_encrypt(c, tag, m, mlen, ad, adlen, iv, st)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes128xts_init(st: *mut u8, key: *const u8) -> usize {
    nvol::raw::nvol_aes128xts_init(st, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes128xts_encrypt(out: *mut u8, inp: *const u8, len: usize, tweak: *const u8, st: *const u8) -> usize {
    nvol::raw::nvol_aes128xts_encrypt(out, inp, len, tweak, st)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes256xts_init(st: *mut u8, key: *const u8) -> usize {
    nvol::raw::nvol_aes256xts_init(st, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aes256xts_encrypt(out: *mut u8, inp: *const u8, len: usize, tweak: *const u8, st: *const u8) -> usize {
    nvol::raw::nvol_aes256xts_encrypt(out, inp, len, tweak, st)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aegis128l_encrypt(c: *mut u8, tag: *mut u8, taglen: u32, m: *const u8, mlen: usize, ad: *const u8, adlen: usize, nonce: *const u8, key: *const u8) -> usize {
    nvol::raw::nvol_aegis128l_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_aegis256_encrypt(c: *mut u8, tag: *mut u8, taglen: u32, m: *const u8, mlen: usize, ad: *const u8, adlen: usize, nonce: *const u8, key: *const u8) -> usize {
    nvol::raw::nvol_aegis256_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce, key)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake3_init(st: *mut u8) -> u32 {
    nvol::raw::nvol_blake3_init(st)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake3_update(st: *mut u8, inp: *const u8, len: usize) -> u32 {
    nvol::raw::nvol_blake3_update(st, inp, len)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake3_finalize(st: *mut u8, out: *mut u8, outlen: usize) -> u32 {
    nvol::raw::nvol_blake3_finalize(st, out, outlen)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake2b_init(st: *mut u8, outlen: usize, key: *const u8, keylen: usize) -> u32 {
    nvol::raw::nvol_blake2b_init(st, outlen, key, keylen)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake2b_update(st: *mut u8, inp: *const u8, len: usize) -> u32 {
    nvol::raw::nvol_blake2b_update(st, inp, len)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake2b_final(st: *mut u8, out: *mut u8) -> u32 {
    nvol::raw::nvol_blake2b_final(st, out)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake2s_init(st: *mut u8, outlen: usize, key: *const u8, keylen: usize) -> u32 {
    nvol::raw::nvol_blake2s_init(st, outlen, key, keylen)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake2s_update(st: *mut u8, inp: *const u8, len: usize) -> u32 {
    nvol::raw::nvol_blake2s_update(st, inp, len)
}

#[no_mangle]
pub unsafe extern "C" fn nvol_blake2s_final(st: *mut u8, out: *mut u8) -> u32 {
    nvol::raw::nvol_blake2s_final(st, out)
}
