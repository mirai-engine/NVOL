"""f32 lanes of the byte-typed VEC: the arithmetic a float kernel needs, and nothing that would
make its result depend on the machine.

VEC stays a tuple of bytes (nvol/primitives.py) and floats never leave it: a float kernel loads
its data as bytes (load_u), splats a constant from its u32 bits (load32u + vsplat32), flips a sign
with vxor and moves lanes with the u32 shuffles of nvol/lanes.py, all of which are exact. The
four operations here are the only ones that round, and the two comparisons give lane masks:

  vaddf32, vsubf32, vmulf32, vdivf32   f32 lanes: a + b, a - b, a * b, a / b, each rounded to
                                       nearest even
  vcmpeqf32, vcmpgtf32                 f32 lanes: all ones where a == b, a > b, else 0 (ordered:
                                       false with a NaN; -0 == +0). `vand` and `vandnot` select

Determinism. Each one is a single IEEE 754 binary32 operation, rounded once, on every ISA
(addps/subps/mulps/divps, vaddps/..., fadd/fsub/fmul/fdiv .4s, the same in the C, Rust and Odin
intrinsics; the division is the instruction, never a reciprocal estimate):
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

The reference computes in Python's f64 and rounds to f32 once: a sum, difference, product or
quotient of two f32 values rounded to f64 and then to f32 equals the correctly rounded f32 result
(53 >= 2*24 + 2: double rounding is innocuous for these operations). Python raises on a division by
zero, so the reference answers those itself, as IEEE 754 does.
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


def _lanes(op):
    f = f32_cmp if op in ("eq", "gt") else f32_op
    return lambda c, a, b: _b([f(op, x, y) for x, y in zip(_w(a), _w(b))])


OPS = {"vaddf32": "add", "vsubf32": "sub", "vmulf32": "mul", "vdivf32": "div"}
CMPS = {"vcmpeqf32": "eq", "vcmpgtf32": "gt"}


def prim_defs(PrimDef):
    return [PrimDef(name, (VEC, VEC), VEC,
                    f"f32 lanes: a {dict(add='+', sub='-', mul='*', div='/')[op]} b, rounded to nearest even "
                    "(one IEEE operation: no fusing, no flush to zero; a NaN result is some NaN)",
                    _lanes(op))
            for name, op in OPS.items()] + \
           [PrimDef(name, (VEC, VEC), VEC,
                    f"f32 lanes: all ones where a {dict(eq='==', gt='>')[op]} b, else 0 (ordered: "
                    "false with a NaN; -0 == +0)", _lanes(op))
            for name, op in CMPS.items()]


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
    return out


# ---- Odin ----

def odin_lowerings(n):
    """Odin templates for a vector of n bytes: LLVM's fadd/fsub/fmul/fdiv and ordered fcmp on
    <n/4 x float>, with no fast-math flags (so no contraction, and no reciprocal)."""
    t, f = f"V{n}", f"F32x{n // 4}"
    simd = {"add": "simd_add", "sub": "simd_sub", "mul": "simd_mul", "div": "simd_div",
            "eq": "simd_lanes_eq", "gt": "simd_lanes_gt"}
    return {name: f"transmute({t})intrinsics.{simd[op]}(transmute({f}){{0}}, transmute({f}){{1}})"
            for name, op in {**OPS, **CMPS}.items()}


ODIN_TYPES = "F32x4 :: #simd[4]f32\nF32x8 :: #simd[8]f32\n"

# ---- NVOL's assembly ----

X86_VBIN = {"vaddf32": "addps", "vsubf32": "subps", "vmulf32": "mulps", "vdivf32": "divps"}
# cmpps's predicate (its immediate; SSE has 0-7) and whether the operands swap: a > b is b < a
X86_CMP = {"vcmpeqf32": (0, False), "vcmpgtf32": (1, True)}
A64_VBIN = {"vaddf32": "vfadd4s", "vsubf32": "vfsub4s", "vmulf32": "vfmul4s", "vdivf32": "vfdiv4s",
            "vcmpeqf32": "vfcmeq4s", "vcmpgtf32": "vfcmgt4s"}
A64_PRINT = {"vfadd4s": ("fadd", "4s", "4s", "4s"), "vfsub4s": ("fsub", "4s", "4s", "4s"),
             "vfmul4s": ("fmul", "4s", "4s", "4s"), "vfdiv4s": ("fdiv", "4s", "4s", "4s"),
             "vfcmeq4s": ("fcmeq", "4s", "4s", "4s"), "vfcmgt4s": ("fcmgt", "4s", "4s", "4s")}
