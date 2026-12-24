// O13 of phase O (docs/PENDING.md): the kernels nvol_minmod_slopes_f32 and nvol_shallow_velocity_f32
// (nvol/kernels/shallow.py) against the loops they replace, mirai's shallow_minmod with its slopes and shallow_velocity
// (plugins/physics/runtime/sim/fluid_shallow.odin), copied here. The prototype that chose the design is in
// harness/odin/gallerybench, the forms the kernels were chosen from in archive/shallow_forms.py.
// The data: 8192 cells in rows of n, all different, one row after another and again from the first, as a substep of mirai
// goes through 6 x 1024 slopes and 8 x 1024 velocities whose values change little from one to the next.
//   slopes      waves: three waves a few cells long and a slope, so that signs agree over stretches; noise: neighbours at
//               random, whose signs no branch predictor can guess
//   velocities  deep: every cell over the threshold; shore: one row in four is dry from some cell on; scattered: one cell in
//               7 is dry, half of those with a depth of 0
// The forms: mirai's loop one cell after another, as mirai runs it, whose step goes from cell to cell through all it does
// with each; the same loop over the rows as LLVM compiles it, which makes 4 lanes of it from n = 4 on; and the kernel. A
// fence that costs no instruction keeps the first from being vectorized too.
// Not timed, in any form: what gathers the neighbours, with the walls mirrored.
// Each form is checked against the scalar's bits before it is timed. Run:
//   odin run harness/odin/shallowbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. The tables give the
// median of the rounds and their range.
package shallowbench

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

ROUNDS :: 5
FORMS :: 4
CELLS :: 8192
THETA :: f32(1.3)                                  // mirai's SHALLOW_THETA
DRY :: f32(1e-4)                                   // and SHALLOW_DRY
Cells :: [CELLS]f32
Case :: struct #align (4096) {                     // no two of a loop's arrays at one offset of a page
	a: Cells, _: [256]f32, b: Cells, _: [256]f32, c: Cells, _: [256]f32, out: Cells,
	n: int, dx, eps: f32,
}

// ---- mirai's: shallow_minmod and shallow_velocity verbatim, and the loop of shallow_step along one line for one quantity

shallow_minmod :: #force_inline proc "contextless" (back,middle,ahead:f32) -> f32 {
    a,b,c:=THETA*back,middle,THETA*ahead
    if a>0 && b>0 && c>0 {return min(a,b,c)}
    if a<0 && b<0 && c<0 {return max(a,b,c)}
    return 0
}

shallow_velocity :: #force_inline proc "contextless" (h,q,eps:f32) -> f32 {
    h4:=h*h*h*h
    if h4>=eps {return q/h}
    return math.SQRT_TWO*h*q/intrinsics.sqrt(h4+eps)
}

slopes_row :: #force_no_inline proc "contextless" (out,west,mine,east:[^]f32,dx:f32,n:int,$FENCE:bool) {
	for q in 0..<n { when FENCE { intrinsics.atomic_signal_fence(.Seq_Cst) }; out[q]=shallow_minmod((mine[q]-west[q])/dx,(east[q]-west[q])/(2*dx),(east[q]-mine[q])/dx) }
}
velocity_row :: #force_no_inline proc "contextless" (out,h,q:[^]f32,eps:f32,n:int,$FENCE:bool) {
	for i in 0..<n { when FENCE { intrinsics.atomic_signal_fence(.Seq_Cst) }; out[i]=shallow_velocity(h[i],q[i],eps) }
}

// ---- the forms, each over every whole row

slopes_scalar :: proc "contextless" (c: ^Case) {
	for at := 0; at + c.n <= CELLS; at += c.n { slopes_row(&c.out[at], &c.a[at], &c.b[at], &c.c[at], c.dx, c.n, true) }
}
slopes_llvm :: proc "contextless" (c: ^Case) {
	for at := 0; at + c.n <= CELLS; at += c.n { slopes_row(&c.out[at], &c.a[at], &c.b[at], &c.c[at], c.dx, c.n, false) }
}
slopes_kernel :: proc "contextless" (c: ^Case) {
	bytes :: #force_inline proc "contextless" (p: ^f32) -> [^]u8 { return ([^]u8)(p) }
	for at := 0; at + c.n <= CELLS; at += c.n {
		nvol.nvol_minmod_slopes_f32(bytes(&c.out[at]), bytes(&c.a[at]), bytes(&c.b[at]), bytes(&c.c[at]), transmute(u32)c.dx, transmute(u32)THETA, uint(c.n))
	}
}
velocity_scalar :: proc "contextless" (c: ^Case) {
	for at := 0; at + c.n <= CELLS; at += c.n { velocity_row(&c.out[at], &c.a[at], &c.b[at], c.eps, c.n, true) }
}
velocity_llvm :: proc "contextless" (c: ^Case) {
	for at := 0; at + c.n <= CELLS; at += c.n { velocity_row(&c.out[at], &c.a[at], &c.b[at], c.eps, c.n, false) }
}
velocity_kernel :: proc "contextless" (c: ^Case) {
	bytes :: #force_inline proc "contextless" (p: ^f32) -> [^]u8 { return ([^]u8)(p) }
	for at := 0; at + c.n <= CELLS; at += c.n {
		nvol.nvol_shallow_velocity_f32(bytes(&c.out[at]), bytes(&c.a[at]), bytes(&c.b[at]), transmute(u32)c.eps, uint(c.n))
	}
}

Form :: struct { path: int, run: proc "contextless" (c: ^Case) }
SLOPES := [FORMS]Form{{-1, slopes_scalar}, {-1, slopes_llvm}, {1, slopes_kernel}, {0, slopes_kernel}}
VELOCITY := [FORMS]Form{{-1, velocity_scalar}, {-1, velocity_llvm}, {1, velocity_kernel}, {0, velocity_kernel}}

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }

fill_slopes :: proc(c: ^Case, noise: bool) {
	c.dx = 0.2 / 32
	for row in 0..<CELLS / c.n {
		phase := f32(row) * 0.37
		level :: proc(x, phase: f32) -> f32 {
			return 0.015 + 2e-5 * x + 1e-3 * math.sin(0.7 * x + phase) + 5e-4 * math.sin(1.3 * x - 2 * phase) + 2e-4 * math.sin(2.1 * x + 5 * phase)
		}
		last := noise ? 0.001 * rnd() : level(-1, phase)
		here := noise ? 0.001 * rnd() : level(0, phase)
		for i in 0..<c.n {
			next := noise ? 0.001 * rnd() : level(f32(i + 1), phase)
			at := row * c.n + i
			c.a[at], c.b[at], c.c[at] = last, here, next
			if i == 0 { c.a[at] = here }                                // the ends are walls: the cell mirrored
			if i == c.n - 1 { c.c[at] = here }
			last, here = here, next
		}
	}
}
fill_velocity :: proc(c: ^Case, data: int) {
	c.eps = DRY * DRY * DRY * DRY
	for row in 0..<CELLS / c.n {
		shore := data == 1 && row % 4 == 0 ? int((rnd() + 1) / 2 * f32(c.n)) : c.n
		for i in 0..<c.n {
			at := row * c.n + i
			c.a[at], c.b[at] = 0.015 + 0.005 * rnd(), 0.001 * rnd()
			if i >= shore || data == 2 && rnd() < 2.0 / 7 - 1 { c.a[at], c.b[at] = max(0, 0.9 * DRY * rnd()), 1e-6 * rnd() }
		}
	}
}

same :: proc(a, b: ^Cells) -> bool { for x, i in a { if transmute(u32)x != transmute(u32)b[i] { return false } }; return true }
lap :: proc(c: ^Case, run: proc "contextless" (c: ^Case), n: int) -> f64 {
	t := time.tick_now()
	for _ in 0..<n { run(c) }
	return f64(time.duration_nanoseconds(time.tick_since(t))) / f64(n)
}
median :: proc(v: [ROUNDS]f64) -> f64 { v := v; slice.sort(v[:]); return v[ROUNDS / 2] }

table :: proc(c: ^Case, what: string, forms: [FORMS]Form) {
	want := new(Cells); defer free(want)
	ns: [FORMS][ROUNDS]f64
	laps: [FORMS]int
	for f, i in forms {
		nvol.nvol_test_set_avx2(f.path)
		c.out = {}
		f.run(c)
		if i == 0 { want^ = c.out } else if !same(want, &c.out) { fmt.println("DIFFERS", what, c.n, f.path) }
		laps[i] = max(1, int(2e6 / lap(c, f.run, 16)))
	}
	for r in 0..<ROUNDS { for f, i in forms {
		nvol.nvol_test_set_avx2(f.path)
		best := max(f64)
		for _ in 0..<5 { best = min(best, lap(c, f.run, laps[i])) }
		ns[i][r] = best / f64(CELLS / c.n * c.n)
	} }
	fmt.printf("| %s | %d |", what, c.n)
	for i in 0..<FORMS {
		fmt.printf(" %.3f (%.3f-%.3f)", median(ns[i]), slice.min(ns[i][:]), slice.max(ns[i][:]))
		if i > 0 {
			gain: [ROUNDS]f64
			for r in 0..<ROUNDS { gain[r] = ns[0][r] / ns[i][r] }
			fmt.printf(", %.2f×", median(gain))
		}
		fmt.printf(" |")
	}
	fmt.println()
}

main :: proc() {
	c := new(Case)
	SIZES := [?]int{1, 3, 4, 7, 8, 13, 16, 32, 64, 256}
	fmt.println("ns a cell: the median of", ROUNDS, "rounds (their range), and the gain over the scalar, the median of the rounds'")
	fmt.println("\n| slopes | n | scalar | the same, by LLVM | the kernel, AVX2 | the kernel, SSE2 |\n|---|---|---|---|---|---|")
	for what, k in ([]string{"waves", "noise"}) { for n in SIZES { c.n = n; fill_slopes(c, k == 1); table(c, what, SLOPES) } }
	fmt.println("\n| velocities | n | scalar | the same, by LLVM | the kernel, AVX2 | the kernel, SSE2 |\n|---|---|---|---|---|---|")
	for what, k in ([]string{"deep", "shore", "scattered"}) { for n in SIZES { c.n = n; fill_velocity(c, k); table(c, what, VELOCITY) } }
}
