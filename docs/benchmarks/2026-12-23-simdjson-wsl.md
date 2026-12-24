# simdjson 5.2.0 on NVOL (2026-12-23)

Phase 6's close (PENDING 37b and 38): simdjson's own code calling NVOL's kernels, against the
stock library, and the state of the four kernels in every language.

**Machine:** Intel i5-7400 (Kaby Lake), idle, WSL 2 Arch: GCC 16.2, Clang 23, rustc, Odin
dev-2026-12. User-mode instructions and core cycles from `harness/parity/count.c`.

## Correctness

[`harness/simdjson-e2e`](../../harness/simdjson-e2e): a patch to simdjson 5.2.0 that, under
`SIMDJSON_NVOL`, replaces what it writes by hand with intrinsics on the parser's path: stage 1
(with its UTF-8 check), `validate_utf8`, the 8-digit test and parse, and the string copy. Without
the macro the tree is the stock library. Stage 1 and the validation are C symbols, so each of
NVOL's builds is linked in turn.

- **The same results as the stock library**, on the haswell and westmere implementations, with
  the seven builds (C by GCC and Clang, C++ by both, Rust, Odin, the assembly): 2042 files
  (`jsonexamples`, rapidjson's `bin/` and simdjson-data) and 9000 fuzz cases per implementation (4231 valid documents, 4769 with an
  error), each through the DOM, On-Demand, `validate_utf8` and `parse_many` in two batch sizes.
  Three seeded bugs in the patch (the end inside a code point ignored, the control characters
  ignored, the two string masks swapped) fail it; the first one passed until the fuzz made
  documents that end in a whole block.
- **simdjson's own tests**, on NVOL's assembly: 166 of 168 pass with the CPU's implementation, and
  151 of 153 forced to westmere with NVOL's SSE4.2 path (without the compile and quickstart
  tests). The two that fail, `readme_examples11` and `readme_examples_noexceptions11`, compile
  simdjson's headers as C++11; the patch includes `nvol.hpp`, which needs C++17. A third, `readme_examples`,
  failed once in ten runs: like those, it only compiles an example, in the build tree the others
  are compiling in at the same time, and runs none of NVOL's code.
- **arm64**, under QEMU: the same results with the C and with the A64 assembly
  (`run-a64.sh`: the 4 documents, 900 cases).

Not replaced: `minify`'s `compress`, `full_multiplication` (scalar), the fallback implementation
(its own scalar code) and icelake (AVX-512: item 45).

## End to end

Cycles per document of the stock library, and each NVOL build against it (instructions / cycles;
negative: NVOL takes fewer). `dom` parses to the tape, `ondemand` reads every value once,
`validate` is `validate_utf8`. Best of 7; a repeat of the same row moves by up to 3 %, and Rust's
`dom` rows were repeated with 15 (+3.0 % twitter, +1.3 % citm_catalog). C++ and Rust have no test
hook to force the SSE path.

simdjson built by g++ -O3:

| implementation | file | mode | stock, cycles | gcc | clang | gxx | clangxx | rust | odin | asm |
|---|---|---|---:|---|---|---|---|---|---|---|
| haswell | twitter | dom | 869,488 | +1.0% / -1.8% | -3.2% / +2.9% | +1.0% / -1.6% | -3.2% / +2.8% | -3.5% / +3.4% | -5.2% / +0.1% | -0.7% / -0.0% |
| haswell | twitter | ondemand | 2,395,290 | +0.9% / -0.4% | -1.0% / +1.3% | +0.9% / -0.1% | -1.0% / +1.3% | -1.2% / +1.8% | -1.9% / +0.4% | +0.1% / +0.4% |
| haswell | twitter | validate | 93,691 | -6.2% / -9.7% | -3.8% / -10.2% | -6.2% / -8.9% | -3.8% / -8.9% | +0.7% / -4.4% | -5.9% / -4.0% | -5.9% / +3.6% |
| haswell | citm_catalog | dom | 2,188,120 | +1.2% / -1.2% | -2.5% / +2.1% | +1.2% / -2.0% | -2.5% / +2.0% | -2.8% / +1.8% | -4.6% / -1.6% | +0.9% / +1.1% |
| haswell | citm_catalog | ondemand | 3,297,270 | +0.8% / +0.1% | -1.6% / +2.4% | +0.8% / -0.1% | -1.6% / +2.5% | -1.8% / +1.9% | -3.0% / -0.4% | +0.7% / +1.6% |
| haswell | citm_catalog | validate | 104,783 | -0.2% / -1.6% | +8.7% / -0.3% | -0.2% / -1.3% | +8.7% / +0.3% | +17.7% / +2.6% | +8.7% / +8.1% | +8.7% / +0.6% |
| westmere | twitter | dom | 1,185,510 | -1.4% / -1.0% | -3.1% / +0.5% | — | — | — | -2.2% / +0.6% | +0.2% / +0.8% |
| westmere | twitter | ondemand | 2,670,670 | -0.8% / -0.3% | -1.7% / +0.4% | — | — | — | -1.2% / +0.1% | +0.1% / +0.3% |
| westmere | twitter | validate | 137,901 | -2.5% / -4.0% | -7.6% / -3.5% | — | — | — | -12.5% / -11.8% | -13.9% / -2.4% |
| westmere | citm_catalog | dom | 2,743,530 | -1.5% / -1.4% | -2.0% / +1.6% | — | — | — | -1.6% / +1.1% | +2.2% / +3.7% |
| westmere | citm_catalog | ondemand | 3,877,290 | -1.1% / -0.5% | -1.5% / +1.1% | — | — | — | -1.2% / +0.7% | +1.6% / +2.6% |
| westmere | citm_catalog | validate | 138,621 | -5.4% / -1.4% | +10.4% / +4.0% | — | — | — | -0.5% / +0.7% | -0.5% / +1.8% |

simdjson built by clang++ -O3:

| implementation | file | mode | stock, cycles | clang |
|---|---|---|---:|---|
| haswell | twitter | dom | 895,989 | -0.5% / +0.1% |
| haswell | twitter | ondemand | 2,398,860 | -0.2% / +0.1% |
| haswell | twitter | validate | 83,944 | +6.1% / -1.5% |
| haswell | citm_catalog | dom | 2,276,640 | -0.2% / +1.0% |
| haswell | citm_catalog | ondemand | 3,548,660 | -0.1% / +0.7% |
| haswell | citm_catalog | validate | 103,258 | +9.0% / +7.3% |
| westmere | twitter | dom | 1,219,290 | -3.2% / -0.8% |
| westmere | twitter | ondemand | 2,637,560 | -1.7% / -0.3% |
| westmere | twitter | validate | 125,788 | +3.1% / +1.3% |
| westmere | citm_catalog | dom | 2,945,130 | -3.0% / -0.9% |
| westmere | citm_catalog | ondemand | 4,099,130 | -2.3% / -1.2% |
| westmere | citm_catalog | validate | 151,258 | +17.1% / -5.0% |

**Reading.** Stage 1 is about 43 % of a DOM parse, so its differences arrive
diluted: every DOM and On-Demand row is within about 3 % of the stock library either way.
`validate` is a tenth of a parse, or less, and its rows move the most (up to 8 % between runs). The
assembly's westmere rows on citm_catalog.json (about +3 %) are the one gap that repeats: its
SSE4.2 stage 1 (below).

simdjson's fallback (scalar, not patched) takes 4.1 times the cycles of its haswell on
twitter.json's `dom` and 2.6 times on citm_catalog.json's.

arm64, **emulated** (the host instructions QEMU runs, not the speed of an ARM core), C / A64
assembly against the stock library: `dom` +8.6 / +9.6 % on twitter and +7.6 / +9.4 % on
citm_catalog, `ondemand` +5.9 / +7.3 % and +5.1 / +9.0 %, `validate` -1.0 / -0.9 % and -4.3 /
-3.8 %. Per vector both classifiers take 6 NEON instructions; what remains was not taken apart,
and QEMU's price for a table lookup is not a core's. It waits for ARM hardware (2.12).

## Stage 1 alone

[`harness/simdjson-stage1`](../../harness/simdjson-stage1), cycles per pass of the document,
against simdjson built by the same compiler (Rust and Odin: against Clang's):

| build | twitter, AVX2 | citm_catalog, AVX2 | twitter, SSE4.2 | citm_catalog, SSE4.2 |
|---|---:|---:|---:|---:|
| simdjson, GCC | 390k | 940k | 610k | 1429k |
| simdjson, Clang | 411k | 990k | 633k | 1517k |
| C, GCC | 366k (-6.0 %) | 909k (-3.3 %) | 599k (-1.8 %) | 1377k (-3.6 %) |
| C, Clang | 392k (-4.7 %) | 962k (-2.8 %) | 593k (-6.2 %) | 1442k (-5.0 %) |
| Rust (against Clang's) | 390k (-5.2 %) | 968k (-2.2 %) | — | — |
| Odin (against Clang's) | 364k (-11.4 %) | 889k (-10.2 %) | 598k (-5.5 %) | 1425k (-6.1 %) |
| NVOL's assembly (against GCC's) | 384k (-1.6 %) | 971k (+3.3 %) | 613k (+0.5 %) | 1497k (+4.7 %) |

All in one run, best of 9. C, Rust and Odin are under simdjson's cycles in every cell; NVOL's
assembly is under it on twitter.json with AVX2, level on SSE4.2, and 3 to 5 % over on
citm_catalog.json.

What it took, each step measured alone:

| found | change | effect |
|---|---|---|
| asm: ports 1 and 5 with 1750 more µops per 4 KiB than GCC | an `add` for a two-part `lea` where the flags are dead | -15 % cycles (AVX2) |
| asm: the indexer's steps out of line, weighted as rare | a loop makes rare only the arm it is directly in | -22 % (SSE4.2) |
| asm: UTF-8's `prev<1..3>` each with its `vperm2i128`; no `andn` | shared; `andn`; `sar` for `0 - (x >> 63)`; `lea` + `and` for `x & (x - 1)` | -7 to -8 % instructions |
| Clang computed the bit count twice ([T25](../TOOLCHAINS.md)) | `_mm_popcnt_u64` | -9 % (C, Clang) |
| Clang and rustc lose `blsr` after the first ([T23](../TOOLCHAINS.md)) | the `blsr64` primitive | -4 to -5 % on twitter |
| Clang stores and reloads each `"rm"` operand ([T24](../TOOLCHAINS.md)) | `"r"` in Clang | -12 % (C, Clang, SSE4.2) |
| the kernel wrote both blocks after both UTF-8 checks | simdjson's order: per block, its check and the write | -3 % (Clang), -5 % (Odin) |

Left (PENDING 55 g3): the assembly on citm_catalog.json, +4.7 % on SSE4.2 and +3.3 % on AVX2 over
simdjson's by GCC. On SSE4.2 it runs 7 % more instructions than GCC's C: three state words
spilled and reloaded per block. On AVX2 it runs as many as simdjson and mispredicts more.

## The four kernels in every language

`harness/bench-family.sh json | utf8 | numbers | strings`: instructions / cycles per call of
NVOL's assembly, and each build against it. Path 1 is AVX2, 0 the SSE path.

| op | size | path | asm | gcc | clang | gxx | clangxx | rust | odin |
|---|---|---|---|---|---|---|---|---|---|
| json | 64 | 1 | 358 / 126.4 | +8% / +4% | -8% / -14% | +8% / +7% | -8% / -13% | -8% / -12% | -7% / -13% |
| json | 64 | 0 | 629 / 194.2 | -6% / -2% | -15% / -25% | — | — | — | -15% / -22% |
| json | 256 | 1 | 1109 / 330.2 | +15% / +7% | -4% / +6% | +15% / +8% | -4% / +5% | -4% / +7% | -5% / +4% |
| json | 256 | 0 | 2175 / 608.6 | -5% / -0% | -11% / -10% | — | — | — | -11% / -12% |
| json | 4096 | 1 | 16119 / 4419.4 | +12% / +4% | -3% / +13% | +12% / +4% | -3% / +13% | -3% / +13% | -4% / +10% |
| json | 4096 | 0 | 32481 / 8634.8 | -8% / -4% | -11% / -4% | — | — | — | -11% / -8% |
| json | 65536 | 1 | 256722 / 70187.2 | +12% / +3% | -3% / +13% | +12% / +4% | -3% / +13% | -3% / +14% | -4% / +10% |
| json | 65536 | 0 | 518886 / 137438.7 | -8% / -5% | -11% / -4% | — | — | — | -11% / -8% |
| utf8 | 16 | 1 | 64 / 16.0 | -23% / -6% | -5% / +1% | -23% / -6% | -6% / +4% | -30% / -9% | +0% / +19% |
| utf8 | 16 | 0 | 64 / 16.3 | -33% / -35% | -14% / -1% | — | — | — | -2% / +11% |
| utf8 | 64 | 1 | 94 / 24.1 | +16% / +18% | +4% / +3% | +16% / +19% | +3% / +7% | +4% / +12% | +5% / +6% |
| utf8 | 64 | 0 | 169 / 43.0 | +24% / +21% | +5% / +3% | — | — | — | +1% / -2% |
| utf8 | 256 | 1 | 247 / 72.7 | +10% / +6% | +4% / -3% | +10% / +6% | +4% / -2% | +5% / +11% | +2% / +6% |
| utf8 | 256 | 0 | 547 / 136.1 | +23% / +22% | +5% / +5% | — | — | — | +2% / +1% |
| utf8 | 4096 | 1 | 2956 / 898.9 | +6% / +4% | +4% / -0% | +6% / +4% | +4% / +0% | +6% / +16% | +0% / +5% |
| utf8 | 4096 | 0 | 7135 / 1752.9 | +22% / +22% | +6% / +6% | — | — | — | +2% / +2% |
| utf8 | 65536 | 1 | 46885 / 15219.1 | +5% / -2% | +4% / +0% | +5% / +3% | +4% / +1% | +6% / +25% | +0% / +5% |
| utf8 | 65536 | 0 | 114163 / 28468.9 | +22% / +21% | +6% / +5% | — | — | — | +2% / +2% |
| digits | 64 | 1 | 175 / 50.1 | +9% / +16% | -24% / -0% | +9% / +31% | -29% / +0% | -1% / +22% | -13% / +16% |
| digits | 64 | 0 | 215 / 65.2 | -11% / -11% | -16% / -11% | — | — | — | -7% / -0% |
| digits | 256 | 1 | 679 / 217.5 | +9% / +13% | -24% / -2% | +9% / +27% | -29% / -11% | -4% / +14% | -14% / +4% |
| digits | 256 | 0 | 839 / 279.2 | -11% / -10% | -15% / -10% | — | — | — | -7% / -8% |
| digits | 4096 | 1 | 10759 / 3121.3 | +10% / +16% | -24% / -0% | +10% / +32% | -29% / -0% | -5% / +16% | -14% / +16% |
| digits | 4096 | 0 | 13319 / 4139.7 | -12% / -10% | -15% / -12% | — | — | — | -8% / -0% |
| copy_and_find | 64 | 1 | 53 / 17.1 | +15% / +11% | -17% / -7% | +15% / +11% | -21% / -11% | +13% / -4% | -8% / -21% |
| copy_and_find | 64 | 0 | 75 / 21.0 | +8% / +5% | -12% / -9% | — | — | — | -3% / -13% |
| copy_and_find | 256 | 1 | 179 / 59.0 | +18% / +14% | -12% / -2% | +18% / +15% | -16% / -13% | +11% / -2% | -6% / -16% |
| copy_and_find | 256 | 0 | 267 / 75.1 | +9% / +9% | -8% / -3% | — | — | — | -1% / -9% |
| copy_and_find | 4096 | 1 | 2699 / 920.0 | +19% / +14% | -10% / -0% | +19% / +14% | -14% / -13% | +10% / +1% | -5% / -10% |
| copy_and_find | 4096 | 0 | 4107 / 1178.6 | +9% / +8% | -6% / -0% | — | — | — | -0% / -6% |
| copy_and_find | 65536 | 1 | 43019 / 14468.7 | +19% / +14% | -10% / -0% | +19% / +14% | -14% / -11% | +10% / +9% | -5% / -4% |
| copy_and_find | 65536 | 0 | 65547 / 18590.2 | +9% / +10% | -6% / +0% | — | — | — | -0% / +2% |
