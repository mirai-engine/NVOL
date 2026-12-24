"""The step between the complex FFT of m points and the real FFT of 2 m, both ways, for many sequences at
once in f32 lanes, each equal bit for bit to the scalar loop's.

    nvol_rfft_split_batch(spectrum, z, post, m, count)      after the forward complex FFT
        spectrum[0] = zr + zi of z[0],  spectrum[m] = zr - zi,  their imaginary parts +0
        for 0 < k < m, with a = z[k], b = conj(z[m - k]), p = post[k]:
            e = (a + b) / 2,  o = (a - b) / 2i,  spectrum[k] = e + p o

    nvol_rfft_merge_batch(z, spectrum, post, m, count)      before the inverse complex FFT
        for k < m, with a = spectrum[k], b = conj(spectrum[m - k]), p = post[k]:
            e = (a + b) / 2,  o = (a - b) / 2 conj(p),  z[k] = e + i o

They are the loops of mirai's fft_forward and fft_inverse (std/math/fft.odin). 2 m real samples, taken in
pairs as m complex values, go through nvol_fft_complex_batch (nvol/kernels/fft.py); the split turns that
into the bins 0 to m of the real transform. The inverse goes the other way.

Layout: that of nvol_fft_complex_batch, a row of 2 count f32 for each element, the count real parts and
then the count imaginary parts. z has m rows and spectrum m + 1. A caller that keeps each sequence
together, n = 2 m samples in and m + 1 interleaved bins out, goes there and back with nvol_transpose_f32:

    forward    transpose(z, signals, 2 m, count), fft(z, forward), split(spectrum, z),
               transpose(spectra, spectrum, count, 2 m + 2)
    inverse    transpose(spectrum, spectra, 2 m + 2, count), merge(z, spectrum), fft(z, inverse),
               transpose(signals, z, count, 2 m), and each sample by 1 / m

The last product is the caller's. mirai makes it after the transform; made before, the subnormals round
in another place. From m = 256 on, sequences go faster eight at a time through the whole chain than sixteen, whose
rows fill the first cache.

The same bits as the scalar loop: its operations, one rounding each, no fusing (nvol/floats.py). Where it
negates a value and then adds or multiplies it, the kernel subtracts, which gives the same bits: x + (-y)
is x - y, and (-x) y is -(x y).

The schedule (measured: docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md, "O6, the kernel"):

- Bins k and m - k go together, from the outside in: they read the same two rows and share two of their
  sums. That is 28 operations for the two, 14 cycles a vector on an i5-7400. The middle bin, m / 2, is
  its own pair, and is stored twice with the same bits. The differences are not shared: a - b and b - a are both +0
  where a = b, so one is not the other with its sign changed.
- Both rows are read before either is written, so spectrum and z may be the same array. It takes up to 9 %
  fewer cycles than two.
- All the lanes of a pair of rows go before the next pair, so the four factors are spread once, and the
  rows are read in order. The other way round, as the FFT goes, it takes up to 92 % more with 32 sequences.

Contract: m a power of two (1 included) or 0, count a multiple of 8, 0 included; with either 0 nothing is
read or written. spectrum and z are the same array, z then being its first m rows, or do not overlap; post
overlaps neither. post is m complex f32, e^(-i pi k / m), the caller's table: the split does not read
post[0], and the merge does. The imaginary parts of bins 0 and m, which a real signal leaves 0, are read by
the merge as any other. Any alignment. An infinity or a NaN stays in its sequence; which NaN results is
not specified.

Paths: AVX2 (8 sequences a vector), SSE2 (4) on x86_64; NEON (4) on aarch64."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, lor, prim
from ..isa import ISAS

SPLIT, MERGE = "nvol_rfft_split_batch", "nvol_rfft_merge_batch"
LAYOUT = ("In nvol_fft_complex_batch's layout (per element: count real parts, then count imaginary parts), "
          "z of m rows and spectrum of m + 1, the same array or apart; post m complex f32, e^(-i pi k / m). "
          "Bit for bit mirai's scalar loop; which NaN results is not specified. m a power of two or 0, count "
          "a multiple of 8, 0 included. Returns 0.")
DOC = {SPLIT: "The bins 0 to m of count real FFTs of 2 m samples, from the complex FFTs of m (z) of the samples "
              "taken in pairs. " + LAYOUT,
       MERGE: "The inverse of nvol_rfft_split_batch: z, whose inverse complex FFTs of m, by 1 / m, are the "
              "count signals of 2 m samples of these spectra. " + LAYOUT}
HALF = 0x3F00_0000          # 0.5, as f32 bits


def _params(b, name):
    arrays = ("spectrum", "z") if name == SPLIT else ("z", "spectrum")
    return (b.param(arrays[0], MPTR), b.param(arrays[1], PTR), b.param("post", PTR),
            b.param("m", USIZE), b.param("count", USIZE))


def core(isa, name) -> Function:
    b = Builder(f"{name}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{name}: the {isa.name} lanes ({isa.bytes // 4} sequences per vector)")
    out, src, post, m, count = _params(b, name)
    with b.if_(lor(m.eq(0), count.eq(0)), likely=False):
        b.ret(0)
    row, imag = b.let("row", count << 3), b.let("imag", count << 2)     # bytes of a row, and to its imaginary parts
    last = b.let("last", m.wmul(row))                                   # to row m
    a_half = b.let("a_half", prim("vsplat32", HALF))

    def add(x, y):
        return prim("vaddf32", x, y)

    def sub(x, y):
        return prim("vsubf32", x, y)

    def mul(x, y):
        return prim("vmulf32", x, y)

    def half(n, x):
        return b.let(n, mul(x, a_half))

    def value(n, p, at):
        """A vector of the row at p, its real parts and its imaginary ones, `at` being where each lies in a row."""
        return tuple(b.let(f"{n}{part}", prim("load_u", p + o)) for part, o in zip("ri", at))

    def factor(n, p):
        """post's complex value at p, in every lane."""
        return tuple(b.let(f"{n}{part}", prim("vsplat32", prim("load32u", p + o))) for part, o in (("r", 0), ("i", 4)))

    def store(p, at, re, im):
        b.store_vec(p + at[0], re)
        b.store_vec(p + at[1], im)

    def bin_(p, at, er, ei, dr, di, w):
        """spectrum[k] or z[k], from e, the halved difference d of the real parts and sum of the imaginary ones."""
        if name == SPLIT:                                   # o = (di, -dr): e + w o
            store(p, at, add(add(er, mul(di, w[0])), mul(dr, w[1])), add(sub(ei, mul(dr, w[0])), mul(di, w[1])))
        else:                                               # o = d conj(w): e + i o
            store(p, at, sub(er, sub(mul(di, w[0]), mul(dr, w[1]))), add(ei, add(mul(dr, w[0]), mul(di, w[1]))))

    def lanes(body):
        """body(at) for each vector of a row."""
        c = b.var("c", 0)
        with b.while_(c < imag):
            body((c, b.let("ci", c + imag)))                # once: NVOL's assembly would add it at each access
            b.set(c, c + isa.bytes)

    # the bins 0 and m, which the merge takes as k = 0
    if name == MERGE:
        w0 = factor("w", post)

    def ends(at):
        ar, ai = value("a", src, at)
        if name == SPLIT:
            store(out, at, add(ar, ai), prim("vzero"))
            store(out + last, at, sub(ar, ai), prim("vzero"))
        else:
            br, bi = value("b", src + last, at)
            bin_(out, at, half("er", add(ar, br)), half("ei", sub(ai, bi)), half("dr", sub(ar, br)), half("di", add(ai, bi)), w0)
    lanes(ends)

    # the bins k and m - k: `low` goes up from row 1 and `high` down from row m - 1, until they cross
    low, high = b.var("low", src + row), b.var("high", src + last - row)
    out_low, out_high = b.var("out_low", out + row), b.var("out_high", out + last - row)
    w_low, w_high = b.var("w_low", post + 8), b.var("w_high", post + (m << 3) - 8)
    with b.while_(low <= high):
        w, v = factor("w", w_low), factor("v", w_high)

        def pair(at):
            (ar, ai), (br, bi) = value("a", low, at), value("b", high, at)
            er, di = half("er", add(ar, br)), half("di", add(ai, bi))           # the same for both bins
            bin_(out_low, at, er, half("ei", sub(ai, bi)), half("dr", sub(ar, br)), di, w)
            bin_(out_high, at, er, half("ei", sub(bi, ai)), half("dr", sub(br, ar)), di, v)
        lanes(pair)
        for up in (low, out_low):
            b.set(up, up + row)
        for down in (high, out_high):
            b.set(down, down - row)
        b.set(w_low, w_low + 8)
        b.set(w_high, w_high - 8)
    b.ret(0)
    return b.build()


def dispatcher(mod: Module, arch: str, name: str) -> None:
    """A public entry: once per process the AVX2 or SSE2 core (x86), NEON (aarch64)."""
    b = Builder(name, USIZE, public=True, doc=DOC[name], noinline=True)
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
    for name in (SPLIT, MERGE):
        for isa in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
            mod.functions.append(core(ISAS[isa], name))
        dispatcher(mod, arch, name)
