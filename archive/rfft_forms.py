"""ARCHIVED, not used. The two schedules of the split and the merge of a real FFT that nvol/kernels/rfft.py was
chosen from (PENDING, O6). Both take the bins k and m - k together and give the scalar loop's bits; they differ in
which loop is inside:

    rows    all the vectors of a pair of rows before the next pair: what the kernel does
    cols    a vector of lanes through every pair of rows before the next vector, as nvol/kernels/fft.py goes

Why `cols` left: cycles a value (m x count), in the table of
docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md ("O6, the kernel"). With one vector a row (8 sequences on
AVX2) it saves the inner loop, 1-8 %, about 1 % of a whole transform. With more it comes back to each row for every
vector and spreads the factors again: at 32 sequences it takes 19-92 % more.

To run it again (Linux with perf_event_open; WSL Arch), from the root of the repository:

    python archive/rfft_forms.py /tmp/forms
    gcc -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/gcc archive/rfft_forms.c /tmp/forms/c/nvol.c -lm
    clang -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/clang archive/rfft_forms.c /tmp/forms/c/nvol.c -lm
    nasm -f elf64 /tmp/forms/asm/k.asm -o /tmp/forms/k.o
    gcc -O2 -I/tmp/forms -I/tmp/forms/asm -o /tmp/forms/asm-bench archive/rfft_forms.c /tmp/forms/asm/nvol.c /tmp/forms/k.o -lm
    taskset -c 2 /tmp/forms/gcc"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nvol.asm import library
from nvol.backends import c as c_backend
from nvol.ir import MPTR, PTR, USIZE, Builder, Module
from nvol.ir import prim as F
from nvol.isa import ISAS


def step(name, isa, merge, form):
    b = Builder(name, USIZE, isa=isa.name, noinline=True, public=True, doc=form)
    out, src, post = b.param("out", MPTR), b.param("src", PTR), b.param("post", PTR)
    m, count = b.param("m", USIZE), b.param("count", USIZE)
    row, imag = b.let("row", count << 3), b.let("imag", count << 2)
    last = b.let("last", m.wmul(row))
    a_half = b.let("a_half", F("vsplat32", 0x3F00_0000))
    add, sub, mul = (lambda x, y, n=n: F(n, x, y) for n in ("vaddf32", "vsubf32", "vmulf32"))

    def half(n, x):
        return b.let(n, mul(x, a_half))

    def value(n, p, at):
        return tuple(b.let(n + part, F("load_u", p + o)) for part, o in zip("ri", at))

    def factor(n, p):
        return tuple(b.let(n + part, F("vsplat32", F("load32u", p + o))) for part, o in (("r", 0), ("i", 4)))

    def store(p, at, re, im):
        b.store_vec(p + at[0], re)
        b.store_vec(p + at[1], im)

    def bin_(p, at, er, ei, dr, di, w):
        if merge:
            store(p, at, sub(er, sub(mul(di, w[0]), mul(dr, w[1]))), add(ei, add(mul(dr, w[0]), mul(di, w[1]))))
        else:
            store(p, at, add(add(er, mul(di, w[0])), mul(dr, w[1])), add(sub(ei, mul(dr, w[0])), mul(di, w[1])))

    def ends(at):
        ar, ai = value("a", src, at)
        if merge:
            br, bi = value("b", src + last, at)
            bin_(out, at, half("er", add(ar, br)), half("ei", sub(ai, bi)), half("dr", sub(ar, br)), half("di", add(ai, bi)), w0)
        else:
            store(out, at, add(ar, ai), F("vzero"))
            store(out + last, at, sub(ar, ai), F("vzero"))

    def lanes(body):
        c = b.var("c", 0)
        with b.while_(c < imag):
            body((c, b.let("ci", c + imag)))
            b.set(c, c + isa.bytes)

    def pairs(inner):
        """inner(pair) for each pair of rows, pair(at) being one vector of it."""
        low, high = b.var("low", src + row), b.var("high", src + last - row)
        out_low, out_high = b.var("out_low", out + row), b.var("out_high", out + last - row)
        w_low, w_high = b.var("w_low", post + 8), b.var("w_high", post + (m << 3) - 8)
        with b.while_(low <= high):
            w, v = factor("w", w_low), factor("v", w_high)

            def pair(at):
                (ar, ai), (br, bi) = value("a", low, at), value("b", high, at)
                er, di = half("er", add(ar, br)), half("di", add(ai, bi))
                bin_(out_low, at, er, half("ei", sub(ai, bi)), half("dr", sub(ar, br)), di, w)
                bin_(out_high, at, er, half("ei", sub(bi, ai)), half("dr", sub(br, ar)), di, v)
            inner(pair)
            for p, d in ((low, row), (out_low, row), (w_low, 8)):
                b.set(p, p + d)
            for p, d in ((high, row), (out_high, row), (w_high, 8)):
                b.set(p, p - d)

    if merge:
        w0 = factor("w", post)
    if form == "rows":
        lanes(ends)
        pairs(lanes)
    else:
        def through(at):
            ends(at)
            pairs(lambda pair: pair(at))
        lanes(through)
    b.ret(0)
    return b.build()


def main(out):
    mod = Module("nvol_x86_64")
    mod.arch = "x86_64"
    names = []
    for isa in ("avx2", "sse2"):
        for merge in (False, True):
            for form in ("rows", "cols"):
                names.append(f"{isa}_{'merge' if merge else 'split'}_{form}")
                mod.functions.append(step(names[-1], ISAS[isa], merge, form))
    for d, kernels in (("c", ()), ("asm", ("x86_64",))):
        os.makedirs(f"{out}/{d}", exist_ok=True)
        for file, text in c_backend.generate({"x86_64": mod}, "c", asm_kernels=set(kernels)).items():
            with open(f"{out}/{d}/{file}", "w", newline="\n", encoding="utf-8") as fh:
                fh.write(text)
    with open(f"{out}/asm/k.asm", "w", newline="\n", encoding="utf-8") as fh:
        fh.write(library(mod, "sysv", "nasm"))
    with open(f"{out}/names.h", "w", newline="\n", encoding="utf-8") as fh:
        fh.write("#define ALL " + " ".join(f"X({name})" for name in names) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
