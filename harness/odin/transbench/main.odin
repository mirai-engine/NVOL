// O5 of phase O (docs/PENDING.md): the kernel nvol_transpose_f32 (nvol/kernels/transpose.py) against the two loops a
// caller would write: a plain one, and one in square blocks, the best of four sizes for each shape. The shapes are those
// of its clients (O6: 8 sequences of 512 f32, and back to 8 of 512 or to 8 spectra of 257 complex values; O10: 8 and 16
// lines of 256 frames; O2: 128 transforms of 128), larger ones that leave the L1, the L2 and the L3, sides that are no
// power of two, and the small and ragged ones where it gains least or loses. The prototype that chose the design is in
// harness/odin/obench.
// Each form is checked against the plain loop's words before it is timed. Run:
//   odin run harness/odin/transbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. The table gives the
// median of the rounds and their range.
package transbench

import "core:fmt"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

ROUNDS :: 5
Case :: struct { w, h: int, src, out: []f32 }

plain :: proc(c: ^Case) #no_bounds_check {
	out, src, w, h := raw_data(c.out), raw_data(c.src), c.w, c.h
	for y in 0..<h { for x in 0..<w { out[x * h + y] = src[y * w + x] } }
}
blocked :: proc(c: ^Case, $B: int) #no_bounds_check {
	out, src, w, h := raw_data(c.out), raw_data(c.src), c.w, c.h
	for y0 := 0; y0 < h; y0 += B { for x0 := 0; x0 < w; x0 += B {
		for y in y0..<min(y0 + B, h) { for x in x0..<min(x0 + B, w) { out[x * h + y] = src[y * w + x] } }
	} }
}
kernel :: proc(c: ^Case) { nvol.nvol_transpose_f32(([^]u8)(raw_data(c.out)), ([^]u8)(raw_data(c.src)), uint(c.w), uint(c.h)) }

Form :: struct { name: string, path: int, run: proc(c: ^Case) }
FORMS := [?]Form{
	{"plain", -1, plain},
	{"blocks of 8", -1, proc(c: ^Case) { blocked(c, 8) }},
	{"blocks of 16", -1, proc(c: ^Case) { blocked(c, 16) }},
	{"blocks of 32", -1, proc(c: ^Case) { blocked(c, 32) }},
	{"blocks of 64", -1, proc(c: ^Case) { blocked(c, 64) }},
	{"kernel, AVX2", 1, kernel},
	{"kernel, SSE2", 0, kernel},
}
SHAPES := [][2]int{
	{512, 8}, {8, 512}, {8, 514}, {256, 8}, {8, 256}, {256, 16}, {16, 256}, {256, 128}, {128, 256},          // the clients'
	{128, 128}, {256, 256}, {512, 512}, {2048, 2048}, {250, 250}, {500, 500}, {2000, 2000}, {4096, 64}, {64, 4096},
	{1, 1}, {2, 2}, {3, 3}, {4, 4}, {5, 5}, {7, 7}, {8, 8}, {9, 9}, {12, 12}, {15, 15}, {256, 1}, {256, 3}, {3, 256}, {256, 9}, {256, 15}, {257, 8}, {441, 8}, {8, 441},
}

main :: proc() {
	most := 0
	for s in SHAPES { most = max(most, s[0] * s[1]) }
	src, out, want := make([]f32, most), make([]f32, most), make([]f32, most)
	rng: u64 = 0x2545F4914F6CDD1D
	for &x in src { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; x = f32(rng % 20001) / 10000 - 1 }
	fmt.println("ns a value, the median of", ROUNDS, "rounds (their range); the kernel's gain over the plain loop and over the best blocks, the median of the rounds'")
	for s in SHAPES {
		n := s[0] * s[1]
		c := Case{s[0], s[1], src[:n], out[:n]}
		plain(&c); copy(want, c.out)
		laps: [len(FORMS)]int
		for f, i in FORMS {
			slice.fill(c.out, 7)
			nvol.nvol_test_set_avx2(f.path); f.run(&c)
			for x, k in c.out { if transmute(u32)x != transmute(u32)want[k] { fmt.println(f.name, "DIFFERS at", s, k); return } }
			t := time.tick_now(); for _ in 0..<16 { f.run(&c) }
			laps[i] = max(1, int(2e6 * 16 / max(1, f64(time.duration_nanoseconds(time.tick_since(t))))))
		}
		ns: [len(FORMS)][ROUNDS]f64
		for r in 0..<ROUNDS { for f, i in FORMS {
			nvol.nvol_test_set_avx2(f.path)
			best := max(f64)
			for _ in 0..<5 {
				t := time.tick_now()
				for _ in 0..<laps[i] { f.run(&c) }
				best = min(best, f64(time.duration_nanoseconds(time.tick_since(t))) / f64(laps[i]))
			}
			ns[i][r] = best / f64(n)
		} }
		median :: proc(v: [ROUNDS]f64) -> f64 { v := v; slice.sort(v[:]); return v[ROUNDS / 2] }
		block := 1
		for i in 2..=4 { if median(ns[i]) < median(ns[block]) { block = i } }
		cell :: proc(v: [ROUNDS]f64) -> string {
			least, most := v[0], v[0]
			for x in v { least, most = min(least, x), max(most, x) }
			return fmt.tprintf("%.3f (%.3f-%.3f)", median(v), least, most)
		}
		fmt.printf("| %d x %d | %s | %s, %s |", s[0], s[1], cell(ns[0]), cell(ns[block]), FORMS[block].name[10:])
		for i in 5..=6 {
			a, b: [ROUNDS]f64
			for r in 0..<ROUNDS { a[r], b[r] = ns[0][r] / ns[i][r], ns[block][r] / ns[i][r] }
			fmt.printf(" %s, %.2f×, %.2f× |", cell(ns[i]), median(a), median(b))
		}
		fmt.println()
		free_all(context.temp_allocator)
	}
}
