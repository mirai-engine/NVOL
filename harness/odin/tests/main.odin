// Differential tests for the NVOL-generated Odin package against naive Odin
// references (the same cases as the Rust harness). Run:
//   odin run harness/odin/tests -collection:nvol=generated -o:speed
// x86_64 runs everything four times (test hook): AVX2, the baseline SSE2/SSSE3 paths,
// SSE4.2 without AVX2 (which only the negated byte-set search uses), and SSE2 alone (ChaCha's
// SSE2 core; the other families need SSSE3 there).
package tests

import "core:fmt"
import "core:math"
import "core:os"
import nvol "nvol:odin"

Rng :: struct { s: u64 }
next :: proc(r: ^Rng) -> u64 { r.s ~= r.s << 13; r.s ~= r.s >> 7; r.s ~= r.s << 17; return r.s }
below :: proc(r: ^Rng, n: int) -> int { return int(next(r) % u64(n)) }

failures := 0
check :: proc(cond: bool, what: string, args: ..any) {
	if !cond {
		failures += 1
		if failures < 20 { fmt.eprintln("FAIL", what, args) }
	}
}

has :: proc(ns: []u8, b: u8) -> bool { for n in ns { if n == b { return true } }; return false }
naive_find :: proc(ns: []u8, h: []u8) -> (int, bool) { for b, i in h { if has(ns, b) { return i, true } }; return -1, false }
naive_rfind :: proc(ns: []u8, h: []u8) -> (int, bool) {
	for i := len(h) - 1; i >= 0; i -= 1 { if has(ns, h[i]) { return i, true } }
	return -1, false
}
naive_count :: proc(n: u8, h: []u8) -> int { c := 0; for b in h { if b == n { c += 1 } }; return c }
naive_ascii :: proc(h: []u8) -> (int, bool) { for b, i in h { if b >= 0x80 { return i, true } }; return -1, false }
naive_memmem :: proc(h, n: []u8) -> (int, bool) {
	if len(n) > len(h) { return -1, false }
	outer: for i in 0..=len(h) - len(n) {
		for j in 0..<len(n) { if h[i + j] != n[j] { continue outer } }
		return i, true
	}
	return -1, false
}
naive_lf :: proc(pats: []string, h: []u8, start, end: int) -> (nvol.Teddy_Match, bool) {
	for at in start..<end {
		for p, pid in pats {
			if at + len(p) <= end && string(h[at:at + len(p)]) == p { return {pid, at, at + len(p)}, true }
		}
	}
	return {}, false
}

positional :: proc() {
	rng := Rng{0x9E3779B97F4A7C15}
	buf := make([]u8, 300 + 128)
	defer delete(buf)
	for ln in 0..<300 {
		for off in 0..<64 {
			pos := [5]int{-1, 0, ln / 2, max(ln - 1, 0), ln > 0 ? below(&rng, ln) : 0}
			for p in pos {
				if ln == 0 && p >= 0 { continue }
				for hit in ([2]u8{'z', 0x80}) {
					for &b in buf { b = 'a' }
					if off > 0 { buf[off - 1] = hit }
					buf[off + ln] = hit
					if p >= 0 { buf[off + p] = hit }
					h := buf[off:off + ln]
					n := [3]u8{'x', 'y', hit}
					a, aok := nvol.memchr(hit, h); b, bok := naive_find(n[2:], h)
					check(a == b && aok == bok, "memchr", ln, off, p)
					a, aok = nvol.memrchr(hit, h); b, bok = naive_rfind(n[2:], h)
					check(a == b && aok == bok, "memrchr", ln, off, p)
					a, aok = nvol.memchr2(n[1], hit, h); b, bok = naive_find(n[1:], h)
					check(a == b && aok == bok, "memchr2", ln, off, p)
					a, aok = nvol.memrchr2(n[1], hit, h); b, bok = naive_rfind(n[1:], h)
					check(a == b && aok == bok, "memrchr2", ln, off, p)
					a, aok = nvol.memchr3(n[0], n[1], hit, h); b, bok = naive_find(n[:], h)
					check(a == b && aok == bok, "memchr3", ln, off, p)
					a, aok = nvol.memrchr3(n[0], n[1], hit, h); b, bok = naive_rfind(n[:], h)
					check(a == b && aok == bok, "memrchr3", ln, off, p)
					check(nvol.count(hit, h) == naive_count(hit, h), "count", ln, off, p)
					check(nvol.count_parity(hit, h) == naive_count(hit, h), "count_parity", ln, off, p)
					a, aok = nvol.first_non_ascii(h); b, bok = naive_ascii(h)
					check(a == b && aok == bok, "first_non_ascii", ln, off, p)
				}
			}
		}
	}
}

iterators :: proc() {
	rng := Rng{77}
	for _ in 0..<1500 {
		ln := below(&rng, 3000)
		h := make([]u8, ln); defer delete(h)
		alph := "ab\nc"
		for &b in h { b = alph[below(&rng, 4)] }
		want := 0
		for b in h { if b == '\n' || b == 'c' { want += 1 } }
		it := nvol.memchr_iter(h, '\n', 'c')
		got, last := 0, -1
		for {
			i, ok := nvol.memchr_iter_next(&it)
			if !ok { break }
			check(i > last && (h[i] == '\n' || h[i] == 'c'), "iter order")
			last = i; got += 1
		}
		check(got == want, "iter count", got, want)
		// interleaved front/back meets in the middle without overlap
		it2 := nvol.memchr_iter(h, '\n')
		seen := 0
		for k := 0; ; k += 1 {
			ok: bool
			if k % 3 == 0 { _, ok = nvol.memchr_iter_next_back(&it2) } else { _, ok = nvol.memchr_iter_next(&it2) }
			if !ok { break }
			seen += 1
		}
		check(seen == naive_count('\n', h), "iter both ends")
		it3 := nvol.memchr_iter(h, '\n')
		check(nvol.memchr_iter_count(&it3) == naive_count('\n', h), "iter count kernel")
	}
}

memmem_tests :: proc() {
	rng := Rng{4242}
	alphas := [4]string{"ab", "abc", "a", "the quick brown fox"}
	lens := [14]int{0, 1, 5, 15, 16, 17, 31, 33, 48, 64, 100, 200, 400, 3000}
	nls := [14]int{0, 1, 2, 3, 4, 7, 8, 16, 31, 32, 33, 40, 64, 80}
	for _ in 0..<20000 {
		alpha := alphas[below(&rng, 4)]
		hl := lens[below(&rng, 14)]
		h := make([]u8, hl); defer delete(h)
		for &b in h { b = alpha[below(&rng, len(alpha))] }
		nl := nls[below(&rng, 14)]
		n := make([]u8, nl); defer delete(n)
		switch below(&rng, 3) {
		case 0:
			if hl >= nl { o := below(&rng, hl - nl + 1); copy(n, h[o:o + nl]) } else { for &b in n { b = alpha[below(&rng, len(alpha))] } }
		case 1:
			u := 1 + below(&rng, 3)
			unit: [3]u8
			for i in 0..<u { unit[i] = alpha[below(&rng, len(alpha))] }
			for i in 0..<nl { n[i] = unit[i % u] }
		case:
			for &b in n { b = alpha[below(&rng, len(alpha))] }
		}
		f := nvol.memmem_finder(n)
		a, aok := nvol.memmem_find(&f, h)
		b, bok := naive_memmem(h, n)
		check(a == b && aok == bok, "memmem finder", hl, nl)
		a, aok = nvol.memmem(h, n)
		check(a == b && aok == bok, "memmem one-shot", hl, nl)
	}
}

teddy_tests :: proc() {
	rng := Rng{9001}
	alphas := [4]string{"ab", "abcd", "the quick brown fox", "aA01"}
	npats := [13]int{1, 2, 3, 5, 8, 9, 16, 17, 32, 33, 40, 64, 65}
	lrange := [8][2]int{{1, 1}, {1, 3}, {2, 2}, {2, 5}, {3, 3}, {3, 8}, {4, 4}, {4, 9}}
	hls := [16]int{0, 5, 16, 17, 18, 19, 31, 32, 33, 34, 35, 48, 64, 100, 300, 2000}
	built := 0
	for _ in 0..<12000 {
		alpha := alphas[below(&rng, 4)]
		np := npats[below(&rng, 13)]
		lr := lrange[below(&rng, 8)]
		hl := hls[below(&rng, 16)]
		h := make([]u8, hl); defer delete(h)
		for &b in h { b = alpha[below(&rng, len(alpha))] }
		pats := make([]string, np); defer delete(pats)
		storage := make([dynamic]u8, 0, np * 9); defer delete(storage)
		for i in 0..<np {
			ln := lr[0] + below(&rng, lr[1] - lr[0] + 1)
			st := len(storage)
			if hl >= ln && below(&rng, 3) == 0 {
				o := below(&rng, hl - ln + 1)
				append(&storage, ..h[o:o + ln])
			} else {
				for _ in 0..<ln { append(&storage, alpha[below(&rng, len(alpha))]) }
			}
			pats[i] = string(storage[st:st + ln])
		}
		minlen := 1 << 30
		for p in pats { minlen = min(minlen, len(p)) }
		m := min(4, minlen)
		when ODIN_ARCH == .amd64 {
			want_build := np <= 64 && !(m == 1 && np > 16)
		} else {
			want_build := np <= 64          // aho-corasick's NEON branch never rejects
		}
		t, ok := nvol.teddy_build(pats)
		check(ok == want_build, "teddy buildable", np, m)
		if !ok { continue }
		defer nvol.teddy_destroy(&t)
		built += 1
		start := below(&rng, 4) == 0 ? below(&rng, hl + 1) : 0
		end := below(&rng, 4) == 0 ? start + below(&rng, hl - start + 1) : hl
		x, xok := nvol.teddy_find_in(&t, h, start, end)
		y, yok := naive_lf(pats, h, start, end)
		check(xok == yok && x == y, "teddy find_in", np, hl, start, end, x, y)
	}
	check(built > 6000, "teddy built enough", built)
}

// Random byte set: range sets, unique-nibble sets, 7-16 distinct bytes without 0 (the
// pcmpistri member list of the SSE4.2 entry) and arbitrary small/large sets.
rand_set :: proc(rng: ^Rng, out: ^[dynamic]u8) {
	clear(out)
	pool := [13]u8{0x00, 0x0A, 0x41, 0x5A, 0x61, 0x7A, 0x7F, 0x80, 0x8F, 0x9A, 0xC3, 0xF0, 0xFF}
	switch below(rng, 5) {
	case 0:      // low range [0, t] plus 0-4 bytes above it
		T := [8]int{1, 5, 8, 31, 31, 64, 200, 255}
		t := T[below(rng, 8)]
		for b in 0..=t { append(out, u8(b)) }
		for _ in 0..<below(rng, 5) { if t < 255 { append(out, u8(t + 1 + below(rng, 255 - t))) } }
	case 1:      // 7-16 distinct bytes, no 0
		n := 7 + below(rng, 10)
		for len(out) < n { b := u8(1 + below(rng, 255)); if !has(out[:], b) { append(out, b) } }
	case 2:      // unique-nibble: at most one member per low nibble
		N := [5]int{1, 2, 4, 7, 16}
		n := N[below(rng, 5)]
		start := below(rng, 16)
		for i in 0..<n { append(out, u8(below(rng, 16) << 4 | (start + i) % 16)) }
	case:
		K := [8]int{1, 2, 3, 4, 5, 8, 16, 20}
		for _ in 0..<K[below(rng, 8)] { append(out, below(rng, 3) == 0 ? u8(below(rng, 256)) : pool[below(rng, 13)]) }
	}
}

byteset_tests :: proc() {
	rng := Rng{0x5DEECE66D}
	s1, s2: [dynamic]u8
	defer { delete(s1); delete(s2) }
	cls: [nvol.BYTESET_CLASS_BYTES]u8
	pst: [nvol.BYTESET_PAIR_BYTES]u8
	buf := make([]u8, 1100 + 128)
	nbuf := make([]u8, 1100 + 128)
	dst := make([]u8, 1100 + 128 + 64)
	defer { delete(buf); delete(nbuf); delete(dst) }
	for round in 0..<4000 {
		rand_set(&rng, &s1)
		rand_set(&rng, &s2)
		I1 := [6]int{0, 1, 2, 5, 17, 33}
		I2 := [6]int{0, 1, 3, 7, 31, 40}
		i1, i2 := I1[below(&rng, 6)], I2[below(&rng, 6)]
		LN := [4]int{below(&rng, 70), below(&rng, 201), 16 + below(&rng, 48), below(&rng, 1100)}
		ln := LN[round % 4]
		off := below(&rng, 64)
		// haystack: bytes of neither set, plus a few members
		filler: [dynamic]u8
		defer delete(filler)
		for b in 0..=255 { if !has(s1[:], u8(b)) && !has(s2[:], u8(b)) { append(&filler, u8(b)) } }
		for &b in buf { b = len(filler) > 0 ? filler[below(&rng, len(filler))] : 'x' }
		for _ in 0..<round % 4 {
			if ln > 0 { buf[off + below(&rng, ln)] = below(&rng, 2) == 0 ? s1[below(&rng, len(s1))] : s2[below(&rng, len(s2))] }
		}
		hay := buf[off:off + ln]
		// negated: mostly members of set 1
		for &b in nbuf { b = s1[below(&rng, len(s1))] }
		// (a quarter of the intruders are 0: pcmpistri ends its comparison at a 0 byte)
		for _ in 0..<round % 3 { if ln > 0 { nbuf[off + below(&rng, ln)] = below(&rng, 4) == 0 ? 0 : u8(below(&rng, 256)) } }
		nhay := nbuf[off:off + ln]

		nvol.nvol_byteset_init(raw_data(s1[:]), uint(len(s1)), &cls[0])
		nvol.nvol_byteset_pair_init(raw_data(s1[:]), uint(len(s1)), raw_data(s2[:]), uint(len(s2)), uint(i1), uint(i2), &pst[0])
		a, e := raw_data(hay), raw_data(buf[off + ln:])
		na, ne := raw_data(nhay), raw_data(nbuf[off + ln:])
		pos :: proc(p, base: [^]u8) -> int { return p == nil ? -1 : int(uintptr(p) - uintptr(base)) }

		w1, w2, wn := -1, -1, -1
		for b, i in hay { if has(s1[:], b) { w1 = i; break } }
		for p in 0..<max(ln - max(i1, i2), 0) { if has(s1[:], hay[p + i1]) && has(s2[:], hay[p + i2]) { w2 = p; break } }
		for b, i in nhay { if !has(s1[:], b) { wn = i; break } }
		check(pos(nvol.nvol_find_byteset_raw(&cls[0], a, e), a) == w1, "byteset find", s1[:], ln, off)
		check(pos(nvol.nvol_find_byteset_pair_raw(&pst[0], a, e), a) == w2, "byteset pair", s1[:], s2[:], i1, i2, ln)
		check(pos(nvol.nvol_find_not_byteset_raw(&cls[0], na, ne), na) == wn, "byteset not", s1[:], ln, off)

		// copy-until: exact prefix, return at the first member (or end), guard bytes untouched
		doff := below(&rng, 32)
		for &b in dst { b = 0xAB }
		r := nvol.nvol_copy_until_byteset_raw(&cls[0], a, e, raw_data(dst[doff:]))
		stop := w1 < 0 ? ln : w1
		ok := pos(r, a) == stop
		for i in 0..<stop { if dst[doff + i] != hay[i] { ok = false } }
		for i in 0..<doff { if dst[i] != 0xAB { ok = false } }
		for i in doff + ln..<len(dst) { if dst[i] != 0xAB { ok = false } }
		check(ok, "byteset copy_until", s1[:], ln, off, doff)
	}
}

// ---- ChaCha: a plain reference from RFC 8439 (2.1-2.4) and the original layout
rotl :: proc(x: u32, n: u32) -> u32 { return x << n | x >> (32 - n) }
ref_rounds :: proc(s: [16]u32, rounds: int) -> (x: [16]u32) {
	x = s
	qr :: proc(x: ^[16]u32, a, b, c, d: int) {
		x[a] += x[b]; x[d] = rotl(x[d] ~ x[a], 16)
		x[c] += x[d]; x[b] = rotl(x[b] ~ x[c], 12)
		x[a] += x[b]; x[d] = rotl(x[d] ~ x[a], 8)
		x[c] += x[d]; x[b] = rotl(x[b] ~ x[c], 7)
	}
	for _ in 0..<rounds / 2 {
		qr(&x, 0, 4, 8, 12); qr(&x, 1, 5, 9, 13); qr(&x, 2, 6, 10, 14); qr(&x, 3, 7, 11, 15)
		qr(&x, 0, 5, 10, 15); qr(&x, 1, 6, 11, 12); qr(&x, 2, 7, 8, 13); qr(&x, 3, 4, 9, 14)
	}
	return
}
word :: proc(b: []u8, i: int) -> u32 { return u32(b[4*i]) | u32(b[4*i+1]) << 8 | u32(b[4*i+2]) << 16 | u32(b[4*i+3]) << 24 }
SIGMA := [4]u32{0x61707865, 0x3320646E, 0x79622D32, 0x6B206574}
// out = msg XOR the stream of key words k, words 12-15 (w12 the counter; carried into w13 if carry)
ref_xor :: proc(out, msg: []u8, k: [8]u32, w12, w13, w14, w15: u32, carry: bool, rounds: int) {
	c12, c13 := w12, w13
	for at := 0; at < len(msg); at += 64 {
		s: [16]u32
		for i in 0..<4 { s[i] = SIGMA[i] }
		for i in 0..<8 { s[4 + i] = k[i] }
		s[12], s[13], s[14], s[15] = c12, c13, w14, w15
		x := ref_rounds(s, rounds)
		for j in 0..<min(64, len(msg) - at) {
			out[at + j] = msg[at + j] ~ u8((x[j / 4] + s[j / 4]) >> (8 * u32(j % 4)))
		}
		c12 += 1
		if c12 == 0 && carry { c13 += 1 }
	}
}
ref_hchacha :: proc(k: [8]u32, n: []u8) -> (sub: [8]u32) {
	s: [16]u32
	for i in 0..<4 { s[i] = SIGMA[i]; s[12 + i] = word(n, i) }
	for i in 0..<8 { s[4 + i] = k[i] }
	x := ref_rounds(s, 20)
	for i in 0..<4 { sub[i] = x[i]; sub[4 + i] = x[12 + i] }
	return
}

chacha_tests :: proc() {
	rng := Rng{0x2545F4914F6CDD1D}
	key, nonce: [32]u8
	msg, want, got: [2100]u8
	keyw :: proc(key: []u8) -> (k: [8]u32) { for i in 0..<8 { k[i] = word(key, i) }; return }
	for n in ([]int{0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031, 2049}) {
		for r in ([]int{8, 12, 20}) {
			for &b in key { b = u8(next(&rng)) }
			for &b in nonce { b = u8(next(&rng)) }
			for i in 0..<n { msg[i] = u8(next(&rng)) }
			k := keyw(key[:])
			c32 := u32(next(&rng) % 1000)
			c64 := u64(1) << 32 - u64(1 + next(&rng) % 9)     // crosses 2^32: the carry
			ref_xor(want[:n], msg[:n], k, c32, word(nonce[:], 0), word(nonce[:], 1), word(nonce[:], 2), false, r)
			nvol.nvol_chacha_ietf_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], c32, u32(r))
			check(string(got[:n]) == string(want[:n]), "chacha_ietf_xor", n, r)
			ref_xor(want[:n], msg[:n], k, u32(c64), u32(c64 >> 32), word(nonce[:], 0), word(nonce[:], 1), true, r)
			nvol.nvol_chacha_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], c64, u32(r))
			check(string(got[:n]) == string(want[:n]), "chacha_xor", n, r)
			if r != 20 { continue }
			nvol.nvol_chacha20_ietf_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], 7)
			ref_xor(want[:n], msg[:n], k, 7, word(nonce[:], 0), word(nonce[:], 1), word(nonce[:], 2), false, 20)
			check(string(got[:n]) == string(want[:n]), "chacha20_ietf_xor", n)
			sub := ref_hchacha(k, nonce[:16])
			ref_xor(want[:n], msg[:n], sub, u32(c64), u32(c64 >> 32), word(nonce[:], 4), word(nonce[:], 5), true, 20)
			nvol.nvol_xchacha20_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], c64)
			check(string(got[:n]) == string(want[:n]), "xchacha20_xor", n)
			hs: [32]u8
			nvol.nvol_hchacha20(&hs[0], &key[0], &nonce[0])
			for i in 0..<8 { check(word(hs[:], i) == sub[i], "hchacha20", i) }
			zero: [2100]u8
			drg := "LibsodiumDRG"
			ref_xor(want[:n], zero[:n], k, 0, word(transmute([]u8)drg, 0), word(transmute([]u8)drg, 1), word(transmute([]u8)drg, 2), false, 20)
			nvol.nvol_random_deterministic(&got[0], uint(n), &key[0])
			check(string(got[:n]) == string(want[:n]), "random_deterministic", n)
		}
	}
	// RFC 8439 A.1 #1: zero key and nonce, counter 0
	zk, zn: [32]u8
	z, ks: [64]u8
	nvol.nvol_chacha20_ietf_xor(&ks[0], &z[0], 64, &zk[0], &zn[0], 0)
	a11 := [8]u8{0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90}
	check(string(ks[:8]) == string(a11[:]), "chacha20 RFC 8439 A.1 #1")
}

// ---- Poly1305: a plain reference in radix 2^26 (poly1305-donna-32's arithmetic)
ref_poly1305 :: proc(key, msg: []u8) -> (tag: [16]u8) {
	M :: u64(0x3ffffff)
	w :: proc(b: []u8, at: int) -> u64 { return u64(b[at]) | u64(b[at+1]) << 8 | u64(b[at+2]) << 16 | u64(b[at+3]) << 24 }
	r := [5]u64{w(key, 0) & M, (w(key, 3) >> 2) & 0x3ffff03, (w(key, 6) >> 4) & 0x3ffc0ff,
	            (w(key, 9) >> 6) & 0x3f03fff, (w(key, 12) >> 8) & 0x00fffff}
	s: [5]u64
	for i in 0..<5 { s[i] = r[i] * 5 }
	h: [5]u64
	for at := 0; at < len(msg); at += 16 {
		b: [17]u8
		n := min(16, len(msg) - at)
		copy(b[:n], msg[at:at + n])
		b[n] = 1
		h[0] += w(b[:], 0) & M
		h[1] += (w(b[:], 3) >> 2) & M
		h[2] += (w(b[:], 6) >> 4) & M
		h[3] += (w(b[:], 9) >> 6) & M
		h[4] += (w(b[:], 12) >> 8) | u64(b[16]) << 24
		d := [5]u64{h[0]*r[0] + h[1]*s[4] + h[2]*s[3] + h[3]*s[2] + h[4]*s[1],
		            h[0]*r[1] + h[1]*r[0] + h[2]*s[4] + h[3]*s[3] + h[4]*s[2],
		            h[0]*r[2] + h[1]*r[1] + h[2]*r[0] + h[3]*s[4] + h[4]*s[3],
		            h[0]*r[3] + h[1]*r[2] + h[2]*r[1] + h[3]*r[0] + h[4]*s[4],
		            h[0]*r[4] + h[1]*r[3] + h[2]*r[2] + h[3]*r[1] + h[4]*r[0]}
		c := u64(0)
		for i in 0..<5 { t := d[i] + c; h[i] = t & M; c = t >> 26 }
		h[0] += c * 5
		h[1] += h[0] >> 26
		h[0] &= M
	}
	c := u64(0)
	for _ in 0..<2 {
		for i in 0..<5 { h[i] += c; c = h[i] >> 26; h[i] &= M }
		h[0] += c * 5
		c = 0
	}
	g: [5]u64
	c = 5
	for i in 0..<5 { g[i] = h[i] + c; c = g[i] >> 26; g[i] &= M }
	if c != 0 { h = g }
	v := u128(h[0]) | u128(h[1]) << 26 | u128(h[2]) << 52 | u128(h[3]) << 78 | u128(h[4]) << 104
	sk: u128
	for i in 0..<16 { sk |= u128(key[16 + i]) << (8 * u128(i)) }
	v += sk
	for i in 0..<16 { tag[i] = u8(v >> (8 * u128(i))) }
	return
}

poly1305_tests :: proc() {
	rng := Rng{0x9E3779B97F4A7C15}
	key: [32]u8
	msg: [1100]u8
	for n in ([]int{0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 256, 257, 1023, 1031}) {
		for edge in ([]bool{false, true}) {
			for &b in key { b = edge ? 0xff : u8(next(&rng)) }
			for i in 0..<n { msg[i] = edge ? 0xff : u8(next(&rng)) }
			want := ref_poly1305(key[:], msg[:n])
			tag: [16]u8
			nvol.nvol_poly1305(&tag[0], &msg[0], uint(n), &key[0])
			check(tag == want, "poly1305", n, edge)
			st: [64]u8
			whole := n - n % 16
			cut := (whole / 32) * 16
			nvol.nvol_poly1305_init(&st[0], &key[0])
			_ = nvol.nvol_poly1305_blocks(&st[0], &msg[0], uint(cut), 1)
			_ = nvol.nvol_poly1305_blocks(&st[0], &msg[cut], uint(whole - cut), 1)
			nvol.nvol_poly1305_finish(&tag[0], &st[0], &msg[whole], uint(n % 16))
			check(tag == want, "poly1305 incremental", n, edge)
		}
	}
}

main :: proc() {
	rounds := 4 when ODIN_ARCH == .amd64 else 1
	HOOK := [4]int{1, 0, 2, 3}                  // AVX2, baseline (SSE2/SSSE3), SSE4.2 without AVX2, SSE2 alone
	NAME := [4]string{"avx2", "sse2/ssse3", "sse4.2", "sse2"}
	for r in 0..<rounds {
		if ODIN_ARCH == .amd64 { nvol.nvol_test_set_avx2(HOOK[r]) }
		path := NAME[r] when ODIN_ARCH == .amd64 else "neon"
		if r == 3 {                             // SSE2 alone: only ChaCha has a core for it (Teddy needs SSSE3)
			chacha_tests(); fmt.printfln("[%v] chacha ok=%v", path, failures == 0)
			poly1305_tests(); fmt.printfln("[%v] poly1305 ok=%v", path, failures == 0)
			aead_tests(); fmt.printfln("[%v] aead ok=%v", path, failures == 0)
			fft_tests(); fmt.printfln("[%v] fft ok=%v", path, failures == 0)
			conv_tests(); fmt.printfln("[%v] conv ok=%v", path, failures == 0)
			fixed_tests(path); fmt.printfln("[%v] fixed ok=%v", path, failures == 0)
			continue
		}
		positional(); fmt.printfln("[%v] positional ok=%v", path, failures == 0)
		iterators(); fmt.printfln("[%v] iterators ok=%v", path, failures == 0)
		memmem_tests(); fmt.printfln("[%v] memmem ok=%v", path, failures == 0)
		teddy_tests(); fmt.printfln("[%v] teddy ok=%v", path, failures == 0)
		byteset_tests(); fmt.printfln("[%v] byteset ok=%v", path, failures == 0)
		chacha_tests(); fmt.printfln("[%v] chacha ok=%v", path, failures == 0)
		poly1305_tests(); fmt.printfln("[%v] poly1305 ok=%v", path, failures == 0)
		aead_tests(); fmt.printfln("[%v] aead ok=%v", path, failures == 0)
		fft_tests(); fmt.printfln("[%v] fft ok=%v", path, failures == 0)
		conv_tests(); fmt.printfln("[%v] conv ok=%v", path, failures == 0)
		fixed_tests(path); fmt.printfln("[%v] fixed ok=%v", path, failures == 0)
	}
	nvol.nvol_test_set_avx2(-1)
	if failures > 0 { fmt.eprintln(failures, "failures"); os.exit(1) }
	fmt.println("all Odin tests passed")
}

// ---- ChaCha20-Poly1305 (RFC 8439 2.8) from the references above; XChaCha20 through HChaCha20
ref_aead :: proc(c: []u8, key, nonce, ad, m: []u8, x: bool) -> (tag: [16]u8) {
	k0: [8]u32
	for i in 0..<8 { k0[i] = word(key, i) }
	k := x ? ref_hchacha(k0, nonce[:16]) : k0
	w0 := x ? 0 : word(nonce, 0)
	w1 := x ? word(nonce, 4) : word(nonce, 1)
	w2 := x ? word(nonce, 5) : word(nonce, 2)
	zero, otk: [32]u8
	ref_xor(otk[:], zero[:], k, 0, w0, w1, w2, false, 20)
	ref_xor(c, m, k, 1, w0, w1, w2, false, 20)
	mac := make([dynamic]u8, context.temp_allocator)
	append(&mac, ..ad)
	for len(mac) % 16 != 0 { append(&mac, 0) }
	append(&mac, ..c)
	for len(mac) % 16 != 0 { append(&mac, 0) }
	for i in 0..<8 { append(&mac, u8(u64(len(ad)) >> (8 * u64(i)))) }
	for i in 0..<8 { append(&mac, u8(u64(len(c)) >> (8 * u64(i)))) }
	return ref_poly1305(otk[:], mac[:])
}

aead_tests :: proc() {
	rng := Rng{0x2545F4914F6CDD1D}
	key, nonce: [32]u8
	ad: [20]u8
	m, c, want_c, back: [1100]u8
	for n in ([]int{0, 1, 15, 16, 17, 64, 255, 256, 257, 513, 1031}) {
		for x in ([]bool{false, true}) {
			for &b in key { b = u8(next(&rng)) }
			for &b in nonce { b = u8(next(&rng)) }
			na := n % 19
			for i in 0..<na { ad[i] = u8(next(&rng)) }
			for i in 0..<n { m[i] = u8(next(&rng)) }
			want_t := ref_aead(want_c[:n], key[:], nonce[:], ad[:na], m[:n], x)
			tag: [16]u8
			if x {
				_ = nvol.nvol_xchacha20_poly1305_ietf_encrypt(&c[0], &tag[0], &m[0], uint(n), &ad[0], uint(na), &nonce[0], &key[0])
			} else {
				_ = nvol.nvol_chacha20_poly1305_ietf_encrypt(&c[0], &tag[0], &m[0], uint(n), &ad[0], uint(na), &nonce[0], &key[0])
			}
			check(string(c[:n]) == string(want_c[:n]) && tag == want_t, "aead encrypt", n, x)
			for i in 0..<n { back[i] = 0xAA }
			ok := x ? nvol.nvol_xchacha20_poly1305_ietf_decrypt(&back[0], &c[0], uint(n), &tag[0], &ad[0], uint(na), &nonce[0], &key[0]) : nvol.nvol_chacha20_poly1305_ietf_decrypt(&back[0], &c[0], uint(n), &tag[0], &ad[0], uint(na), &nonce[0], &key[0])
			check(ok == 0 && string(back[:n]) == string(m[:n]), "aead decrypt", n, x)
			tag[3] ~= 0x40
			for i in 0..<n { back[i] = 0xAA }
			bad := x ? nvol.nvol_xchacha20_poly1305_ietf_decrypt(&back[0], &c[0], uint(n), &tag[0], &ad[0], uint(na), &nonce[0], &key[0]) : nvol.nvol_chacha20_poly1305_ietf_decrypt(&back[0], &c[0], uint(n), &tag[0], &ad[0], uint(na), &nonce[0], &key[0])
			ver := x ? nvol.nvol_xchacha20_poly1305_ietf_verify(&tag[0], &c[0], uint(n), &ad[0], uint(na), &nonce[0], &key[0]) : nvol.nvol_chacha20_poly1305_ietf_verify(&tag[0], &c[0], uint(n), &ad[0], uint(na), &nonce[0], &key[0])
			zeroed := true
			for i in 0..<n { if back[i] != 0 { zeroed = false } }
			check(bad == 1 && ver == 0 && zeroed, "aead forged", n, x)
		}
	}
	free_all(context.temp_allocator)
}

// ---- the batched FFT (nvol/kernels/fft.py) against mirai's scalar fft_complex
// (mirai std/math/fft.odin, copied verbatim below: the code it replaces), bit for bit

ref_fft_complex :: proc "contextless" (m:int,reverse:[]u32,twiddle:[]f32,data:[]f32,sign:f32) #no_bounds_check {
    d:=raw_data(data)
    w:=raw_data(twiddle)
    for i in 0..<m {
        j:=int(reverse[i])
        if j>i {
            d[2*i],d[2*j]=d[2*j],d[2*i]
            d[2*i+1],d[2*j+1]=d[2*j+1],d[2*i+1]
        }
    }
    l:=1
    for 4*l<=m {
        size:=4*l
        step1,step2:=m/(2*l),m/size
        for k in 0..<l {
            w1r,w1i:=w[2*k*step1],-sign*w[2*k*step1+1]
            w2r,w2i:=w[2*k*step2],-sign*w[2*k*step2+1]
            for base:=k;base<m;base+=size {
                i0,i1,i2,i3:=2*base,2*(base+l),2*(base+2*l),2*(base+3*l)
                a0r,a0i:=d[i0],d[i0+1]
                a1r,a1i:=d[i1],d[i1+1]
                a2r,a2i:=d[i2],d[i2+1]
                a3r,a3i:=d[i3],d[i3+1]
                t1r,t1i:=a1r*w1r-a1i*w1i,a1r*w1i+a1i*w1r
                t3r,t3i:=a3r*w1r-a3i*w1i,a3r*w1i+a3i*w1r
                b0r,b0i:=a0r+t1r,a0i+t1i
                b1r,b1i:=a0r-t1r,a0i-t1i
                b2r,b2i:=a2r+t3r,a2i+t3i
                b3r,b3i:=a2r-t3r,a2i-t3i
                ur,ui:=b2r*w2r-b2i*w2i,b2r*w2i+b2i*w2r
                xr,xi:=b3r*w2r-b3i*w2i,b3r*w2i+b3i*w2r
                vr,vi:=-sign*xi,sign*xr
                d[i0],d[i0+1]=b0r+ur,b0i+ui
                d[i2],d[i2+1]=b0r-ur,b0i-ui
                d[i1],d[i1+1]=b1r+vr,b1i+vi
                d[i3],d[i3+1]=b1r-vr,b1i-vi
            }
        }
        l=size
    }
    if 2*l<=m {
        size:=2*l
        step:=m/size
        for k in 0..<l {
            wr,wi:=w[2*k*step],-sign*w[2*k*step+1]
            for start:=k;start<m;start+=size {
                a,b:=2*start,2*(start+l)
                br,bi:=d[b],d[b+1]
                tr,ti:=br*wr-bi*wi,br*wi+bi*wr
                ar,ai:=d[a],d[a+1]
                d[a],d[a+1]=ar+tr,ai+ti
                d[b],d[b+1]=ar-tr,ai-ti
            }
        }
    }
}

// mirai's fft_complex_init tables
ref_fft_tables :: proc(m:int) -> (reverse:[]u32,twiddle:[]f32) {
    reverse=make([]u32,m,context.temp_allocator)
    twiddle=make([]f32,max(m,2),context.temp_allocator)
    bits:=0
    for 1<<uint(bits)<m {bits+=1}
    for i in 0..<m {
        r:=u32(0)
        for b in 0..<bits {r|=u32((i>>uint(b))&1)<<uint(bits-1-b)}
        reverse[i]=r
    }
    for k in 0..<m/2 {
        angle:=-2*math.PI*f64(k)/f64(m)
        twiddle[2*k],twiddle[2*k+1]=f32(math.cos(angle)),f32(math.sin(angle))
    }
    return
}

fft_value :: proc(rng: ^Rng) -> f32 {
	switch below(rng, 40) {
	case 0: return 0
	case 1: return transmute(f32)u32(0x8000_0000)        // -0
	case 2: return transmute(f32)u32(below(rng, 0x7FFFFF) + 1)   // subnormal
	case 3: return 1 + f32(below(rng, 16) - 8) * f32(math.ldexp(1.0, -23))  // around 1: rounding ties
	}
	x := f32(below(rng, 2_000_001) - 1_000_000) / 1_000_000
	return x * f32(math.ldexp(1.0, below(rng, 40) - 20))
}

fft_tests :: proc() {
	rng := Rng{0x51A3_F00D_C0DE_1234}
	for m in ([]int{1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024}) {
		reverse, twiddle := ref_fft_tables(m)
		for count in ([]int{8, 24}) {
			for inverse in ([]u32{0, 1}) {
				sign: f32 = inverse == 1 ? 1 : -1
				want := make([]f32, 2 * m * count, context.temp_allocator)
				batch := make([]f32, 2 * m * count, context.temp_allocator)
				for t in 0..<count {
					seq := want[2 * m * t:][:2 * m]
					for &x in seq { x = fft_value(&rng) }
					for e in 0..<m {                       // the planar batch layout
						batch[2 * e * count + t] = seq[2 * e]
						batch[(2 * e + 1) * count + t] = seq[2 * e + 1]
					}
					ref_fft_complex(m, reverse, twiddle, seq, sign)
				}
				r := nvol.nvol_fft_complex_batch(([^]u8)(raw_data(batch)), uint(m), uint(count),
					([^]u8)(raw_data(reverse)), ([^]u8)(raw_data(twiddle)), inverse)
				same := r == 0
				for t in 0..<count {
					for e in 0..<m {
						re, im := want[2 * m * t + 2 * e], want[2 * m * t + 2 * e + 1]
						same &= transmute(u32)batch[2 * e * count + t] == transmute(u32)re
						same &= transmute(u32)batch[(2 * e + 1) * count + t] == transmute(u32)im
					}
				}
				check(same, "fft batch != mirai's fft_complex", m, count, inverse)
			}
		}
		free_all(context.temp_allocator)
	}
}

// ---- the 13x13 correlation (nvol/kernels/conv.py) against mirai's Appendix loop
// (plugins/physics/runtime/sim/fluid_ripples.odin, verbatim but for its names), bit for bit

conv_tests :: proc() {
	rng := Rng{0x0DDC_0FFE_E15B_AD00}
	for wh in ([][2]int{{8, 1}, {16, 5}, {64, 64}}) {
		W, H := wh[0], wh[1]
		P := W + 12
		padded := make([]f32, P * (H + 12), context.temp_allocator)
		taps: [13 * 13]f32
		for &x in padded { x = fft_value(&rng) }
		for &x in taps { x = fft_value(&rng) }
		want := make([]f32, W * H, context.temp_allocator)
		got := make([]f32, W * H, context.temp_allocator)
		for j in 0..<H {
			for i in 0..<W {
				sum: f32
				for dj in 0..<13 {
					row := padded[(j + dj) * P + i:][:13]
					tp := taps[dj * 13:][:13]
					for di in 0..<13 { sum += tp[di] * row[di] }
				}
				want[j * W + i] = sum
			}
		}
		r := nvol.nvol_conv13_f32(([^]u8)(raw_data(got)), ([^]u8)(raw_data(padded)), ([^]u8)(&taps[0]), uint(W), uint(H))
		same := r == 0
		for x, i in want { same &= transmute(u32)x == transmute(u32)got[i] }
		check(same, "conv13_f32 != mirai's Appendix loop", W, H)
	}
	free_all(context.temp_allocator)
}

// ---- the fixed-point kernels (nvol/kernels/fft16.py, conv16.py): the same bits on every path
// (the first path run is the reference of the others), and the Q15 FFT close to the f32 one

fixed_ref_fft: [dynamic]i16
fixed_ref_conv: [dynamic]i32

fixed_tests :: proc(path: string) {
	rng := Rng{0xF1BED_0F_15}
	m, count := 128, 32
	reverse, twiddle := ref_fft_tables(m)
	tq := make([]i16, m, context.temp_allocator)
	for k in 0..<m / 2 {
		a := -2 * math.PI * f64(k) / f64(m)
		tq[2 * k], tq[2 * k + 1] = i16(math.round(32767 * math.cos(a))), i16(math.round(32767 * math.sin(a)))
	}
	data := make([]i16, 2 * m * count, context.temp_allocator)
	flt := make([]f32, 2 * m * count, context.temp_allocator)
	for &x, i in data { x = i16(below(&rng, 46341) - 23170); flt[i] = f32(x) }
	nvol.nvol_fft_complex_batch_q15(([^]u8)(raw_data(data)), uint(m), uint(count), ([^]u8)(raw_data(reverse)), ([^]u8)(raw_data(tq)), 0)
	nvol.nvol_fft_complex_batch(([^]u8)(raw_data(flt)), uint(m), uint(count), ([^]u8)(raw_data(reverse)), ([^]u8)(raw_data(twiddle)), 0)
	err, ref: f64
	for x, i in flt {
		d := f64(data[i]) - f64(x) / f64(m)
		err += d * d; ref += f64(x) / f64(m) * f64(x) / f64(m)
	}
	check(10 * math.log10(ref / err) > 50, "q15 fft far from the f32 one", path, 10 * math.log10(ref / err))

	W, H := 64, 64
	src := make([]i16, (W + 12) * (H + 12), context.temp_allocator)
	taps: [169]i16
	for &x in src { x = i16(below(&rng, 65535) - 32767) }
	for &x in taps { x = i16(below(&rng, 775) - 387) }
	out := make([]i32, W * H, context.temp_allocator)
	nvol.nvol_conv13_q15(([^]u8)(raw_data(out)), ([^]u8)(raw_data(src)), ([^]u8)(&taps[0]), uint(W), uint(H))
	if len(fixed_ref_fft) == 0 {
		append(&fixed_ref_fft, ..data[:]); append(&fixed_ref_conv, ..out[:])
	} else {
		same_fft, same_conv := true, true
		for x, i in data { same_fft &= x == fixed_ref_fft[i] }
		for x, i in out { same_conv &= x == fixed_ref_conv[i] }
		check(same_fft, "q15 fft bits differ between paths", path)
		check(same_conv, "q15 conv bits differ between paths", path)
	}
	// one exact sum, by hand
	want: i32
	for dy in 0..<13 { for dx in 0..<13 { want += i32(taps[dy * 13 + dx]) * i32(src[(5 + dy) * (W + 12) + 7 + dx]) } }
	check(out[5 * W + 7] == want, "q15 conv sum", path)
	free_all(context.temp_allocator)
}
