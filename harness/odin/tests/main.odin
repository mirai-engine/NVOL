// Differential tests for the NVOL-generated Odin package against naive Odin
// references (the same cases as the Rust harness). Run:
//   odin run harness/odin/tests -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// x86_64 runs everything four times (test hook): AVX2, the baseline SSE2/SSSE3 paths,
// SSE4.2 without AVX2 (which only the negated byte-set search uses), and SSE2 alone (ChaCha's
// SSE2 core; the other families need SSSE3 there).
package tests

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:os"
import "core:simd/x86"
import "core:slice"
import "core:strings"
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

		// pair_mask (ugrep's entry point) and the visitor kernel, Odin's ^Visitor (audit A24)
		mout: [16]u8
		mb := nvol.nvol_find_byteset_pair_mask_raw(&pst[0], a, e, &mout[0])
		if w2 < 0 {
			check(mb == nil, "byteset pair_mask none", s1[:], s2[:], ln)
		} else {
			m := intrinsics.unaligned_load((^u64)(&mout[0]))
			low := int(intrinsics.count_trailing_zeros(m))
			when ODIN_ARCH == .arm64 { low /= 4 }
			check(mb != nil && m != 0 && pos(mb, a) + low == w2, "byteset pair_mask", s1[:], s2[:], i1, i2, ln)
		}
		vis := Vis_Count{a = a}
		v := nvol.Visitor{visit = vis_count, ctx = &vis}
		vr := nvol.nvol_find_byteset_pair_visit_raw(&pst[0], a, e, &v)
		wcount, wsum := 0, 0
		for p in 0..<max(ln - max(i1, i2), 0) {
			if has(s1[:], hay[p + i1]) && has(s2[:], hay[p + i2]) { wcount += 1; wsum += p }
		}
		check(vr == nil && vis.n == wcount && vis.sum == wsum, "byteset visit", s1[:], s2[:], i1, i2, ln, vis.n, wcount)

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

// the visitor's candidates, counted and summed (position from the haystack start)
Vis_Count :: struct { a: [^]u8, n, sum: int }
vis_count :: proc "contextless" (ctx: rawptr, chunk: [^]u8, mask: u64) -> bool {
	v := (^Vis_Count)(ctx)
	m := mask
	for m != 0 {
		i := int(intrinsics.count_trailing_zeros(m))
		when ODIN_ARCH == .arm64 { i /= 4 }
		v.n += 1
		v.sum += int(uintptr(chunk) - uintptr(v.a)) + i
		m &= m - 1
	}
	return false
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

// ---- Salsa20: a plain reference from the Salsa20 specification (sections 3-10) and NaCl's
// HSalsa20
ref_salsa_rounds :: proc(s: [16]u32, rounds: int) -> (x: [16]u32) {
	x = s
	qr :: proc(x: ^[16]u32, a, b, c, d: int) {
		x[b] ~= rotl(x[a] + x[d], 7)
		x[c] ~= rotl(x[b] + x[a], 9)
		x[d] ~= rotl(x[c] + x[b], 13)
		x[a] ~= rotl(x[d] + x[c], 18)
	}
	for _ in 0..<rounds / 2 {
		qr(&x, 0, 4, 8, 12); qr(&x, 5, 9, 13, 1); qr(&x, 10, 14, 2, 6); qr(&x, 15, 3, 7, 11)
		qr(&x, 0, 1, 2, 3); qr(&x, 5, 6, 7, 4); qr(&x, 10, 11, 8, 9); qr(&x, 15, 12, 13, 14)
	}
	return
}
ref_salsa_state :: proc(k: [8]u32, n0, n1, n2, n3: u32) -> [16]u32 {
	return {SIGMA[0], k[0], k[1], k[2], k[3], SIGMA[1], n0, n1, n2, n3, SIGMA[2], k[4], k[5], k[6], k[7], SIGMA[3]}
}
// out = msg XOR the Salsa20 stream of key words k, nonce words n0, n1 and the 64-bit counter c
ref_salsa_xor :: proc(out, msg: []u8, k: [8]u32, n0, n1: u32, c: u64, rounds: int) {
	c := c
	for at := 0; at < len(msg); at += 64 {
		s := ref_salsa_state(k, n0, n1, u32(c), u32(c >> 32))
		x := ref_salsa_rounds(s, rounds)
		for j in 0..<min(64, len(msg) - at) {
			out[at + j] = msg[at + j] ~ u8((x[j / 4] + s[j / 4]) >> (8 * u32(j % 4)))
		}
		c += 1
	}
}
ref_hsalsa :: proc(k: [8]u32, n: []u8) -> (sub: [8]u32) {
	x := ref_salsa_rounds(ref_salsa_state(k, word(n, 0), word(n, 1), word(n, 2), word(n, 3)), 20)
	return {x[0], x[5], x[10], x[15], x[6], x[7], x[8], x[9]}
}

salsa_tests :: proc() {
	rng := Rng{0x9E3779B97F4A7C15}
	key, nonce: [32]u8
	msg, want, got: [2100]u8
	keyw :: proc(key: []u8) -> (k: [8]u32) { for i in 0..<8 { k[i] = word(key, i) }; return }
	for n in ([]int{0, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031, 2049}) {
		for r in ([]int{8, 12, 20}) {
			for &b in key { b = u8(next(&rng)) }
			for &b in nonce { b = u8(next(&rng)) }
			for i in 0..<n { msg[i] = u8(next(&rng)) }
			k := keyw(key[:])
			c64 := u64(1) << 32 - u64(1 + next(&rng) % 9)     // crosses 2^32: the carry
			ref_salsa_xor(want[:n], msg[:n], k, word(nonce[:], 0), word(nonce[:], 1), c64, r)
			nvol.nvol_salsa_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], c64, u32(r))
			check(string(got[:n]) == string(want[:n]), "salsa_xor", n, r)
			if r != 20 { continue }
			nvol.nvol_salsa20_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], c64)
			check(string(got[:n]) == string(want[:n]), "salsa20_xor", n)
			sub := ref_hsalsa(k, nonce[:16])
			ref_salsa_xor(want[:n], msg[:n], sub, word(nonce[:], 4), word(nonce[:], 5), c64, 20)
			nvol.nvol_xsalsa20_xor(&got[0], &msg[0], uint(n), &key[0], &nonce[0], c64)
			check(string(got[:n]) == string(want[:n]), "xsalsa20_xor", n)
			hs: [32]u8
			nvol.nvol_hsalsa20(&hs[0], &key[0], &nonce[0])
			for i in 0..<8 { check(word(hs[:], i) == sub[i], "hsalsa20", i) }
		}
	}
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

// NVOL_CASES (harness/verify.sh --family): only these families, or all when it is empty
want :: proc(name: string) -> bool {
	v := os.get_env("NVOL_CASES", context.temp_allocator)
	if v == "" { return true }
	for c in strings.split_iterator(&v, " ") { if c == name { return true } }
	return false
}

main :: proc() {
	rounds := 4 when ODIN_ARCH == .amd64 else 2
	HOOK := [4]int{1, 0, 2, 3}                  // AVX2, baseline (SSE2/SSSE3), SSE4.2 without AVX2, SSE2 alone
	NAME := [4]string{"avx2", "sse2/ssse3", "sse4.2", "sse2"}
	for r in 0..<rounds {
		if ODIN_ARCH == .amd64 { nvol.nvol_test_set_avx2(HOOK[r]) } else { nvol.nvol_test_set_avx2(-1 if r == 0 else 3) }
		path := NAME[r] when ODIN_ARCH == .amd64 else ("neon" if r == 0 else "neon, no aes")
		if ODIN_ARCH == .arm64 && r == 1 {      // the hook's "no AES and PMULL": the AES families run the fallback
			if want("aes") { aes_tests(); fmt.printfln("[%v] aes ok=%v", path, failures == 0) }
			if want("gcm") { gcm_tests(); fmt.printfln("[%v] aes-gcm ok=%v", path, failures == 0) }
			if want("xts") { xts_tests(); fmt.printfln("[%v] aes-xts ok=%v", path, failures == 0) }
			if want("aegis") { aegis_tests(); fmt.printfln("[%v] aegis ok=%v", path, failures == 0) }
			continue
		}
		if r == 3 {                             // SSE2 alone: only ChaCha and Salsa20 have a core for it (Teddy needs SSSE3)
			if want("chacha") { chacha_tests(); fmt.printfln("[%v] chacha ok=%v", path, failures == 0) }
			if want("salsa") { salsa_tests(); fmt.printfln("[%v] salsa ok=%v", path, failures == 0) }
			if want("poly1305") { poly1305_tests(); fmt.printfln("[%v] poly1305 ok=%v", path, failures == 0) }
			if want("aead") { aead_tests(); fmt.printfln("[%v] aead ok=%v", path, failures == 0) }
			if want("fft") { fft_tests(); fmt.printfln("[%v] fft ok=%v", path, failures == 0) }
			if want("conv") { conv_tests(); fmt.printfln("[%v] conv ok=%v", path, failures == 0) }
			if want("turns") { turns_tests(); fmt.printfln("[%v] turns ok=%v", path, failures == 0) }
			if want("mollify27") { mollify27_tests(); fmt.printfln("[%v] mollify27 ok=%v", path, failures == 0) }
			if want("transpose") { transpose_tests(); fmt.printfln("[%v] transpose ok=%v", path, failures == 0) }
			if want("biquad8") { biquad8_tests(); fmt.printfln("[%v] biquad8 ok=%v", path, failures == 0) }
			if want("rfft") { rfft_tests(); fmt.printfln("[%v] rfft ok=%v", path, failures == 0) }
			if want("shallow") { shallow_tests(); fmt.printfln("[%v] shallow ok=%v", path, failures == 0) }
			if want("convert") { convert_tests(); fmt.printfln("[%v] convert ok=%v", path, failures == 0) }
			if want("fwht16") { fwht16_tests(); fmt.printfln("[%v] fwht16 ok=%v", path, failures == 0) }
			if want("gs7") { gs7_tests(); fmt.printfln("[%v] gs7 ok=%v", path, failures == 0) }
			if want("fixed") { fixed_tests(path); fmt.printfln("[%v] fixed ok=%v", path, failures == 0) }
			if want("json") { json_tests(); fmt.printfln("[%v] json ok=%v", path, failures == 0) }
			if want("utf8") { utf8_tests(); fmt.printfln("[%v] utf8 ok=%v", path, failures == 0) }
			if want("numbers") { numbers_tests(); fmt.printfln("[%v] numbers ok=%v", path, failures == 0) }
			if want("strings") { strings_tests(); fmt.printfln("[%v] strings ok=%v", path, failures == 0) }
			if want("aes") { aes_tests(); fmt.printfln("[%v] aes ok=%v", path, failures == 0) }
			if want("gcm") { gcm_tests(); fmt.printfln("[%v] aes-gcm ok=%v", path, failures == 0) }
			if want("xts") { xts_tests(); fmt.printfln("[%v] aes-xts ok=%v", path, failures == 0) }
			if want("aegis") { aegis_tests(); fmt.printfln("[%v] aegis ok=%v", path, failures == 0) }
			if want("blake3") { blake3_tests(); fmt.printfln("[%v] blake3 ok=%v", path, failures == 0) }
			if want("blake2") { blake2_tests(); fmt.printfln("[%v] blake2 ok=%v", path, failures == 0) }
			if want("secretbox") { secretbox_tests(); fmt.printfln("[%v] secretbox ok=%v", path, failures == 0) }
			continue
		}
		if want("search") { positional(); fmt.printfln("[%v] positional ok=%v", path, failures == 0) }
		if want("search") { iterators(); fmt.printfln("[%v] iterators ok=%v", path, failures == 0) }
		if want("memmem") { memmem_tests(); fmt.printfln("[%v] memmem ok=%v", path, failures == 0) }
		if want("teddy") { teddy_tests(); fmt.printfln("[%v] teddy ok=%v", path, failures == 0) }
		if want("byteset") { byteset_tests(); fmt.printfln("[%v] byteset ok=%v", path, failures == 0) }
		if want("chacha") { chacha_tests(); fmt.printfln("[%v] chacha ok=%v", path, failures == 0) }
		if want("salsa") { salsa_tests(); fmt.printfln("[%v] salsa ok=%v", path, failures == 0) }
		if want("poly1305") { poly1305_tests(); fmt.printfln("[%v] poly1305 ok=%v", path, failures == 0) }
		if want("aead") { aead_tests(); fmt.printfln("[%v] aead ok=%v", path, failures == 0) }
		if want("fft") { fft_tests(); fmt.printfln("[%v] fft ok=%v", path, failures == 0) }
		if want("conv") { conv_tests(); fmt.printfln("[%v] conv ok=%v", path, failures == 0) }
		if want("turns") { turns_tests(); fmt.printfln("[%v] turns ok=%v", path, failures == 0) }
		if want("mollify27") { mollify27_tests(); fmt.printfln("[%v] mollify27 ok=%v", path, failures == 0) }
		if want("transpose") { transpose_tests(); fmt.printfln("[%v] transpose ok=%v", path, failures == 0) }
		if want("biquad8") { biquad8_tests(); fmt.printfln("[%v] biquad8 ok=%v", path, failures == 0) }
		if want("rfft") { rfft_tests(); fmt.printfln("[%v] rfft ok=%v", path, failures == 0) }
		if want("shallow") { shallow_tests(); fmt.printfln("[%v] shallow ok=%v", path, failures == 0) }
		if want("convert") { convert_tests(); fmt.printfln("[%v] convert ok=%v", path, failures == 0) }
		if want("fwht16") { fwht16_tests(); fmt.printfln("[%v] fwht16 ok=%v", path, failures == 0) }
		if want("gs7") { gs7_tests(); fmt.printfln("[%v] gs7 ok=%v", path, failures == 0) }
		if want("fixed") { fixed_tests(path); fmt.printfln("[%v] fixed ok=%v", path, failures == 0) }
		if want("json") { json_tests(); fmt.printfln("[%v] json ok=%v", path, failures == 0) }
		if want("utf8") { utf8_tests(); fmt.printfln("[%v] utf8 ok=%v", path, failures == 0) }
		if want("numbers") { numbers_tests(); fmt.printfln("[%v] numbers ok=%v", path, failures == 0) }
		if want("strings") { strings_tests(); fmt.printfln("[%v] strings ok=%v", path, failures == 0) }
		if want("aes") { aes_tests(); fmt.printfln("[%v] aes ok=%v", path, failures == 0) }
		if want("gcm") { gcm_tests(); fmt.printfln("[%v] aes-gcm ok=%v", path, failures == 0) }
		if want("xts") { xts_tests(); fmt.printfln("[%v] aes-xts ok=%v", path, failures == 0) }
		if want("aegis") { aegis_tests(); fmt.printfln("[%v] aegis ok=%v", path, failures == 0) }
		if want("blake3") { blake3_tests(); fmt.printfln("[%v] blake3 ok=%v", path, failures == 0) }
		if want("blake2") { blake2_tests(); fmt.printfln("[%v] blake2 ok=%v", path, failures == 0) }
		if want("secretbox") { secretbox_tests(); fmt.printfln("[%v] secretbox ok=%v", path, failures == 0) }
	}
	nvol.nvol_test_set_avx2(-1)
	if failures > 0 { fmt.eprintln(failures, "failures"); os.exit(1) }
	fmt.println("all Odin tests passed")
}

// ---- XSalsa20-Poly1305 (NaCl's secretbox) from the Salsa20 and Poly1305 references above
secretbox_tests :: proc() {
	rng := Rng{0x0123456789ABCDEF}
	key, nonce: [32]u8
	m, pad, s, c, d: [2100]u8
	keyw :: proc(key: []u8) -> (k: [8]u32) { for i in 0..<8 { k[i] = word(key, i) }; return }
	for n in ([]int{0, 1, 31, 32, 33, 63, 64, 255, 256, 257, 300, 511, 1031, 2049}) {
		for &b in key { b = u8(next(&rng)) }
		for &b in nonce { b = u8(next(&rng)) }
		for i in 0..<n { m[i] = u8(next(&rng)) }
		sub := ref_hsalsa(keyw(key[:]), nonce[:16])
		for i in 0..<32 { pad[i] = 0 }
		for i in 0..<n { pad[32 + i] = m[i] }
		ref_salsa_xor(s[:32 + n], pad[:32 + n], sub, word(nonce[:], 4), word(nonce[:], 5), 0, 20)
		otk: [32]u8
		zero32: [32]u8
		ref_salsa_xor(otk[:], zero32[:], sub, word(nonce[:], 4), word(nonce[:], 5), 0, 20)
		wtag := ref_poly1305(otk[:], s[32:32 + n])
		tag: [16]u8
		nvol.nvol_secretbox_detached(&c[0], &tag[0], &m[0], uint(n), &nonce[0], &key[0])
		check(string(c[:n]) == string(s[32:32 + n]) && tag == wtag, "secretbox_detached", n)
		check(nvol.nvol_secretbox_verify(&tag[0], &c[0], uint(n), &nonce[0], &key[0]) == 1, "secretbox_verify", n)
		check(nvol.nvol_secretbox_open_detached(&d[0], &c[0], &tag[0], uint(n), &nonce[0], &key[0]) == 0, "secretbox_open", n)
		check(string(d[:n]) == string(m[:n]), "secretbox_open plaintext", n)
		tag[3] ~= 0x10
		check(nvol.nvol_secretbox_verify(&tag[0], &c[0], uint(n), &nonce[0], &key[0]) == 0, "secretbox_verify bad", n)
		check(nvol.nvol_secretbox_open_detached(&d[0], &c[0], &tag[0], uint(n), &nonce[0], &key[0]) == 1, "secretbox_open bad", n)
		for i in 0..<n { check(d[i] == 0, "secretbox_open bad left plaintext", n) }
	}
}

// ---- AES (FIPS 197, SP 800-38A): the known answers, and the 8-block step against single
// blocks; without AES-NI (the hook's 3) the same answers through the constant-time fallback
hx :: proc(s: string, out: []u8) {
	nib :: proc(c: u8) -> u8 { return c - '0' if c <= '9' else c - 'a' + 10 }
	for i in 0..<len(s) / 2 { out[i] = nib(s[2 * i]) << 4 | nib(s[2 * i + 1]) }
}

aes_tests :: proc() {
	KEYS := [2]string{"2b7e151628aed2a6abf7158809cf4f3c", "603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4"}
	WANT := [2]string{"874d6191b620e3261bef6864990db6ce9806f66b7970fdff8617187bb9fffdff5ae4df3edbd5d35e5b4f09020db03eab1e031dda2fbe03d1792170a0f3009cee", "601ec313775789a5b7a7f504bbf3d228f443e3ca4d62b59aca84e990cacaf5c52b0930daa23de94ce87017ba2d84988ddfc9c58db67aada613c2dd08457941a6"}
	CTRS := [2]string{"f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff", "fffffffffffffffffffffffffffffff5"}
	for ki in 0..<2 {
		key: [32]u8
		pt, want: [64]u8
		rk: [240]u8
		hx(KEYS[ki], key[:])
		hx("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e5130c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710", pt[:])
		hx(WANT[ki], want[:])
		rounds := u32(10 + 4 * ki)
		e := nvol.nvol_aes128_expand(&rk[0], &key[0]) if ki == 0 else nvol.nvol_aes256_expand(&rk[0], &key[0])
		for cs in CTRS {
			ctr: [16]u8
			hx(cs, ctr[:])
			out, zero, ks: [300]u8
			r := nvol.nvol_aes_ctr_xor(&out[0], &pt[0], 64, &rk[0], rounds, &ctr[0])
			check(e == 0 && r == 0, "aes", ki)
			if ctr[0] == 0xf0 { check(string(out[:64]) == string(want[:]), "aes ctr known answer", ki) }
			nvol.nvol_aes_ctr_xor(&ks[0], &zero[0], 300, &rk[0], rounds, &ctr[0])
			c0: u128 = 0
			for b in ctr { c0 = c0 << 8 | u128(b) }
			for j in 0..<19 {
				cj: [16]u8
				v := c0 + u128(j)
				for i in 0..<16 { cj[15 - i] = u8(v >> uint(8 * i)) }
				one: [16]u8
				n := min(16, 300 - 16 * j)
				nvol.nvol_aes_ctr_xor(&one[0], &zero[0], uint(n), &rk[0], rounds, &cj[0])
				check(string(ks[16 * j:16 * j + n]) == string(one[:n]), "aes key stream block", j)
			}
		}
	}
}

// ---- AES-GCM: the GCM paper's test cases 4 and 16, a 300-byte text across the 8-block GHASH
// step (tag from the oracle), the round trip and a changed tag (refused, zeros); with AES-NI and without it
gcm_tests :: proc() {
	KEYS := [2]string{"feffe9928665731c6d6a8f9467308308", "feffe9928665731c6d6a8f9467308308feffe9928665731c6d6a8f9467308308"}
	WANT_C := [2]string{"42831ec2217774244b7221b784d0d49ce3aa212f2c02a4e035c17e2329aca12e21d514b25466931c7d8f6a5aac84aa051ba30b396a0aac973d58e091", "522dc1f099567d07f47f37a32a84427d643a8cdcbfe5c0c97598a2bd2555d1aa8cb08e48590dbb3da7b08b1056828838c5f61e6393ba7a0abcc9f662"}
	WANT_T := [2]string{"5bc94fbc3221a5db94fae95ae7121a47", "76fc6ece0f4e1768cddf8853bb2d551b"}
	LONG_T := [2]string{"25d0a1498e9e98324da6a3af7c96553a", "e5d440fa9e82567672190651043bc24d"}
	for ki in 0..<2 {
		key: [32]u8
		st: [512]u8
		m, c, d, wc: [60]u8
		ad: [20]u8
		iv: [12]u8
		tag, wt: [16]u8
		hx(KEYS[ki], key[:])
		hx("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39", m[:])
		hx("feedfacedeadbeeffeedfacedeadbeefabaddad2", ad[:])
		hx("cafebabefacedbaddecaf888", iv[:])
		hx(WANT_C[ki], wc[:])
		hx(WANT_T[ki], wt[:])
		e := nvol.nvol_aes128gcm_init(&st[0], &key[0]) if ki == 0 else nvol.nvol_aes256gcm_init(&st[0], &key[0])
		seal := nvol.nvol_aes128gcm_encrypt if ki == 0 else nvol.nvol_aes256gcm_encrypt
		open := nvol.nvol_aes128gcm_decrypt if ki == 0 else nvol.nvol_aes256gcm_decrypt
		r := seal(&c[0], &tag[0], &m[0], 60, &ad[0], 20, &iv[0], &st[0])
		check(e == 0 && r == 0 && c == wc && tag == wt, "aes-gcm known answer", ki)
		for &b in d { b = 0x55 }
		check(open(&d[0], &c[0], 60, &tag[0], &ad[0], 20, &iv[0], &st[0]) == 0 && d == m, "aes-gcm open", ki)
		tag[5] ~= 4
		check(open(&d[0], &c[0], 60, &tag[0], &ad[0], 20, &iv[0], &st[0]) == 1, "aes-gcm open bad", ki)
		for b in d { check(b == 0, "aes-gcm open bad left plaintext", ki) }
		lm, lc: [300]u8
		la: [20]u8
		for i in 0..<300 { lm[i] = u8(i * 7 + 3) }
		for i in 0..<20 { la[i] = u8(i * 5 + 1) }
		for i in 0..<12 { iv[i] = u8(i) }
		for i in 0..<32 { key[i] = u8(i) }
		if ki == 0 { _ = nvol.nvol_aes128gcm_init(&st[0], &key[0]) } else { _ = nvol.nvol_aes256gcm_init(&st[0], &key[0]) }
		hx(LONG_T[ki], wt[:])
		check(seal(&lc[0], &tag[0], &lm[0], 300, &la[0], 20, &iv[0], &st[0]) == 0 && tag == wt, "aes-gcm 300 bytes", ki)
	}
}

// ---- AES-XTS: CAVP's XTSGenAES128 and XTSGenAES256 count 1, and 150 bytes through the 8-block
// step and ciphertext stealing (the oracle's), each back again; with AES-NI and without it
xts_tests :: proc() {
	KEYS := [2]string{"a1b90cba3f06ac353b2c343876081762090923026e91771815f29dab01932f2f", "1ea661c58d943a0e4801e42f4b0947149e7f9f8e3e68d0c7505210bd311a0e7cd6e13ffdf2418d8d1911c004cda58da3d619b7e2b9141e58318eea392cf41b08"}
	TWS := [2]string{"4faef7117cda59c66e4b92013e768ad5", "adf8d92627464ad2f0428e84a9f87564"}
	PTS := [2]string{"ebabce95b14d3c8d6fb350390790311c", "2eedea52cd8215e1acc647e810bbc3642e87287f8d2e57e36c0a24fbc12a202e"}
	CTS := [2]string{"778ae8b43cb98d5a825081d5be471c63", "cbaad0e2f6cea3f50b37f934d46a9b130b9d54f07e34f36af793e86f73c6d7db"}
	LONG := [2]string{"1fa42084d64e46b55663d4f32ac965d2ac5ffc8867e5077092b433dbf50962fa1830d46afd23b74b44650e4e2e6bf530f84fa0a0b0e07ffdbeb97de13175635ad80324f9ef76f0bcdbd68e33290b7f114604e3cc5048db58ce339d0e71a62e2dcc64a313d8b4bb54889e2b359fb720a9a2ccd5ba8e4199818137fa021d65dd40dbbe448a7963df8a76709ea556359509f11ec3c36da8", "036007a212f8a9d20bce7cd1d9b74b3c28ccd8ea431de8f498296a8bb0fc49be8b20163522ac6774233e159dbed2acf8b9d863ee4db4a8f8fb7076d2e1af85455e9151591cdda43a68ab34dec1ca89b3ea3323907a61b427514c923c1f77a4b6bda838983a7f2cec34b591b29512c3fedf72da8297d9e2587eaebeeee7f570539ef3746a7169eb10793797dcc7c3e5452b6c436884f1"}
	for ki in 0..<2 {
		key: [64]u8
		st: [768]u8
		tw: [16]u8
		m, c, d, want: [32]u8
		n := 16 if ki == 0 else 32
		hx(KEYS[ki], key[:])
		hx(TWS[ki], tw[:])
		hx(PTS[ki], m[:])
		hx(CTS[ki], want[:])
		init := nvol.nvol_aes128xts_init if ki == 0 else nvol.nvol_aes256xts_init
		enc := nvol.nvol_aes128xts_encrypt if ki == 0 else nvol.nvol_aes256xts_encrypt
		dec := nvol.nvol_aes128xts_decrypt if ki == 0 else nvol.nvol_aes256xts_decrypt
		e := init(&st[0], &key[0])
		r := enc(&c[0], &m[0], uint(n), &tw[0], &st[0])
		check(e == 0 && r == 0 && string(c[:n]) == string(want[:n]), "aes-xts known answer", ki)
		check(dec(&d[0], &c[0], uint(n), &tw[0], &st[0]) == 0 && string(d[:n]) == string(m[:n]), "aes-xts decrypt", ki)
		lm, lc, ld, lw: [150]u8
		for i in 0..<150 { lm[i] = u8(i * 7 + 3) }
		for i in 0..<64 { key[i] = u8(i * 11 + 5) }
		for i in 0..<16 { tw[i] = u8(i) }
		_ = init(&st[0], &key[0])
		hx(LONG[ki], lw[:])
		check(enc(&lc[0], &lm[0], 150, &tw[0], &st[0]) == 0 && lc == lw, "aes-xts 150 bytes", ki)
		check(dec(&ld[0], &lc[0], 150, &tw[0], &st[0]) == 0 && ld == lm, "aes-xts 150 bytes back", ki)
	}
}

// ---- AEGIS-128L and AEGIS-256: the draft's A.2.6 and A.3.6 (both tag lengths), 150 bytes with
// the oracle's 32-byte tag, the round trip and a changed tag (refused, zeros); with AES-NI and without it
aegis_tests :: proc() {
	KEYS := [2]string{"10010000000000000000000000000000", "1001000000000000000000000000000000000000000000000000000000000000"}
	NONCES := [2]string{"10000200000000000000000000000000", "1000020000000000000000000000000000000000000000000000000000000000"}
	CTS := [2]string{"b31052ad1cca4e291abcf2df3502e6bdb1bfd6db36798be3607b1f94d34478aa7ede7f7a990fec10", "57754a7d09963e7c787583a2e7b859bb24fa1e04d49fd550b2511a358e3bca252a9b1b8b30cc4a67"}
	T16 := [2]string{"7542a745733014f9474417b337399507", "ab8a7d53fd0e98d727accca94925e128"}
	T32 := [2]string{"b91e2947a33da8bee89b6794e647baf0fc835ff574aca3fc27c33be0db2aff98", "a3aca270c006094d71c20e6910b5161c0826df233d08919a566ec2c05990f734"}
	LONG := [2]string{"16eca0b7fe65eb99aae0aa40631815f9025c15628026c5d7121a28c1a858d294", "01accff052129313c2afffdd7e589a91b1b13e12e0043088dfa524bf7f29c5a0"}
	for ai in 0..<2 {
		key, nonce: [32]u8
		ad: [42]u8
		m, c, d, want: [40]u8
		hx(KEYS[ai], key[:])
		hx(NONCES[ai], nonce[:])
		hx("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20212223242526272829", ad[:])
		hx("101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f3031323334353637", m[:])
		hx(CTS[ai], want[:])
		seal := nvol.nvol_aegis128l_encrypt if ai == 0 else nvol.nvol_aegis256_encrypt
		open := nvol.nvol_aegis128l_decrypt if ai == 0 else nvol.nvol_aegis256_decrypt
		for tl in ([]u32{16, 32}) {
			tag, wt: [32]u8
			hx(T16[ai] if tl == 16 else T32[ai], wt[:])
			r := seal(&c[0], &tag[0], tl, &m[0], 40, &ad[0], 42, &nonce[0], &key[0])
			check(r == 0 && c == want && tag == wt, "aegis known answer", ai)
			for &b in d { b = 0x55 }
			check(open(&d[0], &c[0], 40, &tag[0], tl, &ad[0], 42, &nonce[0], &key[0]) == 0 && d == m, "aegis open", ai)
			tag[3] ~= 8
			check(open(&d[0], &c[0], 40, &tag[0], tl, &ad[0], 42, &nonce[0], &key[0]) == 1, "aegis open bad", ai)
			for b in d { check(b == 0, "aegis open bad left plaintext", ai) }
		}
		lm, lc: [150]u8
		la: [20]u8
		lt, lw: [32]u8
		for i in 0..<150 { lm[i] = u8(i * 7 + 3) }
		for i in 0..<20 { la[i] = u8(i * 5 + 1) }
		for i in 0..<32 { key[i] = u8(i * 11 + 5); nonce[i] = u8(i) }
		hx(LONG[ai], lw[:])
		check(seal(&lc[0], &lt[0], 32, &lm[0], 150, &la[0], 20, &nonce[0], &key[0]) == 0 && lt == lw, "aegis 150 bytes", ai)
	}
}

// ---- BLAKE3: test_vectors.json's lengths 0, 1025 and 31744 in the three modes (the first 32
// bytes), whole and fed 100 bytes at a time
blake3_tests :: proc() {
	NS := [3]int{0, 1025, 31744}
	WANT := [3][3]string{{"af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262", "d00278ae47eb27b34faecf67b4fe263f82d5412916c1ffd97c8cb7fb814b8444", "62b6960e1a44bcc1eb1a611a8d6235b6b4b78f32e7abc4fb4c6cdcce94895c47"}, {"92b2b75604ed3c761f9d6f62392c8a9227ad0ea3f09573e783f1498a4ed60d26", "357dc55de0c7e382c900fd6e320acc04146be01db6a8ce7210b7189bd664ea69", "efa53b389ab67c593dba624d898d0f7353ab99e4ac9d42302ee64cbf9939a419"}, {"2cc39783c223154fea8dfb7c1b1660f2ac2dcbd1c1de8277b0b0dd39b7e50d7d", "effaa245f065fbf82ac186839a249707c3bddf6d3fdda22d1b95a3c970379bcb", "39772aef80e0ebe60596361e45b061e8f417429d529171b6764468c22928e28e"}}
	kb: [32]u8
	cb: [64]u8
	copy(kb[:], "whats the Elvish word for friend")
	ctxlen := copy(cb[:], "BLAKE3 2019-12-27 16:29:52 test vectors context")
	data: [31744]u8
	for i in 0..<len(data) { data[i] = u8(i % 251) }
	st: [2176]u8
	for n, vi in NS {
		for mode in 0..<3 {
			for step in ([]int{n, 100}) {
				switch mode {
				case 0: _ = nvol.nvol_blake3_init(&st[0])
				case 1: _ = nvol.nvol_blake3_init_keyed(&st[0], &kb[0])
				case: _ = nvol.nvol_blake3_init_derive_key(&st[0], &cb[0], uint(ctxlen))
				}
				for at := 0; at < n; at += max(step, 1) {
					_ = nvol.nvol_blake3_update(&st[0], &data[at], uint(min(max(step, 1), n - at)))
				}
				out, want: [32]u8
				_ = nvol.nvol_blake3_finalize(&st[0], &out[0], 32)
				hx(WANT[mode][vi], want[:])
				check(out == want, "blake3", n, mode, step)
			}
		}
	}
}

// ---- BLAKE2b and BLAKE2s: BLAKE2's KAT (the empty input unkeyed, 255 bytes under the longest
// key), whole and fed 7 bytes at a time
blake2_tests :: proc() {
	data, key: [255]u8
	for i in 0..<255 { data[i] = u8(i); key[i] = u8(i) }
	WANT := [2][2]string{{"786a02f742015903c6c6fd852552d272912f4740e15847618a86e217f71f5419d25e1031afee585313896444934eb04b903a685b1448b755d56f701afe9be2ce", "142709d62e28fcccd0af97fad0f8465b971e82201dc51070faa0372aa43e92484be1c1e73ba10906d5d1853db6a4106e0a7bf9800d373d6dee2d46d62ef2a461"}, {"69217a3079908094e11121d042354a7c1f55b6482ca1a51e1b250dfd1ed0eef9", "3fb735061abc519dfe979e54c1ee5bfad0a9d858b3315bad34bde999efd724dd"}}
	for big in 0..<2 {
		half := 64 if big == 0 else 32
		for keyed in 0..<2 {
			n, kl := 255 * keyed, half * keyed
			for step in ([]int{max(n, 1), 7}) {
				st: [256]u8
				out, want: [64]u8
				if big == 0 {
					_ = nvol.nvol_blake2b_init(&st[0], uint(half), &key[0], uint(kl))
					for at := 0; at < n; at += step { _ = nvol.nvol_blake2b_update(&st[0], &data[at], uint(min(step, n - at))) }
					_ = nvol.nvol_blake2b_final(&st[0], &out[0])
				} else {
					_ = nvol.nvol_blake2s_init(&st[0], uint(half), &key[0], uint(kl))
					for at := 0; at < n; at += step { _ = nvol.nvol_blake2s_update(&st[0], &data[at], uint(min(step, n - at))) }
					_ = nvol.nvol_blake2s_final(&st[0], &out[0])
				}
				hx(WANT[big][keyed], want[:])
				check(out == want, "blake2", big, n, step)
			}
		}
	}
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

// ---- the rows of the mollifier between walls (nvol/kernels/mollify27.py) against mirai's vof_mollify
// (plugins/physics/runtime/sim/fluid_vof_forces.odin, verbatim but for its job and its grid), on whole cylinders, bit
// for bit: 24 cells across, mirai's default, and 13, whose rows leave a tail

mollify27_tests :: proc() {
	CELLS, HEIGHT :: 24, 9                     // of mirai's arrays
	P :: CELLS + 2                             // the kernel's, padded with a wall on every side
	SY, SZ :: P, P * (HEIGHT + 2)
	Grid :: struct {
		n, m: int,
		f, x, got: [CELLS * HEIGHT * CELLS]f32,
		solid, near_wall: [CELLS * HEIGHT * CELLS]u8,
		pf: [SZ * P]f32,
		ps: [SZ * P]u32,
	}
	vof_cell :: proc "contextless" (i, j, k: int) -> int { return (k * HEIGHT + j) * CELLS + i }
	vof_solid :: proc "contextless" (g: ^Grid, i, j, k: int) -> bool {
		return i < 0 || j < 0 || k < 0 || i >= g.n || j >= g.m || k >= g.n || g.solid[vof_cell(i, j, k)] != 0
	}
	at :: proc "contextless" (g: ^Grid, i, j, k, di, dj, dk: int) -> f32 {
		for d in ([4][3]int{{di, dj, dk}, {0, dj, dk}, {di, dj, 0}, {0, dj, 0}}) {
			if !vof_solid(g, i + d.x, j + d.y, k + d.z) { return g.f[vof_cell(i + d.x, j + d.y, k + d.z)] }
		}
		return g.f[vof_cell(i, j, k)]
	}
	rng := Rng{0x0DDC_0FFE_E15B_AD00}
	for n in ([]int{24, 13}) {
		g := new(Grid, context.temp_allocator)
		g.n, g.m = n, HEIGHT
		g.ps, g.pf = max(u32), transmute(f32)u32(0x7FC0_0000)            // NaN in the walls: none may reach a result
		for k in 0..<n { for j in 0..<g.m { for i in 0..<n {
			c, p := vof_cell(i, j, k), (k + 1) * SZ + (j + 1) * SY + i + 1
			x, z := f32(i) + 0.5 - f32(n) / 2, f32(k) + 0.5 - f32(n) / 2
			if x * x + z * z > f32(n * n) / 4 || below(&rng, 200) == 0 { g.solid[c] = 1; continue }
			g.f[c] = fft_value(&rng)
			g.pf[p], g.ps[p] = g.f[c], 0
		} } }
		same := true
		for k in 0..<n { for j in 0..<g.m {
			for i in 0..<n {
				c := vof_cell(i, j, k)
				for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 { if vof_solid(g, i + di, j + dj, k + dk) { g.near_wall[c] = 1 } } } }
				if g.solid[c] != 0 { g.x[c] = 0; continue }
				sum := f32(0)
				for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 {
					weight := f32((2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk)))
					sum += weight * at(g, i, j, k, di, dj, dk)
				} } }
				g.x[c] = sum / 64
			}
			c, p := vof_cell(0, j, k), (k + 1) * SZ + (j + 1) * SY + 1
			same &= nvol.nvol_mollify27_row_f32(([^]u8)(&g.got[c]), ([^]u8)(&g.pf[p]), ([^]u8)(&g.ps[p]), &g.near_wall[c], SY, SZ, uint(n)) == 0
		} }
		for x, c in g.x { same &= transmute(u32)x == transmute(u32)g.got[c] }
		check(same, "mollify27_row_f32 != mirai's vof_mollify", n, HEIGHT)
	}
	free_all(context.temp_allocator)
}

// ---- the transposition (nvol/kernels/transpose.py) against two loops, word for word: every shape up to 20 x 20,
// random words with NaNs among them, and the clients' shapes there and back; then with strides, the gaps of out included

transpose_tests :: proc() {
	rng := Rng{0x0DDC_0FFE_E15B_AD00}
	one :: proc(rng: ^Rng, w, h: int) -> bool {
		src, out, back := make([]u32, w * h, context.temp_allocator), make([]u32, w * h + 1, context.temp_allocator), make([]u32, w * h + 1, context.temp_allocator)
		for &x in src { x = u32(next(rng) >> 32) | (below(rng, 8) == 0 ? 0x7F80_0000 : 0) }
		out[w * h], back[w * h] = 0xEEEE_EEEE, 0xEEEE_EEEE
		same := nvol.nvol_transpose_f32(([^]u8)(raw_data(out)), ([^]u8)(raw_data(src)), uint(w), uint(h)) == 0
		same &= nvol.nvol_transpose_f32(([^]u8)(raw_data(back)), ([^]u8)(raw_data(out)), uint(h), uint(w)) == 0
		for y in 0..<h { for x in 0..<w { same &= out[x * h + y] == src[y * w + x] && back[y * w + x] == src[y * w + x] } }
		return same && out[w * h] == 0xEEEE_EEEE && back[w * h] == 0xEEEE_EEEE
	}
	for w in 0..=20 { for h in 0..=20 { check(one(&rng, w, h), "transpose_f32", w, h) }; free_all(context.temp_allocator) }
	for s in ([][2]int{{256, 8}, {512, 8}, {128, 128}, {257, 9}, {100, 33}, {1000, 3}}) { check(one(&rng, s[0], s[1]), "transpose_f32", s[0], s[1]) }
	free_all(context.temp_allocator)
	apart :: proc(rng: ^Rng, w, h, stride_out, stride_src: int) -> bool {
		src, out, want := make([]u32, (h - 1) * stride_src + w, context.temp_allocator), make([]u32, (w - 1) * stride_out + h + 1, context.temp_allocator), make([]u32, (w - 1) * stride_out + h + 1, context.temp_allocator)
		for &x in src { x = u32(next(rng) >> 32) | (below(rng, 8) == 0 ? 0x7F80_0000 : 0) }
		for &x, i in out { x = u32(next(rng) >> 32); want[i] = x }
		for y in 0..<h { for x in 0..<w { want[x * stride_out + y] = src[y * stride_src + x] } }
		same := nvol.nvol_transpose_strided_f32(([^]u8)(raw_data(out)), uint(stride_out), ([^]u8)(raw_data(src)), uint(stride_src), uint(w), uint(h)) == 0
		for x, i in out { same &= x == want[i] }
		return same
	}
	for w in 1..=20 { for h in 1..=20 { check(apart(&rng, w, h, h + below(&rng, 9), w + below(&rng, 9)), "transpose_strided_f32", w, h) }; free_all(context.temp_allocator) }
	for n in ([]int{1, 2, 4, 8, 16, 32, 64, 256}) {        // O10's lines, 256 apart, there and back
		check(apart(&rng, n, 8, 8, 256), "transpose_strided_f32", n, 8)
		check(apart(&rng, 8, n, 256, 8), "transpose_strided_f32", 8, n)
	}
	free_all(context.temp_allocator)
}

// ---- the bank of eight cascades of biquads (nvol/kernels/biquad8.py) against mirai's eq_stages (audio/direct.odin,
// verbatim but for the count of stages, a parameter here), a cascade for each column, bit for bit: samples and state,
// 0 to 11 stages, whole chunks and short ones that carry the state on. On x86-64 again with FTZ and DAZ set, as mirai's
// mixer runs it

BIQUAD_STAGES :: 11
Biquad :: struct { b0, b1, b2, a1, a2: f32 }
Biquad_State :: struct { z1, z2: f32 }

eq_stages :: proc "contextless" (filters: ^[BIQUAD_STAGES]Biquad, states: ^[BIQUAD_STAGES]Biquad_State, samples: []f32, N: int) {
	f, s := filters^, states^
	for &x in samples {
		for k in 0..<N {
			y := f[k].b0 * x + s[k].z1
			s[k].z1 = f[k].b1 * x - f[k].a1 * y + s[k].z2
			s[k].z2 = f[k].b2 * x - f[k].a2 * y
			x = y
		}
	}
	states^ = s
}

when ODIN_ARCH == .amd64 {
	@(enable_target_feature = "sse")
	flush_subnormals :: #force_no_inline proc "contextless" (on: bool) {
		FLUSH :: u32(1 << 6 | 1 << 15)
		x86._mm_setcsr(x86._mm_getcsr() | FLUSH if on else x86._mm_getcsr() &~ FLUSH)
	}
}

biquad8_tests :: proc() {
	Bank :: struct {
		lines: [8][256]f32, filters: [8][BIQUAD_STAGES]Biquad, states: [8][BIQUAD_STAGES]Biquad_State,
		rows: [256][8]f32, coeffs: [BIQUAD_STAGES][5][8]f32, state: [BIQUAD_STAGES][2][8]f32,
	}
	// `scale` brings the samples and the state down to the subnormals
	one :: proc(rng: ^Rng, b: ^Bank, stages: int, chunks: []int, scale: f32) -> bool {
		for f in 0..<8 {
			for k in 0..<BIQUAD_STAGES {
				// a peak of the Audio EQ Cookbook: stable
				w, q, a := math.PI * (0.01 + 0.0095 * f64(below(rng, 100))), 0.5 + 0.05 * f64(below(rng, 100)), 0.5 + 0.01 * f64(below(rng, 150))
				alpha := math.sin(w) / (2 * q)
				n := 1 + alpha / a
				b.filters[f][k] = {f32((1 + alpha * a) / n), f32(-2 * math.cos(w) / n), f32((1 - alpha * a) / n), f32(-2 * math.cos(w) / n), f32((1 - alpha / a) / n)}
				b.states[f][k] = {fft_value(rng) * scale, fft_value(rng) * scale}
				for c, i in transmute([5]f32)b.filters[f][k] { b.coeffs[k][i][f] = c }
				b.state[k][0][f], b.state[k][1][f] = b.states[f][k].z1, b.states[f][k].z2
			}
		}
		same := true
		for n in chunks {
			for f in 0..<8 { for t in 0..<n { b.lines[f][t] = fft_value(rng) * scale; b.rows[t][f] = b.lines[f][t] } }
			for f in 0..<8 { eq_stages(&b.filters[f], &b.states[f], b.lines[f][:n], stages) }
			same &= nvol.nvol_biquad8_f32(([^]u8)(&b.rows), ([^]u8)(&b.coeffs), ([^]u8)(&b.state), uint(stages), uint(n)) == 0
			for f in 0..<8 {
				for t in 0..<n { same &= transmute(u32)b.rows[t][f] == transmute(u32)b.lines[f][t] }
				for k in 0..<BIQUAD_STAGES {
					same &= transmute(u32)b.state[k][0][f] == transmute(u32)b.states[f][k].z1
					same &= transmute(u32)b.state[k][1][f] == transmute(u32)b.states[f][k].z2
				}
			}
		}
		return same
	}
	all :: proc(what: string) {
		rng := Rng{0x0DDC_0FFE_E15B_AD00}
		b := new(Bank, context.temp_allocator)
		for stages in 0..=BIQUAD_STAGES { for scale in ([]f32{1, 1e-38}) {
			check(one(&rng, b, stages, {0, 1, 2, 3, 4, 5, 6, 7, 8, 33, 64, 255, 256, 256}, scale), what, stages, scale)
		} }
	}
	all("biquad8_f32 != mirai's eq_stages")
	when ODIN_ARCH == .amd64 {
		flush_subnormals(true)
		all("biquad8_f32 != mirai's eq_stages, with FTZ and DAZ")
		flush_subnormals(false)
	}
	free_all(context.temp_allocator)
}

// ---- the two steps of the real FFT (nvol/kernels/rfft.py) against mirai's fft_forward and fft_inverse
// (std/math/fft.odin, verbatim but for the structure, whose tables come as parameters, and the checks of lengths), bit
// for bit: the whole chain a caller runs, with the kernels of the FFT and of the transposition, in one array and in two.
// On x86-64 again with FTZ and DAZ set, as mirai's mixer runs it

ref_fft_forward :: proc "contextless" (m:int,reverse:[]u32,twiddle,post,work,signal,spectrum:[]f32) #no_bounds_check {
    z:=raw_data(work)
    copy(work,signal[:2*m])
    ref_fft_complex(m,reverse,twiddle,work,-1)
    s:=raw_data(spectrum)
    p:=raw_data(post)
    zr,zi:=z[0],z[1]
    s[0],s[1]=zr+zi,0
    s[2*m],s[2*m+1]=zr-zi,0
    for k in 1..<m {
        ar,ai:=z[2*k],z[2*k+1]
        br,bi:=z[2*(m-k)],-z[2*(m-k)+1]
        er,ei:=(ar+br)*0.5,(ai+bi)*0.5
        // (a-b)/(2i)
        or_,oi:=(ai-bi)*0.5,-(ar-br)*0.5
        pr,pi:=p[2*k],p[2*k+1]
        s[2*k]=er+pr*or_-pi*oi
        s[2*k+1]=ei+pr*oi+pi*or_
    }
}

ref_fft_inverse :: proc "contextless" (m:int,reverse:[]u32,twiddle,post,work,spectrum,signal:[]f32) #no_bounds_check {
    z:=raw_data(work)
    s:=raw_data(spectrum)
    p:=raw_data(post)
    for k in 0..<m {
        ar,ai:=s[2*k],s[2*k+1]
        br,bi:=s[2*(m-k)],-s[2*(m-k)+1]
        er,ei:=(ar+br)*0.5,(ai+bi)*0.5
        dr,di:=(ar-br)*0.5,(ai-bi)*0.5
        // times conj(post)
        pr,pi:=p[2*k],-p[2*k+1]
        or_,oi:=dr*pr-di*pi,dr*pi+di*pr
        // even + i*odd
        z[2*k]=er-oi
        z[2*k+1]=ei+or_
    }
    ref_fft_complex(m,reverse,twiddle,work,1)
    scale:=1/f32(m)
    out:=raw_data(signal)
    for i in 0..<2*m {out[i]=z[i]*scale}
}

rfft_tests :: proc() {
	bytes :: proc(v: $T/[]$E) -> [^]u8 { return ([^]u8)(raw_data(v)) }
	equal :: proc(a, b: []f32) -> bool {
		for x, i in a { if transmute(u32)x != transmute(u32)b[i] { return false } }
		return len(a) == len(b)
	}
	all :: proc(what: string) {
		rng := Rng{0x0F0F_1E2D_3C4B_5A69}
		for m in ([]int{1, 2, 4, 8, 32, 64, 256, 512}) { for count in ([]int{8, 24}) { for scale in ([]f32{1, 1e-38}) { for same in ([]bool{false, true}) {
			alloc := context.temp_allocator
			n := 2 * m
			reverse, twiddle := ref_fft_tables(m)
			post, work := make([]f32, n, alloc), make([]f32, n, alloc)
			for k in 0..<m {
				angle := -2 * math.PI * f64(k) / f64(n)
				post[2 * k], post[2 * k + 1] = f32(math.cos(angle)), f32(math.sin(angle))
			}
			signals, spectra, back := make([]f32, n * count, alloc), make([]f32, (n + 2) * count, alloc), make([]f32, n * count, alloc)
			for &x in signals { x = fft_value(&rng) * scale }
			for t in 0..<count {
				ref_fft_forward(m, reverse, twiddle, post, work, signals[n * t:][:n], spectra[(n + 2) * t:][:n + 2])
				ref_fft_inverse(m, reverse, twiddle, post, work, spectra[(n + 2) * t:][:n + 2], back[n * t:][:n])
			}
			z, spectrum := make([]f32, (n + 2) * count, alloc), make([]f32, (n + 2) * count, alloc)
			if same { z = spectrum }
			got := make([]f32, (n + 2) * count, alloc)
			w, h := uint(n), uint(count)
			rc := nvol.nvol_transpose_f32(bytes(z), bytes(signals), w, h)
			rc |= nvol.nvol_fft_complex_batch(bytes(z), uint(m), h, bytes(reverse), bytes(twiddle), 0)
			rc |= nvol.nvol_rfft_split_batch(bytes(spectrum), bytes(z), bytes(post), uint(m), h)
			rc |= nvol.nvol_transpose_f32(bytes(got), bytes(spectrum), h, w + 2)
			check(rc == 0 && equal(got, spectra), what, "forward", m, count, scale, same)
			rc = nvol.nvol_transpose_f32(bytes(spectrum), bytes(spectra), w + 2, h)
			rc |= nvol.nvol_rfft_merge_batch(bytes(z), bytes(spectrum), bytes(post), uint(m), h)
			rc |= nvol.nvol_fft_complex_batch(bytes(z), uint(m), h, bytes(reverse), bytes(twiddle), 1)
			rc |= nvol.nvol_transpose_f32(bytes(got), bytes(z), h, w)
			for &x in got[:n * count] { x *= 1 / f32(m) }
			check(rc == 0 && equal(got[:n * count], back), what, "inverse", m, count, scale, same)
			free_all(alloc)
		} } } }
	}
	all("rfft != mirai's")
	when ODIN_ARCH == .amd64 {
		flush_subnormals(true)
		all("rfft != mirai's, with FTZ and DAZ")
		flush_subnormals(false)
	}
}

// ---- the rows of shallow water (nvol/kernels/shallow.py) against mirai's shallow_minmod and shallow_velocity
// (plugins/physics/runtime/sim/fluid_shallow.odin, verbatim but for theta, a parameter here), bit for bit; on x86-64 again
// with FTZ and DAZ set

ref_shallow_minmod :: #force_inline proc "contextless" (back,middle,ahead,theta:f32) -> f32 {
    a,b,c:=theta*back,middle,theta*ahead
    if a>0 && b>0 && c>0 {return min(a,b,c)}
    if a<0 && b<0 && c<0 {return max(a,b,c)}
    return 0
}

ref_shallow_velocity :: #force_inline proc "contextless" (h,q,eps:f32) -> f32 {
    h4:=h*h*h*h
    if h4>=eps {return q/h}
    return math.SQRT_TWO*h*q/intrinsics.sqrt(h4+eps)
}

shallow_tests :: proc() {
	MOST :: 65
	bytes :: proc(v: []f32) -> [^]u8 { return ([^]u8)(raw_data(v)) }
	nan :: proc(x: f32) -> bool { return x != x }
	// a neighbour: equal, opposite, a little apart, any value, an infinity or a NaN
	beside :: proc(rng: ^Rng, x, scale: f32) -> f32 {
		switch below(rng, 24) {
		case 0, 1: return x
		case 2:    return -x
		case 3:    return fft_value(rng) * scale
		case 4:
			odd := [3]u32{0x7F80_0000, 0xFF80_0000, 0x7FC0_0000}
			return transmute(f32)odd[below(rng, 3)]
		}
		return x + scale * f32(below(rng, 2001) - 1000) / 1_000_000
	}
	all :: proc(what: string) {
		rng := Rng{0x5EA5_0F5A_110C_4E11}
		w, m, e, got, want: [MOST]f32
		for round in 0..<8 { for n in 0..=MOST {
			scale := round % 4 == 3 ? f32(1e-37) : 1
			dx, theta, eps := round % 4 == 2 ? f32(0.25) : f32(0.2) / 32, round % 4 == 2 ? f32(1) : f32(1.3), f32(1e-4) * 1e-4 * 1e-4 * 1e-4
			for i in 0..<n {
				m[i] = fft_value(&rng) * 0.02 * scale
				w[i], e[i] = beside(&rng, m[i], scale), beside(&rng, m[i], scale)
				if round % 4 == 2 { m[i] = f32(below(&rng, 16)); w[i], e[i] = m[i] - f32(below(&rng, 3) - 1), m[i] + f32(below(&rng, 3) - 1) }
				want[i] = ref_shallow_minmod((m[i] - w[i]) / dx, (e[i] - w[i]) / (2 * dx), (e[i] - m[i]) / dx, theta)
			}
			same := nvol.nvol_minmod_slopes_f32(bytes(got[:]), bytes(w[:]), bytes(m[:]), bytes(e[:]), transmute(u32)dx, transmute(u32)theta, uint(n)) == 0
			for i in 0..<n { same &= transmute(u32)got[i] == transmute(u32)want[i] }
			check(same, what, "minmod_slopes_f32 != mirai's", n, round)
			for i in 0..<n {
				m[i] = below(&rng, 3 + 60 * (round % 2)) != 0 ? 0.01 + f32(below(&rng, 1000)) / 100_000 : f32(below(&rng, 4)) * 5e-5
				w[i] = beside(&rng, 0, scale)
				if below(&rng, 200) == 0 { m[i] = beside(&rng, fft_value(&rng), scale) }
				want[i] = ref_shallow_velocity(m[i], w[i], eps)
			}
			same = nvol.nvol_shallow_velocity_f32(bytes(got[:]), bytes(m[:]), bytes(w[:]), transmute(u32)eps, uint(n)) == 0
			for i in 0..<n { same &= transmute(u32)got[i] == transmute(u32)want[i] || nan(got[i]) && nan(want[i]) }
			check(same, what, "shallow_velocity_f32 != mirai's", n, round)
		} }
	}
	all("shallow:")
	when ODIN_ARCH == .amd64 {
		flush_subnormals(true)
		all("shallow, with FTZ and DAZ:")
		flush_subnormals(false)
	}
}

// ---- between f32 and Q15 (nvol/kernels/convert.py) against the loops of mirai's fft_batch and conv13 (std/simd/simd.odin:
// the conversions of their Integer forms, verbatim but for the structure, whose arrays come as parameters), bit for bit; on
// x86-64 the conversions again with FTZ and DAZ set. Then what those loops leave undefined

ref_batch_to_q15 :: proc "contextless" (planar:[]f32,q15:[]i16,tops,scale:[]f32,rows,n:int) #no_bounds_check {
    for t in 0..<n {
        top:f32
        for e in 0..<rows {top=max(top,abs(planar[e*n+t]))}
        tops[t]=top
        scale[t]=top>0?23170/top:0
    }
    for e in 0..<rows {
        for t in 0..<n {q15[e*n+t]=i16(math.round(planar[e*n+t]*scale[t]))}
    }
}

ref_batch_from_q15 :: proc "contextless" (q15:[]i16,planar,scale:[]f32,rows,n:int) #no_bounds_check {
    for e in 0..<rows {
        for t in 0..<n {planar[e*n+t]=f32(q15[e*n+t])*scale[t]}
    }
}

convert_tests :: proc() {
	bytes :: proc(v: $T/[]$E) -> [^]u8 { return ([^]u8)(raw_data(v)) }
	equal :: proc(a, b: []f32) -> bool {
		for x, i in a { if transmute(u32)x != transmute(u32)b[i] { return false } }
		return len(a) == len(b)
	}
	all :: proc(what: string, flushed: bool) {
		rng := Rng{0x0B5E_55ED_5CA1_AB1E}
		alloc := context.temp_allocator
		for n in 0..=80 { for scale in ([]f32{1, 1e-20, 1e-37}) {
			x, wide := make([]f32, n, alloc), make([]i32, n, alloc)
			for &v in x { v = fft_value(&rng) * scale }
			for &v in wide { v = i32(next(&rng)) }
			top: f32
			for v in x { top = max(top, abs(v)) }
			s := top > 1e-34 ? 32767 / top : 1
			q, got_q := make([]i16, n, alloc), make([]i16, n, alloc)
			back, got := make([]f32, n, alloc), make([]f32, n, alloc)
			got_top := []f32{-1}
			rc := nvol.nvol_max_abs_f32(bytes(got_top), bytes(x), uint(n))
			check(rc == 0 && (flushed || got_top[0] == top), what, "max_abs_f32 != mirai's", n, scale)
			for v, i in x { q[i] = i16(math.round(v * s)) }
			rc = nvol.nvol_f32_to_q15(bytes(got_q), bytes(x), transmute(u32)s, uint(n))
			check(rc == 0 && slice.equal(got_q, q), what, "f32_to_q15 != mirai's", n, scale)
			for v, i in q { back[i] = f32(v) * (scale / 23170) }
			rc = nvol.nvol_q15_to_f32(bytes(got), bytes(q), transmute(u32)(scale / 23170), uint(n))
			check(rc == 0 && equal(got, back), what, "q15_to_f32 != mirai's", n, scale)
			for v, i in wide { back[i] = f32(v) * scale }
			rc = nvol.nvol_i32_to_f32(bytes(got), bytes(wide), transmute(u32)scale, uint(n))
			check(rc == 0 && equal(got, back), what, "i32_to_f32 != mirai's", n, scale)
			free_all(alloc)
		} }
		for rows in ([]int{1, 2, 3, 7, 32, 512}) { for count in ([]int{16, 48}) {
			n := rows * count
			x, tops, scale := make([]f32, n, alloc), make([]f32, count, alloc), make([]f32, count, alloc)
			q, got_q := make([]i16, n, alloc), make([]i16, n, alloc)
			back, got, got_tops := make([]f32, n, alloc), make([]f32, n, alloc), make([]f32, count, alloc)
			for &v, i in x { v = i % count == 5 ? 0 : fft_value(&rng) * f32(math.ldexp(1.0, i % count - 8)) }
			ref_batch_to_q15(x, q, tops, scale, rows, count)
			rc := nvol.nvol_max_abs_f32_batch(bytes(got_tops), bytes(x), uint(rows), uint(count))
			check(rc == 0 && (flushed || equal(got_tops, tops)), what, "max_abs_f32_batch != mirai's", rows, count)
			rc = nvol.nvol_f32_to_q15_batch(bytes(got_q), bytes(x), bytes(scale), uint(rows), uint(count))
			check(rc == 0 && slice.equal(got_q, q), what, "f32_to_q15_batch != mirai's", rows, count)
			for &s in scale { s = s > 0 ? f32(rows / 2) / s : 0 }
			ref_batch_from_q15(q, back, scale, rows, count)
			rc = nvol.nvol_q15_to_f32_batch(bytes(got), bytes(q), bytes(scale), uint(rows), uint(count))
			check(rc == 0 && equal(got, back), what, "q15_to_f32_batch != mirai's", rows, count)
			free_all(alloc)
		} }
	}
	all("convert:", false)
	when ODIN_ARCH == .amd64 {
		flush_subnormals(true)
		all("convert, with FTZ and DAZ:", true)
		flush_subnormals(false)
	}
	inf, nan := math.INF_F32, math.QNAN_F32
	under := transmute(f32)u32(0x3EFF_FFFF)                   // 0.49999997
	x := [?]f32{under, -under, 0.5, -0.5, 2.5, -2.5, 32767.5, -32768.5, 1e10, -1e10, inf, -inf, nan, -nan, -0.0, 7, nan, 1.5}
	want := [?]i16{0, 0, 1, -1, 3, -3, 32767, -32768, 32767, -32768, 32767, -32768, 0, 0, 0, 7, 0, 2}
	got: [len(x)]i16
	for n in ([]int{7, 16, len(x)}) {
		rc := nvol.nvol_f32_to_q15(bytes(got[:]), bytes(x[:]), 0x3F80_0000, uint(n))
		check(rc == 0 && slice.equal(got[:n], want[:n]), "f32_to_q15 at the halves and past the ends", n, got)
	}
}

// ---- the Walsh-Hadamard transform of 16 (nvol/kernels/fwht16.py) against mirai's hadamard (audio/reverb_network.odin) in
// its two versions, verbatim but for the name of the size: the loop it had and the straight code it has, bit for bit; on
// x86-64 again with FTZ and DAZ set, as mirai's mixer runs it

ref_hadamard_loop :: proc "contextless" (s:^[16]f32) {
    for half:=1;half<16;half*=2 {
        for i in 0..<16 {
            if i&half!=0 {continue}
            a,b:=s[i],s[i+half]
            s[i],s[i+half]=a+b,a-b
        }
    }
    for &x in s {x*=0.25}
}

ref_hadamard :: proc "contextless" (s:^[16]f32) {
    v:=s^
    #unroll for i in 0..<8 {a,b:=v[2*i],v[2*i+1];v[2*i],v[2*i+1]=a+b,a-b}
    #unroll for i in 0..<4 {#unroll for j in 0..<2 {a,b:=v[4*i+j],v[4*i+j+2];v[4*i+j],v[4*i+j+2]=a+b,a-b}}
    #unroll for i in 0..<2 {#unroll for j in 0..<4 {a,b:=v[8*i+j],v[8*i+j+4];v[8*i+j],v[8*i+j+4]=a+b,a-b}}
    #unroll for j in 0..<8 {a,b:=v[j],v[j+8];v[j],v[j+8]=a+b,a-b}
    #unroll for i in 0..<16 {v[i]*=0.25}
    s^=v
}

fwht16_tests :: proc() {
	MOST :: 9
	Rows :: [MOST][16]f32
	bytes :: proc(v: ^Rows) -> [^]u8 { return ([^]u8)(v) }
	equal :: proc(a, b: [][16]f32) -> bool { return slice.equal(slice.to_bytes(a), slice.to_bytes(b)) }
	all :: proc(what: string) {
		rng := Rng{0x16AD_A3A2_D00D_1E55}
		for round in 0..<40 { for n in 0..=MOST {
			x, want, straight, got: Rows
			for &v in x[:n] { for &s in v { s = fft_value(&rng) * (round % 4 == 3 ? 1e-37 : 1) } }
			want, straight = x, x
			for i in 0..<n { ref_hadamard_loop(&want[i]); ref_hadamard(&straight[i]) }
			rc := nvol.nvol_fwht16_f32(bytes(&got), bytes(&x), uint(n))
			check(rc == 0 && equal(got[:n], want[:n]) && equal(got[:n], straight[:n]), what, "apart", n, round)
			rc = nvol.nvol_fwht16_f32(bytes(&x), bytes(&x), uint(n))
			check(rc == 0 && equal(x[:n], want[:n]), what, "in place", n, round)
		} }
	}
	all("fwht16_f32 != mirai's")
	when ODIN_ARCH == .amd64 {
		flush_subnormals(true)
		all("fwht16_f32 != mirai's, with FTZ and DAZ")
		flush_subnormals(false)
	}
}

// ---- the cosine and sine in turns (nvol/kernels/turns.py) against mirai's scalar form (std/math/deterministic.odin,
// sincos_turns_det, verbatim), bit for bit

sincos_turns_det :: #force_inline proc "contextless" (t: f64) -> (sin, cos: f32) {
	Two :: #simd[2]f64
	WHOLE :: 4503599627370496.0
	k := 4 * t + WHOLE
	r := (t - (k - WHOLE) * 0.25) * (2 * math.PI)
	r2 := Two(r * r)
	p := Two{1.0 / 6227020800, 1.0 / 479001600}
	p = p * r2 + Two{-1.0 / 39916800, -1.0 / 3628800}
	p = p * r2 + Two{1.0 / 362880, 1.0 / 40320}
	p = p * r2 + Two{-1.0 / 5040, -1.0 / 720}
	p = p * r2 + Two{1.0 / 120, 1.0 / 24}
	p = p * r2 + Two{-1.0 / 6, -1.0 / 2}
	p = (p * r2 + 1) * Two{r, 1}
	q := transmute(u64)k
	a, b := transmute(u64)intrinsics.simd_extract(p, 0), transmute(u64)intrinsics.simd_extract(p, 1)
	swap := (a ~ b) & -(q & 1)
	return f32(transmute(f64)(a ~ swap ~ ((q & 2) << 62))), f32(transmute(f64)(b ~ swap ~ (((q + 1) & 2) << 62)))
}

turns_tests :: proc() {
	N :: 4096
	rng := Rng{0x0DDC_0FFE_E15B_AD00}
	t := make([]f64, N, context.temp_allocator)
	out := make([][2]f32, N, context.temp_allocator)
	for &x, i in t { x = i < 1024 ? f64(i) / 1024 : f64(next(&rng) >> 11) / 9007199254740992 }     // the eighths of a turn first
	same := nvol.nvol_cossin_turns(([^]u8)(raw_data(out)), ([^]u8)(raw_data(t)), N) == 0
	for x, i in t {
		s, c := sincos_turns_det(x)
		same &= transmute(u32)c == transmute(u32)out[i][0] && transmute(u32)s == transmute(u32)out[i][1]
	}
	check(same, "cossin_turns != mirai's sincos_turns_det", N, 0)
	free_all(context.temp_allocator)
}

// ---- the rows of the 7-point operator (nvol/kernels/gs7.py) against mirai's vof_relax, vof_residual_at
// and vof_operate (plugins/physics/runtime/sim/fluid_vof_multigrid.odin, verbatim but for their list of
// cells), on a whole grid laid out both ways, bit for bit

gs7_tests :: proc() {
	N, M :: 32, 5                         // N cells along x and z, M up
	H :: (N / 2 + 7) &~ 7
	HM :: H * M
	SIZE :: HM * N + 2 * (HM + 1)
	SIDES := [6][3]int{{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}}
	stride := [6]int{1, -1, N, -N, N * M, -N * M}
	rng := Rng{0x0DDC_0FFE_E15B_AD00}
	cells :: proc($T: typeid) -> []T { return make([]T, N * M * N, context.temp_allocator) }
	q, r, e := cells(f32), cells(f32), cells(f32)
	w := cells([6]f32)
	split :: proc() -> [2][]f32 { return {make([]f32, SIZE, context.temp_allocator), make([]f32, SIZE, context.temp_allocator)} }
	sq, sr, se, st, out := split(), split(), split(), split(), split()
	sw := [2][]f32{make([]f32, 6 * SIZE, context.temp_allocator), make([]f32, 6 * SIZE, context.temp_allocator)}
	place :: proc(c: int) -> (colour, at: int) {
		i, j, k := c % N, (c / N) % M, c / (N * M)
		return (i + j + k) % 2, HM + 1 + (k * M + j) * H + i / 2
	}
	for c in 0..<len(q) {
		at := [3]int{c % N, (c / N) % M, c / (N * M)}
		q[c], r[c], e[c] = fft_value(&rng), fft_value(&rng), next(&rng) % 4 == 0 ? 2.5 : 0
		total := e[c]
		for d, side in SIDES {
			n := at + d
			if n.x < 0 || n.y < 0 || n.z < 0 || n.x >= N || n.y >= M || n.z >= N || next(&rng) % 4 == 0 { continue }
			w[c][side] = f32(1 + next(&rng) % 4)
			total += w[c][side]
		}
		colour, a := place(c)
		sq[colour][a], sr[colour][a], se[colour][a], st[colour][a] = q[c], r[c], e[c], total
		for side in 0..<6 { sw[colour][side * SIZE + a] = w[c][side] }
	}
	p :: proc(a: []f32, at: int) -> [^]u8 { return ([^]u8)(raw_data(a[at:])) }
	residual, applied := cells(f32), cells(f32)
	for c in 0..<len(q) {
		x, sum := r[c] - e[c] * q[c], e[c] * q[c]
		for side in 0..<6 {
			weight := w[c][side]
			if weight == 0 { continue }
			x -= weight * (q[c] - q[c + stride[side]])
			sum += weight * (q[c] - q[c + stride[side]])
		}
		residual[c], applied[c] = x, sum
	}
	for colour in 0..<2 {
		for c in 0..<len(q) {
			if own, _ := place(c); own != colour { continue }
			total, sum := e[c], r[c]
			for side in 0..<6 {
				weight := w[c][side]
				if weight == 0 { continue }
				total += weight
				sum += weight * q[c + stride[side]]
			}
			if total > 0 { q[c] = sum / total }
		}
	}
	same := [3]bool{true, true, true}
	for op in 0..<3 {
		for colour in 0..<2 {
			for k in 0..<N { for j in 0..<M {
				a, s := HM + 1 + (k * M + j) * H, uint((colour + j + k) % 2)
				rc: uint
				switch op {
				case 0: rc = nvol.nvol_gs7_residual_row_f32(p(out[colour], a), p(sq[colour], a), p(sq[1 - colour], a), p(sr[colour], a), p(se[colour], a), p(sw[colour], a), SIZE, H, HM, s, H)
				case 1: rc = nvol.nvol_gs7_apply_row_f32(p(out[colour], a), p(sq[colour], a), p(sq[1 - colour], a), p(se[colour], a), p(sw[colour], a), SIZE, H, HM, s, H)
				case 2: rc = nvol.nvol_gs7_relax_row_f32(p(sq[colour], a), p(sq[1 - colour], a), p(sr[colour], a), p(st[colour], a), p(sw[colour], a), SIZE, H, HM, s, H)
				}
				same[op] &= rc == 0
			} }
		}
		want := op == 0 ? residual : op == 1 ? applied : q
		for c in 0..<len(q) {
			colour, a := place(c)
			got := op == 2 ? sq[colour][a] : out[colour][a]
			same[op] &= transmute(u32)got == transmute(u32)want[c]
		}
	}
	check(same[0], "gs7_residual_row_f32 != mirai's vof_residual_at", N, M)
	check(same[1], "gs7_apply_row_f32 != mirai's vof_operate", N, M)
	check(same[2], "gs7_relax_row_f32 != mirai's vof_relax", N, M)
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

// ---- simdjson's kernels, on tests/test_signatures.py's inputs: signatures from the oracles
SIGN_JSON :: u64(0x602f6021b1455c0b)
SIGN_UTF8 :: u64(0x8789600618c6f66a)
SIGN_NUMBERS :: u64(0x3357e2ebb0ab00c2)
SIGN_STRINGS :: u64(0xc67e7d735ab0b7cf)
SIGN_START :: u64(0xCBF29CE484222325)
JSON_ALPHABET :: "{}[]:,\"\\ \t\n\rabc019.-xyz\"\\\\\"true!"
#assert(len(JSON_ALPHABET) == 32)

pick :: proc(r: ^Rng, n: u64) -> int { return int((next(r) >> 16) % n) }

fnv :: proc(h: u64, data: []u8) -> u64 {
	h := h
	for b in data { h = (h ~ u64(b)) * 0x100000001B3 }
	return h
}

fnv_int :: proc(h: u64, v: u64, size: int) -> u64 {
	b := transmute([8]u8)v
	return fnv(h, b[:size])
}

json_bytes :: proc(r: ^Rng, out: []u8) {
	alphabet := JSON_ALPHABET
	for &x in out { x = alphabet[pick(r, 32)] }
}

json_tests :: proc() {
	rng, h := Rng{0x9E3779B97F4A7C15}, SIGN_START
	data: [512]u8
	for _ in 0 ..< 8 {
		json_bytes(&rng, data[:])
		state: [nvol.JSON_STATE_BYTES / 8]u64
		out: [320]u32
		at := 0
		for blocks in ([]int{3, 5}) {
			n := nvol.nvol_json_index_raw(([^]u8)(&state[0]), ([^]u8)(&data[64 * at]), uint(blocks), uint(64 * at), ([^]u8)(&out[0]))
			h = fnv(fnv_int(h, u64(n), 8), ([^]u8)(&out[0])[:4 * int(n)])
			at += blocks
		}
		h = fnv_int(h, 1 if state[3] != 0 else 0, 1)
	}
	check(h == SIGN_JSON, "json index: another signature than the oracle's")
}

utf8_tests :: proc() {
	good := [4]string{"a", "\xc3\xa9", "\xe2\x82\xac", "\xf0\x9f\x98\x80"}
	bad := [5]string{"\xc3", "\x80", "\xc0\xaf", "\xed\xa0\x80", "\xf4\x90\x80\x80"}
	rng, h := Rng{0x9E3779B97F4A7C15}, SIGN_START
	for _ in 0 ..< 128 {
		text: [400]u8
		n := 0
		units := pick(&rng, 90)          // (a range's end is evaluated again on each iteration)
		for _ in 0 ..< units {
			r := pick(&rng, 64)
			unit := bad[pick(&rng, 5)] if r == 0 else good[r % 4]
			n += copy(text[n:], unit)
		}
		h = fnv_int(h, u64(nvol.nvol_utf8_valid(([^]u8)(&text[0]), uint(n))), 1)
	}
	check(h == SIGN_UTF8, "utf8_valid: another signature than the oracle's")
}

numbers_tests :: proc() {
	rng, h := Rng{0x9E3779B97F4A7C15}, SIGN_START
	for _ in 0 ..< 256 {
		digits: [8]u8
		for &x in digits { x = '0' + u8(pick(&rng, 10)) }
		r := pick(&rng, 32)
		if r < 8 { digits[r] = '/' if pick(&rng, 2) == 0 else ':' }
		ok := nvol.nvol_is_eight_digits(([^]u8)(&digits[0]))
		h = fnv_int(h, u64(ok), 1)
		if ok == 1 { h = fnv_int(h, u64(nvol.nvol_parse_eight_digits(([^]u8)(&digits[0]))), 4) }
	}
	check(h == SIGN_NUMBERS, "eight digits: another signature than the oracle's")
}

strings_tests :: proc() {
	rng, h := Rng{0x9E3779B97F4A7C15}, SIGN_START
	for _ in 0 ..< 64 {
		data, out: [32]u8
		json_bytes(&rng, data[:])
		mask := nvol.nvol_json_copy_and_find(([^]u8)(&data[0]), ([^]u8)(&out[0]))
		h = fnv(fnv_int(h, mask, 8), out[:])
	}
	check(h == SIGN_STRINGS, "copy_and_find: another signature than the oracle's")
}
