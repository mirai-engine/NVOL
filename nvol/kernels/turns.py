"""The cosine and the sine of angles in turns, f64 in, f32 out, the same bits on every path.

    nvol_cossin_turns(out, t, n)        out[2i], out[2i + 1] = cos(2 pi t[i]), sin(2 pi t[i])

A spectral sea turns every mode by its phase at each step, and mirai's rollback compares the hashes
of machines, while the sine of a C library differs in its last bit from one system to another. This
one is made of f64 sums, differences and products, one rounding each (nvol/floats.py), in a fixed
order, so it is the same everywhere, and the same as mirai's scalar form (std/math/deterministic.odin,
sincos_turns_det).

    k = 4 t + 2^52              4 t rounded to a whole number (ties to even), left in the low bits
    r = (t - (k - 2^52) / 4) 2 pi                                         |r| <= pi / 4
    s = r (1 + z (-1/3! + z (1/5! - ... + z / 13!))),    z = r r
    c =    1 + z (-1/2! + z (1/4! - ... + z / 12!))

- The reduction is exact: k - 2^52, its quarter and the difference (Sterbenz) are representable, so
  2 pi rounds once and no part of pi is lost, as an angle in radians would lose it.
- The first terms left out are r^15 / 15! < 2.1e-14 and r^14 / 14! < 4e-13: about a hundred
  thousandth of a unit in the last place of the f32 each result rounds to.
- An odd quadrant (k & 1) swaps the two; the sine is negative in the quadrants 2 and 3 (k & 2), the
  cosine in 1 and 2 ((k + 1) & 2). It is done on the bits, with no branch.

Contract: t in [0, 1), not checked; n a multiple of 4, and it may be 0; out 2 n f32, not overlapping t.

Paths: AVX2 (4 angles per vector), SSE2 (2) on x86_64; NEON (2) on aarch64."""
from __future__ import annotations

import math
import struct

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

NAME = "nvol_cossin_turns"
DOC = ("out[2i], out[2i + 1] = cos and sin of 2 pi t[i] (t f64 in [0, 1), out f32), within 0.50001 "
       "units in the last place; the same bits on every path. n a multiple of 4. Returns 0.")
WHOLE = 2.0 ** 52
SIN = tuple((-1) ** k / math.factorial(2 * k + 1) for k in range(7))      # of r^1, r^3, ... r^13
COS = tuple((-1) ** k / math.factorial(2 * k) for k in range(7))          # of r^0, r^2, ... r^12


def _params(b):
    return b.param("out", MPTR), b.param("t", PTR), b.param("n", USIZE)


def _const64(bits: int):
    lo, hi = bits & 0xFFFF_FFFF, bits >> 32
    return prim("vconst32x4", lo, hi, lo, hi)


def _f64(x: float):
    return _const64(struct.unpack("<Q", struct.pack("<d", x))[0])


def core(isa) -> Function:
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({isa.bytes // 8} angles per vector)")
    out, t, n = _params(b)
    f = prim
    end = b.let("end", n << 3)                 # bytes of t, and of out: 8 an angle
    whole = b.let("whole", _f64(WHOLE))
    four, quarter = b.let("four", _f64(4.0)), b.let("quarter", _f64(0.25))
    tau = b.let("tau", _f64(2 * math.pi))
    sines = [b.let(f"s{k}", _f64(c)) for k, c in enumerate(SIN)]
    cosines = [b.let(f"c{k}", _f64(c)) for k, c in enumerate(COS)]
    one, ones = b.let("uno", _const64(1)), b.let("ones", _const64((1 << 64) - 1))
    sign = b.let("sign", _const64(1 << 63))
    x = b.var("x", 0)
    with b.while_(x < end):
        turn = b.let("turn", f("load_u", t + x))
        k = b.let("k", f("vaddf64", f("vmulf64", turn, four), whole))
        r = b.let("r", f("vmulf64", f("vsubf64", turn, f("vmulf64", f("vsubf64", k, whole), quarter)), tau))
        z = b.let("z", f("vmulf64", r, r))

        def horner(name, terms):
            p = terms[-1]
            for c in reversed(terms[:-1]):
                p = b.let(name, f("vaddf64", f("vmulf64", p, z), c))
            return p
        s = b.let("sn", f("vmulf64", horner("p", sines), r))
        c = horner("q", cosines)
        even = b.let("even", f("vadd64", f("vand", k, one), ones))        # 0 in an odd quadrant, else ~0
        swap = b.let("swap", f("vandnot", f("vxor", s, c), even))
        s_neg = f("vand", f("vshl64_62", k), sign)
        c_neg = f("vand", f("vshl64_62", f("vadd64", k, one)), sign)
        s = b.let("sv", f("vxor", f("vxor", s, swap), s_neg))
        c = b.let("cv", f("vxor", f("vxor", c, swap), c_neg))
        b.store_vec(out + x, f("vcvtf64f32x2", c, s))
        b.set(x, x + isa.bytes)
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
