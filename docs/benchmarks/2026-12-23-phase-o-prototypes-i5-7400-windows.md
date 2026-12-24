# Phase O, prototypes of O5-O13 — i5-7400 (AVX2), Windows 10

What the open kernels of phase O ([PENDING](../PENDING.md#phase-o-oceanography-mirais-water-2026-12-02))
could gain, measured on prototypes before any of them is designed in the IR. Only the sections
"O12, the kernel", "O5, the kernel", "O5, with strides", "O6, the kernel", "O10, the kernel" and "O11, the kernel" and the last rows of O7 are about kernels of NVOL.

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
cascade, so its 169 ns of eight lines interleaved would be 216 (computed; the prototype with its own
transpositions: 222; the kernel with these, measured below: 199).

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
  `vperm2i128`, which does: 24 uops for the one shuffle port, not 16. The lowering that closes it at
  8 rows came later the same day: "O5: the halves of a block joined from memory", below.
- **At 256 x 256 Rust and Odin take 19 % and 23 % more cycles** than the assembly with 20 % fewer instructions, and
  Clang 6 % fewer. The cause was not looked for.

## O5, with strides

Measured on 2026-12-24 on an idle machine. `nvol_transpose_strided_f32` moves rows that start a stride apart, and
`nvol_transpose_f32` those that lie one after another. The generator writes their blocks once and emits them for each.

**O10's short chunks,** the reason for it (`harness/odin/biquadbench`, the method of "O10, the kernel" below). ns a call for eight
cascades, the transpositions there and back included, and the gain over mirai's loop. "Packed" is from lines `frames`
apart. The next column is from lines 256 apart without strides, which moves all their columns; "with strides" is from
the same lines. A second run gave medians within 6 % of these.

| stages | frames | scalar | packed, AVX2 | from lines 256 apart: all their columns | with strides, AVX2 | packed, SSE2 | all the columns | with strides, SSE2 |
|---|---|---|---|---|---|---|---|---|
| 3 | 1 | 77 (77-77) | 51 (51-52), 1.50× | 361 (360-362), 0.21× | 55 (54-55), 1.42× | 49 (49-49), 1.58× | 656 (656-656), 0.12× | 49 (49-51), 1.57× |
| 3 | 2 | 112 (112-116) | 65 (65-67), 1.73× | 369 (369-379), 0.30× | 70 (70-70), 1.61× | 64 (64-66), 1.76× | 668 (667-677), 0.17× | 66 (66-66), 1.70× |
| 3 | 4 | 191 (191-191) | 58 (58-58), 3.32× | 379 (379-381), 0.50× | 60 (60-62), 3.17× | 63 (63-65), 3.03× | 682 (682-702), 0.28× | 65 (65-67), 2.96× |
| 3 | 8 | 348 (348-348) | 74 (74-76), 4.71× | 395 (395-395), 0.88× | 72 (71-72), 4.86× | 107 (107-107), 3.26× | 718 (718-739), 0.48× | 105 (105-108), 3.31× |
| 3 | 16 | 665 (665-684) | 122 (122-122), 5.43× | 433 (433-434), 1.53× | 119 (119-119), 5.60× | 193 (193-193), 3.44× | 782 (782-783), 0.85× | 191 (191-191), 3.47× |
| 3 | 32 | 1288 (1284-1289) | 218 (218-218), 5.91× | 512 (512-528), 2.51× | 219 (219-219), 5.88× | 368 (368-368), 3.50× | 918 (916-945), 1.40× | 368 (367-368), 3.50× |
| 3 | 64 | 2589 (2576-2601) | 415 (415-416), 6.23× | 671 (671-671), 3.86× | 419 (418-430), 6.19× | 721 (721-742), 3.59× | 1193 (1192-1225), 2.17× | 722 (722-744), 3.59× |
| 3 | 256 | 10165 (10152-10173) | 1606 (1605-1607), 6.33× | 1608 (1608-1609), 6.32× | 1618 (1616-1619), 6.28× | 2898 (2896-2899), 3.51× | 2895 (2895-2897), 3.51× | 2903 (2901-2903), 3.50× |
| 4 | 1 | 76 (76-79) | 54 (54-54), 1.41× | 364 (364-375), 0.21× | 57 (57-58), 1.35× | 52 (52-53), 1.47× | 661 (661-680), 0.12× | 52 (52-54), 1.46× |
| 4 | 2 | 137 (137-141) | 68 (68-70), 2.01× | 374 (373-396), 0.37× | 73 (73-75), 1.89× | 69 (69-72), 1.97× | 672 (672-692), 0.20× | 72 (72-76), 1.89× |
| 4 | 4 | 289 (289-297) | 63 (62-64), 4.64× | 384 (384-395), 0.75× | 65 (65-65), 4.46× | 78 (78-78), 3.72× | 699 (698-719), 0.41× | 79 (79-81), 3.67× |
| 4 | 8 | 666 (666-685) | 81 (81-84), 8.21× | 404 (403-404), 1.65× | 79 (79-79), 8.41× | 132 (132-136), 5.03× | 746 (746-769), 0.89× | 132 (132-136), 5.04× |
| 4 | 16 | 1424 (1424-1424) | 138 (138-138), 10.36× | 447 (447-448), 3.19× | 134 (133-134), 10.61× | 243 (243-243), 5.86× | 833 (833-834), 1.71× | 244 (243-251), 5.84× |
| 4 | 32 | 2971 (2970-2971) | 241 (241-241), 12.32× | 536 (536-537), 5.54× | 243 (243-243), 12.24× | 468 (467-468), 6.35× | 1016 (1016-1018), 2.92× | 469 (469-469), 6.34× |
| 4 | 64 | 5976 (5976-6153) | 460 (460-473), 13.00× | 718 (717-739), 8.32× | 474 (474-474), 12.61× | 920 (920-948), 6.49× | 1393 (1389-1396), 4.29× | 920 (920-922), 6.49× |
| 4 | 256 | 24023 (24022-24024) | 1771 (1771-1772), 13.56× | 1774 (1774-1775), 13.54× | 1784 (1784-1784), 13.46× | 3700 (3697-3702), 6.49× | 3692 (3684-3705), 6.51× | 3711 (3709-3712), 6.47× |
| 5 | 1 | 97 (97-97) | 57 (57-58), 1.72× | 366 (365-378), 0.27× | 59 (59-60), 1.64× | 55 (55-55), 1.77× | 662 (662-663), 0.15× | 55 (55-55), 1.76× |
| 5 | 2 | 175 (175-175) | 72 (72-72), 2.43× | 378 (376-378), 0.46× | 76 (76-76), 2.29× | 76 (75-76), 2.31× | 679 (679-680), 0.26× | 78 (78-79), 2.23× |
| 5 | 4 | 366 (366-377) | 68 (68-68), 5.38× | 391 (390-403), 0.94× | 71 (70-71), 5.20× | 91 (91-91), 4.03× | 712 (711-713), 0.51× | 92 (92-92), 3.97× |
| 5 | 8 | 745 (745-745) | 92 (92-94), 8.13× | 414 (413-415), 1.80× | 90 (89-90), 8.32× | 156 (156-156), 4.78× | 768 (761-769), 0.97× | 156 (156-156), 4.79× |
| 5 | 16 | 1554 (1551-1599) | 156 (156-156), 9.99× | 467 (466-467), 3.33× | 152 (151-157), 10.25× | 287 (287-297), 5.41× | 879 (878-910), 1.77× | 286 (286-295), 5.43× |
| 5 | 32 | 3066 (3065-3155) | 279 (279-288), 10.97× | 574 (574-591), 5.34× | 281 (280-281), 10.93× | 551 (551-552), 5.56× | 1103 (1102-1104), 2.78× | 553 (553-554), 5.55× |
| 5 | 64 | 6094 (6090-6422) | 534 (534-550), 11.40× | 790 (790-814), 7.71× | 539 (538-554), 11.32× | 1084 (1083-1115), 5.62× | 1606 (1604-1606), 3.80× | 1088 (1088-1089), 5.60× |
| 5 | 256 | 24267 (24260-24273) | 2070 (2070-2132), 11.72× | 2073 (2073-2134), 11.71× | 2084 (2083-2145), 11.65× | 4333 (4331-4338), 5.60× | 4338 (4336-4340), 5.59× | 4338 (4333-4340), 5.60× |

- **With strides it gains from the first frame at every count of stages:** at 1, 2, 4 and 8 frames, 1.42×, 1.61×, 3.17×
  and 4.86× on AVX2 at 3 stages, where moving all the columns gave 0.21×, 0.30×, 0.50× and 0.88×. The least is 1.35× on AVX2
  (4 stages, 1 frame) and 1.46× on SSE2.
- It costs up to 5 ns more than lines already packed, and nothing past that from 8 frames on (within 3 %).
- Over 256 frames there are no gaps, and it takes what `nvol_transpose_f32` does, within 1 %.

**`nvol_transpose_f32` keeps its times,** since it keeps its code: `generated/` only gains lines, but for two of data at the end of an
unwind table. ns a value in Odin on AVX2, programs of before and of now run in turn, five rounds: the median, its range, and the
change. The last column is a form that was rejected, where it was a call to the strided entry (`archive/transpose_called.py`):

| w x h | before | now | second run | as a call to the other |
|---|---|---|---|---|
| 512 x 8 | 0.076 (0.073-0.076) | 0.077 (0.077-0.079) +1.9 % | -1.2 % | +0.4 % |
| 8 x 512 | 0.095 (0.092-0.097) | 0.097 (0.094-0.100) +2.9 % | +0.6 % | +7.2 % |
| 8 x 514 | 0.107 (0.103-0.108) | 0.107 (0.105-0.110) -0.3 % | -0.1 % | +5.2 % |
| 256 x 8 | 0.077 (0.075-0.077) | 0.079 (0.077-0.079) +2.9 % | +2.8 % | +0.7 % |
| 8 x 256 | 0.096 (0.093-0.097) | 0.098 (0.096-0.099) +2.2 % | +1.2 % | +9.1 % |
| 256 x 16 | 0.089 (0.086-0.090) | 0.090 (0.087-0.093) +0.8 % | +0.1 % | +0.9 % |
| 16 x 256 | 0.084 (0.082-0.086) | 0.084 (0.082-0.086) -0.1 % | -0.2 % | +0.6 % |
| 256 x 128 | 0.161 (0.153-0.172) | 0.159 (0.155-0.170) -1.1 % | -5.6 % | -1.1 % |
| 128 x 256 | 0.175 (0.165-0.182) | 0.170 (0.167-0.181) -2.9 % | -5.1 % | -1.2 % |
| 128 x 128 | 0.153 (0.153-0.156) | 0.152 (0.150-0.155) -0.6 % | +2.5 % | -0.8 % |
| 256 x 256 | 0.224 (0.216-0.229) | 0.225 (0.215-0.234) +0.6 % | -0.6 % | +1.6 % |
| 512 x 512 | 0.309 (0.280-0.312) | 0.308 (0.296-0.313) -0.2 % | -1.6 % | +0.8 % |
| 2048 x 2048 | 1.008 (0.983-1.014) | 1.007 (1.003-1.025) -0.1 % | +0.0 % | -1.2 % |
| 250 x 250 | 0.266 (0.256-0.268) | 0.265 (0.259-0.269) -0.6 % | +0.2 % | +1.0 % |
| 500 x 500 | 0.242 (0.237-0.251) | 0.253 (0.241-0.260) +4.8 % | +1.5 % | +0.4 % |
| 2000 x 2000 | 0.773 (0.731-0.780) | 0.784 (0.774-0.798) +1.4 % | -0.2 % | +0.9 % |
| 4096 x 64 | 0.243 (0.229-0.256) | 0.246 (0.242-0.260) +0.9 % | -2.7 % | +0.4 % |
| 64 x 4096 | 0.431 (0.396-0.439) | 0.433 (0.415-0.451) +0.6 % | +0.7 % | +0.7 % |
| 1 x 1 | 10.630 (10.326-11.185) | 10.615 (10.312-10.940) -0.1 % | -0.1 % | +16.2 % |
| 2 x 2 | 3.401 (3.304-3.407) | 3.393 (3.294-3.495) -0.2 % | -0.4 % | +11.3 % |
| 3 x 3 | 1.934 (1.879-1.937) | 1.935 (1.879-1.995) +0.0 % | -0.2 % | +8.7 % |
| 4 x 4 | 0.704 (0.684-0.704) | 0.704 (0.689-0.725) -0.0 % | -0.1 % | +7.5 % |
| 5 x 5 | 0.838 (0.814-0.838) | 0.852 (0.838-0.873) +1.7 % | +5.8 % | +10.3 % |
| 7 x 7 | 0.402 (0.400-0.412) | 0.424 (0.412-0.431) +5.7 % | -7.4 % | +11.4 % |
| 8 x 8 | 0.188 (0.187-0.194) | 0.194 (0.193-0.234) +3.0 % | -0.7 % | +7.9 % |
| 9 x 9 | 0.399 (0.396-0.409) | 0.407 (0.407-0.448) +2.0 % | -1.9 % | +8.9 % |
| 12 x 12 | 0.220 (0.201-0.225) | 0.206 (0.206-0.231) -6.4 % | -10.3 % | +14.2 % |
| 15 x 15 | 0.144 (0.133-0.156) | 0.144 (0.136-0.153) +0.0 % | -7.8 % | +12.7 % |
| 256 x 1 | 0.388 (0.376-0.389) | 0.388 (0.373-0.389) -0.1 % | -1.1 % | -2.9 % |
| 256 x 3 | 0.366 (0.359-0.370) | 0.371 (0.358-0.372) +1.2 % | -0.0 % | -5.5 % |
| 3 x 256 | 0.999 (0.999-1.028) | 1.026 (0.997-1.027) +2.8 % | -0.2 % | +0.1 % |
| 256 x 9 | 0.167 (0.165-0.172) | 0.169 (0.161-0.173) +1.1 % | -1.1 % | +3.7 % |
| 256 x 15 | 0.098 (0.098-0.101) | 0.099 (0.099-0.101) +1.4 % | -2.8 % | +2.1 % |
| 257 x 8 | 0.081 (0.080-0.082) | 0.082 (0.080-0.083) +1.1 % | -1.6 % | +0.5 % |
| 441 x 8 | 0.076 (0.076-0.078) | 0.078 (0.078-0.079) +2.9 % | -0.1 % | +0.6 % |
| 8 x 441 | 0.099 (0.098-0.102) | 0.102 (0.098-0.102) +2.2 % | -2.6 % | +4.7 % |

- What moves between the runs is noise: 7 x 7 gives +5.7 % and then -7.4 %, 12 x 12 -6.4 % and -10.3 %, for the same instructions.
- **As a call it lost,** 5-9 % at 8 columns, 6-16 % under 16 x 16, and gained 3-6 % at 256 x 1 and 256 x 3. In NVOL's assembly and in
  the C of GCC and Clang too it took 0-6 % more cycles at 8 columns. A caller's w and h then take registers of their own beside
  the strides, and the call takes 1.7 ns. The price of the two copies is 0.6 KiB of code on SSE2 and 0.9 on AVX2.

## O5: the halves of a block joined from memory

Measured on 2026-12-24 on an idle machine. A block of 8 x 8 starts by joining two loads of 16 bytes, eight times. NVOL's assembly
(NASM, MASM and GNU as) and the C now write what LLVM made of it, 24 shuffles of the one shuffle port down to 16:

```
before   vbroadcasti128 ymm0, [rsi]              c4 e2 7d 5a 06            now   vmovdqu     xmm0, [rsi]              c5 fa 6f 06
         vbroadcasti128 ymm1, [rdx]              c4 e2 7d 5a 0a                  vinserti128 ymm0, ymm0, [rdx], 1     c4 e3 7d 38 02 01
         vperm2i128     ymm0, ymm0, ymm1, 0x20   c4 e3 7d 46 c1 20
```

`nvol_transpose_f32` in WSL Arch, user-mode instructions / cycles a call by `harness/asm/bench.c` and `harness/parity/count.c`, AVX2: the median
of five rounds, the builds of before and of after in turn, and their range; the change in this run and in a second one. `transpose` is 8 rows
of `size` values, `transpose_back` `size` rows of 8, `transpose_square` `size` x `size`:

| op | size | asm, before | after | | second run | GCC's C, before | after | | second run | Clang's C, after |
|---|---|---|---|---|---|---|---|---|---|---|
| transpose | 16 | 234 / 74.1 (73.6-81.4) | 218 / 69.1 (68.9-69.4) | -6.7 % | -6.0 % | 239 / 73.9 (73.8-75.5) | 229 / 71.7 (71.6-76.8) | -3.0 % | -3.5 % | 186 / 55.4 |
| transpose | 64 | 606 / 216.6 (216.0-218.8) | 542 / 164.5 (164.2-214.2) | -24.1 % | -24.8 % | 617 / 218.0 (214.5-224.7) | 571 / 168.4 (168.3-169.9) | -22.8 % | -18.7 % | 480 / 148.6 |
| transpose | 256 | 2094 / 793.1 (792.9-817.0) | 1838 / 560.0 (557.2-625.5) | -29.4 % | -28.6 % | 2129 / 806.9 (805.3-810.4) | 1939 / 579.1 (569.6-580.7) | -28.2 % | -29.0 % | 1656 / 544.7 |
| transpose_back | 16 | 262 / 77.7 (77.6-77.7) | 246 / 77.5 (77.5-78.7) | -0.3 % | -0.3 % | 265 / 84.9 (84.8-84.9) | 256 / 84.1 (84.0-85.5) | -0.9 % | -0.9 % | 208 / 61.3 |
| transpose_back | 64 | 790 / 249.1 (243.5-256.2) | 726 / 234.9 (232.3-240.0) | -5.7 % | -4.9 % | 799 / 267.1 (265.0-268.6) | 760 / 261.9 (256.3-289.8) | -1.9 % | -3.1 % | 634 / 195.2 |
| transpose_back | 256 | 2902 / 922.5 (920.4-1034.4) | 2646 / 868.5 (862.8-1072.5) | -5.9 % | -6.4 % | 2935 / 1014.4 (1009.1-1037.9) | 2776 / 958.1 (955.8-961.5) | -5.6 % | -6.2 % | 2338 / 704.0 |
| transpose_square | 16 | 386 / 123.8 (123.8-137.4) | 354 / 116.6 (115.7-120.4) | -5.8 % | -6.7 % | 391 / 122.8 (122.7-136.6) | 370 / 120.6 (120.6-126.6) | -1.8 % | -4.2 % | 306 / 89.2 |
| transpose_square | 64 | 4946 / 1611.9 (1607.5-1767.4) | 4434 / 1468.3 (1455.5-1546.3) | -8.9 % | -8.6 % | 5017 / 1592.3 (1581.9-1603.7) | 4666 / 1513.4 (1491.6-1609.6) | -5.0 % | -5.4 % | 3963 / 1159.2 |
| transpose_square | 256 | 77186 / 33554.7 (33123.5-34192.0) | 68994 / 33708.4 (33612.2-33889.1) | +0.5 % | -0.8 % | 78241 / 36297.5 (35469.7-36778.7) | 72610 / 36314.9 (35799.1-36907.2) | +0.0 % | -0.2 % | 61791 / 31789.8 |

- **At 8 rows it gains 28-29 % at 256 values and 19-25 % at 64** in both, 3-7 % at 16. At 256 the assembly is within 3 % of Clang's cycles, GCC's C
  within 6 %.
- **At `size` rows of 8 it gains less,** up to 6 %, and the assembly stays 23 % behind Clang at 256: it has 13 % more
  instructions. A row of blocks is there a single block, and the assembly reads or writes the stack 14 times around it; how much of the
  gap that is was not measured.
- **Past the L1 it gives nothing:** 256 x 256 within 1 %. No size loses past the noise.
- Clang's C, whose source changes too, keeps its instructions, and its cycles within 2 % but for `transpose_back` at 64 (+6.8 % in one run, whose
  rounds span 9 %).
- Only the two transpositions change: no other kernel joins two loads. Rust's and Odin's files are the same, since their LLVM already does it. MSVC's
  C was not measured.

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

## O6, the kernel

Measured on 2026-12-24 on an idle machine. `nvol_rfft_split_batch` and `nvol_rfft_merge_batch` (`nvol/kernels/rfft.py`)
against the loops of mirai's `fft_forward` and `fft_inverse`, copied, which run one sequence after another:

```sh
odin run harness/odin/rfftbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
```

ns a call, for all its sequences: the median of five rounds with the forms interleaved, and their range; the time of a round
is the best of 5 laps of about 2 ms. The gains are over the scalar, the median of those of each round. Every form of the
whole transform gives the scalar's bits. In a second run each of the 357 medians was within 3 % of these. A run before them,
with something else at work on the machine (medians up to 18 % apart), was set aside.

- **The kernels:** `nvol_transpose_f32`, `nvol_fft_complex_batch`, the split in the same array, `nvol_transpose_f32`, from
  contiguous signals to contiguous spectra; the inverse the other way, with the scaling by 1 / m in a loop at the end.
- **Scalar split:** the same chain without O6, mirai's loop on each sequence once it is interleaved: what the prototype did.
- The FFT's lanes come in eights, so 1, 2 and 4 sequences go as 8, the rest zeros.

The forward transform (512 real samples are the client's size):

| real samples | sequences | scalar | the kernels, AVX2 | scalar split, AVX2 | the kernels, SSE2 | scalar split, SSE2 |
|---|---|---|---|---|---|---|
| 128 | 1 | 488 (486-500) | 781 (781-804), 0.62× | 684 (683-703), 0.71× | 1508 (1507-1552), 0.32× | 1280 (1278-1317), 0.38× |
| 128 | 2 | 977 (974-982) | 781 (781-786), 1.25× | 747 (747-769), 1.30× | 1507 (1507-1554), 0.65× | 1342 (1341-1384), 0.73× |
| 128 | 4 | 1943 (1943-1945) | 781 (781-786), 2.49× | 874 (873-875), 2.22× | 1507 (1507-1508), 1.29× | 1469 (1468-1470), 1.32× |
| 128 | 8 | 3899 (3899-3903) | 781 (781-781), 4.99× | 1141 (1141-1142), 3.42× | 1508 (1507-1508), 2.59× | 1738 (1736-1738), 2.24× |
| 128 | 16 | 7786 (7772-7793) | 1537 (1532-1540), 5.07× | 2281 (2278-2285), 3.41× | 2940 (2938-2940), 2.65× | 3408 (3406-3408), 2.29× |
| 512 | 1 | 2364 (2352-2370) | 3949 (3939-3955), 0.60× | 3481 (3459-3485), 0.68× | 7080 (7077-7085), 0.33× | 6087 (6080-6089), 0.39× |
| 512 | 2 | 4730 (4700-4758) | 3952 (3928-3959), 1.20× | 3695 (3591-3707), 1.28× | 7085 (7074-7087), 0.67× | 6317 (6314-6322), 0.75× |
| 512 | 4 | 9457 (9372-9464) | 3956 (3953-3959), 2.39× | 4153 (4102-4157), 2.28× | 7086 (7073-7088), 1.33× | 6784 (6772-6786), 1.39× |
| 512 | 8 | 18813 (18797-19430) | 3946 (3941-4020), 4.77× | 5097 (5096-5218), 3.69× | 7085 (7081-7297), 2.65× | 7705 (7695-7933), 2.44× |
| 512 | 16 | 37812 (37679-37927) | 8838 (8783-9095), 4.28× | 11294 (11291-11616), 3.35× | 15040 (15032-15486), 2.51× | 16868 (16863-17369), 2.24× |
| 1024 | 1 | 5190 (5180-5215) | 10342 (10315-10375), 0.50× | 9036 (9016-9077), 0.58× | 17923 (17911-17930), 0.29× | 16055 (16051-16059), 0.32× |
| 1024 | 2 | 10430 (10382-10441) | 10370 (10228-10698), 1.01× | 9479 (9355-9506), 1.10× | 17902 (17763-17968), 0.58× | 16523 (16511-16530), 0.63× |
| 1024 | 4 | 20798 (20785-20946) | 10358 (10308-10382), 2.01× | 10465 (10332-10478), 2.00× | 17920 (17742-17961), 1.17× | 17418 (17405-17448), 1.19× |
| 1024 | 8 | 41574 (41574-41596) | 10366 (10215-10379), 4.01× | 12204 (12094-12223), 3.41× | 17919 (17895-17930), 2.32× | 19164 (19154-19174), 2.17× |
| 1024 | 16 | 83104 (83070-83670) | 26344 (26145-26489), 3.16× | 28957 (28945-28975), 2.87× | 46052 (45969-46167), 1.80× | 49140 (49100-50538), 1.69× |

The inverse:

| real samples | sequences | scalar | the kernels, AVX2 | scalar split, AVX2 | the kernels, SSE2 | scalar split, SSE2 |
|---|---|---|---|---|---|---|
| 128 | 1 | 485 (482-493) | 794 (794-795), 0.61× | 694 (694-694), 0.70× | 1533 (1531-1533), 0.32× | 1287 (1286-1288), 0.38× |
| 128 | 2 | 972 (971-975) | 804 (804-804), 1.21× | 763 (763-764), 1.27× | 1542 (1539-1543), 0.63× | 1355 (1354-1357), 0.72× |
| 128 | 4 | 1937 (1932-1987) | 822 (822-847), 2.36× | 900 (898-925), 2.15× | 1562 (1561-1607), 1.24× | 1490 (1490-1493), 1.30× |
| 128 | 8 | 3862 (3857-3875) | 862 (862-864), 4.47× | 1177 (1176-1180), 3.28× | 1601 (1600-1604), 2.41× | 1774 (1772-1774), 2.18× |
| 128 | 16 | 7736 (7724-7753) | 1711 (1706-1713), 4.53× | 2357 (2354-2360), 3.28× | 3112 (3109-3115), 2.48× | 3498 (3498-3628), 2.21× |
| 512 | 1 | 2330 (2327-2341) | 3836 (3817-3842), 0.61× | 3482 (3473-3484), 0.67× | 7105 (7096-7118), 0.33× | 6117 (6099-6122), 0.38× |
| 512 | 2 | 4657 (4648-4673) | 3893 (3886-3899), 1.20× | 3721 (3720-3721), 1.25× | 7141 (7139-7144), 0.65× | 6374 (6372-6379), 0.73× |
| 512 | 4 | 9309 (9231-9319) | 3976 (3974-3978), 2.34× | 4213 (4201-4321), 2.21× | 7226 (7188-7227), 1.29× | 6900 (6880-6905), 1.35× |
| 512 | 8 | 18721 (18630-18774) | 4131 (4059-4134), 4.53× | 5317 (5283-5323), 3.52× | 7386 (7377-7394), 2.53× | 7987 (7986-7993), 2.34× |
| 512 | 16 | 37560 (37475-37562) | 9601 (9410-9649), 3.91× | 12014 (11894-12024), 3.13× | 16319 (16058-16325), 2.30× | 17630 (17410-17654), 2.13× |
| 1024 | 1 | 5185 (5182-5198) | 9987 (9953-10016), 0.52× | 9118 (9099-9253), 0.57× | 18183 (18144-18739), 0.29× | 16162 (16144-16624), 0.32× |
| 1024 | 2 | 10420 (10398-10432) | 10081 (9953-10104), 1.03× | 9687 (9452-9708), 1.08× | 18262 (18101-18308), 0.57× | 16716 (16550-16744), 0.62× |
| 1024 | 4 | 20816 (20779-21390) | 10253 (10180-10598), 2.03× | 10816 (10737-11159), 1.92× | 18478 (18469-18985), 1.13× | 17812 (17802-18344), 1.17× |
| 1024 | 8 | 41543 (41504-41747) | 10696 (10672-10741), 3.89× | 12871 (12807-12899), 3.23× | 18871 (18682-18893), 2.20× | 19912 (19719-19945), 2.09× |
| 1024 | 16 | 83371 (83004-85696) | 26560 (25866-26689), 3.14× | 30240 (30234-31108), 2.75× | 48161 (48080-49483), 1.72× | 50510 (50410-51933), 1.65× |

- **What O6 adds.** For eight sequences on AVX2 the chain with it takes 32 %, 23 % and 15 % less time than the chain with the
  scalar split at 128, 512 and 1024 samples, and the inverse 27 %, 22 % and 17 %. At the client's size that is 1151 ns of
  5097, or 3.69× turned into 4.77×. On SSE2 it is 5-13 %, 8 % at 512.
- **It is more than the design expected**, 221 ns of 2125 a sequence: once the transform runs in lanes, the scalar
  split is a third of what is left.
- **Where the chain loses to mirai's loop:** one sequence, always (0.50-0.62× on AVX2, 0.29-0.33× on SSE2), and two on
  SSE2 (0.57-0.67×). Two on AVX2 tie at 1024 samples (1.01× and 1.03×) and gain 1.20-1.25× under it.
- **Where O6 loses to the scalar split:** it always computes eight sequences. With one or two of them on AVX2, and up to
  four on SSE2, mirai's loop after the chain is faster: at 512 samples 3695 ns against 3952 for two on AVX2, and 6784 against 7086 for
  four on SSE2.
- Nothing here was measured inside mirai, whose mixer transforms one signal at a time today: at one, all this loses. It
  gains when the mixer windows several voices before it transforms them.

**Sixteen sequences, in one batch or in two of eight:**

| real samples | sequences | scalar | one batch, AVX2 | two of eight, AVX2 | one batch, SSE2 | two of eight, SSE2 |
|---|---|---|---|---|---|---|
| 128 | 16 | 7777 (7771-7786) | 1536 (1535-1537), 5.06× | 1593 (1589-1604), 4.88× | 2938 (2938-2941), 2.65× | 3031 (3026-3034), 2.57× |
| 512 | 16 | 37667 (37663-37996) | 8881 (8869-8892), 4.24× | 7932 (7927-7936), 4.75× | 15052 (15044-15070), 2.50× | 14157 (14156-14162), 2.66× |
| 1024 | 16 | 83459 (83005-83577) | 26362 (26248-27092), 3.16× | 20519 (20493-20524), 4.07× | 46274 (45995-46760), 1.80× | 35735 (35716-35782), 2.33× |
| 128 | 16 | 7743 (7713-7767) | 1707 (1706-1710), 4.54× | 1732 (1726-1737), 4.49× | 3112 (3110-3114), 2.49× | 3186 (3184-3190), 2.43× |
| 512 | 16 | 37377 (37298-37549) | 9605 (9604-9629), 3.89× | 8402 (8354-8418), 4.46× | 16330 (16275-16348), 2.29× | 14941 (14915-14943), 2.50× |
| 1024 | 16 | 83309 (83017-83361) | 26496 (25938-26797), 3.14× | 21314 (21276-21331), 3.91× | 48820 (48258-48925), 1.71× | 37733 (37725-37810), 2.20× |

The first three rows are the forward transform, the others the inverse. At 512 samples a batch of 16 has 32 KiB, the whole
L1. Two of eight take 11-13 % less time on AVX2 there, 20-22 % at 1024, and 1-4 % more at 128.

**The step alone,** from one array to another and in place, the copy that puts the rows back taken off. The split:

| real samples | sequences | scalar | the kernel, AVX2 | in place, AVX2 | the kernel, SSE2 | in place, SSE2 |
|---|---|---|---|---|---|---|
| 128 | 1 | 65 (65-65) | 162 (162-162), 0.40× | 156 (156-160), 0.42× | 291 (291-291), 0.22× | 291 (291-291), 0.22× |
| 128 | 2 | 127 (126-128) | 162 (162-162), 0.78× | 156 (156-160), 0.81× | 291 (291-291), 0.43× | 291 (291-291), 0.43× |
| 128 | 4 | 253 (253-254) | 162 (162-172), 1.56× | 159 (156-160), 1.59× | 291 (291-291), 0.87× | 291 (291-291), 0.87× |
| 128 | 8 | 512 (512-512) | 162 (162-162), 3.16× | 160 (156-160), 3.21× | 291 (291-291), 1.76× | 291 (291-291), 1.76× |
| 128 | 16 | 1014 (1014-1018) | 297 (297-297), 3.42× | 294 (294-294), 3.45× | 562 (562-562), 1.81× | 561 (561-562), 1.81× |
| 512 | 1 | 220 (220-220) | 629 (626-633), 0.35× | 625 (622-628), 0.35× | 1208 (1206-1213), 0.18× | 1163 (1161-1165), 0.19× |
| 512 | 2 | 438 (438-438) | 629 (625-632), 0.70× | 626 (621-627), 0.70× | 1206 (1205-1215), 0.36× | 1164 (1161-1168), 0.38× |
| 512 | 4 | 878 (877-904) | 631 (629-650), 1.39× | 625 (623-643), 1.40× | 1207 (1205-1248), 0.73× | 1165 (1163-1201), 0.75× |
| 512 | 8 | 1752 (1751-1754) | 629 (629-633), 2.79× | 625 (623-627), 2.80× | 1207 (1196-1207), 1.45× | 1165 (1161-1167), 1.50× |
| 512 | 16 | 3519 (3519-3521) | 1333 (1332-1334), 2.64× | 1269 (1269-1273), 2.77× | 2293 (2293-2293), 1.53× | 2275 (2270-2285), 1.55× |
| 1024 | 1 | 436 (435-436) | 1312 (1310-1316), 0.33× | 1301 (1234-1328), 0.33× | 2553 (2553-2555), 0.17× | 2488 (2443-2491), 0.18× |
| 1024 | 2 | 871 (865-872) | 1309 (1308-1316), 0.66× | 1301 (1247-1302), 0.67× | 2554 (2537-2555), 0.34× | 2492 (2446-2499), 0.35× |
| 1024 | 4 | 1724 (1722-1725) | 1312 (1309-1316), 1.31× | 1303 (1300-1308), 1.32× | 2553 (2553-2555), 0.67× | 2488 (2453-2492), 0.69× |
| 1024 | 8 | 3464 (3463-3464) | 1311 (1308-1312), 2.64× | 1301 (1247-1310), 2.66× | 2553 (2553-2554), 1.36× | 2488 (2365-2495), 1.39× |
| 1024 | 16 | 6912 (6910-6914) | 2646 (2643-2648), 2.61× | 2598 (2588-2606), 2.66× | 4566 (4565-4567), 1.51× | 4617 (4610-4618), 1.50× |

The merge:

| real samples | sequences | scalar | the kernel, AVX2 | in place, AVX2 | the kernel, SSE2 | in place, SSE2 |
|---|---|---|---|---|---|---|
| 128 | 1 | 62 (62-62) | 163 (162-163), 0.38× | 155 (155-155), 0.40× | 293 (293-300), 0.21× | 293 (293-293), 0.21× |
| 128 | 2 | 120 (120-123) | 163 (162-167), 0.73× | 155 (155-157), 0.77× | 293 (293-302), 0.41× | 293 (293-301), 0.41× |
| 128 | 4 | 237 (236-237) | 163 (162-164), 1.45× | 155 (155-157), 1.53× | 293 (293-293), 0.81× | 293 (293-293), 0.81× |
| 128 | 8 | 476 (476-476) | 162 (162-163), 2.94× | 155 (155-155), 3.07× | 293 (293-296), 1.62× | 293 (293-293), 1.63× |
| 128 | 16 | 942 (942-942) | 298 (298-308), 3.16× | 294 (294-295), 3.20× | 570 (570-574), 1.65× | 570 (569-570), 1.65× |
| 512 | 1 | 215 (215-215) | 633 (632-634), 0.34× | 614 (595-615), 0.35× | 1227 (1221-1261), 0.18× | 1149 (1142-1155), 0.19× |
| 512 | 2 | 421 (421-421) | 632 (632-633), 0.67× | 614 (610-616), 0.69× | 1221 (1220-1222), 0.35× | 1148 (1144-1156), 0.37× |
| 512 | 4 | 846 (846-849) | 633 (632-636), 1.34× | 612 (610-614), 1.38× | 1224 (1221-1231), 0.69× | 1156 (1154-1157), 0.73× |
| 512 | 8 | 1693 (1689-1738) | 633 (632-655), 2.67× | 615 (611-632), 2.75× | 1224 (1221-1266), 1.38× | 1156 (1152-1197), 1.46× |
| 512 | 16 | 3409 (3408-3411) | 1347 (1347-1347), 2.53× | 1281 (1279-1284), 2.66× | 2328 (2326-2328), 1.46× | 2277 (2275-2281), 1.50× |
| 1024 | 1 | 426 (425-426) | 1322 (1321-1323), 0.32× | 1305 (1301-1309), 0.33× | 2571 (2566-2571), 0.17× | 2497 (2488-2502), 0.17× |
| 1024 | 2 | 850 (840-850) | 1320 (1319-1324), 0.64× | 1309 (1249-1337), 0.65× | 2572 (2567-2644), 0.33× | 2501 (2454-2592), 0.34× |
| 1024 | 4 | 1679 (1678-1729) | 1321 (1311-1365), 1.27× | 1310 (1243-1317), 1.28× | 2571 (2570-2572), 0.65× | 2503 (2451-2521), 0.67× |
| 1024 | 8 | 3361 (3361-3460) | 1319 (1314-1360), 2.55× | 1305 (1303-1310), 2.58× | 2572 (2570-2642), 1.31× | 2503 (2499-2530), 1.34× |
| 1024 | 16 | 6711 (6709-6712) | 2670 (2667-2674), 2.51× | 2618 (2604-2622), 2.56× | 4625 (4625-4626), 1.45× | 4651 (4641-4653), 1.44× |

**Where the time goes.** The forward chain of eight sequences on AVX2, cut after each step; a step is the difference of two
columns:

| real samples | sequences | gathered | and transformed | the same, no row reversed | and split | and scattered: all |
|---|---|---|---|---|---|---|
| 128 | 8 | 81 (81-81) | 515 (515-515) | 475 (475-475) | 671 (671-672) | 781 (781-781) |
| 512 | 8 | 300 (300-300) | 2519 (2519-2520) | 2360 (2360-2360) | 3128 (3128-3128) | 3948 (3945-3951) |
| 1024 | 8 | 965 (940-980) | 6483 (6442-6490) | 6047 (6029-6055) | 7703 (7690-7718) | 10369 (10312-10384) |

At 512 samples: the first transposition 300 ns, the bit reversal of the FFT 159, the rest of the FFT 2060, the split 609, the
last transposition 820. That one alone, by the distance from one spectrum to the next:

| real samples | sequences | n + 2 floats apart, AVX2 | n + 8, AVX2 | n + 2, SSE2 | n + 8, SSE2 |
|---|---|---|---|---|---|
| 128 | 8 | 107 (107-111) | 107 (107-110) | 177 (177-183) | 176 (176-181) |
| 512 | 8 | 449 (447-459) | 415 (415-427) | 694 (694-714) | 674 (671-692) |
| 1024 | 8 | 2269 (2233-2329) | 1346 (1329-1377) | 2693 (2585-2719) | 1610 (1608-1611) |

At 1024 samples n + 2 floats are 4104 bytes, so the lines of the eight spectra share a few sets of the L1. With 4128 bytes it takes
41 % less on AVX2, and a caller gets that by asking for h = n + 8 and leaving six floats unused after each spectrum.

**The forms it was chosen from**, in cycles a complex value, m x count of them (WSL Arch, user mode, `perf_event_open`; NVOL's
assembly / GCC 16.2.1 / Clang 23.1.5; a second run within 11 %). `archive/rfft_forms.py` makes them and says how to run
them:

| step | loop inside | arrays | 64 x 8 | 256 x 8 | 512 x 8 | 256 x 16 | 512 x 16 | 256 x 32 |
|---|---|---|---|---|---|---|---|---|
| split, AVX2 | the lanes: the kernel | apart | 1.21 / 1.14 / 1.19 | 1.17 / 1.09 / 1.12 | 1.16 / 1.09 / 1.12 | 1.14 / 1.11 / 1.13 | 1.13 / 1.17 / 1.13 | 1.05 / 1.01 / 1.05 |
| split, AVX2 | the lanes: the kernel | in place | 1.21 / 1.14 / 1.19 | 1.10 / 1.02 / 1.06 | 1.12 / 1.05 / 1.09 | 1.09 / 1.04 / 1.07 | 1.09 / 1.08 / 1.11 | 1.03 / 0.97 / 1.02 |
| split, AVX2 | the bins | apart | 1.19 / 1.08 / 1.18 | 1.14 / 1.01 / 1.10 | 1.12 / 1.00 / 1.09 | 1.33 / 1.23 / 1.30 | 1.31 / 1.36 / 1.35 | 1.56 / 1.55 / 1.67 |
| split, AVX2 | the bins | in place | 1.17 / 1.08 / 1.17 | 1.07 / 0.96 / 1.04 | 1.09 / 0.96 / 1.05 | 1.11 / 0.98 / 1.07 | 1.14 / 1.01 / 1.13 | 1.23 / 1.20 / 1.24 |
| merge, AVX2 | the lanes: the kernel | apart | 1.24 / 1.20 / 1.22 | 1.18 / 1.10 / 1.15 | 1.16 / 1.09 / 1.13 | 1.16 / 1.11 / 1.14 | 1.15 / 1.11 / 1.15 | 1.06 / 1.04 / 1.06 |
| merge, AVX2 | the lanes: the kernel | in place | 1.23 / 1.18 / 1.19 | 1.11 / 1.03 / 1.06 | 1.13 / 1.06 / 1.09 | 1.10 / 1.04 / 1.08 | 1.10 / 1.06 / 1.13 | 1.03 / 0.97 / 1.03 |
| merge, AVX2 | the bins | apart | 1.19 / 1.12 / 1.19 | 1.14 / 1.04 / 1.12 | 1.12 / 1.03 / 1.10 | 1.26 / 1.28 / 1.28 | 1.34 / 1.34 / 1.39 | 1.50 / 1.54 / 1.70 |
| merge, AVX2 | the bins | in place | 1.20 / 1.10 / 1.18 | 1.07 / 0.98 / 1.04 | 1.08 / 1.00 / 1.05 | 1.11 / 1.01 / 1.08 | 1.14 / 1.04 / 1.14 | 1.23 / 1.20 / 1.24 |
| split, SSE2 | the lanes: the kernel | apart | 2.11 / 2.08 / 2.08 | 2.15 / 2.10 / 2.16 | 2.14 / 2.12 / 2.17 | 2.00 / 1.93 / 1.98 | 2.00 / 1.93 / 1.97 | 1.94 / 1.86 / 1.92 |
| split, SSE2 | the lanes: the kernel | in place | 2.12 / 2.09 / 2.08 | 2.02 / 1.96 / 1.98 | 2.08 / 2.02 / 2.09 | 1.95 / 1.85 / 1.93 | 1.96 / 1.87 / 1.97 | 1.92 / 1.84 / 1.92 |
| split, SSE2 | the bins | apart | 2.24 / 2.06 / 2.21 | 2.18 / 1.96 / 2.15 | 2.21 / 1.99 / 2.17 | 2.64 / 2.57 / 2.60 | 2.60 / 2.62 / 2.76 | 3.06 / 3.12 / 3.36 |
| split, SSE2 | the bins | in place | 2.25 / 2.06 / 2.21 | 2.14 / 1.93 / 2.07 | 2.16 / 1.93 / 2.10 | 2.17 / 1.94 / 2.12 | 2.26 / 2.00 / 2.25 | 2.49 / 2.46 / 2.51 |
| merge, SSE2 | the lanes: the kernel | apart | 2.14 / 2.17 / 2.13 | 2.19 / 2.17 / 2.20 | 2.17 / 2.17 / 2.21 | 2.02 / 1.94 / 1.99 | 2.01 / 1.97 / 1.99 | 1.95 / 1.86 / 1.93 |
| merge, SSE2 | the lanes: the kernel | in place | 2.16 / 2.15 / 2.12 | 2.03 / 2.02 / 2.00 | 2.06 / 2.06 / 2.13 | 1.95 / 1.85 / 1.93 | 1.97 / 1.88 / 1.97 | 1.94 / 1.84 / 1.92 |
| merge, SSE2 | the bins | apart | 2.29 / 2.28 / 2.27 | 2.18 / 2.16 / 2.19 | 2.20 / 2.16 / 2.19 | 2.61 / 3.08 / 2.57 | 2.58 / 3.25 / 2.77 | 3.02 / 3.58 / 3.37 |
| merge, SSE2 | the bins | in place | 2.27 / 2.27 / 2.26 | 2.13 / 2.12 / 2.10 | 2.15 / 2.11 / 2.13 | 2.17 / 2.12 / 2.15 | 2.27 / 2.19 / 2.29 | 2.49 / 2.47 / 2.51 |

- The floor is 14 cycles for two rows of a vector: 0.88 a value on AVX2 and 1.75 on SSE2.
- With the bins inside, 8 sequences on AVX2 save an inner loop of one iteration, 1-8 %, about 1 % of the whole transform.
  At 32 sequences it takes 19-92 % more.
- In place takes up to 9 % fewer cycles.

Every language beside NVOL's assembly (`harness/bench-family.sh rfft`, WSL Arch, right after; user-mode instructions / cycles a
call of 16 sequences in place, the others as their difference). Path 1 is AVX2, 0 is SSE2:

| op | size | path | asm | gcc | clang | gxx | clangxx | rust | odin |
|---|---|---|---|---|---|---|---|---|---|
| rfft_split | 64 | 1 | 3402 / 1039.1 | -1% / -10% | -4% / -2% | -1% / -10% | -4% / -2% | -7% / -2% | -4% / -2% |
| rfft_split | 64 | 0 | 7277 / 1990.7 | -1% / -6% | -3% / -1% | — | — | — | -3% / -1% |
| rfft_split | 256 | 1 | 13386 / 4285.3 | -1% / -8% | -5% / -3% | -1% / -9% | -5% / -2% | -8% / -3% | -5% / -3% |
| rfft_split | 256 | 0 | 28781 / 7909.8 | -1% / -5% | -3% / -1% | — | — | — | -3% / -1% |
| rfft_split | 512 | 1 | 26698 / 9002.1 | -1% / -4% | -5% / -3% | -1% / -5% | -5% / -3% | -8% / -3% | -5% / -3% |
| rfft_split | 512 | 0 | 57453 / 16122.3 | -1% / -4% | -3% / -1% | — | — | — | -3% / -1% |
| rfft_merge | 64 | 1 | 3433 / 1040.8 | -1% / -9% | -4% / -2% | -1% / -9% | -4% / -2% | -7% / -2% | -4% / -2% |
| rfft_merge | 64 | 0 | 7344 / 1987.8 | +0% / -6% | -1% / -1% | — | — | — | -1% / -1% |
| rfft_merge | 256 | 1 | 13417 / 4277.2 | -1% / -8% | -5% / -2% | -1% / -7% | -5% / -2% | -8% / -3% | -5% / -2% |
| rfft_merge | 256 | 0 | 28848 / 7892.8 | +0% / -5% | -1% / -0% | — | — | — | -1% / -0% |
| rfft_merge | 512 | 1 | 26729 / 9036.3 | -1% / -5% | -5% / -2% | -1% / -5% | -5% / -2% | -8% / -3% | -5% / -2% |
| rfft_merge | 512 | 0 | 57520 / 16229.1 | +0% / -3% | -1% / -0% | — | — | — | -1% / -1% |

- **NVOL's assembly is behind here:** LLVM takes 0-3 % fewer cycles, GCC 3-10 %. Part of it is the four factors that a pair of
  rows spreads over the lanes: a load, a `vmovd` and a `vpbroadcastd` each, where the compilers use one `vpbroadcastd` from
  memory. With that lowering, written later the same day, the AVX2 kernels take 1-3 % fewer cycles
  ("The splat of a loaded word", below). Another order of the operations of a pair
  moved nothing past 4 % in any of the three, and helped none of them everywhere.

## The splat of a loaded word

Measured on 2026-12-24 on an idle machine. `vsplat32` of `load32u` on AVX2 is now one instruction in NVOL's assembly (NASM, MASM and GNU as). GCC and
LLVM already wrote it:

```
before   mov          eax, [rdx + 4]    8b 42 04            now   vpbroadcastd ymm0, [rdx + 4]    c4 e2 7d 58 42 04
         vmovd        xmm0, eax         c5 f9 6e c0
         vpbroadcastd ymm0, xmm0        c4 e2 7d 58 c0
```

Eleven functions change, all AVX2, the same in the two ABIs: the batched FFT (6 splats), the f32 and Q15 correlations (13 and 6), the split and
the merge of the real FFT (4 and 6), BLAKE3's `many` and `parents` (8 each), and the ChaCha20-Poly1305 of IETF and XChaCha20-Poly1305, both ways (11
and 2). User-mode instructions / cycles a call in WSL Arch, `harness/parity/count.c` over `harness/asm/bench.c` and, for the cryptography, a program
like it that was not kept (BLAKE3 from init to finalize; the AEADs with 13 bytes of associated data or none): the median of five rounds, the builds
of before and of after in turn, and their range; the change in this run and in a second one:

| kernel | size | before | after | | second run |
|---|---|---|---|---|---|
| `fft` (O2) | 16 | 1957 / 621.0 (617.9-639.2) | 1877 / 608.8 (602.7-722.0) | -2.0 % | -4.9 % |
| `fft` (O2) | 64 | 9517 / 3387.7 (3381.6-3488.7) | 9181 / 3244.4 (3217.0-3259.2) | -4.2 % | -4.6 % |
| `fft` (O2) | 256 | 45993 / 18016.4 (17931.1-18221.1) | 44633 / 17329.6 (17245.2-17446.4) | -3.8 % | -4.1 % |
| `fft` (O2) | 1024 | 217005 / 129213.6 (126859.3-132058.1) | 211549 / 120983.2 (120371.3-130611.1) | -6.4 % | -2.4 % |
| `conv13` (O3) | 16 | 30552 / 18364.5 (18356.9-18380.0) | 19699 / 18171.9 (18170.7-18186.5) | -1.0 % | -1.0 % |
| `conv13` (O3) | 64 | 486120 / 292852.6 (292688.4-293188.6) | 312931 / 290125.0 (290035.5-290754.1) | -0.9 % | -0.9 % |
| `conv13` (O3) | 256 | 7768878 / 4689025.9 (4686357.3-4704364.8) | 4999465 / 4648557.8 (4645541.3-4649781.6) | -0.9 % | -0.9 % |
| `conv13_q15` (O4) | 16 | 17770 / 5953.9 (5948.2-5954.2) | 15258 / 4721.5 (4711.0-4738.6) | -20.7 % | -21.1 % |
| `conv13_q15` (O4) | 64 | 281386 / 94051.7 (93971.7-94106.7) | 241386 / 73058.6 (72948.0-73175.8) | -22.3 % | -22.3 % |
| `conv13_q15` (O4) | 256 | 4492334 / 1509991.2 (1508721.4-1514670.1) | 3853102 / 1175795.7 (1172803.4-1180818.6) | -22.1 % | -22.1 % |
| `rfft_split` (O6) | 64 | 3402 / 1039.3 (1038.7-1039.9) | 3146 / 1028.2 (1027.1-1032.6) | -1.1 % | -1.1 % |
| `rfft_split` (O6) | 256 | 13386 / 4290.9 (4282.4-4306.0) | 12362 / 4211.3 (4188.9-4218.6) | -1.9 % | -2.7 % |
| `rfft_split` (O6) | 512 | 26698 / 9026.5 (9021.2-9041.5) | 24650 / 8752.1 (8746.9-8757.7) | -3.0 % | -2.9 % |
| `rfft_merge` (O6) | 64 | 3433 / 1042.0 (1040.5-1046.8) | 3173 / 1019.6 (1017.6-1023.6) | -2.1 % | -2.2 % |
| `rfft_merge` (O6) | 256 | 13417 / 4300.3 (4283.5-4357.9) | 12389 / 4187.0 (4171.4-4234.6) | -2.6 % | -2.7 % |
| `rfft_merge` (O6) | 512 | 26729 / 9041.7 (9021.3-9051.7) | 24677 / 8828.7 (8823.9-8853.8) | -2.4 % | -2.4 % |
| BLAKE3 | 64 | 2078 / 606.0 (605.9-606.8) | 2078 / 607.5 (605.8-607.8) | +0.2 % | -0.3 % |
| BLAKE3 | 1024 | 27992 / 7962.2 (7960.9-7989.3) | 27992 / 7969.5 (7959.6-7983.3) | +0.1 % | -0.0 % |
| BLAKE3 | 8192 | 146435 / 44463.3 (44426.6-44651.2) | 146435 / 44516.2 (44449.8-45238.9) | +0.1 % | -0.0 % |
| BLAKE3 | 65536 | 230144 / 86324.5 (84498.4-87392.5) | 229952 / 85688.3 (84294.4-86241.6) | -0.7 % | +0.3 % |
| ChaCha20-Poly1305, encrypt | 64 | 2318 / 836.5 (835.1-848.5) | 2295 / 806.3 (801.0-810.6) | -3.6 % | -4.2 % |
| ChaCha20-Poly1305, encrypt | 1024 | 7381 / 2797.2 (2790.2-2852.8) | 7360 / 2783.0 (2773.9-3442.0) | -0.5 % | -0.8 % |
| ChaCha20-Poly1305, encrypt | 8192 | 42143 / 15952.0 (15931.1-17243.4) | 42122 / 16021.3 (15921.2-16127.3) | +0.4 % | +0.7 % |
| ChaCha20-Poly1305, encrypt | 65536 | 320239 / 121547.4 (120589.9-122049.4) | 320218 / 121947.2 (121352.0-122823.1) | +0.3 % | +0.7 % |
| the same, decrypt | 64 | 2058 / 756.6 (755.6-759.1) | 2037 / 738.8 (737.4-742.6) | -2.4 % | -2.5 % |
| the same, decrypt | 1024 | 7958 / 2935.2 (2930.1-3098.0) | 7938 / 2931.6 (2910.6-2939.1) | -0.1 % | -0.3 % |
| the same, decrypt | 8192 | 48992 / 17427.1 (17390.7-17466.7) | 48972 / 17396.9 (17364.2-17646.3) | -0.2 % | +0.0 % |
| the same, decrypt | 65536 | 377264 / 135682.0 (134569.9-138703.4) | 377244 / 136128.4 (134676.1-140910.0) | +0.3 % | +0.0 % |
| XChaCha20-Poly1305, encrypt | 64 | 5223 / 1900.7 (1899.0-1905.3) | 5219 / 1899.2 (1898.3-1903.6) | -0.1 % | -0.1 % |
| XChaCha20-Poly1305, encrypt | 1024 | 10284 / 3872.2 (3860.6-3888.1) | 10280 / 3849.5 (3845.9-3857.2) | -0.6 % | -0.3 % |
| XChaCha20-Poly1305, encrypt | 8192 | 45046 / 17090.2 (16948.9-18720.8) | 45042 / 17023.5 (16919.2-17208.4) | -0.4 % | -0.2 % |
| XChaCha20-Poly1305, encrypt | 65536 | 323142 / 122693.9 (122517.9-137373.4) | 323138 / 122901.5 (121964.4-123454.6) | +0.2 % | -0.1 % |

- **The Q15 correlation takes 21-22 % fewer cycles.** Six of its seven taps are pairs of values loaded as a word, and each spent two operations of the
  shuffle port that its `vpunpcklwd` and `vpunpckhwd` need. PENDING 55 (g2) had it 40 % over the compiled languages; it is now 10 % over (72996 cycles
  against GCC's 66498 and Clang's 66269 at 64).
- **The FFT takes 2-6 % fewer,** the split and the merge 1-3 %.
- **The f32 correlation takes 1 % fewer** with 36 % fewer instructions: its time is the chain of its 169 sums. It is now level with GCC and Clang (0.1 %).
- **ChaCha20-Poly1305 takes 2-4 % fewer at 64 bytes,** in its setup, and nothing from 1 KiB on. XChaCha20-Poly1305 and BLAKE3 stay within 1 %: the splats are
  a few of thousands of instructions a call.
- **None is slower** by more than its rounds spread: the most is +0.7 %, in ChaCha20-Poly1305 at 8 and 64 KiB, whose ranges overlap.
- The assembly's FFT still takes 7-12 % more cycles than GCC's and Clang's, and the split and the merge 5-10 % more than GCC's.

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

## O10, the kernel

Measured on 2026-12-24 on an idle machine. `nvol_biquad8_f32` (`nvol/kernels/biquad8.py`) against mirai's `eq_stages`,
copied with its arrays, which runs one cascade after another:

```sh
odin run harness/odin/biquadbench -collection:nvol=generated -define:NVOL_TESTING=true -o:speed
```

ns a call, for eight cascades: the median of five rounds with the forms interleaved, and their range; the time of a round is
the best of 5 laps of about 2 ms. The samples are copied in again before each call, and that copy is timed alone and taken
off. The gains are over the scalar, the median of those of each round. Every form gives the scalar's bits, samples and
state. The arrays are aligned to 64 bytes. A second run gave medians within 3 % of these.

- **The kernel:** the samples already in rows of 8.
- **With its transpositions:** `nvol_transpose_f32`, the kernel, `nvol_transpose_f32`, from eight lines `frames` values
  apart and back to them.
- **From lines 256 apart:** the same from the scratch array of mirai's network. In a chunk of fewer frames its lines are
  not contiguous, so this transposes all 256 columns both ways. The form with strides is in "O5, with strides" above.

| stages | frames | scalar | the kernel, AVX2 | with its transpositions, AVX2 | from lines 256 apart, AVX2 | the kernel, SSE2 | with its transpositions, SSE2 | from lines 256 apart, SSE2 |
|---|---|---|---|---|---|---|---|---|
| 3 | 1 | 79 (78-79) | 16 (16-16), 4.82× | 52 (52-52), 1.50× | 352 (350-363), 0.22× | 14 (14-14), 5.59× | 50 (49-51), 1.58× | 656 (655-675), 0.12× |
| 3 | 2 | 115 (115-116) | 15 (15-16), 7.67× | 66 (66-68), 1.75× | 356 (355-366), 0.32× | 24 (24-25), 4.81× | 66 (66-68), 1.74× | 665 (665-685), 0.17× |
| 3 | 4 | 195 (195-195) | 26 (26-26), 7.55× | 58 (58-58), 3.39× | 367 (367-378), 0.53× | 43 (42-44), 4.59× | 65 (65-67), 3.02× | 682 (681-683), 0.29× |
| 3 | 8 | 354 (354-354) | 47 (47-47), 7.58× | 71 (71-71), 5.01× | 381 (381-382), 0.93× | 78 (78-78), 4.51× | 108 (108-108), 3.27× | 720 (720-741), 0.49× |
| 3 | 16 | 673 (672-692) | 84 (84-86), 7.96× | 117 (117-121), 5.73× | 422 (422-434), 1.59× | 146 (145-150), 4.61× | 193 (193-199), 3.48× | 788 (787-811), 0.85× |
| 3 | 32 | 1308 (1305-1308) | 162 (161-162), 8.09× | 213 (213-213), 6.14× | 500 (499-500), 2.61× | 282 (282-282), 4.64× | 367 (367-367), 3.56× | 929 (929-929), 1.41× |
| 3 | 64 | 2625 (2618-2626) | 322 (322-323), 8.14× | 408 (407-408), 6.44× | 660 (660-661), 3.97× | 559 (559-560), 4.69× | 717 (717-718), 3.66× | 1199 (1199-1199), 2.19× |
| 3 | 256 | 10285 (10270-10291) | 1254 (1253-1256), 8.19× | 1594 (1593-1596), 6.45× | 1591 (1590-1593), 6.46× | 2250 (2249-2250), 4.57× | 2893 (2893-2894), 3.55× | 2889 (2888-2890), 3.56× |
| 4 | 1 | 78 (77-78) | 19 (19-19), 4.06× | 55 (55-55), 1.41× | 352 (352-363), 0.22× | 17 (17-17), 4.50× | 52 (52-52), 1.48× | 659 (659-659), 0.12× |
| 4 | 2 | 139 (139-139) | 20 (20-20), 7.13× | 70 (70-70), 1.99× | 362 (360-373), 0.39× | 30 (30-31), 4.58× | 72 (72-72), 1.95× | 672 (672-672), 0.21× |
| 4 | 4 | 290 (290-291) | 31 (31-32), 9.47× | 62 (62-64), 4.66× | 373 (371-384), 0.78× | 56 (56-58), 5.18× | 78 (78-80), 3.71× | 696 (696-698), 0.42× |
| 4 | 8 | 667 (666-667) | 55 (55-56), 12.22× | 78 (78-81), 8.50× | 387 (387-399), 1.72× | 105 (104-108), 6.37× | 135 (135-136), 4.95× | 746 (746-748), 0.89× |
| 4 | 16 | 1423 (1423-1466) | 97 (97-97), 14.68× | 130 (130-130), 10.91× | 434 (434-435), 3.28× | 197 (196-197), 7.24× | 243 (243-243), 5.86× | 840 (837-843), 1.69× |
| 4 | 32 | 3054 (2969-3055) | 185 (185-191), 16.08× | 236 (236-243), 12.57× | 523 (523-538), 5.68× | 382 (382-388), 7.88× | 466 (466-466), 6.55× | 1033 (1029-1060), 2.96× |
| 4 | 64 | 5972 (5972-6165) | 366 (366-368), 16.31× | 452 (451-453), 13.23× | 705 (703-706), 8.47× | 761 (760-761), 7.85× | 917 (916-918), 6.51× | 1399 (1399-1399), 4.27× |
| 4 | 256 | 24024 (24023-24024) | 1424 (1424-1427), 16.87× | 1760 (1760-1811), 13.65× | 1761 (1756-1813), 13.64× | 3036 (3036-3124), 7.91× | 3715 (3709-3818), 6.47× | 3705 (3690-3706), 6.48× |
| 5 | 1 | 98 (98-101) | 22 (22-22), 4.53× | 58 (58-59), 1.71× | 356 (356-363), 0.28× | 20 (20-21), 4.80× | 55 (55-57), 1.78× | 662 (662-663), 0.15× |
| 5 | 2 | 177 (176-177) | 23 (23-24), 7.64× | 73 (73-75), 2.41× | 366 (364-377), 0.48× | 36 (36-37), 4.85× | 78 (78-78), 2.28× | 677 (677-677), 0.26× |
| 5 | 4 | 367 (367-367) | 37 (37-37), 9.93× | 68 (68-68), 5.40× | 378 (377-379), 0.97× | 70 (70-70), 5.25× | 92 (92-92), 3.98× | 710 (710-711), 0.52× |
| 5 | 8 | 746 (745-767) | 65 (65-67), 11.39× | 89 (89-92), 8.35× | 399 (399-411), 1.87× | 129 (129-132), 5.80× | 158 (158-163), 4.71× | 771 (771-793), 0.97× |
| 5 | 16 | 1552 (1550-1553) | 117 (117-120), 13.26× | 150 (150-155), 10.31× | 454 (454-467), 3.42× | 240 (240-240), 6.47× | 287 (287-287), 5.41× | 886 (885-886), 1.75× |
| 5 | 32 | 3063 (3063-3064) | 225 (225-231), 13.63× | 275 (275-283), 11.15× | 561 (561-579), 5.46× | 469 (466-483), 6.54× | 551 (550-567), 5.56× | 1118 (1117-1119), 2.74× |
| 5 | 64 | 6092 (6090-6096) | 442 (441-454), 13.78× | 528 (527-542), 11.55× | 780 (780-803), 7.81× | 923 (921-950), 6.60× | 1080 (1080-1081), 5.64× | 1615 (1614-1616), 3.77× |
| 5 | 256 | 24271 (24260-24973) | 1721 (1720-1771), 14.10× | 2059 (2059-2060), 11.78× | 2055 (2055-2055), 11.81× | 3687 (3682-3689), 6.58× | 4343 (4329-4471), 5.61× | 4338 (4336-4467), 5.60× |

- **At its clients' whole chunk, transpositions included,** it gains 6.45×, 13.65× and 11.78× on AVX2 at 3, 4 and 5 stages,
  and 3.55×, 6.47× and 5.61× on SSE2. The gain is larger from 4 stages on because there the scalar takes 2.3-2.4 times
  what it takes at 3.
- **The transpositions** cost 336-340 ns there and back at 256 frames on AVX2, 27 % of the kernel's own time at 3 stages and
  20 % at 5.
- **Where it lost:** short chunks from lines 256 apart, all their columns moved. On AVX2 that was up to 4 frames at any of the three
  counts (0.22× to 0.97×), and 8 frames at 3 stages (0.93×). On SSE2 it was up to 8 frames at any count (0.12× to 0.97×), and 16
  at 3 stages (0.85×). `nvol_transpose_strided_f32`, written later the same day, moves only the chunk's columns, and it does not lose
  at any size measured (["O5, with strides"](#o5-with-strides)). Nor does it with the lines packed `frames` apart, one frame
  included (1.41-1.78×).
- Nothing here was measured inside mirai.

Counts of stages that no client has, over 256 frames (6, 7 and 8 go in two passes):

| stages | frames | scalar | the kernel, AVX2 | with its transpositions, AVX2 | from lines 256 apart, AVX2 | the kernel, SSE2 | with its transpositions, SSE2 | from lines 256 apart, SSE2 |
|---|---|---|---|---|---|---|---|---|
| 1 | 256 | 9266 (9266-9267) | 1178 (1177-1178), 7.87× | 1512 (1512-1515), 6.13× | 1509 (1508-1511), 6.14× | 1180 (1180-1181), 7.85× | 1867 (1866-1867), 4.96× | 1863 (1861-1863), 4.97× |
| 2 | 256 | 9480 (9479-9759) | 1187 (1186-1223), 7.99× | 1525 (1523-1567), 6.22× | 1518 (1518-1563), 6.24× | 1558 (1557-1558), 6.09× | 2198 (2197-2198), 4.31× | 2195 (2195-2197), 4.32× |
| 6 | 256 | 24728 (24715-24732) | 2499 (2498-2500), 9.90× | 2838 (2833-2841), 8.71× | 2833 (2831-2834), 8.73× | 4452 (4451-4457), 5.55× | 5096 (5094-5098), 4.85× | 5091 (5090-5243), 4.86× |
| 7 | 256 | 25569 (25568-26097) | 2670 (2669-2671), 9.58× | 3009 (3006-3011), 8.50× | 3009 (3004-3013), 8.50× | 5239 (5237-5242), 4.88× | 5911 (5900-5914), 4.33× | 5887 (5877-5967), 4.34× |
| 8 | 256 | 24789 (24775-24800) | 2967 (2967-2968), 8.35× | 3309 (3305-3309), 7.49× | 3303 (3303-3306), 7.50× | 5892 (5890-5896), 4.21× | 6544 (6539-6556), 3.79× | 6538 (6538-6554), 3.79× |

**Subnormals.** 256 frames of 3 stages, the samples and the state subnormal in some of the filters; the state is put back each
call:

| subnormal | scalar | the kernel, AVX2 | the kernel, SSE2 |
|---|---|---|---|
| none, default mode | 10286 (10278-10291) | 1253 (1252-1253), 8.21× | 2248 (2248-2249), 4.57× |
| one filter of 8 | 161700 (161683-161708) | 158558 (158558-158575), 1.02× | 153577 (153569-153585), 1.05× |
| all 8 | 1201600 (1201500-1201700) | 158567 (158558-158575), 7.58× | 303283 (303283-303300), 3.96× |
| none, with FTZ and DAZ | 10285 (10276-10290) | 1253 (1253-1253), 8.21× | 2248 (2248-2249), 4.57× |
| one filter of 8, with FTZ and DAZ | 10280 (10277-10286) | 1253 (1253-1254), 8.20× | 2248 (2248-2248), 4.57× |
| all 8, with FTZ and DAZ | 10278 (10275-10280) | 1253 (1252-1254), 8.20× | 2248 (2248-2249), 4.57× |

- In the default mode one filter among subnormals makes the whole bank take 126 times longer on AVX2, and the kernel gains
  nothing (1.02×): that one filter costs both about the same, and it is nearly all the time of either.
- With FTZ and DAZ set by the caller, as mirai's mixer does around its audio, they cost nothing, and the bits are those of the
  scalar loop in that mode (`biquad8_tests` in `harness/odin/tests`).

**Where the arrays lie.** The kernel alone, 256 frames, ns a call. "At one offset" is from the start of a page of 4 KiB:

| arrays | 3 stages, AVX2 | 4, AVX2 | 5, AVX2 | 3 stages, SSE2 | 4, SSE2 | 5, SSE2 |
|---|---|---|---|---|---|---|
| aligned to 32, no two at one offset | 1254 (1253-1254) | 1446 (1444-1447) | 1722 (1722-1722) | 2248 (2248-2249) | 3066 (3066-3068) | 3680 (3679-3684) |
| the same, x 16 bytes off | 1254 (1254-1255) | 1473 (1472-1473) | 1735 (1735-1736) | 2242 (2241-2242) | 3018 (3018-3028) | 3680 (3666-3683) |
| the same, coeffs 16 off | 1264 (1263-1264) | 1503 (1502-1503) | 1815 (1815-1816) | 2246 (2246-2247) | 3062 (3056-3063) | 3674 (3672-3694) |
| the same, state 16 off | 1257 (1257-1259) | 1462 (1458-1462) | 1745 (1744-1797) | 2247 (2247-2247) | 3057 (3051-3059) | 3672 (3671-3685) |
| the same, all three 16 off | 1347 (1346-1348) | 1695 (1695-1695) | 1942 (1942-1942) | 2245 (2245-2275) | 3032 (3030-3119) | 3692 (3684-3693) |
| the same, all three 4 off | 1347 (1346-1348) | 1695 (1695-1695) | 1942 (1942-1942) | 2305 (2305-2305) | 3203 (3203-3210) | 3861 (3851-3861) |
| coeffs and state at one offset, aligned | 1324 (1324-1326) | 1594 (1594-1641) | 1848 (1848-1902) | 2380 (2379-2448) | 3403 (3402-3408) | 4052 (4047-4054) |
| coeffs and state at one offset, 16 off | 1701 (1701-1701) | 1963 (1963-1963) | 2385 (2384-2385) | 2377 (2377-2377) | 3403 (3403-3407) | 4027 (4025-4067) |

- With `coeffs` and `state` at one offset, a load of a coefficient has the low 12 bits of the address of the `z2` just stored,
  and the CPU makes it wait: 6-13 % on AVX2 over three runs. Off the 32 bytes of a vector the loads cross lines: up to 17 %. Both together
  take 35-39 % more. The bits do not change.
- One structure that holds `coeffs` and then `state` keeps them apart, up to 25 stages.

**The forms it was chosen from**, in cycles a row (256 rows, WSL Arch, user mode, `perf_event_open`; NVOL's assembly / GCC 16.2.1
/ Clang 23.1.5; a second run within 3 %). `archive/biquad8_forms.py` makes them and says how to run them. AVX2:

| stages | state in memory, a loop over the stages | z1 and z2 in registers, rows in order | stages on different rows, z1 and z2 in registers | the same with z2 in memory: the kernel |
|---|---|---|---|---|
| 1 | 21.94 / 21.94 / 21.94 | 15.95 / 15.95 / 15.96 | 15.96 / 15.95 / 15.96 | 15.95 / 15.99 / 15.96 |
| 2 | 22.01 / 22.20 / 22.02 | 16.06 / 16.03 / 16.10 | 16.05 / 16.05 / 16.12 | 16.07 / 16.07 / 16.15 |
| 3 | 22.76 / 22.51 / 22.53 | 18.22 / 18.39 / 17.86 | 17.03 / 17.35 / 17.02 | 17.12 / 17.43 / 17.02 |
| 4 | 25.91 / 25.73 / 25.93 | 22.02 / 21.49 / 21.58 | 19.59 / 22.94 / 18.77 | 19.63 / 19.97 / 19.38 |
| 5 | 32.63 / 31.43 / 32.22 | 28.06 / 26.67 / 27.45 | 23.91 / 25.07 / 22.94 | 23.34 / 24.62 / 23.48 |

- The floor is 16 cycles a row up to 3 stages, 18 at 4 and 22.5 at 5: the sum, product, difference and sum from one z1 to the
  next, of 4 cycles each, and 9 operations a stage at two a cycle.
- With z2 in registers too, Clang gains 3 % at 4 stages and the assembly nothing (on SSE2 4 % and 6 %), and GCC loses 15 %:
  it keeps part of the state on the stack.

SSE2, the kernel's form, by how it takes the two halves of a row:

| stages | one half, then the other | both in one iteration |
|---|---|---|
| 1 | 32.10 / 32.11 / 32.11 | 16.01 / 16.00 / 16.02 |
| 2 | 32.72 / 32.66 / 32.67 | 21.22 / 21.06 / 21.15 |
| 3 | 33.79 / 34.15 / 35.00 | 30.90 / 31.26 / 30.60 |
| 4 | 41.03 / 41.48 / 40.91 | 41.70 / 43.44 / 40.69 |
| 5 | 50.49 / 52.20 / 50.07 | 54.77 / 55.65 / 51.38 |

Every language beside NVOL's assembly (`harness/bench-family.sh biquad8`, WSL Arch, right after; user-mode instructions /
cycles a call, the others as their difference). `biquad8_3` is 3 stages over `size` frames; path 1 is AVX2, 0 is SSE2:

| op | size | path | asm | gcc | clang | gxx | clangxx | rust | odin |
|---|---|---|---|---|---|---|---|---|---|
| biquad8_3 | 16 | 1 | 649 / 286.4 | +4% / +0% | -5% / -2% | +4% / +0% | -5% / -2% | -4% / -1% | -4% / -2% |
| biquad8_3 | 16 | 0 | 1774 / 494.4 | +4% / +2% | -1% / -0% | — | — | — | -1% / -0% |
| biquad8_3 | 64 | 1 | 2425 / 1115.7 | +5% / +1% | -5% / -2% | +5% / +1% | -5% / -2% | -5% / -2% | -5% / -2% |
| biquad8_3 | 64 | 0 | 6910 / 1943.5 | +5% / +2% | -1% / -1% | — | — | — | -1% / -1% |
| biquad8_3 | 256 | 1 | 9529 / 4443.1 | +5% / +1% | -5% / -2% | +5% / +1% | -5% / -2% | -5% / -2% | -5% / -2% |
| biquad8_3 | 256 | 0 | 27454 / 7745.5 | +6% / +2% | -1% / -1% | — | — | — | -1% / -1% |
| biquad8_4 | 16 | 1 | 823 / 330.5 | +5% / +2% | -6% / -2% | +5% / +2% | -6% / -1% | -5% / -2% | -5% / -0% |
| biquad8_4 | 16 | 0 | 2358 / 665.5 | +3% / -0% | -2% / +0% | — | — | — | -1% / +1% |
| biquad8_4 | 64 | 1 | 3127 / 1270.1 | +6% / +3% | -6% / -1% | +6% / +3% | -6% / -0% | -6% / -1% | -6% / -0% |
| biquad8_4 | 64 | 0 | 9270 / 2599.8 | +4% / +0% | -1% / +1% | — | — | — | -1% / +1% |
| biquad8_4 | 256 | 1 | 12343 / 5043.9 | +6% / +3% | -6% / -1% | +6% / +3% | -6% / -1% | -6% / -2% | -6% / +2% |
| biquad8_4 | 256 | 0 | 36918 / 10362.3 | +4% / +0% | -1% / +0% | — | — | — | -1% / -0% |
| biquad8_5 | 16 | 1 | 996 / 399.8 | +5% / +3% | -6% / -1% | +5% / +3% | -6% / -2% | -6% / -1% | -5% / -1% |
| biquad8_5 | 16 | 0 | 2892 / 830.0 | +3% / +2% | -3% / -1% | — | — | — | -2% / -1% |
| biquad8_5 | 64 | 1 | 3828 / 1519.7 | +6% / +6% | -7% / -0% | +6% / +6% | -7% / -1% | -7% / -0% | -6% / -0% |
| biquad8_5 | 64 | 0 | 11436 / 3227.1 | +4% / +3% | -2% / -1% | — | — | — | -2% / -1% |
| biquad8_5 | 256 | 1 | 15156 / 6007.0 | +7% / +6% | -7% / -0% | +7% / +6% | -7% / -0% | -7% / -0% | -7% / +0% |
| biquad8_5 | 256 | 0 | 45612 / 12753.3 | +4% / +4% | -2% / -0% | — | — | — | -2% / -0% |

- NVOL's assembly is within 2 % of LLVM's cycles, and 0-6 % ahead of GCC's.
- Before this run the benchmarks had `coeffs` and `state` at one offset, and Rust's and Odin's arrays were also not
  aligned: they showed 18-28 % more cycles than the assembly on AVX2, for the same code.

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
