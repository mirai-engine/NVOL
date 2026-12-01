// The generated Odin's ChaCha20 and Poly1305 as C symbols, for bench.c (bench-langs.sh: a static library).
package nvol_chacha_odin

import nv "nvol:odin"

@(export, link_name = "nvol_chacha20_ietf_xor")
chacha20_ietf_xor :: proc "c" (out, msg: [^]u8, n: uint, key, nonce: [^]u8, counter: u32) -> uint {
	return nv.nvol_chacha20_ietf_xor(out, msg, n, key, nonce, counter)
}

@(export, link_name = "nvol_xchacha20_xor")
xchacha20_xor :: proc "c" (out, msg: [^]u8, n: uint, key, nonce: [^]u8, counter: u64) -> uint {
	return nv.nvol_xchacha20_xor(out, msg, n, key, nonce, counter)
}

@(export, link_name = "nvol_poly1305")
poly1305 :: proc "c" (out, msg: [^]u8, n: uint, key: [^]u8) -> uint {
	return nv.nvol_poly1305(out, msg, n, key)
}
