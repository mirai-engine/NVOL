"""Eight cascades of biquads side by side over a chunk of samples, in f32 lanes, each filter equal bit
for bit to the scalar loop's.

    nvol_biquad8_f32(x, coeffs, state, stages, frames)
        for each row of x, for each stage, in each of the 8 columns:
            y  = b0 x + z1
            z1 = (b1 x - a1 y) + z2
            z2 = b2 x - a2 y
            x  = y

It is mirai's eq_stages (audio/direct.odin), a cascade of biquads in transposed direct form II: the tone
of a voice, and of each line of the room reverb's network. A filter needs its last sample before the
next, so the lanes go across filters, one a column.

Layout, rows of 8 f32, value i of a row that of filter i:

    x         frames rows, in place
    coeffs    for each stage, five rows: b0, b1, b2, a1, a2
    state     for each stage, two rows: z1, z2; it goes on from one chunk to the next

A caller that keeps the samples of a filter together, its lines `stride` values apart, goes to this layout and back
with nvol_transpose_strided_f32: (x, 8, lines, stride, frames, 8), then (lines, stride, x, 8, 8, frames).

The same bits as the scalar loop: its operations in its order, one rounding each, no fusing
(nvol/floats.py). The order in which stages and rows meet is free, since a stage of a row needs only the
stage before it in the same row and itself in the row before. All eight have the same number of stages. A
stage that passes its input (b0 = 1, the rest 0) does not make up for one that is missing: it turns -0 to +0.

The schedule. z1 of a row waits for a sum, a product, a difference and a sum of the row before: 16 cycles
on an i5-7400, whatever the width. A stage is 9 operations, and that CPU does two a cycle: a row costs
no less than 16 cycles, and from 4 stages on no less than 4.5 a stage. Hence, each measured
(docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md, "O10, the kernel"):

- z1 stays in a register. Through memory the 16 cycles are 22.
- z2 and the coefficients stay in memory. z2 is wanted a row later, so its trip through memory delays
  nothing, and the registers it leaves are for the next point.
- The stages of an iteration work on different rows: the last on row t, the one before it on t + 1, and so
  on. None waits for another of its iteration. The first rows go in, and the last ones out, a stage less
  each.
- 5 stages, the most a client has, are the most of a pass. More go in several passes over x, none under 3
  stages, since a pass of 1 costs almost as much as one of 3.
- Lanes of 4 take the two halves of a row in one iteration up to 3 stages, where one half leaves the CPU
  waiting. From 4 on SSE2 filters one half and then the other; NEON, with 32 registers, both at once.
- Under 4 rows there are not enough for the stages to spread over: a row at a time, state in memory.

Contract: any stages and frames, 0 included (then nothing is read or written); any alignment; x, coeffs
and state do not overlap. A NaN or an infinity stays in its filter; which NaN results is not specified.

Any place gives the same bits, but not the same time. It is least with coeffs and state aligned to 32 and at
different offsets within a page of 4 KiB; at one offset the CPU takes a load of the one for a load of what it has
just stored in the other. On AVX2 that costs 6-13 %, arrays off the 32 bytes up to 17 %, and both 35-39 %.

Subnormals are part of the bits, and a filter that decays to silence reaches them. The kernel neither flushes them nor
changes MXCSR or FPCR: it runs in the mode it is called in, and in each gives what the scalar loop
gives in it. In the default mode an x86 CPU takes many times longer on them, and one filter there slows
all eight. A caller that filters silence should set the flush (FTZ and DAZ, FZ) around its audio, as mirai's
mixer does.

Paths: AVX2 (8 filters a vector), SSE2 (4) on x86_64; NEON (4) on aarch64."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, lor, max_, min_, prim
from ..isa import ISAS

NAME = "nvol_biquad8_f32"
DOC = ("Eight cascades of biquads (transposed direct form II), one a column, over the frames rows of 8 "
       "f32 of x, in place. coeffs: for each stage five rows of 8 (b0, b1, b2, a1, a2); state: two (z1, z2), "
       "carried on from chunk to chunk. Bit for bit the scalar loop; the caller's MXCSR/FPCR decides about "
       "subnormals; which NaN results is not specified. Any counts and alignment; x, coeffs and state do "
       "not overlap. Returns 0.")
MOST = 5                    # stages of a pass
SPREAD = MOST - 1           # the rows a pass takes in before its loop: with fewer, a row at a time
COEFFS, STATE = 160, 64     # bytes of a stage


def _params(b):
    return (b.param("x", MPTR), b.param("coeffs", PTR), b.param("state", MPTR),
            b.param("stages", USIZE), b.param("frames", USIZE))


def core(isa) -> Function:
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({isa.bytes // 4} filters per vector)")
    x, coeffs, state, stages, frames = _params(b)
    vectors = range(0, 32, isa.bytes)                       # of a row, as bytes from its start
    with b.if_(lor(stages.eq(0), frames.eq(0)), likely=False):
        b.ret(0)
    end = b.let("end", x + (frames << 5))
    p = b.var("p", x + 0)
    c, z, left = b.var("c", coeffs + 0), b.var("z", state + 0), b.var("left", stages)

    def times(coeff, v):
        """The same bits either way. NVOL's assembly takes the second factor from memory on AVX2; on SSE2, where
        an operand in memory must be aligned, the product is made in the register the coefficient is loaded to."""
        return prim("vmulf32", *((v, coeff) if isa.name == "avx2" else (coeff, v)))

    def stage(at, v, z1, z2):
        """One stage of one vector, its coefficients from `at`: (y, the new z1, the new z2)."""
        b0, b1, b2, a1, a2 = (prim("load_u", at + 32 * i) for i in range(5))
        y = b.let("y", prim("vaddf32", times(b0, v), z1))
        return (y, prim("vaddf32", prim("vsubf32", times(b1, v), times(a1, y)), z2),
                prim("vsubf32", times(b2, v), times(a2, y)))

    with b.if_(frames < SPREAD, likely=False):
        with b.while_(p < end):
            row = [b.var("v", prim("load_u", p + h)) for h in vectors]
            b.set(c, coeffs + 0)
            b.set(z, state + 0)
            b.set(left, stages)
            with b.while_(left > 0):
                for h, v in zip(vectors, row):
                    y, z1, z2 = stage(c + h, v, prim("load_u", z + h), prim("load_u", z + (32 + h)))
                    b.store_vec(z + h, z1)
                    b.store_vec(z + (32 + h), z2)
                    b.set(v, y)
                b.set(c, c + COEFFS)
                b.set(z, z + STATE)
                b.set(left, left - 1)
            for h, v in zip(vectors, row):
                b.store_vec(p + h, v)
            b.set(p, p + 32)
        b.ret(0)

    def run(k, vectors):
        """The next k stages over every row, for these vectors of it."""
        first = {(h, i): b.var("s", prim("load_u", z + (STATE * i + h))) for h in vectors for i in range(k)}
        given = {(h, i): b.var("w", prim("vzero")) for h in vectors for i in range(k - 1)}      # by stage i, for the next

        def through(h, i, v):
            second = z + (STATE * i + 32 + h)
            y, z1, z2 = stage(c + (COEFFS * i + h), v, first[h, i], prim("load_u", second))
            b.set(first[h, i], z1)
            b.store_vec(second, z2)
            return y

        ahead = k - 1                                       # rows from the last stage's to the first's
        b.set(p, x + 0)
        for t in range(ahead):                              # row t goes through all but its last t + 1 stages
            for h in vectors:
                v = b.let("v", prim("load_u", p + (32 * t + h)))
                for i in range(ahead - t):
                    v = through(h, i, v)
                b.set(given[h, ahead - 1 - t], v)
        stop = b.let("stop", end - 32 * ahead)
        with b.while_(p < stop):
            for h in vectors:
                for i in range(ahead, -1, -1):              # the last first: it takes what the one before gave
                    v = given[h, i - 1] if i else b.let("v", prim("load_u", p + (32 * ahead + h)))
                    y = through(h, i, v)
                    if i == ahead:
                        b.store_vec(p + h, y)
                    else:
                        b.set(given[h, i], y)
            b.set(p, p + 32)
        for t in range(ahead):                              # and those last stages, for the last rows
            for h in vectors:
                v = given[h, ahead - 1 - t]
                for i in range(ahead - t, k):
                    v = through(h, i, v)
                b.store_vec(p + (32 * t + h), v)
        for (h, i), v in first.items():
            b.store_vec(z + (STATE * i + h), v)

    def choose(k, counts):
        if len(counts) > 1:
            with b.if_(k.eq(counts[0])):
                choose(k, counts[:1])
            with b.else_():
                choose(k, counts[1:])
        elif counts[0] <= 3 or isa.name == "neon":
            run(counts[0], vectors)
        else:
            for h in vectors:
                run(counts[0], [h])

    with b.while_(left > 0):
        k = b.var("k", left)
        with b.if_(left > MOST, likely=False):              # 6: 3 and 3; 7: 3 and 4; 9: 4 and 5; 11: 5, 3 and 3
            b.set(k, min_(max_(left, MOST + 3) - MOST, MOST))
        choose(k, (3, 4, 5, 2, 1))
        b.set(c, c + k.wmul(COEFFS))
        b.set(z, z + k.wmul(STATE))
        b.set(left, left - k)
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
