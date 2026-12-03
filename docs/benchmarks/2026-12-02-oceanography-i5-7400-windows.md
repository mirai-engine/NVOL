# Oceanography kernels — i5-7400 (AVX2), Windows 10

The kernels mirai's water asked for (phase O of [PENDING](../PENDING.md)): the batched complex FFT
and the 13 x 13 correlation of its ripples, in f32 lanes (the scalar's bits) and in fixed point
(Q15 products, i32 sums). Odin dev-2026-12 (`dev-2026-12-nightly:709b1cf`), `-o:speed`:

```sh
odin run harness/odin/fftbench -collection:nvol=generated -o:speed
```

Each row is the best of 9 batches. The scalar is mirai's `fft_complex` (`std/math/fft.odin`) and
its Appendix loop, copied verbatim into the harness; the vector rows force their path with
`nvol_test_set_avx2`.

## Correctness first

Every vector row computes what the scalar does, checked before it is timed:

- **f32 (`nvol_fft_complex_batch`, `nvol_conv13_f32`).** The same bits as the scalar loop:
  - the oracle (`nvol/oracle_fft.py`, f32 rounding per operation): the interpreter on x86_64 and
    aarch64, and C, NASM, MASM and GNU as on SSE2 and AVX2, for m = 1 to 1024, both directions;
  - mirai's own code, copied verbatim (`harness/odin/tests`): Odin on AVX2, SSE2/SSSE3, SSE4.2 and
    SSE2 alone.
- **Q15 (`nvol_fft_complex_batch_q15`, `nvol_conv13_q15`).** The integer oracle bit for bit on
  every backend and path, SSE2's emulated pmulhrsw included; Odin gives one result on every path.

## FFT, ns per transform

Data already in the planar batch layout; each run is a forward and an inverse transform, the f32
ones scaled back by 1/m.

| m | count | scalar | f32 SSE2 | f32 AVX2 | f32 AVX2 + naive gather | Q15 SSE2 | Q15 SSSE3 | Q15 AVX2 |
|---|---|---|---|---|---|---|---|---|
| 64 | 128 | 411.8 | 304.0 | 189.0 (2.18×) | 533.9 (0.77×) | 137.8 | 71.1 | 35.8 (11.5×) |
| 128 | 128 | 968.7 | 696.5 | 404.1 (2.40×) | 1135.4 (0.85×) | 384.5 | 252.1 | 143.1 (6.8×) |
| 256 | 128 | 2085.6 | 1592.9 | 976.1 (2.14×) | 2398.0 (0.87×) | 853.8 | 606.7 | 323.6 (6.4×) |
| 512 | 64 | 4742.5 | 3249.6 | 1892.9 (2.51×) | 4742.8 (1.00×) | 1923.5 | 1292.6 | 724.2 (6.6×) |
| 1024 | 32 | 10263.1 | 6284.2 | 3705.9 (2.77×) | 9362.5 (1.10×) | 3884.6 | 2401.8 | 1417.3 (7.2×) |

- **f32.** 2.1-2.8× on AVX2, 1.3-1.6× on SSE2: one lane per transform, so 8 (4) transforms per
  instruction against the scalar's one, less the cost of the splatted twiddles and of the
  bit-reversal's whole rows.
- **The gather decides.** "naive gather" adds the copies a caller pays to put interleaved
  sequences in the batch layout and back, written as two strided loops: they cost more than the
  transform saves. A caller that gathers anyway (mirai's spectrum gathers its columns) or keeps
  the layout pays less: what mirai measured is in its `std/simd` reference (`.agents/skills/mirai-std/references/simd.md`). A SIMD transposition kernel
  is open ([PENDING](../PENDING.md), phase O).
- **Q15.** 16 lanes per AVX2 vector (8 on SSE2), integer adds and one pmulhrsw per product: 6-11×
  on AVX2. SSE2 emulates pmulhrsw in 6 instructions, still 1.6-3× the scalar.

## 13 x 13 correlation, 64 x 64 outputs, µs per grid

| scalar | f32 SSE2 | f32 AVX2 | Q15 SSE2 | Q15 AVX2 |
|---|---|---|---|---|
| 613.5 | 174.3 | 83.0 (7.39×) | 43.3 | 18.8 (32.7×) |

The f32 kernel adds the taps in the scalar's order, lane by lane; the Q15 one takes two taps per
pmaddwd (an integer sum has no order to keep).

## What Q15 costs

The Q15 FFT scales by 1/4 before each radix-4 stage and 1/2 before the radix-2 one, so it never
overflows but loses bits at each stage. SNR against an f64 DFT, on white noise of the full range
(the worst case: no bin stands out; `tests/test_fixed.py` holds the floors):

| m | 4 | 8 | 16 | 64 | 128 | 256 |
|---|---|---|---|---|---|---|
| SNR, dB | 75 | 72 | 67 | 60 | 58 | 54 |

f32 is ~130 dB. What this costs on mirai's sea and ripples (a few loud bins, each transform with
its own exponent) is in mirai's `std/simd` reference (`.agents/skills/mirai-std/references/simd.md`).
