// O10 of phase O (docs/PENDING.md): the kernel nvol_biquad8_f32 (nvol/kernels/biquad8.py) against the loop it replaces,
// mirai's eq_stages (audio/direct.odin), copied here, which runs one cascade after another. Eight cascades of the 3, 4 and 5
// stages its clients have, over a whole chunk of 256 frames and short ones; and other counts of stages. The prototype that
// chose the design is in harness/odin/gallerybench.
// The forms, all of eight cascades over `frames` samples each:
//   scalar     eq_stages on each line
//   kernel     the kernel alone, the samples already in rows of 8
//   packed     nvol_transpose_f32, the kernel, nvol_transpose_f32, from lines `frames` apart and back to them
//   apart      the same from lines 256 apart, as the scratch of mirai's network holds them: it transposes all 256 columns
//   strided    from the same lines and back with nvol_transpose_strided_f32, which moves the chunk's columns alone
// Each form is checked against the scalar's bits before it is timed. Run:
//   odin run harness/odin/biquadbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. Every call starts by
// copying its samples in again, for the filters would fade them; that copy is timed alone and taken off. The table gives
// the median of the rounds and their range.
// The second table is of samples and states that are subnormal, in x86's default mode and with FTZ and DAZ set. The third
// is of where the arrays lie: off the 32 bytes of a vector, and coeffs and state at one offset from a page of 4 KiB, where
// the CPU takes a load of the one for a load of what it has just stored in the other.
package biquadbench

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:simd/x86"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

ROUNDS :: 5
FRAMES :: 256
MOST :: 8                                          // stages; mirai's EQ_STAGES is 5
Biquad :: struct { b0, b1, b2, a1, a2: f32 }
Biquad_State :: struct { z1, z2: f32 }

Bank :: struct #align (64) {                       // and every array in it but the lines of `apart`
	source, lines: [8 * FRAMES]f32,                // eight lines, `frames` apart, or FRAMES apart for `apart` and `strided`
	filters: [8][MOST]Biquad, states, states0: [8][MOST]Biquad_State,
	source_rows, rows: [8 * FRAMES]f32,
	coeffs: [MOST][5][8]f32, state, state0: [MOST][2][8]f32,
	stages, frames: int,
	reset: bool,                                   // the state put back each call: a decay would end
}

eq_stages :: proc "contextless" (filters: ^[$M]Biquad, states: ^[M]Biquad_State, samples: []f32, $N: int) #no_bounds_check {
	f, s := filters^, states^
	for &x in samples {
		#unroll for k in 0..<N {
			y := f[k].b0 * x + s[k].z1
			s[k].z1 = f[k].b1 * x - f[k].a1 * y + s[k].z2
			s[k].z2 = f[k].b2 * x - f[k].a2 * y
			x = y
		}
	}
	states^ = s
}
// mirai's eq_run: its arrays hold 5 stages; the counts it does not have are here for the second table
eq_run :: proc "contextless" (filters: ^[MOST]Biquad, states: ^[MOST]Biquad_State, samples: []f32, count: int) {
	five, five_states := (^[5]Biquad)(filters), (^[5]Biquad_State)(states)
	switch count {
	case 1: eq_stages(five, five_states, samples, 1)
	case 2: eq_stages(five, five_states, samples, 2)
	case 4: eq_stages(five, five_states, samples, 4)
	case 5: eq_stages(five, five_states, samples, 5)
	case 6: eq_stages(filters, states, samples, 6)
	case 7: eq_stages(filters, states, samples, 7)
	case 8: eq_stages(filters, states, samples, 8)
	case:   eq_stages(five, five_states, samples, 3)
	}
}

bytes :: #force_inline proc "contextless" (p: rawptr) -> [^]u8 { return ([^]u8)(p) }
refill :: #force_inline proc "contextless" (b: ^Bank, stride: int) {
	if stride == FRAMES && b.frames < FRAMES {
		for f in 0..<8 { intrinsics.mem_copy_non_overlapping(&b.lines[f * stride], &b.source[f * b.frames], 4 * b.frames) }
	} else { intrinsics.mem_copy_non_overlapping(&b.lines, &b.source, 32 * b.frames) }
	if b.reset { b.states = b.states0; b.state = b.state0 }
}
refill_rows :: #force_inline proc "contextless" (b: ^Bank) {
	intrinsics.mem_copy_non_overlapping(&b.rows, &b.source_rows, 32 * b.frames)
	if b.reset { b.states = b.states0; b.state = b.state0 }
}
@(optimization_mode = "none") touch :: proc "contextless" (b: ^Bank) {}

run_scalar :: proc(b: ^Bank) {
	refill(b, b.frames)
	for f in 0..<8 { eq_run(&b.filters[f], &b.states[f], b.lines[f * b.frames:][:b.frames], b.stages) }
}
run_kernel :: proc(b: ^Bank) {
	refill_rows(b)
	nvol.nvol_biquad8_f32(bytes(&b.rows), bytes(&b.coeffs), bytes(&b.state), uint(b.stages), uint(b.frames))
}
through :: #force_inline proc(b: ^Bank, stride: int) {
	refill(b, stride)
	nvol.nvol_transpose_f32(bytes(&b.rows), bytes(&b.lines), uint(stride), 8)
	nvol.nvol_biquad8_f32(bytes(&b.rows), bytes(&b.coeffs), bytes(&b.state), uint(b.stages), uint(b.frames))
	nvol.nvol_transpose_f32(bytes(&b.lines), bytes(&b.rows), 8, uint(stride))
}
run_packed :: proc(b: ^Bank) { through(b, b.frames) }
run_apart :: proc(b: ^Bank) { through(b, FRAMES) }
run_strided :: proc(b: ^Bank) {
	refill(b, FRAMES)
	nvol.nvol_transpose_strided_f32(bytes(&b.rows), 8, bytes(&b.lines), FRAMES, uint(b.frames), 8)
	nvol.nvol_biquad8_f32(bytes(&b.rows), bytes(&b.coeffs), bytes(&b.state), uint(b.stages), uint(b.frames))
	nvol.nvol_transpose_strided_f32(bytes(&b.lines), FRAMES, bytes(&b.rows), 8, 8, uint(b.frames))
}

Form :: struct { name: string, path: int, run: proc(b: ^Bank), copy: proc(b: ^Bank) }
FORMS := [?]Form{
	{"scalar", -1, run_scalar, proc(b: ^Bank) { refill(b, b.frames); touch(b) }},
	{"kernel, AVX2", 1, run_kernel, proc(b: ^Bank) { refill_rows(b); touch(b) }},
	{"packed, AVX2", 1, run_packed, proc(b: ^Bank) { refill(b, b.frames); touch(b) }},
	{"apart, AVX2", 1, run_apart, proc(b: ^Bank) { refill(b, FRAMES); touch(b) }},
	{"strided, AVX2", 1, run_strided, proc(b: ^Bank) { refill(b, FRAMES); touch(b) }},
	{"kernel, SSE2", 0, run_kernel, proc(b: ^Bank) { refill_rows(b); touch(b) }},
	{"packed, SSE2", 0, run_packed, proc(b: ^Bank) { refill(b, b.frames); touch(b) }},
	{"apart, SSE2", 0, run_apart, proc(b: ^Bank) { refill(b, FRAMES); touch(b) }},
	{"strided, SSE2", 0, run_strided, proc(b: ^Bank) { refill(b, FRAMES); touch(b) }},
}

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }

// Samples of `scale` in the filters of the mask, of 1 in the others.
fill :: proc(b: ^Bank, stages, frames: int, scale: f32, which: u8) {
	b^ = {stages = stages, frames = frames}
	for f in 0..<8 {
		s := scale if which & (1 << uint(f)) != 0 else 1
		for t in 0..<frames { b.source[f * frames + t] = rnd() * s; b.source_rows[8 * t + f] = b.source[f * frames + t] }
		for k in 0..<MOST {
			// a peak of the Audio EQ Cookbook: stable, close to 1
			w, q, a := 2 * math.PI * (0.01 + 0.02 * f64(f + 3 * (k % 5))), 0.8, math.pow(f64(10), (f64(f % 5) - 2.5) / 40)
			alpha := math.sin(w) / (2 * q); n := 1 + alpha / a
			b.filters[f][k] = {f32((1 + alpha * a) / n), f32(-2 * math.cos(w) / n), f32((1 - alpha * a) / n), f32(-2 * math.cos(w) / n), f32((1 - alpha / a) / n)}
			b.states[f][k] = {rnd() * s, rnd() * s}
			for c, i in transmute([5]f32)b.filters[f][k] { b.coeffs[k][i][f] = c }
			b.state[k][0][f], b.state[k][1][f] = b.states[f][k].z1, b.states[f][k].z2
		}
	}
	b.states0, b.state0 = b.states, b.state
}

// Whether form i gives the scalar's bits, over two chunks.
same :: proc(start: ^Bank, i: int) -> bool {
	want, got := new_clone(start^, context.temp_allocator), new_clone(start^, context.temp_allocator)
	nvol.nvol_test_set_avx2(FORMS[i].path)
	for _ in 0..<2 { run_scalar(want); FORMS[i].run(got) }
	n := start.frames
	for f in 0..<8 {
		for t in 0..<n {
			x := got.rows[8 * t + f]
			if FORMS[i].run != run_kernel { x = got.lines[f * (FRAMES if FORMS[i].run == run_apart || FORMS[i].run == run_strided else n) + t] }
			if transmute(u32)x != transmute(u32)want.lines[f * n + t] { return false }
		}
		for k in 0..<start.stages {
			z := want.states[f][k]
			if i == 0 { continue }
			if transmute(u32)got.state[k][0][f] != transmute(u32)z.z1 || transmute(u32)got.state[k][1][f] != transmute(u32)z.z2 { return false }
		}
	}
	return true
}

lap :: proc(b: ^Bank, run: proc(b: ^Bank), n: int) -> f64 {
	t := time.tick_now()
	for _ in 0..<n { run(b) }
	return f64(time.duration_nanoseconds(time.tick_since(t))) / f64(n)
}
median :: proc(v: [ROUNDS]f64) -> f64 { v := v; slice.sort(v[:]); return v[ROUNDS / 2] }

measure :: proc(b: ^Bank, forms: []int) -> (ns: [len(FORMS)][ROUNDS]f64) {
	laps: [len(FORMS)]int
	for i in forms { if !same(b, i) { fmt.println(FORMS[i].name, "DIFFERS at", b.stages, b.frames) } }      // before any lap moves the states
	for i in forms {
		nvol.nvol_test_set_avx2(FORMS[i].path)
		laps[i] = max(1, int(2e6 / max(1, lap(b, FORMS[i].run, 16))))
	}
	for r in 0..<ROUNDS { for i in forms {
		nvol.nvol_test_set_avx2(FORMS[i].path)
		best, copies := max(f64), max(f64)
		for _ in 0..<5 {
			best = min(best, lap(b, FORMS[i].run, laps[i]))
			copies = min(copies, lap(b, FORMS[i].copy, laps[i]))
		}
		ns[i][r] = best - copies
	} }
	return
}

table :: proc(b: ^Bank, forms: []int) {
	ns := measure(b, forms)
	fmt.printf("| %d | %d |", b.stages, b.frames)
	for i in forms {
		least, most := slice.min(ns[i][:]), slice.max(ns[i][:])
		fmt.printf(" %.0f (%.0f-%.0f)", median(ns[i]), least, most)
		if i > 0 {
			gain: [ROUNDS]f64
			for r in 0..<ROUNDS { gain[r] = ns[0][r] / ns[i][r] }
			fmt.printf(", %.2f×", median(gain))
		}
		fmt.printf(" |")
	}
	fmt.println()
	free_all(context.temp_allocator)
}

// The kernel alone with x, coeffs and state so many bytes past a page's start.
places :: proc(b: ^Bank) {
	Page :: struct #align (4096) { bytes: [4][4096]u8 }
	Place :: struct { name: string, at: [3]int }
	PLACES := [?]Place{
		{"aligned to 32, no two at one offset", {0, 1024, 2560}}, {"the same, x 16 bytes off", {16, 1024, 2560}}, {"the same, coeffs 16 off", {0, 1040, 2560}},
		{"the same, state 16 off", {0, 1024, 2576}}, {"the same, all three 16 off", {16, 1040, 2576}}, {"the same, all three 4 off", {4, 1028, 2564}},
		{"coeffs and state at one offset, aligned", {0, 1024, 1024}}, {"coeffs and state at one offset, 16 off", {16, 1040, 1040}},
	}
	p := new([3]Page)
	fmt.println("\nns a call of the kernel, 256 frames, by where x, coeffs and state lie: the median of", ROUNDS, "rounds (their range)")
	fmt.println("| arrays | 3 stages, AVX2 | 4, AVX2 | 5, AVX2 | 3 stages, SSE2 | 4, SSE2 | 5, SSE2 |")
	ns: [len(PLACES)][6][ROUNDS]f64
	for r in 0..<ROUNDS { for place, i in PLACES { for k in 0..<6 {
		fill(b, 3 + k % 3, FRAMES, 1, 0)
		x, coeffs, state := &p[0].bytes[0][place.at[0]], &p[1].bytes[0][place.at[1]], &p[2].bytes[0][place.at[2]]
		intrinsics.mem_copy(coeffs, &b.coeffs, size_of(b.coeffs)); intrinsics.mem_copy(state, &b.state, size_of(b.state))
		nvol.nvol_test_set_avx2(1 if k < 3 else 0)
		best, copies := max(f64), max(f64)
		for _ in 0..<5 {
			t := time.tick_now()
			for _ in 0..<1000 {
				intrinsics.mem_copy_non_overlapping(x, &b.source_rows, 32 * FRAMES)
				nvol.nvol_biquad8_f32(x, coeffs, state, uint(b.stages), FRAMES)
			}
			best = min(best, f64(time.duration_nanoseconds(time.tick_since(t))) / 1000)
			t = time.tick_now()
			for _ in 0..<1000 { intrinsics.mem_copy_non_overlapping(x, &b.source_rows, 32 * FRAMES); touch(b) }
			copies = min(copies, f64(time.duration_nanoseconds(time.tick_since(t))) / 1000)
		}
		ns[i][k][r] = best - copies
	} } }
	for place, i in PLACES {
		fmt.printf("| %s |", place.name)
		for k in 0..<6 { fmt.printf(" %.0f (%.0f-%.0f) |", median(ns[i][k]), slice.min(ns[i][k][:]), slice.max(ns[i][k][:])) }
		fmt.println()
	}
}

// FTZ and DAZ, as mirai's mixer sets them around its audio
@(enable_target_feature = "sse")
flush_subnormals :: #force_no_inline proc "contextless" (on: bool) {
	FLUSH :: u32(1 << 6 | 1 << 15)
	x86._mm_setcsr(x86._mm_getcsr() | FLUSH if on else x86._mm_getcsr() &~ FLUSH)
}

main :: proc() {
	b := new(Bank)
	fmt.println("ns a call, eight cascades: the median of", ROUNDS, "rounds (their range), and the gain over the scalar, the median of the rounds'")
	fmt.printf("| stages | frames |"); for f in FORMS { fmt.printf(" %s |", f.name) }; fmt.println()
	for stages in ([]int{3, 4, 5}) { for frames in ([]int{1, 2, 4, 8, 16, 32, 64, 256}) { fill(b, stages, frames, 1, 0); table(b, {0, 1, 2, 3, 4, 5, 6, 7, 8}) } }
	for stages in ([]int{1, 2, 6, 7, 8}) { fill(b, stages, FRAMES, 1, 0); table(b, {0, 1, 2, 3, 4, 5, 6, 7, 8}) }
	fmt.println("\nsubnormal samples and states, 256 frames: in no filter, in one, in all; then with FTZ and DAZ")
	for flush in ([]bool{false, true}) { for which in ([]u8{0, 1, 0xFF}) {
		flush_subnormals(flush)
		fmt.printf("%s, %d of 8: ", "FTZ and DAZ" if flush else "default", intrinsics.count_ones(which))
		fill(b, 3, FRAMES, 1e-40, which)
		b.reset = true
		table(b, {0, 1, 5})
	} }
	flush_subnormals(false)
	places(b)
}
