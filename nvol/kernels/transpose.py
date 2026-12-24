"""The transposition of an f32 matrix, out of place, its values moved as 32-bit words.

    nvol_transpose_f32(out, src, w, h)
        out[x h + y] = src[y w + x]        for x < w, y < h

src is h rows of w values, out w rows of h. With w and h exchanged the same call goes back.

Who needs it: the kernels that run one sequence in each lane want element e of every sequence together,
and a caller keeps each sequence together. `count` interleaved complex sequences of m values are a matrix
of `count` rows by 2 m columns, so one call gathers them for nvol_fft_complex_batch's layout and another
puts them back; eight lines of a chunk of audio are a matrix of 8 rows (docs/PENDING.md, phase O).

It computes nothing: a NaN keeps its payload and a zero its sign, on every path and in every language.
The words travel in integer registers and integer lanes, never as an f32 that a compiler could load
through a unit that quiets a signaling NaN.

Blocks. A block is as many rows as a vector has lanes, and as many columns: 4 x 4 by two rounds of
interleaves (8 shuffles for 16 values), 8 x 8 by the same two rounds in each 128-bit half and an exchange
of halves (24 for 64).

- On AVX2 the halves are exchanged first, as they are loaded: four values of row k and four of row k + 4
  make a vector, whose two rounds then give a whole row of out. LLVM (Clang, Rust, Odin) turns each such
  pair of loads into a vinsertf128 from memory, which leaves 16 of the 24 to Intel's one shuffle port.
- Past the last whole block, the last block backs up to end with the matrix and moves again values it
  has already moved. This is why out must not overlap src.
- A matrix of more than one row of blocks is taken 16 columns at a time, top to bottom. The next
  row of blocks then finds in L1 the lines of out that this one left half written. Over the whole width it
  would not: rows of out a power of two apart share a few sets of the cache. A single row of blocks never
  comes back to a line, and takes its whole width.

Contract: any w and h, 0 included; any alignment; out and src do not overlap. Nothing is read or written
outside the w h values of each.

Paths: AVX2 (8 x 8; under 8 rows or columns it goes to SSE2's), SSE2 (4 x 4) on x86_64; NEON (4 x 4) on
aarch64. Under 4 rows or columns it goes a value at a time."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, lor, min_, prim
from ..isa import ISAS

NAME = "nvol_transpose_f32"
DOC = ("out[x h + y] = src[y w + x]: the transposition of h rows of w f32 into w rows of h, moved as "
       "words, so NaN payloads and signed zeros arrive unchanged. Any w and h, any alignment; out and "
       "src do not overlap. Returns 0.")
TILE = 16       # columns: a 64-byte line of a row of src


def _params(b):
    return b.param("out", MPTR), b.param("src", PTR), b.param("w", USIZE), b.param("h", USIZE)


def core(isa) -> Function:
    lanes = isa.bytes // 4
    b = Builder(f"{NAME}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{NAME}: the {isa.name} blocks ({lanes} x {lanes})")
    params = _params(b)
    out, src, w, h = params
    if lanes == 8:
        with b.if_(lor(w < lanes, h < lanes), likely=False):
            b.ret(Call(f"{NAME}_sse2", list(params), USIZE))
    pitch, turned = b.let("pitch", w << 2), b.let("turned", h << 2)       # bytes of a row of src, of out
    if lanes == 4:
        with b.if_(lor(w < lanes, h < lanes), likely=False):
            y = b.var("y", 0)
            with b.while_(y < h):
                row = b.let("row", src + y.wmul(pitch))
                x = b.var("x", 0)
                to = b.var("to", y << 2)
                with b.while_(x < w):
                    b.store32(out + to, prim("load32u", row + (x << 2)))
                    b.set(to, to + turned)
                    b.set(x, x + 1)
                b.set(y, y + 1)
            b.ret(0)

    # a block's rows from its first and its fifth: few registers, and no address needs a scale
    right = [0, pitch, b.let("pitch2", w << 3), b.let("pitch3", pitch + (w << 3))]
    down = [0, turned, b.let("turned2", h << 3), b.let("turned3", turned + (h << 3))]
    if lanes == 8:
        four_right, four_down = b.let("four_right", w << 4), b.let("four_down", h << 4)

    def plus(p, o):
        return p + o if o else p                            # an expression is true: only the number 0 is not

    def turn(r):
        """The rows of the 4 x 4 transposition of four rows, in each 128-bit half."""
        r = [b.let("r", x) for x in r]
        t = [b.let("t", prim(f"unpack{end}32", r[k], r[k + 1])) for k in (0, 2) for end in ("lo", "hi")]
        return [b.let("u", prim(f"unpack{end}64", t[k], t[k + 2])) for k in (0, 1) for end in ("lo", "hi")]

    def store(q, rows):
        for o, v in zip(down, rows):
            b.store_vec(plus(q, o), v)

    def block(q, p):
        if lanes == 4:
            return store(q, turn(prim("load_u", plus(p, o)) for o in right))
        fifth = b.let("fifth", p + four_right)

        def joined(at, o):
            """Four values of a row of the first four, then of the one four below it."""
            return prim("vperm128_20", *(prim("load_half_bcast", plus(plus(a, o), at)) for a in (p, fifth)))
        store(q, turn(joined(0, o) for o in right))
        store(b.let("fifth_out", q + four_down), turn(joined(16, o) for o in right))

    last_x, last_y = b.let("last_x", (w - lanes) << 2), b.let("last_y", h - lanes)      # of the last block
    tile = b.var("tile", w)
    with b.if_(h > lanes):
        b.set(tile, TILE)
    x0 = b.var("x0", 0)
    with b.while_(x0 < w):
        width = b.let("width", min_(tile, w - x0) << 2)
        y = b.var("y", 0)
        with b.while_(y < h):
            with b.if_(y > last_y, likely=False):
                b.set(y, last_y)
            row = b.let("row", src + y.wmul(pitch))
            p = b.var("p", row + (x0 << 2))
            to = b.var("to", x0.wmul(turned) + (y << 2))        # into out: past its end after the last block
            end, last = b.let("end", p + width), b.let("last", row + last_x)
            with b.while_(p < end):
                with b.if_(p > last, likely=False):
                    b.set(to, to - (p - last).wmul(h))
                    b.set(p, last)
                block(b.let("q", out + to), p)
                b.set(p, p + isa.bytes)
                b.set(to, to + (h << (5 if lanes == 8 else 4)))
            b.set(y, y + lanes)
        b.set(x0, x0 + tile)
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
