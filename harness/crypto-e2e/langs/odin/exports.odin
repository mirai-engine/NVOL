// The generated Odin's kernels as C symbols, for bench.c (bench-langs.sh: a static library).
// Written by harness/crypto-e2e/langs/gen_exports.py from generated/c/nvol.h: do not edit.
package nvol_crypto_odin

import nv "nvol:odin"

@(export, link_name = "nvol_chacha20_ietf_xor")
chacha20_ietf_xor :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, key: [^]u8, nonce: [^]u8, counter: u32) -> uint {
	return nv.nvol_chacha20_ietf_xor(out, msg, len, key, nonce, counter)
}

@(export, link_name = "nvol_xchacha20_xor")
xchacha20_xor :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, key: [^]u8, nonce: [^]u8, counter: u64) -> uint {
	return nv.nvol_xchacha20_xor(out, msg, len, key, nonce, counter)
}

@(export, link_name = "nvol_chacha_ietf_xor")
chacha_ietf_xor :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, key: [^]u8, nonce: [^]u8, counter: u32, rounds: u32) -> uint {
	return nv.nvol_chacha_ietf_xor(out, msg, len, key, nonce, counter, rounds)
}

@(export, link_name = "nvol_poly1305")
poly1305 :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, key: [^]u8) -> uint {
	return nv.nvol_poly1305(out, msg, len, key)
}

@(export, link_name = "nvol_chacha20_poly1305_ietf_encrypt")
chacha20_poly1305_ietf_encrypt :: proc "c" (c: [^]u8, tag: [^]u8, m: [^]u8, mlen: uint, ad: [^]u8, adlen: uint, nonce: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_chacha20_poly1305_ietf_encrypt(c, tag, m, mlen, ad, adlen, nonce, key)
}

@(export, link_name = "nvol_xchacha20_poly1305_ietf_encrypt")
xchacha20_poly1305_ietf_encrypt :: proc "c" (c: [^]u8, tag: [^]u8, m: [^]u8, mlen: uint, ad: [^]u8, adlen: uint, nonce: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_xchacha20_poly1305_ietf_encrypt(c, tag, m, mlen, ad, adlen, nonce, key)
}

@(export, link_name = "nvol_salsa20_xor")
salsa20_xor :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, key: [^]u8, nonce: [^]u8, counter: u64) -> uint {
	return nv.nvol_salsa20_xor(out, msg, len, key, nonce, counter)
}

@(export, link_name = "nvol_xsalsa20_xor")
xsalsa20_xor :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, key: [^]u8, nonce: [^]u8, counter: u64) -> uint {
	return nv.nvol_xsalsa20_xor(out, msg, len, key, nonce, counter)
}

@(export, link_name = "nvol_secretbox_detached")
secretbox_detached :: proc "c" (c: [^]u8, tag: [^]u8, m: [^]u8, mlen: uint, nonce: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_secretbox_detached(c, tag, m, mlen, nonce, key)
}

@(export, link_name = "nvol_aes128_expand")
aes128_expand :: proc "c" (rk: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aes128_expand(rk, key)
}

@(export, link_name = "nvol_aes256_expand")
aes256_expand :: proc "c" (rk: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aes256_expand(rk, key)
}

@(export, link_name = "nvol_aes_ctr_xor")
aes_ctr_xor :: proc "c" (out: [^]u8, msg: [^]u8, len: uint, rk: [^]u8, rounds: u32, ctr: [^]u8) -> uint {
	return nv.nvol_aes_ctr_xor(out, msg, len, rk, rounds, ctr)
}

@(export, link_name = "nvol_aes128gcm_init")
aes128gcm_init :: proc "c" (st: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aes128gcm_init(st, key)
}

@(export, link_name = "nvol_aes128gcm_encrypt")
aes128gcm_encrypt :: proc "c" (c: [^]u8, tag: [^]u8, m: [^]u8, mlen: uint, ad: [^]u8, adlen: uint, iv: [^]u8, st: [^]u8) -> uint {
	return nv.nvol_aes128gcm_encrypt(c, tag, m, mlen, ad, adlen, iv, st)
}

@(export, link_name = "nvol_aes256gcm_init")
aes256gcm_init :: proc "c" (st: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aes256gcm_init(st, key)
}

@(export, link_name = "nvol_aes256gcm_encrypt")
aes256gcm_encrypt :: proc "c" (c: [^]u8, tag: [^]u8, m: [^]u8, mlen: uint, ad: [^]u8, adlen: uint, iv: [^]u8, st: [^]u8) -> uint {
	return nv.nvol_aes256gcm_encrypt(c, tag, m, mlen, ad, adlen, iv, st)
}

@(export, link_name = "nvol_aes128xts_init")
aes128xts_init :: proc "c" (st: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aes128xts_init(st, key)
}

@(export, link_name = "nvol_aes128xts_encrypt")
aes128xts_encrypt :: proc "c" (out: [^]u8, inp: [^]u8, len: uint, tweak: [^]u8, st: [^]u8) -> uint {
	return nv.nvol_aes128xts_encrypt(out, inp, len, tweak, st)
}

@(export, link_name = "nvol_aes256xts_init")
aes256xts_init :: proc "c" (st: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aes256xts_init(st, key)
}

@(export, link_name = "nvol_aes256xts_encrypt")
aes256xts_encrypt :: proc "c" (out: [^]u8, inp: [^]u8, len: uint, tweak: [^]u8, st: [^]u8) -> uint {
	return nv.nvol_aes256xts_encrypt(out, inp, len, tweak, st)
}

@(export, link_name = "nvol_aegis128l_encrypt")
aegis128l_encrypt :: proc "c" (c: [^]u8, tag: [^]u8, taglen: u32, m: [^]u8, mlen: uint, ad: [^]u8, adlen: uint, nonce: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aegis128l_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce, key)
}

@(export, link_name = "nvol_aegis256_encrypt")
aegis256_encrypt :: proc "c" (c: [^]u8, tag: [^]u8, taglen: u32, m: [^]u8, mlen: uint, ad: [^]u8, adlen: uint, nonce: [^]u8, key: [^]u8) -> uint {
	return nv.nvol_aegis256_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce, key)
}

@(export, link_name = "nvol_blake3_init")
blake3_init :: proc "c" (st: [^]u8) -> u32 {
	return nv.nvol_blake3_init(st)
}

@(export, link_name = "nvol_blake3_update")
blake3_update :: proc "c" (st: [^]u8, inp: [^]u8, len: uint) -> u32 {
	return nv.nvol_blake3_update(st, inp, len)
}

@(export, link_name = "nvol_blake3_finalize")
blake3_finalize :: proc "c" (st: [^]u8, out: [^]u8, outlen: uint) -> u32 {
	return nv.nvol_blake3_finalize(st, out, outlen)
}

@(export, link_name = "nvol_blake2b_init")
blake2b_init :: proc "c" (st: [^]u8, outlen: uint, key: [^]u8, keylen: uint) -> u32 {
	return nv.nvol_blake2b_init(st, outlen, key, keylen)
}

@(export, link_name = "nvol_blake2b_update")
blake2b_update :: proc "c" (st: [^]u8, inp: [^]u8, len: uint) -> u32 {
	return nv.nvol_blake2b_update(st, inp, len)
}

@(export, link_name = "nvol_blake2b_final")
blake2b_final :: proc "c" (st: [^]u8, out: [^]u8) -> u32 {
	return nv.nvol_blake2b_final(st, out)
}

@(export, link_name = "nvol_blake2s_init")
blake2s_init :: proc "c" (st: [^]u8, outlen: uint, key: [^]u8, keylen: uint) -> u32 {
	return nv.nvol_blake2s_init(st, outlen, key, keylen)
}

@(export, link_name = "nvol_blake2s_update")
blake2s_update :: proc "c" (st: [^]u8, inp: [^]u8, len: uint) -> u32 {
	return nv.nvol_blake2s_update(st, inp, len)
}

@(export, link_name = "nvol_blake2s_final")
blake2s_final :: proc "c" (st: [^]u8, out: [^]u8) -> u32 {
	return nv.nvol_blake2s_final(st, out)
}
