"""f32 to 16-bit fixed point and back, by a scale: what goes before and after the integer kernels
(nvol/kernels/fft16.py, conv16.py).

    nvol_max_abs_f32(out, src, n)                       out[0] = the greatest |src[i]|
    nvol_f32_to_q15(out, src, scale, n)                 out[i] = src[i] scale, to the nearest i16
    nvol_q15_to_f32(out, src, scale, n)                 out[i] = f32(src[i]) scale, src of i16
    nvol_i32_to_f32(out, src, scale, n)                 the same, src of i32 (the sums of nvol_conv13_q15)

    nvol_max_abs_f32_batch(out, src, rows, count)       the same three with one scale a column, over
    nvol_f32_to_q15_batch(out, src, scales, rows, count)    rows of count values: the layout of
    nvol_q15_to_f32_batch(out, src, scales, rows, count)    nvol_fft_complex_batch_q15, a sequence a column

They are the loops that mirai had around the two integer kernels (std/simd/simd.odin, fft_batch and conv13).
It scales each sequence by its own exponent, 23170 / the greatest magnitude, so that a loud one does not take the
bits of a quiet one, and the whole field of the correlation by one. mirai uses neither kernel today, so these
have no client.

The same bits as the scalar loops for every value in range:

- The product, or the conversion of an i32, rounds to nearest even, and so does the product after it: one
  rounding each, no fusing (nvol/floats.py). An i16 is exact in f32.
- To i16 the product v is rounded to the nearest whole number, halves away from zero, as Odin's math.round. The
  CPU's own conversion takes halves to even, so it is not used: v + copysign(h, v) with its fraction dropped,
  h = 0.5 - 2^-25, the f32 just under a half. With 0.5 the f32 under a half, 0.49999997, would sum to 1 (0.99999997
  is a tie, to even) and give 1. With h it sums to 1 - 2^-24, which gives 0; and 0.5 + h is 1 - 2^-25, a tie that goes
  to 1. From 1 on, a value a half or more over a whole number reaches the next one, and one below does not.

What the scalar leaves undefined is settled here, alike on every path: a product past the ends of i16, the
infinities among them, gives the end, -32768 or 32767; a NaN gives 0. x86 drops the fraction of either to -2^31, so
there the product is held to 32767 first (below, -2^31 already saturates to -32768) and the lanes of a NaN are
cleared; A64's conversion saturates and gives 0 by itself.

The greatest magnitude passes over a NaN, as Odin's max does, and is +0 where there is nothing else: a NaN then goes to 0
and the rest of its sequence keeps its scale.

Contract: any n, 0 included; the batches take count a multiple of 16, as the integer FFT does, and any rows. With
nothing to convert nothing is read or written, but the greatest magnitudes are always written. `out` does not
overlap the inputs. scale is the bits of an f32, scales count of them. Any alignment. Which NaN a product
gives on the way back is not specified.

Tails: the last vector backs up to end with the array, and converts again values already converted. Under one
vector AVX2 goes to the SSE2 code, and that takes a value at a time.

Paths: AVX2 (16 values a step), SSE2 (8) on x86_64; NEON (8) on aarch64."""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

MAX, TO_Q15, FROM_Q15, FROM_I32 = "nvol_max_abs_f32", "nvol_f32_to_q15", "nvol_q15_to_f32", "nvol_i32_to_f32"
BATCH = "_batch"
NAMES = (MAX, TO_Q15, FROM_Q15, FROM_I32, MAX + BATCH, TO_Q15 + BATCH, FROM_Q15 + BATCH)
_COLUMN = " Rows of count values, count a multiple of 16; out does not overlap the inputs. Returns 0."
_PLAIN = " Any n; out does not overlap src. Returns 0."
_ROUND = ("rounded to the nearest i16, halves away from zero; past the ends of i16 the end, and 0 for a NaN, the same on "
          "every path.")
DOC = {
    MAX: "out[0] = the greatest |src[i]|, NaN passed over; +0 if there is none." + _PLAIN,
    TO_Q15: "out[i] = src[i] scale (its f32 bits), " + _ROUND + _PLAIN,
    FROM_Q15: "out[i] = f32(src[i]) scale (its f32 bits), src of i16." + _PLAIN,
    FROM_I32: "out[i] = f32(src[i]) scale (its f32 bits), src of i32; each of the two rounded to nearest even." + _PLAIN,
    MAX + BATCH: "out[t] = the greatest |src[e count + t]| of column t, NaN passed over; +0 if there is none." + _COLUMN,
    TO_Q15 + BATCH: "out[e count + t] = src[e count + t] scales[t], " + _ROUND + _COLUMN,
    FROM_Q15 + BATCH: "out[e count + t] = f32(src[e count + t]) scales[t], src of i16." + _COLUMN,
}
ABS, SIGN = 0x7FFF_FFFF, 0x8000_0000
UNDER_HALF = 0x3EFF_FFFF        # 0.5 - 2^-25
MOST = 0x46FF_FE00              # 32767.0


def _params(b, name):
    out, src = b.param("out", MPTR), b.param("src", PTR)
    batch = name.endswith(BATCH)
    if name.startswith(MAX):
        scale = None
    else:
        scale = b.param("scales", PTR) if batch else b.param("scale", U32)
    return (out, src, scale) + ((b.param("rows", USIZE), b.param("count", USIZE)) if batch else (b.param("n", USIZE), None))


def _times(isa, x, y):
    """x y, y the factor from memory: the second one where the assembly can take it from there, the first on SSE2,
    whose product is made in the register it was loaded to."""
    return prim("vmulf32", *((x, y) if isa.name == "avx2" else (y, x)))


def _lane(b, x):
    """u32 lane 0 of a vector."""
    return (prim("lane64_0", b.let("x", x)) & 0xFFFF_FFFF).cast(U32)


def _to_i32(b, isa):
    """The lanes of a product, whole, as i32 that vpacks32 saturates to the answer."""
    sign, under = b.let("sign", prim("vsplat32", SIGN)), b.let("under", prim("vsplat32", UNDER_HALF))
    if isa.name == "neon":
        return lambda v: prim("vcvtf32i32", prim("vaddf32", prim("vor", prim("vand", v, sign), under), v))
    most = b.let("most", prim("vsplat32", MOST))

    def whole(v):
        r = prim("vminf32", prim("vaddf32", prim("vor", prim("vand", v, sign), under), v), most)
        return prim("vand", prim("vcvtf32i32", r), prim("vcmpeqf32", v, v))
    return whole


def _small(b, isa, name, params, lanes):
    """With fewer than `lanes` values: AVX2 hands them to the SSE2 code."""
    n = params[-1]
    with b.if_(n < lanes, likely=False):
        b.ret(Call(f"{name}_sse2", list(params), USIZE))


def to_q15(isa) -> Function:
    name, k, V = TO_Q15, isa.bytes // 4, isa.bytes
    b = _builder(name, isa)
    out, src, scale, n, _ = _params(b, name)
    if k == 8:
        _small(b, isa, name, (out, src, scale, n), 2 * k)
    by = b.let("by", prim("vsplat32", scale))
    whole = _to_i32(b, isa)
    p, q, end = b.var("p", src + 0), b.var("q", out + 0), b.let("end", src + (n << 2))
    if k == 4:
        with b.if_(n < 2 * k, likely=False):
            with b.while_(p < end):
                x = b.let("x", whole(b.let("v", prim("vmulf32", prim("vsplat32", prim("load32u", p)), by))))
                w = b.let("w", prim("lane64_0", prim("vpacks32", x, x)))
                b.store8(q, (w & 0xFF).cast(U8))
                b.store8(q + 1, (w >> 8 & 0xFF).cast(U8))
                b.set(p, p + 4)
                b.set(q, q + 2)
            b.ret(0)
    last = b.let("last", end - 2 * V)

    def step(p, q):
        x, y = (whole(b.let("v", _times(isa, by, prim("load_u", p + o)))) for o in (0, V))
        b.store_vec(q, _packed(isa, b.let("x", x), y))
    with b.while_(p < last):
        step(p, q)
        b.set(p, p + 2 * V)
        b.set(q, q + V)
    step(last, b.let("out_last", out + ((n << 1) - V)))
    b.ret(0)
    return b.build()


def _packed(isa, x, y):
    r = prim("vpacks32", x, y)
    return prim("vperm64_d8", r) if isa.name == "avx2" else r       # x0 y0 | x1 y1, by eights of bytes


def to_q15_batch(isa) -> Function:
    name, V = TO_Q15 + BATCH, isa.bytes
    b = _builder(name, isa)
    out, src, scales, rows, count = _params(b, name)
    whole = _to_i32(b, isa)
    p, q = b.var("p", src + 0), b.var("q", out + 0)
    end, row = b.let("end", src + (rows.wmul(count) << 2)), b.let("row", count << 2)
    with b.while_(p < end):
        c = b.var("c", 0)
        with b.while_(c < row):
            at = b.let("at", scales + c)
            x, y = (whole(b.let("v", _times(isa, prim("load_u", at + o), prim("load_u", p + o)))) for o in (0, V))
            b.store_vec(q, _packed(isa, b.let("x", x), y))
            b.set(p, p + 2 * V)
            b.set(q, q + V)
            b.set(c, c + 2 * V)
    b.ret(0)
    return b.build()


def from_int(isa, name) -> Function:
    """nvol_q15_to_f32 and nvol_i32_to_f32: two vectors a step."""
    k, V = isa.bytes // 4, isa.bytes
    shift = 1 if name == FROM_Q15 else 2                            # log2 of the bytes of a value
    b = _builder(name, isa)
    out, src, scale, n, _ = _params(b, name)
    if k == 8:
        _small(b, isa, name, (out, src, scale, n), k)
    by = b.let("by", prim("vsplat32", scale))
    p, q, end = b.var("p", src + 0), b.var("q", out + 0), b.let("end", src + (n << shift))

    def value(x):
        return prim("vmulf32", *((by, prim("vcvti32f32", x)) if k == 8 else (prim("vcvti32f32", x), by)))
    if k == 4:
        with b.if_(n < k, likely=False):
            with b.while_(p < end):
                x = prim("load32u", p) if shift == 2 else (prim("load16u", p) ^ 0x8000).wsub(0x8000)
                b.store32(q, _lane(b, value(prim("vsplat32", x))))
                b.set(p, p + (1 << shift))
                b.set(q, q + 4)
            b.ret(0)
    size = k << shift                                               # bytes of a vector's values
    last, out_last = b.let("last", end - size), b.let("out_last", out + ((n << 2) - V))

    def step(p, q):
        b.store_vec(q, value(prim("load16sx" if shift == 1 else "load_u", p)))
    left = b.var("left", n)
    with b.while_(left > 2 * k):
        step(p, q)
        step(p + size, q + V)
        b.set(p, p + 2 * size)
        b.set(q, q + 2 * V)
        b.set(left, left - 2 * k)
    with b.if_(left > k):
        step(p, q)
    step(last, out_last)
    b.ret(0)
    return b.build()


def from_q15_batch(isa) -> Function:
    name, V = FROM_Q15 + BATCH, isa.bytes
    b = _builder(name, isa)
    out, src, scales, rows, count = _params(b, name)
    p, q = b.var("p", src + 0), b.var("q", out + 0)
    end, row = b.let("end", src + (rows.wmul(count) << 1)), b.let("row", count << 2)
    with b.while_(p < end):
        c = b.var("c", 0)
        with b.while_(c < row):
            at = b.let("at", scales + c)
            for o in (0, V):
                b.store_vec(q + o, _times(isa, prim("vcvti32f32", prim("load16sx", p + o // 2)), prim("load_u", at + o)))
            b.set(p, p + V)
            b.set(q, q + 2 * V)
            b.set(c, c + 2 * V)
    b.ret(0)
    return b.build()


AHEAD = 8       # sums a step keeps apart: the greater of two takes 4 cycles, and an i5-7400 starts two a cycle


def _greater(b, top, x):
    b.set(top, prim("vmaxf32", b.let("x", x), top))                 # in this order a NaN of x is passed over


def _merge(b, tops):
    while len(tops) > 1:
        half = len(tops) // 2
        for i in range(half):
            b.set(tops[i], prim("vmaxf32", tops[i], tops[i + half]))
        tops = tops[:half]
    return tops[0]


def max_abs(isa) -> Function:
    name, k, V = MAX, isa.bytes // 4, isa.bytes
    b = _builder(name, isa)
    out, src, _, n, _ = _params(b, name)
    if k == 8:
        _small(b, isa, name, (out, src, n), k)
    mask = b.let("mask", prim("vsplat32", ABS))
    p, end = b.var("p", src + 0), b.let("end", src + (n << 2))
    tops = [b.var("top", prim("vzero")) for _ in range(AHEAD)]
    top = tops[0]

    def abs_(v):
        return prim("vand", v, mask) if k == 4 else prim("vand", mask, v)
    if k == 4:
        with b.if_(n < k, likely=False):
            with b.while_(p < end):
                _greater(b, top, abs_(prim("vsplat32", prim("load32u", p))))
                b.set(p, p + 4)
            b.store32(out, _lane(b, top))
            b.ret(0)
    left = b.var("left", n)
    with b.while_(left >= AHEAD * k):
        for i, t in enumerate(tops):
            _greater(b, t, abs_(prim("load_u", p + V * i)))
        b.set(p, p + V * AHEAD)
        b.set(left, left - AHEAD * k)
    _merge(b, tops)
    with b.while_(left >= k):
        _greater(b, top, abs_(prim("load_u", p)))
        b.set(p, p + V)
        b.set(left, left - k)
    _greater(b, top, abs_(prim("load_u", end - V)))
    if k == 8:
        b.set(top, prim("vmaxf32", b.let("x", prim("swap_halves", top)), top))
    for turn in ("4e", "b1"):
        b.set(top, prim("vmaxf32", b.let("x", prim(f"vshuf32_{turn}", top)), top))
    b.store32(out, _lane(b, top))
    b.ret(0)
    return b.build()


def max_abs_batch(isa) -> Function:
    """16 columns at a time from top to bottom, as many rows a step as fill AHEAD vectors."""
    name, V = MAX + BATCH, isa.bytes
    b = _builder(name, isa)
    out, src, _, rows, count = _params(b, name)
    mask = b.let("mask", prim("vsplat32", ABS))
    row = b.let("row", count << 2)
    across = 64 // V
    down = AHEAD // across
    offsets = [0, row, b.let("row2", count << 3), b.let("row3", row + (count << 3))][:down]
    several = b.let("several", count.wmul(4 * down))
    c = b.var("c", 0)

    def abs_(v):
        return prim("vand", v, mask) if V == 16 else prim("vand", mask, v)
    with b.while_(c < row):
        tops = [b.var("top", prim("vzero")) for _ in range(AHEAD)]
        at, left = b.var("at", c), b.var("left", rows)              # an offset: a pointer would end past the array
        with b.while_(left >= down):
            p = b.let("p", src + at)
            for i, o in enumerate(offsets):
                for j in range(across):
                    _greater(b, tops[across * i + j], abs_(prim("load_u", (p + o if i else p) + V * j)))
            b.set(at, at + several)
            b.set(left, left - down)
        for i in range(across, AHEAD):
            b.set(tops[i % across], prim("vmaxf32", tops[i], tops[i % across]))
        with b.while_(left > 0):
            p = b.let("p", src + at)
            for j in range(across):
                _greater(b, tops[j], abs_(prim("load_u", p + V * j)))
            b.set(at, at + row)
            b.set(left, left - 1)
        q = b.let("q", out + c)
        for j in range(across):
            b.store_vec(q + V * j, tops[j])
        b.set(c, c + 64)
    b.ret(0)
    return b.build()


def _builder(name, isa):
    return Builder(f"{name}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                   doc=f"{name}: the {isa.name} lanes ({isa.bytes // 4} values per vector)")


CORES = {MAX: max_abs, TO_Q15: to_q15, FROM_Q15: lambda isa: from_int(isa, FROM_Q15), FROM_I32: lambda isa: from_int(isa, FROM_I32),
         MAX + BATCH: max_abs_batch, TO_Q15 + BATCH: to_q15_batch, FROM_Q15 + BATCH: from_q15_batch}


def dispatcher(mod: Module, arch: str, name: str) -> None:
    """A public entry: once per process the AVX2 or SSE2 core (x86), NEON (aarch64)."""
    b = Builder(name, USIZE, public=True, doc=DOC[name], noinline=True)
    params = [p for p in _params(b, name) if p is not None]
    if arch == "aarch64":
        b.ret(Call(f"{name}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name}_avx2"), (None, f"{name}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name in NAMES:
        for isa in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
            mod.functions.append(CORES[name](ISAS[isa]))
        dispatcher(mod, arch, name)
