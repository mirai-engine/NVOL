"""The fast Walsh-Hadamard transform of 16 values, for n vectors of them in a row, in f32 lanes, equal bit for
bit to the scalar loop's.

    nvol_fwht16_f32(out, src, n)
        for each 16 values s, for half = 1, 2, 4, 8, for each i with no bit `half`:
            s[i], s[i + half] = s[i] + s[i + half], s[i] - s[i + half]
        then each by 1/4

It is s times the orthonormal Hadamard matrix of 16, whose entry (i, j) is 1/4 with the sign of (-1)^(the ones of
i & j): Sylvester's, in its natural order. Its own inverse. It is mirai's hadamard (audio/reverb_network.odin), which
mixes the 16 lines of a room's reverb once a sample. That needs each result before the next sample, so its n would be
1. mirai runs its loop written out in straight code instead, and this has no client.

The same bits as the scalar loop: its operations stage by stage, one rounding each, and the quarter at the end, where
it rounds only a subnormal (nvol/floats.py). In the stages inside a register, a vector turned so that each lane meets its
partner is added to the vector with the lanes of the differences negated: b + a is a + b, and b' + (-a') with a' the
second of the pair is its difference. It is one shuffle, one sign and one sum a vector, where two shuffles would feed a
sum and a difference.

Contract: any n, 0 included (then nothing is read or written); any alignment; out is src or does not overlap it. A
NaN or an infinity stays in its 16 values; which NaN results is not specified.

The schedule: eight vectors go together, a stage of all before the next: four transforms in lanes of 8, two in lanes of 4,
and what is left one at a time. A transform is a chain of about 30 cycles. One after another they fill the CPU's queue with
operations that wait for it; so ordered, each finds its operands ready or nearly, and on an i5-7400 with AVX2 a transform takes
10.2 cycles and not 12.7 (docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md, "O9, the kernel").

Paths: AVX2 (2 vectors a transform), SSE2 (4) on x86_64; NEON (4) on aarch64."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

NAME = "nvol_fwht16_f32"
DOC = ("The Walsh-Hadamard transform of each of the n vectors of 16 f32 of src, by 1/4 (orthonormal, in the natural "
       "order). Bit for bit the scalar loop; which NaN results is not specified. Any n and alignment; out is src or "
       "does not overlap it. Returns 0.")
MINUS, QUARTER = 0x8000_0000, 0x3E80_0000
AT_ONCE = 4                 # transforms of a step in lanes of 8, half as many in lanes of 4: eight vectors


def _params(b):
    return b.param("out", MPTR), b.param("src", PTR), b.param("n", USIZE)


def core(isa) -> Function:
    V, wide = isa.bytes, isa.bytes == 32
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({64 // V} vectors a transform)")
    out, src, n = _params(b)
    ones = b.let("ones", prim("vconst32x4", 0, MINUS, 0, MINUS))        # the lanes with bit 1 of their index, then 2, 4
    twos = b.let("twos", prim("vconst32x4", 0, 0, MINUS, MINUS))
    turns = [("vshuf32_b1", ones), ("vshuf32_4e", twos)]
    if wide:
        turns.append(("swap_halves", b.let("fours", prim("vconst32x8", 0, 0, 0, 0, MINUS, MINUS, MINUS, MINUS))))
    quarter = b.let("quarter", prim("vsplat32", QUARTER))
    p, q, left = b.var("p", src + 0), b.var("q", out + 0), b.var("left", n)

    def transforms(k):
        """k vectors of 16, a stage of all of them before the next stage."""
        at = [64 * t + o for t in range(k) for o in range(0, 64, V)]
        v = [b.let("x", prim("load_u", p + o)) for o in at]
        for turn, minus in turns:
            v = [b.let("x", prim("vaddf32", prim(turn, x), prim("vxor", x, minus))) for x in v]
        for half in (1, 2)[:1 if wide else 2]:                          # the stages between registers
            v = [b.let("y", prim("vsubf32", v[i - half], x) if i & half else prim("vaddf32", x, v[i + half]))
                 for i, x in enumerate(v)]
        for o, x in zip(at, v):
            b.store_vec(q + o, prim("vmulf32", x, quarter))
        b.set(p, p + 64 * k)
        b.set(q, q + 64 * k)
        b.set(left, left - k)

    with b.while_(left >= AT_ONCE * V // 32):
        transforms(AT_ONCE * V // 32)
    with b.while_(left > 0):
        transforms(1)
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
