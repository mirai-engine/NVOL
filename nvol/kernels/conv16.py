"""13x13 correlation in Q15 (i16 inputs, i32 sums): the integer counterpart of
nvol/kernels/conv.py.

    nvol_conv13_q15(out, src, taps, w, h)

out[y][x] = sum over dy, dx of taps[dy][dx] * src[y + dy][x + dx], exact in i32. Integer sums do
not depend on their order, so the kernel is free to take two taps per instruction: pmaddwd
(nvol/ints16.py vmaddwd) multiplies the pairs (src[x+dx], src[x+dx+1]) of 4 outputs by the
splatted pair (taps[dx], taps[dx+1]) and adds each pair's products; the 13th tap pairs with a
zero lane, so nothing past a padded row is read. The result is the same on every ISA and in the
oracle (nvol/oracle_fft.py conv13_q15).

Layout: src (w + 12) x (h + 12) i16 row-major (6 cells of padding each side); taps 169 i16
row-major; out w x h i32 row-major. The caller picks the scales (Q15 taps, its data's own
exponent) and converts back.

Contract: w a multiple of 16 (one AVX2 vector of i16) and at least 16; h at least 1; no sum
outside i32 (sum |taps| * max |src| < 2^31: taps whose absolute values add up to at most 65535
over any 16-bit data); no pair of four -32768 (pmaddwd's one wrap).

Paths: AVX2 (16 outputs per pass), SSE2 (8), NEON (8). The unpacks interleave per 128-bit lane, so
on AVX2 the two accumulators hold outputs {0-3, 8-11} and {4-7, 12-15}: vperm2i128 puts them in
order for the stores."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

NAME = "nvol_conv13_q15"
DOC = ("out[y][x] = sum over dy, dx of taps[dy][dx] * src[y+dy][x+dx] (13x13; i16 in, exact i32 "
       "out; the same bits on every ISA). src (w+12) x (h+12) i16, taps 169 i16, out w x h i32, "
       "row-major; w a multiple of 16; no sum outside i32. Returns 0.")
K = 13


def _params(b):
    return (b.param("out", MPTR), b.param("src", PTR), b.param("taps", PTR),
            b.param("w", USIZE), b.param("h", USIZE))


def core(isa) -> Function:
    V = isa.bytes
    wide = V == 32
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({V // 2} outputs per pass)")
    out, src, taps, w, h = _params(b)
    pitch = b.let("pitch", (w + (K - 1)) << 1)     # bytes of a padded row
    width = b.let("width", w << 1)                 # bytes of an input row's outputs (i16)
    zero = b.let("zero", prim("vsplat32", 0))
    y = b.var("y", 0)
    srow = b.var("srow", 0)
    orow = b.var("orow", 0)                        # bytes into out (i32)
    with b.while_(y < h):
        x = b.var("x", 0)                          # bytes into the row (i16)
        with b.while_(x < width):
            lo = b.var("lo", zero)                 # i32 outputs 0-3 (and 8-11 on AVX2)
            hi = b.var("hi", zero)                 # 4-7 (12-15)
            s = b.var("s", srow + x)
            t = b.var("t", 0)
            dy = b.var("dy", 0)
            with b.while_(dy < K):
                p = b.let("p", src + s)
                q = b.let("q", taps + t)
                for pair in range(7):
                    dx = 2 * pair
                    a = prim("load_u", p + 2 * dx if dx else p)
                    if pair < 6:
                        c = b.let(f"c{pair}", prim("load_u", p + 2 * dx + 2))
                        tap = prim("vsplat32", prim("load32u", q + 2 * dx if dx else q))
                    else:                          # the 13th tap, beside a zero lane
                        c = zero
                        tap = prim("vsplat32", prim("load16u", q + 2 * dx))
                    av = b.let(f"av{pair}", a)
                    tv = b.let(f"tv{pair}", tap)
                    b.set(lo, prim("vadd32", lo, prim("vmaddwd", prim("unpacklo16", av, c), tv)))
                    b.set(hi, prim("vadd32", hi, prim("vmaddwd", prim("unpackhi16", av, c), tv)))
                b.set(s, s + pitch)
                b.set(t, t + 2 * K)
                b.set(dy, dy + 1)
            o = b.let("o", out + (orow + (x << 1)))
            if wide:
                b.store_vec(o, prim("vperm128_20", lo, hi))
                b.store_vec(o + 32, prim("vperm128_31", lo, hi))
            else:
                b.store_vec(o, lo)
                b.store_vec(o + 16, hi)
            b.set(x, x + V)
        b.set(srow, srow + pitch)
        b.set(orow, orow + (w << 2))
        b.set(y, y + 1)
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
    f.ifunc = [(prim("cpu_avx2"), f"{NAME}_avx2"), (None, f"{NAME}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
        mod.functions.append(core(ISAS[name]))
    dispatcher(mod, arch)
