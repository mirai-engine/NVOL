# Phase O, prototypes of O5-O13 — i5-7400 (AVX2), Windows 10

What the open kernels of phase O ([PENDING](../PENDING.md#phase-o-oceanography-mirais-water-2026-12-02))
could gain, measured on prototypes before any of them is designed in the IR. Only the sections
"O12, the kernel", "O5, the kernel" and "O11, the kernel" and the last rows of O7 are about kernels of NVOL.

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

## O5, the kernel

Measured on 2026-12-24 on an idle machine. `nvol_transpose_f32` (`nvol/kernels/transpose.py`) against the two loops a
caller would write, a plain one and one in square blocks:

```sh
odin run harness/odin/transbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
```

w x h is h rows of w values that become w rows of h. The forms run interleaved, in five rounds; the time of a round is
the best of 5 laps of about 2 ms. The table gives ns a value: the median of the rounds and their range. The
blocks are of 8, 16, 32 or 64 values a side, the best of the four for each shape (its side after the comma).
The gains are over the plain loop, then over the blocks: the median of those of each round. Every form gives the plain
loop's words. A second run gave medians within 4.3 % of these in every column.

| w x h | plain loop | best blocks | the kernel, AVX2 | the kernel, SSE2 |
|---|---|---|---|---|
| 512 x 8 | 0.303 (0.302-0.313) | 0.364 (0.359-0.366), 64 | 0.077 (0.077-0.079), 3.93×, 4.74× | 0.153 (0.153-0.157), 1.98×, 2.39× |
| 8 x 512 | 0.453 (0.453-0.454) | 0.541 (0.541-0.541), 64 | 0.108 (0.107-0.109), 4.18×, 5.00× | 0.170 (0.170-0.171), 2.67×, 3.18× |
| 8 x 514 | 0.451 (0.451-0.451) | 0.542 (0.542-0.542), 64 | 0.105 (0.105-0.106), 4.28×, 5.14× | 0.163 (0.163-0.164), 2.77×, 3.32× |
| 256 x 8 | 0.296 (0.296-0.304) | 0.351 (0.351-0.355), 64 | 0.077 (0.077-0.077), 3.86×, 4.59× | 0.153 (0.153-0.153), 1.93×, 2.30× |
| 8 x 256 | 0.453 (0.453-0.454) | 0.542 (0.542-0.542), 64 | 0.105 (0.104-0.105), 4.32×, 5.16× | 0.169 (0.169-0.170), 2.67×, 3.20× |
| 256 x 16 | 0.295 (0.295-0.296) | 0.340 (0.336-0.364), 64 | 0.096 (0.096-0.099), 3.08×, 3.54× | 0.152 (0.151-0.152), 1.95×, 2.25× |
| 16 x 256 | 0.342 (0.341-0.342) | 0.433 (0.433-0.433), 64 | 0.098 (0.098-0.098), 3.50×, 4.44× | 0.157 (0.157-0.157), 2.17×, 2.75× |
| 256 x 128 | 2.089 (2.087-2.093) | 0.481 (0.481-0.483), 32 | 0.235 (0.235-0.236), 8.87×, 2.05× | 0.298 (0.297-0.298), 7.02×, 1.62× |
| 128 x 256 | 2.522 (2.519-2.596) | 0.596 (0.595-0.613), 16 | 0.232 (0.231-0.233), 10.90×, 2.57× | 0.306 (0.305-0.307), 8.26×, 1.95× |
| 128 x 128 | 2.074 (2.012-2.136) | 0.461 (0.451-0.465), 32 | 0.233 (0.218-0.236), 9.01×, 1.97× | 0.300 (0.288-0.304), 6.91×, 1.55× |
| 256 x 256 | 2.649 (2.647-2.650) | 0.662 (0.662-0.662), 16 | 0.295 (0.295-0.296), 8.97×, 2.24× | 0.364 (0.364-0.364), 7.27×, 1.82× |
| 512 x 512 | 3.758 (3.724-3.759) | 0.882 (0.869-0.883), 8 | 0.375 (0.364-0.377), 9.97×, 2.34× | 0.486 (0.480-0.486), 7.74×, 1.82× |
| 2048 x 2048 | 7.875 (7.867-8.127) | 2.101 (2.084-2.424), 8 | 1.210 (1.199-1.363), 6.53×, 1.74× | 1.529 (1.527-1.655), 5.15×, 1.37× |
| 250 x 250 | 0.596 (0.579-0.610) | 0.580 (0.580-0.598), 32 | 0.261 (0.261-0.265), 2.25×, 2.22× | 0.302 (0.301-0.302), 1.98×, 1.92× |
| 500 x 500 | 0.974 (0.973-1.006) | 0.617 (0.615-0.641), 32 | 0.274 (0.274-0.287), 3.55×, 2.25× | 0.305 (0.304-0.316), 3.19×, 2.02× |
| 2000 x 2000 | 5.748 (5.742-5.756) | 1.068 (1.064-1.074), 16 | 0.750 (0.745-0.766), 7.66×, 1.43× | 0.807 (0.799-0.808), 7.13×, 1.33× |
| 4096 x 64 | 3.518 (3.513-3.670) | 0.566 (0.559-0.583), 64 | 0.352 (0.351-0.372), 10.01×, 1.59× | 0.375 (0.375-0.396), 9.39×, 1.49× |
| 64 x 4096 | 3.238 (3.238-3.263) | 2.135 (2.132-2.149), 8 | 0.554 (0.553-0.555), 5.85×, 3.86× | 1.034 (1.033-1.035), 3.13×, 2.07× |
| 1 x 1 | 7.421 (7.418-7.424) | 16.891 (16.890-16.900), 8 | 10.598 (10.598-10.599), 0.70×, 1.59× | 8.306 (8.306-8.307), 0.89×, 2.03× |
| 2 x 2 | 2.588 (2.587-2.589) | 5.033 (5.031-5.033), 64 | 3.467 (3.466-3.467), 0.75×, 1.45× | 2.793 (2.793-2.793), 0.93×, 1.80× |
| 3 x 3 | 1.515 (1.514-1.518) | 2.685 (2.681-2.772), 16 | 1.940 (1.940-1.940), 0.78×, 1.38× | 1.655 (1.655-1.655), 0.92×, 1.62× |
| 4 x 4 | 1.032 (1.032-1.033) | 1.702 (1.702-1.703), 8 | 0.721 (0.721-0.721), 1.43×, 2.36× | 0.558 (0.557-0.559), 1.85×, 3.05× |
| 5 x 5 | 0.909 (0.907-0.909) | 1.416 (1.412-1.420), 64 | 0.819 (0.819-0.819), 1.11×, 1.73× | 0.690 (0.685-0.690), 1.32×, 2.06× |
| 7 x 7 | 0.717 (0.717-0.717) | 0.998 (0.997-1.006), 8 | 0.402 (0.402-0.402), 1.79×, 2.48× | 0.339 (0.337-0.339), 2.12×, 2.96× |
| 8 x 8 | 0.534 (0.534-0.550) | 0.740 (0.740-0.761), 64 | 0.210 (0.208-0.214), 2.54×, 3.52× | 0.238 (0.237-0.244), 2.24×, 3.10× |
| 9 x 9 | 0.548 (0.548-0.565) | 0.743 (0.743-0.764), 64 | 0.398 (0.397-0.412), 1.38×, 1.87× | 0.345 (0.345-0.356), 1.59×, 2.15× |
| 12 x 12 | 0.409 (0.409-0.409) | 0.530 (0.530-0.532), 64 | 0.226 (0.225-0.226), 1.81×, 2.35× | 0.179 (0.179-0.179), 2.28×, 2.96× |
| 15 x 15 | 0.417 (0.416-0.417) | 0.513 (0.512-0.519), 16 | 0.134 (0.133-0.134), 3.10×, 3.86× | 0.187 (0.187-0.191), 2.23×, 2.74× |
| 256 x 1 | 0.105 (0.104-0.106) | 0.213 (0.213-0.219), 64 | 0.374 (0.374-0.385), 0.28×, 0.57× | 0.388 (0.388-0.390), 0.27×, 0.55× |
| 256 x 3 | 0.308 (0.307-0.308) | 0.374 (0.374-0.386), 64 | 0.360 (0.360-0.361), 0.85×, 1.04× | 0.368 (0.362-0.368), 0.84×, 1.02× |
| 3 x 256 | 0.906 (0.906-1.008) | 1.233 (1.230-1.267), 64 | 0.999 (0.999-1.029), 0.91×, 1.23× | 0.996 (0.995-0.996), 0.91×, 1.24× |
| 256 x 9 | 0.295 (0.295-0.304) | 0.345 (0.345-0.356), 64 | 0.176 (0.176-0.182), 1.68×, 1.96× | 0.207 (0.207-0.213), 1.42×, 1.67× |
| 256 x 15 | 0.296 (0.295-0.315) | 0.338 (0.337-0.340), 64 | 0.104 (0.104-0.104), 2.84×, 3.24× | 0.161 (0.160-0.161), 1.85×, 2.11× |
| 257 x 8 | 0.297 (0.297-0.306) | 0.363 (0.363-0.374), 64 | 0.081 (0.081-0.081), 3.66×, 4.47× | 0.159 (0.159-0.159), 1.87×, 2.28× |
| 441 x 8 | 0.305 (0.304-0.305) | 0.355 (0.354-0.355), 64 | 0.079 (0.079-0.079), 3.86×, 4.49× | 0.158 (0.157-0.158), 1.93×, 2.25× |
| 8 x 441 | 0.451 (0.451-0.464) | 0.540 (0.540-0.556), 64 | 0.107 (0.107-0.107), 4.23×, 5.07× | 0.165 (0.165-0.165), 2.74×, 3.27× |

- **The clients' shapes** are the first nine rows. O6 gathers eight sequences at 512 x 8 and returns them at 8 x 512
  or, as spectra of 257 complex values, at 8 x 514; O10 has 8 or 16 lines of 256 frames; O2 has 128 transforms of 128.
  On AVX2 the kernel gains 3.08-4.32× over the plain loop where the matrix fits in L1, and 2.05-2.57× over
  the best blocks at 128 transforms, where the plain loop is another 4× behind.
- **The large shapes.** 256 x 128 is 128 KiB each way and leaves the L1; 512 x 512, 1 MiB, leaves the L2;
  2048 x 2048, 16 MiB, leaves the L3. The gain over the best blocks falls to 1.74× there and to 1.43× at
  2000 x 2000 (SSE2: 1.37× and 1.33×).
- **Where it loses to the plain loop:** a matrix under 4 values on a side. 1 x 1 to 3 x 3 give 0.70-0.78× on AVX2, a
  call into a call for a few moves, 3 to 4 ns; 256 x 3 and 3 x 256 give 0.85× and 0.91×. One row of 256 gives
  0.28×: it is a copy, which LLVM makes of the plain loop and the kernel does a value at a time.
- **The least gains** past that are of the ragged ones: 5 x 5 1.11×, 9 x 9 1.38× and 256 x 9 1.68×, where a ninth row
  costs a second row of blocks. SSE2 is faster than AVX2 at 12 x 12 and in the square ones under 8 or of 9.

What each departure from the approved design gives (ns a value; the C of GCC 13, `harness/odin/transbench`'s method in a C
program that was not kept). "As designed" goes one value at a time past the last block, and row of blocks by
row of blocks. It exchanges the halves at the end, the others at the start, which GCC compiles to the same shuffles:

| w x h | as designed | the last block backs up | and tiles of 32 columns | and tiles of 16: the kernel |
|---|---|---|---|---|
| 256 x 8 | 0.113 | 0.114 | 0.114 | 0.114 |
| 8 x 256 | 0.116 | 0.128 | 0.128 | 0.128 |
| 256 x 9 | 0.143 | 0.195 | 0.196 | 0.203 |
| 256 x 12 | 0.207 | 0.146 | 0.147 | 0.149 |
| 15 x 15 | 0.378 | 0.170 | 0.170 | 0.170 |
| 128 x 128 | 0.262 | 0.254 | 0.144 | 0.157 |
| 256 x 256 | 0.332 | 0.361 | 0.279 | 0.231 |
| 512 x 512 | 0.473 | 0.478 | 0.391 | 0.314 |
| 2048 x 2048 | 1.313 | 1.289 | 0.985 | 0.990 |
| 2000 x 2000 | 1.132 | 1.033 | 0.735 | 0.771 |
| 128 x 128, SSE2 | 0.516 | 0.509 | 0.189 | 0.191 |
| 2048 x 2048, SSE2 | 2.280 | 2.278 | 1.237 | 1.216 |

- As designed it lost to scalar blocks at 2000 x 2000 (1.132 against 1.041 ns) and, on SSE2, at 2048 x 2048 (2.280
  against 1.548).
- One row too many costs more than as designed (256 x 9); four (256 x 12) and seven (15 x 15) cost less. 8 x 256 costs GCC's C
  10 % more, in the loop around each block.

With interleaved sequences, the table of the section above again with the kernel (`harness/odin/obench`, ns per transform,
best of 9 rounds):

| m | count | scalar | transform alone | with the prototype's 8 x 8 | with the kernel |
|---|---|---|---|---|---|
| 64 | 128 | 383 | 168 | 238 (1.61×) | 223 (1.72×) |
| 128 | 128 | 891 | 376 | 567 (1.57×) | 538 (1.66×) |
| 256 | 128 | 1948 | 957 | 1424 (1.37×) | 1303 (1.50×) |
| 512 | 64 | 4481 | 1884 | 2889 (1.55×) | 2737 (1.64×) |
| 1024 | 32 | 9644 | 3581 | 5655 (1.71×) | 5459 (1.77×) |

The real FFT of 512 (O6), eight at once with the split in scalar: 697 ns with the kernel, 728 with the prototype, 2132
the scalar (3.06× and 2.93×). For O10, eight lines of 256 frames there and back cost 2048 x (0.077 + 0.105) = 373 ns, 47 ns a
cascade, so its 169 ns of eight lines interleaved would be 216 (computed, not measured; the prototype with its own
transpositions: 222).

Every language beside NVOL's assembly (`harness/bench-family.sh transpose`, WSL Arch, right after; user-mode instructions /
cycles a call, the others as their difference). `transpose` is 8 rows of `size` values, `transpose_back` `size` rows
of 8, `transpose_square` `size` x `size`; path 1 is AVX2, 0 is SSE2:

| op | size | path | asm | gcc | clang | gxx | clangxx | rust | odin |
|---|---|---|---|---|---|---|---|---|---|
| transpose | 16 | 1 | 234 / 73.6 | +2% / +0% | -21% / -24% | +2% / +0% | -22% / -24% | -19% / -19% | -19% / -19% |
| transpose | 16 | 0 | 363 / 87.8 | +3% / +14% | -13% / -12% | — | — | — | -12% / -12% |
| transpose | 64 | 1 | 606 / 216.1 | +2% / -1% | -21% / -32% | +2% / -1% | -21% / -32% | -20% / -30% | -20% / -29% |
| transpose | 64 | 0 | 1272 / 299.3 | +5% / +15% | -11% / -9% | — | — | — | -11% / -11% |
| transpose | 256 | 1 | 2094 / 793.1 | +2% / +2% | -21% / -31% | +2% / +2% | -21% / -33% | -21% / -32% | -21% / -32% |
| transpose | 256 | 0 | 4908 / 1167.1 | +5% / +16% | -10% / -9% | — | — | — | -10% / -9% |
| transpose_back | 16 | 1 | 262 / 77.7 | +1% / +9% | -21% / -22% | +1% / +8% | -22% / -22% | -19% / -18% | -19% / -15% |
| transpose_back | 16 | 0 | 407 / 96.8 | +1% / +16% | -13% / -13% | — | — | — | -12% / -9% |
| transpose_back | 64 | 1 | 790 / 243.6 | +1% / +9% | -20% / -25% | +1% / +9% | -20% / -25% | -19% / -20% | -20% / -17% |
| transpose_back | 64 | 0 | 1391 / 324.5 | +2% / +13% | -11% / -5% | — | — | — | -10% / -11% |
| transpose_back | 256 | 1 | 2902 / 917.5 | +1% / +10% | -19% / -24% | +1% / +10% | -20% / -25% | -19% / -20% | -20% / -16% |
| transpose_back | 256 | 0 | 5327 / 1250.8 | +2% / +10% | -10% / -9% | — | — | — | -10% / -10% |
| transpose_square | 16 | 1 | 386 / 123.8 | +1% / -1% | -21% / -27% | +1% / -2% | -22% / -27% | -20% / -23% | -20% / -20% |
| transpose_square | 16 | 0 | 647 / 152.2 | +4% / +13% | -12% / -9% | — | — | — | -11% / -9% |
| transpose_square | 64 | 1 | 4946 / 1610.6 | +1% / -2% | -20% / -29% | +1% / -1% | -20% / -30% | -20% / -25% | -20% / -25% |
| transpose_square | 64 | 0 | 9224 / 2231.8 | +6% / +9% | -10% / -7% | — | — | — | -10% / -7% |
| transpose_square | 256 | 1 | 77186 / 33377.0 | +1% / +5% | -20% / -6% | +1% / +7% | -20% / -4% | -20% / +19% | -21% / +23% |
| transpose_square | 256 | 0 | 145772 / 43251.4 | +6% / +4% | -10% / -3% | — | — | — | -10% / -1% |

- **On AVX2, NVOL's assembly and GCC are behind LLVM.** Clang, Rust and Odin take 15-33 % fewer cycles than the
  assembly at every size but 256 x 256. A block joins two halves as it loads them. LLVM makes each pair a load and a
  `vinsertf128` from memory, which needs no shuffle port on this CPU; the assembly and GCC make it two broadcasts and a
  `vperm2i128`, which does: 24 uops for the one shuffle port, not 16. The lowering that would close it is in
  [PENDING](../PENDING.md#phase-o-oceanography-mirais-water-2026-12-02) (O5).
- **At 256 x 256 Rust and Odin take 19 % and 23 % more cycles** than the assembly with 20 % fewer instructions, and
  Clang 6 % fewer. The cause was not looked for.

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

Measured on 2026-12-24 with other sessions open, and again the same day on an idle machine: no median moved more
than 1.3 %. The table is of the first run.

`nvol_mollify27_row_f32` (`nvol/kernels/mollify27.py`), a call a row, against mirai's `vof_mollify`
copied with its arrays and its strides:

```sh
odin run harness/odin/mollbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
```

The grid is a cylinder of cells, from 8 to 32 across, which is what mirai allows; 24 is its default. A
row holds as many cells as the grid has across. The forms run interleaved, in five rounds; the time of
a round is the best of 5 laps of about 2 ms. The table gives ns a cell that is not a wall: the median of
the rounds, their range, and the median of the gains over mirai's loop, each taken within its round.
Every form gives the scalar's bits. A second run gave medians within 2 % of these in every column.

| across | rows | cells | with no wall near | mirai's loop | the loop, padded arrays | the kernel, AVX2 | AVX2, `field` copied first | the kernel, SSE2 |
|---|---|---|---|---|---|---|---|---|
| 3 | 2 | 18 | 1 | 116.02 (115.61-119.03) | 44.84 (44.83-44.86), 2.6× | 38.78 (38.77-38.80), 3.0× | 39.83 (39.75-39.86), 2.9× | 36.60 (36.58-36.61), 3.2× |
| 5 | 4 | 84 | 15 | 121.80 (121.63-125.47) | 42.34 (42.11-43.59), 2.9× | 17.98 (17.98-18.52), 6.8× | 18.81 (18.80-19.35), 6.5× | 15.78 (15.77-16.24), 7.7× |
| 8 | 7 | 364 | 144 | 121.68 (121.64-121.75) | 41.48 (41.38-41.58), 2.9× | 5.93 (5.92-6.10), 20.5× | 6.39 (6.39-6.40), 19.0× | 10.15 (10.15-10.15), 12.0× |
| 9 | 8 | 552 | 259 | 120.65 (120.59-120.66) | 40.82 (40.73-41.60), 3.0× | 8.89 (8.89-8.89), 13.6× | 9.53 (9.53-9.53), 12.7× | 11.78 (11.77-11.78), 10.2× |
| 12 | 11 | 1232 | 680 | 121.63 (121.62-121.73) | 40.07 (39.99-40.08), 3.0× | 7.31 (7.30-7.31), 16.6× | 7.81 (7.81-7.82), 15.6× | 9.27 (9.27-9.27), 13.1× |
| 15 | 14 | 2478 | 1573 | 120.83 (120.76-120.85) | 39.36 (39.34-39.40), 3.1× | 5.81 (5.81-5.81), 20.8× | 6.29 (6.29-6.30), 19.2× | 8.98 (8.98-8.98), 13.5× |
| 16 | 15 | 3120 | 2072 | 120.34 (120.29-120.36) | 39.09 (39.08-40.27), 3.1× | 5.29 (5.29-5.29), 22.8× | 5.76 (5.76-5.76), 20.9× | 7.93 (7.93-8.05), 15.2× |
| 20 | 18 | 5688 | 4080 | 120.23 (120.17-124.10) | 38.77 (38.76-38.77), 3.1× | 5.57 (5.56-5.58), 21.6× | 5.99 (5.99-6.00), 20.1× | 7.60 (7.60-7.60), 15.8× |
| 24 | 22 | 9856 | 7476 | 119.92 (119.89-119.98) | 38.45 (38.45-38.46), 3.1× | 4.62 (4.62-4.62), 26.0× | 4.99 (4.99-4.99), 24.0× | 7.55 (7.54-7.55), 15.9× |
| 28 | 26 | 16016 | 12700 | 119.63 (119.52-123.04) | 38.17 (38.17-39.31), 3.1× | 4.92 (4.92-5.06), 24.3× | 5.27 (5.26-5.42), 22.7× | 7.16 (7.16-7.36), 16.7× |
| 31 | 29 | 21721 | 17612 | 119.64 (119.54-123.13) | 38.07 (38.07-38.09), 3.1× | 4.36 (4.35-4.48), 27.4× | 4.68 (4.66-4.82), 25.6× | 7.27 (7.27-7.49), 16.4× |
| 32 | 30 | 24360 | 19952 | 119.41 (119.38-119.44) | 37.98 (37.97-37.99), 3.1× | 4.10 (4.10-4.10), 29.1× | 4.41 (4.40-4.41), 27.1× | 6.83 (6.83-6.83), 17.5× |

- **No row of these loses.** The least gain at mirai's sizes is at 9 across, 13.6× on AVX2 and 10.2× on
  SSE2: a row is there a vector and a tail that computes 7 of its 8 cells again. 3 and 5 across are not
  mirai's. They show the rows under a vector, where the gain falls to 3.0× and 6.8× and where AVX2, which
  calls the SSE2 code, is slower than SSE2 alone.
- **A tail costs.** 28 across takes 4.92 ns a cell against 4.62 at 24 and 4.10 at 32; 20 takes 5.57
  against 5.29 at 16.
- **Part of the gain is the layout.** The same scalar loop on the padded arrays, with no test of the
  borders, is already 3.1× mirai's; the lanes give the other 8.3× at 24 across and 9.3× at 32.
- **What the caller pays.** mirai's `f` has no padding, so either it moves to a padded field or it
  copies `f` before each call of the mollifier: the column with the copy, 7-9 % over the kernel alone at
  mirai's sizes. `solid` as masks and `near_wall` are made when the walls are, and are not in the times.
- mirai's report gives 103-108 ns a cell for its loop over every cell of the box, walls included. Here
  119.41 ns over the 24360 cells of 30720 that are not walls are 95 ns a cell of the box.
- **In a step of mirai (an estimate, not measured).** `vof_mollify` takes 16.1 % of a `Minimal` step with
  Capillary at 24 cells, and 13.8 % of a `Complete` one at 32
  ([report](2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)). With the copy the steps would lose
  0.161 x (1 - 1/24.0) = 15.4 % and 0.138 x (1 - 1/27.1) = 13.3 % of their time.

Every language beside NVOL's assembly (`harness/bench-family.sh mollify27`, WSL Arch, right after;
user-mode instructions / cycles a call, the others as their difference). `mollify27` is a row with no wall
near, `mollify27_walls` one with a wall near every cell; path 1 is AVX2, 0 is SSE2:

| op | size | path | asm | gcc | clang | gxx | clangxx | rust | odin |
|---|---|---|---|---|---|---|---|---|---|
| mollify27 | 16 | 1 | 206 / 113.2 | +8% / +1% | -3% / -6% | +8% / +1% | -4% / -7% | +0% / +2% | -3% / +1% |
| mollify27 | 16 | 0 | 514 / 217.9 | -18% / -6% | -23% / -8% | — | — | — | -22% / -7% |
| mollify27 | 32 | 1 | 328 / 191.0 | +10% / +3% | +1% / +7% | +10% / +3% | +1% / +7% | +3% / +8% | +1% / +7% |
| mollify27 | 32 | 0 | 942 / 409.2 | -18% / -4% | -23% / -5% | — | — | — | -23% / -5% |
| mollify27 | 256 | 1 | 2036 / 1383.6 | +13% / +5% | +7% / +11% | +13% / +5% | +7% / +12% | +7% / +12% | +7% / +12% |
| mollify27 | 256 | 0 | 6934 / 3098.5 | -19% / -2% | -23% / -2% | — | — | — | -23% / -2% |
| mollify27_walls | 16 | 1 | 568 / 230.5 | +3% / +10% | -14% / -5% | +3% / +10% | -15% / -5% | -12% / -1% | -14% / -0% |
| mollify27_walls | 16 | 0 | 1284 / 442.0 | +10% / +10% | -8% / -4% | — | — | — | -13% / -8% |
| mollify27_walls | 32 | 1 | 1066 / 438.5 | +2% / +9% | -14% / -3% | +2% / +9% | -15% / -4% | -13% / -2% | -14% / -0% |
| mollify27_walls | 32 | 0 | 2496 / 864.4 | +10% / +10% | -8% / -3% | — | — | — | -13% / -8% |
| mollify27_walls | 256 | 1 | 8038 / 3384.6 | +2% / +10% | -14% / -3% | +2% / +12% | -15% / -3% | -13% / -2% | -14% / +0% |
| mollify27_walls | 256 | 0 | 19464 / 6784.8 | +10% / +10% | -8% / -3% | — | — | — | -14% / -8% |

- GCC's C is up to 12 % over the assembly in cycles where every term is chosen by masks: it computes
  masked neighbours before the sum and spills them. On AVX2, Clang, Rust and Odin are up to 12 % over it
  in the longest rows with no wall; the cause was not looked for. With walls they are at most 5 % under it.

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
