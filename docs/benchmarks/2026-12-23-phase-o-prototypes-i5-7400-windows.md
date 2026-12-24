# Phase O, prototypes of O5-O13 — i5-7400 (AVX2), Windows 10

What the open kernels of phase O ([PENDING](../PENDING.md#phase-o-oceanography-mirais-water-2026-12-02))
could gain, measured on prototypes before any of them is designed in the IR. Only the sections
"O12, the kernel" and "O11, the kernel" and the last rows of O7 are about kernels of NVOL.

Odin dev-2026-12 (`dev-2026-12-nightly:709b1cf`), `-o:speed`, one thread, best of 9 rounds:

```sh
odin run harness/odin/gsbench -collection:nvol=generated -o:speed   # O12
odin run harness/odin/obench -collection:nvol=generated -o:speed    # O5-O8
odin run harness/odin/gallerybench -o:speed                         # O9, O10, O11, O13
```

Every row is checked against its scalar before it is timed. "The same bits" below means that check.
The programs ran twice on an idle machine; the tables are the first run, and every row of the
second is within 8 % of it.

## O12: red-black Gauss-Seidel of a 7-point operator

The problem is a cylinder of water with a tilted surface, at the sizes of mirai's levels. The scalar
is mirai's `vof_relax`, copied. In mirai it takes 6.2 ns a cell at 32 cells
([report](2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)); here, 5.9 ns.

ns a cell for one red and one black sweep, and the gain over the scalar:

| form | 32 x 64 x 32 (20148 cells) | 24 x 48 x 24 (8396 cells) | 16 x 32 x 16 (2632 cells) | 8 x 16 x 8 (346 cells) |
|---|---|---|---|---|
| scalar (mirai) | 5.91 (1.00×) | 6.06 (1.00×) | 5.91 (1.00×) | 5.11 (1.00×) |
| scalar, the denominator kept from the setup | 5.49 (1.08×) | 5.70 (1.06×) | 5.43 (1.09×) | 4.66 (1.10×) |
| the list, 8 cells, gathered lane by lane | 6.83 (0.87×) | 6.15 (0.99×) | 6.28 (0.94×) | 5.95 (0.86×) |
| the list, 8 cells, `vgatherdps` | 5.96 (0.99×) | 4.59 (1.32×) | 4.96 (1.19×) | 3.94 (1.30×) |
| dense rows, 4 lanes | 8.37 (0.71×) | 8.52 (0.71×) | 9.14 (0.65×) | 10.23 (0.50×) |
| dense rows, 8 lanes | 4.87 (1.21×) | 5.13 (1.18×) | 5.39 (1.10×) | 5.33 (0.96×) |
| split colours, 4 lanes | 2.40 (2.46×) | 2.77 (2.19×) | 3.04 (1.94×) | 4.27 (1.20×) |
| **split colours, 8 lanes** | 1.88 (3.14×) | 2.56 (2.37×) | 2.42 (2.44×) | 4.67 (1.10×) |
| split colours, 8 lanes, "0 times q" | 1.70 (3.49×) | 2.38 (2.55×) | 2.17 (2.72×) | 4.23 (1.21×) |
| residual: scalar | 5.16 | 5.45 | 5.43 | 4.18 |
| residual: split colours, 4 lanes | 2.49 (2.08×) | 2.86 (1.90×) | 3.29 (1.65×) | 4.12 (1.01×) |
| residual: split colours, 8 lanes | 1.90 (2.71×) | 2.65 (2.05×) | 2.62 (2.07×) | 4.60 (0.91×) |

- **Split colours** keeps the red cells of a row together and the black ones together. The
  neighbours of a red cell are all black, so eight red cells read eight neighbours with one
  unaligned load for each side: no gather, no lane lost.
- **Dense rows** computes the cells of both colours and keeps one, so half of the lanes are lost.
- **The list** needs 14 gathers for 8 cells.
- **The smallest level gains nothing:** its rows hold 4 cells of a colour, half a vector.
- **The same bits**, in every row of the table. A skipped side adds -0, and x + (-0) = x for every x,
  -0 included. "0 times q" multiplies the zero weight instead. Its bits came out the same on this
  data, but they differ for a sum of -0 and for a q that is not finite.

**What it would give a step of mirai (an estimate, not measured).** In `Complete` without forces at
32 cells, `vof_relax`, `vof_residual_at` and `vof_operate` take 22.8, 6.5 and 4.6 % of the step.
At the finest level's speedups (3.14× for the first, 2.71× for the other two; `vof_operate` was not
prototyped) the step would lose about 22 % of its time. The coarse levels gain less, so this is an upper
bound for these three loops.

## O12, the kernel

`nvol_gs7_relax_row_f32` and `nvol_gs7_residual_row_f32` (`nvol/kernels/gs7.py`), a call for each row
of a colour, in the same program. ns a cell and the gain over the scalar, 0 cells differ:

| form | 32 x 64 x 32 | 24 x 48 x 24 | 16 x 32 x 16 | 8 x 16 x 8 |
|---|---|---|---|---|
| relaxation, scalar (mirai) | 5.93 (1.00×) | 6.04 (1.00×) | 5.93 (1.00×) | 4.94 (1.00×) |
| relaxation, the prototype (split colours, 8 lanes) | 1.81 (3.27×) | 2.43 (2.49×) | 2.41 (2.46×) | 4.41 (1.12×) |
| relaxation, the kernel | 2.03 (2.92×) | 2.71 (2.23×) | 2.92 (2.03×) | 5.36 (0.92×) |
| residual, scalar (mirai) | 5.01 (1.00×) | 5.17 (1.00×) | 5.11 (1.00×) | 4.17 (1.00×) |
| residual, the prototype | 1.99 (2.52×) | 2.51 (2.06×) | 2.45 (2.09×) | 4.57 (0.91×) |
| residual, the kernel | 2.18 (2.29×) | 2.79 (1.85×) | 2.98 (1.72×) | 5.54 (0.75×) |

What separates the kernel from the prototype is the call: a row at 32 cells is two vectors, and each
call saves registers and forms the addresses of eleven arrays. In a row alone (`harness/asm/bench.c`, the C
of GCC), t(16) = 25.5 ns and t(256) = 234.0 ns, so a vector takes (234.0 - 25.5) / 30 = 6.9 ns and
the rest of a call 25.5 - 2 x 6.9 = 11.6 ns. The coarsest level loses, on 346 cells: 0.15 µs a sweep.

## O5: the transposition of the batched FFT

ns per transform, forward, AVX2. The gather and the scatter are transpositions of an f32 matrix of
`count` rows by `2 m` columns. The prototype does them in blocks of 8 x 8.

| m | count | scalar | transform alone | with the naive gather | with the 8 x 8 transposition |
|---|---|---|---|---|---|
| 64 | 128 | 381 | 176 | 564 (0.68×) | 253 (1.51×) |
| 128 | 128 | 919 | 380 | 1234 (0.74×) | 566 (1.62×) |
| 256 | 128 | 2008 | 979 | 2671 (0.75×) | 1424 (1.41×) |
| 512 | 64 | 4472 | 1882 | 5019 (0.89×) | 2867 (1.56×) |
| 1024 | 32 | 9621 | 3592 | 9337 (1.03×) | 5625 (1.71×) |

With the 8 x 8 blocks a caller with interleaved sequences gains at every size. With two strided
loops it loses at all but the largest. mirai's spectral sea runs about 3200 transforms of 128 a step
(4 cascades of 4 grids, 128 rows and 72 columns each) out of a scalar step of 4.50 ms
(`bench_spectrum`), so O2 with O5 would save about 1.1 ms, a quarter of it (an estimate).

## O6: the real FFT

mirai's binaural mix runs one forward real FFT of 512 for each voice and chunk of 256 frames
(`audio/binaural.odin`), and two more with two inverses for a voice whose direction changed
(`hrtf_interpolate`).

| ns per transform of 512 | |
|---|---|
| scalar (the complex half 1904, the split 221) | 2125 |
| eight at once: O5, O2, O5, and the split in scalar | 724 (2.94×) |

For 64 voices in 10 ms the forward transforms alone are 64 x 1.875 x 2125 ns = 255 µs (17.5 %), of a median of
1457 µs (`benchmark_mixing_ten_milliseconds`, Headphones_Near). Their share was computed, not
sampled. Batching asks the mixer to window eight voices before it transforms them.

## O7: sines and cosines of the spectrum

A step takes the cosine and the sine of 2 pi t for 20164 kept modes, t in [0, 1), in f64, and rounds
both to f32.

| form | µs for 20164 phases | gain |
|---|---|---|
| `core:math` | 391 | 1.00× |
| the polynomial, scalar | 344 | 1.14× |
| the polynomial, 4 lanes of f64 | 81 | 4.80× |
| the kernel, `nvol_cossin_turns`, 4 lanes (a later run: `core:math` 402) | 62 | 6.46× |

- **Reduced in turns.** The phase comes as a fraction of a turn, so r = t - round(4 t) / 4 is exact and
  no reduction by pi is needed. Then the Taylor polynomials to r^17 and r^16; the kernel stops at r^13
  and r^12, which an f32 result cannot tell apart (within 0.50001 units in the last place of the exact
  value, `tests/test_turns.py`).
- **The same bits in the scalar and the vector form.** Against `core:math`, 3 of 40328 results differ after
  rounding to f32.
- **`core:math` calls `llvm.cos.f64`**, which becomes the C library's: its last bit may change with
  the operating system. mirai's rollback compares hashes of machines, so a polynomial of its own
  would also close that. They do differ: of 1.7 million f64 cosines of random angles, 3.1 % have other
  bits in Windows' library than in glibc 2.44, and 5.5 % of 2 million than in musl. After rounding to f32
  none of these did, so two machines part after many steps, not at the first.
- In mirai's step of 4.50 ms on one thread this is 0.31 ms, 7 %.

## O8: f32 to Q15 and back

| ns a value | scalar | 8 lanes |
|---|---|---|
| f32 to Q15 | 2.74 | 0.239 (11.5×) |
| Q15 to f32 | 1.159 | 0.186 (6.2×) |

It rounds halves away from zero, as mirai's scalar does. mirai no longer has a caller for the Q15
kernels, so this one waits for a client.

## O9: the Walsh-Hadamard transform of 16

| form | ns a transform | gain |
|---|---|---|
| scalar (mirai) | 51.26 | 1.00× |
| scalar, straight code | 13.78 | 3.72× |
| x4 | 11.61 | 4.41× |
| x8 | 12.15 | 4.22× |

**Most of the gain is not SIMD.** mirai's loop tests a bit for each element and is not unrolled. The
same butterflies written out gain almost all of it, and lanes add little on top. mirai can take the
straight code as it is, with no kernel. There it takes a call from 57.6 to 14.1 ns
(`benchmark_candidates_alone`).

## O10: 16 cascades of three biquads

| form | ns a cascade | gain |
|---|---|---|
| scalar, a line at a time (mirai) | 1280.12 | 1.00× |
| x4, eight lines interleaved | 326.56 | 3.92× |
| x8, eight lines interleaved | 169.09 | 7.57× |
| x8, from and to mirai's lines | 222.42 | 5.76× |

A line's filter is recursive in time, so the lanes go across lines: eight filters step together. The
last row pays two 8 x 8 transpositions for every eight samples, from mirai's layout (a line's samples
together) and back to it. The cascades here all have three stages.

## O11: the mollifier of the VOF

| form | ns a cell | gain |
|---|---|---|
| scalar (mirai) | 37.60 | 1.00× |
| x4 | 8.21 | 4.58× |
| x8 | 4.24 | 8.86× |

- mirai's own loop takes 105 ns a cell in its step
  ([report](2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)); the scalar here is faster, because
  a padded array of walls replaces its tests of the borders. The gain in mirai would be larger than
  this table's; it was not measured there. The kernel's section below has mirai's own loop.
- A byte a cell says whether any of its 27 neighbours is a wall. Where none is, the sum reads straight
  neighbours. Elsewhere four masked selects a term follow mirai's rule.
- A field padded once with mirrored values, as O11's entry first proposed, cannot work: what replaces a
  wall depends on the cell that asks, not on the wall alone.

## O11, the kernel

**Provisional: the machine was not idle.** Other sessions were working on it, and a CPU load of 67 % was
read just before the run. The rows are to be measured again on an idle machine.

`nvol_mollify27_row_f32` (`nvol/kernels/mollify27.py`), a call a row, against mirai's `vof_mollify`
copied with its arrays and its strides:

```sh
odin run harness/odin/mollbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
```

The grid is a cylinder of cells, from 8 to 32 across, which is what mirai allows; 24 is its default. A
row holds as many cells as the grid has across. The forms run interleaved, in five rounds; the time of
a round is the best of 5 laps of about 2 ms. The table gives ns a cell that is not a wall: the median of
the rounds, their range, and the median of the gains over mirai's loop, each taken within its round.
Every form gives the scalar's bits. A second run gave medians within 5 % of these in every column.

| across | rows | cells | with no wall near | mirai's loop | the loop, padded arrays | the kernel, AVX2 | AVX2, `field` copied first | the kernel, SSE2 |
|---|---|---|---|---|---|---|---|---|
| 3 | 2 | 18 | 1 | 119.05 (118.95-119.87) | 46.18 (46.16-46.29), 2.6× | 39.21 (39.19-39.22), 3.0× | 40.13 (40.11-42.95), 3.0× | 37.40 (37.31-37.48), 3.2× |
| 5 | 4 | 84 | 15 | 125.37 (125.27-125.49) | 43.60 (43.35-43.69), 2.9× | 18.26 (18.23-18.28), 6.9× | 19.04 (19.00-19.06), 6.6× | 16.25 (16.24-16.26), 7.7× |
| 8 | 7 | 364 | 144 | 125.24 (125.18-125.32) | 42.76 (42.60-44.03), 2.9× | 6.10 (6.10-6.11), 20.5× | 6.52 (6.51-6.52), 19.2× | 10.49 (10.49-11.02), 11.9× |
| 9 | 8 | 552 | 259 | 126.11 (120.58-127.43) | 42.06 (41.42-42.15), 3.0× | 9.17 (9.17-9.72), 13.5× | 9.84 (9.79-10.24), 12.7× | 12.07 (12.06-12.08), 10.4× |
| 12 | 11 | 1232 | 680 | 125.30 (125.20-125.35) | 41.20 (41.14-41.37), 3.0× | 7.51 (7.51-7.54), 16.7× | 8.02 (8.01-8.17), 15.6× | 9.51 (9.49-10.44), 13.2× |
| 15 | 14 | 2478 | 1573 | 124.51 (124.35-126.62) | 40.59 (40.53-41.51), 3.1× | 5.98 (5.96-5.98), 20.8× | 6.45 (6.44-6.46), 19.3× | 9.15 (9.15-9.16), 13.6× |
| 16 | 15 | 3120 | 2072 | 123.87 (123.86-123.94) | 40.26 (40.24-40.27), 3.1× | 5.44 (5.43-5.69), 22.8× | 5.91 (5.90-5.94), 21.0× | 8.10 (8.10-8.11), 15.3× |
| 20 | 18 | 5688 | 4080 | 123.84 (123.80-123.92) | 39.93 (39.92-39.99), 3.1× | 5.69 (5.68-5.69), 21.8× | 6.13 (6.13-6.65), 20.2× | 7.77 (7.76-7.77), 15.9× |
| 24 | 22 | 9856 | 7476 | 123.69 (123.56-128.38) | 39.64 (39.64-48.16), 3.1× | 4.72 (4.71-4.74), 26.2× | 5.10 (5.10-5.46), 24.2× | 7.69 (7.69-7.70), 16.1× |
| 28 | 26 | 16016 | 12700 | 123.21 (123.08-126.25) | 39.34 (39.33-40.05), 3.1× | 5.01 (5.00-5.02), 24.6× | 5.38 (5.37-5.38), 22.9× | 7.29 (7.28-7.42), 16.9× |
| 31 | 29 | 21721 | 17612 | 123.17 (120.02-123.19) | 39.33 (39.24-46.02), 3.1× | 4.44 (4.44-4.47), 27.7× | 4.77 (4.76-4.78), 25.8× | 7.41 (7.33-7.42), 16.6× |
| 32 | 30 | 24360 | 19952 | 123.81 (123.03-123.97) | 39.15 (39.13-39.19), 3.2× | 4.19 (4.19-4.29), 29.4× | 4.57 (4.51-4.67), 27.1× | 6.97 (6.96-7.16), 17.7× |

- **No row of these loses.** The least gain at mirai's sizes is at 9 across, 13.5× on AVX2 and 10.4× on
  SSE2: a row is there a vector and a tail that computes 7 of its 8 cells again. 3 and 5 across are not
  mirai's. They show the rows under a vector, where the gain falls to 3.0× and 6.9× and where AVX2, which
  calls the SSE2 code, is slower than SSE2 alone.
- **A tail costs.** 28 across takes 5.01 ns a cell against 4.72 at 24 and 4.19 at 32; 20 takes 5.69
  against 5.44 at 16.
- **Part of the gain is the layout.** The same scalar loop on the padded arrays, with no test of the
  borders, is already 3.1× mirai's; the lanes give the other 8.4× at 24 across and 9.3× at 32.
- **What the caller pays.** mirai's `f` has no padding, so either it moves to a padded field or it
  copies `f` before each call of the mollifier: the column with the copy, 7-9 % over the kernel alone at
  mirai's sizes. `solid` as masks and `near_wall` are made when the walls are, and are not in the times.
- mirai's report gives 103-108 ns a cell for its loop over every cell of the box, walls included. Here
  123.81 ns over the 24360 cells of 30720 that are not walls are 98 ns a cell of the box.
- **In a step of mirai (an estimate, not measured).** `vof_mollify` takes 16.1 % of a `Minimal` step with
  Capillary at 24 cells, and 13.8 % of a `Complete` one at 32
  ([report](2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)). With the copy the steps would lose
  0.161 x (1 - 1/24.2) = 15.4 % and 0.138 x (1 - 1/27.1) = 13.3 % of their time.

Every language beside NVOL's assembly (`harness/bench-family.sh mollify27`, WSL Arch, the same load;
user-mode instructions / cycles a call, the others as their difference). `mollify27` is a row with no wall
near, `mollify27_walls` one with a wall near every cell; path 1 is AVX2, 0 is SSE2:

| op | size | path | asm | gcc | clang | gxx | clangxx | rust | odin |
|---|---|---|---|---|---|---|---|---|---|
| mollify27 | 16 | 1 | 205 / 112.0 | +7% / +1% | -4% / -8% | +7% / +0% | -5% / -8% | +0% / +3% | -3% / -0% |
| mollify27 | 16 | 0 | 510 / 213.0 | -18% / -6% | -24% / -8% | — | — | — | -24% / -8% |
| mollify27 | 32 | 1 | 325 / 185.8 | +10% / +2% | +1% / +8% | +10% / +3% | +0% / +7% | +3% / +9% | +1% / +8% |
| mollify27 | 32 | 0 | 934 / 393.7 | -19% / -3% | -24% / -3% | — | — | — | -24% / -3% |
| mollify27 | 256 | 1 | 2005 / 1321.2 | +13% / +5% | +7% / +14% | +13% / +5% | +7% / +14% | +8% / +16% | +7% / +15% |
| mollify27 | 256 | 0 | 6870 / 3009.1 | -21% / -2% | -24% / -2% | — | — | — | -24% / -2% |
| mollify27_walls | 16 | 1 | 578 / 228.0 | +1% / +10% | -16% / -6% | +1% / +10% | -16% / -7% | -14% / -2% | -15% / +1% |
| mollify27_walls | 16 | 0 | 1277 / 440.3 | +10% / +10% | -7% / -4% | — | — | — | -12% / -8% |
| mollify27_walls | 32 | 1 | 1084 / 435.8 | +1% / +8% | -15% / -5% | +1% / +9% | -16% / -6% | -15% / -2% | -15% / -2% |
| mollify27_walls | 32 | 0 | 2481 / 859.8 | +11% / +10% | -7% / -4% | — | — | — | -12% / -7% |
| mollify27_walls | 256 | 1 | 8168 / 3337.0 | +0% / +12% | -15% / -4% | +0% / +11% | -16% / -5% | -16% / +0% | -15% / -2% |
| mollify27_walls | 256 | 0 | 19337 / 6743.9 | +11% / +10% | -6% / -3% | — | — | — | -12% / -7% |

- GCC's C is up to 12 % over the assembly in cycles where every term is chosen by masks: it computes
  masked neighbours before the sum and spills them. On AVX2, Clang, Rust and Odin are up to 16 % over it
  in the longest rows with no wall; the cause was not looked for. With walls they are from 7 % under it
  to 1 % over.

## O13: the shallow sheet

The slopes and their minmod, a row of 32 cells:

| form | ns a cell | gain |
|---|---|---|
| scalar (mirai) | 1.37 | 1.00× |
| x4 | 1.00 | 1.37× |
| x8 | 0.61 | 2.23× |

The velocity:

| form | ns a cell | gain |
|---|---|---|
| scalar (mirai) | 0.64 | 1.00× |
| x4 | 0.64 | 1.00× |
| x8 | 0.57 | 1.12× |

The three slopes are divided by constants and their minmod is two comparisons and two selects. When
all three agree in sign none is a zero, so min and max have no signed zeros to order.

## What this says about the order

By what each would save where it runs: O12, O11 and O10; then O5, with O6 behind it (O6 needs O5), and
O7; O13 after them. O9 is mirai's to fix in its own loop. O8 has no client.
