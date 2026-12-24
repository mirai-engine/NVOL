// O9 of phase O (docs/PENDING.md): the kernel nvol_fwht16_f32 (nvol/kernels/fwht16.py) against mirai's hadamard
// (audio/reverb_network.odin), copied here in its two versions: the loop it had, and the straight code it has. Three tables:
//   one          a transform in place, each of the result of the last, as the kernel's prototypes were timed
//   the network  mirai's loop over a chunk of 256 samples: 16 lines gathered into an array, two outputs, the transform, and
//                16 values written on: where the client would call it, once a sample
//   rows         n vectors in one call, from one array to another; the scalar versions one after another
// Each form is checked against the first's bits before it is timed. Run:
//   odin run harness/odin/fwhtbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. The tables give the
// median of the rounds and their range, and the gain over the first form, the median of the rounds'.
package fwhtbench

import "core:fmt"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

ROUNDS :: 5
LINES, FRAMES, MOST :: 16, 256, 1024
Vector :: [LINES]f32

Case :: struct #align (4096) {                     // no two arrays at one offset of a page
	x: [MOST]Vector, _: [256]f32, out: [MOST]Vector, _: [512]f32,
	scratch: [LINES][FRAMES]f32, _: [128]f32, rings: [LINES][FRAMES]f32, _: [128]f32,
	input, wet: [2 * FRAMES]f32, loudest: f32, s: Vector, n: int,
}

// ---- mirai's two versions, verbatim but for the name of the size

old_loop :: #force_inline proc "contextless" (s:^Vector) {
    for half:=1;half<16;half*=2 {
        for i in 0..<16 {
            if i&half!=0 {continue}
            a,b:=s[i],s[i+half]
            s[i],s[i+half]=a+b,a-b
        }
    }
    for &x in s {x*=0.25}
}
straight :: #force_inline proc "contextless" (s:^Vector) {
    v:=s^
    #unroll for i in 0..<8 {a,b:=v[2*i],v[2*i+1];v[2*i],v[2*i+1]=a+b,a-b}
    #unroll for i in 0..<4 {#unroll for j in 0..<2 {a,b:=v[4*i+j],v[4*i+j+2];v[4*i+j],v[4*i+j+2]=a+b,a-b}}
    #unroll for i in 0..<2 {#unroll for j in 0..<4 {a,b:=v[8*i+j],v[8*i+j+4];v[8*i+j],v[8*i+j+4]=a+b,a-b}}
    #unroll for j in 0..<8 {a,b:=v[j],v[j+8];v[j],v[j+8]=a+b,a-b}
    #unroll for i in 0..<16 {v[i]*=0.25}
    s^=v
}
kernel :: #force_inline proc "contextless" (s: ^Vector) { p := ([^]u8)(s); nvol.nvol_fwht16_f32(p, p, 1) }

// ---- the forms

one :: #force_inline proc "contextless" (c: ^Case, transform: proc "contextless" (s: ^Vector)) {
	for _ in 0..<c.n { transform(&c.s) }
}
one_old :: #force_no_inline proc "contextless" (c: ^Case) { one(c, old_loop) }
one_straight :: #force_no_inline proc "contextless" (c: ^Case) { one(c, straight) }
one_kernel :: #force_no_inline proc "contextless" (c: ^Case) { one(c, kernel) }

@(rodata) TAPS := [3][LINES]i8{
    {1,-1,1,-1,1,-1,1,-1,1,-1,1,-1,1,-1,1,-1},
    {1,1,-1,-1,1,1,-1,-1,1,1,-1,-1,1,1,-1,-1},
    {1,1,1,1,-1,-1,-1,-1,-1,-1,-1,-1,1,1,1,1},
}
// The loop over the samples of mirai's network_run: the rings start at 0 and the gains stay, the rest is its code.
network :: #force_inline proc "contextless" (c: ^Case, transform: proc "contextless" (s: ^Vector)) #no_bounds_check {
    loudest:f32
    for k in 0..<FRAMES {
        x:=0.5*(c.input[k*2]+c.input[k*2+1])
        if !(abs(x)<=max(f32)) {x=0}
        s:Vector
        for i in 0..<LINES {s[i]=c.scratch[i][k]}
        left,right:f32
        for i in 0..<LINES {
            left+=s[i] if TAPS[0][i]>0 else -s[i]
            right+=s[i] if TAPS[1][i]>0 else -s[i]
        }
        transform(&s)
        for i in 0..<LINES {
            v:=s[i]+(x if TAPS[2][i]>0 else -x)*0.25
            c.rings[i][k]=v
            loudest=max(loudest,abs(v))
        }
        mid,side:=0.5*(left+right),0.5*(left-right)
        c.wet[k*2]=mid+side
        c.wet[k*2+1]=mid-side
    }
    c.loudest=loudest
}
network_old :: #force_no_inline proc "contextless" (c: ^Case) { network(c, old_loop) }
network_straight :: #force_no_inline proc "contextless" (c: ^Case) { network(c, straight) }
network_kernel :: #force_no_inline proc "contextless" (c: ^Case) { network(c, kernel) }
network_none :: #force_no_inline proc "contextless" (c: ^Case) { network(c, proc "contextless" (s: ^Vector) {}) }

rows_old :: #force_no_inline proc "contextless" (c: ^Case) #no_bounds_check { for i in 0..<c.n { v := c.x[i]; old_loop(&v); c.out[i] = v } }
rows_straight :: #force_no_inline proc "contextless" (c: ^Case) #no_bounds_check { for i in 0..<c.n { v := c.x[i]; straight(&v); c.out[i] = v } }
rows_kernel :: #force_no_inline proc "contextless" (c: ^Case) { nvol.nvol_fwht16_f32(([^]u8)(&c.out), ([^]u8)(&c.x), uint(c.n)) }

Form :: struct { name: string, path: int, run: proc "contextless" (c: ^Case) }
ONE := [?]Form{{"mirai's old loop", -1, one_old}, {"mirai's straight code", -1, one_straight}, {"the kernel, AVX2", 1, one_kernel}, {"the kernel, SSE2", 0, one_kernel}}
NETWORK := [?]Form{{"mirai's old loop", -1, network_old}, {"mirai's straight code", -1, network_straight}, {"the kernel, AVX2", 1, network_kernel},
	{"the kernel, SSE2", 0, network_kernel}, {"no transform", -1, network_none}}
ROWS := [?]Form{{"mirai's old loop", -1, rows_old}, {"mirai's straight code", -1, rows_straight}, {"the kernel, AVX2", 1, rows_kernel}, {"the kernel, SSE2", 0, rows_kernel}}

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }
fill :: proc(c: ^Case, n: int) {
	c^ = {n = n}
	for &v in c.x { for &x in v { x = rnd() } }
	for &line in c.scratch { for &x in line { x = rnd() } }
	for &x in c.input { x = rnd() }
	for &x in c.s { x = rnd() }
}

lap :: proc(c: ^Case, run: proc "contextless" (c: ^Case), n: int) -> f64 {
	t := time.tick_now()
	for _ in 0..<n { run(c) }
	return f64(time.duration_nanoseconds(time.tick_since(t))) / f64(n)
}
median :: proc(v: [ROUNDS]f64) -> f64 { v := v; slice.sort(v[:]); return v[ROUNDS / 2] }

table :: proc(c: ^Case, forms: []Form, what: string, per, check: int) {
	for i in 1..<check {
		a, b := new(Case, context.temp_allocator), new(Case, context.temp_allocator)
		a^, b^ = c^, c^
		forms[0].run(a)
		nvol.nvol_test_set_avx2(forms[i].path); forms[i].run(b)
		if !slice.equal(slice.to_bytes(slice.from_ptr(a, 1)), slice.to_bytes(slice.from_ptr(b, 1))) { fmt.println(forms[i].name, "DIFFERS at", what) }
	}
	free_all(context.temp_allocator)
	ns: [5][ROUNDS]f64
	laps: [5]int
	for f, i in forms { nvol.nvol_test_set_avx2(f.path); laps[i] = max(1, int(2e6 / max(1, lap(c, f.run, 16)))) }
	for r in 0..<ROUNDS { for f, i in forms {
		nvol.nvol_test_set_avx2(f.path)
		best := max(f64)
		for _ in 0..<5 { best = min(best, lap(c, f.run, laps[i])) }
		ns[i][r] = best / f64(per)
	} }
	fmt.printf("| %s |", what)
	for i in 0..<len(forms) {
		fmt.printf(" %.2f (%.2f-%.2f)", median(ns[i]), slice.min(ns[i][:]), slice.max(ns[i][:]))
		if i > 0 && i < check {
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
	fmt.println("ns a transform (a sample, for the network): the median of", ROUNDS, "rounds (their range), and the gain over the old loop")
	header("one transform, in place", "", ONE[:])
	fill(c, 64)
	table(c, ONE[:], "one", 64, 4)
	header("the network's loop, a chunk of 256 samples", "", NETWORK[:])
	fill(c, 1)
	table(c, NETWORK[:], "a sample", FRAMES, 4)
	header("n vectors a call", "n", ROWS[:])
	for n in ([]int{1, 2, 4, 16, 64, 1024}) { fill(c, n); table(c, ROWS[:], fmt.aprint(n), n, 4) }
}
