"""The way between f32 lanes and integers, on the byte-typed VEC: i32 lanes as the step between f32 and i16
(the conversions of nvol/kernels/convert.py), and the greater of two f32.

  load16sx(p)         i32 lane k = the i16 at p + 2 k, its sign extended: half a vector of bytes is read
                      (pmovsxwd; movq, punpcklwd and psrad on SSE2; ldr d and sshll)
  vpacks32            i16 lanes, per 128-bit lane: a's i32 lanes, then b's, each saturated to
                      [-32768, 32767] (packssdw; sqxtn, sqxtn2)
  vcvti32f32          f32 lanes: the i32 lanes of a, rounded to nearest even (cvtdq2ps, scvtf)
  vcvtf32i32          i32 lanes: the f32 lanes of a, their fraction dropped (cvttps2dq, fcvtzs)
  vmaxf32             f32 lanes: a where a > b, else b (maxps; fcmgt and a select on A64)

vcvtf32i32 of a lane outside i32 is what the instruction gives, and the reference follows the ISA, as
movemask's does: x86 gives -2^31 for all of them, NaN included; A64 the nearest i32, and 0 for NaN. A kernel
that wants one answer everywhere settles it, and the interpreter, run on both architectures, shows that it did.

vmaxf32 has one answer everywhere, those of maxps: a NaN on either side, or two zeros, give b. So
max(|x|, top) passes over a NaN x, a signalling one too, which fmaxnm would not.

The conversions round once and by the mode of the caller, the nearest even by default, as every
operation of nvol/floats.py.
"""
from __future__ import annotations

import struct

from .floats import from_f32, to_f32
from .ir import PTR, VEC

LOW, HIGH = -(1 << 31), (1 << 31) - 1


def _w(v):
    return [int.from_bytes(bytes(v[i:i + 4]), "little") for i in range(0, len(v), 4)]


def _i(v):
    return struct.unpack(f"<{len(v) // 4}i", bytes(v))


def _b(words):
    return tuple(b"".join((x & 0xFFFF_FFFF).to_bytes(4, "little") for x in words))


def f32_to_i32(x: int, a64: bool) -> int:
    """The f32 of bits x with its fraction dropped, as an i32; outside i32, what the architecture gives."""
    v = to_f32(x)
    if v != v:
        return 0 if a64 else LOW
    if -2.0 ** 31 <= v < 2.0 ** 31:
        return int(v)
    return (LOW if v < 0 else HIGH) if a64 else LOW


def _load16sx(c, p):
    return _b(struct.unpack(f"<{c.nbytes // 4}h", bytes(c.mem.read(p, c.nbytes // 2))))


def _packs(c, a, b):
    out = []
    for i in range(0, len(a), 16):
        out += [max(-32768, min(32767, x)) for x in _i(a[i:i + 16]) + _i(b[i:i + 16])]
    return tuple(struct.pack(f"<{len(out)}h", *out))


def _to_i32(c, a):
    from .primitives import NEON_ISAS
    a64 = getattr(c, "isa", None) in NEON_ISAS
    return _b([f32_to_i32(x, a64) for x in _w(a)])


def prim_defs(PrimDef):
    return [
        PrimDef("load16sx", (PTR,), VEC, "i32 lane k = the i16 at p + 2 k, its sign extended", _load16sx,
                pre="[p, p + nbytes / 2) readable"),
        PrimDef("vpacks32", (VEC, VEC), VEC,
                "i16 lanes, per 128-bit lane: a's i32 lanes, then b's, each saturated (packssdw)", _packs),
        PrimDef("vcvti32f32", (VEC,), VEC, "f32 lanes: the i32 lanes of a, rounded to nearest even",
                lambda c, a: _b([from_f32(float(x)) for x in _i(a)])),
        PrimDef("vcvtf32i32", (VEC,), VEC,
                "i32 lanes: the f32 lanes of a, their fraction dropped; outside i32, what the ISA gives "
                "(x86 -2^31, NaN too; A64 the nearest i32, and 0 for NaN)", _to_i32),
        PrimDef("vmaxf32", (VEC, VEC), VEC,
                "f32 lanes: a where a > b, else b (so b with a NaN on either side, or two zeros)",
                lambda c, a, b: _b([x if to_f32(x) > to_f32(y) else y for x, y in zip(_w(a), _w(b))])),
    ]


# ---- C and Rust templates (vmaxf32 names its operands twice on NEON: a kernel binds them first) ----

def isa_lowerings(isa_name):
    c, r = {}, {}

    def both(name, ct, rt=None):
        c[name], r[name] = ct, ct if rt is None else rt

    if isa_name == "neon":
        f = lambda k: f"vreinterpretq_f32_u8({{{k}}})"
        s = lambda k: f"vreinterpretq_s32_u8({{{k}}})"
        both("load16sx", "vreinterpretq_u8_s32(vmovl_s16(vreinterpret_s16_u8(vld1_u8({0}))))")
        both("vpacks32", f"vreinterpretq_u8_s16(vqmovn_high_s32(vqmovn_s32({s(0)}), {s(1)}))")
        both("vcvti32f32", f"vreinterpretq_u8_f32(vcvtq_f32_s32({s(0)}))")
        both("vcvtf32i32", f"vreinterpretq_u8_s32(vcvtq_s32_f32({f(0)}))")
        both("vmaxf32", f"vbslq_u8(vreinterpretq_u8_u32(vcgtq_f32({f(0)}, {f(1)})), {{0}}, {{1}})")
    else:
        wide = isa_name == "avx2"
        p, n = ("_mm256", "256") if wide else ("_mm", "128")
        if wide:
            both("load16sx", "_mm256_cvtepi16_epi32(_mm_loadu_si128((const __m128i *)({0})))",
                 "_mm256_cvtepi16_epi32(_mm_loadu_si128({0} as *const __m128i))")
        else:       # the word in the upper half of its lane, then the arithmetic shift down
            both("load16sx", "_mm_srai_epi32(_mm_unpacklo_epi16(_mm_setzero_si128(), _mm_loadl_epi64((const __m128i *)({0}))), 16)",
                 "_mm_srai_epi32::<16>(_mm_unpacklo_epi16(_mm_setzero_si128(), _mm_loadl_epi64({0} as *const __m128i)))")
        both("vpacks32", f"{p}_packs_epi32({{0}}, {{1}})")
        both("vcvti32f32", f"{p}_castps_si{n}({p}_cvtepi32_ps({{0}}))")
        both("vcvtf32i32", f"{p}_cvttps_epi32({p}_castsi{n}_ps({{0}}))")
        both("vmaxf32", f"{p}_castps_si{n}({p}_max_ps({p}_castsi{n}_ps({{0}}), {p}_castsi{n}_ps({{1}})))")
    return {**{("c", k): v for k, v in c.items()}, **{("rust", k): v for k, v in r.items()}}


# ---- Odin: the conversion from f32 and the pack by LLVM's intrinsics (a cast of a lane outside i32 would be
# undefined), the rest by casts and a select ----

def odin_lowerings(n, isa_name):
    t, i32, f32, k = f"V{n}", f"I32x{n // 4}", f"F32x{n // 4}", n // 4
    a, b = (f"transmute({f32}){{{j}}}" for j in (0, 1))
    if isa_name == "neon":
        half = "nvol_sqxtn32(transmute(I32x4){%d})"
        packs = f"transmute(V16)intrinsics.simd_shuffle({half % 0}, {half % 1}, 0, 1, 2, 3, 4, 5, 6, 7)"
        trunc = "nvol_fcvtzs32"
    else:
        sfx = "256" if n == 32 else "128"
        packs = f"transmute({t})nvol_packssdw{sfx}(transmute({i32}){{0}}, transmute({i32}){{1}})"
        trunc = f"nvol_cvttps2dq{sfx}"
    return {
        "load16sx": f"transmute({t}){i32}(intrinsics.unaligned_load((^I16x{k})({{0}})))",
        "vpacks32": packs,
        "vcvti32f32": f"transmute({t}){f32}(transmute({i32}){{0}})",
        "vcvtf32i32": f"transmute({t}){trunc}({a})",
        "vmaxf32": f"transmute({t})intrinsics.simd_select(intrinsics.simd_lanes_gt({a}, {b}), {a}, {b})",
    }


# core:simd's exact types: one program may declare a foreign procedure twice only with the same ones
ODIN_FOREIGN_X86 = """		@(link_name = "llvm.x86.sse2.packssdw.128")    nvol_packssdw128 :: proc(a, b: I32x4) -> I16x8 ---
		@(link_name = "llvm.x86.avx2.packssdw")        nvol_packssdw256 :: proc(a, b: I32x8) -> I16x16 ---
		@(link_name = "llvm.x86.sse2.cvttps2dq")       nvol_cvttps2dq128 :: proc(a: F32x4) -> I32x4 ---
		@(link_name = "llvm.x86.avx.cvtt.ps2dq.256")   nvol_cvttps2dq256 :: proc(a: F32x8) -> I32x8 ---
"""
ODIN_FOREIGN_A64 = """		@(link_name = "llvm.aarch64.neon.sqxtn.v4i16")   nvol_sqxtn32 :: proc(a: I32x4) -> I16x4 ---
		@(link_name = "llvm.aarch64.neon.fcvtzs.v4i32.v4f32") nvol_fcvtzs32 :: proc(a: F32x4) -> I32x4 ---
"""

# ---- NVOL's assembly ----

X86_VBIN = {"vpacks32": "packssdw", "vmaxf32": "maxps"}
X86_UN = {"vcvti32f32": "cvtdq2ps", "vcvtf32i32": "cvttps2dq"}      # one source; the destination is only written
A64_UN = {"vcvti32f32": "vscvtf4s", "vcvtf32i32": "vfcvtzs4s"}
A64_PRINT = {"vscvtf4s": ("scvtf", "4s", "4s"), "vfcvtzs4s": ("fcvtzs", "4s", "4s"),
             "vsxtl4s": ("sshll", "4s", "4h"), "vsqxtn4h": ("sqxtn", "4h", "4s"), "vsqxtn2_8h": ("sqxtn2", "8h", "4s"),
             "vbsl": ("bsl", "16b", "16b", "16b")}
