"""Batched complex FFT in Q15 (i16 lanes): the integer counterpart of nvol/kernels/fft.py.

    nvol_fft_complex_batch_q15(data, m, count, reverse, twiddle, inverse)

The same transform (radix-4 butterflies on bit-reversed data, a trailing radix-2 stage when
log2 m is odd) in fixed point: values are i16 in Q15, twiddles are Q15 (round(32767 cos),
round(32767 sin) of -2*pi*k/m: the caller's table, held to +-32767), every product is pmulhrsw
(nvol/ints16.py: (a*b + 2^14) >> 15) and every sum saturates. To keep within 16 bits each stage
scales its inputs, by 1/4 before a radix-4 butterfly (whose outputs can be four times its
inputs) and 1/2 before the radix-2 one (an arithmetic shift, rounding toward minus infinity), so
the result is the DFT divided by m, in both directions.

Bits. Integers round only where the primitives say, the same way on every ISA, so every path
(SSE2 with pmulhrsw emulated, SSSE3, AVX2, NEON) gives the same bits as each other and as the
integer oracle (nvol/oracle_fft.py fft_q15). Those bits are not the f32 transform's: the
error against the exact DFT is what this variant trades for twice the lanes per vector
(docs/benchmarks: its SNR by size and data).

Range. A complex input of magnitude at most 32767 (each part at most 23170 keeps that for any
phase) never saturates but by rounding; the caller scales its data in (a block exponent: the
whole batch, or each transform its own, since each lane is one transform) and out (times m).

Layout: as nvol_fft_complex_batch with i16: element e of every transform is one row of
2 * count i16, the count real parts then the count imaginary parts. Contract: m a power of two;
count a multiple of 16 (one AVX2 vector) and at least 16; reverse m u32; twiddle m/2 complex
i16 in [-32767, 32767]; inverse 0 or 1."""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

NAME = "nvol_fft_complex_batch_q15"
DOC = ("count complex Q15 (i16) transforms of size m at once, in place, planar batch layout "
       "(per element: count real parts, then count imaginary parts), scaled by 1/m; the same bits "
       "on every ISA. count a multiple of 16; reverse m u32; twiddle m/2 complex i16 in "
       "[-32767, 32767]; inverse 0 forward or 1 inverse. Returns 0.")


def _params(b):
    return (b.param("data", MPTR), b.param("m", USIZE), b.param("count", USIZE),
            b.param("reverse", PTR), b.param("twiddle", PTR), b.param("inverse", U32))


def _cmul(b, ar, ai, wr, wi, n):
    """(ar + i ai)(wr + i wi) in Q15: ar*wr - ai*wi, ar*wi + ai*wr, products rounded, sums
    saturated."""
    m = lambda x, y: prim("vmulhrs16", x, y)
    re = b.let(f"{n}r", prim("vsubs16", m(ar, wr), m(ai, wi)))
    im = b.let(f"{n}i", prim("vadds16", m(ar, wi), m(ai, wr)))
    return re, im


def _splat(b, tw, off, flip, inv, n):
    """The twiddle at byte offset off, (re, im) splatted; im negated (mod 2^16) when flip, a
    u32 of 0 or 0xFFFF (its twiddles are within +-32767: the negation is exact)."""
    wr = b.let(f"{n}r", prim("vsplat16", prim("load16u", tw + off)))
    wi = b.let(f"{n}i", prim("vsplat16", (prim("load16u", tw + off + 2) ^ flip) + inv))
    return wr, wi


def core(isa) -> Function:
    V = isa.bytes
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({V // 2} transforms per pass)")
    data, m, count, rev, tw, inv = _params(b)
    row = b.let("row", count << 2)                 # bytes of one element of every transform
    half = b.let("half", count << 1)
    total = b.let("total", m.wmul(row))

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

    # -sign*w: w forward, -w inverse, on the twiddle (scalar) and on the quarter turn's real part
    # (vr = -sign*xi); sign*xr the other way. A vector negation saturates: (x ^ s) - s with s all
    # ones is ~x + 1, saturated (-(-32768) = 32767)
    flip = b.let("flip", inv.wmul(0xFFFF))
    s_neg = b.let("s_neg", prim("vsplat16", flip))                  # 0 forward, -1 inverse
    s_pos = b.let("s_pos", prim("vsplat16", flip ^ 0xFFFF))         # -1 forward, 0 inverse

    def negate_if(x, s, n):
        return b.let(n, prim("vsubs16", prim("vxor", x, s), s))

    c = b.var("c", 0)
    with b.while_(c < half):
        p = b.let("p", data + c)
        l = b.var("l", 1)
        lb = b.var("lb", row)
        ts1 = b.var("ts1", m << 1)                 # 4 * m/(2l): twiddle step of w1, in bytes
        ts2 = b.var("ts2", m)                      # 4 * m/(4l)
        with b.while_((l << 2) <= m):
            stride = b.let("stride", lb << 2)
            k = b.var("k", 0)
            ko = b.var("ko", 0)
            t1 = b.var("t1", 0)
            t2 = b.var("t2", 0)
            with b.while_(k < l):
                w1r, w1i = _splat(b, tw, t1, flip, inv, "w1")
                w2r, w2i = _splat(b, tw, t2, flip, inv, "w2")
                off = b.var("off", ko)
                with b.while_(off < total):
                    q0 = b.let("q0", p + off)
                    q1 = b.let("q1", q0 + lb)
                    q2 = b.let("q2", q1 + lb)
                    q3 = b.let("q3", q2 + lb)
                    a = [(b.let(f"a{n}r", prim("vsra16_2", prim("load_u", q))),
                          b.let(f"a{n}i", prim("vsra16_2", prim("load_u", q + half))))
                         for n, q in enumerate((q0, q1, q2, q3))]
                    t1r, t1i = _cmul(b, *a[1], w1r, w1i, "t1")
                    t3r, t3i = _cmul(b, *a[3], w1r, w1i, "t3")
                    (a0r, a0i), (a2r, a2i) = a[0], a[2]
                    add = lambda x, y: prim("vadds16", x, y)
                    sub = lambda x, y: prim("vsubs16", x, y)
                    b0r, b0i = b.let("b0r", add(a0r, t1r)), b.let("b0i", add(a0i, t1i))
                    b1r, b1i = b.let("b1r", sub(a0r, t1r)), b.let("b1i", sub(a0i, t1i))
                    b2r, b2i = b.let("b2r", add(a2r, t3r)), b.let("b2i", add(a2i, t3i))
                    b3r, b3i = b.let("b3r", sub(a2r, t3r)), b.let("b3i", sub(a2i, t3i))
                    ur, ui = _cmul(b, b2r, b2i, w2r, w2i, "u")
                    xr, xi = _cmul(b, b3r, b3i, w2r, w2i, "x")
                    vr = negate_if(xi, s_neg, "vr")
                    vi = negate_if(xr, s_pos, "vi")
                    for q, (er, ei) in ((q0, (add(b0r, ur), add(b0i, ui))), (q2, (sub(b0r, ur), sub(b0i, ui))),
                                        (q1, (add(b1r, vr), add(b1i, vi))), (q3, (sub(b1r, vr), sub(b1i, vi)))):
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
        with b.if_((l << 1) <= m):
            stride = b.let("stride2", lb << 1)
            k = b.var("k2", 0)
            ko = b.var("ko2", 0)
            t = b.var("t", 0)
            with b.while_(k < l):
                wr, wi = _splat(b, tw, t, flip, inv, "w")
                off = b.var("off2", ko)
                with b.while_(off < total):
                    qa = b.let("qa", p + off)
                    qb = b.let("qb", qa + lb)
                    br = b.let("br", prim("vsra16_1", prim("load_u", qb)))
                    bi = b.let("bi", prim("vsra16_1", prim("load_u", qb + half)))
                    tr, ti = _cmul(b, br, bi, wr, wi, "t")
                    ar = b.let("ar", prim("vsra16_1", prim("load_u", qa)))
                    ai = b.let("ai", prim("vsra16_1", prim("load_u", qa + half)))
                    b.store_vec(qa, prim("vadds16", ar, tr))
                    b.store_vec(qa + half, prim("vadds16", ai, ti))
                    b.store_vec(qb, prim("vsubs16", ar, tr))
                    b.store_vec(qb + half, prim("vsubs16", ai, ti))
                    b.set(off, off + stride)
                b.set(k, k + 1)
                b.set(ko, ko + row)
                b.set(t, t + ts1)
        b.set(c, c + V)
    b.ret(0)
    return b.build()


def dispatcher(mod: Module, arch: str) -> None:
    b = Builder(NAME, USIZE, public=True, doc=DOC, noinline=True)
    params = list(_params(b))
    if arch == "aarch64":
        b.ret(Call(f"{NAME}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{NAME}_avx2"), (prim("cpu_ssse3"), f"{NAME}_ssse3"),
               (None, f"{NAME}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name in (("sse2", "ssse3", "avx2") if arch == "x86_64" else ("neon",)):
        mod.functions.append(core(ISAS[name]))
    dispatcher(mod, arch)
