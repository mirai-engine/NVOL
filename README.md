# NVOL — Native Vector Operations Library

A generator (in Python) of verified libraries of low-level SIMD operations
for **C, C++, Rust, Python and Odin**, on x86_64 and aarch64, and in **its own assembly**
(x86-64: NASM and GNU as on Win64 and System V, MASM on Win64; aarch64: GNU as, AAPCS64, NEON.
NVOL lowers the IR to instructions, with no compiler in between).

The in-house assembly is the internal reference (mature since 2026-11-22, [criterion](docs/PENDING.md)):
each language is compared against it and every difference is explained. This separates NVOL's
problems from those of each compiler or toolchain ([design](docs/DESIGN.md#principles)).

First goal: replace all the SIMD that [ripgrep](https://github.com/BurntSushi/ripgrep) uses, with
identical results and equal or better performance. This is the base for
[grepper](https://github.com/5hif7y/grepper), the 1:1 port of ripgrep to Odin.
See [docs/RIPGREP_SIMD_INVENTORY.md](docs/RIPGREP_SIMD_INVENTORY.md).

Second goal (phase C, done 2026-12-23): SIMD cryptography equal to or better than the best of
libsodium, intel-ipsec-mb and BLAKE3, constant time checked in three layers. The ChaCha20
family, Salsa20, Poly1305, the two AEADs, AES-CTR, AES-GCM, AES-XTS, AEGIS, BLAKE3 and BLAKE2
are done and [measured in every language](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md): ahead
in the ChaCha20 AEADs and `secretbox`, behind in BLAKE3, BLAKE2b and AES-128-GCM (PENDING 55)
([inventory](docs/CRYPTO_SIMD_INVENTORY.md), [API and constant time](docs/CRYPTO_API.md)).

## Usage

Before each commit, run the full verification (generator; C with GCC, Clang and MSVC; C++,
Rust, Odin and assembly; native, aarch64 under QEMU and System V in WSL). It fails if any step
fails:

```sh
bash harness/verify.sh                       # SKIP="rust-a64 odin-a64" to skip steps on request
bash harness/verify.sh --changed             # only the steps the uncommitted changes reach
bash harness/verify.sh --family aes          # every step, narrowed to one algorithm family
bash harness/bench-family.sh aes             # that family's benchmark in every language (Linux or WSL, idle machine)
```

```sh
python -m nvol list                          # ISAs, kernels and primitives
python -m nvol check --cases 50              # kernels (IR) vs oracle, with UB checking
python -m nvol gen --out generated           # generates C, C++, Rust, Python, Odin (x86_64 + aarch64), NASM, MASM (x86_64) and GNU as (x86_64 + aarch64)
python -m nvol gen --lang rust --arch x86_64 --isa sse2,avx2 --kernels memchr,count
python -m pytest -q tests                    # generated C and asm through the forced paths (base, AVX2, SSE4.2) + generated/ up to date
nasm -f win64 generated/nasm/nvol_x86_64_win64.asm -o k.obj && gcc -shared -DNVOL_BUILD_DLL -o nvol.dll generated/nasm/nvol.c k.obj
nasm -f elf64 generated/nasm/nvol_x86_64_sysv.asm -o k.o && cc -shared -fPIC -o libnvol.so generated/nasm/nvol.c k.o
ml64 -c -Fo k.obj generated/masm/nvol_x86_64_win64.asm && cl /LD /DNVOL_BUILD_DLL generated/masm/nvol.c k.obj
as --64 -o k.o generated/gas/nvol_x86_64_sysv.s && cc -shared -fPIC -o libnvol.so generated/gas/nvol.c k.o
aarch64-linux-gnu-as -o k.o generated/gas/nvol_aarch64_aapcs64.s && aarch64-linux-gnu-gcc -shared -fPIC -o libnvol.so generated/gas/nvol.c k.o
wsl -d Alpine -- sh harness/asm/run-a64.sh   # aarch64 asm: GNU as = Clang bytes, smoke, test_asm + native suites under QEMU
cd harness/rust && cargo test --release      # generated Rust vs naive and vs the memchr crate
cd harness/rust && cargo run --release --bin bench
odin run harness/odin/tests -collection:nvol=generated -define:NVOL_TESTING=true -o:speed   # Odin: AVX2, base (SSE2/SSSE3), SSE4.2 and SSE2 alone
ODIN=odin QEMU="wsl -d Alpine -- qemu-aarch64" bash harness/odin/run-aarch64.sh
cargo build --release --manifest-path harness/rust-ffi/Cargo.toml   # Odin vs Rust in the same process:
odin run harness/odin/xbench -collection:nvol=generated -o:speed
RIPGREP=../ripgrep TEST=1 bash harness/ripgrep-e2e/setup.sh   # ripgrep built on NVOL + its tests
python harness/ripgrep-e2e/bench.py                             # identical output + timings vs original ripgrep
QEMU="wsl -d Alpine -- qemu-aarch64" bash harness/run-aarch64.sh   # NEON parity under QEMU
wsl -d Alpine -- sh harness/cpp/setup-aarch64-sysroot.sh          # once: aarch64 sysroot for the cpp-a64 and asm-a64 steps
```

Requirements: Python ≥ 3.9 (no dependencies to generate), `pytest` + GCC/Clang
for the tests, stable Rust and Odin (dev-2026-12 or later: the verify runs 709b1cf; Arch still
packages dev-2026-10, so the release tarball) for their harnesses; for aarch64, QEMU (WSL works) and Clang;
for the assembly, NASM and `ml64` (MSVC, which the `asm` step also uses; in WSL:
`apk add nasm gcc g++ musl-dev python3 py3-pytest`). The `ct` step needs a second WSL
distribution, `archlinux` (`CT_DISTRO`), with valgrind, gcc, g++, clang, nasm, binutils,
rustc and odin.

## Operations

x86_64: SSE2 / SSSE3 / SSE4.2 / AVX2 with runtime dispatch. aarch64: NEON.
Each generated file contains both architectures (`#if` / `cfg(target_arch)`).

| API | Parity with | Status |
|---|---|---|
| `memchr`, `memchr2`, `memchr3` | `memchr` 2.8.3 | ✅ tested + parity |
| `memrchr`, `memrchr2`, `memrchr3` | `memchr` 2.8.3 | ✅ tested + parity |
| `count` (SAD strategy) | `memchr_iter().count()` | ✅ tested, **2-3.5× faster** |
| `count_parity` | `memchr` `count_raw` | ✅ tested + parity |
| `first_non_ascii` | `bstr` 1.13 | ✅ tested |
| `memchr_iter`, `memrchr_iter` (1-3 needles, double-ended) | `memchr::Memchr{,2,3}` | ✅ tested + parity; `.count()` 2-4× faster, `memrchr_iter` ~+10 % |
| `memmem` (`Finder`, `find`, `find_iter`: packed pair SSE2/AVX2 + Two-Way + Rabin-Karp) | `memchr::memmem` | ✅ tested + parity; packed pair +13…+63 % |
| Teddy (`packed::Searcher`: Slim SSSE3/AVX2, Fat AVX2, masks 1-4) | `aho-corasick` 1.1.5 | ✅ tested + parity; construction 7-23× faster |
| Byte sets: first byte in a set or outside it (`find_not`), and a pair of sets at two distances (with a candidate mask); a single `pshufb` when the members have distinct low nibbles | ugrep 7.8.5 (`pinN_one`, `pinN_pma`); rapidjson | ✅ tested; equal to or better than ugrep's `cmpeq` chains for N = 2-16 (up to 2.9×) |
| JSON stage 1 (`json_index_raw`: the structural positions of 64-byte blocks, with the escape, string and scalar state carried between calls, and UTF-8 checked in the same pass), UTF-8 validation, eight digits, the string copy | simdjson 5.2.0 | ✅ tested against byte-by-byte oracles; stage 1 at or under simdjson's cycles in C, C++, Rust and Odin ([report](docs/benchmarks/2026-12-23-simdjson-wsl.md)); the assembly's SSE4.2 stage 1 up to 4.5 % over |
| **simdjson** built on NVOL (stage 1, `validate_utf8`, digits, strings; any language's build) | simdjson 5.2.0 | ✅ identical results (its corpus, 18000 fuzz cases; its own tests but the two that need C++11); a whole parse within about 3 % either way |
| **Full ripgrep** built on NVOL (memchr + aho-corasick patched) | ripgrep 15 (`178cc02`) | ✅ same test suite, identical output, equal performance within noise |
| **ugrep** built on NVOL (`memchr`, counting, literals and byte sets; `nvol.hpp`) | ugrep 7.8.5 | ✅ same suite, identical output; literals −14…−26 %, large sets −35 % end to end; no query slower beyond noise |
| **rapidjson** built on NVOL (whitespace skipping and end-of-string search; `nvol.hpp`) | rapidjson `297637b` | ✅ 2067 identical results (535 files, fuzz included) across the 5 builds; `Parse` and `ParseInsitu` up to −25 %, writing up to −22 %; equal to or better than SSE2 and SSE4.2 (NVOL built the same way) in every operation, measured with counters on an idle machine |
| ChaCha20 (IETF and original nonces), HChaCha20, XChaCha20: scalar, SSE2, SSSE3, AVX2, NEON | libsodium, intel-ipsec-mb | ✅ tested (RFC 8439, the xchacha draft) and constant time in three layers; Clang, Odin and C++ at or above the best reference at every size; NVOL's assembly ~5 % under at 16 KiB-1 MiB and 5-7 % at 64 B, GCC 3-8 % at 16 KiB-1 MiB ([C3x](docs/PENDING.md)) |
| Salsa20, Salsa20/12, Salsa20/8, HSalsa20, XSalsa20: scalar, SSE2, AVX2, NEON | libsodium | ✅ tested (the Salsa20 specification, NaCl's vectors) and constant time in three layers; [level with it (GCC 3 % behind)](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| `secretbox` (XSalsa20-Poly1305: detached seal, open, verify) | libsodium's `crypto_secretbox` | ✅ tested (NaCl's vector) and constant time in three layers; [6-26 % ahead of it](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| AES-128 and AES-256: key schedules and CTR (AES-NI, ARMv8 AES; a constant-time bitsliced fallback without them) | intel-ipsec-mb | ✅ tested (FIPS 197, SP 800-38A, CAVP) and constant time in three layers; [level, ahead on short messages; the fallback 28 % behind BearSSL](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| AES-128-GCM and AES-256-GCM (encrypt, decrypt, verify; 96-bit IV; PCLMULQDQ GHASH, 8 blocks a reduction) | intel-ipsec-mb, libsodium's `aes256gcm` | ✅ tested (CAVP, Wycheproof) and constant time in three layers; [AES-256 level from 1 KiB, AES-128 8-12 % behind](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| XTS-AES-128 and XTS-AES-256 (one data unit, ciphertext stealing, in place) | intel-ipsec-mb | ✅ tested (CAVP, Wycheproof) and constant time in three layers; [measured (no reference has it)](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| AEGIS-128L and AEGIS-256 (encrypt, decrypt; 16- or 32-byte tags) | libsodium | ✅ tested (draft -18, Wycheproof) and constant time in three layers; [level in C and C++, AEGIS-128L 13-24 % behind in Rust and Odin](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| BLAKE3 (hash, keyed_hash, derive_key, extendable output; hash_many SSE2/SSSE3/NEON 4-way, AVX2 8-way) | BLAKE3 | ✅ tested (test_vectors.json); [7-32 % behind](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md) |
| BLAKE2b and BLAKE2s (incremental, keyed, salt and personalization; scalar) | libsodium | ✅ tested (BLAKE2's KAT); the vector forms and the measurement open |
| Poly1305 (scalar radix 2^44, AVX2 radix 2^26 4-way, NEON 2-way) | libsodium, intel-ipsec-mb | ✅ tested; 1.5-2× the best reference from 1 KiB |
| ChaCha20-Poly1305 and XChaCha20-Poly1305 (encrypt, decrypt, detached verify) | libsodium, intel-ipsec-mb | ✅ tested (RFC 8439, Wycheproof); in C and Odin equal to or better than both at every size measured, 1.3× at 1 MiB; NVOL's assembly under libsodium on XChaCha20-Poly1305 at 64 B (116 against 139 MB/s) |
| `ct_eq`, `wipe`, `random_deterministic` | — | ✅ tested, constant time |
| `nvol_mollify27_row_f32`: a row of the 3 x 3 x 3 mollifier [1 2 1]³ / 64 of a field between walls (SSE2, AVX2, NEON) | mirai's scalar loop | ✅ tested, bit for bit; [13.6-29× on AVX2 at rows of 8 to 32 cells](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o11-the-kernel) |
| `nvol_transpose_f32`: the transposition of an f32 matrix, any w and h (SSE2, AVX2, NEON) | a scalar loop in blocks | ✅ tested, the values as words; [3.5-5.2× on AVX2 in L1, 1.4-2.3× on large square matrices; under 4 on a side it loses to a plain loop](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-the-kernel) |
| `nvol_transpose_strided_f32`: the same for rows that start a stride apart: lines inside larger arrays, a part of a matrix (SSE2, AVX2, NEON) | the one above | ✅ tested, the gaps neither read nor written; [the bank of biquads below from its first frame, where moving whole lines lost](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-with-strides) |
| `nvol_biquad8_f32`: a bank of eight cascades of biquads over a chunk of samples (SSE2, AVX2, NEON) | mirai's scalar loop | ✅ tested, bit for bit; [6.4-13.6× on AVX2 at 3 to 5 stages over 256 frames, the transpositions included](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o10-the-kernel), and [1.4-1.6× from one frame](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-with-strides) |
| `nvol_rfft_split_batch`, `nvol_rfft_merge_batch`: the real FFTs of many sequences from the complex ones of half their size, and back (SSE2, AVX2, NEON) | mirai's scalar loop | ✅ tested, bit for bit; [the whole transform of eight signals of 512 samples 4.8× on AVX2, the transpositions included; one signal at a time loses](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o6-the-kernel) |
| `nvol_minmod_slopes_f32`, `nvol_shallow_velocity_f32`: the limited slopes of a row of a shallow sheet, and its velocities where it may be nearly dry (SSE2, AVX2, NEON) | mirai's scalar loops | ✅ tested, bit for bit; [rows of 32 on AVX2: the slopes 8×, the velocities 3.3-4.6×; rows under 4 cells lose or tie](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o13-the-kernels) |
| `nvol_f32_to_q15`, `nvol_q15_to_f32`, `nvol_i32_to_f32`, `nvol_max_abs_f32`: f32 to Q15 by a scale and back, with one scale or one a column (SSE2, AVX2, NEON) | mirai's scalar loops | ✅ tested, bit for bit; no client today; [batches on AVX2: 13-15× to Q15, 8-10× back; under 4 values they lose](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o8-the-kernels) |
| `nvol_fwht16_f32`: the fast Walsh-Hadamard transform of vectors of 16 (SSE2, AVX2, NEON) | mirai's scalar code | ✅ tested, bit for bit; no client today; [4.4× straight scalar code on AVX2 from 16 vectors a call on; one vector a call loses to it](docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o9-the-kernel) |
| All of the above on NEON (aarch64) | `memchr` / `aho-corasick` on aarch64 | ✅ tested (QEMU); performance not measured on ARM hardware |

## Performance (i5-7400, AVX2, GB/s; details in [docs/benchmarks](docs/benchmarks/))

| op | 32 B | 64 KiB | 1 MiB |
|---|---|---|---|
| memchr (absent) | 8.04 vs 6.90 | 86.0 vs 87.8 | 54.9 vs 54.7 |
| memrchr (absent) | 7.49 vs 6.09 | 77.2 vs 75.7 | 52.6 vs 52.1 |
| memchr2 (absent) | 7.47 vs 6.17 | 53.8 vs 53.4 | 42.1 vs 41.4 |
| memchr3 (absent) | 5.81 vs 4.74 | 39.6 vs 38.8 | 33.3 vs 33.0 |
| count `\n` | 6.55 vs 2.54 | **89.2 vs 26.0** | **55.4 vs 25.0** |

(NVOL generated in Rust vs the `memchr` crate, interleaved A/B; `memmem` and Teddy in
[docs/benchmarks](docs/benchmarks/2026-11-18-audit-i5-7400-windows.md).) Dispatch is ifunc-style,
like `memchr`: a function pointer resolved once. Everything still missing is in
[docs/PENDING.md](docs/PENDING.md).

## How it works

Kernels are written in Python on a minimal IR. A strict reference interpreter (the semantics of
each primitive in Python) executes the same tree, and the backends print it. Details in
[docs/DESIGN.md](docs/DESIGN.md).

```
nvol/primitives.py  semantics + contract of each primitive
nvol/isa.py         lowering primitive → intrinsic (SSE2, SSSE3, SSE4.2, AVX2, AES-NI, NEON) per language
nvol/ir.py          IR + Builder
nvol/kernels/       memchr.py, count.py, ascii.py, memmem.py, rank.py, teddy.py, byteset.py, dispatch.py (ifunc), chacha.py, salsa.py, poly1305.py, aead.py, secretbox.py, aes.py, gcm.py, xts.py, aegis.py, blake3.py, blake2.py, ct.py
nvol/interp.py      reference interpreter (detects UB)
nvol/oracle.py      executable specification of each API (oracle_crypto.py: the ciphers, from their RFCs)
nvol/ctcheck.py     constant time, first layer (the IR); nvol/asm/ctcheck.py is the second (the assembly)
nvol/backends/      c.py (C and C++), rust.py, python.py, odin.py, iters.py (memchr_iter), finder.py (memmem), packed.py (Teddy)
nvol/asm/           lower.py (IR → instructions, with inlining; shared by the targets), x86.py (x86-64 instruction selection, spill code, frame), a64.py (A64 and NEON selection, AAPCS64 frame, branch ranges), regalloc.py (intervals with holes, spill splitting, jump cleanup), abi.py (Win64, System V, AAPCS64), encode.py (x86 lengths, jump sizes), nasm.py, masm.py, gas.py (AT&T), gas_a64.py (aarch64), samebytes.py (every syntax and assembler gives the same code)
generated/          current generator output
archive/            implementations no longer used or rejected after measuring, kept readable (nothing builds them)
harness/verify.sh   full verification (see Usage)
harness/c           the whole pytest suite with Clang (run-clang.sh); compile_commands.py for indexing generated/
harness/parity      each language build against NVOL's assembly, with counters (docs/PARITY.md)
harness/rust        parity tests + benchmark vs memchr
harness/cpp         smoke test of the C++ header (native and aarch64 under QEMU)
harness/asm         smoke of generated/{nasm,masm,gas} (gcc and MSVC on Win64; System V in WSL with the whole asm pytest; aarch64 under QEMU: run-a64.sh), counters, a64_static.py
harness/odin        tests, benchmarks and counters of the Odin backend
harness/ct          constant time, third layer: every backend's ct functions under valgrind memcheck
harness/ripgrep-e2e patches to memchr/aho-corasick to build ripgrep on NVOL
harness/ugrep-e2e   patch to ugrep (C++) on nvol.hpp; build, bench and set microbench in WSL
harness/rapidjson-e2e patch to rapidjson on nvol.hpp; 5 builds (no SIMD, SSE2, SSE4.2, NVOL, NVOL with -msse4.2), fuzz check, bench and counters in WSL
harness/simdjson-e2e  patch to simdjson 5.2.0 on any language's build of NVOL; fuzz check, counters, arm64 under QEMU
```

## Roadmap

1. ~~Inventory of ripgrep's SIMD~~ · ~~IR + interpreter + C/C++/Rust/Python backends~~ ·
   ~~memchr/memrchr 1-3, count, first_non_ascii~~
2. ~~Cached ifunc dispatch~~ · ~~`memchr_iter`~~ · ~~raw signature `(start, end) -> *const u8`~~
3. ~~`memmem`~~ (packed pair, Two-Way, Rabin-Karp, rarity table; Shift-Or is not on ripgrep's
   path).
4. ~~Teddy~~ (Slim128/Slim256/Fat256 × masks 1-4; SSSE3 ISA; function table in the IR).
5. ~~NEON (aarch64)~~ (parity tested under QEMU; still to be measured on ARM hardware).
6. ~~Odin backend~~ · ~~ripgrep end to end on NVOL~~ → **`grepper` starts**.
7. Formal verification of primitives (bitvectors/SMT).
8. Assembly as internal reference: ~~x86-64 in NASM, Win64 and System V~~ · ~~MASM~~ ·
   ~~GNU as~~ · ~~same bytes in all three~~ · ~~review~~ · ~~optimization against
   GCC/Clang/MSVC~~ (median instruction count +0.2 % at 4 KiB, +5.1 % at 16 B) · ~~aarch64~~
   (tested under QEMU; +12.2 % static instructions against Clang -O2) · ~~maturity~~ (every
   row equal or better in instructions than the best of GCC and Clang, or a listed deviation
   with its cause).
9. ~~Parity of each language against the assembly, with each difference explained~~
   ([parity log](docs/PARITY.md), [toolchain log](docs/TOOLCHAINS.md); `harness/parity`).
   Every change accepted with a worse row is in the [trade-off log](docs/TRADEOFFS.md).
   Open: the rows with the same instructions and more cycles, with item 25
   ([report](docs/benchmarks/2026-11-22-cycle-gaps.md)).
10. ~~simdjson (phase 6)~~: its kernels, and simdjson running on them
    ([report](docs/benchmarks/2026-12-23-simdjson-wsl.md)).
11. ~~SIMD cryptography (phase C)~~: every kernel done and measured ([report](docs/benchmarks/2026-12-23-crypto-i5-7400-wsl.md)); the rows
    under their reference are PENDING 55.

## License

Dual-licensed under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your option,
including the generated code. Third-party material and its notices are in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Contributions follow
[CONTRIBUTING.md](CONTRIBUTING.md).
