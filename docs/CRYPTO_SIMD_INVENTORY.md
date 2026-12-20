# SIMD inventory of libsodium, intel-ipsec-mb and BLAKE3 versus NVOL

Phase C's references (PENDING, phase C), read and measured on 2026-11-29 for C0. Each
reference is cloned in `Research-LLOG/crypto-ref/` (Windows, for reading) and built in WSL by
`harness/crypto-e2e/setup.sh` (pinned commits, below). "NVOL" is what `main` has today; the last
column of each table is the phase C step, or the phase 6 item, that adds what is missing.

| Reference | Tag | Commit | Date | License |
|---|---|---|---|---|
| libsodium | 1.0.22-RELEASE | `77e1ce5` | 2026-04-09 | ISC (© Frank Denis); the SIMD files carry no header of their own |
| intel-ipsec-mb | v3.0.1 | `0d026dc` | 2026-10-22 | BSD-3-Clause (© Intel), SPDX per file; `lib/openssl/` is Apache-2.0 and holds none of the kernels below |
| BLAKE3 | 1.8.8 | `282d066` | 2026-11-26 | CC0-1.0, Apache-2.0 or Apache-2.0 WITH LLVM-exception, at the user's choice |

None of their code is in NVOL yet, so `THIRD_PARTY_NOTICES.md` is unchanged. Each step that
adapts a technique adds its entry there, with these licenses.

## What each reference covers

| Algorithm | libsodium | intel-ipsec-mb | BLAKE3 | The bar on this machine |
|---|---|---|---|---|
| ChaCha20 (IETF and original) | SSSE3 4 blocks, AVX2 8 blocks (dolbeau) | SSE 4, AVX2 8, AVX-512 16 blocks | — | ipsec-mb at 1 KiB and up, libsodium at 64 B |
| HChaCha20, XChaCha20 | HChaCha20 scalar only; XChaCha20 = HChaCha20 + the dispatched ChaCha20 | — | — | libsodium |
| Poly1305 | SSE2 radix 2^26, 2 lanes (64-bit lanes of an xmm) | scalar radix 2^64; AVX-512 radix 2^26; IFMA radix 2^44 | — | libsodium at 16 KiB and up, ipsec-mb at 64 B |
| ChaCha20-Poly1305 | glue over the two above (not stitched) | glue; fused key generation on SSE and AVX-512, not AVX2 | — | ipsec-mb up to 1 KiB, a tie above |
| XChaCha20-Poly1305 | glue | — | — | libsodium |
| AES-128-GCM | — | 8 blocks stitched (AVX2 type 1) | — | ipsec-mb |
| AES-256-GCM | AES-NI 7 blocks aggregated (x86); armcrypto 6 blocks (A64) | 8 blocks stitched | — | ipsec-mb |
| AES-CTR | — (only inside GCM) | 8 blocks interleaved; VAES 16 | — | ipsec-mb |
| AES-XTS | — | — (not in v3.0.1) | — | **none**: see C7 below |
| AEGIS-128L, AEGIS-256 | AES-NI, armcrypto, software AES | — | — | libsodium |
| BLAKE3 | — | — | SSE2/SSE4.1 compress, AVX2 8-way hash_many, AVX-512 16-way, NEON 4-way | BLAKE3 |
| AES key expansion | `aeskeygenassist` (inside GCM only) | `aeskeygenassist` + `aesimc` for decryption keys | — | — |

AArch64: libsodium's armcrypto AES-GCM and AEGIS and BLAKE3's NEON `hash_many` are the only
A64 SIMD paths; ipsec-mb has no AArch64 code in this repository (the Arm port is a separate
fork), and nobody has NEON ChaCha20 or Poly1305. A64 runs under QEMU here, so it has no speed
bar in any case: correctness only.

## Which one is fastest here

i5-7400 (Kaby Lake, 3.0 GHz TSC; AES-NI, PCLMULQDQ, AVX2, BMI2, ADX; no VAES, VPCLMULQDQ,
SHA-NI, GFNI or AVX-512), WSL Arch, GCC 16.2.1. `harness/crypto-e2e/bench.c`: one thread, one
buffer, encryption (or the MAC, or the hash), no associated data; each value is the best of 15
runs, and the best over six passes in two sessions. MB/s (10^6 bytes per second), cycles per
byte at the TSC rate in brackets.

**Noise:** another user process held one core during both sessions. Within a session the
three passes spread up to 50% at the small sizes, but the best values of the two sessions agree
within 6% on every row. So rows closer than 6% are ties.

| Operation | Library | 64 B | 1 KiB | 16 KiB | 1 MiB |
|---|---|---|---|---|---|
| ChaCha20 | libsodium | **499** (6.01) | 2258 (1.33) | 2460 (1.22) | 2430 (1.23) |
| ChaCha20 | ipsec-mb | 428 (7.00) | 2378 (1.26) | **2676** (1.12) | **2665** (1.13) |
| Poly1305 | libsodium | 659 (4.55) | 2546 (1.18) | **3095** (0.97) | **3072** (0.98) |
| Poly1305 | ipsec-mb | **829** (3.62) | 2556 (1.17) | 2837 (1.06) | 2881 (1.04) |
| ChaCha20-Poly1305 | libsodium | 175 (17.1) | 1036 (2.90) | 1337 (2.24) | 1382 (2.17) |
| ChaCha20-Poly1305 | ipsec-mb | **242** (12.4) | **1182** (2.54) | 1346 (2.23) | 1395 (2.15) |
| XChaCha20-Poly1305 | libsodium | 136 (22.0) | 931 (3.22) | 1303 (2.30) | 1360 (2.21) |
| AES-128-CTR | ipsec-mb | 958 (3.13) | 4092 (0.73) | 4939 (0.61) | 5169 (0.58) |
| AES-256-CTR | ipsec-mb | 905 (3.31) | 3116 (0.96) | 3565 (0.84) | 3716 (0.81) |
| AES-128-GCM | ipsec-mb | 1064 (2.82) | 4043 (0.74) | 4859 (0.62) | 4938 (0.61) |
| AES-256-GCM | libsodium | 641 (4.68) | 2413 (1.24) | 2780 (1.08) | 2783 (1.08) |
| AES-256-GCM | ipsec-mb | **975** (3.08) | **2991** (1.00) | **3557** (0.84) | **3644** (0.82) |
| AEGIS-128L | libsodium | 868 (3.46) | 6975 (0.43) | 12002 (0.25) | 12795 (0.23) |
| AEGIS-256 | libsodium | 806 (3.72) | 5299 (0.57) | 7706 (0.39) | 8064 (0.37) |
| BLAKE3 | BLAKE3 | 497 (6.04) | 963 (3.12) | 3343 (0.90) | 3457 (0.87) |
| BLAKE2b (context) | libsodium | 370 (8.11) | 981 (3.06) | 1030 (2.91) | 1043 (2.88) |

How to read it:
- **ipsec-mb's ChaCha20, Poly1305 and CTR** rows go through the job API (one submit and flush
  per call), because it has no direct API for them; its 64 B rows include that cost. GCM and
  ChaCha20-Poly1305 use the direct API.
- **ChaCha20-Poly1305 is not stitched** in either library on AVX2: both run the cipher and the
  MAC as two passes, and both reach about the harmonic sum of the two (1/(1/2665 + 1/3072) =
  1427 MB/s). One loop that interleaves ChaCha20's vector work with Poly1305's scalar
  multiplies is where NVOL can beat the bar, not only meet it.
- **BLAKE3 at 1 KiB** is one chunk: compressed block by block with SSE4.1, the AVX2 8-way path
  needs eight chunks (8 KiB). At 16 KiB it uses AVX2.
- **BLAKE2b** is libsodium's generic hash. Given for context at first, it joined phase C on
  2026-11-30 with the rest of the ChaCha family (PENDING C1b, C9b).

## The implementations, file by file

### libsodium (`src/libsodium/`)

Dispatch: `sodium_init()` (`sodium/core.c:44-49`) calls each `_pick_best_implementation`, from
the CPU features of `sodium/runtime.c`. AES-256-GCM has no dispatch table: the backend is chosen
at compile time and `crypto_aead_aes256gcm_is_available()` reports `pclmul & aesni & avx`
(`aead_aes256gcm_aesni.c:1013`); the encrypt and decrypt functions do not check it themselves.

| File | ISA | Technique |
|---|---|---|
| `crypto_stream/chacha20/dolbeau/chacha20_dolbeau-avx2.c` + `u8.h` | AVX2 | 8 blocks transposed (one ymm per state word); 512 B per iteration; rotations by 16 and 8 with `vpshufb`, by 12 and 7 with shift and or; counter by a 64-bit add of {0..7}; output transposed with unpack 32/64 and `vperm2i128` 0x20/0x31; tails in `u4.h`, `u1.h`, `u0.h` |
| `.../chacha20_dolbeau-ssse3.c` + `u4.h` | SSSE3 | 4 blocks transposed, 256 B per iteration, same rotations |
| `.../dolbeau/u1.h`, `u0.h` | as the includer | one block in row form, diagonalised with `pshufd` 0x93/0x4E/0x39; 12 and 7 by shift and xor; `u0.h` does the partial block in a stack buffer and wipes it |
| `crypto_core/hchacha20/core_hchacha20.c` | scalar | `ROTL32` quarter rounds |
| `crypto_onetimeauth/poly1305/sse2/poly1305_sse2.c` | SSE2 (needs `HAVE_TI_MODE`) | radix 2^26, 5 limbs, two message streams in the two u64 lanes, `pmuludq`; r², r⁴ and their ×5 precomputed; 64 B per iteration (H·r⁴ + M·r² + M′), then a 32 B step; key setup and the final reduction scalar on `uint128_t`; `addq`/`adcq` inline asm |
| `.../poly1305/donna/poly1305_donna64.h` | scalar | radix 2^44 on `uint128_t` (the fallback) |
| `crypto_aead/aes256gcm/aesni/aead_aes256gcm_aesni.c` | AES-NI, PCLMUL, AVX (VEX-encoded SSE intrinsics) | AES-256 by `aesenc`/`aesenclast`, keys by `aeskeygenassist`; GHASH aggregated over 7 blocks (14 powers of H), schoolbook (4 `pclmulqdq` per block, Karatsuba compiled out), sums kept unreduced and reduced once per group by two folds with 0xc2…00; CTR of the next 7 blocks interleaved with GHASH of the previous ones |
| `.../aes256gcm/armcrypto/aead_aes256gcm_armcrypto.c` | A64 crypto | the same algorithm with `aese`+`aesmc`, 6 blocks, 12 powers; key schedule by `aese` on a zero key plus `tbl`; `pmull`/`pmull2` |
| `crypto_aead/aegis128l/aegis128l_aesni.c` (+ `_common.h`) | AES-NI, AVX | state of 8 xmm, one `aesenc` per word per update, 32 B rate, 10 init and 7 final updates, 32 B tag by default |
| `crypto_aead/aegis256/aegis256_aesni.c` (+ `_common.h`) | AES-NI, AVX | state of 6 xmm, 16 B rate |
| `aegis128l_armcrypto.c`, `aegis256_armcrypto.c` | A64 crypto | `veor(vaesmc(vaese(0, A)), B)` per word |
| `aegis*_soft.c` | scalar | table AES (`private/softaes.h`): the fallback without hardware AES |

The AEAD glue: `aead_chacha20poly1305.c` (original layout without padding, and the RFC 8439
IETF layout), `aead_xchacha20poly1305.c` (HChaCha20 of the first 16 nonce bytes, then the IETF
AEAD with 4 zero bytes + the last 8). The SIMD ChaCha20 kernels treat words 12 and 13 as one
64-bit counter; the IETF wrapper checks `ic + blocks <= 2^32` so the carry never reaches the
nonce word.

### intel-ipsec-mb (`lib/`)

Dispatch: `init_mb_mgr_auto` (`x86_64/mb_mgr_auto.c:31-52`) tries AVX10, AVX512, AVX2, SSE; the
type within AVX2 needs VAES, VPCLMULQDQ, GFNI and SHA-NI for type 2. **This machine gets
`IMB_ARCH_AVX2`, type 1** (checked: `init_mb_mgr_auto` returns 2), whose kernels are:

| Algorithm | Kernel (file) | Technique |
|---|---|---|
| AES-GCM 128/192/256 | `aes_gcm_{enc,dec}_*_avx_gen4` (`avx2_t1/aes*_gcm_by8_avx2.asm` → `include/gcm_common_avx2_avx512.inc`) | xmm, 8 blocks; GHASH of the previous 8 ciphertext blocks stitched into AES of the next 8; H¹…H⁸ and HashKeyKᵢ = Hⁱ·POLY; schoolbook multiply-and-reduce (4 `pclmulqdq`), one reduction per 8 blocks with 1 `pclmulqdq` + `vpshufd`; big-endian `vpaddd` counter with a little-endian fallback on byte overflow |
| AES-CTR 128/192/256 | `aes_cntr_*_avx` (`avx2_t1/aes*_cntr_by8_avx.asm`) | 8 blocks, rounds interleaved across them; little-endian counter + `vpaddd`, `vpshufb` byte swap |
| ChaCha20 | `chacha20_enc_dec_ks_avx2` (`avx2_t1/chacha20_avx2.asm`) | 8 blocks dword-sliced in 16 ymm, 10 double rounds; tails of 2-4 blocks with 2 states per ymm; `vpshufb` for 16 and 8, shift and or for 12 and 7; transpose with `vshufps` + `vperm2i128` |
| Poly1305, alone and in the AEAD | `poly1305_mac_scalar`, `poly1305_aead_update/complete_scalar` (`x86_64/poly1305.asm`) | scalar radix 2^64 (64+64+2 limbs), one block per step, `mul`/`imul`/`adc` (no `mulx`/`adcx`/`adox`); reduction by 5 with C1 = R1 + (R1 >> 2) |
| ChaCha20-Poly1305 | `x86_64/chacha20_poly1305.c` (`aead_chacha20_poly1305_avx2`) | the two passes above; the IFMA Poly1305 only with AVX-IFMA |
| AES key expansion | `aes_keyexp_{128,192,256}` (`x86_64/aes_keyexp_*.asm`) | `aeskeygenassist` with rcon, `pshufd`/`shufps` mixing; decryption keys by `aesimc` |

Beyond this hardware (item 45, correctness under Intel SDE only):
- `sse_t1`: GCM with Karatsuba (3 `pclmulqdq` per block, `HashKey_i_k`), CTR and ChaCha20 4 blocks;
- `avx2_t2`: VAES/VPCLMULQDQ GCM 16 blocks, CTR 16 blocks;
- `avx2_t3`: Poly1305 AVX-IFMA radix 2^44, 4 lanes;
- `avx512_t1`: ChaCha20 16 blocks with `vprold`, Poly1305 radix 2^26 8 lanes;
- `avx512_t2`/`avx10_t1`: GCM 32-block big loop, Poly1305 IFMA radix 2^44 8 lanes.

The SSE type runs here too if forced (`init_mb_mgr_sse`): it is the reference for NVOL's
SSE paths.

Not in v3.0.1: AES-XTS, AArch64, the QUIC API (removed in v3.0), the AVX type (merged into
`avx2_t1` in v2.0).

### BLAKE3 (`c/`, `src/`)

Dispatch (`c/blake3_dispatch.c`): compress tries AVX-512VL, SSE4.1, SSE2, portable (there is no
AVX2 compress); `hash_many` tries AVX-512, AVX2, SSE4.1, SSE2, NEON, portable. **This machine
gets `compress_*_sse41` and `hash_many_avx2`**, SIMD degree 8; `xof_many` is a loop of
`compress_xof` except with AVX-512 on non-Windows systems. CMake's default on x86-64 is the
hand-written asm, which the README prefers; the Rust crate picks the same, through FFI.

| File | ISA | Technique |
|---|---|---|
| `c/blake3_portable.c` | scalar | the reference fallback |
| `c/blake3_sse2.c`, `blake3_sse2_x86-64_*.S/.asm` | SSE2 | compress row-wise (row0 = cv[0..4], row1 = cv[4..8], row2 = IV, row3 = counter, length, flags), diagonalised with `pshufd` 0x93/0x4E/0x39; rotation by 16 with `pshuflw`+`pshufhw`, the others by shift; blend emulated; `hash_many` 4 chunks, 4×4 transpose by unpack 32/64 |
| `c/blake3_sse41.c`, `blake3_sse41_x86-64_*.S/.asm` | SSE4.1 | the same with `pblendw`, `pshufb` for 16 and 8; message loaded with `shufps` 0x88/0xDD |
| `c/blake3_avx2.c`, `blake3_avx2_x86-64_*.S/.asm` | AVX2 | `hash_many` only: 8 chunks, 8×8 transpose by unpack 32, unpack 64, `vperm2i128` 0x20/0x31; the asm loads with `vinsertf128` and tails at 4, 2 and 1 chunks |
| `c/blake3_avx512.c`, `blake3_avx512_x86-64_*.S/.asm` | AVX-512F+VL | 16 chunks, `vprord` for every rotation, `vshufi32x4` transposes, `xof_many` (unix asm only) — beyond this hardware |
| `c/blake3_neon.c` | NEON | `hash_many` 4 chunks (`vtrnq_u32` transpose), rotation 16 by `vrev32q_u16`, the others by `vsri`; compress is the portable one |
| `src/rust_*.rs`, `src/wasm32_simd.rs` | SSE2/SSE4.1/AVX2, WASM SIMD | the Rust intrinsics ports; the x86 ones rotate by shift for all four amounts on purpose (`rust_sse41.rs:44-50`, LLVM bug 44379) |

The glue (`c/blake3.c`): a chunk state buffering one 64 B block (CHUNK_START on the first,
CHUNK_END on the last); `compress_subtree_wide` takes `simd_degree` chunks at a time through
`hash_many` and reduces parents the same way; a CV stack merged lazily to popcount(chunks), so
the root is never merged early; ROOT only in the output; keyed hashing, `derive_key` (two
passes: context, then material) and XOF by `finalize_seek`. `test_vectors/test_vectors.json`:
35 cases (lengths 0 to 102400 over the pattern `i % 251`) with 131-byte hash, keyed hash and
derive-key outputs.

## API behaviour that phase C has to match or decide

| Point | libsodium | intel-ipsec-mb | NVOL (C1) |
|---|---|---|---|
| Tag comparison | `crypto_verify_16/32`, constant time (SSE2 on volatile values, or an OR-accumulate) | returns the computed tag; the caller compares it | constant time, checked by the three layers of C1 |
| Bad tag on decryption | ChaCha20-Poly1305: verified before decrypting, output zeroed; AES-GCM: decrypted in one pass, then output filled with 0xd0; AEGIS: output zeroed | the caller compares the tag | no plaintext released: verify first where the algorithm allows (ChaCha20-Poly1305), otherwise wipe the output (GCM, AEGIS) |
| No hardware AES | GCM unavailable (`is_available() == 0`); AEGIS falls back to table AES | needs AES-NI for every type | unavailable, as libsodium's GCM; a constant-time bitsliced fallback is a later item (table AES is not constant time) |
| Nonces | caller's | caller's | caller's; NVOL generates none |

## What the references need from each architecture

| Operation | Where the references use it | NVOL (`main`, 2026-12-20) | Item |
|---|---|---|---|
| vector `xor` | every algorithm | `vxor` | done |
| vector `and`, `or`, `andnot` | GHASH, AEGIS, BLAKE3 blends | `vand`, `vor`, `vandnot` | done |
| 32-bit lane add | ChaCha20, BLAKE3, CTR counters | `vadd32` | done (C2) |
| 64-bit lane add | ChaCha20 counter, Poly1305, GCM counter | `vadd64` | — |
| rotate u32 lanes by 16 and 8 | ChaCha20, BLAKE3 | `vrotl32_16`, `vrotl32_8` (a shuffle; `pshufb` with the mask in memory, T19) | done (C2, C3) |
| rotate u32 lanes by 12 and 7 | ChaCha20, BLAKE3 | `vrotl32_N` for every N, `vshl32_N`, `vshr32_N` | done (C2) |
| u64 lane shifts by an immediate | Poly1305 radix 2^26, GCM reduction | `vshl64_N`, `vshr64_N`, `vrotr64_N` | done (C2) |
| byte shifts (`pslldq`/`psrldq`, `ext`) | Poly1305, GHASH | `vbsl_N`, `vbsr_N` (1-15 bytes); `shin1-3` | done (C2) |
| `pshufd` with an immediate | ChaCha20 and BLAKE3 diagonals (0x93, 0x4E, 0x39), GHASH half swap (0x4E), broadcasts | `vshuf32_II` (every immediate) | done (C2) |
| `shufps` 0x88/0xDD, `pblendw`/`vpblendd` | BLAKE3 message load and blends | none | C9 |
| unpack lo/hi 32 and 64 | ChaCha20, Poly1305, BLAKE3 transposes | `unpack{lo,hi}{8,32,64}` | done (C2) |
| `vperm2i128` 0x20/0x31 | ChaCha20 and BLAKE3 output transposes | `vperm128_II` (64 immediates; 0x10 and 0x32 are the operand itself, T17) | done (C2) |
| splat of a u32, u32 constants | every kernel | `vsplat32`, `vconst32x4`, `vconst32x8` | done (C2) |
| `pmuludq` (32×32→64) | Poly1305 radix 2^26 | `vmuludq` | done (C2) |
| byte reverse of 128 bits | GCM counter and GHASH input | `vshuffle` with a constant: expressible, not named | C6 |
| `aesenc`, `aesenclast` (`aese`+`aesmc`) | AES-CTR, GCM, AEGIS | none | C5 |
| `aesdec`, `aesdeclast`, `aesimc` | AES decryption (XTS decrypt; ipsec-mb's key expansion) | none | C5 (C7 needs them) |
| `aeskeygenassist` | AES key expansion | none | C5 |
| `pclmulqdq` imm 0x00/0x01/0x10/0x11 (`pmull`/`pmull2`) | GHASH | `prefix_xor64` uses it (a fixed operand); no general `clmul` | C6 `clmul` |
| scalar 64×64→128 | Poly1305 radix 2^64 (ipsec-mb), key setup and final reduction (libsodium) | `mulhi64` with the low half from the plain multiply | done (C2) |
| scalar add with carry | Poly1305 | no primitive: the carry is computed from bits (`poly1305.py`'s `_carry`) | not needed so far |
| scalar rotate, bswap | HChaCha20, tails, GCM lengths | `rotl32_N`, `rotr32_N`, `rotl64_N`, `rotr64_N`, `bswap32`, `bswap64` | done (C2) |
| CPU checks for AES-NI and PCLMULQDQ | GCM, AEGIS, CTR | `cpu_avx2_pclmul` (no AES check) | C5 `cpu_aes`, `cpu_aes_pclmul` |
| constant time | every comparison, every key-dependent path | `ct=True` functions, three check layers, `barrier64` | done (C1) |

## Consequences for the phase

1. **Phase C starts on the unmerged phase 6 base.** `vxor` and `vandnot` (item 33) are on
   `feat/ir-mask64`, and `feat/clmul` (which contains it) has the `pclmulqdq` lowering and its
   CPU check. Every cipher here needs `vxor`. Either those two branches are merged into `main`
   before C1, or the phase C branches start from `feat/clmul` and wait on its merge.
2. **AES-XTS has no reference among the three.** C7 needs a bar: OpenSSL's AES-NI XTS
   (Apache-2.0) and Intel's isa-l_crypto (BSD-3) are the candidates, neither cloned or read
   yet. Until one is chosen, C7's bar is AES-CTR's speed on the
   same key size (XTS does the same AES work plus a tweak doubling per block).
3. **Poly1305: no reference has an AVX2 path that runs here.** libsodium's SSE2 radix 2^26
   (two lanes, 4 blocks per iteration) is the fastest above 1 KiB; ipsec-mb's scalar radix 2^64
   wins at 64 B. C4 builds both (scalar radix 2^64 for short inputs, a vector radix 2^26 for
   long ones) and measures where an AVX2 4-lane version, which neither has, crosses them.
4. **ChaCha20-Poly1305 should be one stitched loop** (point above, "How to read it").
5. **HChaCha20 is scalar in libsodium.** NVOL's is scalar too unless a measurement says
   otherwise: it runs once per message.
6. **AES-GCM's bar is ipsec-mb's 8-block stitched loop**, faster than libsodium's 7-block one
   by 24-52% (52% at 64 B, 24-31% from 1 KiB up). C6 follows ipsec-mb's design (8 blocks, Hⁱ·POLY keys, one reduction per 8).
7. **BLAKE3 at one chunk runs SSE4.1's compress.** Its bar below 8 KiB is that, and above it
   the AVX2 8-way `hash_many`. A multi-threaded BLAKE3 (Rust's rayon, C's TBB) is out of scope.
8. **NEON has no speed bar** (QEMU only), and for ChaCha20 and Poly1305 no reference at all:
   its oracles are the specifications and the x86 paths.

## Problems found in the documents

Recorded here first; nothing is reported upstream until NVOL and grepper are finished.

| # | Document | Problem | Status |
|---|---|---|---|
| D1 | draft-irtf-cfrg-aegis-aead-18, 4.2 (AEGIS-256 decryption) | `ct_blocks = Split(ZeroPad(ct, 128), 128)`: taken literally, a partial last block goes through Dec padded with zeros and then again through DecPartial, and the message comes out longer than the ciphertext. 3.2 (AEGIS-128L) has `Split(ct, 256)`, and the draft's own AEGIS-256 vectors (A.3.5, a 14-byte message) need that form. The oracle follows 3.2 for both. | already fixed upstream: the editor's copy (cfrg/draft-irtf-cfrg-aegis-aead, `draft-irtf-cfrg-aegis-aead.md`) has `Split(ct, 128)`; nothing to report |
