"""f32 and f64 lanes of the byte-typed VEC: the arithmetic a float kernel needs, and nothing that would
make its result depend on the machine.

VEC stays a tuple of bytes (nvol/primitives.py) and floats never leave it: a float kernel loads
its data as bytes (load_u), splats a constant from its u32 bits (load32u + vsplat32), flips a sign
with vxor and moves lanes with the u32 shuffles of nvol/lanes.py, all of which are exact. The
operations here are the only ones that round, the two comparisons give lane masks, and the minimum
returns one of its operands:

  vaddf32, vsubf32, vmulf32, vdivf32   f32 lanes: a + b, a - b, a * b, a / b, each rounded to
                                       nearest even
  vsqrtf32                             f32 lanes: the square root of a, rounded to nearest even
  vminf32                              f32 lanes: the lesser of a and b (its contract: below)
  vcmpeqf32, vcmpgtf32                 f32 lanes: all ones where a == b, a > b, else 0 (ordered:
                                       false with a NaN; -0 == +0). `vand` and `vandnot` select
  vaddf64, vsubf64, vmulf64            the same in f64 lanes (addpd/..., fadd/... .2d)
  vcvtf64f32x2                         two vectors of f64 lanes to one of f32, a and b in turn:
                                       f32 lane 2i = a's lane i, 2i + 1 = b's, each rounded once

Determinism. Each one is a single IEEE 754 binary32 operation, rounded once, on every ISA
(addps/subps/mulps/divps/sqrtps, vaddps/..., fadd/fsub/fmul/fdiv/fsqrt .4s, the same in the C, Rust
and Odin intrinsics; the division and the root are the instructions, never an estimate):
no fused multiply-add, no reassociation, no flush of subnormals (the default MXCSR and FPCR). A
kernel built from them therefore gives the same bits whatever the vector width, which is what lets
a batched SIMD kernel equal a scalar loop bit for bit (nvol/kernels/fft.py). The C backend forbids
contraction (`#pragma STDC FP_CONTRACT OFF`, and GCC's own `fp-contract=off`, which ignores the
STDC pragma): GCC's NEON intrinsics are plain `a * b` and `a + b`, which it would otherwise fuse
into fmla. LLVM (Odin, Rust, Clang) does not contract without a flag that asks for it.

NaN: the bits of a NaN result are not specified (x86 makes 0xFFC00000 from inf - inf, A64
0x7FC00000; with two NaN operands each keeps one by its own rule); the reference gives the quiet
NaN 0x7FC00000 and the tests compare a NaN lane only as a NaN. A kernel whose bits must match
across machines keeps NaN out of its data.

vminf32, one instruction everywhere (minps; fmin on A64; in Odin a comparison and a select, which LLVM
turns into minps), so it promises only what they share:

- a NaN in b gives a NaN;
- a NaN in a alone gives b or a NaN, and two zeros of unlike sign give either: not specified. A kernel
  may let them meet only in a lane whose result it discards.

The reference gives b there, as minps does, and a when the interpreter's cpu flags have `min_other`: a
kernel is right when the two runs agree, and a kernel's test makes both.

The reference computes in Python's f64 and rounds to f32 once: a sum, difference, product or
quotient of two f32 values, or the root of one, rounded to f64 and then to f32 equals the correctly
rounded f32 result (53 >= 2*24 + 2: double rounding is innocuous for these operations). Python raises
on a division by zero and on the root of a negative, so the reference answers those itself, as IEEE 754
does. The f64 operations are Python's own.
"""
from __future__ import annotations

import math
import struct

from .ir import VEC

QNAN = 0x7FC0_0000


def to_f32(bits: int) -> float:
    return struct.unpack("<f", (bits & 0xFFFF_FFFF).to_bytes(4, "little"))[0]


def from_f32(x: float) -> int:
    """x rounded to the nearest f32 (ties to even), as its bits; NaN is QNAN."""
    if math.isnan(x):
        return QNAN
    try:
        return int.from_bytes(struct.pack("<f", x), "little")
    except OverflowError:                       # rounds past FLT_MAX: infinity
        return 0xFF80_0000 if x < 0 else 0x7F80_0000


def is_nan(bits: int) -> bool:
    return (bits & 0x7F80_0000) == 0x7F80_0000 and (bits & 0x007F_FFFF) != 0


def _w(v):
    return [int.from_bytes(bytes(v[i:i + 4]), "little") for i in range(0, len(v), 4)]


def _b(words):
    return tuple(b"".join(x.to_bytes(4, "little") for x in words))


def f32_op(op, x: int, y: int) -> int:
    """One f32 operation on the bits of two f32 values (the reference of every lane)."""
    a, b = to_f32(x), to_f32(y)
    if op == "add":
        r = a + b
    elif op == "sub":
        r = a - b
    elif op == "mul":
        r = a * b
    elif b:
        r = a / b
    elif a == 0 or math.isnan(a) or math.isnan(b):      # 0/0, NaN/0
        r = math.nan
    else:                                               # x/0: an infinity of the signs' product
        r = math.copysign(math.inf, a) * math.copysign(1.0, b)
    return from_f32(r)


def f32_cmp(op, x: int, y: int) -> int:
    """One f32 comparison: all ones where it holds, else 0; false with a NaN."""
    a, b = to_f32(x), to_f32(y)
    return 0xFFFF_FFFF if (a == b if op == "eq" else a > b) else 0


def f32_sqrt(x: int) -> int:
    """The square root of one f32, on its bits: that of -0 is -0, and of a negative NaN."""
    a = to_f32(x)
    return from_f32(math.nan if a < 0 else math.sqrt(a))


def f32_min(x: int, y: int, other: bool = False) -> int:
    """The lesser of two f32, on their bits. Where the result is not specified (a NaN in x alone, two
    zeros of unlike sign), y, or x with `other`."""
    a, b = to_f32(x), to_f32(y)
    if a < b or other and not math.isnan(b) and (math.isnan(a) or a == b == 0):
        return x
    return y


def _q(v):
    return struct.unpack(f"<{len(v) // 8}d", bytes(v))


def _lanes64(op):
    f = {"add": lambda a, b: a + b, "sub": lambda a, b: a - b, "mul": lambda a, b: a * b}[op]
    return lambda c, a, b: tuple(struct.pack(f"<{len(a) // 8}d", *(f(x, y) for x, y in zip(_q(a), _q(b)))))


def _narrow(c, a, b):
    return _b([from_f32(x) for pair in zip(_q(a), _q(b)) for x in pair])


def _lanes(op):
    f = f32_cmp if op in ("eq", "gt") else f32_op
    return lambda c, a, b: _b([f(op, x, y) for x, y in zip(_w(a), _w(b))])


def _root(c, a):
    return _b([f32_sqrt(x) for x in _w(a)])


def _least(c, a, b):
    other = getattr(c, "cpu", {}).get("min_other", False)
    return _b([f32_min(x, y, other) for x, y in zip(_w(a), _w(b))])


OPS = {"vaddf32": "add", "vsubf32": "sub", "vmulf32": "mul", "vdivf32": "div"}
CMPS = {"vcmpeqf32": "eq", "vcmpgtf32": "gt"}
OPS64 = {"vaddf64": "add", "vsubf64": "sub", "vmulf64": "mul"}


def prim_defs(PrimDef):
    return [PrimDef(name, (VEC, VEC), VEC,
                    f"f32 lanes: a {dict(add='+', sub='-', mul='*', div='/')[op]} b, rounded to nearest even "
                    "(one IEEE operation: no fusing, no flush to zero; a NaN result is some NaN)",
                    _lanes(op))
            for name, op in OPS.items()] + \
           [PrimDef(name, (VEC, VEC), VEC,
                    f"f32 lanes: all ones where a {dict(eq='==', gt='>')[op]} b, else 0 (ordered: "
                    "false with a NaN; -0 == +0)", _lanes(op))
            for name, op in CMPS.items()] + \
           [PrimDef(name, (VEC, VEC), VEC,
                    f"f64 lanes: a {dict(add='+', sub='-', mul='*')[op]} b, rounded to nearest even "
                    "(one IEEE operation: no fusing, no flush to zero; a NaN result is some NaN)",
                    _lanes64(op))
            for name, op in OPS64.items()] + \
           [PrimDef("vcvtf64f32x2", (VEC, VEC), VEC,
                    "f32 lane 2i = a's f64 lane i, 2i + 1 = b's, each rounded to nearest even", _narrow),
            PrimDef("vsqrtf32", (VEC,), VEC,
                    "f32 lanes: the square root of a, rounded to nearest even (one IEEE operation, no "
                    "estimate; -0 gives -0, a negative some NaN)", _root),
            PrimDef("vminf32", (VEC, VEC), VEC,
                    "f32 lanes: the lesser of a and b; a NaN in b gives a NaN; with a NaN in a alone, or "
                    "two zeros of unlike sign, not specified", _least,
                    pre="a lane with a NaN in a alone, or two zeros of unlike sign, is discarded")]


# ---- C and Rust templates ----

def isa_lowerings(isa_name):
    out = {}
    for name, op in OPS.items():
        if isa_name == "neon":
            t = f"vreinterpretq_u8_f32(v{op}q_f32(vreinterpretq_f32_u8({{0}}), vreinterpretq_f32_u8({{1}})))"
            out[("c", name)] = out[("rust", name)] = t
        else:
            p, s = ("_mm256", "256") if isa_name == "avx2" else ("_mm", "128")
            t = f"{p}_castps_si{s}({p}_{op}_ps({p}_castsi{s}_ps({{0}}), {p}_castsi{s}_ps({{1}})))"
            out[("c", name)] = out[("rust", name)] = t
    for name, op in CMPS.items():
        if isa_name == "neon":
            t = f"vreinterpretq_u8_u32(vc{op}q_f32(vreinterpretq_f32_u8({{0}}), vreinterpretq_f32_u8({{1}})))"
            out[("c", name)] = out[("rust", name)] = t
        elif isa_name == "avx2":
            x, y = "_mm256_castsi256_ps({0})", "_mm256_castsi256_ps({1})"
            # a > b as b < a, the predicate that SSE has too: every x86 path runs the same comparison
            a, b, k = (x, y, "_CMP_EQ_OQ") if op == "eq" else (y, x, "_CMP_LT_OS")
            out[("c", name)] = f"_mm256_castps_si256(_mm256_cmp_ps({a}, {b}, {k}))"
            out[("rust", name)] = f"_mm256_castps_si256(_mm256_cmp_ps::<{k}>({a}, {b}))"
        else:
            t = f"_mm_castps_si128(_mm_cmp{op}_ps(_mm_castsi128_ps({{0}}), _mm_castsi128_ps({{1}})))"
            out[("c", name)] = out[("rust", name)] = t
    for name, op in OPS64.items():
        if isa_name == "neon":
            t = f"vreinterpretq_u8_f64(v{op}q_f64(vreinterpretq_f64_u8({{0}}), vreinterpretq_f64_u8({{1}})))"
        else:
            p, s = ("_mm256", "256") if isa_name == "avx2" else ("_mm", "128")
            t = f"{p}_castpd_si{s}({p}_{op}_pd({p}_castsi{s}_pd({{0}}), {p}_castsi{s}_pd({{1}})))"
        out[("c", name)] = out[("rust", name)] = t
    if isa_name == "neon":
        a, b = (f"vcombine_f32(vcvt_f32_f64(vreinterpretq_f64_u8({{{k}}})), vdup_n_f32(0.0))" for k in (0, 1))
        c = r = f"vreinterpretq_u8_f32(vzip1q_f32({a}, {b}))"
    elif isa_name == "avx2":        # a's four then b's four, the middle pairs exchanged, twice
        a, b = (f"_mm_castps_si128(_mm256_cvtpd_ps(_mm256_castsi256_pd({{{k}}})))" for k in (0, 1))
        c = (f"_mm256_shuffle_epi32(_mm256_permute4x64_epi64(_mm256_inserti128_si256("
             f"_mm256_castsi128_si256({a}), {b}, 1), 0xD8), 0xD8)")
        r = (f"_mm256_shuffle_epi32::<0xD8>(_mm256_permute4x64_epi64::<0xD8>(_mm256_inserti128_si256::<1>("
             f"_mm256_castsi128_si256({a}), {b})))")
    else:
        a, b = (f"_mm_castps_si128(_mm_cvtpd_ps(_mm_castsi128_pd({{{k}}})))" for k in (0, 1))
        c = r = f"_mm_unpacklo_epi32({a}, {b})"
    out[("c", "vcvtf64f32x2")], out[("rust", "vcvtf64f32x2")] = c, r
    if isa_name == "neon":
        root = "vreinterpretq_u8_f32(vsqrtq_f32(vreinterpretq_f32_u8({0})))"
        least = "vreinterpretq_u8_f32(vminq_f32(vreinterpretq_f32_u8({0}), vreinterpretq_f32_u8({1})))"
    else:
        p, s = ("_mm256", "256") if isa_name == "avx2" else ("_mm", "128")
        root = f"{p}_castps_si{s}({p}_sqrt_ps({p}_castsi{s}_ps({{0}})))"
        least = f"{p}_castps_si{s}({p}_min_ps({p}_castsi{s}_ps({{0}}), {p}_castsi{s}_ps({{1}})))"
    out[("c", "vsqrtf32")] = out[("rust", "vsqrtf32")] = root
    out[("c", "vminf32")] = out[("rust", "vminf32")] = least
    return out


# ---- Odin ----

def odin_lowerings(n):
    """Odin templates for a vector of n bytes: LLVM's fadd/fsub/fmul/fdiv and ordered fcmp on
    <n/4 x float>, with no fast-math flags (so no contraction, and no reciprocal)."""
    t, f = f"V{n}", f"F32x{n // 4}"
    simd = {"add": "simd_add", "sub": "simd_sub", "mul": "simd_mul", "div": "simd_div",
            "eq": "simd_lanes_eq", "gt": "simd_lanes_gt"}
    out = {name: f"transmute({t})intrinsics.{simd[op]}(transmute({f}){{0}}, transmute({f}){{1}})"
           for name, op in {**OPS, **CMPS}.items()}
    k = n // 8
    d, half = f"F64x{k}", f"F32x{k}"
    out |= {name: f"transmute({t})intrinsics.{simd[op]}(transmute({d}){{0}}, transmute({d}){{1}})"
            for name, op in OPS64.items()}
    turns = ", ".join(f"{i}, {k + i}" for i in range(k))
    out["vcvtf64f32x2"] = (f"transmute({t})intrinsics.simd_shuffle({half}(transmute({d}){{0}}), "
                           f"{half}(transmute({d}){{1}}), {turns})")
    out["vsqrtf32"] = f"transmute({t})intrinsics.sqrt(transmute({f}){{0}})"
    # not simd_min, LLVM's minnum: it gives the other operand of a NaN, which takes x86 three instructions
    out["vminf32"] = (f"transmute({t})intrinsics.simd_select(intrinsics.simd_lanes_lt(transmute({f}){{0}}, "
                      f"transmute({f}){{1}}), transmute({f}){{0}}, transmute({f}){{1}})")
    return out


ODIN_TYPES = ("F32x2 :: #simd[2]f32\nF32x4 :: #simd[4]f32\nF32x8 :: #simd[8]f32\n"
              "F64x2 :: #simd[2]f64\nF64x4 :: #simd[4]f64\n")

# ---- NVOL's assembly ----

X86_VBIN = {"vaddf32": "addps", "vsubf32": "subps", "vmulf32": "mulps", "vdivf32": "divps",
            "vminf32": "minps", "vaddf64": "addpd", "vsubf64": "subpd", "vmulf64": "mulpd"}
X86_UN = {"vsqrtf32": "sqrtps"}             # one source, and no copy of it: the destination is only written
# cmpps's predicate (its immediate; SSE has 0-7) and whether the operands swap: a > b is b < a
X86_CMP = {"vcmpeqf32": (0, False), "vcmpgtf32": (1, True)}
A64_VBIN = {"vaddf32": "vfadd4s", "vsubf32": "vfsub4s", "vmulf32": "vfmul4s", "vdivf32": "vfdiv4s",
            "vcmpeqf32": "vfcmeq4s", "vcmpgtf32": "vfcmgt4s", "vminf32": "vfmin4s",
            "vaddf64": "vfadd2d", "vsubf64": "vfsub2d", "vmulf64": "vfmul2d"}
A64_UN = {"vsqrtf32": "vfsqrt4s"}
A64_PRINT = {"vfadd4s": ("fadd", "4s", "4s", "4s"), "vfsub4s": ("fsub", "4s", "4s", "4s"),
             "vfmul4s": ("fmul", "4s", "4s", "4s"), "vfdiv4s": ("fdiv", "4s", "4s", "4s"),
             "vfcmeq4s": ("fcmeq", "4s", "4s", "4s"), "vfcmgt4s": ("fcmgt", "4s", "4s", "4s"),
             "vfadd2d": ("fadd", "2d", "2d", "2d"), "vfsub2d": ("fsub", "2d", "2d", "2d"),
             "vfmul2d": ("fmul", "2d", "2d", "2d"), "vfcvtn": ("fcvtn", "2s", "2d"),
             "vfmin4s": ("fmin", "4s", "4s", "4s"), "vfsqrt4s": ("fsqrt", "4s", "4s")}
