// Odin's core:crypto ChaCha20 (Portable, Simd128, Simd256) against NVOL's generated Odin and
// RFC 8439, for PENDING C3's audit of odin-lang/Odin#7780 (the AVX2 code's non-inlined
// `_dq_round_simd256` read a result pointer the caller had not passed: garbage, or a crash).
// Each implementation runs every case at several stack depths, so that whatever an earlier,
// deeper call left on the stack differs between runs. run.sh builds it with each Odin and
// optimization level and prints one line per build.
package odin_chacha20_audit

import "core:crypto/chacha20"
import "core:fmt"
import "core:os"
import nv "nvol:odin"

rs: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> u8 { rs ~= rs << 13; rs ~= rs >> 7; rs ~= rs << 17; return u8(rs) }

LENS :: [?]int{0, 1, 63, 64, 65, 127, 128, 255, 256, 257, 511, 512, 513, 1000, 4096, 4099}

// out = Odin's (X)ChaCha20 of msg under key and nonce (12 or 24 bytes), from block `block`
odin_xor :: proc(impl: chacha20.Implementation, out, msg, key, nonce: []u8, block: u64) {
	ctx: chacha20.Context
	chacha20.init(&ctx, key, nonce, impl)
	chacha20.seek(&ctx, block)
	chacha20.xor_bytes(&ctx, out, msg)
	chacha20.reset(&ctx)
}

// the same call `depth` frames down, each frame with a 512-byte array that it fills, so the
// stack below is different garbage at each depth
at_depth :: proc(depth: int, impl: chacha20.Implementation, out, msg, key, nonce: []u8, block: u64) {
	pad: [512]u8
	for i in 0 ..< len(pad) { pad[i] = u8(depth * 37 + i) }
	if depth > 0 {
		at_depth(depth - 1, impl, out, msg, key, nonce, block + u64(pad[depth % 512] & 0))
		return
	}
	odin_xor(impl, out, msg, key, nonce, block)
}

main :: proc() {
	impls := [?]chacha20.Implementation{.Portable, .Simd128, .Simd256}
	names := [?]string{"Portable", "Simd128", "Simd256"}
	// an argument (Portable, Simd128 or Simd256) runs that implementation alone: a crash then
	// names its implementation
	only := len(os.args) > 1 ? os.args[1] : ""
	bad: [3]int
	runs := 0
	key: [32]u8
	nonce: [24]u8
	msg, want, got: [4099]u8
	for depth in ([]int{0, 1, 3, 7, 16, 40}) {
		for n in LENS {
			for x in 0 ..< 2 {                       // ChaCha20 (12-byte nonce), XChaCha20 (24)
				for i in 0 ..< 32 { key[i] = rnd() }
				for i in 0 ..< 24 { nonce[i] = rnd() }
				for i in 0 ..< n { msg[i] = rnd() }
				block := u64(rnd() % 5)
				if x == 0 {
					nv.nvol_chacha20_ietf_xor(&want[0], &msg[0], uint(n), &key[0], &nonce[0], u32(block))
				} else {
					nv.nvol_xchacha20_xor(&want[0], &msg[0], uint(n), &key[0], &nonce[0], block)
				}
				nl := x == 0 ? 12 : 24
				for impl, k in impls {
					if only != "" && only != names[k] { continue }
					for i in 0 ..< n { got[i] = 0 }
					at_depth(depth, impl, got[:n], msg[:n], key[:], nonce[:nl], block)
					runs += 1
					if string(got[:n]) != string(want[:n]) { bad[k] += 1 }
				}
			}
		}
	}
	// RFC 8439 A.1 #1: zero key and nonce, block 0
	z, ks: [64]u8
	zk: [32]u8
	zn: [12]u8
	a11 := [8]u8{0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90}
	for impl, k in impls {
		if only != "" && only != names[k] { continue }
		odin_xor(impl, ks[:], z[:], zk[:], zn[:], 0)
		if string(ks[:8]) != string(a11[:]) { bad[k] += 1 }
	}
	nv.nvol_chacha20_ietf_xor(&ks[0], &z[0], 64, &zk[0], &zn[0], 0)
	nvol_ok := string(ks[:8]) == string(a11[:])
	fmt.printf("cases %d; NVOL RFC 8439 A.1: %v;", runs / (only == "" ? 3 : 1), nvol_ok)
	for k in 0 ..< 3 { fmt.printf(" %s %d bad;", names[k], bad[k]) }
	fmt.println()
	if !nvol_ok || bad[0] + bad[1] + bad[2] != 0 { os.exit(1) }
}
