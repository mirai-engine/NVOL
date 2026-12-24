// O12 of phase O (docs/PENDING.md): red-black Gauss-Seidel of a 7-point operator over the fluid cells of a level, as
// mirai's volume of fluid solves its pressure (plugins/physics/runtime/sim/fluid_vof_multigrid.odin: vof_relax and
// vof_residual_at, copied here as "scalar"). The prototypes that chose the kernel's data layout, and the kernel they led
// to (nvol/kernels/gs7.py), a call a row. The list with gathers and the dense rows lost on an i5-7400; they stay, since a
// CPU with a faster gather may order them otherwise.
// Each form is checked against the scalar's bits before it is timed. Run:
//   odin run harness/odin/gsbench -collection:nvol=generated -o:speed
// Times are the best of 9 rounds, the forms interleaved.
package gsbench

import "base:intrinsics"
import "core:fmt"
import "core:time"
import nvol "nvol:odin"

F8 :: #simd[8]f32
F4 :: #simd[4]f32

@(private, default_calling_convention = "none")
foreign _ {
	@(link_name = "llvm.x86.avx2.gather.d.ps.256")
	gather_d_ps :: proc(src: F8, base: rawptr, index: #simd[8]i32, mask: F8, #const scale: i8) -> F8 ---
}

Level :: struct {
	n, m, p: int,             // cells across and up; p: n padded to a multiple of 8 (Dense)
	h: int,                   // half a row, padded to a multiple of 8 (Split)
	reds, fluid: int,
	list: []i32,              // red cells first
	q, r, e: []f32,
	w: [][6]f32,
	// Dense: rows of p cells, a structure of arrays, padded a slab each side
	dq, dr, dt: []f32, dw: [6][]f32,
	// Split: each colour's cells of a row together
	sq, sr, st, se, so: [2][]f32, sw: [2][6][]f32,
	span: [][2]i32,           // of each row (k m + j), its first and last fluid cells
	// List with a structure of arrays, for the gathers
	total, out: []f32, lw: [6][]f32,
	pad, stride_w: int,
}

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }

SIDES := [6][3]int{{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}}

// A cylinder of water of radius n/2 with a tilted surface, or (coarse) the same with weights that are not 1.
level_make :: proc(n, m: int, coarse: bool) -> ^Level {
	l := new(Level)
	l.n, l.m, l.p = n, m, (n + 7) &~ 7
	l.h = ((n + 1) / 2 + 7) &~ 7
	cells := n * m * n
	l.pad = l.p * m + 8
	fluid :: proc(n, m, i, j, k: int) -> int {   // 0 solid, 1 fluid, 2 past the surface
		if i < 0 || j < 0 || k < 0 || i >= n || j >= m || k >= n { return 0 }
		c := f32(n) / 2
		x, z := f32(i) + 0.5 - c, f32(k) + 0.5 - c
		if x * x + z * z > c * c { return 0 }
		return f32(j) < 0.38 * f32(m) + 0.15 * x ? 1 : 2
	}
	l.list = make([]i32, cells)
	l.q, l.r, l.e, l.total = make([]f32, cells + 2 * l.pad), make([]f32, cells), make([]f32, cells), make([]f32, cells)
	l.w, l.out = make([][6]f32, cells), make([]f32, cells)
	for &a in l.lw { a = make([]f32, cells) }
	dense := l.p * m * n + 2 * l.pad
	l.dq, l.dr, l.dt = make([]f32, dense), make([]f32, dense), make([]f32, dense)
	for &a in l.dw { a = make([]f32, dense) }
	split := l.h * m * n + 2 * l.pad
	l.stride_w = split
	for c in 0..<2 {
		l.sq[c], l.sr[c], l.st[c] = make([]f32, split), make([]f32, split), make([]f32, split)
		l.se[c], l.so[c] = make([]f32, split), make([]f32, split)
		whole := make([]f32, 6 * split)
		for &a, side in l.sw[c] { a = whole[side * split:][:split] }
	}
	l.span = make([][2]i32, m * n)
	for &s in l.span { s = {i32(n), 0} }
	for colour in 0..<2 {
		for k in 0..<n { for j in 0..<m { for i := (colour + j + k) % 2; i < n; i += 2 {
			if fluid(n, m, i, j, k) != 1 { continue }
			c := (k * m + j) * n + i
			l.list[l.fluid] = i32(c); l.fluid += 1
			l.r[c] = rnd()
			for d, s in SIDES {
				switch fluid(n, m, i + d.x, j + d.y, k + d.z) {
				case 1: l.w[c][s] = coarse ? f32(1 + (2 * (i + j + k) + d.x + d.y + d.z) %% 4) : 1
				case 2: l.e[c] += coarse ? 2.5 : 1 / (0.5 + 0.4 * abs(rnd()))
				}
			}
			row := &l.span[k * m + j]
			row[0], row[1] = min(row[0], i32(i)), max(row[1], i32(i + 1))
		} } }
		if colour == 0 { l.reds = l.fluid }
	}
	for c in l.list[:l.fluid] {
		c := int(c)
		t := l.e[c]
		for s in 0..<6 { if l.w[c][s] != 0 { t += l.w[c][s] }; l.lw[s][c] = l.w[c][s] }
		l.total[c] = t
		i, j, k := c % n, (c / n) % m, c / (n * m)
		d := l.pad + (k * m + j) * l.p + i
		l.dr[d], l.dt[d] = l.r[c], t
		col := (i + j + k) % 2
		h := l.pad + (k * m + j) * l.h + i / 2
		l.sr[col][h], l.st[col][h], l.se[col][h] = l.r[c], t, l.e[c]
		for s in 0..<6 { l.dw[s][d], l.sw[col][s][h] = l.w[c][s], l.w[c][s] }
	}
	return l
}

start_q :: proc(l: ^Level) {
	rng = 0x9E3779B97F4A7C15
	for c in l.list[:l.fluid] { l.q[l.pad + int(c)] = rnd() }
	to_dense(l); to_split(l)
}
place :: proc(l: ^Level, c: int) -> (dense, colour, split: int) {
	i, j, k := c % l.n, (c / l.n) % l.m, c / (l.n * l.m)
	return l.pad + (k * l.m + j) * l.p + i, (i + j + k) % 2, l.pad + (k * l.m + j) * l.h + i / 2
}
to_dense :: proc(l: ^Level) { for c in l.list[:l.fluid] { d, _, _ := place(l, int(c)); l.dq[d] = l.q[l.pad + int(c)] } }
to_split :: proc(l: ^Level) { for c in l.list[:l.fluid] { _, o, h := place(l, int(c)); l.sq[o][h] = l.q[l.pad + int(c)] } }

// ---- the forms: one sweep, red then black

// mirai's loop (vof_relax), as it is
scalar :: proc "contextless" (l: ^Level) #no_bounds_check {
	stride := [6]int{1, -1, l.n, -l.n, l.n * l.m, -l.n * l.m}
	q := l.q[l.pad:]
	for at in 0..<l.fluid {
		c := int(l.list[at])
		total, sum := l.e[c], l.r[c]
		for side in 0..<6 {
			weight := l.w[c][side]
			if weight == 0 { continue }
			total += weight
			sum += weight * intrinsics.ptr_offset(raw_data(q), c + stride[side])[0]
		}
		if total > 0 { q[c] = sum / total }
	}
}
// the same with the denominator kept from the setup
scalar_total :: proc "contextless" (l: ^Level) #no_bounds_check {
	stride := [6]int{1, -1, l.n, -l.n, l.n * l.m, -l.n * l.m}
	q := l.q[l.pad:]
	for at in 0..<l.fluid {
		c := int(l.list[at])
		total, sum := l.total[c], l.r[c]
		for side in 0..<6 {
			weight := l.w[c][side]
			if weight == 0 { continue }
			sum += weight * intrinsics.ptr_offset(raw_data(q), c + stride[side])[0]
		}
		if total > 0 { q[c] = sum / total }
	}
}

// A skipped side adds -0, which leaves any sum as it is, -0 included.
side_add :: #force_inline proc "contextless" (sum, w, q: $V) -> V {
	return intrinsics.simd_add(sum, intrinsics.simd_select(intrinsics.simd_lanes_eq(w, V(0)), V(transmute(f32)u32(0x80000000)), intrinsics.simd_mul(w, q)))
}
load :: #force_inline proc "contextless" ($V: typeid, p: [^]f32) -> V { return intrinsics.unaligned_load((^V)(p)) }

// eight listed cells at a time, each value gathered: lane by lane, or with vgatherdps
@(enable_target_feature = "avx2") list_lanes :: proc "contextless" (l: ^Level) { list_gather(l, false) }
@(enable_target_feature = "avx2") list_vgather :: proc "contextless" (l: ^Level) { list_gather(l, true) }
@(enable_target_feature = "avx2")
list_gather :: #force_inline proc "contextless" (l: ^Level, $HARDWARE: bool) #no_bounds_check {
	stride := [6]i32{1, -1, i32(l.n), i32(-l.n), i32(l.n * l.m), i32(-l.n * l.m)}
	q := raw_data(l.q[l.pad:])
	@(enable_target_feature = "avx2")
	gather :: #force_inline proc "contextless" (p: [^]f32, at: #simd[8]i32) -> F8 {
		when HARDWARE { return gather_d_ps(F8(0), p, at, transmute(F8)(#simd[8]u32)(0xffffffff), 4) }
		a := transmute([8]i32)at
		return F8{p[a[0]], p[a[1]], p[a[2]], p[a[3]], p[a[4]], p[a[5]], p[a[6]], p[a[7]]}
	}
	for colour in 0..<2 {
		first, last := colour == 0 ? 0 : l.reds, colour == 0 ? l.reds : l.fluid
		at := first
		for ; at + 8 <= last; at += 8 {
			c := intrinsics.unaligned_load((^#simd[8]i32)(&l.list[at]))
			sum := gather(raw_data(l.r), c)
			for s in 0..<6 { sum = side_add(sum, gather(raw_data(l.lw[s]), c), gather(q, intrinsics.simd_add(c, (#simd[8]i32)(stride[s])))) }
			v := transmute([8]f32)intrinsics.simd_div(sum, gather(raw_data(l.total), c))
			for x, i in v { q[l.list[at + i]] = x }
		}
		for ; at < last; at += 1 {
			c := int(l.list[at]); sum := l.r[c]
			for s in 0..<6 { if l.w[c][s] != 0 { sum += l.w[c][s] * q[c + int(stride[s])] } }
			if l.total[c] > 0 { q[c] = sum / l.total[c] }
		}
	}
}

// every cell of a row, both colours, and only those of the colour kept
dense_rows :: #force_inline proc "contextless" (l: ^Level, $V: typeid, $N: int, odd: V) #no_bounds_check {
	q, r, t := raw_data(l.dq), raw_data(l.dr), raw_data(l.dt)
	sy, sz := l.p, l.p * l.m
	for colour in 0..<2 { for k in 0..<l.n { for j in 0..<l.m {
		span := l.span[k * l.m + j]
		if span[1] <= span[0] { continue }
		row := l.pad + (k * l.m + j) * l.p
		lanes := intrinsics.simd_lanes_eq(odd, V(f32((colour + j + k) & 1)))
		for i := int(span[0]) &~ (N - 1); i < int(span[1]); i += N {
			c := row + i
			sum := load(V, r[c:])
			sum = side_add(sum, load(V, raw_data(l.dw[0])[c:]), load(V, q[c + 1:]))
			sum = side_add(sum, load(V, raw_data(l.dw[1])[c:]), load(V, q[c - 1:]))
			sum = side_add(sum, load(V, raw_data(l.dw[2])[c:]), load(V, q[c + sy:]))
			sum = side_add(sum, load(V, raw_data(l.dw[3])[c:]), load(V, q[c - sy:]))
			sum = side_add(sum, load(V, raw_data(l.dw[4])[c:]), load(V, q[c + sz:]))
			sum = side_add(sum, load(V, raw_data(l.dw[5])[c:]), load(V, q[c - sz:]))
			total := load(V, t[c:])
			keep := intrinsics.simd_bit_and(lanes, intrinsics.simd_lanes_gt(total, V(0)))
			intrinsics.unaligned_store((^V)(q[c:]), intrinsics.simd_select(keep, intrinsics.simd_div(sum, total), load(V, q[c:])))
		}
	} } }
}
@(enable_target_feature = "avx2") dense8 :: proc "contextless" (l: ^Level) { dense_rows(l, F8, 8, F8{0, 1, 0, 1, 0, 1, 0, 1}) }
dense4 :: proc "contextless" (l: ^Level) { dense_rows(l, F4, 4, F4{0, 1, 0, 1}) }

// each colour's cells of a row together: the neighbours of a red cell are black, so every lane is worth it
split_rows :: #force_inline proc "contextless" (l: ^Level, $V: typeid, $N: int, $SKIP: bool) #no_bounds_check {
	sy, sz := l.h, l.h * l.m
	for colour in 0..<2 {
		add :: #force_inline proc "contextless" (sum, w, q: V) -> V { when SKIP { return side_add(sum, w, q) } else { return sum + w * q } }
		q, o, r, t := raw_data(l.sq[colour]), raw_data(l.sq[1 - colour]), raw_data(l.sr[colour]), raw_data(l.st[colour])
		w := &l.sw[colour]
		for k in 0..<l.n { for j in 0..<l.m {
			span := l.span[k * l.m + j]
			if span[1] <= span[0] { continue }
			odd := (colour + j + k) & 1      // the first cell of this colour in the row
			row := l.pad + (k * l.m + j) * l.h
			for i := (int(span[0]) / 2) &~ (N - 1); i < (int(span[1]) + 1) / 2; i += N {
				c := row + i
				sum := load(V, r[c:])
				sum = add(sum, load(V, raw_data(w[0])[c:]), load(V, o[c + odd:]))
				sum = add(sum, load(V, raw_data(w[1])[c:]), load(V, o[c + odd - 1:]))
				sum = add(sum, load(V, raw_data(w[2])[c:]), load(V, o[c + sy:]))
				sum = add(sum, load(V, raw_data(w[3])[c:]), load(V, o[c - sy:]))
				sum = add(sum, load(V, raw_data(w[4])[c:]), load(V, o[c + sz:]))
				sum = add(sum, load(V, raw_data(w[5])[c:]), load(V, o[c - sz:]))
				total := load(V, t[c:])
				intrinsics.unaligned_store((^V)(q[c:]), intrinsics.simd_select(intrinsics.simd_lanes_gt(total, V(0)), intrinsics.simd_div(sum, total), load(V, q[c:])))
			}
		} }
	}
}
@(enable_target_feature = "avx2") split8 :: proc "contextless" (l: ^Level) { split_rows(l, F8, 8, true) }
// a skipped side multiplied by its zero: the bits differ for a sum of -0, and for a q that is not finite
@(enable_target_feature = "avx2") split8_multiplied :: proc "contextless" (l: ^Level) { split_rows(l, F8, 8, false) }
split4 :: proc "contextless" (l: ^Level) { split_rows(l, F4, 4, true) }

// The kernel of NVOL, a call for each row of a colour. Its w is one block: the six arrays split_rows takes apart.
Row :: struct { at, n: int, s: uint }
row_of :: #force_inline proc "contextless" (l: ^Level, colour, j, k: int) -> (r: Row, some: bool) #no_bounds_check {
	span := l.span[k * l.m + j]
	if span[1] <= span[0] { return }
	first := (int(span[0]) / 2) &~ 7
	return {l.pad + (k * l.m + j) * l.h + first, ((int(span[1]) + 1) / 2 - first + 7) &~ 7, uint(colour + j + k) & 1}, true
}
bytes :: #force_inline proc "contextless" (a: []f32, at: int) -> [^]u8 #no_bounds_check { return ([^]u8)(raw_data(a)[at:]) }
kernel :: proc "contextless" (l: ^Level) #no_bounds_check {
	for colour in 0..<2 { for k in 0..<l.n { for j in 0..<l.m {
		r := row_of(l, colour, j, k) or_continue
		nvol.nvol_gs7_relax_row_f32(bytes(l.sq[colour], r.at), bytes(l.sq[1 - colour], r.at), bytes(l.sr[colour], r.at), bytes(l.st[colour], r.at),
			bytes(l.sw[colour][0], r.at), uint(l.stride_w), uint(l.h), uint(l.h * l.m), r.s, uint(r.n))
	} } }
}
residual_kernel :: proc "contextless" (l: ^Level) #no_bounds_check {
	for colour in 0..<2 { for k in 0..<l.n { for j in 0..<l.m {
		r := row_of(l, colour, j, k) or_continue
		nvol.nvol_gs7_residual_row_f32(bytes(l.so[colour], r.at), bytes(l.sq[colour], r.at), bytes(l.sq[1 - colour], r.at), bytes(l.sr[colour], r.at),
			bytes(l.se[colour], r.at), bytes(l.sw[colour][0], r.at), uint(l.stride_w), uint(l.h), uint(l.h * l.m), r.s, uint(r.n))
	} } }
}

// ---- the residual r - A q of every fluid cell

residual_scalar :: proc "contextless" (l: ^Level) #no_bounds_check {
	stride := [6]int{1, -1, l.n, -l.n, l.n * l.m, -l.n * l.m}
	q := raw_data(l.q[l.pad:])
	for c in l.list[:l.fluid] {
		c := int(c)
		x := l.r[c] - l.e[c] * q[c]
		for side in 0..<6 {
			weight := l.w[c][side]
			if weight == 0 { continue }
			x -= weight * (q[c] - q[c + stride[side]])
		}
		l.out[c] = x
	}
}
@(enable_target_feature = "avx2") residual_split8 :: proc "contextless" (l: ^Level) { residual_split(l, F8, 8) }
residual_split4 :: proc "contextless" (l: ^Level) { residual_split(l, F4, 4) }
residual_split :: #force_inline proc "contextless" (l: ^Level, $V: typeid, $N: int) #no_bounds_check {
	sub :: #force_inline proc "contextless" (x, w, q, n: V) -> V {      // a skipped side takes away +0: x as it is
		return x - intrinsics.simd_select(intrinsics.simd_lanes_eq(w, V(0)), V(0), w * (q - n))
	}
	sy, sz := l.h, l.h * l.m
	for colour in 0..<2 {
		qs, o, r, e, out := raw_data(l.sq[colour]), raw_data(l.sq[1 - colour]), raw_data(l.sr[colour]), raw_data(l.se[colour]), raw_data(l.so[colour])
		w := &l.sw[colour]
		for k in 0..<l.n { for j in 0..<l.m {
			span := l.span[k * l.m + j]
			if span[1] <= span[0] { continue }
			odd := (colour + j + k) & 1
			row := l.pad + (k * l.m + j) * l.h
			for i := (int(span[0]) / 2) &~ (N - 1); i < (int(span[1]) + 1) / 2; i += N {
				c := row + i
				q := load(V, qs[c:])
				x := load(V, r[c:]) - load(V, e[c:]) * q
				x = sub(x, load(V, raw_data(w[0])[c:]), q, load(V, o[c + odd:]))
				x = sub(x, load(V, raw_data(w[1])[c:]), q, load(V, o[c + odd - 1:]))
				x = sub(x, load(V, raw_data(w[2])[c:]), q, load(V, o[c + sy:]))
				x = sub(x, load(V, raw_data(w[3])[c:]), q, load(V, o[c - sy:]))
				x = sub(x, load(V, raw_data(w[4])[c:]), q, load(V, o[c + sz:]))
				x = sub(x, load(V, raw_data(w[5])[c:]), q, load(V, o[c - sz:]))
				intrinsics.unaligned_store((^V)(out[c:]), x)
			}
		} }
	}
}

Form :: struct { name: string, run: proc "contextless" (l: ^Level), at: enum { List, Dense, Split } }
FORMS := []Form{
	{"scalar (mirai)", scalar, .List}, {"scalar, total kept", scalar_total, .List}, {"list, lane by lane x8", list_lanes, .List}, {"list, vgatherdps x8", list_vgather, .List},
	{"dense rows x4", dense4, .Dense}, {"dense rows x8", dense8, .Dense},
	{"split colours x4", split4, .Split}, {"split colours x8", split8, .Split}, {"split x8, 0 times q", split8_multiplied, .Split},
	{"nvol, a call a row", kernel, .Split},
}

read :: proc(l: ^Level, form: Form, c: int) -> f32 {
	d, o, h := place(l, c)
	switch form.at { case .List: return l.q[l.pad + c]; case .Dense: return l.dq[d]; case .Split: return l.sq[o][h] }
	return 0
}

main :: proc() {
	for size in ([][3]int{{32, 64, 0}, {24, 48, 0}, {16, 32, 1}, {8, 16, 1}}) {
		l := level_make(size[0], size[1], size[2] == 1)
		fmt.printfln("%d x %d x %d%s: %d fluid cells", l.n, l.m, l.n, size[2] == 1 ? " (coarse weights)" : "", l.fluid)
		want := make([]u32, l.fluid)
		start_q(l)
		for _ in 0..<3 { scalar(l) }
		for c, i in l.list[:l.fluid] { want[i] = transmute(u32)l.q[l.pad + int(c)] }
		times: [10]f64 = max(f64)
		for f in FORMS {
			start_q(l)
			for _ in 0..<3 { f.run(l) }
			bad := 0
			for c, i in l.list[:l.fluid] { if transmute(u32)read(l, f, int(c)) != want[i] { bad += 1 } }
			if bad > 0 { fmt.printfln("  %s: %d cells differ", f.name, bad) }
		}
		calls := max(1, 2_000_000 / l.fluid)
		for _ in 0..<9 { for f, x in FORMS {
			start_q(l)
			f.run(l)
			t := time.tick_now()
			for _ in 0..<calls { f.run(l) }
			times[x] = min(times[x], time.duration_seconds(time.tick_since(t)) / f64(calls))
		} }
		for f, x in FORMS { fmt.printfln("  %-20s %7.2f us a sweep  %5.2f ns a cell  %.2fx", f.name, times[x] * 1e6, times[x] * 1e9 / f64(l.fluid), times[0] / times[x]) }
		start_q(l)
		residual_scalar(l); residual_split8(l); bad := 0
		for c in l.list[:l.fluid] { _, o, h := place(l, int(c)); if transmute(u32)l.out[c] != transmute(u32)l.so[o][h] { bad += 1 } }
		for a in l.so { for &x in a { x = 0 } }
		residual_kernel(l)
		for c in l.list[:l.fluid] { _, o, h := place(l, int(c)); if transmute(u32)l.out[c] != transmute(u32)l.so[o][h] { bad += 1 } }
		rs := [4]f64{0..<4 = max(f64)}
		for _ in 0..<9 { for run, x in ([4]proc "contextless" (l: ^Level){residual_scalar, residual_split4, residual_split8, residual_kernel}) {
			t := time.tick_now()
			for _ in 0..<calls { run(l) }
			rs[x] = min(rs[x], time.duration_seconds(time.tick_since(t)) / f64(calls))
		} }
		fmt.printfln("  residual: scalar %.2f ns a cell, split x4 %.2f (%.2fx), x8 %.2f (%.2fx), nvol %.2f (%.2fx), %d cells differ", rs[0] * 1e9 / f64(l.fluid), rs[1] * 1e9 / f64(l.fluid), rs[0] / rs[1], rs[2] * 1e9 / f64(l.fluid), rs[0] / rs[2], rs[3] * 1e9 / f64(l.fluid), rs[0] / rs[3], bad)
	}
}
