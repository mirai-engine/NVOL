"""i16 lanes of the byte-typed VEC: the fixed-point arithmetic of the integer kernels (Q15 FFT,
pmaddwd correlation), each exact and the same on every ISA.

  vadds16, vsubs16    i16 lanes: a + b, a - b, saturated to [-32768, 32767] (paddsw, psubsw,
                      sqadd, sqsub)
  vmulhrs16           i16 lanes: (a * b + 2^14) >> 15, the low 16 bits (pmulhrsw: the Q15
                      product rounded to nearest, ties up). A64's sqrdmulh saturates the one case
                      that wraps, -32768 * -32768 (x86 gives -32768, A64 32767): the contract
                      excludes it (a kernel keeps one operand above -32768: its twiddles)
  vsra16_N            i16 lanes shifted right by N (1-15), the sign in (psraw, sshr)
  vsplat16(u32)       every i16 lane = the low 16 bits of x
  vmaddwd             i32 lane k = a[2k] * b[2k] + a[2k+1] * b[2k+1], i16 lanes signed
                      (pmaddwd, smull/smull2 + addp); wraps only for four -32768 (excluded)
  unpacklo16, unpackhi16   per 128-bit lane interleave of the low / high i16 words (punpck*wd)

SSE2 has no pmulhrsw: its lowering is pmulhw and pmullw, 2*hi + (((lo >> 14) + 1) >> 1) with
16-bit wrap, which equals (a*b + 2^14) >> 15 for every pair (tests/test_prims.py checks it).

Determinism comes free: integer lanes round nowhere but where the primitive says, the same way
on every ISA, so a fixed-point kernel gives the same bits on SSE2, AVX2, NEON and scalar code
whatever order it adds in. What it costs is precision and range: nvol/kernels/fft16.py.
"""
from __future__ import annotations

from .ir import U32, VEC

R16 = range(1, 16)


def _s(x):
    x &= 0xFFFF
    return x - 0x10000 if x & 0x8000 else x


def _w(v):
    return [_s(int.from_bytes(bytes(v[i:i + 2]), "little")) for i in range(0, len(v), 2)]


def _b(words):
    return tuple(b"".join((x & 0xFFFF).to_bytes(2, "little") for x in words))


def _sat(x):
    return max(-32768, min(32767, x))


def mulhrs(a: int, b: int) -> int:
    """pmulhrsw of one lane, as a signed i16."""
    return _s((a * b + 0x4000) >> 15)


def _per128(f):
    return lambda c, a, b: tuple(x for i in range(0, len(a), 16) for x in f(a[i:i + 16], b[i:i + 16]))


def _unpack16(hi):
    def f(a, b):
        wa, wb = _w(a), _w(b)
        pick = range(4, 8) if hi else range(4)
        return _b([x for i in pick for x in (wa[i], wb[i])])
    return _per128(f)


def _maddwd(c, a, b):
    wa, wb = _w(a), _w(b)
    out = [(wa[2 * k] * wb[2 * k] + wa[2 * k + 1] * wb[2 * k + 1]) & 0xFFFF_FFFF
           for k in range(len(wa) // 2)]
    return tuple(b"".join(x.to_bytes(4, "little") for x in out))


def prim_defs(PrimDef):
    d = [
        PrimDef("vadds16", (VEC, VEC), VEC, "i16 lanes: a + b saturated",
                lambda c, a, b: _b([_sat(x + y) for x, y in zip(_w(a), _w(b))])),
        PrimDef("vsubs16", (VEC, VEC), VEC, "i16 lanes: a - b saturated",
                lambda c, a, b: _b([_sat(x - y) for x, y in zip(_w(a), _w(b))])),
        PrimDef("vmulhrs16", (VEC, VEC), VEC,
                "i16 lanes: (a * b + 2^14) >> 15 (pmulhrsw: Q15 product, rounded)",
                lambda c, a, b: _b([mulhrs(x, y) for x, y in zip(_w(a), _w(b))]),
                pre="no lane has a == b == -32768 (A64's sqrdmulh saturates it)"),
        PrimDef("vsplat16", (U32,), VEC, "every i16 lane = the low 16 bits of x",
                lambda c, x: _b([x] * (c.nbytes // 2))),
        PrimDef("vmaddwd", (VEC, VEC), VEC,
                "i32 lane k = a[2k]*b[2k] + a[2k+1]*b[2k+1] of the i16 lanes (pmaddwd)", _maddwd,
                pre="no lane pair is four -32768 (the sum would wrap)"),
        PrimDef("unpacklo16", (VEC, VEC), VEC, "per 128-bit lane interleave of the low i16 words",
                _unpack16(False)),
        PrimDef("unpackhi16", (VEC, VEC), VEC, "per 128-bit lane interleave of the high i16 words",
                _unpack16(True)),
    ]
    for n in R16:
        d.append(PrimDef(f"vsra16_{n}", (VEC,), VEC, f"i16 lanes >> {n} (arithmetic)",
                         lambda c, a, n=n: _b([x >> n for x in _w(a)])))
    return d


# ---- C and Rust templates ----

def isa_lowerings(isa_name):
    c, r = {}, {}

    def both(name, ct, rt=None):
        c[name], r[name] = ct, rt if rt is not None else ct

    if isa_name == "neon":
        s16 = lambda x: f"vreinterpretq_s16_u8({x})"
        back = "vreinterpretq_u8_s16"
        both("vadds16", f"{back}(vqaddq_s16({s16('{0}')}, {s16('{1}')}))")
        both("vsubs16", f"{back}(vqsubq_s16({s16('{0}')}, {s16('{1}')}))")
        both("vmulhrs16", f"{back}(vqrdmulhq_s16({s16('{0}')}, {s16('{1}')}))")
        both("vsplat16", "vreinterpretq_u8_u16(vdupq_n_u16((uint16_t)({0})))",
             "vreinterpretq_u8_u16(vdupq_n_u16(({0}) as u16))")
        both("vmaddwd", f"vreinterpretq_u8_s32(vpaddq_s32(vmull_s16(vget_low_s16({s16('{0}')}), "
                        f"vget_low_s16({s16('{1}')})), vmull_high_s16({s16('{0}')}, {s16('{1}')})))")
        u16 = lambda x: f"vreinterpretq_u16_u8({x})"
        both("unpacklo16", f"vreinterpretq_u8_u16(vzip1q_u16({u16('{0}')}, {u16('{1}')}))")
        both("unpackhi16", f"vreinterpretq_u8_u16(vzip2q_u16({u16('{0}')}, {u16('{1}')}))")
        for n in R16:
            both(f"vsra16_{n}", f"{back}(vshrq_n_s16({s16('{0}')}, {n}))",
                 f"{back}(vshrq_n_s16::<{n}>({s16('{0}')}))")
    else:
        p = "_mm256" if isa_name == "avx2" else "_mm"
        both("vadds16", f"{p}_adds_epi16({{0}}, {{1}})")
        both("vsubs16", f"{p}_subs_epi16({{0}}, {{1}})")
        if isa_name == "sse2":      # no pmulhrsw: pmulhw/pmullw (the module's docstring)
            both("vmulhrs16", "nvol_mulhrs_sse2({0}, {1})")
        else:
            both("vmulhrs16", f"{p}_mulhrs_epi16({{0}}, {{1}})")
        both("vsplat16", f"{p}_set1_epi16((short)({{0}}))", f"{p}_set1_epi16(({{0}}) as i16)")
        both("vmaddwd", f"{p}_madd_epi16({{0}}, {{1}})")
        both("unpacklo16", f"{p}_unpacklo_epi16({{0}}, {{1}})")
        both("unpackhi16", f"{p}_unpackhi_epi16({{0}}, {{1}})")
        for n in R16:
            both(f"vsra16_{n}", f"{p}_srai_epi16({{0}}, {n})", f"{p}_srai_epi16::<{n}>({{0}})")
    return {**{("c", k): v for k, v in c.items()}, **{("rust", k): v for k, v in r.items()}}


# the SSE2 pmulhrsw, as a function of each language's prelude (its operands once each)
C_SSE2 = r"""
/* pmulhrsw without SSSE3 (nvol/ints16.py): 2*hi + (((lo >> 14) + 1) >> 1), 16-bit wrap */
static inline NVOL_UNUSED __m128i nvol_mulhrs_sse2(__m128i a, __m128i b) {
    __m128i hi = _mm_mulhi_epi16(a, b), lo = _mm_mullo_epi16(a, b);
    __m128i q = _mm_srli_epi16(_mm_add_epi16(_mm_srli_epi16(lo, 14), _mm_set1_epi16(1)), 1);
    return _mm_add_epi16(_mm_add_epi16(hi, hi), q);
}
"""
RUST_SSE2 = """
    // pmulhrsw without SSSE3 (nvol/ints16.py): 2*hi + (((lo >> 14) + 1) >> 1), 16-bit wrap
    #[inline(always)]
    pub(crate) unsafe fn nvol_mulhrs_sse2(a: __m128i, b: __m128i) -> __m128i {
        let hi = _mm_mulhi_epi16(a, b);
        let lo = _mm_mullo_epi16(a, b);
        let q = _mm_srli_epi16::<1>(_mm_add_epi16(_mm_srli_epi16::<14>(lo), _mm_set1_epi16(1)));
        _mm_add_epi16(_mm_add_epi16(hi, hi), q)
    }
"""


# ---- Odin ----

def odin_lowerings(n, isa_name):
    t, i16 = f"V{n}", f"I16x{n // 2}"
    sfx = "256" if n == 32 else "128"
    out = {
        "vadds16": f"transmute({t})intrinsics.simd_saturating_add(transmute({i16}){{0}}, transmute({i16}){{1}})",
        "vsubs16": f"transmute({t})intrinsics.simd_saturating_sub(transmute({i16}){{0}}, transmute({i16}){{1}})",
        "vsplat16": f"transmute({t}){i16}(i16(u16({{0}})))",
        "unpacklo16": None, "unpackhi16": None,
    }
    if isa_name == "neon":
        out["vmulhrs16"] = f"transmute({t})nvol_sqrdmulh16(transmute({i16}){{0}}, transmute({i16}){{1}})"
        out["vmaddwd"] = (f"transmute({t})nvol_addp32(nvol_smull16(intrinsics.simd_shuffle(transmute({i16}){{0}}, "
                          f"transmute({i16}){{0}}, 0, 1, 2, 3), intrinsics.simd_shuffle(transmute({i16}){{1}}, "
                          f"transmute({i16}){{1}}, 0, 1, 2, 3)), nvol_smull16(intrinsics.simd_shuffle("
                          f"transmute({i16}){{0}}, transmute({i16}){{0}}, 4, 5, 6, 7), intrinsics.simd_shuffle("
                          f"transmute({i16}){{1}}, transmute({i16}){{1}}, 4, 5, 6, 7)))")
    else:
        out["vmulhrs16"] = (f"transmute({t})nvol_pmulhrsw{sfx}(transmute({i16}){{0}}, transmute({i16}){{1}})"
                            if isa_name != "sse2" else
                            f"transmute({t})nvol_mulhrs_sse2(transmute({i16}){{0}}, transmute({i16}){{1}})")
        out["vmaddwd"] = f"transmute({t})nvol_pmaddwd{sfx}(transmute({i16}){{0}}, transmute({i16}){{1}})"
    for hi in (False, True):
        idx = []
        for lane in range(n // 16):
            for i in (range(4, 8) if hi else range(4)):
                idx += [8 * lane + i, n // 2 + 8 * lane + i]
        out["unpackhi16" if hi else "unpacklo16"] = \
            f"transmute({t})intrinsics.simd_shuffle(transmute({i16}){{0}}, transmute({i16}){{1}}, {', '.join(map(str, idx))})"
    for m in R16:
        # the amount unsigned (Odin's rule); the value signed, so the shift is arithmetic
        out[f"vsra16_{m}"] = f"transmute({t})intrinsics.simd_shr(transmute({i16}){{0}}, U16x{n // 2}({m}))"
    return out


ODIN_TYPES = "I16x8 :: #simd[8]i16\nI16x16 :: #simd[16]i16\nI32x4 :: #simd[4]i32\nI32x8 :: #simd[8]i32\nI16x4 :: #simd[4]i16\n"
ODIN_FOREIGN_X86 = """		@(link_name = "llvm.x86.ssse3.pmul.hr.sw.128") nvol_pmulhrsw128 :: proc(a, b: I16x8) -> I16x8 ---
		@(link_name = "llvm.x86.avx2.pmul.hr.sw")      nvol_pmulhrsw256 :: proc(a, b: I16x16) -> I16x16 ---
		@(link_name = "llvm.x86.sse2.pmadd.wd")        nvol_pmaddwd128 :: proc(a, b: I16x8) -> I32x4 ---
		@(link_name = "llvm.x86.avx2.pmadd.wd")        nvol_pmaddwd256 :: proc(a, b: I16x16) -> I32x8 ---
		@(link_name = "llvm.x86.sse2.pmulh.w")         nvol_pmulhw128 :: proc(a, b: I16x8) -> I16x8 ---
"""
ODIN_FOREIGN_A64 = """		@(link_name = "llvm.aarch64.neon.sqrdmulh.v8i16") nvol_sqrdmulh16 :: proc(a, b: I16x8) -> I16x8 ---
		@(link_name = "llvm.aarch64.neon.smull.v4i32")   nvol_smull16 :: proc(a, b: I16x4) -> I32x4 ---
		@(link_name = "llvm.aarch64.neon.addp.v4i32")    nvol_addp32 :: proc(a, b: I32x4) -> I32x4 ---
"""
ODIN_SSE2 = """
// pmulhrsw without SSSE3 (nvol/ints16.py): 2*hi + (((lo >> 14) + 1) >> 1), 16-bit wrap
@(private) nvol_mulhrs_sse2 :: #force_inline proc "contextless" (a, b: I16x8) -> I16x8 {
	hi := nvol_pmulhw128(a, b)
	lo := transmute(U16x8)intrinsics.simd_mul(a, b)
	q := transmute(I16x8)intrinsics.simd_shr(intrinsics.simd_add(intrinsics.simd_shr(lo, U16x8(14)), U16x8(1)), U16x8(1))
	return intrinsics.simd_add(intrinsics.simd_add(hi, hi), q)
}
"""

# ---- NVOL's assembly ----

X86_VBIN = {"vadds16": "paddsw", "vsubs16": "psubsw", "vmaddwd": "pmaddwd",
            "unpacklo16": "punpcklwd", "unpackhi16": "punpckhwd"}
A64_VBIN = {"vadds16": "vsqadd8h", "vsubs16": "vsqsub8h", "vmulhrs16": "vsqrdmulh8h",
            "unpacklo16": "vzip1h", "unpackhi16": "vzip2h"}
A64_PRINT = {"vsqadd8h": ("sqadd", "8h", "8h", "8h"), "vsqsub8h": ("sqsub", "8h", "8h", "8h"),
             "vsqrdmulh8h": ("sqrdmulh", "8h", "8h", "8h"), "vzip1h": ("zip1", "8h", "8h", "8h"),
             "vzip2h": ("zip2", "8h", "8h", "8h"), "vsshr8h": ("sshr", "8h", "8h"),
             "vsmull4s": ("smull", "4s", "4h", "4h"), "vsmull2_4s": ("smull2", "4s", "8h", "8h"),
             "vaddp4s": ("addp", "4s", "4s", "4s"), "dup8h": ("dup", "8h", None)}
