"""Batched complex FFT in f32 lanes, equal bit for bit to the scalar transform of each lane.

    nvol_fft_complex_batch(data, m, count, reverse, twiddle, inverse)

transforms `count` sequences of `m` complex f32 values at once, in place, with the radix-4
butterflies (and the trailing radix-2 stage of an odd log2 m) of mirai's `fft_complex`
(std/math/fft.odin), whose result it gives bit for bit (nvol/oracle_fft.py is the scalar loop).

Layout ("planar batch"): element e of every transform is one row of 2 * count f32, the count
real parts then the count imaginary parts, so `data` holds m rows of 8 * count bytes. Each vector
lane is one transform: every lane runs the scalar's operations on its own values, in the same
order, one rounding each (nvol/floats.py), so the vector width cannot change a bit. A twiddle is
the same for every lane (its u32 bits splatted), the scalar's -sign*w is a sign-bit XOR (exact),
and the bit reversal swaps whole rows. A grid of interleaved complex rows reaches this layout by
a gather (copies: for the columns, row y's values split into element y's real and imaginary
parts; for the rows, a transpose), as mirai's 2D transforms already gather their columns.

Contract: m a power of two (1 included: nothing to do); count a multiple of 8 (one AVX2
vector) and at least 8; reverse m u32 (the bit reversal of log2 m bits); twiddle m/2 complex f32
(e^(-2*pi*i*k/m), the caller's table: nvol computes no transcendental); inverse 0 (forward,
mirai's sign -1) or 1 (inverse, sign +1). Neither direction scales. The data should hold no NaN
(its bits differ between ISAs: nvol/floats.py).

Each 8 * count-byte row is walked one vector of lanes at a time: the whole transform of V/4
lanes (m rows of two vectors, 8 KiB for m = 128 on AVX2) runs before the next, so it stays in L1.

Paths: AVX2 (8 lanes), SSE2 (4) on x86_64, the baseline needing nothing else; NEON (4) on
aarch64. They give the same bits as each other and as the scalar loop."""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

NAME = "nvol_fft_complex_batch"
DOC = ("count complex f32 transforms of size m at once, in place, in the planar batch layout "
       "(per element: count real parts, then count imaginary parts); bit for bit mirai's scalar "
       "fft_complex of each. count a multiple of 8; reverse m u32; twiddle m/2 complex f32; "
       "inverse 0 forward (sign -1) or 1 inverse. Returns 0.")
SIGN = 0x8000_0000


def _params(b):
    return (b.param("data", MPTR), b.param("m", USIZE), b.param("count", USIZE),
            b.param("reverse", PTR), b.param("twiddle", PTR), b.param("inverse", U32))


def _cmul(b, ar, ai, wr, wi, n):
    """(ar + i ai)(wr + i wi) as the scalar writes it: ar*wr - ai*wi, ar*wi + ai*wr."""
    f = lambda name, *a: prim(name, *a)
    re = b.let(f"{n}r", f("vsubf32", f("vmulf32", ar, wr), f("vmulf32", ai, wi)))
    im = b.let(f"{n}i", f("vaddf32", f("vmulf32", ar, wi), f("vmulf32", ai, wr)))
    return re, im


def _splat(b, tw, off, neg, n):
    """The twiddle at byte offset off: (re, im) splatted; im's sign flipped by the mask neg."""
    wr = b.let(f"{n}r", prim("vsplat32", prim("load32u", tw + off)))
    wi = b.let(f"{n}i", prim("vxor", prim("vsplat32", prim("load32u", tw + off + 4)), neg))
    return wr, wi


def core(isa) -> Function:
    V = isa.bytes
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({V // 4} transforms per pass)")
    data, m, count, rev, tw, inv = _params(b)
    row = b.let("row", count << 3)                 # bytes of one element of every transform
    half = b.let("half", count << 2)               # real parts, then imaginary parts
    total = b.let("total", m.wmul(row))

    # bit reversal: whole rows (every transform at once), vector by vector
    i = b.var("i", 0)
    with b.while_(i < m):
        j = b.let("j", prim("load32u", rev + (i << 2)).cast(USIZE))
        with b.if_(j > i):
            pi = b.let("pi", data + i.wmul(row))
            pj = b.let("pj", data + j.wmul(row))
            o = b.var("o", 0)
            with b.while_(o < row):
                x = b.let("x", prim("load_u", pi + o))
                y = b.let("y", prim("load_u", pj + o))
                b.store_vec(pi + o, y)
                b.store_vec(pj + o, x)
                b.set(o, o + V)
        b.set(i, i + 1)

    # -sign*w: w forward, -w inverse (the twiddle's imaginary part, and the quarter turn's real
    # part: vr = -sign*xi); sign*w: the other way (vi = sign*xr)
    neg = b.let("neg", prim("vsplat32", inv << 31))
    pos = b.let("pos", prim("vsplat32", (inv << 31) ^ SIGN))

    c = b.var("c", 0)
    with b.while_(c < half):                       # V/4 transforms per pass
        p = b.let("p", data + c)
        l = b.var("l", 1)
        lb = b.var("lb", row)                      # l rows, in bytes
        ts1 = b.var("ts1", m << 2)                 # 8 * m/(2l): twiddle step of w1, in bytes
        ts2 = b.var("ts2", m << 1)                 # 8 * m/(4l): of w2
        with b.while_((l << 2) <= m):
            stride = b.let("stride", lb << 2)
            k = b.var("k", 0)
            ko = b.var("ko", 0)
            t1 = b.var("t1", 0)
            t2 = b.var("t2", 0)
            with b.while_(k < l):
                w1r, w1i = _splat(b, tw, t1, neg, "w1")
                w2r, w2i = _splat(b, tw, t2, neg, "w2")
                off = b.var("off", ko)
                with b.while_(off < total):
                    q0 = b.let("q0", p + off)
                    q1 = b.let("q1", q0 + lb)
                    q2 = b.let("q2", q1 + lb)
                    q3 = b.let("q3", q2 + lb)
                    a = [(b.let(f"a{n}r", prim("load_u", q)), b.let(f"a{n}i", prim("load_u", q + half)))
                         for n, q in enumerate((q0, q1, q2, q3))]
                    t1r, t1i = _cmul(b, *a[1], w1r, w1i, "t1")
                    t3r, t3i = _cmul(b, *a[3], w1r, w1i, "t3")
                    (a0r, a0i), (a2r, a2i) = a[0], a[2]
                    b0r, b0i = b.let("b0r", prim("vaddf32", a0r, t1r)), b.let("b0i", prim("vaddf32", a0i, t1i))
                    b1r, b1i = b.let("b1r", prim("vsubf32", a0r, t1r)), b.let("b1i", prim("vsubf32", a0i, t1i))
                    b2r, b2i = b.let("b2r", prim("vaddf32", a2r, t3r)), b.let("b2i", prim("vaddf32", a2i, t3i))
                    b3r, b3i = b.let("b3r", prim("vsubf32", a2r, t3r)), b.let("b3i", prim("vsubf32", a2i, t3i))
                    ur, ui = _cmul(b, b2r, b2i, w2r, w2i, "u")
                    xr, xi = _cmul(b, b3r, b3i, w2r, w2i, "x")
                    vr = b.let("vr", prim("vxor", xi, neg))      # -sign*xi
                    vi = b.let("vi", prim("vxor", xr, pos))      # sign*xr
                    for q, (er, ei) in ((q0, (prim("vaddf32", b0r, ur), prim("vaddf32", b0i, ui))),
                                        (q2, (prim("vsubf32", b0r, ur), prim("vsubf32", b0i, ui))),
                                        (q1, (prim("vaddf32", b1r, vr), prim("vaddf32", b1i, vi))),
                                        (q3, (prim("vsubf32", b1r, vr), prim("vsubf32", b1i, vi)))):
                        b.store_vec(q, er)
                        b.store_vec(q + half, ei)
                    b.set(off, off + stride)
                b.set(k, k + 1)
                b.set(ko, ko + row)
                b.set(t1, t1 + ts1)
                b.set(t2, t2 + ts2)
            b.set(l, l << 2)
            b.set(lb, lb << 2)
            b.set(ts1, ts1 >> 2)
            b.set(ts2, ts2 >> 2)
        # the trailing radix-2 stage (log2 m odd): its twiddle step, 8 * m/(2l), is ts1
        with b.if_((l << 1) <= m):
            stride = b.let("stride2", lb << 1)
            k = b.var("k2", 0)
            ko = b.var("ko2", 0)
            t = b.var("t", 0)
            with b.while_(k < l):
                wr, wi = _splat(b, tw, t, neg, "w")
                off = b.var("off2", ko)
                with b.while_(off < total):
                    qa = b.let("qa", p + off)
                    qb = b.let("qb", qa + lb)
                    br, bi = b.let("br", prim("load_u", qb)), b.let("bi", prim("load_u", qb + half))
                    tr, ti = _cmul(b, br, bi, wr, wi, "t")
                    ar, ai = b.let("ar", prim("load_u", qa)), b.let("ai", prim("load_u", qa + half))
                    b.store_vec(qa, prim("vaddf32", ar, tr))
                    b.store_vec(qa + half, prim("vaddf32", ai, ti))
                    b.store_vec(qb, prim("vsubf32", ar, tr))
                    b.store_vec(qb + half, prim("vsubf32", ai, ti))
                    b.set(off, off + stride)
                b.set(k, k + 1)
                b.set(ko, ko + row)
                b.set(t, t + ts1)
        b.set(c, c + V)
    b.ret(0)
    return b.build()


def dispatcher(mod: Module, arch: str) -> None:
    """The public entry: once per process the AVX2 or SSE2 core (x86), NEON (aarch64)."""
    b = Builder(NAME, USIZE, public=True, doc=DOC, noinline=True)
    params = list(_params(b))
    if arch == "aarch64":
        b.ret(Call(f"{NAME}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{NAME}_avx2"), (None, f"{NAME}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
        mod.functions.append(core(ISAS[name]))
    dispatcher(mod, arch)
