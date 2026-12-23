// The batched FFT (nvol/kernels/fft.py) against the scalar loop it replaces: mirai's
// fft_complex (std/math/fft.odin, copied verbatim in harness/odin/tests), transform by
// transform. Run:
//   odin run harness/odin/fftbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
// For each size, `count` transforms of m complex f32; times in ns per transform, best of 9:
//   scalar        mirai's fft_complex on each interleaved sequence
//   avx2, sse2    nvol_fft_complex_batch forced to that path, data already in the batch layout
//   +gather       the same, plus the copies from and back to interleaved sequences that a caller
//                 holding mirai's layout pays (the scalar column pass already gathers its own)
//   q15           nvol_fft_complex_batch_q15 (i16 lanes, twice as many), data already in Q15
// Then the 13x13 correlation over mirai's ripple grid (64 x 64): the scalar Appendix loop,
// nvol_conv13_f32 and nvol_conv13_q15, in us per grid.
package fftbench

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

Case :: struct {
	m, count: int,
	reverse: []u32,
	twiddle: []f32,
	seqs, batch: []f32,
	tq: []i16,
	q: []i16,
}

// forward then inverse, scaled back by 1/m, so that the data neither grows nor decays
scalar :: proc(c: ^Case) {
	for t in 0..<c.count {
		s := c.seqs[2 * c.m * t:][:2 * c.m]
		ref_fft_complex(c.m, c.reverse, c.twiddle, s, -1)
		ref_fft_complex(c.m, c.reverse, c.twiddle, s, 1)
		inv := 1 / f32(c.m)
		for &x in s { x *= inv }
	}
}

batched :: proc(c: ^Case) {
	p := ([^]u8)(raw_data(c.batch))
	nvol.nvol_fft_complex_batch(p, uint(c.m), uint(c.count), ([^]u8)(raw_data(c.reverse)), ([^]u8)(raw_data(c.twiddle)), 0)
	nvol.nvol_fft_complex_batch(p, uint(c.m), uint(c.count), ([^]u8)(raw_data(c.reverse)), ([^]u8)(raw_data(c.twiddle)), 1)
	inv := 1 / f32(c.m)
	for &x in c.batch { x *= inv }
}

// forward then inverse (each scales by 1/m, so the data shrinks toward zero: integer lanes take
// the same time whatever their values)
q15 :: proc(c: ^Case) {
	p := ([^]u8)(raw_data(c.q))
	nvol.nvol_fft_complex_batch_q15(p, uint(c.m), uint(c.count), ([^]u8)(raw_data(c.reverse)), ([^]u8)(raw_data(c.tq)), 0)
	nvol.nvol_fft_complex_batch_q15(p, uint(c.m), uint(c.count), ([^]u8)(raw_data(c.reverse)), ([^]u8)(raw_data(c.tq)), 1)
}

gathered :: proc(c: ^Case) {
	m, n := c.m, c.count
	for t in 0..<n {
		for e in 0..<m {
			c.batch[2 * e * n + t] = c.seqs[2 * m * t + 2 * e]
			c.batch[(2 * e + 1) * n + t] = c.seqs[2 * m * t + 2 * e + 1]
		}
	}
	batched(c)
	for t in 0..<n {
		for e in 0..<m {
			c.seqs[2 * m * t + 2 * e] = c.batch[2 * e * n + t]
			c.seqs[2 * m * t + 2 * e + 1] = c.batch[(2 * e + 1) * n + t]
		}
	}
}

best :: proc(f: proc(c: ^Case), c: ^Case) -> f64 {
	work := 2 * c.m * c.count * max(1, int(math.log2(f64(c.m))))
	iters := max(1, (200 << 20) / (work * 8))
	b := max(f64)
	for _ in 0..<9 {
		t := time.tick_now()
		for _ in 0..<iters { f(c) }
		b = min(b, time.duration_seconds(time.tick_since(t)) / f64(iters))
	}
	return b * 1e9 / f64(2 * c.count)      // per transform (each run is two)
}

main :: proc() {
	fmt.println("m     count  scalar_ns  sse2_ns  avx2_ns  sse2+gather_ns  avx2+gather_ns  q15_sse2_ns  q15_ssse3_ns  q15_avx2_ns  speedup_avx2  speedup_avx2+gather  speedup_q15_avx2")
	for mc in ([][2]int{{64, 128}, {128, 128}, {256, 128}, {512, 64}, {1024, 32}}) {
		c := Case{m = mc[0], count = mc[1]}
		c.reverse = make([]u32, c.m)
		c.twiddle = make([]f32, max(c.m, 2))
		bits := 0
		for 1 << uint(bits) < c.m { bits += 1 }
		for i in 0..<c.m {
			r := u32(0)
			for b in 0..<bits { r |= u32((i >> uint(b)) & 1) << uint(bits - 1 - b) }
			c.reverse[i] = r
		}
		for k in 0..<c.m / 2 {
			a := -2 * math.PI * f64(k) / f64(c.m)
			c.twiddle[2 * k], c.twiddle[2 * k + 1] = f32(math.cos(a)), f32(math.sin(a))
		}
		c.seqs = make([]f32, 2 * c.m * c.count)
		c.batch = make([]f32, 2 * c.m * c.count)
		x: u64 = 0x2545F4914F6CDD1D
		for &v in c.seqs { x ~= x << 13; x ~= x >> 7; x ~= x << 17; v = f32(x % 2001) / 1000 - 1 }
		copy(c.batch, c.seqs)
		c.tq = make([]i16, max(c.m, 2))
		for k in 0..<c.m / 2 {
			a := -2 * math.PI * f64(k) / f64(c.m)
			c.tq[2 * k], c.tq[2 * k + 1] = i16(math.round(32767 * math.cos(a))), i16(math.round(32767 * math.sin(a)))
		}
		c.q = make([]i16, 2 * c.m * c.count)
		s := best(scalar, &c)
		nvol.nvol_test_set_avx2(3); qs := best(q15, &c)
		nvol.nvol_test_set_avx2(0); sse := best(batched, &c); sseg := best(gathered, &c); qss := best(q15, &c)
		nvol.nvol_test_set_avx2(1); avx := best(batched, &c); avxg := best(gathered, &c); qa := best(q15, &c)
		nvol.nvol_test_set_avx2(-1)
		fmt.printfln("%-5v %-6v %-10.1f %-8.1f %-8.1f %-15.1f %-15.1f %-12.1f %-13.1f %-12.1f %-13.2f %-20.2f %.2f",
			c.m, c.count, s, sse, avx, sseg, avxg, qs, qss, qa, s / avx, s / avxg, s / qa)
		delete(c.reverse); delete(c.twiddle); delete(c.seqs); delete(c.batch); delete(c.tq); delete(c.q)
	}
	conv_bench()
}

Grid :: struct {
	padded: [76 * 76]f32,
	taps: [169]f32,
	out: [64 * 64]f32,
	p16: [76 * 76]i16,
	t16: [169]i16,
	o32: [64 * 64]i32,
}

conv_scalar :: proc(g: ^Grid) {
	P :: 76
	for j in 0..<64 {
		for i in 0..<64 {
			sum: f32
			for dj in 0..<13 {
				row := g.padded[(j + dj) * P + i:][:13]
				taps := g.taps[dj * 13:][:13]
				for di in 0..<13 { sum += taps[di] * row[di] }
			}
			g.out[j * 64 + i] = sum
		}
	}
}
conv_f32 :: proc(g: ^Grid) { nvol.nvol_conv13_f32(([^]u8)(&g.out[0]), ([^]u8)(&g.padded[0]), ([^]u8)(&g.taps[0]), 64, 64) }
conv_q15 :: proc(g: ^Grid) { nvol.nvol_conv13_q15(([^]u8)(&g.o32[0]), ([^]u8)(&g.p16[0]), ([^]u8)(&g.t16[0]), 64, 64) }

best_grid :: proc(f: proc(g: ^Grid), g: ^Grid) -> f64 {
	b := max(f64)
	for _ in 0..<9 {
		t := time.tick_now()
		for _ in 0..<50 { f(g) }
		b = min(b, time.duration_seconds(time.tick_since(t)) / 50)
	}
	return b * 1e6
}

conv_bench :: proc() {
	g := new(Grid)
	defer free(g)
	x: u64 = 0x9E3779B97F4A7C15
	for &v, i in g.padded { x ~= x << 13; x ~= x >> 7; x ~= x << 17; v = f32(x % 2001) / 1000 - 1; g.p16[i] = i16(v * 32767) }
	for &v, i in g.taps { x ~= x << 13; x ~= x >> 7; x ~= x << 17; v = f32(x % 2001) / 100000 - 0.01; g.t16[i] = i16(v * 32767 * 5) }
	s := best_grid(conv_scalar, g)
	nvol.nvol_test_set_avx2(0); fs := best_grid(conv_f32, g); qs := best_grid(conv_q15, g)
	nvol.nvol_test_set_avx2(1); fa := best_grid(conv_f32, g); qa := best_grid(conv_q15, g)
	nvol.nvol_test_set_avx2(-1)
	fmt.println("conv13 64x64  scalar_us  f32_sse2_us  f32_avx2_us  q15_sse2_us  q15_avx2_us  speedup_f32_avx2  speedup_q15_avx2")
	fmt.printfln("              %-10.1f %-12.1f %-12.1f %-12.1f %-12.1f %-17.2f %.2f", s, fs, fa, qs, qa, s / fa, s / qa)
}
