"""13x13 correlation in f32 lanes, equal bit for bit to the scalar loop of each output.

    nvol_conv13_f32(out, src, taps, w, h)

out[y][x] = sum over dy, then dx (0..12) of taps[dy][dx] * src[y + dy][x + dx], accumulated from
+0 in that order: mirai's Appendix ripple operator (plugins/physics/runtime/sim/fluid_ripples.odin,
`sum += taps[di]*row[di]`), whose result it gives bit for bit (nvol/oracle_fft.py conv13).

src is the input with 6 cells of padding on every side, (w + 12) x (h + 12) f32 row-major; taps
169 f32 row-major; out w x h f32 row-major. Each vector lane is one output x: the lanes run the
scalar's multiply and add for their own output, tap after tap in the scalar's order, one rounding
each (nvol/floats.py), so the vector width cannot change a bit. A tap is the same for every lane
(its u32 bits splatted).

Contract: w a multiple of 8 (one AVX2 vector) and at least 8; h at least 1. No NaN in the data
(its bits differ between ISAs).

Paths: AVX2 (8 outputs per vector), SSE2 (4) on x86_64; NEON (4) on aarch64."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

NAME = "nvol_conv13_f32"
DOC = ("out[y][x] = sum over dy then dx of taps[dy][dx] * src[y+dy][x+dx] (13x13, f32, from +0 in "
       "that order): bit for bit the scalar loop. src (w+12) x (h+12), taps 169, out w x h, "
       "row-major; w a multiple of 8. Returns 0.")
K = 13


def _params(b):
    return (b.param("out", MPTR), b.param("src", PTR), b.param("taps", PTR),
            b.param("w", USIZE), b.param("h", USIZE))


def core(isa) -> Function:
    V = isa.bytes
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({V // 4} outputs per vector)")
    out, src, taps, w, h = _params(b)
    pitch = b.let("pitch", (w + (K - 1)) << 2)     # bytes of a padded row
    width = b.let("width", w << 2)                 # bytes of an output row
    zero = b.let("zero", prim("vsplat32", 0))
    y = b.var("y", 0)
    srow = b.var("srow", 0)                        # byte offset of padded row y
    orow = b.var("orow", 0)                        # of output row y
    with b.while_(y < h):
        x = b.var("x", 0)
        with b.while_(x < width):
            acc = b.var("acc", zero)
            s = b.var("s", srow + x)               # padded row y + dy, at column x
            t = b.var("t", 0)                      # taps row dy
            dy = b.var("dy", 0)
            with b.while_(dy < K):
                p = b.let("p", src + s)
                q = b.let("q", taps + t)
                for dx in range(K):
                    tap = prim("vsplat32", prim("load32u", q + 4 * dx if dx else q))
                    v = prim("load_u", p + 4 * dx if dx else p)
                    b.set(acc, prim("vaddf32", acc, prim("vmulf32", tap, v)))
                b.set(s, s + pitch)
                b.set(t, t + 4 * K)
                b.set(dy, dy + 1)
            b.store_vec(out + (orow + x), acc)
            b.set(x, x + V)
        b.set(srow, srow + pitch)
        b.set(orow, orow + width)
        b.set(y, y + 1)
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
