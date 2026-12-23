// The ct functions of the generated Odin under valgrind (driver.c's cases), built by
// run-valgrind.sh with the generated package as the nvol collection and poison.c linked.
package ct

import "core:fmt"
import "core:os"
import "core:strings"
import nvol "nvol:odin"

foreign import poison "libpoison.a"
foreign poison {
	nvol_ct_secret :: proc "c" (p: rawptr, n: uint) ---
	nvol_ct_public :: proc "c" (p: rawptr, n: uint) ---
	nvol_ct_under_valgrind :: proc "c" () -> i32 ---
}

rs: u64 = 0x9E3779B97F4A7C15
rnd :: proc() -> u8 { rs ~= rs << 13; rs ~= rs >> 7; rs ~= rs << 17; return u8(rs) }

eq :: proc(a, b: []u8) -> u32 {
	n := uint(len(a))
	nvol_ct_secret(raw_data(a), n)
	nvol_ct_secret(raw_data(b), n)
	r := nvol.nvol_ct_eq(raw_data(a), raw_data(b), n)
	nvol_ct_public(&r, size_of(r))
	nvol_ct_public(raw_data(a), n)
	nvol_ct_public(raw_data(b), n)
	return r
}

// NVOL_CASES (harness/verify.sh --family): only these families, or all when it is empty
want :: proc(name: string) -> bool {
	v := os.get_env("NVOL_CASES", context.temp_allocator)
	if v == "" { return true }
	for c in strings.split_iterator(&v, " ") { if c == name { return true } }
	return false
}

main :: proc() {
	if nvol_ct_under_valgrind() == 0 {
		fmt.eprintln("not under valgrind: the check would prove nothing")
		os.exit(2)
	}
	failures := 0
	a, b: [1100]u8
	w: [1200]u8
	for n in ([]int{0, 1, 2, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 1024}) {
		for i in 0 ..< n { a[i] = rnd(); b[i] = a[i] }
		if eq(a[:n], b[:n]) != 1 { failures += 1; fmt.eprintln("FAIL ct_eq equal n=", n) }
		if n > 0 {
			for at in ([]int{0, n / 2, n - 1}) {
				bit := u8(1) << (rnd() & 7)
				b[at] ~= bit
				if eq(a[:n], b[:n]) != 0 { failures += 1; fmt.eprintln("FAIL ct_eq differ n=", n, "at=", at) }
				b[at] ~= bit
			}
		}
		for off in 0 ..< 3 {
			for i in 0 ..< len(w) { w[i] = rnd() | 1 }
			nvol_ct_secret(&w[8 + off], uint(n))
			nvol.nvol_wipe(raw_data(w[8 + off:]), uint(n))
			bad := 0
			for x, i in w {
				inside := i >= 8 + off && i < 8 + off + n
				if inside ? x != 0 : x == 0 { bad += 1 }
			}
			if bad != 0 { failures += 1; fmt.eprintln("FAIL wipe n=", n, "off=", off, ":", bad, "bytes wrong") }
		}
	}
	// every x86 path, SSE2 (3), SSSE3 (0), AVX2 (1), through the test hook: valgrind's CPU
	// has AVX2 (audit A14)
	for hook in ([]int{3, 0, 1}) {
	when ODIN_ARCH == .amd64 { nvol.nvol_test_set_avx2(hook) }
	// ChaCha: driver.c's cases (round trips with the key and the message secret, the
	// deterministic stream against the IETF stream of zeros, RFC 8439 A.1 #1)
	key, nonce: [32]u8
	m, c, d, z: [1100]u8
	for n in ([]int{0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031}) {
		if !want("chacha") { break }
		for i in 0 ..< 32 { key[i] = rnd() }
		for i in 0 ..< 24 { nonce[i] = rnd() }
		for i in 0 ..< n { m[i] = rnd() }
		N := uint(n)
		nvol_ct_secret(&key[0], 32)
		nvol_ct_secret(&m[0], N)
		for f in 0 ..< 7 {
			for pass in 0 ..< 2 {
				src := pass == 0 ? raw_data(m[:]) : raw_data(c[:])
				dst := pass == 0 ? raw_data(c[:]) : raw_data(d[:])
				k, nn := raw_data(key[:]), raw_data(nonce[:])
				switch f {
				case 0: nvol.nvol_chacha_ietf_xor(dst, src, N, k, nn, 9, 8)
				case 1: nvol.nvol_chacha_xor(dst, src, N, k, nn, 0xFFFF_FFFE, 12)
				case 2: nvol.nvol_chacha20_ietf_xor(dst, src, N, k, nn, 1)
				case 3: nvol.nvol_chacha20_xor(dst, src, N, k, nn, 0xFFFF_FFFE)
				case 4: nvol.nvol_xchacha20_xor(dst, src, N, k, nn, 0xFFFF_FFFE)
				case 5: nvol.nvol_chacha_xor(dst, src, N, k, nn, 0, 20)
				case: nvol.nvol_chacha_ietf_xor(dst, src, N, k, nn, 0, 12)
				}
			}
			nvol_ct_public(&d[0], N)
			nvol_ct_public(&m[0], N)
			if string(d[:n]) != string(m[:n]) { failures += 1; fmt.eprintln("FAIL chacha function", f, "n=", n) }
			nvol_ct_secret(&m[0], N)
		}
		sub: [32]u8
		nvol.nvol_hchacha20(raw_data(sub[:]), raw_data(key[:]), raw_data(nonce[:]))
		drg := "LibsodiumDRG"
		nvol.nvol_random_deterministic(raw_data(d[:]), N, raw_data(key[:]))
		nvol.nvol_chacha20_ietf_xor(raw_data(c[:]), raw_data(z[:]), N, raw_data(key[:]), raw_data(drg), 0)
		nvol_ct_public(&c[0], N)
		nvol_ct_public(&d[0], N)
		if string(c[:n]) != string(d[:n]) { failures += 1; fmt.eprintln("FAIL random_deterministic n=", n) }
		nvol_ct_public(&key[0], 32)
		nvol_ct_public(&m[0], N)
	}
	k0, n0: [32]u8
	z0, c0: [64]u8
	nvol_ct_secret(&k0[0], 32)
	nvol.nvol_chacha20_ietf_xor(raw_data(c0[:]), raw_data(z0[:]), 64, raw_data(k0[:]), raw_data(n0[:]), 0)
	nvol_ct_public(&c0[0], 64)
	a11 := [8]u8{0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90}
	if string(c0[:8]) != string(a11[:]) { failures += 1; fmt.eprintln("FAIL chacha20 RFC 8439 A.1 #1") }
	// Salsa20: driver.c's cases (round trips with the key and the message secret, XSalsa20
	// against Salsa20 under HSalsa20's subkey)
	for n in ([]int{0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031}) {
		if !want("salsa") { break }
		for i in 0 ..< 32 { key[i] = rnd() }
		for i in 0 ..< 24 { nonce[i] = rnd() }
		for i in 0 ..< n { m[i] = rnd() }
		N := uint(n)
		nvol_ct_secret(&key[0], 32)
		nvol_ct_secret(&m[0], N)
		for f in 0 ..< 6 {
			for pass in 0 ..< 2 {
				src := pass == 0 ? raw_data(m[:]) : raw_data(c[:])
				dst := pass == 0 ? raw_data(c[:]) : raw_data(d[:])
				k, nn := raw_data(key[:]), raw_data(nonce[:])
				switch f {
				case 0: nvol.nvol_salsa_xor(dst, src, N, k, nn, 0xFFFF_FFFE, 8)
				case 1: nvol.nvol_salsa_xor(dst, src, N, k, nn, 9, 12)
				case 2: nvol.nvol_salsa20_xor(dst, src, N, k, nn, 0xFFFF_FFFE)
				case 3: nvol.nvol_salsa2012_xor(dst, src, N, k, nn, 0)
				case 4: nvol.nvol_salsa208_xor(dst, src, N, k, nn, 1)
				case: nvol.nvol_xsalsa20_xor(dst, src, N, k, nn, 0xFFFF_FFFE)
				}
			}
			nvol_ct_public(&d[0], N)
			nvol_ct_public(&m[0], N)
			if string(d[:n]) != string(m[:n]) { failures += 1; fmt.eprintln("FAIL salsa function", f, "n=", n) }
			nvol_ct_secret(&m[0], N)
		}
		ssub: [32]u8
		nvol.nvol_hsalsa20(raw_data(ssub[:]), raw_data(key[:]), raw_data(nonce[:]))
		nvol.nvol_salsa20_xor(raw_data(c[:]), raw_data(z[:]), N, raw_data(ssub[:]), raw_data(nonce[16:]), 0)
		nvol.nvol_xsalsa20_xor(raw_data(d[:]), raw_data(z[:]), N, raw_data(key[:]), raw_data(nonce[:]), 0)
		nvol_ct_public(&c[0], N)
		nvol_ct_public(&d[0], N)
		if string(c[:n]) != string(d[:n]) { failures += 1; fmt.eprintln("FAIL xsalsa20 n=", n) }
		nvol_ct_public(&key[0], 32)
		nvol_ct_public(&ssub[0], 32)
		nvol_ct_public(&m[0], N)
	}
	// XSalsa20-Poly1305: driver.c's cases (seal, verify and open back; a changed tag refused
	// with zeros)
	for n in ([]int{0, 1, 31, 32, 33, 255, 300, 1031}) {
		if !want("secretbox") { break }
		for i in 0 ..< 32 { key[i] = rnd() }
		for i in 0 ..< 24 { nonce[i] = rnd() }
		for i in 0 ..< n { m[i] = rnd() }
		N := uint(n)
		stag: [16]u8
		nvol_ct_secret(&key[0], 32)
		nvol_ct_secret(&m[0], N)
		nvol.nvol_secretbox_detached(raw_data(c[:]), raw_data(stag[:]), raw_data(m[:]), N, raw_data(nonce[:]), raw_data(key[:]))
		nvol_ct_public(&c[0], N)
		nvol_ct_public(&stag[0], 16)
		for bad in 0 ..< 2 {
			if bad == 1 { stag[9] ~= 1 }
			v := nvol.nvol_secretbox_verify(raw_data(stag[:]), raw_data(c[:]), N, raw_data(nonce[:]), raw_data(key[:]))
			r := nvol.nvol_secretbox_open_detached(raw_data(d[:]), raw_data(c[:]), raw_data(stag[:]), N, raw_data(nonce[:]), raw_data(key[:]))
			nvol_ct_public(&v, 4)
			nvol_ct_public(&r, 4)
			nvol_ct_public(&d[0], N)
			nvol_ct_public(&m[0], N)
			zero := true
			for i in 0 ..< n { zero &&= d[i] == 0 }
			ok := bad == 1 ? (v == 0 && r == 1 && zero) : (v == 1 && r == 0 && string(d[:n]) == string(m[:n]))
			if !ok { failures += 1; fmt.eprintln("FAIL secretbox n=", n, "bad=", bad, "v=", v, "r=", r) }
			nvol_ct_secret(&m[0], N)
		}
		nvol_ct_public(&key[0], 32)
		nvol_ct_public(&m[0], N)
	}
	// AES: driver.c's cases (each key expanded, CTR there and back; the fallback without AES-NI)
	avail := nvol.nvol_aes_available()
	for bits in ([]int{128, 256}) {
		if !want("aes") { break }
		for n in ([]int{0, 1, 15, 16, 17, 127, 128, 129, 300, 1031}) {
			rk: [240]u8
			ctr: [16]u8
			for i in 0 ..< 32 { key[i] = rnd() }
			for i in 0 ..< 16 { ctr[i] = rnd() }
			for i in 0 ..< n { m[i] = rnd() }
			N := uint(n)
			nvol_ct_secret(&key[0], 32)
			nvol_ct_secret(&m[0], N)
			rounds := u32(10 if bits == 128 else 14)
			e := nvol.nvol_aes128_expand(&rk[0], &key[0]) if bits == 128 else nvol.nvol_aes256_expand(&rk[0], &key[0])
			r1 := nvol.nvol_aes_ctr_xor(&c[0], &m[0], N, &rk[0], rounds, &ctr[0])
			r2 := nvol.nvol_aes_ctr_xor(&d[0], &c[0], N, &rk[0], rounds, &ctr[0])
			nvol_ct_public(&d[0], N)
			nvol_ct_public(&m[0], N)
			ok := e == 0 && r1 == 0 && r2 == 0 && string(d[:n]) == string(m[:n])
			if !ok { failures += 1; fmt.eprintln("FAIL aes", bits, "n=", n, "avail=", avail, e, r1, r2) }
			nvol_ct_public(&key[0], 32)
			nvol_ct_public(&rk[0], 240)
			nvol_ct_public(&c[0], N)
		}
	}
	// AES-GCM: driver.c's cases (seal, verify and open back; a changed tag refused with zeros;
	// the fallback without AES-NI)
	for bits in ([]int{128, 256}) {
		if !want("gcm") { break }
		for n in ([]int{0, 1, 15, 16, 17, 127, 128, 129, 300, 1031}) {
			a := n % 40
			gst: [512]u8
			giv: [12]u8
			gad: [40]u8
			gtag: [16]u8
			for i in 0 ..< 32 { key[i] = rnd() }
			for i in 0 ..< 12 { giv[i] = rnd() }
			for i in 0 ..< a { gad[i] = rnd() }
			for i in 0 ..< n { m[i] = rnd() }
			N, A := uint(n), uint(a)
			nvol_ct_secret(&key[0], 32)
			nvol_ct_secret(&m[0], N)
			e := nvol.nvol_aes128gcm_init(&gst[0], &key[0]) if bits == 128 else nvol.nvol_aes256gcm_init(&gst[0], &key[0])
			seal := nvol.nvol_aes128gcm_encrypt if bits == 128 else nvol.nvol_aes256gcm_encrypt
			open := nvol.nvol_aes128gcm_decrypt if bits == 128 else nvol.nvol_aes256gcm_decrypt
			ver := nvol.nvol_aes128gcm_verify if bits == 128 else nvol.nvol_aes256gcm_verify
			r := seal(&c[0], &gtag[0], &m[0], N, &gad[0], A, &giv[0], &gst[0])
			nvol_ct_public(&c[0], N)
			nvol_ct_public(&gtag[0], 16)
			for bad in 0 ..< 2 {
				if bad == 1 { gtag[9] ~= 1 }
				v := ver(&gtag[0], &c[0], N, &gad[0], A, &giv[0], &gst[0])
				o := open(&d[0], &c[0], N, &gtag[0], &gad[0], A, &giv[0], &gst[0])
				nvol_ct_public(&v, 4)
				nvol_ct_public(&o, size_of(o))
				nvol_ct_public(&d[0], N)
				nvol_ct_public(&m[0], N)
				zero := true
				for i in 0 ..< n { zero &&= d[i] == 0 }
				ok := bad == 1 ? (e == 0 && r == 0 && v == 0 && o == 1 && zero) : (e == 0 && r == 0 && v == 1 && o == 0 && string(d[:n]) == string(m[:n]))
				if !ok { failures += 1; fmt.eprintln("FAIL aes-gcm", bits, "n=", n, "bad=", bad, e, r, v, o) }
				nvol_ct_secret(&m[0], N)
			}
			nvol_ct_public(&key[0], 32)
			nvol_ct_public(&gst[0], 512)
			nvol_ct_public(&m[0], N)
		}
	}
	// AES-XTS: driver.c's cases (each length encrypted and decrypted back; the fallback without AES-NI)
	for bits in ([]int{128, 256}) {
		if !want("xts") { break }
		for n in ([]int{16, 17, 31, 32, 127, 128, 129, 150, 300, 1031}) {
			xkey: [64]u8
			xst: [768]u8
			xtw: [16]u8
			for i in 0 ..< 64 { xkey[i] = rnd() }
			for i in 0 ..< 16 { xtw[i] = rnd() }
			for i in 0 ..< n { m[i] = rnd() }
			N := uint(n)
			nvol_ct_secret(&xkey[0], 64)
			nvol_ct_secret(&m[0], N)
			init := nvol.nvol_aes128xts_init if bits == 128 else nvol.nvol_aes256xts_init
			enc := nvol.nvol_aes128xts_encrypt if bits == 128 else nvol.nvol_aes256xts_encrypt
			dec := nvol.nvol_aes128xts_decrypt if bits == 128 else nvol.nvol_aes256xts_decrypt
			e := init(&xst[0], &xkey[0])
			r1 := enc(&c[0], &m[0], N, &xtw[0], &xst[0])
			r2 := dec(&d[0], &c[0], N, &xtw[0], &xst[0])
			nvol_ct_public(&d[0], N)
			nvol_ct_public(&m[0], N)
			ok := e == 0 && r1 == 0 && r2 == 0 && string(d[:n]) == string(m[:n])
			if !ok { failures += 1; fmt.eprintln("FAIL aes-xts", bits, "n=", n, "avail=", avail, e, r1, r2) }
			nvol_ct_public(&xkey[0], 64)
			nvol_ct_public(&xst[0], 768)
			nvol_ct_public(&c[0], N)
		}
	}
	// AEGIS: driver.c's cases (seal and open back; a changed tag refused with zeros; the
	// fallback without AES-NI)
	for wide in 0 ..< 2 {
		if !want("aegis") { break }
		for n, li in ([]int{0, 1, 15, 16, 17, 31, 32, 33, 300, 1031}) {
			a := n % 40
			tl := u32(32 if li & 1 == 1 else 16)
			gkey, gnonce: [32]u8
			gad: [40]u8
			gtag: [32]u8
			for i in 0 ..< 32 { gkey[i] = rnd(); gnonce[i] = rnd() }
			for i in 0 ..< a { gad[i] = rnd() }
			for i in 0 ..< n { m[i] = rnd() }
			N, A := uint(n), uint(a)
			nvol_ct_secret(&gkey[0], 32)
			nvol_ct_secret(&m[0], N)
			seal := nvol.nvol_aegis128l_encrypt if wide == 1 else nvol.nvol_aegis256_encrypt
			open := nvol.nvol_aegis128l_decrypt if wide == 1 else nvol.nvol_aegis256_decrypt
			r := seal(&c[0], &gtag[0], tl, &m[0], N, &gad[0], A, &gnonce[0], &gkey[0])
			nvol_ct_public(&c[0], N)
			nvol_ct_public(&gtag[0], 32)
			for bad in 0 ..< 2 {
				if bad == 1 { gtag[5] ~= 1 }
				o := open(&d[0], &c[0], N, &gtag[0], tl, &gad[0], A, &gnonce[0], &gkey[0])
				nvol_ct_public(&o, size_of(o))
				nvol_ct_public(&d[0], N)
				nvol_ct_public(&m[0], N)
				zero := true
				for i in 0 ..< n { zero &&= d[i] == 0 }
				ok := bad == 1 ? (r == 0 && o == 1 && zero) : (r == 0 && o == 0 && string(d[:n]) == string(m[:n]))
				if !ok { failures += 1; fmt.eprintln("FAIL aegis", wide, "n=", n, "bad=", bad, r, o) }
				nvol_ct_secret(&m[0], N)
			}
			nvol_ct_public(&gkey[0], 32)
			nvol_ct_public(&m[0], N)
		}
	}
	// BLAKE3: driver.c's cases (keyed_hash of secret data, whole against fed 100 bytes at a time)
	for n in ([]int{0, 1, 64, 65, 1024, 1025}) {
		if !want("blake3") { break }
		bkey: [32]u8
		bst: [2176]u8
		ba, bb: [64]u8
		for i in 0 ..< 32 { bkey[i] = rnd() }
		for i in 0 ..< n { m[i] = rnd() }
		N := uint(n)
		nvol_ct_secret(&bkey[0], 32)
		nvol_ct_secret(&m[0], N)
		_ = nvol.nvol_blake3_init_keyed(&bst[0], &bkey[0])
		_ = nvol.nvol_blake3_update(&bst[0], &m[0], N)
		_ = nvol.nvol_blake3_finalize(&bst[0], &ba[0], 64)
		_ = nvol.nvol_blake3_init_keyed(&bst[0], &bkey[0])
		for at := 0; at < n; at += 100 { _ = nvol.nvol_blake3_update(&bst[0], &m[at], uint(min(100, n - at))) }
		_ = nvol.nvol_blake3_finalize(&bst[0], &bb[0], 64)
		nvol_ct_public(&ba[0], 64)
		nvol_ct_public(&bb[0], 64)
		if ba != bb { failures += 1; fmt.eprintln("FAIL blake3 n=", n, ": whole and split differ") }
		nvol_ct_public(&bkey[0], 32)
		nvol_ct_public(&m[0], N)
		nvol_ct_public(&bst[0], 2176)
	}
	// BLAKE2b and BLAKE2s: driver.c's cases (keyed hashing of secret data, whole against fed 7
	// bytes at a time)
	for big in 0 ..< 2 {
		if !want("blake2") { break }
		half := 64 if big == 1 else 32
		for n in ([]int{0, 1, 63, 64, 65, 128, 129, 1000}) {
			b2key: [64]u8
			outs: [2][64]u8
			for i in 0 ..< half { b2key[i] = rnd() }
			for i in 0 ..< n { m[i] = rnd() }
			nvol_ct_secret(&b2key[0], uint(half))
			nvol_ct_secret(&m[0], uint(n))
			for split in 0 ..< 2 {
				b2st: [256]u8
				step := 7 if split == 1 else max(n, 1)
				if big == 1 { _ = nvol.nvol_blake2b_init(&b2st[0], uint(half), &b2key[0], uint(half)) } else { _ = nvol.nvol_blake2s_init(&b2st[0], uint(half), &b2key[0], uint(half)) }
				for at := 0; at < n; at += step {
					k := uint(min(step, n - at))
					if big == 1 { _ = nvol.nvol_blake2b_update(&b2st[0], &m[at], k) } else { _ = nvol.nvol_blake2s_update(&b2st[0], &m[at], k) }
				}
				if big == 1 { _ = nvol.nvol_blake2b_final(&b2st[0], &outs[split][0]) } else { _ = nvol.nvol_blake2s_final(&b2st[0], &outs[split][0]) }
				nvol_ct_public(&outs[split][0], 64)
				nvol_ct_public(&b2st[0], 256)
			}
			if string(outs[0][:half]) != string(outs[1][:half]) { failures += 1; fmt.eprintln("FAIL blake2", big, "n=", n) }
			nvol_ct_public(&b2key[0], uint(half))
			nvol_ct_public(&m[0], uint(n))
		}
	}
	// Poly1305: driver.c's cases (the one-shot tag equals the incremental one, key and message
	// secret)
	for n in ([]int{0, 1, 15, 16, 17, 33, 64, 255, 1031}) {
		if !want("poly1305") { break }
		for i in 0 ..< 32 { key[i] = rnd() }
		for i in 0 ..< n { m[i] = rnd() }
		N := uint(n)
		whole := n - n % 16
		cut := whole / 32 * 16
		t1, t2: [16]u8
		st: [64]u8
		nvol_ct_secret(&key[0], 32)
		nvol_ct_secret(&m[0], N)
		nvol.nvol_poly1305(&t1[0], &m[0], N, &key[0])
		nvol.nvol_poly1305_init(&st[0], &key[0])
		_ = nvol.nvol_poly1305_blocks(&st[0], &m[0], uint(cut), 1)
		_ = nvol.nvol_poly1305_blocks(&st[0], &m[cut], uint(whole - cut), 1)
		nvol.nvol_poly1305_finish(&t2[0], &st[0], &m[whole], uint(n % 16))
		nvol_ct_public(&t1[0], 16)
		nvol_ct_public(&t2[0], 16)
		nvol_ct_public(&key[0], 32)
		nvol_ct_public(&m[0], N)
		if t1 != t2 { failures += 1; fmt.eprintln("FAIL poly1305 n=", n, ": one-shot and incremental differ") }
	}
	// ChaCha20-Poly1305 and XChaCha20-Poly1305: driver.c's cases (a round trip; a changed tag
	// refused with the output zeroed, on the same branch-free path)
	ad: [20]u8
	for n in ([]int{0, 1, 17, 64, 255, 300, 1031}) {
		if !want("aead") { break }
		for x in ([]bool{false, true}) {
			for i in 0 ..< 32 { key[i] = rnd() }
			for i in 0 ..< 24 { nonce[i] = rnd() }
			na := n % 19
			for i in 0 ..< na { ad[i] = rnd() }
			for i in 0 ..< n { m[i] = rnd() }
			N, NA := uint(n), uint(na)
			tag: [16]u8
			nvol_ct_secret(&key[0], 32)
			nvol_ct_secret(&m[0], N)
			if x {
				_ = nvol.nvol_xchacha20_poly1305_ietf_encrypt(&c[0], &tag[0], &m[0], N, &ad[0], NA, &nonce[0], &key[0])
			} else {
				_ = nvol.nvol_chacha20_poly1305_ietf_encrypt(&c[0], &tag[0], &m[0], N, &ad[0], NA, &nonce[0], &key[0])
			}
			nvol_ct_public(&c[0], N)
			nvol_ct_public(&tag[0], 16)
			for bad in ([]bool{false, true}) {
				if bad { tag[5] ~= 1 }
				v := x ? nvol.nvol_xchacha20_poly1305_ietf_verify(&tag[0], &c[0], N, &ad[0], NA, &nonce[0], &key[0]) : nvol.nvol_chacha20_poly1305_ietf_verify(&tag[0], &c[0], N, &ad[0], NA, &nonce[0], &key[0])
				r := x ? nvol.nvol_xchacha20_poly1305_ietf_decrypt(&d[0], &c[0], N, &tag[0], &ad[0], NA, &nonce[0], &key[0]) : nvol.nvol_chacha20_poly1305_ietf_decrypt(&d[0], &c[0], N, &tag[0], &ad[0], NA, &nonce[0], &key[0])
				nvol_ct_public(&v, size_of(v))
				nvol_ct_public(&r, size_of(r))
				nvol_ct_public(&d[0], N)
				nvol_ct_public(&m[0], N)
				zero := true
				for i in 0 ..< n { if d[i] != 0 { zero = false } }
				good := bad ? (v == 0 && r == 1 && zero) : (v == 1 && r == 0 && string(d[:n]) == string(m[:n]))
				if !good { failures += 1; fmt.eprintln("FAIL aead x=", x, "n=", n, "bad=", bad, "v=", v, "r=", r) }
				nvol_ct_secret(&m[0], N)
			}
			nvol_ct_public(&key[0], 32)
			nvol_ct_public(&m[0], N)
		}
	}
	}
	when ODIN_ARCH == .amd64 { nvol.nvol_test_set_avx2(-1) }
	if failures != 0 { os.exit(1) }
	fmt.println("ct functions under valgrind: ok")
}
