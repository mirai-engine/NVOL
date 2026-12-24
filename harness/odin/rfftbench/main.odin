// O6 of phase O (docs/PENDING.md): the kernels nvol_rfft_split_batch and nvol_rfft_merge_batch (nvol/kernels/rfft.py) and
// the whole real FFT of a caller with them, against mirai's fft_forward and fft_inverse (std/math/fft.odin), copied here,
// which run one sequence after another. The sizes: 512 real samples, its client's (audio/binaural.odin), 128 and 1024. The counts: 1,
// 2, 4, 8 and 16 sequences. The FFT's lanes come in eights, so 1, 2 and 4 go as 8, the rest zeros.
// The forms of the forward transform (the inverse has the same, the other way), from contiguous signals to contiguous spectra:
//   scalar         fft_forward on each signal
//   the kernels    nvol_transpose_f32, nvol_fft_complex_batch, nvol_rfft_split_batch in the same array, nvol_transpose_f32
//   scalar split   nvol_transpose_f32, nvol_fft_complex_batch, nvol_transpose_f32, mirai's loop on each sequence: what a
//                  caller without O6 does
// of the whole transform of 16 sequences, in one batch and in two of eight; of the forward chain of eight cut after each step, one
// form with a table that reverses no row, so that differences give each step's time; of its last transposition alone, by the length of a spectrum;
// and of the step alone: mirai's loop on each sequence, and the kernel from one array to another and in place.
// Each form is checked against the scalar's bits before it is timed. Run:
//   odin run harness/odin/rfftbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// Five rounds, the forms interleaved in each; the time of a round is the best of 5 laps of about 2 ms. The step in place
// starts each call by copying its rows in again; that copy is timed alone and taken off. The tables give the median of the
// rounds and their range.
package rfftbench

import "base:intrinsics"
import "core:fmt"
import "core:math"
import "core:slice"
import "core:time"
import nvol "nvol:odin"

ROUNDS :: 5
MOST_N, MOST_COUNT :: 1024, 16
Words :: [(MOST_N + 2) * MOST_COUNT]f32

Case :: struct #align (4096) {                     // no two of a loop's arrays at one offset of a page
	signals: Words, _: [256]f32, spectra: Words, _: [512]f32, batch: Words, _: [256]f32, second: Words, _: [512]f32,
	keep: Words, _: [256]f32,                      // the rows or the sequences the step alone starts from
	reverse, straight: [MOST_N / 2]u32, twiddle, post, work: [MOST_N]f32,
	n, m, count, lanes: int,                       // lanes: count, in eights
}

// ---- mirai's, verbatim but for the tables, which come as parameters, and the checks of lengths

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

ref_fft_forward :: #force_no_inline proc "contextless" (m:int,reverse:[]u32,twiddle,post,work,signal,spectrum:[]f32) #no_bounds_check {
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

ref_fft_inverse :: #force_no_inline proc "contextless" (m:int,reverse:[]u32,twiddle,post,work,spectrum,signal:[]f32) #no_bounds_check {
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

// the step alone, the same loops
mirai_split :: #force_no_inline proc "contextless" (m:int,post,work,spectrum:[]f32) #no_bounds_check {
    z:=raw_data(work)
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

mirai_merge :: #force_no_inline proc "contextless" (m:int,post,work,spectrum:[]f32) #no_bounds_check {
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
}

bytes :: #force_inline proc "contextless" (p: rawptr) -> [^]u8 { return ([^]u8)(p) }
transpose :: #force_inline proc(out, src: rawptr, w, h: int) { nvol.nvol_transpose_f32(bytes(out), bytes(src), uint(w), uint(h)) }
transform :: #force_inline proc(c: ^Case, lanes: int, inverse: u32) {
	nvol.nvol_fft_complex_batch(bytes(&c.batch), uint(c.m), uint(lanes), bytes(&c.reverse), bytes(&c.twiddle), inverse)
}
split :: #force_inline proc(c: ^Case, out, src: rawptr, lanes: int) { nvol.nvol_rfft_split_batch(bytes(out), bytes(src), bytes(&c.post), uint(c.m), uint(lanes)) }
merge :: #force_inline proc(c: ^Case, out, src: rawptr, lanes: int) { nvol.nvol_rfft_merge_batch(bytes(out), bytes(src), bytes(&c.post), uint(c.m), uint(lanes)) }
scale :: #force_no_inline proc "contextless" (c: ^Case) #no_bounds_check {
	s := 1 / f32(c.m)
	for &x in c.signals[:c.n * c.count] { x *= s }
}

forward_scalar :: proc(c: ^Case) {
	for t in 0..<c.count { ref_fft_forward(c.m, c.reverse[:], c.twiddle[:], c.post[:], c.work[:c.n], c.signals[c.n * t:][:c.n], c.spectra[(c.n + 2) * t:][:c.n + 2]) }
}
forward :: #force_inline proc(c: ^Case, first, lanes: int) {
	transpose(&c.batch, &c.signals[c.n * first], c.n, lanes)
	transform(c, lanes, 0)
	split(c, &c.batch, &c.batch, lanes)
	transpose(&c.spectra[(c.n + 2) * first], &c.batch, lanes, c.n + 2)
}
forward_kernels :: proc(c: ^Case) { forward(c, 0, c.lanes) }
forward_eights :: proc(c: ^Case) { for t := 0; t < c.lanes; t += 8 { forward(c, t, 8) } }
forward_scalar_split :: proc(c: ^Case) {
	transpose(&c.batch, &c.signals, c.n, c.lanes)
	transform(c, c.lanes, 0)
	transpose(&c.second, &c.batch, c.lanes, c.n)
	for t in 0..<c.count { mirai_split(c.m, c.post[:], c.second[c.n * t:][:c.n], c.spectra[(c.n + 2) * t:][:c.n + 2]) }
}
inverse_scalar :: proc(c: ^Case) {
	for t in 0..<c.count { ref_fft_inverse(c.m, c.reverse[:], c.twiddle[:], c.post[:], c.work[:c.n], c.spectra[(c.n + 2) * t:][:c.n + 2], c.signals[c.n * t:][:c.n]) }
}
inverse :: #force_inline proc(c: ^Case, first, lanes: int) {
	transpose(&c.batch, &c.spectra[(c.n + 2) * first], c.n + 2, lanes)
	merge(c, &c.batch, &c.batch, lanes)
	transform(c, lanes, 1)
	transpose(&c.signals[c.n * first], &c.batch, lanes, c.n)
}
inverse_kernels :: proc(c: ^Case) { inverse(c, 0, c.lanes); scale(c) }
inverse_eights :: proc(c: ^Case) { for t := 0; t < c.lanes; t += 8 { inverse(c, t, 8) }; scale(c) }
inverse_scalar_split :: proc(c: ^Case) {
	for t in 0..<c.count { mirai_merge(c.m, c.post[:], c.second[c.n * t:][:c.n], c.spectra[(c.n + 2) * t:][:c.n + 2]) }
	transpose(&c.batch, &c.second, c.n, c.lanes)
	transform(c, c.lanes, 1)
	transpose(&c.signals, &c.batch, c.lanes, c.n)
	scale(c)
}
// the step alone: from `keep`, to `second`
split_scalar :: proc(c: ^Case) { for t in 0..<c.count { mirai_split(c.m, c.post[:], c.keep[c.n * t:][:c.n], c.second[(c.n + 2) * t:][:c.n + 2]) } }
split_apart :: proc(c: ^Case) { split(c, &c.second, &c.keep, c.lanes) }
split_same :: proc(c: ^Case) { refill(c, c.n); split(c, &c.batch, &c.batch, c.lanes) }
merge_scalar :: proc(c: ^Case) { for t in 0..<c.count { mirai_merge(c.m, c.post[:], c.second[c.n * t:][:c.n], c.keep[(c.n + 2) * t:][:c.n + 2]) } }
merge_apart :: proc(c: ^Case) { merge(c, &c.second, &c.keep, c.lanes) }
merge_same :: proc(c: ^Case) { refill(c, c.n + 2); merge(c, &c.batch, &c.batch, c.lanes) }
refill :: #force_inline proc "contextless" (c: ^Case, rows: int) { intrinsics.mem_copy_non_overlapping(&c.batch, &c.keep, 4 * rows * c.lanes) }
copy_split :: proc(c: ^Case) { refill(c, c.n); touch(c) }
copy_merge :: proc(c: ^Case) { refill(c, c.n + 2); touch(c) }
@(optimization_mode = "none") touch :: proc "contextless" (c: ^Case) {}

Form :: struct { name: string, path: int, run, copy: proc(c: ^Case) }
FORWARD := [?]Form{{"scalar", -1, forward_scalar, nil}, {"the kernels, AVX2", 1, forward_kernels, nil}, {"scalar split, AVX2", 1, forward_scalar_split, nil},
	{"the kernels, SSE2", 0, forward_kernels, nil}, {"scalar split, SSE2", 0, forward_scalar_split, nil}}
INVERSE := [?]Form{{"scalar", -1, inverse_scalar, nil}, {"the kernels, AVX2", 1, inverse_kernels, nil}, {"scalar split, AVX2", 1, inverse_scalar_split, nil},
	{"the kernels, SSE2", 0, inverse_kernels, nil}, {"scalar split, SSE2", 0, inverse_scalar_split, nil}}
FORWARD_16 := [?]Form{{"scalar", -1, forward_scalar, nil}, {"one batch, AVX2", 1, forward_kernels, nil}, {"two of eight, AVX2", 1, forward_eights, nil},
	{"one batch, SSE2", 0, forward_kernels, nil}, {"two of eight, SSE2", 0, forward_eights, nil}}
INVERSE_16 := [?]Form{{"scalar", -1, inverse_scalar, nil}, {"one batch, AVX2", 1, inverse_kernels, nil}, {"two of eight, AVX2", 1, inverse_eights, nil},
	{"one batch, SSE2", 0, inverse_kernels, nil}, {"two of eight, SSE2", 0, inverse_eights, nil}}
// eight sequences, the chain up to a step
gathered :: proc(c: ^Case) { transpose(&c.batch, &c.signals, c.n, 8) }
transformed :: proc(c: ^Case) { gathered(c); transform(c, 8, 0) }
transformed_straight :: proc(c: ^Case) { gathered(c); nvol.nvol_fft_complex_batch(bytes(&c.batch), uint(c.m), 8, bytes(&c.straight), bytes(&c.twiddle), 0) }
separated :: proc(c: ^Case) { transformed(c); split(c, &c.batch, &c.batch, 8) }
scatter :: proc(c: ^Case) { transpose(&c.spectra, &c.batch, 8, c.n + 2) }
scatter_apart :: proc(c: ^Case) { transpose(&c.spectra, &c.batch, 8, c.n + 8) }
STEPS := [?]Form{{"gathered", 1, gathered, nil}, {"and transformed", 1, transformed, nil}, {"the same, no row reversed", 1, transformed_straight, nil},
	{"and split", 1, separated, nil}, {"and scattered: all", 1, forward_kernels, nil}}
SCATTER := [?]Form{{"n + 2 floats apart, AVX2", 1, scatter, nil}, {"n + 8, AVX2", 1, scatter_apart, nil},
	{"n + 2, SSE2", 0, scatter, nil}, {"n + 8, SSE2", 0, scatter_apart, nil}}
SPLIT := [?]Form{{"scalar", -1, split_scalar, nil}, {"the kernel, AVX2", 1, split_apart, nil}, {"in place, AVX2", 1, split_same, copy_split},
	{"the kernel, SSE2", 0, split_apart, nil}, {"in place, SSE2", 0, split_same, copy_split}}
MERGE := [?]Form{{"scalar", -1, merge_scalar, nil}, {"the kernel, AVX2", 1, merge_apart, nil}, {"in place, AVX2", 1, merge_same, copy_merge},
	{"the kernel, SSE2", 0, merge_apart, nil}, {"in place, SSE2", 0, merge_same, copy_merge}}

rng: u64 = 0x2545F4914F6CDD1D
rnd :: proc() -> f32 { rng ~= rng << 13; rng ~= rng >> 7; rng ~= rng << 17; return f32(rng % 20001) / 10000 - 1 }

fill :: proc(c: ^Case, n, count: int) {
	c^ = {n = n, m = n / 2, count = count, lanes = (count + 7) / 8 * 8}
	bits := uint(0); for 1 << bits < c.m { bits += 1 }
	for i in 0..<c.m { r := u32(0); for b in 0..<bits { r |= u32((i >> b) & 1) << (bits - 1 - b) }; c.reverse[i], c.straight[i] = r, u32(i) }
	for k in 0..<c.m / 2 { a := -2 * math.PI * f64(k) / f64(c.m); c.twiddle[2 * k], c.twiddle[2 * k + 1] = f32(math.cos(a)), f32(math.sin(a)) }
	for k in 0..<c.m { a := -2 * math.PI * f64(k) / f64(n); c.post[2 * k], c.post[2 * k + 1] = f32(math.cos(a)), f32(math.sin(a)) }
	for &x in c.signals[:n * count] { x = rnd() }
}

same :: proc(a, b: []f32) -> bool { for x, i in a { if transmute(u32)x != transmute(u32)b[i] { return false } }; return true }

// Whether form i of the forward or the inverse transform gives the scalar's bits.
chain_ok :: proc(c: ^Case, forms: []Form, i: int, inverse: bool) -> bool {
	want, got := new(Case, context.temp_allocator), new(Case, context.temp_allocator)
	want^ = c^
	forward_scalar(want)
	got^ = want^
	if inverse { got.signals = {}; inverse_scalar(want) } else { got.spectra = {} }
	nvol.nvol_test_set_avx2(forms[i].path)
	forms[i].run(got)
	return same(got.signals[:c.n * c.count], want.signals[:c.n * c.count]) && same(got.spectra[:(c.n + 2) * c.count], want.spectra[:(c.n + 2) * c.count])
}

lap :: proc(c: ^Case, run: proc(c: ^Case), n: int) -> f64 {
	t := time.tick_now()
	for _ in 0..<n { run(c) }
	return f64(time.duration_nanoseconds(time.tick_since(t))) / f64(n)
}
median :: proc(v: [ROUNDS]f64) -> f64 { v := v; slice.sort(v[:]); return v[ROUNDS / 2] }

table :: proc(c: ^Case, forms: []Form, gains := true) {
	ns: [5][ROUNDS]f64
	laps: [5]int
	for f, i in forms { nvol.nvol_test_set_avx2(f.path); laps[i] = max(1, int(2e6 / max(1, lap(c, f.run, 16)))) }
	for r in 0..<ROUNDS { for f, i in forms {
		nvol.nvol_test_set_avx2(f.path)
		best, copies := max(f64), max(f64)
		for _ in 0..<5 {
			best = min(best, lap(c, f.run, laps[i]))
			if f.copy != nil { copies = min(copies, lap(c, f.copy, laps[i])) }
		}
		ns[i][r] = best - (copies if f.copy != nil else 0)
	} }
	fmt.printf("| %d | %d |", c.n, c.count)
	for i in 0..<len(forms) {
		fmt.printf(" %.0f (%.0f-%.0f)", median(ns[i]), slice.min(ns[i][:]), slice.max(ns[i][:]))
		if i > 0 && gains {
			gain: [ROUNDS]f64
			for r in 0..<ROUNDS { gain[r] = ns[0][r] / ns[i][r] }
			fmt.printf(", %.2f×", median(gain))
		}
		fmt.printf(" |")
	}
	fmt.println()
	free_all(context.temp_allocator)
}

header :: proc(what: string, forms: []Form) {
	fmt.printf("\n%s\n| real samples | sequences |", what)
	for f in forms { fmt.printf(" %s |", f.name) }
	fmt.println()
}

main :: proc() {
	c := new(Case)
	SIZES, COUNTS := [?]int{128, 512, 1024}, [?]int{1, 2, 4, 8, 16}
	fmt.println("ns a call, for all its sequences: the median of", ROUNDS, "rounds (their range), and the gain over the scalar, the median of the rounds'")
	WHAT := [?]string{"the forward transform", "the inverse transform", "the forward transform of 16", "the inverse transform of 16"}
	for forms, k in ([][]Form{FORWARD[:], INVERSE[:], FORWARD_16[:], INVERSE_16[:]}) {
		header(WHAT[k], forms)
		for n in SIZES { for count in COUNTS[0 if k < 2 else 4:] {
			fill(c, n, count)
			for f, i in forms { if !chain_ok(c, forms, i, k % 2 == 1) { fmt.println(f.name, "DIFFERS at", n, count) } }
			forward_scalar(c)
			table(c, forms)
		} }
	}
	for forms, k in ([][]Form{STEPS[:], SCATTER[:]}) {
		header("the last transposition alone, by how far apart the spectra are" if k == 1 else "the forward chain up to a step, AVX2", forms)
		for n in SIZES { fill(c, n, 8); table(c, forms, false) }
	}
	for forms, k in ([][]Form{SPLIT[:], MERGE[:]}) {
		header("the merge alone" if k == 1 else "the split alone", forms)
		for n in SIZES { for count in COUNTS {
			fill(c, n, count)
			for &x in c.keep { x = rnd() }
			table(c, forms)
		} }
	}
}
