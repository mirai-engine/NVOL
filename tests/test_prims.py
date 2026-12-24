"""Per-primitive lowering tests (PENDING 2.3): each vector primitive's C lowering
against its reference semantics in nvol.primitives, on random vectors: the x86 ISAs natively,
NEON under QEMU (NVOL_ARCH=aarch64, harness/asm/run-a64.sh; audit A16). The Odin lowerings of
the same functions: tests/odin_prims.py, in verify's odin and odin-a64 steps.

For every (isa, prim) a tiny IR function loads its operands from `in`, applies
the primitive and stores the result to `out`; it runs both in the interpreter
and as compiled C (via ctypes)."""
import ctypes
import os
import random
import struct
import subprocess
import sys

import pytest

from conftest import A64, A64_CC, _cc
from nvol import ir
from nvol.backends import c as c_backend
from nvol.interp import Interpreter, Memory
from nvol.isa import ISAS, prefix_xor
from nvol.primitives import PRIMS

VEC_TO_VEC = {
    "ssse3": ["cmpeq", "vor", "mask_or", "vand", "vxor", "vandnot", "vsub8", "vsubs8", "vmin8", "vshr4", "vshuffle", "shin1", "shin2", "shin3",
              "vnib_hi", "vmaddubs"],
    "sse42": ["vpackus32"],
    "avx2": ["cmpeq", "vor", "mask_or", "vand", "vxor", "vandnot", "vsub8", "vsubs8", "vmin8", "vshr4", "vshuffle", "shin1", "shin2", "shin3",
             "hshin1", "hshin2", "hshin3", "swap_halves", "unpacklo8", "unpackhi8", "sad0", "vadd64", "vnib_hi"],
}
VEC_TO_SCALAR = {
    "ssse3": ["is_zero", "any_nonzero", "movemask", "lane64_0", "lane64_1", "lane32_0"],
    "avx2": ["is_zero", "any_nonzero", "movemask", "lane64_0", "lane64_1", "lane64_2", "lane64_3", "hsum64"],
}
VEC2_TO_SCALAR = {"sse42": ["skip_set16"]}
BLOCK = {"ssse3": ["bmask64x4"], "avx2": ["bmask64x2"]}
# u64 -> usize, inside an ISA function: the assembly picks popcnt by the ISA (SSE4.2 and AVX2
# have it; below, a byte table), which the ISA-less fuzzer never reaches
U64_TO_SCALAR = {"ssse3": ["popcnt64", "tzcnt64", "ctz64_lax", "blsr64", "rbit64", "lzcnt64"],
                 "avx2": ["popcnt64", "prefix_xor64", "tzcnt64", "ctz64_lax", "blsr64"]}
BMI1 = ("tzcnt64", "ctz64_lax", "blsr64")       # their lowerings under the bmi1 feature
# u32 -> usize (audit A16: never tested on their own)
U32_TO_SCALAR = {"ssse3": ["first_offset", "last_offset", "popcnt"], "avx2": ["first_offset", "last_offset", "popcnt"]}
# primitives whose result at 0 is unspecified: tested on non-zero inputs only
NONZERO = {"first_offset", "last_offset", "ctz64_lax"}
# primitives whose all-zero input is a case of its own
ZERO_CASE = {"is_zero", "tzcnt64"}
# statements, not primitives: t_<isa>_store32 (a register and an immediate, at odd offsets)
STORES = {"ssse3": ["store32"], "avx2": []}
# IR helpers of nvol.isa, not primitives: t_<isa>_prefix_xor (the shift/xor steps without PCLMUL)
HELPERS = {"ssse3": ["prefix_xor"], "avx2": []}
# AES-NI (nvol/aesni.py): two vectors to one, a u32 to a u32, two u64 to a vector
AES_VEC = ["aes_enc", "aes_enclast", "aes_dec", "aes_declast", "aes_imc", "clmul_00", "clmul_01", "clmul_10", "clmul_11"]


def _lane_names(isa):
    """Phase C's lane primitives (nvol/lanes.py) an ISA has: every immediate of every family.
    vperm128 and vconst32x8 need 256-bit vectors."""
    from nvol import lanes
    wide = ISAS[isa].bytes == 32
    vec = ["vadd32", "vmuludq", "unpacklo32", "unpackhi32", "unpacklo64", "unpackhi64"]
    vec += [f"{f}_{n}" for n in lanes.R32 for f in ("vshl32", "vshr32", "vrotl32")]
    vec += [f"{f}_{n}" for n in lanes.R64 for f in ("vshl64", "vshr64", "vrotr64")]
    vec += [f"{f}_{n}" for n in lanes.RBYTE for f in ("vbsl", "vbsr")]
    vec += [f"vshuf32_{i:02x}" for i in lanes.SHUF]
    if wide:
        vec += [f"vperm128_{i:02x}" for i in lanes.PERM]
        vec += [f"vperm64_{i:02x}" for i in lanes.SHUF]
    return vec


# the lane primitives: vector ones through _fn_vec, the u32 splat, the constants, and the
# scalar rotations, byte swaps and high multiply (once, in the SSSE3 and NEON lists)
LANES_VEC = {isa: _lane_names(isa) for isa in ("sse2", "ssse3", "avx2", "neon")}
LANES_CONST = {"sse2": ["vconst32x4"], "ssse3": ["vconst32x4"], "avx2": ["vconst32x4", "vconst32x8"],
               "neon": ["vconst32x4"]}


def _scalar_lane_names():
    from nvol import lanes
    return ([f"rot{d}32_{n}" for n in lanes.R32 for d in "lr"] + ["bswap32"],
            [f"rot{d}64_{n}" for n in lanes.R64 for d in "lr"] + ["bswap64"])


LANES_U32, LANES_U64 = _scalar_lane_names()
LANE_PRIMS = {n for v in LANES_VEC.values() for n in v} | {"vsplat32", "vconst32x4", "vconst32x8",
                                                          "mulhi64"} | set(LANES_U32) | set(LANES_U64)
# constant vectors: t_<isa>_vtable16 (the bytes of TABLE16, which ignore src)
CONSTS = {"ssse3": ["vtable16", "vtail3"], "avx2": ["vtable16", "vtail3"]}
# loads of fewer bytes than a vector: t_<isa>_load8v (from src + 3, the other lanes 0)
LOADS = {"ssse3": ["load8v"]}
TABLE16 = (0x20, 0x00, 0x7F, 0x80, 0xFF, 0x11, 0x71, 0x02, 0x64, 0x09, 0x0A, 0x70, 0xC3, 0x0D, 0x01, 0xFE)


def _fn_vec(isa, name):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    p = PRIMS[name]
    a = b.let("a", ir.prim("load_u", src))
    bb = b.let("b", ir.prim("load_u", src + V))
    r = b.let("r", ir.prim(name, *([a, bb][:len(p.params)])))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def _fn_scalar(isa, name):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    a = b.let("a", ir.prim("load_u", src))
    v = ir.prim(name, a)
    if v.ty is ir.BOOL:
        with b.if_(v):
            b.store64(out, 1)
        with b.else_():
            b.store64(out, 0)
    else:
        b.store64(out, v.cast(ir.U64))
    return b.build()


def _fn_scalar2(isa, name):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    a = b.let("a", ir.prim("load_u", src))
    bb = b.let("b", ir.prim("load_u", src + V))
    b.store64(out, ir.prim(name, a, bb).cast(ir.U64))
    return b.build()


def _fn_block(isa, name):
    """A 64-byte block mask: 64 / V vectors loaded from src, the u64 stored to out."""
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    vs = [b.let(f"v{k}", ir.prim("load_u", src + V * k if k else src)) for k in range(64 // V)]
    b.store64(out, ir.prim(name, *vs))
    return b.build()


def _fn_u64(isa, name, features=()):
    b = ir.Builder("_".join(("t", isa) + features + (name,)), ir.VOID, isa=isa, public=True,
                   features=features)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    b.store64(out, ir.prim(name, ir.prim("load64", src)).cast(ir.U64))
    return b.build()


def _fn_splat32(isa):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_vsplat32", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    r = b.let("r", ir.prim("vsplat32", ir.prim("load32u", src)))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def _fn_const(isa, name):
    """The constants come from the name: the same words every build."""
    V = ISAS[isa].bytes
    rng = random.Random(name)
    words = [rng.choice([0, 1, 0xFFFFFFFF, 0x80000000, rng.getrandbits(32)])
             for _ in range(8 if name == "vconst32x8" else 4)]
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    b.param("src", ir.PTR)
    out = b.param("out", ir.MPTR)
    r = b.let("r", ir.prim(name, *[ir.Const(w, ir.U32) for w in words]))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def _fn_u32(isa, name):
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    x = b.let("x", ir.prim("load32u", src))
    b.store64(out, ir.prim(name, x).cast(ir.U64))
    return b.build()


def _fn_u64x(isa, name):
    """A u64 primitive of a let-bound load (the C templates of the rotations repeat it)."""
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    x = b.let("x", ir.prim("load64", src))
    if name == "mulhi64":
        y = b.let("y", ir.prim("load64", src + 8))
        b.store64(out, ir.prim(name, x, y))
    else:
        b.store64(out, ir.prim(name, x))
    return b.build()


def _lane_functions(isa):
    fs = [_fn_vec(isa, n) for n in LANES_VEC[isa]]
    fs += [_fn_splat32(isa)] + [_fn_const(isa, n) for n in LANES_CONST[isa]]
    if isa in ("ssse3", "neon"):
        fs += [_fn_u32(isa, n) for n in LANES_U32] + [_fn_u64x(isa, n) for n in LANES_U64 + ["mulhi64"]]
    return fs


FLOAT_PRIMS = ("vaddf32", "vsubf32", "vmulf32", "vdivf32", "vcmpeqf32", "vcmpgtf32",
               "vaddf64", "vsubf64", "vmulf64", "vcvtf64f32x2", "vsqrtf32", "vminf32")


# i16 lanes (nvol/ints16.py): vector to vector, and the splat of a u32's low half
INT16_VEC = ("vadds16", "vsubs16", "vmulhrs16", "vmaddwd", "unpacklo16", "unpackhi16") + \
    tuple(f"vsra16_{n}" for n in range(1, 16))


# between f32 and integers, by i32 lanes (nvol/ints32.py); load16sx reads half a vector, from src + 3
INT32_VEC = ("vpacks32", "vcvti32f32", "vcvtf32i32", "vmaxf32")
INT32 = INT32_VEC + ("load16sx",)


def i32_operands(rng, prim, V) -> bytes:
    """2 V bytes for one of INT32: any f32 for the two that take them, those at the ends of i32 among them; i32 around the
    ends of i16, and around the ties of f32, for the others."""
    if prim in ("vcvtf32i32", "vmaxf32"):
        ends = [0x4EFF_FFFF, 0x4F00_0000, 0xCF00_0000, 0xCF00_0001, 0x4F80_0000, 0x7F80_0001, 0xFFBF_FFFF, 0x3EFF_FFFF, 0x3F7F_FFFF]
        words = [rng.choice(ends) if rng.random() < 0.3 else w for w in _f32_words(rng, V // 2)]
        for k in range(V // 4):                             # equal lanes: neither is greater
            if rng.random() < 0.1:
                words[V // 4 + k] = words[k]
    else:
        def one():
            r = rng.random()
            if r < 0.4:
                return rng.choice([-32769, -32768, -32767, 32766, 32767, 32768, 0, -1, -(1 << 31), (1 << 31) - 1])
            if r < 0.7:
                return ((rng.randrange(1 << 23, 1 << 24) * 2 + 1) << rng.randrange(6)) * rng.choice([-1, 1]) + rng.choice([-1, 0, 1])
            return rng.randrange(-(1 << 31), 1 << 31) >> rng.randrange(31)
        words = [one() & 0xFFFF_FFFF for _ in range(V // 2)]
    return b"".join(w.to_bytes(4, "little") for w in words)


def _fn_splat16(isa):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_vsplat16", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    r = b.let("r", ir.prim("vsplat16", ir.prim("load32u", src)))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def i16_operands(rng, n) -> bytes:
    """n i16 lanes: the extremes and their neighbours, small values, random ones; never a pair
    of -32768 in the same lane of the two operands (vmulhrs16's and vmaddwd's contracts)."""
    pick = lambda: rng.choice([-32768, -32767, -16384, -1, 0, 1, 16384, 32767]) if rng.random() < 0.3 \
        else rng.randint(-32768, 32767)
    a = [pick() for _ in range(n // 2)]
    b = [pick() for _ in range(n // 2)]
    b = [y if not (x == y == -32768) else -32767 for x, y in zip(a, b)]
    if rng.random() < 0.5:          # the pmaddwd wrap needs a pair of -32768 in each: keep one off
        b = [y if not (x == -32768 and y == -32768) else 7 for x, y in zip(a, b)]
    return b"".join((x & 0xFFFF).to_bytes(2, "little") for x in a + b)


def _fn_fused(isa):
    """a * b + c in f32 lanes: the rounded product, then the sum (never one fused operation)."""
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_muladd", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    x, y, z = (b.let(n, ir.prim("load_u", src + V * k if k else src)) for k, n in enumerate("xyz"))
    r = b.let("r", ir.prim("vaddf32", ir.prim("vmulf32", x, y), z))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


# the AES ISA of the architecture under test: AES-NI, or ARMv8 AES (nvol/isa.py)
AES_ISA = "neon_aes" if A64 else "aes"


def _aes_functions(isa):
    return [_fn_vec(isa, n) for n in AES_VEC] + [_fn_u32(isa, "aes_subword"), _fn_make64x2(isa)]


def _fn_make64x2(isa):
    """vmake64x2 of two loaded u64, stored back lane by lane."""
    b = ir.Builder(f"t_{isa}_vmake64x2", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    r = b.let("r", ir.prim("vmake64x2", ir.prim("load64", src), ir.prim("load64", src + 8)))
    b.store64(out, ir.prim("lane64_0", r))
    b.store64(out + 8, ir.prim("lane64_1", r))
    return b.build()


def _fn_make64x4():
    """vmake64x4 of four loaded u64 (AVX2), stored back lane by lane."""
    b = ir.Builder("t_avx2_vmake64x4", ir.VOID, isa="avx2", public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    r = b.let("r", ir.prim("vmake64x4", *[ir.prim("load64", src + 8 * k if k else src) for k in range(4)]))
    for k in range(4):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


# vmake64x2 outside the aes ISAs (BLAKE2s's message vectors) and vmake64x4 (AVX2)
MAKE = {"sse2": ["vmake64x2"], "ssse3": ["vmake64x2"], "avx2": ["vmake64x4"], "neon": ["vmake64x2"]}


def _make_functions(isa):
    return [_fn_make64x4() if n == "vmake64x4" else _fn_make64x2(isa) for n in MAKE[isa]]


def _fn_vtail3(isa):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_vtail3", ir.VOID, isa=isa, public=True)
    b.param("src", ir.PTR)
    out = b.param("out", ir.MPTR)
    r = b.let("r", ir.prim("vtail3", *[ir.lift(x, ir.U8) for x in (0xEF, 0xDF, 0xBF)]))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def _fn_load(isa, name):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    r = b.let("r", ir.prim(name, src + 3))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def _fn_vtable16(isa):
    V = ISAS[isa].bytes
    b = ir.Builder(f"t_{isa}_vtable16", ir.VOID, isa=isa, public=True)
    b.param("src", ir.PTR)
    out = b.param("out", ir.MPTR)
    r = b.let("r", ir.prim("vtable16", *[ir.lift(x, ir.U8) for x in TABLE16]))
    for k in range(V // 8):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


def _fn_prefix_xor(isa):
    b = ir.Builder(f"t_{isa}_prefix_xor", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    b.store64(out, prefix_xor(b, ISAS[isa], ir.prim("load64", src).cast(ir.U64)))
    return b.build()


def _fn_store32(isa):
    b = ir.Builder(f"t_{isa}_store32", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    b.store64(out, 0xFFFFFFFFFFFFFFFF)     # a store wider than 4 bytes would clear these
    b.store64(out + 8, 0xFFFFFFFFFFFFFFFF)
    b.store32(out + 1, ir.prim("load32u", src + 3))
    b.store32(out + 6, ir.prim("load32u", src) ^ 0x80000001)
    b.store32(out + 11, 0xDEADBEEF)
    return b.build()


def _fn_cpu(name):
    """out[0] = the runtime check `name` (1 or 0), from an AVX2 function."""
    b = ir.Builder(f"t_avx2_{name}", ir.VOID, isa="avx2", public=True)
    b.param("src", ir.PTR)
    out = b.param("out", ir.MPTR)
    with b.if_(ir.prim(name)):
        b.store64(out, 1)
    with b.else_():
        b.store64(out, 0)
    return b.build()


def _fn_half(name):
    b = ir.Builder(f"t_avx2_{name}", ir.VOID, isa="avx2", public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    r = b.let("r", ir.prim(name, src))
    for k in range(4):
        b.store64(out + 8 * k if k else out, ir.prim(f"lane64_{k}", r))
    return b.build()


# The folds of a load into the operation that reads it (nvol/asm/x86.py _fold_splats and _fold_halves, _mark_splats on
# SSE2; the C's join): t_avx2_fold_<case> and t_ssse3_fold_<case>, where a fold applies and where it would give another result. tests/test_asm_select.py says
# which is which, by the instructions
def _halves(b, src, out):
    """The two loads are operands of the join."""
    return ir.prim("vperm128_20", ir.prim("load_half_bcast", src + 3), ir.prim("load_half_bcast", src + 29))


def _halves_let(b, src, out):
    x, y = b.let("x", ir.prim("load_half_bcast", src + 48)), b.let("y", ir.prim("load_half_bcast", src))
    return ir.prim("vperm128_20", x, y)


def _halves_first_twice(b, src, out):
    """The first is read again, whole: loaded as 16 bytes, its upper half would be 0."""
    x = b.let("x", ir.prim("load_half_bcast", src + 5))
    return ir.prim("vxor", ir.prim("vperm128_20", x, ir.prim("load_half_bcast", src + 40)), x)


def _halves_second_twice(b, src, out):
    y = b.let("y", ir.prim("load_half_bcast", src + 5))
    return ir.prim("vxor", ir.prim("vperm128_20", ir.prim("load_half_bcast", src + 40), y), y)


def _halves_same(b, src, out):
    x = b.let("x", ir.prim("load_half_bcast", src + 7))
    return ir.prim("vperm128_20", x, x)


def _halves_crossed(b, src, out):
    """Another immediate: the second operand's half goes below."""
    return ir.prim("vperm128_02", ir.prim("load_half_bcast", src), ir.prim("load_half_bcast", src + 16))


def _halves_store(b, src, out):
    """The second half is overwritten between its load and the join."""
    b.store_vec(out, ir.prim("load_u", src))
    x, y = b.let("x", ir.prim("load_half_bcast", src + 32)), b.let("y", ir.prim("load_half_bcast", out + 8))
    b.store64(out + 8, 0x0123456789ABCDEF)
    return ir.prim("vperm128_20", x, y)


def _halves_store_first(b, src, out):
    b.store_vec(out, ir.prim("load_u", src))
    x, y = b.let("x", ir.prim("load_half_bcast", out + 8)), b.let("y", ir.prim("load_half_bcast", src + 32))
    b.store64(out + 8, 0x0123456789ABCDEF)
    return ir.prim("vperm128_20", x, y)


def _splat(b, src, out):
    return ir.prim("vsplat32", ir.prim("load32u", src + 5))


def _splat_twice(b, src, out):
    """The word is read again as a number."""
    x = b.let("x", ir.prim("load32u", src + 5))
    return ir.prim("vxor", ir.prim("vsplat32", x), ir.prim("vsplat32", x.wmul(3)))


def _splat_store(b, src, out):
    """The word is overwritten between its load and the splat."""
    b.store32(out, ir.prim("load32u", src))
    x = b.let("x", ir.prim("load32u", out))
    b.store32(out, 0x89ABCDEF)
    return ir.prim("vsplat32", x)


def _splat_moved(b, src, out):
    """The address goes on between the load and the splat."""
    p = b.var("p", src)
    x = b.let("x", ir.prim("load32u", p))
    b.set(p, p + 4)
    return ir.prim("vaddf32", ir.prim("vand", ir.prim("vsplat32", x), ir.prim("vsplat32", 0x3FFFFFFF)),
                   ir.prim("vand", ir.prim("load_u", p), ir.prim("vsplat32", 0x3FFFFFFF)))


def _splat_replaced(b, src, out):
    """The variable is loaded again before the splat reads it."""
    x = b.var("x", ir.prim("load32u", src))
    b.set(x, ir.prim("load32u", src + 8))
    return ir.prim("vsplat32", x)


def _splat_16(b, src, out):
    """A word of 16 bits: as one of 32, it would bring the next with it."""
    return ir.prim("vsplat32", ir.prim("load16u", src + 1))


def _vector_replaced(b, src, out):
    """The same of a vector, which the older fold (_fold_loads) puts in the vpxor."""
    x = b.var("x", ir.prim("load_u", src))
    b.set(x, ir.prim("load_u", src + 32))
    return ir.prim("vxor", ir.prim("vsplat32", 0x01020304), x)


FOLDS = {f.__name__[1:]: f for f in (_halves, _halves_let, _halves_first_twice, _halves_second_twice, _halves_same,
                                     _halves_crossed, _halves_store, _halves_store_first, _splat, _splat_twice,
                                     _splat_store, _splat_moved, _splat_replaced, _splat_16,
                                     _vector_replaced)}
SPLATS = [name for name in FOLDS if name.startswith("splat")]          # on SSSE3 too: SSE2's encodings, with the same fold


def _fn_fold(name, isa="avx2"):
    b = ir.Builder(f"t_{isa}_fold_{name}", ir.VOID, isa=isa, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    b.store_vec(out, b.let("r", FOLDS[name](b, src, out)))
    return b.build()


def _module():
    mod = ir.Module("prims")
    for isa, names in VEC_TO_VEC.items():
        mod.functions += [_fn_vec(isa, n) for n in names]
    for isa, names in VEC_TO_SCALAR.items():
        mod.functions += [_fn_scalar(isa, n) for n in names]
    for isa, names in VEC2_TO_SCALAR.items():
        mod.functions += [_fn_scalar2(isa, n) for n in names]
    for isa, names in BLOCK.items():
        mod.functions += [_fn_block(isa, n) for n in names]
    for isa, names in U64_TO_SCALAR.items():
        mod.functions += [_fn_u64(isa, n) for n in names]
    for isa, names in U32_TO_SCALAR.items():
        mod.functions += [_fn_u32(isa, n) for n in names]
    mod.functions += [_fn_u64("avx2", n, ("bmi1",)) for n in BMI1]
    mod.functions += [_fn_store32(isa) for isa, names in STORES.items() if names]
    mod.functions += [_fn_load(isa, n) for isa, names in LOADS.items() for n in names]
    mod.functions += [_fn_prefix_xor(isa) for isa, names in HELPERS.items() if names]
    mod.functions += [_fn_vtable16(isa) for isa, names in CONSTS.items() if names]
    mod.functions += [_fn_vtail3(isa) for isa, names in CONSTS.items() if "vtail3" in names]
    mod.functions.append(_fn_half("load_half_bcast"))
    mod.functions.append(_fn_cpu("cpu_avx2_pclmul_bmi1"))
    mod.functions += _aes_functions("aes")
    for isa in ("sse2", "ssse3", "avx2"):
        mod.functions += _lane_functions(isa) + _make_functions(isa)
        mod.functions += [_fn_vec(isa, n) for n in FLOAT_PRIMS]
        mod.functions += [_fn_vec(isa, n) for n in INT16_VEC] + [_fn_splat16(isa)]
        mod.functions += [_fn_vec(isa, n) for n in INT32_VEC] + [_fn_load(isa, "load16sx")]
    mod.functions += [_fn_fused(isa) for isa in ("sse2", "avx2")]
    mod.functions += [_fn_fold(name) for name in FOLDS] + [_fn_fold(name, "ssse3") for name in SPLATS]
    return mod


# the NEON primitives (NEON is the baseline of aarch64: every one runs)
NEON_VEC = ["cmpeq", "vor", "mask_or", "vand", "vxor", "vandnot", "vsub8", "vsubs8", "vmin8", "vshuffle", "shin1", "shin2",
            "shin3", "sad0", "vadd64", "vnib_hi", "msb_lanes"]
NEON_SCALAR = ["is_zero", "any_nonzero", "movemask", "lane64_0", "lane64_1", "hsum64"]


def neon_module():
    mod = ir.Module("prims")
    mod.functions += [_fn_vec("neon", n) for n in NEON_VEC]
    mod.functions += [_fn_scalar("neon", n) for n in NEON_SCALAR]
    mod.functions.append(_fn_block("neon", "bmask64x4"))
    mod.functions += [_fn_u64("neon", n) for n in ("popcnt64", "tzcnt64", "ctz64_lax", "blsr64", "rbit64", "lzcnt64")]
    mod.functions += [_fn_vtable16("neon"), _fn_vtail3("neon")]
    mod.functions.append(_fn_store32("neon"))
    mod.functions.append(_fn_prefix_xor("neon"))
    mod.functions += _lane_functions("neon")
    mod.functions += [_fn_vec("neon", n) for n in FLOAT_PRIMS]
    mod.functions.append(_fn_fused("neon"))
    mod.functions += [_fn_vec("neon", n) for n in INT16_VEC]
    mod.functions.append(_fn_splat16("neon"))
    mod.functions += [_fn_vec("neon", n) for n in INT32_VEC] + [_fn_load("neon", "load16sx")]
    mod.functions += _aes_functions("neon_aes")      # ARMv8 AES and PMULL (PENDING C5b)
    mod.functions += _make_functions("neon")
    return mod


# u32 -> usize on NEON too (first/last_offset need a nonzero input): not in neon_module, whose
# assembly cases (test_asm) draw no nonzero inputs
NEON_U32 = ["first_offset", "last_offset", "popcnt"]


def a64_module():
    """What test_prims compiles under NVOL_ARCH=aarch64: the NEON functions and the u32 ones."""
    mod = neon_module()
    mod.functions += [_fn_u32("neon", n) for n in NEON_U32]
    mod.arch = "aarch64"
    return mod



# prims_cpu_has("avx2"): the compiler's own CPU check, built into the test library
CPU_C = """#include <string.h>
#ifdef _WIN32
__declspec(dllexport)
#endif
int prims_cpu_has(const char *isa) {
    __builtin_cpu_init();
    if (!strcmp(isa, "sse2")) return 1;      /* the x86-64 baseline */
    if (!strcmp(isa, "ssse3")) return __builtin_cpu_supports("ssse3");
    if (!strcmp(isa, "sse42")) return __builtin_cpu_supports("sse4.2");
    if (!strcmp(isa, "avx2")) return __builtin_cpu_supports("avx2");
    if (!strcmp(isa, "pclmul")) return __builtin_cpu_supports("pclmul");
    if (!strcmp(isa, "aes"))                 /* AES-NI, PCLMULQDQ, SSSE3: nvol/isa.py AES */
        return __builtin_cpu_supports("aes") && __builtin_cpu_supports("pclmul") && __builtin_cpu_supports("ssse3");
    if (!strcmp(isa, "bmi1")) return __builtin_cpu_supports("bmi");
    return 0;
}
"""
CPU_C_A64 = """#include <string.h>
#include <sys/auxv.h>
int prims_cpu_has(const char *isa) {
    if (!strcmp(isa, "neon")) return 1;      /* the aarch64 baseline */
    if (!strcmp(isa, "neon_aes")) {          /* HWCAP_AES, HWCAP_PMULL: nvol/isa.py NEON_AES */
        unsigned long h = getauxval(AT_HWCAP);
        return (h & (1ul << 3)) && (h & (1ul << 4));
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    mod = a64_module() if A64 else _module()
    mod.functions.append(_fn_shl8())
    d = tmp_path_factory.mktemp("prims")
    for name, text in c_backend.generate(mod, "c").items():
        (d / name).write_text(text, encoding="utf-8")
    # what this CPU runs, asked of the compiler's own check (the test runs the lowerings
    # natively, so an ISA the CPU lacks is skipped, not failed)
    (d / "cpu.c").write_text(CPU_C_A64 if A64 else CPU_C, encoding="utf-8")
    cc = A64_CC + ["-fuse-ld=lld"] if A64 else [_cc()]
    if not cc[0]:
        pytest.skip("no C compiler")
    lib = d / ("prims.dll" if sys.platform == "win32" else "libprims.so")
    # undefined behaviour traps (no runtime needed): a lowering that overflows a signed type
    # (hsum64 added signed long long, audit A29) crashes the test instead of passing by luck
    cmd = cc + ["-O1", "-std=c99", "-fsanitize=undefined", "-fsanitize-trap=undefined", "-shared", "-DNVOL_BUILD_DLL", "-o", str(lib), str(d / "nvol.c"), str(d / "cpu.c")]
    cmd.insert(len(cc), "-static" if sys.platform == "win32" else "-fPIC")
    subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(str(lib))
    lib.prims_cpu_has.argtypes = [ctypes.c_char_p]
    return mod, lib


def _fn_shl8():
    """out = u64(x << n) for a u8 x (src[0]) and n = src[1] & 7."""
    b = ir.Builder("t_shl8", ir.VOID, public=True)
    src, out = b.param("src", ir.PTR), b.param("out", ir.MPTR)
    x = b.let("x", src.load8())
    n = b.let("n", (src + 1).load8() & 7)
    b.store64(out, (x << n).cast(ir.U64))
    return b.build()


def test_u8_shl(built):
    """Audit A28: C promoted a u8 shift to int and kept the bits the IR drops (0xFF << 4:
    IR 0xF0, C 0xFF0)."""
    mod, lib = built
    f = lib.t_shl8
    f.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    f.restype = None
    for x in (0x01, 0x0F, 0x80, 0xFF):
        for n in range(8):
            out = (ctypes.c_uint8 * 8)()
            f(bytes([x, n]), ctypes.addressof(out))
            mem = Memory(bytes([x, n]), 0x1000)
            mem.add(bytes(8), 0x9000)
            Interpreter(mod, mem).call("t_shl8", [0x1000, 0x9000])
            assert bytes(out) == mem.region(0x9000), (x, n, bytes(out).hex())


def test_mask_preconditions_enforced():
    """Audit A30: every primitive whose contract is `mask != 0` refuses 0 in its reference
    (last_offset64 returned -1, so the interpreter passed what C runs as UB)."""
    class C:
        nbytes = 16
    names = [p.name for p in PRIMS.values() if p.pre == "mask != 0"]
    assert "last_offset64" in names and len(names) >= 4, names
    for name in names:
        with pytest.raises(AssertionError, match="non-zero"):
            PRIMS[name].ref(C, 0)


def _skip_unless(lib, isa):
    if not lib.prims_cpu_has(isa.encode()):
        pytest.skip(f"this CPU has no {isa}")


# primitives whose contract only admits compare masks (lanes 0x00 / 0xFF)
MASK_ONLY = {"mask_or", "any_nonzero", "bmask64x2", "bmask64x4"}


def _masks(rng, n):
    p = rng.choice([0.0, 0.02, 0.5])
    return bytes(0xFF if rng.random() < p else 0 for _ in range(n))


def _vectors(rng, n):
    kinds = [lambda: rng.randrange(256), lambda: rng.choice([0, 0x0F, 0x80, 0xFF, 0x7F]),
             lambda: rng.randrange(16), lambda: rng.randrange(16) | 0x80 * (rng.random() < 0.2)]
    k = rng.choice(kinds)
    return bytes(k() for _ in range(n))


def _set16_operands(rng):
    """A pcmpistri member list (members, then zeros from a random point; sometimes all 16
    lanes) and a text vector of members, other bytes and an occasional 0."""
    members = rng.sample(range(1, 256), rng.randrange(1, 17))
    s = bytes(members) + bytes(16 - len(members))
    p = rng.choice([0.0, 0.5, 0.9, 1.0])
    others = [c for c in range(256) if c not in members]
    x = bytes(rng.choice(members) if rng.random() < p else (0 if rng.random() < 0.1 else rng.choice(others))
              for _ in range(16))
    return s + x


@pytest.mark.parametrize("isa", ["sse42"])
def test_two_operand_lowerings(built, isa):
    mod, lib = built
    _skip_unless(lib, isa)
    rng = random.Random(23)
    for name in VEC2_TO_SCALAR[isa]:
        f = mod.fn(f"t_{isa}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(2000):
            src = _set16_operands(rng)
            out = (ctypes.c_uint8 * 8)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(8), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            assert bytes(out) == mem.region(0x9000), (isa, name, src.hex(), bytes(out).hex())


@pytest.mark.parametrize("isa", ["neon"] if A64 else ["ssse3", "sse42", "avx2"])
def test_lowerings_match_reference(built, isa):
    mod, lib = built
    _skip_unless(lib, isa)
    rng = random.Random(11)
    V = ISAS[isa].bytes
    if isa == "neon":
        names = NEON_VEC + NEON_SCALAR + ["bmask64x4", "popcnt64", "tzcnt64", "ctz64_lax", "blsr64", "rbit64", "lzcnt64", "vtable16", "vtail3",
                                          "store32", "prefix_xor"] + NEON_U32
    else:
        names = [n for d in (VEC_TO_VEC, VEC_TO_SCALAR, BLOCK, U64_TO_SCALAR, U32_TO_SCALAR, STORES, HELPERS, CONSTS, LOADS)
                 for n in d.get(isa, [])] + \
            {"avx2": ["load_half_bcast"] + [f"fold_{n}" for n in FOLDS], "ssse3": [f"fold_{n}" for n in SPLATS]}.get(isa, [])
    for name in names:
        f = mod.fn(f"t_{isa}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(300):
            n = 64 if name.startswith("bmask64") else 2 * V
            src = _masks(rng, n) if name in MASK_ONLY else _vectors(rng, n)
            if name in ZERO_CASE and rng.random() < 0.3:
                src = bytes(2 * V)
            if name in NONZERO:
                src = bytes([src[0] | 1 << rng.randrange(8)]) + src[1:] if rng.random() < 0.5 else \
                    src[:3] + bytes([src[3] | 0x80]) + src[4:]
            out = (ctypes.c_uint8 * V)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(V), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            want = mem.region(0x9000)
            assert bytes(out) == want, (isa, name, src.hex(), bytes(out).hex(), want.hex())



def test_aes_lowerings(built):
    """The AES-NI primitives against their reference (the S-box and MixColumns of
    nvol/oracle_crypto.py), on random operands and FIPS 197 C.1's first round."""
    mod, lib = built
    _skip_unless(lib, AES_ISA)
    rng = random.Random(51)
    fips = bytes.fromhex("00102030405060708090a0b0c0d0e0f0" "d6aa74fdd2af72fadaa678f1d6ab76fe")
    for name in AES_VEC + ["aes_subword", "vmake64x2"]:
        f = mod.fn(f"t_{AES_ISA}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for k in range(300):
            src = fips if k == 0 else bytes(rng.getrandbits(8) for _ in range(32))
            out = (ctypes.c_uint8 * 16)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(16), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            want = mem.region(0x9000)
            got = bytes(out)[:8] if name == "aes_subword" else bytes(out)
            assert got == want[:len(got)], (name, src.hex(), got.hex(), want.hex())
    # FIPS 197 C.1, round 1: SubBytes, ShiftRows, MixColumns of the input xor the first key,
    # then the second round key
    out = (ctypes.c_uint8 * 16)()
    getattr(lib, f"t_{AES_ISA}_aes_enc")(bytes.fromhex("00102030405060708090a0b0c0d0e0f0" "d6aa74fdd2af72fadaa678f1d6ab76fe"),
                      ctypes.addressof(out))
    assert bytes(out).hex() == "89d810e8855ace682d1843d8cb128fe4"


def test_make_lowerings(built):
    """vmake64x2 on the 128-bit ISAs and vmake64x4 on AVX2 against the interpreter."""
    mod, lib = built
    rng = random.Random(64)
    names = [f.name for f in mod.functions if f.name.endswith(("_vmake64x2", "_vmake64x4"))
             and not f.name.startswith(("t_aes_", "t_neon_aes_"))]
    assert names
    for name in names:
        isa = mod.fn(name).isa
        if not lib.prims_cpu_has(isa.encode()):
            continue
        cfn = getattr(lib, name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(100):
            src = bytes(rng.getrandbits(8) for _ in range(32))
            out = (ctypes.c_uint8 * 32)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(32), 0x9000)
            Interpreter(mod, mem).call(name, [0x1000, 0x9000])
            assert bytes(out) == mem.region(0x9000), (name, src.hex())


def test_cpu_avx2_pclmul_bmi1(built):
    """The generated check agrees with the compiler's: AVX2, PCLMULQDQ and BMI1."""
    mod, lib = built
    _skip_unless(lib, "avx2")
    cfn = lib.t_avx2_cpu_avx2_pclmul_bmi1
    cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    cfn.restype = None
    out = (ctypes.c_uint8 * 8)()
    cfn(bytes(8), ctypes.addressof(out))
    assert out[0] == (bool(lib.prims_cpu_has(b"avx2")) and bool(lib.prims_cpu_has(b"pclmul"))
                      and bool(lib.prims_cpu_has(b"bmi1")))


if not A64:     # x86-64 only; not a skip, which the verify counts as a failure
    def test_bmi1_lowerings(built):
        """tzcnt64, ctz64_lax and blsr64 in a function with BMI1, 0 and one-bit values included."""
        mod, lib = built
        _skip_unless(lib, "bmi1")
        rng = random.Random(23)
        for name in BMI1:
            f = mod.fn(f"t_avx2_bmi1_{name}")
            cfn = getattr(lib, f.name)
            cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
            cfn.restype = None
            for x in [0, 1, 1 << 63, (1 << 64) - 1] + [1 << rng.randrange(64) for _ in range(20)] \
                    + [rng.getrandbits(64) for _ in range(200)]:
                out = (ctypes.c_uint8 * 8)()
                cfn(x.to_bytes(8, "little"), ctypes.addressof(out))
                mem = Memory(x.to_bytes(8, "little"), 0x1000)
                mem.add(bytes(8), 0x9000)
                Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
                assert bytes(out) == mem.region(0x9000), (name, hex(x), bytes(out).hex())


def test_prefix_xor_reference():
    """prefix_xor64's semantics is the low half of the carry-less product with all ones, and
    the shift/xor steps of nvol.isa.prefix_xor (SSSE3 and NEON) compute it."""
    from nvol.primitives import _prefix_xor64
    M = (1 << 64) - 1
    rng = random.Random(34)
    xs = [0, M, 1, 1 << 63, 0x8000000000000001, 0x5555555555555555] + [rng.getrandbits(64) for _ in range(200)]
    for x in xs:
        clmul = 0
        for i in range(64):
            if x >> i & 1:
                clmul ^= (M << i) & M
        assert _prefix_xor64(None, x) == clmul, hex(x)
    for isa in ("ssse3", "neon"):
        mod = ir.Module("px")
        mod.arch = ISAS[isa].arch
        mod.functions.append(_fn_prefix_xor(isa))
        for x in xs[:40]:
            mem = Memory(x.to_bytes(8, "little"), 0x1000)
            mem.add(bytes(8), 0x9000)
            Interpreter(mod, mem).call(f"t_{isa}_prefix_xor", [0x1000, 0x9000])
            assert int.from_bytes(mem.region(0x9000), "little") == _prefix_xor64(None, x), (isa, hex(x))
    b = ir.Builder("t", ir.U64, isa="avx2")
    assert prefix_xor(b, ISAS["avx2"], b.param("x", ir.U64)).name == "prefix_xor64"


def _placed(src, off):
    """src copied `off` bytes past a 64-byte boundary: the alignment is a test input, not
    wherever Python put the bytes (docs/TOOLCHAINS.md T17 faulted only off 32 bytes)."""
    buf = (ctypes.c_uint8 * (len(src) + 128))()
    a = (ctypes.addressof(buf) + 63) & ~63
    ctypes.memmove(a + off, src, len(src))
    return buf, a + off


@pytest.mark.parametrize("isa", ["neon"] if A64 else ["sse2", "ssse3", "avx2"])
def test_lane_lowerings(built, isa):
    """Phase C's lane primitives (nvol/lanes.py), every immediate of every family, against
    their reference: 12 random operands each (the families share one template per immediate)."""
    mod, lib = built
    _skip_unless(lib, isa)
    rng = random.Random(41)
    V = ISAS[isa].bytes
    fs = [f for f in mod.functions if f.name.startswith(f"t_{isa}_") and
          f.name.split("_", 2)[2] in LANE_PRIMS]
    assert len(fs) > 500, len(fs)
    for f in fs:
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cfn.restype = None
        for k in range(12):
            src = bytes(rng.getrandbits(8) for _ in range(2 * V)) if rng.random() < 0.7 else _vectors(rng, 2 * V)
            out = (ctypes.c_uint8 * V)()
            keep, at = _placed(src, (0, 1, 16, 31)[k % 4])
            cfn(at, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(V), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            want = mem.region(0x9000)
            assert bytes(out) == want, (f.name, src.hex(), bytes(out).hex(), want.hex())


def test_lane_reference():
    """The lane primitives' reference semantics against plain integer arithmetic."""
    from nvol import lanes
    from nvol.primitives import PRIMS

    class C:
        nbytes = 32
    rng = random.Random(42)
    for _ in range(50):
        a, b = bytes(rng.getrandbits(8) for _ in range(32)), bytes(rng.getrandbits(8) for _ in range(32))
        w = lambda v, s: [int.from_bytes(v[i:i + s], "little") for i in range(0, 32, s)]
        r = lambda n, *x: bytes(PRIMS[n].ref(C, *x))
        assert w(r("vrotl32_7", a), 4) == [((x << 7) | (x >> 25)) & 0xFFFFFFFF for x in w(a, 4)]
        assert w(r("vrotr64_63", a), 8) == [((x >> 63) | (x << 1)) & (2**64 - 1) for x in w(a, 8)]
        assert w(r("vmuludq", a, b), 8) == [x * y for x, y in zip(w(a, 4)[::2], w(b, 4)[::2])]
        assert r("vshuf32_e4", a) == a                       # 0xE4 = 3 2 1 0: identity
        assert r("vshuf32_1b", a) == b"".join(a[16 * h:16 * h + 16][4 * (3 - j):4 * (4 - j)]
                                              for h in range(2) for j in range(4))
        assert r("vperm128_20", a, b) == a[:16] + b[:16]
        assert r("vperm128_31", a, b) == a[16:] + b[16:]
        assert r("vperm128_08", a, b) == bytes(16) + a[:16]
        assert r("vbsl_4", a)[:4] == bytes(4) and r("vbsl_4", a)[4:16] == a[:12]
        assert r("unpacklo32", a, b)[:16] == a[0:4] + b[0:4] + a[4:8] + b[4:8]
    assert lanes.rotl32_bytes(8)[:4] == [3, 0, 1, 2]
    assert lanes.rotr64_bytes(16)[:8] == [2, 3, 4, 5, 6, 7, 0, 1]


# ---- f32 lanes (nvol/floats.py) ----

F32_SPECIAL = [0x0000_0000, 0x8000_0000, 0x3F80_0000, 0xBF80_0000, 0x7F80_0000, 0xFF80_0000,
               0x7FC0_0000, 0xFFC0_0001, 0x7F7F_FFFF, 0xFF7F_FFFF, 0x0000_0001, 0x8000_0001,
               0x007F_FFFF, 0x0080_0000, 0x3F80_0001, 0x3380_0000, 0x4B80_0000, 0x2000_0000]


def _f32_words(rng, n):
    """n f32 bit patterns: special values, random bits, values near each other (cancellation)
    and around 1 (rounding ties)."""
    out = []
    for _ in range(n):
        k = rng.random()
        if k < 0.3:
            out.append(rng.choice(F32_SPECIAL))
        elif k < 0.6:
            out.append(rng.getrandbits(32))
        elif k < 0.8:
            out.append((0x3F80_0000 + rng.randrange(-64, 64)) | (rng.getrandbits(1) << 31))
        else:
            out.append(rng.randrange(0x3000_0000, 0x5000_0000) | (rng.getrandbits(1) << 31))
    return out


def finite_f32(rng, n) -> bytes:
    """n f32 of _f32_words with no NaN or infinity, as bytes: finite operands never make a NaN
    (+, - and * of finite values overflow to infinity at most; 0 / 0 does, and float_operands keeps
    it out), so a backend's bytes equal the reference's (tests/test_asm.py)."""
    out = [w for w in _f32_words(rng, 2 * n) if (w & 0x7F80_0000) != 0x7F80_0000][:n]
    while len(out) < n:
        out.append(rng.choice([0, 0x8000_0000, 0x3F80_0000, 0x0000_0001]))
    return b"".join(w.to_bytes(4, "little") for w in out)


def float_operands(rng, prim, V) -> bytes:
    """The source of t_<isa>_<prim>: finite operands, some lanes equal in both (a comparison's
    other answer), no 0 / 0, no root of a negative, and no least of two zeros of unlike sign."""
    src = _words(finite_f32(rng, (3 if prim == "muladd" else 2) * V // 4))
    n = V // 4
    for k in range(n):
        if prim != "muladd" and rng.random() < 0.2:
            src[n + k] = src[k] ^ (rng.getrandbits(1) << 31 if src[k] & 0x7FFF_FFFF == 0 else 0)
        if prim == "vdivf32" and not (src[k] | src[n + k]) & 0x7FFF_FFFF:
            src[k] |= 0x3F80_0000
        if prim == "vsqrtf32" and src[k] != 0x8000_0000:
            src[k] &= 0x7FFF_FFFF
        if prim == "vminf32" and not (src[k] | src[n + k]) & 0x7FFF_FFFF:
            src[n + k] = src[k]
    return b"".join(w.to_bytes(4, "little") for w in src)


def _canon(words):
    from nvol.floats import QNAN, is_nan
    return [QNAN if is_nan(w) else w for w in words]


def _canon64(bs):
    """The f64 lanes of bs, every NaN the same."""
    qs = [int.from_bytes(bs[i:i + 8], "little") for i in range(0, len(bs), 8)]
    return ["nan" if q & 0x7FF0_0000_0000_0000 == 0x7FF0_0000_0000_0000 and q & 0xF_FFFF_FFFF_FFFF else q for q in qs]


def _words(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


def test_float_reference():
    """The reference of vaddf32, vsubf32, vmulf32, vdivf32, the comparisons, vsqrtf32 and vminf32: IEEE binary32
    rounding, signed zeros, subnormals, overflow, division by zero and NaN, on values whose
    results are known."""
    from nvol.floats import f32_cmp, f32_min, f32_op, f32_sqrt, from_f32, is_nan, to_f32
    one, half_ulp = 0x3F80_0000, 0x3380_0000              # 1.0, 2^-24
    assert f32_op("add", one, half_ulp) == one             # 1 + 2^-24: a tie, to even (1.0)
    assert f32_op("add", 0x3F80_0001, half_ulp) == 0x3F80_0002   # a tie, to even (up)
    assert f32_op("add", 0x0000_0000, 0x8000_0000) == 0x0000_0000   # +0 + -0 = +0
    assert f32_op("add", 0x8000_0000, 0x8000_0000) == 0x8000_0000   # -0 + -0 = -0
    assert f32_op("sub", 0x8000_0000, 0x0000_0000) == 0x8000_0000   # -0 - +0 = -0
    assert f32_op("sub", one, one) == 0                    # x - x = +0
    assert f32_op("mul", 0x8000_0000, one) == 0x8000_0000
    assert f32_op("mul", 0x0080_0000, 0x3F00_0000) == 0x0040_0000   # FLT_MIN / 2: subnormal
    assert f32_op("mul", 0x0000_0001, 0x3F00_0000) == 0       # 2^-150: a tie, to even (0)
    assert f32_op("mul", 0x0000_0003, 0x3F00_0000) == 0x0000_0002   # 1.5 ulp: to even (2)
    assert f32_op("add", 0x7F7F_FFFF, 0x7F7F_FFFF) == 0x7F80_0000   # overflow: inf
    assert f32_op("mul", 0xFF7F_FFFF, 0x4000_0000) == 0xFF80_0000
    assert f32_op("add", 0x7F7F_FFFF, 0x7300_0000) == 0x7F80_0000   # half an ulp of odd FLT_MAX: inf
    assert f32_op("add", 0x7F7F_FFFF, 0x7280_0000) == 0x7F7F_FFFF   # a quarter: stays
    assert is_nan(f32_op("sub", 0x7F80_0000, 0x7F80_0000))          # inf - inf
    assert is_nan(f32_op("mul", 0x7F80_0000, 0))                   # inf * 0
    assert is_nan(f32_op("add", 0x7FC0_0000, one))
    assert f32_op("div", one, 0x4040_0000) == 0x3EAA_AAAB            # 1 / 3 rounds up
    assert f32_op("div", 0x4000_0000, 0x4040_0000) == 0x3F2A_AAAB    # 2 / 3 too
    assert f32_op("div", 0x0080_0000, 0x4000_0000) == 0x0040_0000    # FLT_MIN / 2: subnormal
    assert f32_op("div", one, 0) == 0x7F80_0000 and f32_op("div", one, 0x8000_0000) == 0xFF80_0000
    assert f32_op("div", 0xBF80_0000, 0) == 0xFF80_0000 and f32_op("div", 0x8000_0000, one) == 0x8000_0000
    assert f32_op("div", 0x7F7F_FFFF, 0x3F00_0000) == 0x7F80_0000    # overflow: inf
    assert is_nan(f32_op("div", 0, 0)) and is_nan(f32_op("div", 0x7FC0_0000, 0))
    assert is_nan(f32_op("div", 0x7F80_0000, 0xFF80_0000))           # inf / inf
    ones = 0xFFFF_FFFF
    assert f32_cmp("eq", 0, 0x8000_0000) == ones and f32_cmp("gt", 0, 0x8000_0000) == 0   # -0 == +0
    assert f32_cmp("eq", 0x7FC0_0000, 0x7FC0_0000) == 0 and f32_cmp("gt", 0x7FC0_0000, one) == 0
    assert f32_cmp("gt", 1, 0) == ones and f32_cmp("gt", 0, 1) == 0  # the smallest subnormal
    assert f32_cmp("gt", 0x7F80_0000, 0x7F7F_FFFF) == ones and f32_cmp("gt", one, one) == 0
    assert f32_sqrt(0x4000_0000) == 0x3FB5_04F3 and f32_sqrt(0x4110_0000) == 0x4040_0000      # sqrt 2, sqrt 9 = 3
    assert f32_sqrt(0x3F7F_FFFF) == 0x3F7F_FFFF                      # 1 - 2^-24 -> 1 - 2^-25 - ..., under the tie
    assert f32_sqrt(0) == 0 and f32_sqrt(0x8000_0000) == 0x8000_0000    # that of -0 is -0
    assert f32_sqrt(1) == 0x1A35_04F3 and f32_sqrt(0x7F80_0000) == 0x7F80_0000    # 2^-149 -> sqrt 2 x 2^-75
    assert is_nan(f32_sqrt(0xBF80_0000)) and is_nan(f32_sqrt(0x8000_0001)) and is_nan(f32_sqrt(0x7FC0_0000))
    minus = 0x8000_0000
    for other in (False, True):                                      # specified: `other` changes nothing
        assert f32_min(one, 0x4000_0000, other) == f32_min(0x4000_0000, one, other) == one
        assert f32_min(one | minus, 1, other) == f32_min(1, one | minus, other) == one | minus
        assert f32_min(0, 0, other) == 0 and f32_min(minus, minus, other) == minus
        assert f32_min(0xFF80_0000, 0x7F80_0000, other) == 0xFF80_0000 and f32_min(0, 1, other) == 0
        assert is_nan(f32_min(one, 0x7FC0_0000, other)) and is_nan(f32_min(0x7FC0_0000, 0x7FC0_0000, other))
    assert f32_min(0, minus) == minus and f32_min(0, minus, True) == 0                 # not specified: either
    assert f32_min(0x7FC0_0000, one) == one and is_nan(f32_min(0x7FC0_0000, one, True))
    # the f64 lanes, and their narrowing: one rounding, to even, overflow to infinity
    d = lambda *xs: struct.pack(f"<{len(xs)}d", *xs)

    class C:
        nbytes = 16
    r = lambda n, a, b: bytes(PRIMS[n].ref(C, tuple(a), tuple(b)))
    assert r("vaddf64", d(1, -0.0), d(2.0 ** -53, -0.0)) == d(1, -0.0)             # a tie, to even
    assert r("vsubf64", d(1, 0.0), d(1, 0.0)) == d(0.0, 0.0) and r("vmulf64", d(3, 1e300), d(-0.0, 1e300)) == d(-0.0, float("inf"))
    assert r("vcvtf64f32x2", d(1 + 2.0 ** -24, 1e39), d(1 + 3 * 2.0 ** -24, -0.0)) == struct.pack("<4f", 1, 1 + 2.0 ** -22, float("inf"), -0.0)
    # a product of two f32 is exact in f64: its one rounding to f32 is the only one
    a = 0x3F80_0800                                        # (1 + 2^-12)^2 = 1 + 2^-11 + 2^-24:
    assert f32_op("mul", a, a) == from_f32(to_f32(a) * to_f32(a)) == 0x3F80_1000   # a tie, to even


@pytest.mark.parametrize("isa", ["sse2", "ssse3", "avx2"])
def test_float_lowerings(built, isa):
    """The f32 lanes' C lowerings against their reference, bit for bit (a NaN lane only as a
    NaN): special values, random bits, cancellation and ties."""
    mod, lib = built
    _skip_unless(lib, isa)
    rng = random.Random(57)
    V = ISAS[isa].bytes
    for name in FLOAT_PRIMS:
        f = mod.fn(f"t_{isa}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(400):
            src = b"".join(w.to_bytes(4, "little") for w in _f32_words(rng, 2 * V // 4))
            out = (ctypes.c_uint8 * V)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(V), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            canon = _canon64 if name in ("vaddf64", "vsubf64", "vmulf64") else lambda bs: _canon(_words(bs))
            got, want = canon(bytes(out)), canon(mem.region(0x9000))
            if name == "vminf32":           # where the result is not specified, the other answer will do
                Interpreter(mod, mem, {"min_other": True}).call(f.name, [0x1000, 0x9000])
                want = [g if g == y else x for g, x, y in zip(got, want, canon(mem.region(0x9000)))]
            assert got == want, (f.name, src.hex(), bytes(out).hex(), mem.region(0x9000).hex())


@pytest.mark.parametrize("isa", ["neon"] if A64 else ["sse2", "ssse3", "avx2"])
def test_root_and_least(built, isa):
    """vsqrtf32 and vminf32 in C on every ISA, NEON included, in the lanes a kernel leans on: a NaN in the
    second operand of the least gives a NaN, one in the first either operand, and so do two zeros of unlike
    sign; the root of any f32 that is not negative is the correctly rounded one, and of a negative a NaN."""
    from nvol.floats import f32_min, f32_sqrt, is_nan
    mod, lib = built
    _skip_unless(lib, isa)
    rng, V = random.Random(58), ISAS[isa].bytes

    def run(name, words):
        cfn, out = getattr(lib, f"t_{isa}_{name}"), (ctypes.c_uint8 * V)()
        cfn.argtypes, cfn.restype = [ctypes.c_char_p, ctypes.c_void_p], None
        cfn(b"".join(w.to_bytes(4, "little") for w in words), ctypes.addressof(out))
        return _canon(_words(bytes(out)))
    some = [0, 0x8000_0000, 0x7FC0_0000, 0xFFC0_0001, 0x3F80_0000, 0xBF80_0000, 0x7F80_0000, 0xFF80_0000, 1, 0x8000_0001]
    pairs = [(a, b) for a in some for b in some]
    lanes = V // 4
    for k in range(0, len(pairs) - lanes + 1):
        a, b = zip(*pairs[k:k + lanes])
        for x, y, got in zip(a, b, run("vminf32", a + b)):
            assert got in _canon([f32_min(x, y), f32_min(x, y, True)]), (hex(x), hex(y), hex(got))
            assert not is_nan(y) or is_nan(got), (hex(x), hex(y), hex(got))
    for _ in range(2000):
        a = _f32_words(rng, lanes)
        assert run("vsqrtf32", a + a) == _canon([f32_sqrt(x) for x in a]), [hex(x) for x in a]


def test_float_no_contraction(tmp_path):
    """a * b + c stays two roundings in the C, even where the target has FMA and the compiler
    fuses by default (GCC, -ffp-contract=fast): (1 + 2^-12)^2 rounds to 1 + 2^-11 (a tie, to
    even), so minus that it is 0; fused, it would be 2^-24."""
    import nvol.backends.c as cb
    mod = ir.Module("fused")
    mod.functions += [_fn_fused("sse2"), _fn_fused("avx2")]
    for name, text in cb.generate(mod, "c").items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "cpu.c").write_text(CPU_C, encoding="utf-8")
    cc = _cc()
    if not cc:
        pytest.skip("no C compiler")
    lib = tmp_path / ("fused.dll" if sys.platform == "win32" else "libfused.so")
    # -mfma: every function may fuse; -O2 and GNU C (ISO C modes turn GCC's contraction off)
    # so that it would
    cmd = [cc, "-O2", "-mfma", "-std=gnu99", "-shared", "-DNVOL_BUILD_DLL", "-o", str(lib),
           str(tmp_path / "nvol.c"), str(tmp_path / "cpu.c")]
    cmd.insert(1, "-static" if sys.platform == "win32" else "-fPIC")
    subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(str(lib))
    lib.prims_cpu_has.argtypes = [ctypes.c_char_p]
    from nvol.floats import f32_op
    a, c = 0x3F80_0800, 0xBF80_1000                        # 1 + 2^-12, -(1 + 2^-11)
    assert f32_op("add", f32_op("mul", a, a), c) == 0
    for isa in ("sse2", "avx2"):
        if not lib.prims_cpu_has(isa.encode()):
            continue
        V = ISAS[isa].bytes
        src = b"".join(w.to_bytes(4, "little") * (V // 4) for w in (a, a, c))
        out = (ctypes.c_uint8 * V)()
        cfn = getattr(lib, f"t_{isa}_muladd")
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn(src, ctypes.addressof(out))
        assert bytes(out) == bytes(V), (isa, bytes(out).hex())


# ---- i16 lanes (nvol/ints16.py) ----

def test_int16_reference():
    """The i16 lanes' semantics: saturation, pmulhrsw's rounding (and its SSE2 emulation, for
    every pair on a grid of the range), pmaddwd and the arithmetic shift."""
    from nvol.ints16 import mulhrs

    class C:
        nbytes = 16
    r = lambda n, *x: bytes(PRIMS[n].ref(C, *x))
    w = lambda v: [int.from_bytes(v[i:i + 2], "little", signed=True) for i in range(0, 16, 2)]
    v = lambda xs: b"".join((x & 0xFFFF).to_bytes(2, "little") for x in xs)
    assert w(r("vadds16", v([32767, -32768, 100] + [0] * 5), v([1, -1, -50] + [0] * 5)))[:3] == [32767, -32768, 50]
    assert w(r("vsubs16", v([-32768, 32767] + [0] * 6), v([1, -1] + [0] * 6)))[:2] == [-32768, 32767]
    assert mulhrs(16384, 16384) == 8192 and mulhrs(-1, 16384) == 0 and mulhrs(-32768, 32767) == -32767
    assert mulhrs(1, 16384) == 1                      # 0.5 rounds up
    assert w(r("vsra16_2", v([-5, 5, -32768, 7] + [0] * 4)))[:4] == [-2, 1, -8192, 1]
    md = r("vmaddwd", v([1, 2, -3, 4, 32767, 32767, 0, 0]), v([5, 6, 7, 8, 32767, 32767, 0, 0]))
    assert [int.from_bytes(md[i:i + 4], "little", signed=True) for i in range(0, 16, 4)] == [17, 11, 2 * 32767 * 32767, 0]
    for a in range(-32768, 32768, 251):
        for b in range(-32767, 32768, 263):
            p = a * b
            hi, lo = (p >> 16) & 0xFFFF, p & 0xFFFF
            emu = (2 * hi + (((lo >> 14) + 1) >> 1)) & 0xFFFF
            assert emu == mulhrs(a, b) & 0xFFFF, (a, b)


@pytest.mark.parametrize("isa", ["sse2", "ssse3", "avx2"])
def test_int16_lowerings(built, isa):
    """The i16 lanes' C lowerings (SSE2's emulated pmulhrsw among them) against the reference."""
    mod, lib = built
    _skip_unless(lib, isa)
    rng = random.Random(61)
    V = ISAS[isa].bytes
    for name in INT16_VEC + ("vsplat16",):
        f = mod.fn(f"t_{isa}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(300):
            src = i16_operands(rng, V)
            out = (ctypes.c_uint8 * V)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(V), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            assert bytes(out) == mem.region(0x9000), (f.name, src.hex(), bytes(out).hex())


# ---- between f32 and integers (nvol/ints32.py) ----

def test_int32_reference():
    """The semantics by hand: the pack's saturation and its order within each 128 bits, the ties of an i32 to f32, the
    fraction dropped, what each architecture gives outside i32, and which operand the greater of two gives."""
    from nvol.floats import from_f32, to_f32

    def ctx(isa, n):
        return type("C", (), {"isa": isa, "nbytes": n})
    i = lambda *xs: struct.pack(f"<{len(xs)}i", *xs)
    f = lambda *xs: struct.pack(f"<{len(xs)}f", *xs)
    r = lambda isa, n, *x: bytes(PRIMS[n].ref(ctx(isa, len(x[0])), *map(tuple, x)))
    pack = r("avx2", "vpacks32", i(1, -2, 32768, -32769, 5, 6, 7, 8), i(9, 10, 11, 12, 1 << 30, -(1 << 31), 15, 16))
    assert struct.unpack("<16h", pack) == (1, -2, 32767, -32768, 9, 10, 11, 12, 5, 6, 7, 8, 32767, -32768, 15, 16)
    tie = 1 << 24
    assert r("sse2", "vcvti32f32", i(tie + 1, tie + 3, -tie - 1, (1 << 31) - 1)) == f(tie, tie + 4, -tie, 2.0 ** 31)
    high, low = (1 << 31) - 1, -(1 << 31)
    for isa, over, nan in (("sse2", low, low), ("neon", high, 0)):
        assert r(isa, "vcvtf32i32", f(2.9, -2.9, 2.0 ** 31, -3e9)) == i(2, -2, over, low)
        assert r(isa, "vcvtf32i32", f(float("nan"), -2.0 ** 31, -0.99, 2147483520.0)) == i(nan, low, 0, 2147483520)
    b = _words(r("sse2", "vmaxf32", f(1, -1, 0.0, float("nan")), f(2, -2, -0.0, 3)) + r("neon", "vmaxf32", f(3, 1, 1, 1), f(float("nan"), 1, 0, 2)))
    assert [to_f32(x) for x in b[:2]] == [2, -1] and b[2:4] == [0x8000_0000, from_f32(3.0)]
    assert b[4] == 0x7FC0_0000 and [to_f32(x) for x in b[5:]] == [1, 1, 2]


@pytest.mark.parametrize("isa", ["neon"] if A64 else ["sse2", "ssse3", "avx2"])
def test_int32_lowerings(built, isa):
    """Their C lowerings against the reference, every bit: NaN, infinities and values outside i32 too."""
    mod, lib = built
    _skip_unless(lib, isa)
    rng, V = random.Random(62), ISAS[isa].bytes
    for name in INT32:
        f = mod.fn(f"t_{isa}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes, cfn.restype = [ctypes.c_char_p, ctypes.c_void_p], None
        for _ in range(400):
            src = i32_operands(rng, name, V)
            out = (ctypes.c_uint8 * V)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(V), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            assert bytes(out) == mem.region(0x9000), (f.name, src.hex(), bytes(out).hex(), mem.region(0x9000).hex())


# x86 only: under NVOL_ARCH=aarch64 these are not collected at all (a skip fails verify's
# strict-skip check, and an empty parametrization is a skip)
if A64:
    del test_two_operand_lowerings, test_cpu_avx2_pclmul_bmi1
    del test_float_lowerings, test_int16_lowerings, test_float_no_contraction
