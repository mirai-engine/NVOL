"""The transposition of an f32 matrix, out of place, its values moved as 32-bit words.

    nvol_transpose_strided_f32(out, stride_out, src, stride_src, w, h)
        out[x stride_out + y] = src[y stride_src + x]        for x < w, y < h
    nvol_transpose_f32(out, src, w, h)
        the same with stride_out = h and stride_src = w: rows that lie one after another

src is h rows of w values, out w rows of h; a stride is the values from the start of a row to the next one's. With w and
h exchanged, and out and src with their strides, the same call goes back.

Who needs it: the kernels that run one sequence in each lane want element e of every sequence together,
and a caller keeps each sequence together. `count` interleaved complex sequences of m values are a matrix
of `count` rows by 2 m columns, so one call gathers them for nvol_fft_complex_batch's layout and another
puts them back; eight lines of a chunk of audio are a matrix of 8 rows (docs/PENDING.md, phase O). With strides the
rows may be part of something larger: the first frames of lines that lie 256 apart, or a block of a matrix.

It computes nothing: a NaN keeps its payload and a zero its sign, on every path and in every language.
The words travel in integer registers and integer lanes, never as an f32 that a compiler could load
through a unit that quiets a signaling NaN.

Blocks. A block is as many rows as a vector has lanes, and as many columns: 4 x 4 by two rounds of
interleaves (8 shuffles for 16 values), 8 x 8 by the same two rounds in each 128-bit half and an exchange
of halves (24 for 64).

- On AVX2 the halves are exchanged first, as they are loaded: four values of row k and four of row k + 4
  make a vector, whose two rounds then give a whole row of out. Each such pair of loads becomes a
  vinserti128 from memory (in LLVM by itself; nvol/asm/x86.py and nvol/backends/c.py write it), which leaves 16 of
  the 24 to Intel's one shuffle port.
- Past the last whole block, the last block backs up to end with the matrix and moves again values it
  has already moved. This is why out must not overlap src.
- A matrix of more than one row of blocks is taken 16 columns at a time, top to bottom. The next
  row of blocks then finds in L1 the lines of out that this one left half written. Over the whole width it
  would not: rows of out a power of two apart share a few sets of the cache. A single row of blocks never
  comes back to a line, and takes its whole width.

Two entries, one code: core() writes the blocks once, and makes them with the strides as parameters and with w and h in
their place. nvol_transpose_f32 as a call to the other took 5-9 % longer at 8 columns on AVX2 and 6-16 % under 16 x 16
(docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md, "O5, with strides").

Contract: any w and h, 0 included; any alignment; out and src do not overlap. Nothing is read or written
outside the w h values of each: what lies between two rows is neither read nor written.

- stride_src may be anything, 0 included. Under w the rows of src overlap, which only means that some values
  are read for several rows.
- stride_out must be at least h where w > 1. Under it the rows of out overlap: nothing outside them is written, and a place
  where several values fall keeps one of them, but which one is not specified and differs between paths.
- The stride of a single row is not used: that of src where h < 2, that of out where w < 2.

Paths: AVX2 (8 x 8; under 8 rows or columns it goes to SSE2's), SSE2 (4 x 4) on x86_64; NEON (4 x 4) on
aarch64. Under 4 rows or columns it goes a value at a time."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, lor, min_, prim
from ..isa import ISAS

NAME, STRIDED = "nvol_transpose_f32", "nvol_transpose_strided_f32"
DOC = ("out[x h + y] = src[y w + x]: the transposition of h rows of w f32 into w rows of h, moved as "
       "words, so NaN payloads and signed zeros arrive unchanged. Any w and h, any alignment; out and "
       "src do not overlap. Returns 0.")
STRIDED_DOC = ("out[x stride_out + y] = src[y stride_src + x]: nvol_transpose_f32 for rows that start stride_src and "
               "stride_out values apart; what lies between them is neither read nor written. stride_out >= h, or which "
               "of the values that fall on one place stays is not specified; any stride_src. Returns 0.")
TILE = 16       # columns: a 64-byte line of a row of src


def _params(b, name):
    if name == STRIDED:
        return (b.param("out", MPTR), b.param("stride_out", USIZE), b.param("src", PTR), b.param("stride_src", USIZE),
                b.param("w", USIZE), b.param("h", USIZE))
    return b.param("out", MPTR), b.param("src", PTR), b.param("w", USIZE), b.param("h", USIZE)


def core(isa, name) -> Function:
    """The blocks of either entry: without strides a row ends where the next one starts, and w and h are the strides."""
    lanes = isa.bytes // 4
    b = Builder(f"{name}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{name}: the {isa.name} blocks ({lanes} x {lanes})")
    params = _params(b, name)
    strided = name == STRIDED
    out, stride_out, src, stride_src, w, h = params if strided else (params[0], params[3], params[1], params[2], *params[2:])
    if lanes == 8:
        with b.if_(lor(w < lanes, h < lanes), likely=False):
            b.ret(Call(f"{name}_sse2", list(params), USIZE))
    pitch, turned = b.let("pitch", stride_src << 2), b.let("turned", stride_out << 2)     # in bytes
    if lanes == 4:
        with b.if_(lor(w < lanes, h < lanes), likely=False):
            if strided:
                with b.if_(w.eq(0)):        # no address of a row of nothing, stride_src after the last
                    b.ret(0)
            y = b.var("y", 0)
            with b.while_(y < h):
                row = b.let("row", src + y.wmul(pitch))
                x = b.var("x", 0)
                to = b.var("to", y << 2)
                with b.while_(x < w):
                    b.store32(out + to, prim("load32u", row + (x << 2)))
                    b.set(to, to.wadd(turned) if strided else to + turned)      # a single row's stride may be anything
                    b.set(x, x + 1)
                b.set(y, y + 1)
            b.ret(0)

    # a block's rows from its first and its fifth: few registers, and no address needs a scale
    right = [0, pitch, b.let("pitch2", stride_src << 3), b.let("pitch3", pitch + (stride_src << 3))]
    down = [0, turned, b.let("turned2", stride_out << 3), b.let("turned3", turned + (stride_out << 3))]
    if lanes == 8:
        four_right, four_down = b.let("four_right", stride_src << 4), b.let("four_down", stride_out << 4)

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
                    b.set(to, to - (p - last).wmul(stride_out))
                    b.set(p, last)
                block(b.let("q", out + to), p)
                b.set(p, p + isa.bytes)
                b.set(to, to + (stride_out << (5 if lanes == 8 else 4)))
            b.set(y, y + lanes)
        b.set(x0, x0 + tile)
    b.ret(0)
    return b.build()


def dispatcher(mod: Module, arch: str, name: str, doc: str) -> None:
    """The public entry: once per process the AVX2 or SSE2 core (x86), NEON (aarch64)."""
    b = Builder(name, USIZE, public=True, doc=doc, noinline=True)
    params = list(_params(b, name))
    if arch == "aarch64":
        b.ret(Call(f"{name}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name}_avx2"), (None, f"{name}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name, doc in ((NAME, DOC), (STRIDED, STRIDED_DOC)):
        for isa in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
            mod.functions.append(core(ISAS[isa], name))
        dispatcher(mod, arch, name, doc)
