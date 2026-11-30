# Odin's ChaCha20 against NVOL (PENDING C3, 2026-11-30)

The audit the maintainer asked for in phase C: Odin's `core:crypto` ChaCha20, whose AVX2 code
crashes or computes garbage when its round function is not inlined (odin-lang/Odin#7780,
already reported upstream by someone else), checked against an independent implementation,
NVOL's, and RFC 8439.

## How

`harness/odin-e2e/chacha20/` (`run.sh ODIN...`): a program that compares Odin's three
implementations (`.Portable`, `.Simd128`, `.Simd256`) with NVOL's generated Odin
(`nvol_chacha20_ietf_xor`, `nvol_xchacha20_xor`), ChaCha20 and XChaCha20, 16 lengths from 0
to 4099 bytes, block counters 0-4, each case at 6 stack depths (0 to 40 frames of 512 bytes
each, so the stack below holds different garbage), plus RFC 8439 A.1 #1. 192 cases per
implementation. It is built with each Odin and each optimization level (`-debug`, `-o:none`,
`-o:minimal`, `-o:speed`); a crashing build is run again with one implementation at a time.

## Result (Windows, i5-7400, AVX2)

| Odin | `-debug` | `-o:none` | `-o:minimal` | `-o:speed` |
|---|---|---|---|---|
| dev-2026-10 (`84bc3fc`) | Simd256 crashes (exit 139) | Simd256 crashes | all 192 equal | all 192 equal |
| dev-2026-11 (`9a69916`) | all 192 equal | all 192 equal | all 192 equal | all 192 equal |

- On dev-2026-10, Portable and Simd128 agree with NVOL and the RFC at every level; Simd256
  alone crashes at `-debug` and `-o:none`, as the issue says.
- dev-2026-11 differs from dev-2026-10 in `core:crypto/_chacha20` only by
  `enable_target_feature = "sse2,ssse3,avx,avx2"` on the SIMD procedures (upstream commit
  `5588efc8d`); with it, every implementation agrees with NVOL at every level.
- NVOL's generated Odin, the reference here, ran in every build of both Odins (it is what each
  case is compared with) and passed RFC 8439 A.1 #1 in each; its AVX2 core is the one the
  dispatch picks on this CPU.

## For the maintainer's projects

On Odin dev-2026-11 (`9a69916`) or later, the `.Simd128` workaround (jess, `CHACHA20_IMPL`)
can go back to the default (`.Simd256`): this audit finds it correct at every optimization
level. Or NVOL's Odin (`generated/odin/nvol.odin`: `nvol_chacha20_ietf_xor`,
`nvol_xchacha20_xor`) can replace it; its speed is in the C3 entry of `docs/PENDING.md`.
Nothing goes upstream: the bug is reported and fixed there.
