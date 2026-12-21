"""Phase C's lane primitives (PENDING C2): u32 and u64 lanes of the byte-typed VEC, and the
scalar rotations, byte swaps and high multiply that ChaCha, Salsa20, BLAKE2/3 and Poly1305 need.

VEC stays a tuple of bytes (nvol/primitives.py); each primitive names its lane width, and an
immediate operand is part of the name, as shin1-3 are: vrotl32_7, vshuf32_39 (hex), vbsl_4.
Every family is generated here once, for all of its immediates: the reference semantics
(PrimDefs, appended to PRIMS), the C and Rust templates for SSE2, SSSE3/SSE4.2, AVX2 and NEON
(appended to each ISA's table by nvol/isa.py) and the Odin templates (nvol/backends/odin.py).
NVOL's own assembly lowers them in nvol/asm/x86.py and nvol/asm/a64.py.

Vector (per 128-bit lane where x86 works per lane, so a 256-bit VEC is two independent lanes):
  vadd32                 u32 lanes, wrapping add
  vshl32_N, vshr32_N     u32 lanes shifted by N (1-31), zeros in
  vshl64_N, vshr64_N     u64 lanes shifted by N (1-63)
  vrotl32_N              u32 lanes rotated left by N (1-31): ChaCha 16/12/8/7, Salsa20 7/9/13/18,
                         BLAKE2s/BLAKE3 right 16/12/8/7 = left 16/20/24/25
  vrotr64_N              u64 lanes rotated right by N (1-63): BLAKE2b 32/24/16/63
  vbsl_N, vbsr_N         each 128-bit lane shifted left (up) / right by N bytes (1-15)
  vshuf32_XX             pshufd: word j of each 128-bit lane = word (XX >> 2j) & 3 of that lane
  vperm128_XX            vperm2i128 of two 256-bit vectors (XX without bits 2 and 6; 256-bit
                         ISAs only)
  vperm64_XX             vpermq: u64 lane j = u64 lane (XX >> 2j) & 3 of the whole 256-bit
                         vector (256-bit ISAs only): BLAKE2b's diagonal turns
  vmake64x4(a, b, c, d)  a 256-bit vector of four u64 (a at the lowest address; 256-bit only)
  unpacklo32, unpackhi32, unpacklo64, unpackhi64   per 128-bit lane interleaves (punpck*)
  vsplat32(u32)          every u32 lane
  vconst32x4(c0..c3)     u32 constants, repeated in each 128-bit lane (the arguments must be
                         constants: NVOL's assembly puts them in its constant pool)
  vconst32x8(c0..c7)     u32 constants across a 256-bit vector (256-bit ISAs only)
  vmuludq                u64 lane k = u32 lane 2k of a times u32 lane 2k of b (pmuludq)
Scalar:
  rotl32_N, rotr32_N (1-31), rotl64_N, rotr64_N (1-63), bswap32, bswap64, mulhi64 (the high 64
  bits of the 128-bit product), barrier64 (x, which no compiler may see through: LLVM unswitched
  ChaCha20-Poly1305's output-masking loop on a mask it knew was 0 or all ones, a branch on the
  tag's check).
"""
from __future__ import annotations

from .ir import U32, U64, VEC

MASK32 = 0xFFFF_FFFF
MASK64 = 0xFFFF_FFFF_FFFF_FFFF

import re

# names the assembly backends dispatch on
SCALAR_ROT = re.compile(r"rot([lr])(32|64)_(\d+)")
VEC_IMM = re.compile(r"(vshl32|vshr32|vshl64|vshr64|vrotl32|vrotr64|vbsl|vbsr|vshuf32|vperm128|vperm64)_[0-9a-f]+")
VEC_FAMILIES = {"vsplat32", "vconst32x4", "vconst32x8", "vmake64x4"}

R32 = range(1, 32)
R64 = range(1, 64)
RBYTE = range(1, 16)
SHUF = range(256)
PERM = tuple(i for i in range(256) if not i & 0x44)     # bits 2 and 6 are ignored by vperm2i128


# ---- reference semantics (on byte tuples, lane 0 = lowest address) ----

def _w(v, size):
    return [int.from_bytes(bytes(v[i:i + size]), "little") for i in range(0, len(v), size)]


def _b(words, size):
    m = (1 << 8 * size) - 1
    return tuple(b"".join((x & m).to_bytes(size, "little") for x in words))


def _lanes128(v):
    return [v[i:i + 16] for i in range(0, len(v), 16)]


def _per128(f):
    """f on each 128-bit lane (a byte tuple of 16) -> the whole vector."""
    return lambda c, *vs: tuple(x for lanes in zip(*map(_lanes128, vs)) for x in f(*lanes))


def _rotl(x, n, bits):
    m = (1 << bits) - 1
    return ((x << n) | (x >> (bits - n))) & m


def _shuf32(imm):
    def f(a):
        w = _w(a, 4)
        return _b([w[(imm >> 2 * j) & 3] for j in range(4)], 4)
    return _per128(f)


def _perm64(imm):
    def f(c, a):
        assert len(a) == 32, "vperm64: 256-bit vectors only"
        w = _w(a, 8)
        return _b([w[(imm >> 2 * j) & 3] for j in range(4)], 8)
    return f


def _make64x4(c, *ws):
    assert c.nbytes == 32, "vmake64x4: 256-bit vectors only"
    return _b([x & MASK64 for x in ws], 8)


def _perm128(imm):
    def f(c, a, b):
        assert len(a) == 32, "vperm128: 256-bit vectors only"
        src = [a[:16], a[16:], b[:16], b[16:]]
        out = ()
        for sel in (imm & 0xF, imm >> 4):
            out += (0,) * 16 if sel & 8 else tuple(src[sel & 3])
        return out
    return f


def _unpack(size, hi):
    def f(a, b):
        wa, wb = _w(a, size), _w(b, size)
        k = 16 // size // 2
        pick = range(k, 2 * k) if hi else range(k)
        return _b([x for i in pick for x in (wa[i], wb[i])], size)
    return _per128(f)


def _vconst(n):
    def f(c, *ws):
        assert len(ws) == n
        if n == 8:
            assert c.nbytes == 32, "vconst32x8: 256-bit vectors only"
            return _b(ws, 4)
        return _b(list(ws) * (c.nbytes // 16), 4)
    return f


def _muludq(c, a, b):
    wa, wb = _w(a, 4), _w(b, 4)
    return _b([wa[2 * k] * wb[2 * k] for k in range(len(wa) // 2)], 8)


def prim_defs(PrimDef):
    """The PrimDefs of every family (PrimDef passed in: nvol.primitives defines it)."""
    d = [
        PrimDef("vadd32", (VEC, VEC), VEC, "u32 lanes: wrapping a + b",
                lambda c, a, b: _b([x + y for x, y in zip(_w(a, 4), _w(b, 4))], 4)),
        PrimDef("vmuludq", (VEC, VEC), VEC, "u64 lane k = u32 lane 2k of a * u32 lane 2k of b",
                _muludq),
        PrimDef("vsplat32", (U32,), VEC, "every u32 lane = x",
                lambda c, x: _b([x] * (c.nbytes // 4), 4)),
        PrimDef("vconst32x4", (U32,) * 4, VEC,
                "u32 constants c0-c3, repeated in each 128-bit lane (constant arguments only)",
                _vconst(4), pre="the arguments are constants"),
        PrimDef("vconst32x8", (U32,) * 8, VEC,
                "u32 constants c0-c7 across a 256-bit vector (constant arguments only)",
                _vconst(8), pre="the arguments are constants; 256-bit ISAs"),
        PrimDef("bswap32", (U32,), U32, "the 4 bytes of x reversed",
                lambda c, x: int.from_bytes((x & MASK32).to_bytes(4, "little"), "big")),
        PrimDef("bswap64", (U64,), U64, "the 8 bytes of x reversed",
                lambda c, x: int.from_bytes((x & MASK64).to_bytes(8, "little"), "big")),
        PrimDef("mulhi64", (U64, U64), U64, "the high 64 bits of the 128-bit product a * b",
                lambda c, a, b: ((a & MASK64) * (b & MASK64)) >> 64),
        PrimDef("barrier64", (U64,), U64,
                "x unchanged, through an optimization barrier: no compiler may infer its value "
                "(a constant-time mask stays a mask, not a branch)",
                lambda c, x: x & MASK64),
    ]
    for size, hi in ((4, False), (4, True), (8, False), (8, True)):
        name = "unpack%s%d" % ("hi" if hi else "lo", 8 * size)
        d.append(PrimDef(name, (VEC, VEC), VEC,
                         "per 128-bit lane interleave of the %s u%d words of a and b"
                         % ("high" if hi else "low", 8 * size), _unpack(size, hi)))
    for n in R32:
        d.append(PrimDef(f"vshl32_{n}", (VEC,), VEC, f"u32 lanes << {n}",
                         lambda c, a, n=n: _b([x << n for x in _w(a, 4)], 4)))
        d.append(PrimDef(f"vshr32_{n}", (VEC,), VEC, f"u32 lanes >> {n} (logical)",
                         lambda c, a, n=n: _b([x >> n for x in _w(a, 4)], 4)))
        d.append(PrimDef(f"vrotl32_{n}", (VEC,), VEC, f"u32 lanes rotated left by {n}",
                         lambda c, a, n=n: _b([_rotl(x, n, 32) for x in _w(a, 4)], 4)))
        d.append(PrimDef(f"rotl32_{n}", (U32,), U32, f"x rotated left by {n}",
                         lambda c, x, n=n: _rotl(x & MASK32, n, 32)))
        d.append(PrimDef(f"rotr32_{n}", (U32,), U32, f"x rotated right by {n}",
                         lambda c, x, n=n: _rotl(x & MASK32, 32 - n, 32)))
    for n in R64:
        d.append(PrimDef(f"vshl64_{n}", (VEC,), VEC, f"u64 lanes << {n}",
                         lambda c, a, n=n: _b([x << n for x in _w(a, 8)], 8)))
        d.append(PrimDef(f"vshr64_{n}", (VEC,), VEC, f"u64 lanes >> {n} (logical)",
                         lambda c, a, n=n: _b([x >> n for x in _w(a, 8)], 8)))
        d.append(PrimDef(f"vrotr64_{n}", (VEC,), VEC, f"u64 lanes rotated right by {n}",
                         lambda c, a, n=n: _b([_rotl(x, 64 - n, 64) for x in _w(a, 8)], 8)))
        d.append(PrimDef(f"rotl64_{n}", (U64,), U64, f"x rotated left by {n}",
                         lambda c, x, n=n: _rotl(x & MASK64, n, 64)))
        d.append(PrimDef(f"rotr64_{n}", (U64,), U64, f"x rotated right by {n}",
                         lambda c, x, n=n: _rotl(x & MASK64, 64 - n, 64)))
    for n in RBYTE:
        d.append(PrimDef(f"vbsl_{n}", (VEC,), VEC, f"each 128-bit lane shifted up {n} bytes (pslldq)",
                         _per128(lambda a, n=n: (0,) * n + tuple(a[:16 - n]))))
        d.append(PrimDef(f"vbsr_{n}", (VEC,), VEC, f"each 128-bit lane shifted down {n} bytes (psrldq)",
                         _per128(lambda a, n=n: tuple(a[n:]) + (0,) * n)))
    for i in SHUF:
        d.append(PrimDef(f"vshuf32_{i:02x}", (VEC,), VEC,
                         f"per 128-bit lane: word j = word ({i:#04x} >> 2j) & 3 (pshufd)", _shuf32(i)))
    for i in SHUF:
        d.append(PrimDef(f"vperm64_{i:02x}", (VEC,), VEC,
                         f"vpermq {i:#04x}: u64 lane j = u64 lane ({i:#04x} >> 2j) & 3 (256-bit only)",
                         _perm64(i)))
    d.append(PrimDef("vmake64x4", (U64, U64, U64, U64), VEC, "a 256-bit vector of four u64 lanes "
                     "(the first at the lowest address; 256-bit only)", _make64x4))
    for i in PERM:
        d.append(PrimDef(f"vperm128_{i:02x}", (VEC, VEC), VEC,
                         f"vperm2i128 {i:#04x}: each half picks a.lo, a.hi, b.lo, b.hi or zero "
                         "(256-bit only)", _perm128(i)))
    return d


# ---- byte-shuffle tables for the rotations by whole bytes ----

def rotl32_bytes(n):
    """pshufb/tbl indices for a u32 rotation left by n (a multiple of 8): out byte i of each
    word is in byte (i - n/8) mod 4."""
    k = n // 8
    return [4 * (i // 4) + (i % 4 - k) % 4 for i in range(16)]


def rotr64_bytes(n):
    """... for a u64 rotation right by n (a multiple of 8): out byte i is in (i + n/8) mod 8."""
    k = n // 8
    return [8 * (i // 8) + (i % 8 + k) % 8 for i in range(16)]


def shuf32_bytes(imm):
    """tbl indices of pshufd imm on a 128-bit lane."""
    return [4 * ((imm >> 2 * (i // 4)) & 3) + i % 4 for i in range(16)]


# ---- C and Rust templates ----

def _x86(p, w, ssse3, wide):
    """C and Rust templates for one x86 vector width: p the intrinsic prefix (_mm, _mm256), w the
    integer suffix (si128, si256); ssse3 whether pshufb exists; wide for 256-bit."""
    rep = 2 if wide else 1
    c, r = {}, {}

    def both(name, ct, rt):
        c[name], r[name] = ct, rt

    def setr8(idx):
        vals = ", ".join(str(x) for x in idx * rep)
        return f"{p}_setr_epi8({vals})"

    both("vadd32", f"{p}_add_epi32({{0}}, {{1}})", f"{p}_add_epi32({{0}}, {{1}})")
    both("vmuludq", f"{p}_mul_epu32({{0}}, {{1}})", f"{p}_mul_epu32({{0}}, {{1}})")
    both("vsplat32", f"{p}_set1_epi32((int)({{0}}))", f"{p}_set1_epi32(({{0}}) as i32)")
    c4 = ", ".join(f"(int){{{k}}}" for k in range(4))
    r4 = ", ".join(f"{{{k}}} as i32" for k in range(4))
    both("vconst32x4", f"{p}_setr_epi32({', '.join([c4] * rep)})", f"{p}_setr_epi32({', '.join([r4] * rep)})")
    if wide:
        both("vconst32x8", f"{p}_setr_epi32({', '.join(f'(int){{{k}}}' for k in range(8))})",
             f"{p}_setr_epi32({', '.join(f'{{{k}}} as i32' for k in range(8))})")
    for name, op in (("unpacklo32", "unpacklo_epi32"), ("unpackhi32", "unpackhi_epi32"),
                     ("unpacklo64", "unpacklo_epi64"), ("unpackhi64", "unpackhi_epi64")):
        both(name, f"{p}_{op}({{0}}, {{1}})", f"{p}_{op}({{0}}, {{1}})")
    for n in R32:
        both(f"vshl32_{n}", f"{p}_slli_epi32({{0}}, {n})", f"{p}_slli_epi32::<{n}>({{0}})")
        both(f"vshr32_{n}", f"{p}_srli_epi32({{0}}, {n})", f"{p}_srli_epi32::<{n}>({{0}})")
        if n % 8 == 0 and ssse3:
            t = f"{p}_shuffle_epi8({{0}}, {setr8(rotl32_bytes(n))})"
            # by 16 and 8: an inline-asm pshufb in Rust and under Clang (nvol/backends/rust.py
            # ROTL32 and the C prelude say why)
            if n in (16, 8):
                sfx = "AVX2" if wide else "SSSE3"
                both(f"vrotl32_{n}", f"NVOL_ROTL32_{n}_{sfx}({{0}})", f"nvol_vrotl32_{n}_{sfx.lower()}({{0}})")
            else:
                both(f"vrotl32_{n}", t, t)
        elif n == 16:      # SSE2: pshuflw/pshufhw swap the u16 halves
            both("vrotl32_16", f"{p}_shufflehi_epi16({p}_shufflelo_epi16({{0}}, 0xB1), 0xB1)",
                 f"{p}_shufflehi_epi16::<0xB1>({p}_shufflelo_epi16::<0xB1>({{0}}))")
        else:
            both(f"vrotl32_{n}", f"{p}_or_{w}({p}_slli_epi32({{0}}, {n}), {p}_srli_epi32({{0}}, {32 - n}))",
                 f"{p}_or_{w}({p}_slli_epi32::<{n}>({{0}}), {p}_srli_epi32::<{32 - n}>({{0}}))")
    for n in R64:
        both(f"vshl64_{n}", f"{p}_slli_epi64({{0}}, {n})", f"{p}_slli_epi64::<{n}>({{0}})")
        both(f"vshr64_{n}", f"{p}_srli_epi64({{0}}, {n})", f"{p}_srli_epi64::<{n}>({{0}})")
        if n == 32:
            both("vrotr64_32", f"{p}_shuffle_epi32({{0}}, 0xB1)", f"{p}_shuffle_epi32::<0xB1>({{0}})")
        elif n % 8 == 0 and ssse3:
            t = f"{p}_shuffle_epi8({{0}}, {setr8(rotr64_bytes(n))})"
            both(f"vrotr64_{n}", t, t)
        elif n == 63:      # x + x is x << 1
            both("vrotr64_63", f"{p}_or_{w}({p}_add_epi64({{0}}, {{0}}), {p}_srli_epi64({{0}}, 63))",
                 f"{p}_or_{w}({p}_add_epi64({{0}}, {{0}}), {p}_srli_epi64::<63>({{0}}))")
        else:
            both(f"vrotr64_{n}", f"{p}_or_{w}({p}_srli_epi64({{0}}, {n}), {p}_slli_epi64({{0}}, {64 - n}))",
                 f"{p}_or_{w}({p}_srli_epi64::<{n}>({{0}}), {p}_slli_epi64::<{64 - n}>({{0}}))")
    bs = "si256" if wide else "si128"
    for n in RBYTE:
        both(f"vbsl_{n}", f"{p}_slli_{bs}({{0}}, {n})", f"{p}_slli_{bs}::<{n}>({{0}})")
        both(f"vbsr_{n}", f"{p}_srli_{bs}({{0}}, {n})", f"{p}_srli_{bs}::<{n}>({{0}})")
    for i in SHUF:
        both(f"vshuf32_{i:02x}", f"{p}_shuffle_epi32({{0}}, {i:#04x})", f"{p}_shuffle_epi32::<{i:#04x}>({{0}})")
    if wide:
        for i in PERM:
            if i in (0x10, 0x32):
                # the identities (a, b) are the operand itself, with no permute: GCC 16.2 folds
                # _mm256_permute2x128_si256(a, b, 0x32) of two _mm256_loadu_si256 into an
                # aligned load (vmovaps) of b's pointer, which faults when it is not 32-byte
                # aligned (-O1 to -O3; docs/TOOLCHAINS.md, T17)
                both(f"vperm128_{i:02x}", "{0}" if i == 0x10 else "{1}", "{0}" if i == 0x10 else "{1}")
                continue
            both(f"vperm128_{i:02x}", f"_mm256_permute2x128_si256({{0}}, {{1}}, {i:#04x})",
                 f"_mm256_permute2x128_si256::<{i:#04x}>({{0}}, {{1}})")
        for i in SHUF:
            both(f"vperm64_{i:02x}", f"_mm256_permute4x64_epi64({{0}}, {i:#04x})",
                 f"_mm256_permute4x64_epi64::<{i:#04x}>({{0}})")
        both("vmake64x4", "_mm256_set_epi64x((long long){3}, (long long){2}, (long long){1}, (long long){0})",
             "_mm256_set_epi64x({3} as i64, {2} as i64, {1} as i64, {0} as i64)")
    else:
        both("vmake64x2", f"{p}_set_epi64x((long long){{1}}, (long long){{0}})",
             f"{p}_set_epi64x({{1}} as i64, {{0}} as i64)")
    return c, r


def _neon():
    c, r = {}, {}

    def both(name, ct, rt):
        c[name], r[name] = ct, rt

    def u32(x):
        return f"vreinterpretq_u32_u8({x})"

    def u64(x):
        return f"vreinterpretq_u64_u8({x})"

    def tbl(idx):
        vals = ", ".join(str(x) for x in idx)
        # (the literal in parentheses: clang's vld1q_u8 is a macro, its commas would split it)
        return (f"vqtbl1q_u8({{0}}, vld1q_u8(((const uint8_t[16]){{{{{vals}}}}})))",
                f"vqtbl1q_u8({{0}}, vld1q_u8([{vals}u8].as_ptr()))")

    both("vadd32", f"vreinterpretq_u8_u32(vaddq_u32({u32('{0}')}, {u32('{1}')}))",
         f"vreinterpretq_u8_u32(vaddq_u32({u32('{0}')}, {u32('{1}')}))")
    t = (f"vreinterpretq_u8_u64(vmull_u32(vmovn_u64({u64('{0}')}), vmovn_u64({u64('{1}')})))")
    both("vmuludq", t, t)
    both("vsplat32", "vreinterpretq_u8_u32(vdupq_n_u32({0}))", "vreinterpretq_u8_u32(vdupq_n_u32({0}))")
    both("vconst32x4", "vreinterpretq_u8_u32(vld1q_u32(((const uint32_t[4]){{{0}, {1}, {2}, {3}}})))",
         "vreinterpretq_u8_u32(vld1q_u32([{0}, {1}, {2}, {3}].as_ptr()))")
    for name, op, cv in (("unpacklo32", "vzip1q_u32", u32), ("unpackhi32", "vzip2q_u32", u32),
                         ("unpacklo64", "vzip1q_u64", u64), ("unpackhi64", "vzip2q_u64", u64)):
        back = "vreinterpretq_u8_u32" if cv is u32 else "vreinterpretq_u8_u64"
        both(name, f"{back}({op}({cv('{0}')}, {cv('{1}')}))", f"{back}({op}({cv('{0}')}, {cv('{1}')}))")
    for n in R32:
        both(f"vshl32_{n}", f"vreinterpretq_u8_u32(vshlq_n_u32({u32('{0}')}, {n}))",
             f"vreinterpretq_u8_u32(vshlq_n_u32::<{n}>({u32('{0}')}))")
        both(f"vshr32_{n}", f"vreinterpretq_u8_u32(vshrq_n_u32({u32('{0}')}, {n}))",
             f"vreinterpretq_u8_u32(vshrq_n_u32::<{n}>({u32('{0}')}))")
        if n == 16:
            t = "vreinterpretq_u8_u16(vrev32q_u16(vreinterpretq_u16_u8({0})))"
            both("vrotl32_16", t, t)
        elif n % 8 == 0:
            both(f"vrotl32_{n}", *tbl(rotl32_bytes(n)))
        else:
            both(f"vrotl32_{n}",
                 f"vreinterpretq_u8_u32(vsriq_n_u32(vshlq_n_u32({u32('{0}')}, {n}), {u32('{0}')}, {32 - n}))",
                 f"vreinterpretq_u8_u32(vsriq_n_u32::<{32 - n}>(vshlq_n_u32::<{n}>({u32('{0}')}), {u32('{0}')}))")
    for n in R64:
        both(f"vshl64_{n}", f"vreinterpretq_u8_u64(vshlq_n_u64({u64('{0}')}, {n}))",
             f"vreinterpretq_u8_u64(vshlq_n_u64::<{n}>({u64('{0}')}))")
        both(f"vshr64_{n}", f"vreinterpretq_u8_u64(vshrq_n_u64({u64('{0}')}, {n}))",
             f"vreinterpretq_u8_u64(vshrq_n_u64::<{n}>({u64('{0}')}))")
        if n == 32:
            t = "vreinterpretq_u8_u32(vrev64q_u32(vreinterpretq_u32_u8({0})))"
            both("vrotr64_32", t, t)
        elif n % 8 == 0:
            both(f"vrotr64_{n}", *tbl(rotr64_bytes(n)))
        else:
            both(f"vrotr64_{n}",
                 f"vreinterpretq_u8_u64(vsriq_n_u64(vshlq_n_u64({u64('{0}')}, {64 - n}), {u64('{0}')}, {n}))",
                 f"vreinterpretq_u8_u64(vsriq_n_u64::<{n}>(vshlq_n_u64::<{64 - n}>({u64('{0}')}), {u64('{0}')}))")
    for n in RBYTE:
        both(f"vbsl_{n}", f"vextq_u8(vdupq_n_u8(0), {{0}}, {16 - n})", f"vextq_u8::<{16 - n}>(vdupq_n_u8(0), {{0}})")
        both(f"vbsr_{n}", f"vextq_u8({{0}}, vdupq_n_u8(0), {n})", f"vextq_u8::<{n}>({{0}}, vdupq_n_u8(0))")
    for i in SHUF:
        both(f"vshuf32_{i:02x}", *tbl(shuf32_bytes(i)))
    both("vmake64x2", "vreinterpretq_u8_u64(vcombine_u64(vcreate_u64({0}), vcreate_u64({1})))",
         "vreinterpretq_u8_u64(vcombine_u64(vcreate_u64({0}), vcreate_u64({1})))")
    return c, r


def isa_lowerings(isa_name):
    """{(lang, prim): template} for one ISA of nvol.isa."""
    if isa_name == "neon":
        c, r = _neon()
    elif isa_name == "avx2":
        c, r = _x86("_mm256", "si256", True, True)
    else:
        c, r = _x86("_mm", "si128", isa_name != "sse2", False)
    return {**{("c", k): v for k, v in c.items()}, **{("rust", k): v for k, v in r.items()}}


def scalar_lowerings():
    out = {}
    for bits, ty in ((32, "uint32_t"), (64, "uint64_t")):
        rng = R32 if bits == 32 else R64
        for n in rng:
            out[("c", f"rotl{bits}_{n}")] = f"(({ty})((({{0}}) << {n}) | (({{0}}) >> {bits - n})))"
            out[("c", f"rotr{bits}_{n}")] = f"(({ty})((({{0}}) >> {n}) | (({{0}}) << {bits - n})))"
            out[("rust", f"rotl{bits}_{n}")] = f"({{0}}).rotate_left({n})"
            out[("rust", f"rotr{bits}_{n}")] = f"({{0}}).rotate_right({n})"
    out.update({
        ("c", "bswap32"): "nvol_bswap32({0})",
        ("c", "bswap64"): "nvol_bswap64({0})",
        ("c", "mulhi64"): "nvol_mulhi64({0}, {1})",
        ("c", "barrier64"): "nvol_barrier64({0})",
        ("rust", "bswap32"): "({0}).swap_bytes()",
        ("rust", "bswap64"): "({0}).swap_bytes()",
        ("rust", "mulhi64"): "((({0} as u128) * ({1} as u128)) >> 64) as u64",
        ("rust", "barrier64"): "{{ let mut v: u64 = {0}; unsafe {{ core::arch::asm!(\"/* {{0}} */\", "
                               "inout(reg) v, options(pure, nomem, nostack, preserves_flags)); }} v }}",
    })
    return out


# ---- Odin ----

def _seq(xs):
    return ", ".join(str(x) for x in xs)


def odin_lowerings(n, arm):
    """Odin templates for a vector of n bytes (16 or 32); arm for NEON (no vperm128)."""
    t = f"V{n}"
    u32t, u64t = f"U32x{n // 4}", f"U64x{n // 8}"
    k32, k64 = n // 4, n // 8
    out = {
        "vadd32": f"transmute({t})intrinsics.simd_add(transmute({u32t}){{0}}, transmute({u32t}){{1}})",
        "vsplat32": f"transmute({t}){u32t}({{0}})",
        "vconst32x4": f"transmute({t}){u32t}{{{{{', '.join(['{0}, {1}, {2}, {3}'] * (n // 16))}}}}}",
        "vmuludq": (f"transmute({t})intrinsics.simd_mul(intrinsics.simd_bit_and(transmute({u64t}){{0}}, "
                    f"{u64t}(0xFFFFFFFF)), intrinsics.simd_bit_and(transmute({u64t}){{1}}, {u64t}(0xFFFFFFFF)))"),
    }
    if n == 32:
        out["vconst32x8"] = f"transmute({t}){u32t}{{{{{{0}}, {{1}}, {{2}}, {{3}}, {{4}}, {{5}}, {{6}}, {{7}}}}}}"
    for size, ut in ((4, u32t), (8, u64t)):
        per = 16 // size
        for hi in (False, True):
            idx = []
            for lane in range(n // 16):
                base = lane * per
                half = range(per // 2, per) if hi else range(per // 2)
                for i in half:
                    idx += [base + i, n // size + base + i]
            out["unpack%s%d" % ("hi" if hi else "lo", 8 * size)] = \
                f"transmute({t})intrinsics.simd_shuffle(transmute({ut}){{0}}, transmute({ut}){{1}}, {_seq(idx)})"
    for m in R32:
        out[f"vshl32_{m}"] = f"transmute({t})intrinsics.simd_shl(transmute({u32t}){{0}}, {u32t}({m}))"
        out[f"vshr32_{m}"] = f"transmute({t})intrinsics.simd_shr(transmute({u32t}){{0}}, {u32t}({m}))"
        out[f"vrotl32_{m}"] = (f"transmute({t})intrinsics.simd_bit_or(intrinsics.simd_shl(transmute({u32t}){{0}}, "
                               f"{u32t}({m})), intrinsics.simd_shr(transmute({u32t}){{0}}, {u32t}({32 - m})))")
    for m in R64:
        out[f"vshl64_{m}"] = f"transmute({t})intrinsics.simd_shl(transmute({u64t}){{0}}, {u64t}({m}))"
        out[f"vshr64_{m}"] = f"transmute({t})intrinsics.simd_shr(transmute({u64t}){{0}}, {u64t}({m}))"
        out[f"vrotr64_{m}"] = (f"transmute({t})intrinsics.simd_bit_or(intrinsics.simd_shr(transmute({u64t}){{0}}, "
                               f"{u64t}({m})), intrinsics.simd_shl(transmute({u64t}){{0}}, {u64t}({64 - m})))")
    for m in RBYTE:
        # shuffle of (a, zero): index >= n selects from the zero vector
        up = [16 * (i // 16) + i % 16 - m if i % 16 >= m else n for i in range(n)]
        down = [16 * (i // 16) + i % 16 + m if i % 16 + m < 16 else n for i in range(n)]
        out[f"vbsl_{m}"] = f"intrinsics.simd_shuffle({{0}}, {t}(0), {_seq(up)})"
        out[f"vbsr_{m}"] = f"intrinsics.simd_shuffle({{0}}, {t}(0), {_seq(down)})"
    for i in SHUF:
        idx = [4 * lane + ((i >> 2 * j) & 3) for lane in range(n // 16) for j in range(4)]
        out[f"vshuf32_{i:02x}"] = f"transmute({t})intrinsics.simd_shuffle(transmute({u32t}){{0}}, transmute({u32t}){{0}}, {_seq(idx)})"
    if n == 32 and not arm:
        for i in PERM:
            out[f"vperm128_{i:02x}"] = _odin_perm(i)
        for i in SHUF:
            idx = [(i >> 2 * j) & 3 for j in range(4)]
            out[f"vperm64_{i:02x}"] = (f"transmute({t})intrinsics.simd_shuffle(transmute({u64t}){{0}}, "
                                       f"transmute({u64t}){{0}}, {_seq(idx)})")
        out["vmake64x4"] = f"transmute({t}){u64t}{{{{{{0}}, {{1}}, {{2}}, {{3}}}}}}"
    if n == 16:
        out["vmake64x2"] = f"transmute({t}){u64t}{{{{{{0}}, {{1}}}}}}"
    return out


def odin_rot_pshufb(n):
    """vrotl32_16 and vrotl32_8 in Odin on SSSE3 and AVX2: a pshufb whose mask is a volatile load
    of a global. LLVM's lowering of the shift/or rotation is a pshufb too, but with the constant
    in sight it rewrites ChaCha's rot8(rot16(d0) ^ a) as shuf24(d0) ^ shuf8(a), two shuffles for
    one on port 5, where the rounds are bound (28 vpshufb in the AVX2 loop for 16; ~10% at 1 MiB).
    The volatile load folds into the pshufb as its memory operand, as the C and Rust asm's does."""
    f = "nvol_pshufb256" if n == 32 else "nvol_pshufb128"
    return {f"vrotl32_{r}": f"{f}({{0}}, intrinsics.volatile_load(&nvol_rotl32_{r}_mask{n}))" for r in (16, 8)}


def odin_rot_masks():
    """The globals odin_rot_pshufb loads (x86 only)."""
    return [f"@(private) nvol_rotl32_{r}_mask{n} := V{n}{{{_seq(rotl32_bytes(r) * (n // 16))}}}"
            for r in (16, 8) for n in (16, 32)]


def _odin_perm(i):
    """vperm2i128 in Odin: a shuffle of (a, b) per half, a zeroed half by an AND with zero."""
    idx = []
    for sel in (i & 0xF, i >> 4):
        idx += [16 * (sel & 3) + j for j in range(16)]
    s = f"intrinsics.simd_shuffle({{0}}, {{1}}, {_seq(idx)})"
    if i & 0x88:
        keep = [0 if sel & 8 else 0xFF for sel in (i & 0xF, i >> 4) for _ in range(16)]
        s = f"intrinsics.simd_bit_and({s}, V32{{{{{_seq(keep)}}}}})"
    return s


def odin_scalar():
    out = {}
    for bits in (32, 64):
        rng = R32 if bits == 32 else R64
        for m in rng:
            out[f"rotl{bits}_{m}"] = f"((({{0}}) << {m}) | (({{0}}) >> {bits - m}))"
            out[f"rotr{bits}_{m}"] = f"((({{0}}) >> {m}) | (({{0}}) << {bits - m}))"
    out["bswap32"] = "intrinsics.byte_swap({0})"
    out["bswap64"] = "intrinsics.byte_swap({0})"
    out["mulhi64"] = "u64((u128({0}) * u128({1})) >> 64)"
    out["barrier64"] = "nvol_barrier64({0})"
    return out
