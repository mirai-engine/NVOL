// O8 of phase O (docs/PENDING.md): the conversions between f32 and Q15 (nvol/kernels/convert.py) against the scalar loops of
// mirai's fft_batch and conv13 (std/simd/simd.odin), copied here. mirai no longer runs either. Three groups of tables:
//   arrays     one scale: the greatest magnitude, to Q15, back, and from i32, by length. 169 values are the taps of the
//              correlation, 5776 the field of a 64 x 64 one with its padding, 4096 what comes out of it
//   batches    a scale a column, rows x columns: 256 x 128 is a batch of 128 transforms of 128
//   clients    the whole of fft_batch and of conv13: in f32, scalar and with NVOL's f32 kernel; and in Q15, with the
//              conversions in scalar code and with these
// "mirai's loop" goes through its structures, as the client did; "the same, by LLVM" over arrays in plain sight, which LLVM
// vectorizes where it can; "kept scalar" is that loop with a fence that forbids it. Each form is checked against the first's
// bits before it is timed. Run:
//   odin run harness/odin/convertbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. The tables give the
// median of the rounds and their range, and the gain over the first form, the median of the rounds'.
package convertbench

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

ROUNDS :: 5
MOST :: 1 << 16
W, H :: 64, 64
P :: W + 12

Case :: struct #align (4096) {                     // no two of a loop's arrays at one offset of a page
	x: [MOST]f32, _: [256]f32, back: [MOST]f32, _: [512]f32, q: [MOST]i16, _: [384]f32,
	wide: [MOST]i32, _: [256]f32, scales, tops, line: [1024]f32,
	reverse: [1024]u32, twiddle: [1024]f32, twiddle_q15: [1024]i16,
	taps: [169]f32, taps_q15: [169]i16, scale, top: f32,
	rows, count, n, m: int,
	batch: Fft_Batch, conv: Conv13,                // mirai's, over those arrays
}

// The fields of mirai's structures that its conversions go through, and in its form: the arrays by slices inside a structure
// that the procedure has by its address.
Fft_Batch :: struct { rows, count: int, planar, back, scale, tops: []f32, q15: []i16 }
Conv13 :: struct { src: []i16, out: []i32 }
bind :: proc(c: ^Case) {
	c.batch = {c.rows, c.count, c.x[:], c.back[:], c.scales[:], c.tops[:], c.q[:]}
	c.conv = {c.q[:], c.wide[:]}
}

// ---- mirai's fft_complex (std/math/fft.odin), verbatim but for the tables, which come as parameters

ref_fft_complex :: #force_no_inline proc "contextless" (m:int,reverse:[]u32,twiddle:[]f32,data:[]f32,sign:f32) #no_bounds_check {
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

// ---- mirai's conversions, verbatim but that a batch keeps its values and its result apart, and each its own procedure

ref_max :: #force_no_inline proc "contextless" (src:[]f32) -> (top:f32) #no_bounds_check {
    for x in src {top=max(top,abs(x))}
    return
}
ref_to :: #force_no_inline proc "contextless" (c:^Conv13,src:[]f32,s:f32) #no_bounds_check {
    for x,i in src {c.src[i]=i16(math.round(x*s))}
}
ref_from :: #force_no_inline proc "contextless" (c:^Conv13,out:[]f32,back:f32) #no_bounds_check {
    for x,i in c.src[:len(out)] {out[i]=f32(x)*back}
}
ref_wide :: #force_no_inline proc "contextless" (c:^Conv13,out:[]f32,back:f32) #no_bounds_check {
    for x,i in c.out[:len(out)] {out[i]=f32(x)*back}
}
ref_max_batch :: #force_no_inline proc "contextless" (b:^Fft_Batch) #no_bounds_check {
    n:=b.count
    for t in 0..<n {
        top:f32
        for e in 0..<b.rows {top=max(top,abs(b.planar[e*n+t]))}
        b.tops[t]=top
    }
}
ref_to_batch :: #force_no_inline proc "contextless" (b:^Fft_Batch) #no_bounds_check {
    n:=b.count
    for e in 0..<b.rows {
        for t in 0..<n {b.q15[e*n+t]=i16(math.round(b.planar[e*n+t]*b.scale[t]))}
    }
}
ref_from_batch :: #force_no_inline proc "contextless" (b:^Fft_Batch) #no_bounds_check {
    n:=b.count
    for e in 0..<b.rows {
        for t in 0..<n {b.back[e*n+t]=f32(b.q15[e*n+t])*b.scale[t]}
    }
}
max_mirai :: proc "contextless" (c: ^Case) { c.top = ref_max(c.x[:c.n]) }
to_mirai :: proc "contextless" (c: ^Case) { ref_to(&c.conv, c.x[:c.n], c.scale) }
from_mirai :: proc "contextless" (c: ^Case) { ref_from(&c.conv, c.back[:c.n], c.scale) }
wide_mirai :: proc "contextless" (c: ^Case) { ref_wide(&c.conv, c.back[:c.n], c.scale) }
max_batch_mirai :: proc "contextless" (c: ^Case) { ref_max_batch(&c.batch) }
to_batch_mirai :: proc "contextless" (c: ^Case) { ref_to_batch(&c.batch) }
from_batch_mirai :: proc "contextless" (c: ^Case) { ref_from_batch(&c.batch) }

// ---- the same loops over arrays that LLVM can see do not overlap, as fields of the case. With KEPT a fence, which costs no
// instruction, keeps LLVM from vectorizing the loop

max_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    top:f32
    for x in c.x[:c.n] {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};top=max(top,abs(x))}
    c.top=top
}
to_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    s:=c.scale
    for x,i in c.x[:c.n] {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};c.q[i]=i16(math.round(x*s))}
}
from_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    s:=c.scale
    for x,i in c.q[:c.n] {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};c.back[i]=f32(x)*s}
}
wide_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    s:=c.scale
    for x,i in c.wide[:c.n] {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};c.back[i]=f32(x)*s}
}
max_batch_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    n:=c.count
    for t in 0..<n {
        top:f32
        for e in 0..<c.rows {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};top=max(top,abs(c.x[e*n+t]))}
        c.tops[t]=top
    }
}
to_batch_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    n:=c.count
    for e in 0..<c.rows {
        for t in 0..<n {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};c.q[e*n+t]=i16(math.round(c.x[e*n+t]*c.scales[t]))}
    }
}
from_batch_loop :: #force_inline proc "contextless" (c: ^Case, $KEPT: bool) #no_bounds_check {
    n:=c.count
    for e in 0..<c.rows {
        for t in 0..<n {when KEPT {intrinsics.atomic_signal_fence(.Seq_Cst)};c.back[e*n+t]=f32(c.q[e*n+t])*c.scales[t]}
    }
}

max_scalar :: #force_no_inline proc "contextless" (c: ^Case) { max_loop(c, false) }
max_kept :: #force_no_inline proc "contextless" (c: ^Case) { max_loop(c, true) }
to_scalar :: #force_no_inline proc "contextless" (c: ^Case) { to_loop(c, false) }
to_kept :: #force_no_inline proc "contextless" (c: ^Case) { to_loop(c, true) }
from_scalar :: #force_no_inline proc "contextless" (c: ^Case) { from_loop(c, false) }
from_kept :: #force_no_inline proc "contextless" (c: ^Case) { from_loop(c, true) }
wide_scalar :: #force_no_inline proc "contextless" (c: ^Case) { wide_loop(c, false) }
wide_kept :: #force_no_inline proc "contextless" (c: ^Case) { wide_loop(c, true) }
max_batch_scalar :: #force_no_inline proc "contextless" (c: ^Case) { max_batch_loop(c, false) }
max_batch_kept :: #force_no_inline proc "contextless" (c: ^Case) { max_batch_loop(c, true) }
to_batch_scalar :: #force_no_inline proc "contextless" (c: ^Case) { to_batch_loop(c, false) }
to_batch_kept :: #force_no_inline proc "contextless" (c: ^Case) { to_batch_loop(c, true) }
from_batch_scalar :: #force_no_inline proc "contextless" (c: ^Case) { from_batch_loop(c, false) }
from_batch_kept :: #force_no_inline proc "contextless" (c: ^Case) { from_batch_loop(c, true) }

// ---- the kernels

bytes :: #force_inline proc "contextless" (p: rawptr) -> [^]u8 { return ([^]u8)(p) }
max_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_max_abs_f32(bytes(&c.top), bytes(&c.x), uint(c.n)) }
to_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_f32_to_q15(bytes(&c.q), bytes(&c.x), transmute(u32)c.scale, uint(c.n)) }
from_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_q15_to_f32(bytes(&c.back), bytes(&c.q), transmute(u32)c.scale, uint(c.n)) }
wide_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_i32_to_f32(bytes(&c.back), bytes(&c.wide), transmute(u32)c.scale, uint(c.n)) }
max_batch_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_max_abs_f32_batch(bytes(&c.tops), bytes(&c.x), uint(c.rows), uint(c.count)) }
to_batch_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_f32_to_q15_batch(bytes(&c.q), bytes(&c.x), bytes(&c.scales), uint(c.rows), uint(c.count)) }
from_batch_kernel :: proc "contextless" (c: ^Case) { nvol.nvol_q15_to_f32_batch(bytes(&c.back), bytes(&c.q), bytes(&c.scales), uint(c.rows), uint(c.count)) }

// ---- the clients. The FFT writes its result apart, in `back`, so that every call starts from the same values

fft_scalar :: proc "contextless" (c: ^Case) #no_bounds_check {
	m, n := c.m, c.count
	for t in 0..<n {
		for e in 0..<m { c.line[2 * e], c.line[2 * e + 1] = c.x[2 * e * n + t], c.x[(2 * e + 1) * n + t] }
		ref_fft_complex(m, c.reverse[:], c.twiddle[:], c.line[:], -1)
		for e in 0..<m { c.back[2 * e * n + t], c.back[(2 * e + 1) * n + t] = c.line[2 * e], c.line[2 * e + 1] }
	}
}
fft_float :: proc "contextless" (c: ^Case) {
	copy(c.back[:c.n], c.x[:c.n])
	nvol.nvol_fft_complex_batch(bytes(&c.back), uint(c.m), uint(c.count), bytes(&c.reverse), bytes(&c.twiddle), 0)
}
fft_integer :: #force_inline proc "contextless" (c: ^Case, greatest, to, from: proc "contextless" (c: ^Case)) {
	greatest(c)
	for t in 0..<c.count { c.scales[t] = c.tops[t] > 0 ? 23170 / c.tops[t] : 0 }
	to(c)
	nvol.nvol_fft_complex_batch_q15(bytes(&c.q), uint(c.m), uint(c.count), bytes(&c.reverse), bytes(&c.twiddle_q15), 0)
	for t in 0..<c.count { c.scales[t] = c.scales[t] > 0 ? f32(c.m) / c.scales[t] : 0 }
	from(c)
}
fft_q15_scalar :: proc "contextless" (c: ^Case) { fft_integer(c, max_batch_mirai, to_batch_mirai, from_batch_mirai) }
fft_q15_kernels :: proc "contextless" (c: ^Case) { fft_integer(c, max_batch_kernel, to_batch_kernel, from_batch_kernel) }

conv_scalar :: proc "contextless" (c: ^Case) #no_bounds_check {
	for y in 0..<H {
		for x in 0..<W {
			sum: f32
			for dy in 0..<13 {
				row := c.x[(y + dy) * P + x:][:13]
				for dx in 0..<13 { sum += c.taps[dy * 13 + dx] * row[dx] }
			}
			c.back[y * W + x] = sum
		}
	}
}
conv_float :: proc "contextless" (c: ^Case) { nvol.nvol_conv13_f32(bytes(&c.back), bytes(&c.x), bytes(&c.taps), W, H) }
conv_integer :: #force_inline proc "contextless" (c: ^Case, kernels: bool) #no_bounds_check {
	top, most, total: f32
	if kernels {
		nvol.nvol_max_abs_f32(bytes(&top), bytes(&c.x), P * (H + 12))
		nvol.nvol_max_abs_f32(bytes(&most), bytes(&c.taps), 169)
		for t in c.taps { total += abs(t) }
	} else {
		top = ref_max(c.x[:P * (H + 12)])
		for t in c.taps { most = max(most, abs(t)); total += abs(t) }
	}
	s := 32767 / top
	t := min(32767 / most, 65450 / total)
	if kernels {
		nvol.nvol_f32_to_q15(bytes(&c.q), bytes(&c.x), transmute(u32)s, P * (H + 12))
		nvol.nvol_f32_to_q15(bytes(&c.taps_q15), bytes(&c.taps), transmute(u32)t, 169)
	} else {
		ref_to(&c.conv, c.x[:P * (H + 12)], s)
		for x, i in c.taps { c.taps_q15[i] = i16(math.round(x * t)) }
	}
	nvol.nvol_conv13_q15(bytes(&c.wide), bytes(&c.q), bytes(&c.taps_q15), W, H)
	back := 1 / (s * t)
	if kernels { nvol.nvol_i32_to_f32(bytes(&c.back), bytes(&c.wide), transmute(u32)back, W * H) } else { ref_wide(&c.conv, c.back[:W * H], back) }
}
conv_q15_scalar :: #force_no_inline proc "contextless" (c: ^Case) { conv_integer(c, false) }
conv_q15_kernels :: #force_no_inline proc "contextless" (c: ^Case) { conv_integer(c, true) }

Form :: struct { name: string, path: int, run: proc "contextless" (c: ^Case) }
Kind :: enum { Max, To, From, Wide, Max_Batch, To_Batch, From_Batch }
NAMES := [Kind]string{.Max = "the greatest magnitude", .To = "f32 to Q15", .From = "Q15 to f32", .Wide = "i32 to f32",
	.Max_Batch = "the greatest magnitude of each column", .To_Batch = "f32 to Q15, a scale a column", .From_Batch = "Q15 to f32, a scale a column"}
FORMS := [Kind][5]Form{
	.Max = {{"mirai's loop", -1, max_mirai}, {"the same, by LLVM", -1, max_scalar}, {"kept scalar", -1, max_kept}, {"AVX2", 1, max_kernel}, {"SSE2", 0, max_kernel}},
	.To = {{"mirai's loop", -1, to_mirai}, {"the same, by LLVM", -1, to_scalar}, {"kept scalar", -1, to_kept}, {"AVX2", 1, to_kernel}, {"SSE2", 0, to_kernel}},
	.From = {{"mirai's loop", -1, from_mirai}, {"the same, by LLVM", -1, from_scalar}, {"kept scalar", -1, from_kept}, {"AVX2", 1, from_kernel}, {"SSE2", 0, from_kernel}},
	.Wide = {{"mirai's loop", -1, wide_mirai}, {"the same, by LLVM", -1, wide_scalar}, {"kept scalar", -1, wide_kept}, {"AVX2", 1, wide_kernel}, {"SSE2", 0, wide_kernel}},
	.Max_Batch = {{"mirai's loop", -1, max_batch_mirai}, {"the same, by LLVM", -1, max_batch_scalar}, {"kept scalar", -1, max_batch_kept}, {"AVX2", 1, max_batch_kernel}, {"SSE2", 0, max_batch_kernel}},
	.To_Batch = {{"mirai's loop", -1, to_batch_mirai}, {"the same, by LLVM", -1, to_batch_scalar}, {"kept scalar", -1, to_batch_kept}, {"AVX2", 1, to_batch_kernel}, {"SSE2", 0, to_batch_kernel}},
	.From_Batch = {{"mirai's loop", -1, from_batch_mirai}, {"the same, by LLVM", -1, from_batch_scalar}, {"kept scalar", -1, from_batch_kept}, {"AVX2", 1, from_batch_kernel}, {"SSE2", 0, from_batch_kernel}},
}
FFT := [?]Form{{"f32, scalar", -1, fft_scalar}, {"f32 kernel, AVX2", 1, fft_float}, {"Q15, scalar conversions, AVX2", 1, fft_q15_scalar}, {"Q15, the kernels, AVX2", 1, fft_q15_kernels},
	{"f32 kernel, SSE2", 0, fft_float}, {"Q15, scalar conversions, SSE2", 0, fft_q15_scalar}, {"Q15, the kernels, SSE2", 0, fft_q15_kernels}}
CONV := [?]Form{{"f32, scalar", -1, conv_scalar}, {"f32 kernel, AVX2", 1, conv_float}, {"Q15, scalar conversions, AVX2", 1, conv_q15_scalar}, {"Q15, the kernels, AVX2", 1, conv_q15_kernels},
	{"f32 kernel, SSE2", 0, conv_float}, {"Q15, scalar conversions, SSE2", 0, conv_q15_scalar}, {"Q15, the kernels, SSE2", 0, conv_q15_kernels}}

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }

fill :: proc(c: ^Case, rows, count: int) {
	c^ = {rows = rows, count = count, n = rows * count, m = rows / 2, scale = 23170}
	bind(c)
	for &x in c.x { x = rnd() }
	for &x in c.wide { x = i32(rnd() * 2e9) }
	for &x in c.taps { x = rnd() * 0.01 }
	for i in 0..<c.n { c.q[i] = i16(c.x[i] * 23170) }
	for &s, t in c.scales { s = 23170 - f32(t) }
	if !math.is_power_of_two(c.m) || c.m > 1024 { return }
	bits := uint(0); for 1 << bits < c.m { bits += 1 }
	for i in 0..<c.m { for b in 0..<bits { c.reverse[i] |= u32((i >> b) & 1) << (bits - 1 - b) } }
	for k in 0..<c.m / 2 {
		a := -2 * math.PI * f64(k) / f64(c.m)
		c.twiddle[2 * k], c.twiddle[2 * k + 1] = f32(math.cos(a)), f32(math.sin(a))
		c.twiddle_q15[2 * k], c.twiddle_q15[2 * k + 1] = i16(math.round(32767 * math.cos(a))), i16(math.round(32767 * math.sin(a)))
	}
}

lap :: proc(c: ^Case, run: proc "contextless" (c: ^Case), n: int) -> f64 {
	t := time.tick_now()
	for _ in 0..<n { run(c) }
	return f64(time.duration_nanoseconds(time.tick_since(t))) / f64(n)
}
median :: proc(v: [ROUNDS]f64) -> f64 { v := v; slice.sort(v[:]); return v[ROUNDS / 2] }

// Form i against the first of its bits (`from`), over everything a run writes.
check :: proc(c: ^Case, forms: []Form, first, i: int) {
	a, b := new(Case, context.temp_allocator), new(Case, context.temp_allocator)
	a^, b^ = c^, c^
	bind(a); bind(b)
	nvol.nvol_test_set_avx2(forms[first].path); forms[first].run(a)
	nvol.nvol_test_set_avx2(forms[i].path); forms[i].run(b)
	if !slice.equal(slice.to_bytes(a.back[:]), slice.to_bytes(b.back[:])) || a.q != b.q || a.tops != b.tops || a.top != b.top {
		fmt.println(forms[i].name, "DIFFERS at", c.rows, "x", c.count)
	}
	free_all(context.temp_allocator)
}

table :: proc(c: ^Case, forms: []Form, what: string) {
	ns: [7][ROUNDS]f64
	laps: [7]int
	for f, i in forms { nvol.nvol_test_set_avx2(f.path); laps[i] = max(1, int(2e6 / max(1, lap(c, f.run, 16)))) }
	for r in 0..<ROUNDS { for f, i in forms {
		nvol.nvol_test_set_avx2(f.path)
		best := max(f64)
		for _ in 0..<5 { best = min(best, lap(c, f.run, laps[i])) }
		ns[i][r] = best
	} }
	digits := median(ns[0]) < 100 ? 2 : 0
	fmt.printf("| %s |", what)
	for i in 0..<len(forms) {
		fmt.printf(" %.*f (%.*f-%.*f)", digits, median(ns[i]), digits, slice.min(ns[i][:]), digits, slice.max(ns[i][:]))
		if i > 0 {
			gain: [ROUNDS]f64
			for r in 0..<ROUNDS { gain[r] = ns[0][r] / ns[i][r] }
			fmt.printf(", %.2f×", median(gain))
		}
		fmt.printf(" |")
	}
	fmt.println()
}

header :: proc(what, first: string, forms: []Form) {
	fmt.printf("\n%s\n| %s |", what, first)
	for f in forms { fmt.printf(" %s |", f.name) }
	fmt.println()
}

main :: proc() {
	c := new(Case)
	fmt.println("ns a call: the median of", ROUNDS, "rounds (their range), and the gain over the first form")
	for kind in Kind {
		forms := FORMS[kind]
		batch := kind >= .Max_Batch
		header(NAMES[kind], "rows x columns" if batch else "values", forms[:])
		ARRAYS, BATCHES := [?][2]int{{1, 1}, {3, 1}, {7, 1}, {16, 1}, {64, 1}, {169, 1}, {1024, 1}, {4096, 1}, {5776, 1}}, [?][2]int{{8, 16}, {128, 16}, {512, 16}, {256, 128}}
		for shape in (BATCHES[:] if batch else ARRAYS[:]) {
			fill(c, shape[0], shape[1])
			for i in 1..<len(forms) { check(c, forms[:], 0, i) }
			table(c, forms[:], fmt.tprintf("%d x %d", shape[0], shape[1]) if batch else fmt.tprint(shape[0]))
		}
	}
	header("fft_batch, forward", "m x transforms", FFT[:])
	for shape in ([][2]int{{64, 16}, {256, 16}, {128, 128}}) {
		fill(c, 2 * shape[0], shape[1])
		for i in ([]int{3, 5, 6}) { check(c, FFT[:], 2, i) }
		check(c, FFT[:], 1, 4)
		table(c, FFT[:], fmt.tprintf("%d x %d", shape[0], shape[1]))
	}
	header("conv13, 64 x 64", "", CONV[:])
	fill(c, P * (H + 12), 1)
	for i in ([]int{3, 5, 6}) { check(c, CONV[:], 2, i) }
	check(c, CONV[:], 1, 4)
	table(c, CONV[:], "64 x 64")
}
