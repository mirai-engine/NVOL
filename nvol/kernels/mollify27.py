"""A row of the 3 x 3 x 3 mollifier [1 2 1]^3 / 64 of a field between walls, in f32 lanes, each cell
equal bit for bit to the scalar loop's.

    nvol_mollify27_row_f32(out, field, solid, near_wall, stride_y, stride_z, n)
        out[i] = (sum over dk, then dj, then di, each from -1 to 1, of
                  (2 - |di|)(2 - |dj|)(2 - |dk|) at(i, di, dj, dk)) / 64    0 where i is a wall

It is mirai's vof_mollify (plugins/physics/runtime/sim/fluid_vof_forces.odin): the smoothed volume
fraction c~ whose gradient gives the surface tension of a volume of fluid its normals.

at(i, di, dj, dk) is field at the first of these cells that is not a wall, else field[i]:

    (di, dj, dk)    (0, dj, dk)    (di, dj, 0)    (0, dj, 0)

so a wall neighbour takes the cell mirrored across the wall, at its own height: a level surface
meets a wall level. What replaces a wall depends on the cell that asks, not on the wall alone, so no
field padded once with mirrored values can stand for the rule.

Layout. field (f32) and solid (u32: all ones a wall, else 0) are grids of the same shape, the neighbour
(di, dj, dk) of a cell at di + dj stride_y + dk stride_z cells from it, padded with a cell of wall on
every side: the row and its eight neighbours are readable from cell -1 to cell n. out (f32) and
near_wall (u8: not 0 where one of the cell's 27, itself included, is a wall) hold the n cells. Where the
walls do not move, solid and near_wall are made once.

The two ways of a vector:

- no wall near any of its cells: 27 terms from straight neighbours, no mask;
- else, and at the tail of a row, each term is chosen by masks. The last two choices do not depend on
  dk, so they are made once for the nine (di, dj) and serve the three slabs: 38 selects a vector where
  four for each term would be 108.

The same bits as the scalar loop:

- the terms in the loop's order, one rounding each, no fusing (nvol/floats.py);
- the loop starts at +0, so 27 terms of -0 give it +0. Here the sum starts at its first term, which
  gives -0 for those and the same bits for any others, and a sum equal to 0 gives +0. An addition of
  +0 would do, but MSVC removes it (docs/TOOLCHAINS.md, T26);
- the separable form, [1 2 1] three times, has 9 terms and other bits;
- the product by 1/64 rounds as the division by 64 does: both are the same exact value, rounded once.

Contract: any n, 0 included; out overlaps no other array (the last vector of a row whose length is not
a multiple of the lanes covers cells already written, and computes them again); no NaN in field, nor
infinities of both signs. A wall's value is read and does not count. Strides count cells.

Paths: AVX2 (8 cells per vector; rows under 8 go to SSE2's), SSE2 (4) on x86_64; NEON (4) on aarch64.
A row under 4 goes a cell at a time, in a vector of copies of it."""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, USIZE, Builder, Call, Function, Module, land, prim
from ..isa import ISAS

NAME = "nvol_mollify27_row_f32"
DOC = ("A row of the mollifier [1 2 1]^3 / 64 of a field between walls (nvol/kernels/mollify27.py): "
       "a wall neighbour (solid, u32 masks) takes the cell mirrored across it, a wall gives 0; near_wall "
       "is a byte a cell, not 0 with a wall among its 27; bit for bit the scalar loop. Rows readable from "
       "cell -1 to n; strides in cells; out apart from the rest. Returns 0.")
F32 = {2: 0x4000_0000, 4: 0x4080_0000, 8: 0x4100_0000}      # the weights but 1, as f32 bits
SIXTY_FOURTH = 0x3C80_0000


def _params(b):
    return (b.param("out", MPTR), b.param("field", PTR), b.param("solid", PTR), b.param("near_wall", PTR),
            b.param("stride_y", USIZE), b.param("stride_z", USIZE), b.param("n", USIZE))


def core(isa) -> Function:
    lanes = isa.bytes // 4
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} lanes ({lanes} cells per vector)")
    params = _params(b)
    out, field, solid, near_wall, stride_y, stride_z, n = params
    if isa.name == "avx2":
        with b.if_(n < lanes, likely=False):
            b.ret(Call(f"{NAME}_sse2", list(params), USIZE))
    row, slab = b.let("row", stride_y << 2), b.let("slab", stride_z << 2)       # bytes
    two_rows = b.let("rows", stride_y << 3)
    zero = b.let("zero", prim("vzero"))
    weight = {w: b.let(f"w{w}", prim("vsplat32", bits)) for w, bits in F32.items()}
    scale = b.let("scale", prim("vsplat32", SIXTY_FOURTH))
    # the slabs k - 1, k and k + 1, each from its row j - 1: every neighbour is then at + dj, + di
    below = b.let("below", field - slab - row)
    level = b.let("level", field - row)
    above = b.let("above", level + slab)
    walls = b.let("walls", solid - slab - row)

    def rows_at(name, starts, x):
        """at(di, dj, dk): the address of a neighbour of the cell at byte x, dj and dk from 0 to 2."""
        slabs = [b.let(name, s + x) for s in starts]

        def at(di, dj, dk):
            p = (slabs[dk], slabs[dk] + row, slabs[dk] + two_rows)[dj]
            return p if di == 1 else p + 4 if di == 2 else p - 4
        return at

    def pick(mask, x, y):
        """x where mask is all ones, else y."""
        y = b.let("y", y)                                   # GCC spills less than with and, andnot, or
        return prim("vxor", prim("vand", prim("vxor", x, y), mask), y)

    def total(terms):
        """(the sum over 64, all ones where the sum is 0) of the 27 terms, in the loop's order."""
        acc = None
        for di, dj, dk, v in terms:
            w = (1, 2, 1)[di] * (1, 2, 1)[dj] * (1, 2, 1)[dk]
            if acc is None:                                 # the first weighs 1
                acc = b.var("acc", v)
            else:
                b.set(acc, prim("vaddf32", acc, v if w == 1 else prim("vmulf32", weight[w], v)))
        return prim("vmulf32", acc, scale), prim("vcmpeqf32", acc, zero)

    def straight(at):
        return prim("vandnot", *total((di, dj, dk, prim("load_u", at(di, dj, dk)))
                                      for dk in range(3) for dj in range(3) for di in range(3)))

    def mirrored(at, load, x):
        first = b.let("wall", walls + x)
        middle = b.let("wall", first + slab)
        last = b.let("wall", middle + slab)

        def wall(di, dj, dk):
            p = (first, middle, last)[dk]
            p = (p, p + row, p + two_rows)[dj]
            return load(p if di == 1 else p + 4 if di == 2 else p - 4)
        own = b.let("own", load(at(1, 1, 1)))
        # of (di, dj, 0), (0, dj, 0) and the cell itself, the first that is not a wall
        level_with = {}
        for dj in range(3):
            up = own if dj == 1 else b.let("up", pick(wall(1, dj, 1), own, load(at(1, dj, 1))))
            for di in range(3):
                level_with[di, dj] = up if di == 1 else \
                    b.let("side", pick(wall(di, dj, 1), up, load(at(di, dj, 1))))

        def terms():
            for dk in range(3):
                for dj in range(3):
                    if dk != 1:
                        middle_f = b.let("mid", load(at(1, dj, dk)))
                        middle_wall = b.let("mask", wall(1, dj, dk))
                    for di in range(3):
                        v = level_with[di, dj]
                        if dk != 1:
                            v = pick(middle_wall, v, middle_f)
                            if di != 1:
                                v = pick(wall(di, dj, dk), v, load(at(di, dj, dk)))
                        yield di, dj, dk, v
        mean, none = total(terms())
        return prim("vandnot", mean, prim("vor", none, wall(1, 1, 1)))

    i = b.var("i", 0)
    if isa.name != "avx2":
        with b.if_(n < lanes, likely=False):
            with b.while_(i < n):
                x = b.let("x", i << 2)
                cell = mirrored(rows_at("at", (below, level, above), x),
                                lambda p: prim("vsplat32", prim("load32u", p)), x)
                b.store32(out + x, (prim("lane64_0", cell) & 0xFFFF_FFFF).cast(U32))
                b.set(i, i + 1)
            b.ret(0)
    start = b.let("start", n - lanes)                       # of the last vector
    with b.while_(i < n):
        # the vectors with no wall near have a loop of their own: with the two ways as the arms of one
        # branch, GCC 16 loads the 27 neighbours before it, for both, and spills them
        clear = prim("load64" if lanes == 8 else "load32u", near_wall + i).eq(0)
        with b.while_(land(i <= start, clear)):
            x = b.let("x", i << 2)
            b.store_vec(out + x, straight(rows_at("at", (below, level, above), x)))
            b.set(i, i + lanes)
        with b.if_(i < n):
            with b.if_(i > start):                          # cells left, fewer than a vector: back up
                b.set(i, start)
            x = b.let("x", i << 2)
            b.store_vec(out + x, mirrored(rows_at("at", (below, level, above), x), lambda p: prim("load_u", p), x))
            b.set(i, i + lanes)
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
