// O11 of phase O (docs/PENDING.md): the kernel nvol_mollify27_row_f32 (nvol/kernels/mollify27.py) against the loop it
// replaces, mirai's vof_mollify (plugins/physics/runtime/sim/fluid_vof_forces.odin), copied here with its arrays and its
// strides. The grid is a cylinder of cells with a tilted surface, from 8 to 32 cells across, the range mirai allows (24 is its
// default); 3 and 5 are rows shorter than a vector, which it never has. The prototype that chose the design is in harness/odin/gallerybench.
// Each form is checked against the scalar's bits before it is timed. Run:
//   odin run harness/odin/mollbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. The table gives the
// median of the rounds and their range.
package mollbench

import "core:fmt"
import "core:mem"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

CELLS, HEIGHT :: 32, 64                            // mirai's VOF_CELLS and VOF_HEIGHT
P :: CELLS + 2                                     // padded with a wall on every side
SY, SZ :: P, P * (HEIGHT + 2)
ROUNDS :: 5

Grid :: struct {
	n, m, rows: int,
	f, x: [CELLS * HEIGHT * CELLS]f32,            // mirai's arrays: the fraction of each cell, and c~
	solid: [CELLS * HEIGHT * CELLS]u8,
	pf: [SZ * P]f32, ps: [SZ * P]u32,             // the kernel's, padded
	near: [CELLS * HEIGHT * CELLS]u8,
}

vof_cell :: #force_inline proc "contextless" (i, j, k: int) -> int { return (k * HEIGHT + j) * CELLS + i }
padded :: #force_inline proc "contextless" (i, j, k: int) -> int { return (k + 1) * SZ + (j + 1) * SY + i + 1 }
vof_solid :: #force_inline proc "contextless" (g: ^Grid, i, j, k: int) -> bool {
	return i < 0 || j < 0 || k < 0 || i >= g.n || j >= g.m || k >= g.n || g.solid[vof_cell(i, j, k)] != 0
}

scalar :: proc "contextless" (g: ^Grid) #no_bounds_check {
	at :: #force_inline proc "contextless" (g: ^Grid, i, j, k, di, dj, dk: int) -> f32 {
		for d in ([4][3]int{{di, dj, dk}, {0, dj, dk}, {di, dj, 0}, {0, dj, 0}}) {
			if !vof_solid(g, i + d.x, j + d.y, k + d.z) { return g.f[vof_cell(i + d.x, j + d.y, k + d.z)] }
		}
		return g.f[vof_cell(i, j, k)]
	}
	for k in 0..<g.n { for j in 0..<g.rows { for i in 0..<g.n {
		c := vof_cell(i, j, k)
		if g.solid[c] != 0 { g.x[c] = 0; continue }
		sum := f32(0)
		for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 {
			weight := f32((2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk)))
			sum += weight * at(g, i, j, k, di, dj, dk)
		} } }
		g.x[c] = sum / 64
	} } }
}

// the same loop on the kernel's padded arrays, where a wall needs no test of the borders: what the layout gives alone
scalar_padded :: proc "contextless" (g: ^Grid) #no_bounds_check {
	at :: #force_inline proc "contextless" (g: ^Grid, c, di, dj, dk: int) -> f32 #no_bounds_check {
		for d in ([4][3]int{{di, dj, dk}, {0, dj, dk}, {di, dj, 0}, {0, dj, 0}}) {
			o := c + d.x + d.y * SY + d.z * SZ
			if g.ps[o] == 0 { return g.pf[o] }
		}
		return g.pf[c]
	}
	for k in 0..<g.n { for j in 0..<g.rows { for i in 0..<g.n {
		c, p := vof_cell(i, j, k), padded(i, j, k)
		if g.ps[p] != 0 { g.x[c] = 0; continue }
		sum := f32(0)
		for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 {
			weight := f32((2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk)))
			sum += weight * at(g, p, di, dj, dk)
		} } }
		g.x[c] = sum / 64
	} } }
}

kernel :: proc "contextless" (g: ^Grid) #no_bounds_check {
	for k in 0..<g.n { for j in 0..<g.rows {
		c, p := vof_cell(0, j, k), padded(0, j, k)
		nvol.nvol_mollify27_row_f32(([^]u8)(&g.x[c]), ([^]u8)(&g.pf[p]), ([^]u8)(&g.ps[p]), &g.near[c], SY, SZ, uint(g.n))
	} }
}
avx2 :: proc "contextless" (g: ^Grid) { nvol.nvol_test_set_avx2(1); kernel(g) }
sse2 :: proc "contextless" (g: ^Grid) { nvol.nvol_test_set_avx2(0); kernel(g) }
// f comes from mirai's array, a row at a time: what a caller that keeps its layout pays. The row over the last is read too
copied :: proc "contextless" (g: ^Grid) #no_bounds_check {
	for k in 0..<g.n { for j in 0..<min(g.rows + 1, g.m) { mem.copy_non_overlapping(&g.pf[padded(0, j, k)], &g.f[vof_cell(0, j, k)], 4 * g.n) } }
	avx2(g)
}

make_grid :: proc(g: ^Grid, n: int) -> (inside, clear: int) {
	rng: u64 = 0x2545F4914F6CDD1D
	g^ = {}
	g.n, g.m = n, 2 * n
	g.rows = 15 * n / 16
	g.ps = max(u32)
	level := f32(g.rows) - 3                      // mirai steps three rows over the highest liquid
	for k in 0..<n { for j in 0..<g.m { for i in 0..<n {
		c := vof_cell(i, j, k)
		x, z := f32(i) + 0.5 - f32(n) / 2, f32(k) + 0.5 - f32(n) / 2
		if x * x + z * z > f32(n * n) / 4 { g.solid[c] = 1; continue }
		rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17
		g.f[c] = clamp(level - 0.15 * (f32(n) / 2 - x) - f32(j), 0, 1) * (1 - 0.01 * f32(rng % 1000) / 1000)
		p := padded(i, j, k)
		g.pf[p], g.ps[p] = g.f[c], 0
	} } }
	for k in 0..<n { for j in 0..<g.rows { for i in 0..<n {
		c := vof_cell(i, j, k)
		for dk in -1..=1 { for dj in -1..=1 { for di in -1..=1 { if vof_solid(g, i + di, j + dj, k + dk) { g.near[c] = 1 } } } }
		if g.solid[c] == 0 { inside += 1; if g.near[c] == 0 { clear += 1 } }
	} } }
	return
}

main :: proc() {
	Form :: struct { name: string, run: proc "contextless" (g: ^Grid) }
	forms := []Form{{"mirai's loop", scalar}, {"the same, padded arrays", scalar_padded}, {"kernel, AVX2", avx2}, {"kernel, AVX2, f copied first", copied}, {"kernel, SSE2", sse2}}
	g := new(Grid)
	fmt.println("ns a cell inside, the median of", ROUNDS, "rounds (their range), and the gain (the least and the most of a round)")
	for n in ([]int{3, 5, 8, 9, 12, 15, 16, 20, 24, 28, 31, 32}) {
		inside, clear := make_grid(g, n)
		scalar(g)
		want := slice.clone(g.x[:])
		laps: [5]int
		for f, x in forms {
			g.x = 0
			f.run(g)
			for c in 0..<len(want) { if transmute(u32)g.x[c] != transmute(u32)want[c] { fmt.println(f.name, "DIFFERS at", n, c); return } }
			t := time.tick_now(); f.run(g)
			laps[x] = max(1, int(2e6 / max(1, f64(time.duration_nanoseconds(time.tick_since(t))))))
		}
		ns: [5][ROUNDS]f64
		for r in 0..<ROUNDS { for f, x in forms {
			best := max(f64)
			for _ in 0..<5 {
				t := time.tick_now()
				for _ in 0..<laps[x] { f.run(g) }
				best = min(best, f64(time.duration_nanoseconds(time.tick_since(t))) / f64(laps[x]))
			}
			ns[x][r] = best / f64(inside)
		} }
		fmt.printfln("%d x %d x %d: %d cells inside, %d with no wall near", n, g.rows, n, inside, clear)
		for f, x in forms {
			gain, sorted: [ROUNDS]f64
			for r in 0..<ROUNDS { gain[r], sorted[r] = ns[0][r] / ns[x][r], ns[x][r] }
			slice.sort(gain[:]); slice.sort(sorted[:])
			fmt.printfln("  %-30s %7.2f (%.2f-%.2f)  %.2fx (%.2f-%.2f)", f.name, sorted[ROUNDS / 2], sorted[0], sorted[ROUNDS - 1], gain[ROUNDS / 2], gain[0], gain[ROUNDS - 1])
		}
	}
}
