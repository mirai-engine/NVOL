// O9, O10, O11 and O13 of phase O (docs/PENDING.md): the loops of mirai's fluid gallery beside prototypes of their SIMD
// form. None is a kernel of NVOL; the one O11 led to is timed in harness/odin/mollbench. The scalar code is mirai's
// (audio/reverb_network.odin, audio/direct.odin, plugins/physics/runtime/sim/fluid_vof_forces.odin and
// fluid_shallow.odin), copied; each prototype is checked against
// its bits before it is timed. Needs AVX2. Run:
//   odin run harness/odin/gallerybench -o:speed
// Times are the best of 9 rounds, the forms interleaved.
package gallerybench

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:time"

F4 :: #simd[4]f32
F8 :: #simd[8]f32
U4 :: #simd[4]u32
U8 :: #simd[8]u32
sh :: intrinsics.simd_shuffle

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }
load :: #force_inline proc "contextless" ($V: typeid, p: []f32) -> V { return intrinsics.unaligned_load((^V)(raw_data(p))) }
store :: #force_inline proc "contextless" (p: []f32, v: $V) { intrinsics.unaligned_store((^V)(raw_data(p)), v) }

Form :: struct($T: typeid) { name: string, run: proc "contextless" (d: ^T) }
// the best time of each form in ns, in rounds that go through all of them; reset, when given, is not timed
race :: proc(d: ^$T, forms: []Form(T), iters: int) -> (ns: [8]f64) {
	ns = max(f64)
	for _ in 0..<9 { for f, x in forms {
		t := time.tick_now()
		for _ in 0..<iters { f.run(d) }
		ns[x] = min(ns[x], time.duration_seconds(time.tick_since(t)) * 1e9 / f64(iters))
	} }
	return
}
report :: proc(title: string, forms: []Form($T), ns: [8]f64, bad: [8]int, per: f64, unit: string) {
	fmt.println(title)
	for f, x in forms { fmt.printfln("  %-34s %10.1f ns  %7.2f ns %s  %.2fx%s", f.name, ns[x], ns[x] / per, unit, ns[0] / ns[x], bad[x] == 0 ? "" : fmt.tprintf("  %d VALUES DIFFER", bad[x])) }
}
differ :: proc(a, b: []f32) -> (n: int) { for x, i in a { if transmute(u32)x != transmute(u32)b[i] { n += 1 } }; return }

// ---- O9: the Walsh-Hadamard transform of 16, a quarter of it

Wht :: struct { s: [16]f32 }
wht_scalar :: proc "contextless" (d: ^Wht) {
	s := &d.s
	for half := 1; half < 16; half *= 2 {
		for i in 0..<16 {
			if i & half != 0 { continue }
			a, b := s[i], s[i + half]
			s[i], s[i + half] = a + b, a - b
		}
	}
	for &x in s { x *= 0.25 }
}
wht_straight :: proc "contextless" (d: ^Wht) {              // the same loop, without its test and unrolled
	s := d.s
	#unroll for i in 0..<8 { a, b := s[2 * i], s[2 * i + 1]; s[2 * i], s[2 * i + 1] = a + b, a - b }
	#unroll for i in 0..<4 { #unroll for j in 0..<2 { a, b := s[4 * i + j], s[4 * i + j + 2]; s[4 * i + j], s[4 * i + j + 2] = a + b, a - b } }
	#unroll for i in 0..<2 { #unroll for j in 0..<4 { a, b := s[8 * i + j], s[8 * i + j + 4]; s[8 * i + j], s[8 * i + j + 4] = a + b, a - b } }
	#unroll for j in 0..<8 { a, b := s[j], s[j + 8]; s[j], s[j + 8] = a + b, a - b }
	#unroll for i in 0..<16 { s[i] *= 0.25 }
	d.s = s
}
// a - b is a + (-b), bit for bit: the stages inside a register flip the sign of half their lanes
wht4 :: proc "contextless" (d: ^Wht) {
	N :: 0x80000000
	v: [4]F4 = ---
	#unroll for i in 0..<4 {
		x := load(F4, d.s[4 * i:])
		x = sh(x, x, 0, 0, 2, 2) + transmute(F4)(transmute(U4)sh(x, x, 1, 1, 3, 3) ~ U4{0, N, 0, N})
		v[i] = sh(x, x, 0, 1, 0, 1) + transmute(F4)(transmute(U4)sh(x, x, 2, 3, 2, 3) ~ U4{0, 0, N, N})
	}
	a, b, c, e := v[0] + v[1], v[0] - v[1], v[2] + v[3], v[2] - v[3]
	store(d.s[0:], (a + c) * 0.25); store(d.s[4:], (b + e) * 0.25); store(d.s[8:], (a - c) * 0.25); store(d.s[12:], (b - e) * 0.25)
}
@(enable_target_feature = "avx2")
wht8 :: proc "contextless" (d: ^Wht) {
	N :: 0x80000000
	v: [2]F8 = ---
	#unroll for i in 0..<2 {
		x := load(F8, d.s[8 * i:])
		x = sh(x, x, 0, 0, 2, 2, 4, 4, 6, 6) + transmute(F8)(transmute(U8)sh(x, x, 1, 1, 3, 3, 5, 5, 7, 7) ~ U8{0, N, 0, N, 0, N, 0, N})
		x = sh(x, x, 0, 1, 0, 1, 4, 5, 4, 5) + transmute(F8)(transmute(U8)sh(x, x, 2, 3, 2, 3, 6, 7, 6, 7) ~ U8{0, 0, N, N, 0, 0, N, N})
		v[i] = sh(x, x, 0, 1, 2, 3, 0, 1, 2, 3) + transmute(F8)(transmute(U8)sh(x, x, 4, 5, 6, 7, 4, 5, 6, 7) ~ U8{0, 0, 0, 0, N, N, N, N})
	}
	store(d.s[0:], (v[0] + v[1]) * 0.25); store(d.s[8:], (v[0] - v[1]) * 0.25)
}
o9 :: proc() {
	forms := []Form(Wht){{"scalar (mirai)", wht_scalar}, {"scalar, straight code", wht_straight}, {"x4", wht4}, {"x8", wht8}}
	d: Wht; for &x in d.s { x = rnd() }
	start := d; wht_scalar(&d); want := d
	bad: [8]int
	for f, i in forms { d = start; f.run(&d); bad[i] = differ(d.s[:], want.s[:]) }
	d = start
	report("O9: the transform of 16, once per sample", forms, race(&d, forms, 400_000), bad, 1, "a transform")
}

// ---- O10: 16 cascades of three biquads over 256 samples

LINES, FRAMES, STAGES :: 16, 256, 3
Biquad :: struct { b0, b1, b2, a1, a2: f32 }
State :: struct { z1, z2: f32 }
Bank :: struct {
	f: [LINES][STAGES]Biquad, s: [LINES][STAGES]State,
	x: [LINES][FRAMES]f32,                  // each line's samples together, as mirai keeps them
	fs: [LINES / 8][STAGES][5]F8, ss: [LINES / 8][STAGES][2]F8,
	xs: [LINES / 8][FRAMES][8]f32,          // the samples of eight lines beside each other
}
bank_scalar :: proc "contextless" (d: ^Bank) #no_bounds_check {
	for l in 0..<LINES {
		f, s := d.f[l], d.s[l]
		for &x in d.x[l] {
			#unroll for k in 0..<STAGES {
				y := f[k].b0 * x + s[k].z1
				s[k].z1 = f[k].b1 * x - f[k].a1 * y + s[k].z2
				s[k].z2 = f[k].b2 * x - f[k].a2 * y
				x = y
			}
		}
		d.s[l] = s
	}
}
@(enable_target_feature = "avx2")
bank8_run :: #force_inline proc "contextless" (d: ^Bank, g: int) #no_bounds_check {
	f, s := d.fs[g], d.ss[g]
	for &row in d.xs[g] {
		x := intrinsics.unaligned_load((^F8)(&row))
		#unroll for k in 0..<STAGES {
			y := f[k][0] * x + s[k][0]
			s[k][0] = f[k][1] * x - f[k][3] * y + s[k][1]
			s[k][1] = f[k][2] * x - f[k][4] * y
			x = y
		}
		intrinsics.unaligned_store((^F8)(&row), x)
	}
	d.ss[g] = s
}
@(enable_target_feature = "avx2") bank8 :: proc "contextless" (d: ^Bank) { for g in 0..<LINES / 8 { bank8_run(d, g) } }
bank4 :: proc "contextless" (d: ^Bank) #no_bounds_check {      // four lines at a time over the same layout
	for g in 0..<LINES / 8 { for half in 0..<2 {
		f: [STAGES][5]F4 = ---; s: [STAGES][2]F4 = ---
		for k in 0..<STAGES {
			for c in 0..<5 { f[k][c] = intrinsics.unaligned_load(&((^[2]F4)(&d.fs[g][k][c]))[half]) }
			for c in 0..<2 { s[k][c] = intrinsics.unaligned_load(&((^[2]F4)(&d.ss[g][k][c]))[half]) }
		}
		for &row in d.xs[g] {
			p := (^F4)(&row[4 * half])
			x := intrinsics.unaligned_load(p)
			#unroll for k in 0..<STAGES {
				y := f[k][0] * x + s[k][0]
				s[k][0] = f[k][1] * x - f[k][3] * y + s[k][1]
				s[k][1] = f[k][2] * x - f[k][4] * y
				x = y
			}
			intrinsics.unaligned_store(p, x)
		}
		for k in 0..<STAGES { for c in 0..<2 { intrinsics.unaligned_store(&((^[2]F4)(&d.ss[g][k][c]))[half], s[k][c]) } }
	} }
}
@(enable_target_feature = "avx2")
eight :: #force_inline proc "contextless" (r: [8]F8) -> (o: [8]F8) {      // 8 x 8 transposition
	t0, t1 := sh(r[0], r[1], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[0], r[1], 2, 10, 3, 11, 6, 14, 7, 15)
	t2, t3 := sh(r[2], r[3], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[2], r[3], 2, 10, 3, 11, 6, 14, 7, 15)
	t4, t5 := sh(r[4], r[5], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[4], r[5], 2, 10, 3, 11, 6, 14, 7, 15)
	t6, t7 := sh(r[6], r[7], 0, 8, 1, 9, 4, 12, 5, 13), sh(r[6], r[7], 2, 10, 3, 11, 6, 14, 7, 15)
	u0, u1 := sh(t0, t2, 0, 1, 8, 9, 4, 5, 12, 13), sh(t0, t2, 2, 3, 10, 11, 6, 7, 14, 15)
	u2, u3 := sh(t1, t3, 0, 1, 8, 9, 4, 5, 12, 13), sh(t1, t3, 2, 3, 10, 11, 6, 7, 14, 15)
	u4, u5 := sh(t4, t6, 0, 1, 8, 9, 4, 5, 12, 13), sh(t4, t6, 2, 3, 10, 11, 6, 7, 14, 15)
	u6, u7 := sh(t5, t7, 0, 1, 8, 9, 4, 5, 12, 13), sh(t5, t7, 2, 3, 10, 11, 6, 7, 14, 15)
	o[0], o[4] = sh(u0, u4, 0, 1, 2, 3, 8, 9, 10, 11), sh(u0, u4, 4, 5, 6, 7, 12, 13, 14, 15)
	o[1], o[5] = sh(u1, u5, 0, 1, 2, 3, 8, 9, 10, 11), sh(u1, u5, 4, 5, 6, 7, 12, 13, 14, 15)
	o[2], o[6] = sh(u2, u6, 0, 1, 2, 3, 8, 9, 10, 11), sh(u2, u6, 4, 5, 6, 7, 12, 13, 14, 15)
	o[3], o[7] = sh(u3, u7, 0, 1, 2, 3, 8, 9, 10, 11), sh(u3, u7, 4, 5, 6, 7, 12, 13, 14, 15)
	return
}
@(enable_target_feature = "avx2")
bank8_lines :: proc "contextless" (d: ^Bank) #no_bounds_check {      // from mirai's lines and back to them
	for g in 0..<LINES / 8 {
		for t := 0; t < FRAMES; t += 8 {
			r: [8]F8 = ---
			#unroll for i in 0..<8 { r[i] = load(F8, d.x[8 * g + i][t:]) }
			r = eight(r)
			#unroll for i in 0..<8 { intrinsics.unaligned_store((^F8)(&d.xs[g][t + i]), r[i]) }
		}
		bank8_run(d, g)
		for t := 0; t < FRAMES; t += 8 {
			r: [8]F8 = ---
			#unroll for i in 0..<8 { r[i] = intrinsics.unaligned_load((^F8)(&d.xs[g][t + i])) }
			r = eight(r)
			#unroll for i in 0..<8 { store(d.x[8 * g + i][t:], r[i]) }
		}
	}
}
o10 :: proc() {
	d := new(Bank)
	for l in 0..<LINES {
		for k in 0..<STAGES {
			// a peak of the Audio EQ Cookbook: stable, close to 1
			w, q, a := 2 * math.PI * (0.01 + 0.02 * f64(l % 8 + 3 * k)), 0.8, math.pow(f64(10), (f64(l % 5) - 2.5) / 40)
			alpha := math.sin(w) / (2 * q); n := 1 + alpha / a
			d.f[l][k] = {f32((1 + alpha * a) / n), f32(-2 * math.cos(w) / n), f32((1 - alpha * a) / n), f32(-2 * math.cos(w) / n), f32((1 - alpha / a) / n)}
			c := transmute([5]f32)d.f[l][k]
			for x, i in c { ((^[8]f32)(&d.fs[l / 8][k][i]))[l % 8] = x }
		}
		for &x in d.x[l] { x = rnd() }
	}
	fill :: proc(d: ^Bank) { for l in 0..<LINES { for t in 0..<FRAMES { d.xs[l / 8][t][l % 8] = d.x[l][t] } } }
	fill(d)
	start := new_clone(d^); want := new_clone(d^); bank_scalar(want)
	forms := []Form(Bank){{"scalar, a line at a time (mirai)", bank_scalar}, {"x4, eight lines interleaved", bank4}, {"x8, eight lines interleaved", bank8}, {"x8, from and to mirai's lines", bank8_lines}}
	bad: [8]int
	for f, i in forms {
		d^ = start^; f.run(d)
		if i == 1 || i == 2 { for l in 0..<LINES { for t in 0..<FRAMES { d.x[l][t] = d.xs[l / 8][t][l % 8] } } }
		for l in 0..<LINES { bad[i] += differ(d.x[l][:], want.x[l][:]) }
	}
	d^ = start^
	report("O10: 16 cascades of 3 biquads over 256 samples", forms, race(d, forms, 400), bad, LINES, "a cascade")
}

// ---- O11: the mollifier [1 2 1]^3 / 64 of a volume of fluid, a wall neighbour mirrored

N, M, P :: 32, 64, 34                         // cells across, up; padded with a wall each side
Vof :: struct {
	rows: int,
	f, out: [P * (M + 2) * P + 16]f32, solid: [P * (M + 2) * P + 16]u32,     // all ones a wall
	near: [P * (M + 2) * P + 16]u8,           // a wall among the 27
}
SY, SZ :: P, P * (M + 2)
cell :: #force_inline proc "contextless" (i, j, k: int) -> int { return (k + 1) * SZ + (j + 1) * SY + i + 1 }
vof_scalar :: proc "contextless" (d: ^Vof) #no_bounds_check {
	at :: #force_inline proc "contextless" (g: ^Vof, c, di, dj, dk: int) -> f32 #no_bounds_check {
		for o in ([4][3]int{{di, dj, dk}, {0, dj, dk}, {di, dj, 0}, {0, dj, 0}}) {
			n := c + o.x + o.y * SY + o.z * SZ
			if g.solid[n] == 0 { return g.f[n] }
		}
		return g.f[c]
	}
	for k in 0..<N { for j in 0..<d.rows { for i in 0..<N {
		c := cell(i, j, k)
		if d.solid[c] != 0 { d.out[c] = 0; continue }
		sum := f32(0)
		for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 {
			weight := f32((2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk)))
			sum += weight * at(d, c, di, dj, dk)
		} } }
		d.out[c] = sum / 64
	} } }
}
vof_wide :: #force_inline proc "contextless" (d: ^Vof, $V, $U: typeid, $W: int) #no_bounds_check {
	pick :: #force_inline proc "contextless" (solid: U, a, b: V) -> V { return intrinsics.simd_select(solid, a, b) }
	f, s := d.f[:], raw_data(d.solid[:])
	mask :: #force_inline proc "contextless" (s: [^]u32) -> U { return intrinsics.unaligned_load((^U)(s)) }
	for k in 0..<N { for j in 0..<d.rows { for i := 0; i < N; i += W {
		c := cell(i, j, k)
		own := load(V, f[c:])
		sum := V(0)
		walls := u8(0)
		for x in 0..<W { walls |= d.near[c + x] }
		if walls == 0 {
			#unroll for dk in -1..=1 { #unroll for dj in -1..=1 { #unroll for di in -1..=1 {
				sum += V(f32((2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk)))) * load(V, f[c + di + dj * SY + dk * SZ:])
			} } }
		} else {
			#unroll for dk in -1..=1 { #unroll for dj in -1..=1 { #unroll for di in -1..=1 {
				a, b, e, g := c + di + dj * SY + dk * SZ, c + dj * SY + dk * SZ, c + di + dj * SY, c + dj * SY
				v := pick(mask(s[g:]), own, load(V, f[g:]))
				v = pick(mask(s[e:]), v, load(V, f[e:]))
				v = pick(mask(s[b:]), v, load(V, f[b:]))
				v = pick(mask(s[a:]), v, load(V, f[a:]))
				sum += V(f32((2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk)))) * v
			} } }
		}
		store(d.out[c:], pick(mask(s[c:]), V(0), sum * V(1.0 / 64)))
	} } }
}
vof4 :: proc "contextless" (d: ^Vof) { vof_wide(d, F4, U4, 4) }
@(enable_target_feature = "avx2") vof8 :: proc "contextless" (d: ^Vof) { vof_wide(d, F8, U8, 8) }
o11 :: proc() {
	d := new(Vof); d.rows = 30
	for &s in d.solid { s = max(u32) }
	inside := 0
	for k in 0..<N { for j in 0..<M { for i in 0..<N {
		x, z := f32(i) + 0.5 - N / 2, f32(k) + 0.5 - N / 2
		if x * x + z * z > N * N / 4 { continue }
		c := cell(i, j, k); d.solid[c] = 0
		if j < d.rows { inside += 1 }
		d.f[c] = clamp(24 + 0.15 * x - f32(j), 0, 1) * (1 - 0.01 * abs(rnd()))
	} } }
	clear := 0
	for k in 0..<N { for j in 0..<M { for i in 0..<N {
		c := cell(i, j, k)
		for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 { if d.solid[c + di + dj * SY + dk * SZ] != 0 { d.near[c] = 1 } } } }
		if d.near[c] == 0 && j < d.rows { clear += 1 }
	} } }
	vof_scalar(d); want := new_clone(d.out)
	forms := []Form(Vof){{"scalar (mirai)", vof_scalar}, {"x4", vof4}, {"x8", vof8}}
	bad: [8]int
	for f, i in forms { d.out = 0; f.run(d); bad[i] = differ(d.out[:], want[:]) }
	report(fmt.tprintf("O11: the mollifier, %d x %d x %d, %d cells inside (%d with no wall near)", N, d.rows, N, inside, clear), forms, race(d, forms, 2), bad, f64(inside), "a cell")
}

// ---- O13: the minmod of three slopes and the desingularized velocity, a row of 32 cells

THETA :: f32(1.3)
Row :: struct { west, mine, east, slope: [32]f32, h, q, u: [32]f32, dx, eps: f32 }
minmod_scalar :: proc "contextless" (d: ^Row) #no_bounds_check {
	for i in 0..<32 {
		a, b, c := THETA * ((d.mine[i] - d.west[i]) / d.dx), (d.east[i] - d.west[i]) / (2 * d.dx), THETA * ((d.east[i] - d.mine[i]) / d.dx)
		s := f32(0)
		if a > 0 && b > 0 && c > 0 { s = min(a, b, c) } else if a < 0 && b < 0 && c < 0 { s = max(a, b, c) }
		d.slope[i] = s
	}
}
minmod_wide :: #force_inline proc "contextless" (d: ^Row, $V, $U: typeid, $W: int) #no_bounds_check {
	for i := 0; i < 32; i += W {
		w, m, e := load(V, d.west[i:]), load(V, d.mine[i:]), load(V, d.east[i:])
		a, b, c := V(THETA) * ((m - w) / V(d.dx)), (e - w) / V(2 * d.dx), V(THETA) * ((e - m) / V(d.dx))
		gt, lt, and :: intrinsics.simd_lanes_gt, intrinsics.simd_lanes_lt, intrinsics.simd_bit_and
		up, down := and(and(gt(a, V(0)), gt(b, V(0))), gt(c, V(0))), and(and(lt(a, V(0)), lt(b, V(0))), lt(c, V(0)))
		// all of one sign and none 0: no tie of signed zeros for min and max to order
		least, most := intrinsics.simd_min(intrinsics.simd_min(a, b), c), intrinsics.simd_max(intrinsics.simd_max(a, b), c)
		store(d.slope[i:], intrinsics.simd_select(up, least, intrinsics.simd_select(down, most, V(0))))
	}
}
minmod4 :: proc "contextless" (d: ^Row) { minmod_wide(d, F4, U4, 4) }
@(enable_target_feature = "avx2") minmod8 :: proc "contextless" (d: ^Row) { minmod_wide(d, F8, U8, 8) }
velocity_scalar :: proc "contextless" (d: ^Row) #no_bounds_check {
	for i in 0..<32 {
		h, q := d.h[i], d.q[i]
		h4 := h * h * h * h
		d.u[i] = h4 >= d.eps ? q / h : math.SQRT_TWO * h * q / intrinsics.sqrt(h4 + d.eps)
	}
}
velocity_wide :: #force_inline proc "contextless" (d: ^Row, $V: typeid, $W: int) #no_bounds_check {
	for i := 0; i < 32; i += W {
		h, q := load(V, d.h[i:]), load(V, d.q[i:])
		h4 := h * h * h * h
		store(d.u[i:], intrinsics.simd_select(intrinsics.simd_lanes_ge(h4, V(d.eps)), q / h, V(math.SQRT_TWO) * h * q / intrinsics.sqrt(h4 + V(d.eps))))
	}
}
velocity4 :: proc "contextless" (d: ^Row) { velocity_wide(d, F4, 4) }
@(enable_target_feature = "avx2") velocity8 :: proc "contextless" (d: ^Row) { velocity_wide(d, F8, 8) }
o13 :: proc() {
	d := Row{dx = 0.3 / 32, eps = 1e-12}
	level := f32(0)
	for i in 0..<32 {
		d.west[i], level = level, level + 0.001 * rnd(); d.mine[i], level = level, level + 0.001 * rnd(); d.east[i] = level
		d.h[i], d.q[i] = i % 7 == 0 ? 2e-4 * abs(rnd()) + 1e-6 : 0.015 + 0.001 * rnd(), 0.001 * rnd()
	}
	minmod_scalar(&d); velocity_scalar(&d); slope, u := d.slope, d.u
	a := []Form(Row){{"scalar (mirai)", minmod_scalar}, {"x4", minmod4}, {"x8", minmod8}}
	b := []Form(Row){{"scalar (mirai)", velocity_scalar}, {"x4", velocity4}, {"x8", velocity8}}
	bad, off: [8]int
	for f, i in a { d.slope = 0; f.run(&d); bad[i] = differ(d.slope[:], slope[:]) }
	for f, i in b { d.u = 0; f.run(&d); off[i] = differ(d.u[:], u[:]) }
	report("O13: the slopes and their minmod, a row of 32", a, race(&d, a, 100_000), bad, 32, "a cell")
	report("O13: the velocity, a row of 32", b, race(&d, b, 100_000), off, 32, "a cell")
}

main :: proc() { o9(); o10(); o11(); o13() }
