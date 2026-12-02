"""Per-primitive lowering tests (PENDING 2.3): each vector primitive's C lowering
against its reference semantics in nvol.primitives, on random vectors.

For every (isa, prim) a tiny IR function loads its operands from `in`, applies
the primitive and stores the result to `out`; it runs both in the interpreter
and as compiled C (via ctypes)."""
import ctypes
import os
import random
import subprocess
import sys

import pytest

from conftest import _cc
from nvol import ir
from nvol.backends import c as c_backend
from nvol.interp import Interpreter, Memory
from nvol.isa import ISAS, prefix_xor
from nvol.primitives import PRIMS

VEC_TO_VEC = {
    "ssse3": ["cmpeq", "vor", "mask_or", "vand", "vxor", "vandnot", "vsub8", "vsubs8", "vmin8", "vshr4", "vshuffle", "shin1", "shin2", "shin3"],
    "avx2": ["cmpeq", "vor", "mask_or", "vand", "vxor", "vandnot", "vsub8", "vsubs8", "vmin8", "vshr4", "vshuffle", "shin1", "shin2", "shin3",
             "hshin1", "hshin2", "hshin3", "swap_halves", "unpacklo8", "unpackhi8", "sad0", "vadd64"],
}
VEC_TO_SCALAR = {
    "ssse3": ["is_zero", "any_nonzero", "movemask", "lane64_0", "lane64_1"],
    "avx2": ["is_zero", "any_nonzero", "movemask", "lane64_0", "lane64_1", "lane64_2", "lane64_3", "hsum64"],
}
VEC2_TO_SCALAR = {"sse42": ["skip_set16"]}
BLOCK = {"ssse3": ["bmask64x4"], "avx2": ["bmask64x2"]}
# u64 -> usize, inside an ISA function: the assembly picks popcnt by the ISA (SSE4.2 and AVX2
# have it; below, a byte table), which the ISA-less fuzzer never reaches
U64_TO_SCALAR = {"ssse3": ["popcnt64"], "avx2": ["popcnt64", "prefix_xor64"]}
# statements, not primitives: t_<isa>_store32 (a register and an immediate, at odd offsets)
STORES = {"ssse3": ["store32"], "avx2": []}
# IR helpers of nvol.isa, not primitives: t_<isa>_prefix_xor (the shift/xor steps without PCLMUL)
HELPERS = {"ssse3": ["prefix_xor"], "avx2": []}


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


def _fn_u64(isa, name):
    b = ir.Builder(f"t_{isa}_{name}", ir.VOID, isa=isa, public=True)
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


FLOAT_PRIMS = ("vaddf32", "vsubf32", "vmulf32")


# i16 lanes (nvol/ints16.py): vector to vector, and the splat of a u32's low half
INT16_VEC = ("vadds16", "vsubs16", "vmulhrs16", "vmaddwd", "unpacklo16", "unpackhi16") +     tuple(f"vsra16_{n}" for n in range(1, 16))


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
    pick = lambda: rng.choice([-32768, -32767, -16384, -1, 0, 1, 16384, 32767]) if rng.random() < 0.3         else rng.randint(-32768, 32767)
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
    mod.functions += [_fn_store32(isa) for isa, names in STORES.items() if names]
    mod.functions += [_fn_prefix_xor(isa) for isa, names in HELPERS.items() if names]
    mod.functions.append(_fn_half("load_half_bcast"))
    mod.functions.append(_fn_cpu("cpu_avx2_pclmul"))
    for isa in ("sse2", "ssse3", "avx2"):
        mod.functions += _lane_functions(isa)
        mod.functions += [_fn_vec(isa, n) for n in FLOAT_PRIMS]
        mod.functions += [_fn_vec(isa, n) for n in INT16_VEC] + [_fn_splat16(isa)]
    mod.functions += [_fn_fused(isa) for isa in ("sse2", "avx2")]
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
    return 0;
}
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    mod = _module()
    d = tmp_path_factory.mktemp("prims")
    for name, text in c_backend.generate(mod, "c").items():
        (d / name).write_text(text, encoding="utf-8")
    # what this CPU runs, asked of the compiler's own check (the test runs the lowerings
    # natively, so an ISA the CPU lacks is skipped, not failed)
    (d / "cpu.c").write_text(CPU_C, encoding="utf-8")
    cc = _cc()
    if not cc:
        pytest.skip("no C compiler")
    lib = d / ("prims.dll" if sys.platform == "win32" else "libprims.so")
    cmd = [cc, "-O1", "-std=c99", "-shared", "-DNVOL_BUILD_DLL", "-o", str(lib), str(d / "nvol.c"), str(d / "cpu.c")]
    cmd.insert(1, "-static" if sys.platform == "win32" else "-fPIC")
    subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(str(lib))
    lib.prims_cpu_has.argtypes = [ctypes.c_char_p]
    return mod, lib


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


@pytest.mark.parametrize("isa", ["ssse3", "avx2"])
def test_lowerings_match_reference(built, isa):
    mod, lib = built
    _skip_unless(lib, isa)
    rng = random.Random(11)
    V = ISAS[isa].bytes
    names = VEC_TO_VEC[isa] + VEC_TO_SCALAR[isa] + BLOCK[isa] + U64_TO_SCALAR[isa] + STORES[isa] + HELPERS[isa] + (["load_half_bcast"] if isa == "avx2" else [])
    for name in names:
        f = mod.fn(f"t_{isa}_{name}")
        cfn = getattr(lib, f.name)
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(300):
            n = 64 if name in BLOCK[isa] else 2 * V
            src = _masks(rng, n) if name in MASK_ONLY else _vectors(rng, n)
            if name in ("is_zero",) and rng.random() < 0.3:
                src = bytes(2 * V)
            out = (ctypes.c_uint8 * V)()
            cfn(src, ctypes.addressof(out))
            mem = Memory(src, 0x1000)
            mem.add(bytes(V), 0x9000)
            Interpreter(mod, mem).call(f.name, [0x1000, 0x9000])
            want = mem.region(0x9000)
            assert bytes(out) == want, (isa, name, src.hex(), bytes(out).hex(), want.hex())



def test_cpu_avx2_pclmul(built):
    """The generated check agrees with the compiler's: AVX2 and PCLMULQDQ."""
    mod, lib = built
    _skip_unless(lib, "avx2")
    cfn = lib.t_avx2_cpu_avx2_pclmul
    cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    cfn.restype = None
    out = (ctypes.c_uint8 * 8)()
    cfn(bytes(8), ctypes.addressof(out))
    assert out[0] == (bool(lib.prims_cpu_has(b"avx2")) and bool(lib.prims_cpu_has(b"pclmul")))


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


@pytest.mark.parametrize("isa", ["sse2", "ssse3", "avx2"])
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
        cfn.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        cfn.restype = None
        for _ in range(12):
            src = bytes(rng.getrandbits(8) for _ in range(2 * V)) if rng.random() < 0.7 else _vectors(rng, 2 * V)
            out = (ctypes.c_uint8 * V)()
            cfn(src, ctypes.addressof(out))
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
    (+, - and * of finite values overflow to infinity at most), so a backend's bytes equal the
    reference's (tests/test_asm.py)."""
    out = [w for w in _f32_words(rng, 2 * n) if (w & 0x7F80_0000) != 0x7F80_0000][:n]
    while len(out) < n:
        out.append(rng.choice([0, 0x8000_0000, 0x3F80_0000, 0x0000_0001]))
    return b"".join(w.to_bytes(4, "little") for w in out)


def _canon(words):
    from nvol.floats import QNAN, is_nan
    return [QNAN if is_nan(w) else w for w in words]


def _words(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


def test_float_reference():
    """vaddf32/vsubf32/vmulf32's reference: IEEE binary32 rounding, signed zeros, subnormals,
    overflow and NaN, on values whose results are known."""
    from nvol.floats import f32_op, from_f32, is_nan, to_f32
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
            got, want = _canon(_words(bytes(out))), _canon(_words(mem.region(0x9000)))
            assert got == want, (f.name, src.hex(), [hex(x) for x in got], [hex(x) for x in want])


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
