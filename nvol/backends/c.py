"""C99 / C++17 backend (x86_64: SSE2 + AVX2 with runtime dispatch).

Output: `nvol.h` + `nvol.c` (C), or a header-only `nvol.hpp` (C++).
Compilers: GCC, Clang, MSVC. AVX2 functions get `target("avx2")` on GCC/Clang
so the library builds with plain `-O2` and dispatches at runtime.
"""
from __future__ import annotations

import re

from .. import ir
from . import finder, iters, packed
from ..isa import lowering
from .base import Printer

COMMON_PRELUDE = r"""
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#if defined(_MSC_VER) && !defined(__clang__)
#  include <intrin.h>
#  define NVOL_NOINLINE __declspec(noinline)
#  define NVOL_INLINE static __forceinline
#  define NVOL_FORCE_INLINE __forceinline   /* for callers: the attribute alone */
#  define NVOL_UNUSED
#  define NVOL_LIKELY(x) (x)
#  define NVOL_UNLIKELY(x) (x)
#  define NVOL_MEMCPY memcpy
static __forceinline uint32_t nvol_ctz32(uint32_t x) { unsigned long i; _BitScanForward(&i, x); return (uint32_t)i; }
static __forceinline uint32_t nvol_clz32(uint32_t x) { unsigned long i; _BitScanReverse(&i, x); return 31u - (uint32_t)i; }
static __forceinline uint32_t nvol_ctz64(uint64_t x) { unsigned long i; _BitScanForward64(&i, x); return (uint32_t)i; }
static __forceinline uint32_t nvol_tzcnt64(uint64_t x) { unsigned long i; return _BitScanForward64(&i, x) ? (uint32_t)i : 64u; }
static __forceinline uint32_t nvol_ctz64_lax(uint64_t x) { return nvol_tzcnt64(x); }   /* MSVC: not measured */
static __forceinline uint32_t nvol_lzcnt64(uint64_t x) { unsigned long i; return _BitScanReverse64(&i, x) ? 63u - (uint32_t)i : 64u; }
static __forceinline uint64_t nvol_rbit64(uint64_t x) {
#  if defined(_M_ARM64)
    return __rbitll(x);
#  else
    x = ((x >> 1) & 0x5555555555555555ull) | ((x & 0x5555555555555555ull) << 1);
    x = ((x >> 2) & 0x3333333333333333ull) | ((x & 0x3333333333333333ull) << 2);
    x = ((x >> 4) & 0x0F0F0F0F0F0F0F0Full) | ((x & 0x0F0F0F0F0F0F0F0Full) << 4);
    return _byteswap_uint64(x);
#  endif
}
#  define nvol_blsr64_bmi1(x) ((uint64_t)_blsr_u64(x))
static __forceinline uint32_t nvol_clz64(uint64_t x) { unsigned long i; _BitScanReverse64(&i, x); return 63u - (uint32_t)i; }
static __forceinline uint32_t nvol_popcnt32(uint32_t x) {
    x = x - ((x >> 1) & 0x55555555u); x = (x & 0x33333333u) + ((x >> 2) & 0x33333333u);
    return (((x + (x >> 4)) & 0x0F0F0F0Fu) * 0x01010101u) >> 24;
}
static __forceinline uint32_t nvol_popcnt64(uint64_t x) { return nvol_popcnt32((uint32_t)x) + nvol_popcnt32((uint32_t)(x >> 32)); }
#  define nvol_bswap32(x) ((uint32_t)_byteswap_ulong(x))
#  define nvol_bswap64(x) ((uint64_t)_byteswap_uint64(x))
#  define nvol_mulhi64(a, b) ((uint64_t)__umulh((a), (b)))
/* barrier64 (nvol/lanes.py): a volatile round trip, which MSVC may not fold */
static __forceinline uint64_t nvol_barrier64(uint64_t x) { volatile uint64_t v = x; return v; }
#else
#  define NVOL_NOINLINE __attribute__((noinline))
#  define NVOL_INLINE static inline __attribute__((always_inline))
#  define NVOL_FORCE_INLINE __attribute__((always_inline))   /* for callers: the attribute alone */
/* the memory helpers below: with the kernels in assembly (asm_kernels) nothing may call
   them, and clang warns about an unused static inline function of a .c */
#  define NVOL_UNUSED __attribute__((unused))
#  define NVOL_LIKELY(x) __builtin_expect(!!(x), 1)
#  define NVOL_UNLIKELY(x) __builtin_expect(!!(x), 0)
/* the builtin, not memcpy: fortify headers (musl, glibc _FORTIFY_SOURCE) wrap memcpy in an
   inline function with overlap checks that stay in the hot loop of every load64/store64 */
#  define NVOL_MEMCPY __builtin_memcpy
#  define nvol_ctz32(x) ((uint32_t)__builtin_ctz(x))
#  define nvol_clz32(x) ((uint32_t)__builtin_clz(x))
#  define nvol_ctz64(x) ((uint32_t)__builtin_ctzll(x))
/* an asm input in a register or in memory; Clang takes "rm" as memory always, a store and a
   reload around each one (the json indexer has 48 of them: docs/TOOLCHAINS.md T24) */
#  if defined(__clang__)
#    define NVOL_ASM_RM "r"
#  else
#    define NVOL_ASM_RM "rm"
#  endif
/* 64 at 0, no UB. Where the target has BMI1 the kernels call _tzcnt_u64 (FEATURE_LOWER);
   without it, x86 gets bsf and cmovz, as NVOL's assembly: GCC 16 makes `x ? ctz : 64` a
   branch per call (15 jumps in the 8 slots of the json indexer), and the bare builtin is UB at 0 */
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint32_t nvol_tzcnt64(uint64_t x) {
#  if defined(__x86_64__) && !defined(__BMI__)
    uint64_t r;
    __asm__("bsf %1, %0\n\tcmovz %2, %0" : "=&r"(r) : NVOL_ASM_RM (x), "r"((uint64_t)64) : "cc");
    return (uint32_t)r;
#  else
    return x ? (uint32_t)__builtin_ctzll(x) : 64u;
#  endif
}
/* any value in 0..64 at 0 (ctz64_lax): rep bsf, the instruction GCC emits for simdjson's
   trailing_zeroes without BMI1 (tzcnt where the CPU has BMI1, bsf before), without the cmovz of
   nvol_tzcnt64; in asm because the builtin is UB at 0 */
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint32_t nvol_ctz64_lax(uint64_t x) {
#  if defined(__x86_64__)
    uint64_t r;
    __asm__("rep bsf %1, %0" : "=r"(r) : NVOL_ASM_RM (x) : "cc");
    return (uint32_t)r;
#  else
    return nvol_tzcnt64(x);
#  endif
}
#  define nvol_clz64(x) ((uint32_t)__builtin_clzll(x))
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint32_t nvol_lzcnt64(uint64_t x) { return x ? (uint32_t)__builtin_clzll(x) : 64u; }
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint64_t nvol_rbit64(uint64_t x) {
#  if defined(__aarch64__)
    __asm__("rbit %0, %1" : "=r"(x) : "r"(x));
    return x;
#  else
    x = ((x >> 1) & 0x5555555555555555ull) | ((x & 0x5555555555555555ull) << 1);
    x = ((x >> 2) & 0x3333333333333333ull) | ((x & 0x3333333333333333ull) << 2);
    x = ((x >> 4) & 0x0F0F0F0F0F0F0F0Full) | ((x & 0x0F0F0F0F0F0F0F0Full) << 4);
    return (uint64_t)__builtin_bswap64(x);
#  endif
}
#  define nvol_bswap32(x) ((uint32_t)__builtin_bswap32(x))
#  define nvol_bswap64(x) ((uint64_t)__builtin_bswap64(x))
#  define nvol_mulhi64(a, b) ((uint64_t)(((unsigned __int128)(a) * (b)) >> 64))
/* barrier64 (nvol/lanes.py): an empty asm that may have changed x */
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint64_t nvol_barrier64(uint64_t x) { __asm__("" : "+r"(x)); return x; }
/* blsr64 in a BMI1 function: by name in Clang, which turns the _blsr_u64 of a value that already
   went through one into x & (x - 2), lea + and (docs/TOOLCHAINS.md T23) */
#  if defined(__clang__) && defined(__x86_64__)
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint64_t nvol_blsr64_bmi1(uint64_t x) {
    uint64_t r;
    __asm__("blsrq %1, %0" : "=r"(r) : "r"(x) : "cc");
    return r;
}
#  else
#    define nvol_blsr64_bmi1(x) ((uint64_t)_blsr_u64(x))
#  endif
/* the bit count as the SWAR idiom, not __builtin_popcount: GCC and Clang turn it into POPCNT in
   a function whose target has it (AVX2, SSE4.2, and what is inlined there) and keep it inline
   elsewhere, where GCC's builtin is a call to libgcc's __popcountdi2 (parity, PENDING item 20) */
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint32_t nvol_popcnt32(uint32_t x) {
    x = x - ((x >> 1) & 0x55555555u); x = (x & 0x33333333u) + ((x >> 2) & 0x33333333u);
    return (((x + (x >> 4)) & 0x0F0F0F0Fu) * 0x01010101u) >> 24;
}
static inline NVOL_FORCE_INLINE NVOL_UNUSED uint32_t nvol_popcnt64(uint64_t x) {
    x = x - ((x >> 1) & 0x5555555555555555ull);
    x = (x & 0x3333333333333333ull) + ((x >> 2) & 0x3333333333333333ull);
    return (uint32_t)((((x + (x >> 4)) & 0x0F0F0F0F0F0F0F0Full) * 0x0101010101010101ull) >> 56);
}
#endif
static inline NVOL_UNUSED uint32_t nvol_load16u(const uint8_t *p) { uint16_t v; NVOL_MEMCPY(&v, p, 2); return v; }
static inline NVOL_UNUSED uint32_t nvol_load32u(const uint8_t *p) { uint32_t v; NVOL_MEMCPY(&v, p, 4); return v; }
static inline NVOL_UNUSED uint64_t nvol_load64(const uint8_t *p) { uint64_t v; NVOL_MEMCPY(&v, p, 8); return v; }
static inline NVOL_UNUSED void nvol_store64(uint8_t *p, uint64_t v) { NVOL_MEMCPY(p, &v, 8); }
static inline NVOL_UNUSED void nvol_store32(uint8_t *p, uint32_t v) { NVOL_MEMCPY(p, &v, 4); }
static inline NVOL_UNUSED void nvol_store8(uint8_t *p, uint8_t v) { *p = v; }
#ifndef NVOL_VISITOR_DEFINED
#define NVOL_VISITOR_DEFINED
/* visitor kernels (_visit): fn(ctx, chunk, mask) for every chunk with candidates; non-zero stops */
typedef struct nvol_visitor { int (*fn)(void *ctx, const uint8_t *chunk, uint64_t mask); void *ctx; } nvol_visitor;
#endif
""".strip("\n")

X86_PRELUDE = r"""
#include <immintrin.h>
#if defined(_MSC_VER) && !defined(__clang__)
#  define NVOL_TARGET_AVX2
#  define NVOL_TARGET_AVX2_BMI1
#  define NVOL_TARGET_SSSE3
#  define NVOL_TARGET_SSE4_2
#  define NVOL_TARGET_AES
#  define NVOL_TARGET_SSE4_2_PCLMUL
static int nvol_cpu_avx2_detect(void) {
    int r[4]; __cpuid(r, 1);
    if (!((r[2] >> 27) & 1) || !((r[2] >> 28) & 1)) return 0;   /* OSXSAVE, AVX */
    if ((_xgetbv(0) & 6) != 6) return 0;                          /* XMM|YMM state */
    __cpuidex(r, 7, 0); return (r[1] >> 5) & 1;                   /* AVX2 */
}
static int nvol_cpu_ssse3_detect(void) { int r[4]; __cpuid(r, 1); return (r[2] >> 9) & 1; }
static int nvol_cpu_sse42_detect(void) { int r[4]; __cpuid(r, 1); return (r[2] >> 20) & 1; }
static int nvol_cpu_aes_detect(void) { int r[4]; __cpuid(r, 1); return (r[2] & 0x02000202) == 0x02000202; }   /* AES-NI, PCLMULQDQ, SSSE3 */
static int nvol_cpu_sse42_pclmul_detect(void) { int r[4]; __cpuid(r, 1); return (r[2] >> 20) & (r[2] >> 1) & 1; }
static int nvol_cpu_avx2_pclmul_bmi1_detect(void) {
    int r[4]; __cpuid(r, 1);
    if (!((r[2] >> 1) & 1) || !nvol_cpu_avx2_detect()) return 0;  /* PCLMULQDQ */
    __cpuidex(r, 7, 0); return (r[1] >> 3) & 1;                   /* BMI1 */
}
#else
/* every CPU with AVX2 or SSE4.2 has POPCNT (the dispatch does not check it, nor does the asm):
   without the feature, the bit count in those kernels stays a software count. Every AVX2 CPU
   also has PCLMULQDQ; the kernels that use it dispatch on nvol_cpu_avx2_pclmul_bmi1, which checks
   both (a hypervisor can hide one) */
#  define NVOL_TARGET_AVX2 __attribute__((target("avx2,popcnt,pclmul")))
#  define NVOL_TARGET_AVX2_BMI1 __attribute__((target("avx2,popcnt,pclmul,bmi")))
#  define NVOL_TARGET_SSSE3 __attribute__((target("ssse3")))
#  define NVOL_TARGET_SSE4_2 __attribute__((target("sse4.2,popcnt")))
#  define NVOL_TARGET_AES __attribute__((target("aes,pclmul,ssse3")))
#  define NVOL_TARGET_SSE4_2_PCLMUL __attribute__((target("sse4.2,popcnt,pclmul")))
static int nvol_cpu_avx2_detect(void) { __builtin_cpu_init(); return __builtin_cpu_supports("avx2"); }
static int nvol_cpu_ssse3_detect(void) { __builtin_cpu_init(); return __builtin_cpu_supports("ssse3"); }
static int nvol_cpu_sse42_detect(void) { __builtin_cpu_init(); return __builtin_cpu_supports("sse4.2"); }
static int nvol_cpu_aes_detect(void) {   /* 0 or 1: nvol_aes_available returns it */
    __builtin_cpu_init();
    return __builtin_cpu_supports("aes") && __builtin_cpu_supports("pclmul") && __builtin_cpu_supports("ssse3");
}
static int nvol_cpu_sse42_pclmul_detect(void) {
    __builtin_cpu_init();
    return __builtin_cpu_supports("sse4.2") && __builtin_cpu_supports("pclmul");
}
static int nvol_cpu_avx2_pclmul_bmi1_detect(void) {
    __builtin_cpu_init();
    return __builtin_cpu_supports("avx2") && __builtin_cpu_supports("pclmul") && __builtin_cpu_supports("bmi");
}
#endif
/* vrotl32_16 and vrotl32_8 on SSSE3 and AVX2 (nvol/lanes.py), under Clang: an asm pshufb with
   the mask in memory. Without -march, Clang's generic x86-64 tuning rewrites the pshufb of the
   16 mask into pshuflw + pshufhw, two uops on the one shuffle port where ChaCha's rounds are
   bound; and a mask in memory holds no register, which leaves the AVX2 rounds loop 4 spills
   instead of 8 (docs/PENDING.md C3). GCC (whose spills this does not change) and MSVC keep the
   intrinsic's */
#if defined(__clang__)
NVOL_ROTL32_ASM
#else
NVOL_ROTL32_INTRIN
#endif
static int nvol_cpu_ssse3_cache = -1;
static inline int nvol_cpu_ssse3(void) {
    int v = nvol_cpu_ssse3_cache;
    if (v < 0) { v = nvol_cpu_ssse3_detect(); nvol_cpu_ssse3_cache = v; }
    return v;
}
static int nvol_cpu_sse42_cache = -1;
static inline int nvol_cpu_sse42(void) {
    int v = nvol_cpu_sse42_cache;
    if (v < 0) { v = nvol_cpu_sse42_detect(); nvol_cpu_sse42_cache = v; }
    return v;
}
static int nvol_cpu_sse42_pclmul_cache = -1;
static inline NVOL_UNUSED int nvol_cpu_sse42_pclmul(void) {
    int v = nvol_cpu_sse42_pclmul_cache;
    if (v < 0) { v = nvol_cpu_sse42_pclmul_detect(); nvol_cpu_sse42_pclmul_cache = v; }
    return v;
}
static int nvol_cpu_avx2_cache = -1;
static inline int nvol_cpu_avx2(void) {
    int v = nvol_cpu_avx2_cache;
    if (v < 0) { v = nvol_cpu_avx2_detect(); nvol_cpu_avx2_cache = v; }
    return v;
}
static int nvol_cpu_aes_cache = -1;
static inline NVOL_UNUSED int nvol_cpu_aes(void) {
    int v = nvol_cpu_aes_cache;
    if (v < 0) { v = nvol_cpu_aes_detect(); nvol_cpu_aes_cache = v; }
    return v;
}
static int nvol_cpu_avx2_pclmul_bmi1_cache = -1;
static inline NVOL_UNUSED int nvol_cpu_avx2_pclmul_bmi1(void) {
    int v = nvol_cpu_avx2_pclmul_bmi1_cache;
    if (v < 0) { v = nvol_cpu_avx2_pclmul_bmi1_detect(); nvol_cpu_avx2_pclmul_bmi1_cache = v; }
    return v;
}
""".strip("\n")

from ..lanes import rotl32_bytes as _rotl32_bytes  # noqa: E402
_ROTL32_ASM = r"""static const uint8_t nvol_rotl32_{n}_mask[32] __attribute__((aligned(32), unused)) = {{{b32}}};
#  define NVOL_ROTL32_{n}_AVX2(x) __extension__ ({{ __m256i nvol_r_; \
       __asm__("vpshufb %1, %2, %0" : "=x"(nvol_r_) : "m"(*(const __m256i *)nvol_rotl32_{n}_mask), "x"(x)); nvol_r_; }})
#  define NVOL_ROTL32_{n}_SSSE3(x) __extension__ ({{ __m128i nvol_r_ = (x); \
       __asm__("pshufb %1, %0" : "+x"(nvol_r_) : "m"(*(const __m128i *)nvol_rotl32_{n}_mask)); nvol_r_; }})"""
_ROTL32_INTRIN = r"""#  define NVOL_ROTL32_{n}_AVX2(x) _mm256_shuffle_epi8((x), _mm256_setr_epi8({b32}))
#  define NVOL_ROTL32_{n}_SSSE3(x) _mm_shuffle_epi8((x), _mm_setr_epi8({b16}))"""


def _rotl32_defs(t):
    return "\n".join(t.format(n=n, b16=", ".join(map(str, _rotl32_bytes(n))),
                              b32=", ".join(map(str, _rotl32_bytes(n) * 2))) for n in (16, 8))


X86_PRELUDE = X86_PRELUDE.replace("NVOL_ROTL32_ASM", _rotl32_defs(_ROTL32_ASM)) \
    .replace("NVOL_ROTL32_INTRIN", _rotl32_defs(_ROTL32_INTRIN))
from ..ints16 import C_SSE2 as _MULHRS_SSE2  # noqa: E402
X86_PRELUDE += _MULHRS_SSE2.rstrip(chr(10))

ARM_PRELUDE = r"""
#include <arm_neon.h>
/* ARMv8 AES and PMULL (the neon_aes functions, nvol/aesni.py): the kernel's HWCAP_AES and
   HWCAP_PMULL on Linux; every Apple arm64 CPU has both; any other system reports them
   missing (the AES functions run the constant-time fallback) */
#if defined(__clang__)
#  define NVOL_TARGET_NEON_AES __attribute__((target("aes")))
#elif defined(__GNUC__)
#  define NVOL_TARGET_NEON_AES __attribute__((target("+aes")))
#else
#  define NVOL_TARGET_NEON_AES
#endif
#if defined(__linux__)
#  include <sys/auxv.h>
static int nvol_cpu_aes_detect(void) {
    unsigned long h = getauxval(AT_HWCAP);
    return (h & (1ul << 3)) != 0 && (h & (1ul << 4)) != 0;      /* HWCAP_AES, HWCAP_PMULL */
}
#elif defined(__APPLE__)
static int nvol_cpu_aes_detect(void) { return 1; }
#else
static int nvol_cpu_aes_detect(void) { return 0; }
#endif
static int nvol_cpu_aes_cache = -1;
static inline NVOL_UNUSED int nvol_cpu_aes(void) {
    int v = nvol_cpu_aes_cache;
    if (v < 0) { v = nvol_cpu_aes_detect(); nvol_cpu_aes_cache = v; }
    return v;
}
""".strip("\n")

ARCH_GUARD = {"x86_64": "defined(__x86_64__) || defined(_M_X64)",
              "aarch64": "defined(__aarch64__) || defined(_M_ARM64)"}
ARCH_PRELUDE = {"x86_64": X86_PRELUDE, "aarch64": ARM_PRELUDE}

# f32 lanes (nvol/floats.py): one rounding per operation, never a fused multiply-add. GCC fuses
# across its intrinsics by default (-ffp-contract=fast; its NEON ones are plain a * b and a + b,
# and an x86 function whose target has FMA would fuse _mm_mul_ps into _mm_add_ps) and ignores
# the STDC pragma: its own option, pushed and popped so that the C++ header leaves its
# includer's settings alone. Clang contracts only inside one source expression (-ffp-contract=on),
# which an intrinsic's body never spans; MSVC fuses only under /fp:contract or /fp:fast. Only in a
# library that has f32 lanes.
FP_CONTRACT_OFF = r"""
#if defined(__GNUC__) && !defined(__clang__)
#  pragma GCC push_options
#  pragma GCC optimize ("fp-contract=off")
#endif
"""
FP_CONTRACT_POP = r"""
#if defined(__GNUC__) && !defined(__clang__)
#  pragma GCC pop_options
#endif
"""
_F32_LOWERED = ("_add_ps(", "_sub_ps(", "_mul_ps(", "vaddq_f32(", "vsubq_f32(", "vmulq_f32(",
                "_add_pd(", "_sub_pd(", "_mul_pd(", "vaddq_f64(", "vsubq_f64(", "vmulq_f64(")


def _fp_contract(out: list, start: int) -> list:
    """out with the f32 code from `start` on fenced by FP_CONTRACT_OFF/POP, if it has any."""
    if not any(k in s for s in out[start:] for k in _F32_LOWERED):
        return out
    return out[:start] + [FP_CONTRACT_OFF] + out[start:] + [FP_CONTRACT_POP]


CPP_OPEN = ['// the headers the prelude includes, first at global scope: inside the namespaces below their', "// include guards make the prelude's own #includes empty", '#include <stddef.h>', '#include <stdint.h>', '#include <string.h>', '#if defined(_MSC_VER) && !defined(__clang__)', '#  include <intrin.h>', '#endif', '#if defined(__x86_64__) || defined(_M_X64)', '#  include <immintrin.h>', '#elif defined(__aarch64__) || defined(_M_ARM64)', '#  include <arm_neon.h>', '#  if defined(__linux__)', '#    include <sys/auxv.h>', '#  endif', '#endif', '#ifndef NVOL_VISITOR_DEFINED', '#define NVOL_VISITOR_DEFINED', '/* visitor kernels (_visit): fn(ctx, chunk, mask) for every chunk with candidates; non-zero stops */', 'typedef struct nvol_visitor { int (*fn)(void *ctx, const uint8_t *chunk, uint64_t mask); void *ctx; } nvol_visitor;', '#endif', '', '// Every unit compiled with the same ISA flags shares one copy of each function (inline). A', '// unit compiled with more (-mavx2, /arch:AVX2) gets its own, in another inline namespace:', "// otherwise the linker may keep that unit's AVX-encoded copy of a baseline entry, resolver", '// or helper for every unit, and a CPU without AVX2 faults on the path made for it (audit', "// A8). Highway's HWY_NAMESPACE does the same.", '#ifndef NVOL_TU_TAG', '#  if defined(__AVX512F__)', '#    define NVOL_TU_TAG tu_avx512', '#  elif defined(__AVX2__)', '#    define NVOL_TU_TAG tu_avx2', '#  elif defined(__AVX__)', '#    define NVOL_TU_TAG tu_avx', '#  elif defined(__SSE4_2__)', '#    define NVOL_TU_TAG tu_sse42', '#  elif defined(__SSSE3__)', '#    define NVOL_TU_TAG tu_ssse3', '#  else', '#    define NVOL_TU_TAG tu_base', '#  endif', '#endif', '', 'namespace nvol {', 'inline namespace NVOL_TU_TAG {', 'namespace raw {', '']


def _cpp(prelude: str) -> str:
    """The C prelude for the C++ header. Every helper there is `static` in C; in C++ the
    kernels and wrappers are `inline` (external linkage, one definition across units), and an
    inline function that calls a `static` one has a different definition in every unit (an
    ODR violation), so the helpers, the CPU checks and their caches become `inline` too."""
    out = []
    for line in prelude.splitlines():
        if line.startswith("#  define NVOL_INLINE static "):
            line = "#  define NVOL_INLINE " + line[len("#  define NVOL_INLINE static "):]
        elif line.startswith("static "):
            rest = line[len("static "):]
            line = rest if rest.startswith(("inline ", "__forceinline ")) else "inline " + rest
        out.append(line)
    return "\n".join(out)


def _asm(prelude: str) -> str:
    """An architecture's prelude when the kernels are assembly (`asm_kernels`): the resolvers
    and the AES functions in the assembly call the cached CPU checks, so they get external
    linkage."""
    out = []
    for line in prelude.splitlines():
        if line.startswith(("static inline int nvol_cpu_", "static inline NVOL_UNUSED int nvol_cpu_")):
            decl = line.split("{")[0].replace("static inline ", "").replace("NVOL_UNUSED ", "").rstrip()
            out += [decl + ";", decl + " {"]
            continue
        out.append(line)
    return "\n".join(out)


LICENSE = ("/* Generated by NVOL (Native Vector Operations Library). Do not edit.\n"
           " * SPDX-License-Identifier: MIT OR Apache-2.0 */")


class CPrinter(Printer):
    lang = "c"

    def __init__(self, module, cpp: bool = False, asm_kernels: bool = False):
        mods = module if isinstance(module, dict) else {getattr(module, "arch", "x86_64"): module}
        self.mods = mods
        super().__init__(next(iter(mods.values())))     # primary: header + glue
        self.cpp = cpp
        # the kernels of these architectures come from the assembly backend (nvol/asm): C
        # keeps the glue, the CPU checks and the test hook, and declares what the assembly
        # defines. True means x86_64 only (NASM and MASM have no aarch64)
        self.asm = {"x86_64"} if asm_kernels is True else set(asm_kernels or ())
        self.ifuncs: list = []

    def arch_blocks(self, testing_hook: bool):
        """Emit every architecture's functions under its preprocessor guard."""
        primary = self.mod
        for i, (arch, mod) in enumerate(self.mods.items()):
            self.out.append(f"#{'if' if i == 0 else 'elif'} {ARCH_GUARD[arch]}")
            self.mod, self.ifuncs, self._fn_tables_done = mod, [], set()
            if arch in self.asm:
                self.asm_decls(mod, arch)
            else:
                self.out += self.tables() + [""]
                for f in mod.functions:
                    self.function(f)
            if testing_hook:
                self.out += ["#ifdef NVOL_TESTING",
                             "/* test hook: -1 = autodetect, 0 = force the SSE2/SSSE3 paths (no AVX2, no SSE4.2), "
                             "1 = force AVX2, 2 = force SSE4.2 without AVX2, 3 = force SSE2 alone (no SSSE3, no AES-NI); "
                             "on aarch64 3 = no AES and PMULL, anything else = autodetect */",
                             "NVOL_API void nvol_test_set_avx2(int v) {"]
                if arch == "x86_64":
                    self.out.append("    nvol_cpu_avx2_cache = v < 0 ? -1 : v == 1;")
                    self.out.append("    nvol_cpu_avx2_pclmul_bmi1_cache = v < 0 ? -1 : v == 1;")
                    self.out.append("    nvol_cpu_sse42_cache = v < 0 ? -1 : v == 1 || v == 2;")
                    self.out.append("    nvol_cpu_sse42_pclmul_cache = v < 0 ? -1 : v == 1 || v == 2;")
                    self.out.append("    nvol_cpu_ssse3_cache = v == 3 ? 0 : -1;")
                    self.out.append("    nvol_cpu_aes_cache = v == 3 ? 0 : -1;")
                    self.out += [f"    {f.name}_ptr = {f.name}_resolve;" for f in self.ifuncs]
                else:
                    self.out.append("    nvol_cpu_aes_cache = v == 3 ? 0 : -1;")
                self.out += ["}", "#endif"]
        self.out += ["#else", '#  error "NVOL: unsupported architecture (x86_64 and aarch64 are generated)"',
                     "#endif", ""]
        self.mod = primary

    def ty(self, t):
        if t is ir.VEC:
            return self.isa.vec_type["c"]
        return {ir.U8: "uint8_t", ir.U32: "uint32_t", ir.U64: "uint64_t",
                ir.USIZE: "size_t", ir.BOOL: "int", ir.PTR: "const uint8_t *",
                ir.MPTR: "uint8_t *", ir.VOID: "void", ir.VISIT: "const nvol_visitor *"}[t]

    def const(self, c):
        if c.value is None:
            return "NULL" if c.ty is ir.PTR else "SIZE_MAX"
        if c.ty is ir.USIZE:
            return f"((size_t){c.value}u)"
        if c.ty is ir.U64:
            return f"UINT64_C({c.value})"
        return f"{c.value}u" if c.ty is not ir.BOOL else str(c.value)

    def special_bin(self, op, a, b, ty):
        if op in ("max", "min"):
            return f"(({a}) {'>' if op == 'max' else '<'} ({b}) ? ({a}) : ({b}))"
        # unsigned C arithmetic is modular already (operands are >= 32 bits wide)
        return f"(({self.ty(ty)})({a} {dict(wadd='+', wsub='-', wmul='*')[op]} {b}))"

    def table_load(self, table, idx):
        return f"nvol_tbl_{table}[{idx}]"

    def call_table(self, table, idx, args):
        return f"nvol_fntbl_{table}[{idx}]({', '.join(args)})"

    def emit_fn_tables_for(self, f) -> None:
        """Define each function table right before the first function that uses
        it (its entries are earlier, already-defined functions)."""
        done = self.__dict__.setdefault("_fn_tables_done", set())
        for name in self.tables_used(f):
            if name in done:
                continue
            done.add(name)
            fns = self.mod.fn_tables[name]
            f0 = self.mod.fn(fns[0])
            saved, self.isa = self.isa, None
            params = ", ".join(self.ty(p.ty) for p in f0.params)
            ret = self.ty(f0.ret)
            self.isa = saved
            q = "inline const" if self.cpp else "static const"
            self.line(f"typedef {ret} (*nvol_fntbl_{name}_t)({params});")
            self.line(f"{q} nvol_fntbl_{name}_t nvol_fntbl_{name}[{len(fns)}] = {{")
            for fn in fns:
                self.line(f"    {fn},")
            self.line("};")
            self.line()

    def tables(self) -> list:
        out = []
        for name, data in self.mod.tables.items():
            rows = [", ".join(str(v) for v in data[i:i + 16]) for i in range(0, len(data), 16)]
            static = "inline constexpr" if self.cpp else "static const"
            out.append(f"{static} uint8_t nvol_tbl_{name}[{len(data)}] = {{")
            out += [f"    {r}," for r in rows]
            out.append("};")
        return out

    def visit(self, cb, at, mask): return f"({cb}->fn({cb}->ctx, {at}, {mask}) != 0)"
    def e(self, x) -> str:
        # a u8 shift left is cut back to its byte: C promotes the operand to int and keeps
        # the bits the IR drops ((x << 4) with x = 0xFF: IR 0xF0, C 0xFF0; audit A28)
        if type(x) is ir.Bin and x.op == "shl" and x.ty is ir.U8:
            return f"((uint8_t)({self.e(x.a)} << {self.e(x.b)}))"
        # an aligned pointer from the address bits (Printer.aligned): Clang otherwise keeps
        # two induction variables in the loop that walks it (docs/PARITY.md, P5)
        if type(x) in (ir.PtrAdd, ir.PtrSub):
            a = self.aligned(x)
            if a is not None:
                kind, p, m = a
                cast = "uint8_t *" if x.ty is ir.MPTR else "const uint8_t *"
                if kind == "up":
                    return f"(({cast})(((uintptr_t)({self.e(p)}) | (uintptr_t){m}u) + 1u))"
                return f"(({cast})((uintptr_t)({self.e(p)}) & ~(uintptr_t){m}u))"
        # two 16-byte loads joined: GCC makes the template of each primitive two broadcasts and a
        # vperm2i128, on Intel's one shuffle port; LLVM turns that into this, whose vinserti128
        # from memory needs none (the assembly backend: x86.py, _fold_halves). Both loads are
        # operands of the join itself, so nothing can come between
        if type(x) is ir.Prim and x.name == "vperm128_20" \
                and all(type(a) is ir.Prim and a.name == "load_half_bcast" for a in x.args):
            lo, hi = (f"_mm_loadu_si128((const __m128i *)({self.e(a.args[0])}))" for a in x.args)
            return f"_mm256_inserti128_si256(_mm256_castsi128_si256({lo}), {hi}, 1)"
        return super().e(x)

    def ptr_add(self, p, n): return f"({p} + {n})"
    def ptr_sub(self, p, n): return f"({p} - {n})"
    def ptr_diff(self, a, b): return f"((size_t)({a} - {b}))"
    def ptr_addr(self, p): return f"((size_t)(uintptr_t)({p}))"
    def load8(self, p): return f"(*({p}))"
    def cast(self, x, t): return f"(({self.ty(t)})({x}))"

    # -- statements ---------------------------------------------------------
    def block(self, stmts):
        for s in stmts:
            if isinstance(s, ir.Let):
                ty = self.ty(s.var.ty)
                if ty.endswith("*"):
                    decl = f"{ty}{'' if s.mut else 'const '}{s.var.name}"
                else:
                    decl = f"{'' if s.mut else 'const '}{ty} {s.var.name}"
                self.line(f"{decl} = {self.e(s.value)};")
            elif isinstance(s, ir.Assign):
                self.line(f"{s.var.name} = {self.e(s.value)};")
            elif isinstance(s, ir.While):
                self.line(f"while {self.e(s.cond) if self.e(s.cond).startswith('(') else '(' + self.e(s.cond) + ')'} {{")
                self.depth += 1; self.block(s.body); self.depth -= 1
                self.line("}")
            elif isinstance(s, ir.If):
                c = self.e(s.cond)
                if s.likely is not None:
                    self.line(f"if ({'NVOL_LIKELY' if s.likely else 'NVOL_UNLIKELY'}({c})) {{")
                else:
                    self.line(f"if {c if c.startswith('(') else '(' + c + ')'} {{")
                self.depth += 1; self.block(s.then); self.depth -= 1
                if s.els:
                    self.line("} else {")
                    self.depth += 1; self.block(s.els); self.depth -= 1
                self.line("}")
            elif isinstance(s, ir.Return):
                self.line("return;" if s.value is None else f"return {self.e(s.value)};")
            elif isinstance(s, ir.Store8) and s.volatile:
                self.line(f"*(volatile uint8_t *)({self.e(s.ptr)}) = (uint8_t)({self.e(s.value)});")
            elif isinstance(s, ir.Store8):
                self.line(f"nvol_store8({self.e(s.ptr)}, (uint8_t)({self.e(s.value)}));")
            elif isinstance(s, ir.Store64):
                self.line(f"nvol_store64({self.e(s.ptr)}, {self.e(s.value)});")
            elif isinstance(s, ir.Store32):
                self.line(f"nvol_store32({self.e(s.ptr)}, {self.e(s.value)});")
            elif isinstance(s, ir.StoreVec):
                self.line(lowering(self.isa, "c", "store_u").format(self.e(s.ptr), self.e(s.value)) + ";")
            else:
                raise TypeError(s)

    def signature(self, f: ir.Function) -> str:
        params = ", ".join(f"{self.ty(p.ty)}{'' if p.ty in (ir.PTR, ir.MPTR, ir.VISIT) else ' '}{p.name}" for p in f.params)
        return f"{self.ty(f.ret)} {f.name}({params or 'void'})"

    def asm_decls(self, mod, arch: str = "x86_64") -> None:
        """What the C side sees of an assembly library: the ifunc caches and resolvers (for the
        test hook); the public functions are already declared in nvol.h. aarch64 has no
        resolvers: each of its ifuncs has a single NEON target."""
        ext = ".s" if arch == "aarch64" else ".asm"
        self.out.append(f"/* kernels, entries and dispatch: nvol_{arch}_<abi>{ext} (NVOL assembly backend) */")
        for f in mod.functions:
            if not f.ifunc or (len(f.ifunc) == 1 and f.ifunc[0][0] is None):
                continue
            self.isa = None
            params = ", ".join(f"{self.ty(p.ty)}{'' if p.ty in (ir.PTR, ir.MPTR, ir.VISIT) else ' '}{p.name}" for p in f.params)
            self.line(f"typedef {self.ty(f.ret)} (*{f.name}_fn_t)({params});")
            self.line(f"extern {f.name}_fn_t {f.name}_ptr;")
            self.line(f"{self.ty(f.ret)} {f.name}_resolve({params});")
            self.ifuncs.append(f)
        self.line()

    def ifunc(self, f: ir.Function):
        """Resolve once, cache in a function pointer (like glibc/memchr ifuncs)."""
        self.isa = None
        if len(f.ifunc) == 1 and f.ifunc[0][0] is None:      # nothing to choose: direct call
            args = ", ".join(p.name for p in f.params)
            if f.doc:
                self.line(f"/* {f.doc} */")
            attrs = "inline " if self.cpp else "NVOL_API "
            self.line(f"{attrs}{self.signature(f)} {{ return {f.ifunc[0][1]}({args}); }}")
            self.line()
            return
        params = ", ".join(f"{self.ty(p.ty)}{'' if p.ty in (ir.PTR, ir.VISIT) else ' '}{p.name}" for p in f.params)
        args = ", ".join(p.name for p in f.params)
        fn_t, ptr, res = f"{f.name}_fn_t", f"{f.name}_ptr", f"{f.name}_resolve"
        static = "inline " if self.cpp else "static "
        self.line(f"typedef {self.ty(f.ret)} (*{fn_t})({params});")
        self.line(f"{static}{self.ty(f.ret)} {res}({params});")
        self.line(f"{static}{fn_t} {ptr} = {res};")
        self.line(f"{static}{self.ty(f.ret)} {res}({params}) {{")
        self.depth += 1
        default = [t for c, t in f.ifunc if c is None][0]
        self.line(f"{fn_t} f = {default};")
        for cond, target in reversed([(c, t) for c, t in f.ifunc if c is not None]):
            self.line(f"if ({self.e(cond)}) f = {target};")
        self.line(f"{ptr} = f;")
        self.line(f"return f({args});")
        self.depth -= 1
        self.line("}")
        if f.doc:
            self.line(f"/* {f.doc} */")
        attrs = "inline " if self.cpp else "NVOL_API "
        self.line(f"{attrs}{self.signature(f)} {{ return {ptr}({args}); }}")
        self.line()
        self.ifuncs.append(f)

    def target_macro(self, f: ir.Function) -> str:
        """NVOL_TARGET_<ISA target>[_<feature>...]: the function's target attribute."""
        return "_".join(["NVOL_TARGET_" + self.isa.target["c"].upper().replace(".", "_")]
                        + [x.upper() for x in f.features])

    def function(self, f: ir.Function):
        if f.ifunc:
            return self.ifunc(f)
        self.emit_fn_tables_for(f)
        self.isa = self.isa_of(f)
        self.features = f.features
        if f.doc:
            self.line(f"/* {f.doc} */")
        if f.noinline and not f.public:
            attrs = "NVOL_NOINLINE " + ("inline " if self.cpp else "static ")
            if self.isa and self.isa.target["c"]:
                attrs = f"{self.target_macro(f)} " + attrs
        elif "_entry_" in f.name:      # called through a pointer: keep out of line
            attrs = ("inline " if self.cpp else "static ")
            if self.isa and self.isa.target["c"]:
                attrs = f"{self.target_macro(f)} " + attrs
        elif f.public:
            attrs = "inline " if self.cpp else "NVOL_API "
            if self.isa and self.isa.target["c"]:
                attrs = f"{self.target_macro(f)} " + attrs
        else:
            attrs = "NVOL_INLINE "
            if self.isa and self.isa.target["c"]:
                # always_inline too (like Rust's #[inline(always)]): plain `inline` let GCC
                # keep ISA kernels out of line even when a caller with the same target
                # (an entry, or a C++ user calling a kernel directly) wants them inlined
                # (NVOL_INLINE is static in C, an external-linkage inline in C++)
                attrs = f"{self.target_macro(f)} NVOL_INLINE "
        self.line(attrs + self.signature(f) + " {")
        self.depth += 1
        at = len(self.out)
        self.block(f.body)
        # a parameter the body never reads (an architecture's stub that returns "unavailable")
        # is cast to void: -Wunused-parameter under -Werror
        body = "\n".join(self.out[at:])
        unused = [p.name for p in f.params if not re.search(rf"\b{re.escape(p.name)}\b", body)]
        if unused:
            self.out.insert(at, self.indent_unit * self.depth + " ".join(f"(void){n};" for n in unused))
        self.depth -= 1
        self.line("}")
        self.line()

    # -- files --------------------------------------------------------------
    def emit_c(self) -> dict:
        h = [LICENSE, "#ifndef NVOL_H", "#define NVOL_H", "#include <stddef.h>", "#include <stdint.h>",
             "#ifdef __cplusplus", 'extern "C" {', "#endif",
             "#ifndef NVOL_API",
             "#  if defined(_WIN32) && defined(NVOL_BUILD_DLL)",
             "#    define NVOL_API __declspec(dllexport)",
             "#  else",
             "#    define NVOL_API",
             "#  endif",
             "#endif",
             "#ifndef NVOL_VISITOR_DEFINED",
             "#define NVOL_VISITOR_DEFINED",
             "/* visitor kernels (_visit): fn(ctx, chunk, mask) for every chunk with candidates; non-zero stops */",
             "typedef struct nvol_visitor { int (*fn)(void *ctx, const uint8_t *chunk, uint64_t mask); void *ctx; } nvol_visitor;",
             "#endif", ""]
        for f in self.mod.functions:
            if f.public:
                self.isa = None
                h.append(f"/* {f.doc} */")
                h.append(f"NVOL_API {self.signature(f)};")
        h += [""] + iters.c_header(self.mod) + byteset_header(self.mod) + json_header(self.mod) \
            + finder.c_header(self.mod) + packed.c_header(self.mod)
        h += ["#ifdef __cplusplus", "}", "#endif", "#endif /* NVOL_H */", ""]
        self.out = [LICENSE, '#include "nvol.h"', COMMON_PRELUDE]
        for i, (arch, _) in enumerate(self.mods.items()):
            pre = _asm(ARCH_PRELUDE[arch]) if arch in self.asm else ARCH_PRELUDE[arch]
            self.out += [f"#{'if' if i == 0 else 'elif'} {ARCH_GUARD[arch]}", pre]
        self.out += ["#endif", ""]
        start = len(self.out)
        self.arch_blocks(testing_hook=True)
        self.out += iters.c_source(self.mod) + finder.c_source(self.mod) + packed.c_source(self.mod)
        self.out = _fp_contract(self.out, start)
        return {"nvol.h": "\n".join(h), "nvol.c": self.text()}

    def emit_cpp(self) -> dict:
        self.out = [LICENSE, "#pragma once", "#include <cstddef>", "#include <cstdint>",
                    "#include <cstring>",
                    "// raw layer (namespace nvol::raw): C++17; safe wrappers (std::span): C++20",
                    "#if __cplusplus >= 202002L || (defined(_MSVC_LANG) && _MSVC_LANG >= 202002L)",
                    "#  define NVOL_CPP_WRAPPERS 1",
                    "#  include <optional>", "#  include <string_view>", "#  include <span>", "#  include <vector>", "#  include <iterator>",
                    "#endif",
                    "#ifndef NVOL_API", "#  define NVOL_API inline", "#endif"]
        self.out += CPP_OPEN + [_cpp(COMMON_PRELUDE)]
        for i, (arch, _) in enumerate(self.mods.items()):
            self.out += [f"#{'if' if i == 0 else 'elif'} {ARCH_GUARD[arch]}", _cpp(ARCH_PRELUDE[arch])]
        self.out += ["#endif", ""]
        start = len(self.out)
        self.arch_blocks(testing_hook=True)      # under #ifdef NVOL_TESTING (audit A14)
        self.out = _fp_contract(self.out, start)
        self.out += iters.c_header(self.mod) + iters.c_source(self.mod, cpp=True)
        self.out += byteset_header(self.mod) + json_header(self.mod) + finder.c_header(self.mod) + finder.c_source(self.mod, cpp=True)
        self.out += packed.c_header(self.mod) + packed.c_source(self.mod, cpp=True)
        self.out += ["}  // namespace raw", "", "#ifdef NVOL_CPP_WRAPPERS"]
        bytes_t = "std::span<const std::uint8_t>"
        for kind, name, n in self.mod.api:
            if kind in ("memmem", "teddy"):
                continue
            short = name.removeprefix("nvol_")
            needles = ", ".join(f"std::uint8_t n{i + 1}" for i in range(n))
            nargs = "".join(f"n{i + 1}, " for i in range(n))
            sig = f"{needles + ', ' if needles else ''}{bytes_t} hay"
            if kind == "count":
                self.out.append(f"inline std::size_t {short}({sig}) {{ return raw::{name}({nargs}hay.data(), hay.size()); }}")
            else:
                self.out.append(f"inline std::optional<std::size_t> {short}({sig}) {{")
                self.out.append(f"    const std::uint8_t *p = raw::{name}_raw({nargs}hay.data(), hay.data() + hay.size());")
                self.out.append("    return p ? std::optional<std::size_t>(static_cast<std::size_t>(p - hay.data())) : std::nullopt;")
                self.out.append("}")
        self.out += [""] + iters.cpp_wrappers(self.mod) + finder.cpp_wrappers(self.mod) + packed.cpp_wrappers(self.mod)
        self.out += ["#endif  // NVOL_CPP_WRAPPERS", "}  // namespace NVOL_TU_TAG", "}  // namespace nvol", ""]
        return {"nvol.hpp": self.text()}



def byteset_header(mod) -> list:
    """Sizes a caller needs to allocate the byte-set states (kernels/byteset.py)."""
    if not any(f.name == "nvol_byteset_init" for f in mod.functions):
        return []
    from ..kernels.byteset import CONSTANTS
    return [f"#define NVOL_BYTESET_{n} {v}   /* {doc} */" for n, v, doc in CONSTANTS]


def json_header(mod) -> list:
    """The state size of nvol_json_index_raw (kernels/json.py)."""
    if not any(f.name == "nvol_json_index_raw" for f in mod.functions):
        return []
    from ..kernels.json import CONSTANTS
    return [f"#define NVOL_JSON_{n} {v}   /* {doc} */" for n, v, doc in CONSTANTS]

def generate(module, lang: str = "c", asm_kernels=False) -> dict:
    """module: an ir.Module or {arch: ir.Module}. asm_kernels: the C for a library whose
    kernels come from the assembly backend (C only): True for x86_64, or the set of
    architectures."""
    # the asm-only parts belong to the asm: dropped wherever this prints C (in asm_kernels mode,
    # the architectures whose kernels are not asm)
    asm = ({"x86_64"} if asm_kernels is True else set(asm_kernels or ())) if lang == "c" else set()
    if isinstance(module, dict):
        module = {a: m if a in asm else ir.for_languages(m) for a, m in module.items()}
    elif getattr(module, "arch", "x86_64") not in asm:
        module = ir.for_languages(module)
    p = CPrinter(module, cpp=(lang == "cpp"), asm_kernels=asm_kernels if lang == "c" else False)
    return p.emit_cpp() if lang == "cpp" else p.emit_c()
