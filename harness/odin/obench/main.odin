// O5, O6, O7 and O8 of phase O (docs/PENDING.md): what each could gain, with prototypes; and of O5 and O7, the kernels.
// Each is checked against its scalar before it is timed. Needs AVX2. Run:
//   odin run harness/odin/obench -collection:nvol=generated -o:speed
// Times are the best of 9 rounds. The scalar code is mirai's (std/math/fft.odin, std/simd/simd.odin).
package obench

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:time"
import nvol "nvol:odin"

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

F8 :: #simd[8]f32
D4 :: #simd[4]f64
rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }

best :: proc(data: rawptr, iters: int, f: proc(data: rawptr)) -> f64 {
	b := max(f64)
	for _ in 0..<9 {
		t := time.tick_now()
		for _ in 0..<iters { f(data) }
		b = min(b, time.duration_seconds(time.tick_since(t)) * 1e9 / f64(iters))
	}
	return b
}

// ---- O5: sequences of 2 m f32 (interleaved) to rows of `count`, element by element, and back

Fft :: struct { m, count: int, reverse: []u32, twiddle, seqs, batch, copy: []f32 }

naive_in :: proc(c: ^Fft) { #no_bounds_check { for t in 0..<c.count { for e in 0..<2 * c.m { c.batch[e * c.count + t] = c.seqs[2 * c.m * t + e] } } } }
naive_out :: proc(c: ^Fft) { #no_bounds_check { for t in 0..<c.count { for e in 0..<2 * c.m { c.seqs[2 * c.m * t + e] = c.batch[e * c.count + t] } } } }

// out[y][x] = in[x][y], 8 x 8 at a time; w a multiple of 8, h too
@(enable_target_feature = "avx2")
transpose8 :: proc "contextless" (out, src: [^]f32, w, h: int) #no_bounds_check {
	sh :: intrinsics.simd_shuffle
	for y0 := 0; y0 < h; y0 += 8 { for x0 := 0; x0 < w; x0 += 8 {
		r: [8]F8 = ---
		for &v, i in r { v = intrinsics.unaligned_load((^F8)(src[(y0 + i) * w + x0:])) }
		t0, t1 := sh(r[0], r[1], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[0], r[1], 2, 10, 3, 11, 6, 14, 7, 15)
		t2, t3 := sh(r[2], r[3], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[2], r[3], 2, 10, 3, 11, 6, 14, 7, 15)
		t4, t5 := sh(r[4], r[5], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[4], r[5], 2, 10, 3, 11, 6, 14, 7, 15)
		t6, t7 := sh(r[6], r[7], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[6], r[7], 2, 10, 3, 11, 6, 14, 7, 15)
		u0, u1 := sh(t0, t2, 0, 1, 8, 9, 4, 5, 12, 13), sh(t0, t2, 2, 3, 10, 11, 6, 7, 14, 15)
		u2, u3 := sh(t1, t3, 0, 1, 8, 9, 4, 5, 12, 13), sh(t1, t3, 2, 3, 10, 11, 6, 7, 14, 15)
		u4, u5 := sh(t4, t6, 0, 1, 8, 9, 4, 5, 12, 13), sh(t4, t6, 2, 3, 10, 11, 6, 7, 14, 15)
		u6, u7 := sh(t5, t7, 0, 1, 8, 9, 4, 5, 12, 13), sh(t5, t7, 2, 3, 10, 11, 6, 7, 14, 15)
		lo := [4][2]F8{{u0, u4}, {u1, u5}, {u2, u6}, {u3, u7}}
		for p, i in lo {
			intrinsics.unaligned_store((^F8)(out[(x0 + i) * h + y0:]), sh(p[0], p[1], 0, 1, 2, 3, 8, 9, 10, 11))
			intrinsics.unaligned_store((^F8)(out[(x0 + i + 4) * h + y0:]), sh(p[0], p[1], 4, 5, 6, 7, 12, 13, 14, 15))
		}
	} }
}
simd_in :: proc(c: ^Fft) { transpose8(raw_data(c.batch), raw_data(c.seqs), 2 * c.m, c.count) }
simd_out :: proc(c: ^Fft) { transpose8(raw_data(c.seqs), raw_data(c.batch), c.count, 2 * c.m) }
kernel_in :: proc(c: ^Fft) { nvol.nvol_transpose_f32(([^]u8)(raw_data(c.batch)), ([^]u8)(raw_data(c.seqs)), uint(2 * c.m), uint(c.count)) }
kernel_out :: proc(c: ^Fft) { nvol.nvol_transpose_f32(([^]u8)(raw_data(c.seqs)), ([^]u8)(raw_data(c.batch)), uint(c.count), uint(2 * c.m)) }
transform :: proc(c: ^Fft) { nvol.nvol_fft_complex_batch(([^]u8)(raw_data(c.batch)), uint(c.m), uint(c.count), ([^]u8)(raw_data(c.reverse)), ([^]u8)(raw_data(c.twiddle)), 0) }

fft_make :: proc(m, count: int) -> (c: Fft) {
	c.m, c.count = m, count
	c.reverse, c.twiddle = make([]u32, m), make([]f32, max(m, 2))
	bits := uint(0); for 1 << bits < m { bits += 1 }
	for i in 0..<m { r := u32(0); for b in 0..<bits { r |= u32((i >> b) & 1) << (bits - 1 - b) }; c.reverse[i] = r }
	for k in 0..<m / 2 { a := -2 * math.PI * f64(k) / f64(m); c.twiddle[2 * k], c.twiddle[2 * k + 1] = f32(math.cos(a)), f32(math.sin(a)) }
	c.seqs, c.batch, c.copy = make([]f32, 2 * m * count), make([]f32, 2 * m * count), make([]f32, 2 * m * count)
	for &v in c.copy { v = rnd() }
	copy(c.seqs, c.copy)
	return
}

o5 :: proc() {
	fmt.println("O5: ns per transform, forward, AVX2; the data put back each time")
	fmt.println("    m  count   scalar  transform  +naive gather  +8x8 transposition  +nvol_transpose_f32   gains over the scalar: naive, 8x8, kernel")
	for mc in ([][2]int{{64, 128}, {128, 128}, {256, 128}, {512, 64}, {1024, 32}}) {
		c := fft_make(mc[0], mc[1])
		naive_in(&c); want := make([]f32, len(c.batch)); copy(want, c.batch); simd_in(&c)
		for v, i in c.batch { assert(v == want[i]) }
		simd_out(&c); for v, i in c.seqs { assert(v == c.copy[i]) }
		kernel_in(&c); for v, i in c.batch { assert(v == want[i]) }
		kernel_out(&c); for v, i in c.seqs { assert(v == c.copy[i]) }
		iters := max(1, 3_000_000 / (mc[0] * mc[1]) )
		s := best(&c, iters, proc(d: rawptr) { c := (^Fft)(d); copy(c.seqs, c.copy); for t in 0..<c.count { ref_fft_complex(c.m, c.reverse, c.twiddle, c.seqs[2 * c.m * t:][:2 * c.m], -1) } })
		b := best(&c, iters, proc(d: rawptr) { c := (^Fft)(d); copy(c.batch, c.copy); transform(c) })
		n := best(&c, iters, proc(d: rawptr) { c := (^Fft)(d); copy(c.seqs, c.copy); naive_in(c); transform(c); naive_out(c) })
		x := best(&c, iters, proc(d: rawptr) { c := (^Fft)(d); copy(c.seqs, c.copy); simd_in(c); transform(c); simd_out(c) })
		o := best(&c, iters, proc(d: rawptr) { c := (^Fft)(d); copy(c.seqs, c.copy); kernel_in(c); transform(c); kernel_out(c) })
		k := f64(c.count)
		fmt.printfln("%5d  %5d  %7.0f  %9.0f  %13.0f  %18.0f  %19.0f   %21.2f, %.2f, %.2f", c.m, c.count, s / k, b / k, n / k, x / k, o / k, s / n, s / x, s / o)
	}
}

// ---- O6: the real FFT of mirai's audio (std/math, fft_forward): n = 512, through a complex one of 256

Real :: struct { c: Fft, post, spectrum: []f32 }
real_post :: proc "contextless" (r: ^Real, z: [^]f32) #no_bounds_check {
	m := r.c.m; s, p := raw_data(r.spectrum), raw_data(r.post)
	s[0], s[1] = z[0] + z[1], 0; s[2 * m], s[2 * m + 1] = z[0] - z[1], 0
	for k in 1..<m {
		ar, ai := z[2 * k], z[2 * k + 1]; br, bi := z[2 * (m - k)], -z[2 * (m - k) + 1]
		er, ei := (ar + br) * 0.5, (ai + bi) * 0.5
		or_, oi := (ai - bi) * 0.5, -(ar - br) * 0.5
		pr, pi := p[2 * k], p[2 * k + 1]
		s[2 * k] = er + pr * or_ - pi * oi; s[2 * k + 1] = ei + pr * oi + pi * or_
	}
}
o6 :: proc() {
	r: Real; r.c = fft_make(256, 8); m := r.c.m
	r.post, r.spectrum = make([]f32, 2 * m), make([]f32, 2 * m + 2)
	for k in 0..<m { a := -2 * math.PI * f64(k) / f64(2 * m); r.post[2 * k], r.post[2 * k + 1] = f32(math.cos(a)), f32(math.sin(a)) }
	s := best(&r, 2000, proc(d: rawptr) { r := (^Real)(d); c := &r.c; copy(c.seqs, c.copy); for t in 0..<8 { z := c.seqs[2 * c.m * t:][:2 * c.m]; ref_fft_complex(c.m, c.reverse, c.twiddle, z, -1); real_post(r, raw_data(z)) } }) / 8
	f := best(&r, 2000, proc(d: rawptr) { r := (^Real)(d); c := &r.c; copy(c.seqs, c.copy); for t in 0..<8 { z := c.seqs[2 * c.m * t:][:2 * c.m]; ref_fft_complex(c.m, c.reverse, c.twiddle, z, -1) } }) / 8
	b := best(&r, 2000, proc(d: rawptr) { r := (^Real)(d); c := &r.c; copy(c.seqs, c.copy); simd_in(c); transform(c); simd_out(c); for t in 0..<8 { real_post(r, raw_data(c.seqs[2 * c.m * t:])) } }) / 8
	e := best(&r, 2000, proc(d: rawptr) { r := (^Real)(d); c := &r.c; copy(c.seqs, c.copy); kernel_in(c); transform(c); kernel_out(c); for t in 0..<8 { real_post(r, raw_data(c.seqs[2 * c.m * t:])) } }) / 8
	fmt.printfln("O6: real FFT of 512: scalar %.0f ns (its complex half %.0f, the split %.0f); eight at once through O2 and O5, the split scalar: %.0f ns (%.2fx); with nvol_transpose_f32: %.0f ns (%.2fx)", s, f, s - f, b, s / b, e, s / e)
}

// ---- O7: cos and sin of 2 pi t, t in [0, 1)

Turns :: struct { t: []f64, out: [][2]f32 }
sines :: proc(d: rawptr) { s := (^Turns)(d); #no_bounds_check { for t, i in s.t { a := 2 * math.PI * t; s.out[i] = {f32(math.cos(a)), f32(math.sin(a))} } } }
// t is reduced exactly, r = t - round(4 t) / 4 in [-1/8, 1/8]; then the Taylor polynomials of sin and cos of 2 pi r to
// r^17 and r^16 (the first term left out is under 1e-19 and 2.1e-18), and a swap and two signs by the quadrant. The
// kernel it led to (nvol/kernels/turns.py) stops at r^13 and r^12, 2.1e-14 and 4e-13, which an f32 result cannot tell.
turn_poly :: #force_inline proc "contextless" (x: $V) -> (s, c: V) {
	z := x * x
	s = x * (1 + z * (-1.0/6 + z * (1.0/120 + z * (-1.0/5040 + z * (1.0/362880 + z * (-1.0/39916800 + z * (1.0/6227020800 + z * (-1.0/1307674368000 + z * (1.0/355687428096000)))))))))
	c = 1 + z * (-0.5 + z * (1.0/24 + z * (-1.0/720 + z * (1.0/40320 + z * (-1.0/3628800 + z * (1.0/479001600 + z * (-1.0/87178291200 + z * (1.0/20922789888000))))))))
	return
}
turns_scalar :: proc "contextless" (s: ^Turns) #no_bounds_check {
	for t, i in s.t {
		q := math.floor(4 * t + 0.5)
		sn, cs := turn_poly((t - q * 0.25) * (2 * math.PI))
		k := int(q) & 3
		if k & 1 != 0 { sn, cs = cs, sn }
		if k == 1 || k == 2 { cs = -cs }
		if k >= 2 { sn = -sn }
		s.out[i] = {f32(cs), f32(sn)}
	}
}
@(enable_target_feature = "avx2")
turns4 :: proc "contextless" (s: ^Turns) #no_bounds_check {
	I4 :: #simd[4]u64
	for i := 0; i + 4 <= len(s.t); i += 4 {
		t := intrinsics.unaligned_load((^D4)(&s.t[i]))
		q := intrinsics.simd_floor(t * 4 + 0.5)
		sn, cs := turn_poly((t - q * 0.25) * (2 * math.PI))
		k := transmute(I4)(q + 4503599627370496.0)             // the integer in the low bits
		odd := intrinsics.simd_lanes_ne(k & 1, I4(0))
		a, b := intrinsics.simd_select(odd, cs, sn), intrinsics.simd_select(odd, sn, cs)
		a = transmute(D4)(transmute(I4)a ~ intrinsics.simd_shl(k & 2, I4(62)))
		b = transmute(D4)(transmute(I4)b ~ intrinsics.simd_shl((k + 1) & 2, I4(62)))
		fc, fs := (#simd[4]f32)(b), (#simd[4]f32)(a)
		intrinsics.unaligned_store((^F8)(&s.out[i]), intrinsics.simd_shuffle(fc, fs, 0, 4, 1, 5, 2, 6, 3, 7))
	}
}
o7 :: proc() {
	N :: 20164                                              // mirai's kept modes: 4 cascades of 71 x 71
	s := Turns{make([]f64, N), make([][2]f32, N)}
	for &t in s.t { t = f64(rnd()) * 0.5 + 0.5; if t >= 1 { t = 0 } }
	sines(&s); want := make([][2]f32, N); copy(want, s.out)
	turns_scalar(&s); one := make([][2]f32, N); copy(one, s.out)
	turns4(&s); differ, off := 0, 0
	for v, i in s.out { for x in 0..<2 { if transmute(u32)v[x] != transmute(u32)one[i][x] { differ += 1 }; if v[x] != want[i][x] { off += 1 } } }
	a := best(&s, 10, sines); b := best(&s, 20, proc(d: rawptr) { turns_scalar((^Turns)(d)) }); c := best(&s, 40, proc(d: rawptr) { turns4((^Turns)(d)) })
	kernel := best(&s, 40, proc(d: rawptr) { s := (^Turns)(d); nvol.nvol_cossin_turns(([^]u8)(raw_data(s.out)), ([^]u8)(raw_data(s.t)), uint(len(s.t))) })
	apart := 0
	for v, i in s.out { for x in 0..<2 { if v[x] != want[i][x] { apart += 1 } } }
	fmt.printfln("O7: cos and sin of %d phases: core:math %.0f us (%.1f ns each pair); polynomial in turns %.0f us; the same x4 %.0f us (%.2fx core:math)", N, a / 1000, a / N, b / 1000, c / 1000, a / c)
	fmt.printfln("    x4 against its scalar: %d of %d differ; against core:math after rounding to f32: %d of %d", differ, 2 * N, off, 2 * N)
	fmt.printfln("    the kernel, nvol_cossin_turns: %.0f us (%.1f ns each pair, %.2fx core:math); against core:math: %d of %d", kernel / 1000, kernel / N, a / kernel, apart, 2 * N)
}

// ---- O8: f32 to Q15 and back, a row of `n` sequences each with its scale

Q :: struct { x: []f32, q: []i16, scale: []f32, n: int }
to_q :: proc(d: rawptr) { c := (^Q)(d); #no_bounds_check { for e in 0..<len(c.x) / c.n { for t in 0..<c.n { c.q[e * c.n + t] = i16(math.round(c.x[e * c.n + t] * c.scale[t])) } } } }
from_q :: proc(d: rawptr) { c := (^Q)(d); #no_bounds_check { for e in 0..<len(c.x) / c.n { for t in 0..<c.n { c.x[e * c.n + t] = f32(c.q[e * c.n + t]) * c.scale[t] } } } }
@(enable_target_feature = "avx2")
to_q8 :: proc "contextless" (c: ^Q) #no_bounds_check {
	for e in 0..<len(c.x) / c.n { for t := 0; t < c.n; t += 8 {
		v := intrinsics.unaligned_load((^F8)(&c.x[e * c.n + t])) * intrinsics.unaligned_load((^F8)(&c.scale[t]))
		// halves away from zero, as math.round: truncate v + copysign(0.5 less one ulp, v)
		half := transmute(F8)((transmute(#simd[8]u32)v & 0x80000000) | (#simd[8]u32)(0x3effffff))
		intrinsics.unaligned_store((^#simd[8]i16)(&c.q[e * c.n + t]), (#simd[8]i16)((#simd[8]i32)(v + half)))
	} }
}
@(enable_target_feature = "avx2")
from_q8 :: proc "contextless" (c: ^Q) #no_bounds_check {
	for e in 0..<len(c.x) / c.n { for t := 0; t < c.n; t += 8 {
		v := (F8)((#simd[8]i32)(intrinsics.unaligned_load((^#simd[8]i16)(&c.q[e * c.n + t]))))
		intrinsics.unaligned_store((^F8)(&c.x[e * c.n + t]), v * intrinsics.unaligned_load((^F8)(&c.scale[t])))
	} }
}
o8 :: proc() {
	c := Q{make([]f32, 256 * 128), make([]i16, 256 * 128), make([]f32, 128), 128}
	for &v in c.x { v = rnd() }
	for &v in c.scale { v = 23170 }
	keep := make([]f32, len(c.x)); copy(keep, c.x)
	to_q(&c); want := make([]i16, len(c.q)); copy(want, c.q); to_q8(&c)
	bad := 0; for v, i in c.q { if v != want[i] { bad += 1 } }
	a := best(&c, 20, to_q); b := best(&c, 200, proc(d: rawptr) { to_q8((^Q)(d)) })
	for &v in c.scale { v = 1.0 / 23170 }
	f := best(&c, 200, from_q); g := best(&c, 200, proc(d: rawptr) { from_q8((^Q)(d)) })
	n := f64(len(c.x))
	fmt.printfln("O8: a value to Q15: scalar %.2f ns, x8 %.3f ns (%.1fx, %d differ); back: scalar %.3f ns, x8 %.3f ns (%.1fx)", a / n, b / n, a / b, bad, f / n, g / n, f / g)
}

main :: proc() { o5(); o6(); o7(); o8() }
