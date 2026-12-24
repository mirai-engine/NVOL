"""ARCHIVED, not used. The schedules of a bank of eight biquad cascades that nvol/kernels/biquad8.py was chosen
from (PENDING, O10). All give the scalar loop's bits; they differ in where the state lives and in which row each
stage of an iteration works on:

    loop    any count of stages: a loop over them inside the loop over the rows, all the state in memory
    regs    the stages unrolled, a row through all of them before the next; z1 and z2 in registers
    skew    the stages of an iteration on different rows, the last on row t and the first on t + k - 1;
            z1 and z2 in registers
    skewz   the same with z2 in memory: what the kernel does (and `loop` under 4 rows)

On lanes of 4, `both` takes the two halves of a row in one iteration; without it, one half and then the other.

Why the others left: cycles a row, 256 rows, in the table of docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md
("O10, the kernel"). `loop` waits 22 cycles a row for z1's trip through memory, and is the kernel's for under 4 rows.
`regs` takes 5-26 % more than `skewz` from 4 stages on. `skew` is up to 6 % ahead of `skewz` in Clang and NVOL's assembly, and up to
15 % behind it in GCC, which keeps part of the state on the stack.

To run it again (Linux with perf_event_open; WSL Arch), from the root of the repository:

    python archive/biquad8_forms.py /tmp/forms
    gcc -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/gcc archive/biquad8_forms.c /tmp/forms/c/nvol.c -lm
    clang -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/clang archive/biquad8_forms.c /tmp/forms/c/nvol.c -lm
    nasm -f elf64 /tmp/forms/asm/k.asm -o /tmp/forms/k.o
    gcc -O2 -I/tmp/forms -I/tmp/forms/asm -o /tmp/forms/asm-bench archive/biquad8_forms.c /tmp/forms/asm/nvol.c /tmp/forms/k.o -lm
    taskset -c 2 /tmp/forms/gcc 256          # cycles a row at 256 rows (5 at least)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nvol.asm import library
from nvol.backends import c as c_backend
from nvol.ir import MPTR, PTR, USIZE, Builder, Module
from nvol.ir import prim as F
from nvol.isa import ISAS


def params(b):
    return (b.param("x", MPTR), b.param("coeffs", PTR), b.param("state", MPTR),
            b.param("stages", USIZE), b.param("frames", USIZE))


def times(isa, coeff, v):
    """The kernel's order: from memory on AVX2 the coefficient has to be the second factor."""
    return F("vmulf32", *((v, coeff) if isa.name == "avx2" else (coeff, v)))


def cascade(name, isa, stages, form, both):
    b = Builder(name, USIZE, isa=isa.name, public=True, noinline=True, doc=form)
    x, co, st, _, frames = params(b)
    end = b.let("end", x + (frames << 5))
    halves = [(0,)] if isa.bytes == 32 else [(0, 16)] if both else [(0,), (16,)]
    for hs in halves:
        z = {(h, k, i): b.var(f"z{i + 1}", F("load_u", st + (64 * k + 32 * i + h)))
             for h in hs for k in range(stages) for i in range(1 if form == "skewz" else 2)}

        def coef(h, k, i):
            return F("load_u", co + (160 * k + 32 * i + h))

        def get(h, k, i):
            return z[h, k, i] if (h, k, i) in z else F("load_u", st + (64 * k + 32 * i + h))

        def put(h, k, i, v):
            if (h, k, i) in z:
                b.set(z[h, k, i], v)
            else:
                b.store_vec(st + (64 * k + 32 * i + h), v)

        def step(h, k, v):
            y = b.let("y", F("vaddf32", times(isa, coef(h, k, 0), v), get(h, k, 0)))
            put(h, k, 0, F("vaddf32", F("vsubf32", times(isa, coef(h, k, 1), v), times(isa, coef(h, k, 3), y)), get(h, k, 1)))
            put(h, k, 1, F("vsubf32", times(isa, coef(h, k, 2), v), times(isa, coef(h, k, 4), y)))
            return y

        p = b.var("p", x + 0)
        if form == "regs":
            with b.while_(p < end):
                for h in hs:
                    v = b.let("v", F("load_u", p + h))
                    for k in range(stages):
                        v = step(h, k, v)
                    b.store_vec(p + h, v)
                b.set(p, p + 32)
        else:
            ahead = stages - 1
            d = {(h, k): b.var("d", F("vzero")) for h in hs for k in range(ahead)}
            for t in range(ahead):
                for h in hs:
                    v = b.let("v", F("load_u", p + (32 * t + h)))
                    for k in range(ahead - t):
                        v = step(h, k, v)
                    b.set(d[h, ahead - 1 - t], v)
            stop = b.let("stop", end - 32 * ahead)
            with b.while_(p < stop):
                for h in hs:
                    for k in range(ahead, -1, -1):
                        y = step(h, k, d[h, k - 1] if k else b.let("v", F("load_u", p + (32 * ahead + h))))
                        if k == ahead:
                            b.store_vec(p + h, y)
                        else:
                            b.set(d[h, k], y)
                b.set(p, p + 32)
            for t in range(ahead):
                for h in hs:
                    v = d[h, ahead - 1 - t]
                    for k in range(ahead - t, stages):
                        v = step(h, k, v)
                    b.store_vec(p + (32 * t + h), v)
        for (h, k, i), v in z.items():
            b.store_vec(st + (64 * k + 32 * i + h), v)
    b.ret(0)
    return b.build()


def loop(name, isa):
    b = Builder(name, USIZE, isa=isa.name, public=True, noinline=True, doc="loop")
    x, co, st, stages, frames = params(b)
    end, fin = b.let("end", x + (frames << 5)), b.let("fin", st + (stages << 6))
    for h in range(0, 32, isa.bytes):
        p = b.var("p", x + 0)
        with b.while_(p < end):
            v, s, c = b.var("v", F("load_u", p + h)), b.var("s", st + 0), b.var("c", co + 0)
            with b.while_(s < fin):
                y = b.let("y", F("vaddf32", times(isa, F("load_u", c + h), v), F("load_u", s + h)))
                b.store_vec(s + h, F("vaddf32", F("vsubf32", times(isa, F("load_u", c + (32 + h)), v),
                                                  times(isa, F("load_u", c + (96 + h)), y)), F("load_u", s + (32 + h))))
                b.store_vec(s + (32 + h), F("vsubf32", times(isa, F("load_u", c + (64 + h)), v), times(isa, F("load_u", c + (128 + h)), y)))
                b.set(v, y)
                b.set(s, s + 64)
                b.set(c, c + 160)
            b.store_vec(p + h, v)
            b.set(p, p + 32)
    b.ret(0)
    return b.build()


def main(out):
    mod = Module("nvol_x86_64")
    mod.arch = "x86_64"
    names = []

    def add(f, n):
        mod.functions.append(f)
        names.append((f.name, n))
    for isa in ("avx2", "sse2"):
        for n in range(1, 7):
            for both in ((False, True) if isa == "sse2" and n < 6 else (False,)):
                for form in ("regs", "skew", "skewz"):
                    add(cascade(f"{isa}_{form}{'_both' if both else ''}_{n}", ISAS[isa], n, form, both), n)
            add(loop(f"{isa}_loop_{n}", ISAS[isa]), n)
    for d, kernels in (("c", ()), ("asm", ("x86_64",))):
        os.makedirs(f"{out}/{d}", exist_ok=True)
        for file, text in c_backend.generate({"x86_64": mod}, "c", asm_kernels=set(kernels)).items():
            with open(f"{out}/{d}/{file}", "w", newline="\n", encoding="utf-8") as fh:
                fh.write(text)
    with open(f"{out}/asm/k.asm", "w", newline="\n", encoding="utf-8") as fh:
        fh.write(library(mod, "sysv", "nasm"))
    with open(f"{out}/names.h", "w", newline="\n", encoding="utf-8") as fh:
        fh.write("#define ALL " + " ".join(f"X({name}, {n})" for name, n in names) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
