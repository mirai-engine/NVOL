"""ARCHIVED, not used. The forms of the limited slope and of the velocity of a shallow sheet that nvol/kernels/shallow.py
was chosen from (PENDING, O13). All give the scalar loops' bits.

    slopes_design       the three slopes divided, then both signs: the least where all are > 0, the greatest where all
                        are < 0, each by a comparison and a select
    slopes_three        the three slopes divided, with the sign taken off first: one least, by vminf32
    slopes_two          the lesser of the two one-sided differences, and only it divided: two divisions. The kernel's
    slopes_two_select   the same with a comparison and a select for each vminf32
    velocity_design     both branches computed, two divisions and a root, and one kept
    velocity_one        the numerator and the denominator chosen, then one division
    velocity_skip       the same, and no root for a vector whose cells are all deep
    velocity_run        no root up to the first vector with a dry cell, then as velocity_one. The kernel's
    velocity_look       a pass over the depths first: no root in a row with no dry cell, else as velocity_one

They take n a multiple of the lanes, 8 or 4. Their cycles are in docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md
("O13, the kernels").

To run it again (Linux with perf_event_open; WSL Arch), from the root of the repository:

    python archive/shallow_forms.py /tmp/forms
    gcc -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/gcc archive/shallow_forms.c /tmp/forms/c/nvol.c -lm
    clang -O2 -fno-vectorize -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/clang archive/shallow_forms.c /tmp/forms/c/nvol.c -lm
    nasm -f elf64 /tmp/forms/asm/k.asm -o /tmp/forms/k.o
    gcc -O2 -I/tmp/forms -I/tmp/forms/asm -o /tmp/forms/asm-bench archive/shallow_forms.c /tmp/forms/asm/nvol.c /tmp/forms/k.o -lm
    taskset -c 2 /tmp/forms/gcc"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nvol.asm import library
from nvol.backends import c as c_backend
from nvol.ir import MPTR, PTR, U32, USIZE, Builder, Module, Not, land
from nvol.ir import prim as F
from nvol.isa import ISAS

SLOPES = ("design", "three", "two", "two_select")
VELOCITY = ("design", "one", "skip", "run", "look")
add, sub, mul, div, gt, least = (lambda x, y, n=n: F(n, x, y) for n in
                                 ("vaddf32", "vsubf32", "vmulf32", "vdivf32", "vcmpgtf32", "vminf32"))


def both(x, y):
    return F("vand", x, y)


def slopes(name, isa, form):
    b = Builder(name, USIZE, isa=isa.name, noinline=True, public=True, doc=form)
    out, west, mine, east = b.param("out", MPTR), b.param("west", PTR), b.param("mine", PTR), b.param("east", PTR)
    dx, theta, n = b.param("dx", U32), b.param("theta", U32), b.param("n", USIZE)
    width, limit = b.let("width", F("vsplat32", dx)), b.let("limit", F("vsplat32", theta))
    twice = b.let("twice", add(width, width))
    zero, sign = b.let("zero", F("vzero")), b.let("sign", F("vsplat32", 0x8000_0000))
    end, x = b.let("end", n << 2), b.var("x", 0)

    def pick(mask, p, q):
        return F("vxor", both(F("vxor", p, q), mask), q)

    with b.while_(x < end):
        w, m, e = (b.let(k, F("load_u", p + x)) for k, p in (("w", west), ("m", mine), ("e", east)))
        back, across, ahead = b.let("back", sub(m, w)), b.let("across", sub(e, w)), b.let("ahead", sub(e, m))
        if form == "design":
            p, q, r = (b.let(k, v) for k, v in (("p", mul(limit, div(back, width))), ("q", div(across, twice)),
                                                ("r", mul(limit, div(ahead, width)))))
            up = b.let("up", both(both(gt(p, zero), gt(q, zero)), gt(r, zero)))
            down = b.let("down", both(both(gt(zero, p), gt(zero, q)), gt(zero, r)))
            lo = b.let("lo", pick(gt(q, p), p, q))
            lo = b.let("lo", pick(gt(r, lo), lo, r))
            hi = b.let("hi", pick(gt(p, q), p, q))
            hi = b.let("hi", pick(gt(hi, r), hi, r))
            b.store_vec(out + x, F("vor", both(lo, up), both(hi, down)))
        else:
            s = b.let("s", both(across, sign))
            back, across, ahead = (b.let(k, F("vxor", v, s)) for k, v in (("back", back), ("across", across), ("ahead", ahead)))

            def lesser(p, q):
                return pick(gt(q, p), p, q) if form == "two_select" else least(p, q)
            if form == "three":
                p, q, r = (b.let(k, v) for k, v in (("p", mul(limit, div(back, width))), ("q", div(across, twice)),
                                                    ("r", mul(limit, div(ahead, width)))))
                lo = b.let("lo", least(p, least(r, q)))
            else:
                near = b.let("near", lesser(back, ahead))
                p, q = b.let("p", mul(limit, div(near, width))), b.let("q", div(across, twice))
                lo = b.let("lo", lesser(q, p))
            keep = both(gt(back, zero), gt(lo, zero))
            b.store_vec(out + x, both(F("vxor", lo, s), keep))
        b.set(x, x + isa.bytes)
    b.ret(0)
    return b.build()


def velocity(name, isa, form):
    b = Builder(name, USIZE, isa=isa.name, noinline=True, public=True, doc=form)
    out, depth, flow = b.param("out", MPTR), b.param("h", PTR), b.param("q", PTR)
    eps, n = b.param("eps", U32), b.param("n", USIZE)
    least4, root2 = b.let("least4", F("vsplat32", eps)), b.let("root2", F("vsplat32", 0x3FB5_04F3))
    end, x = b.let("end", n << 2), b.var("x", 0)
    def load():
        return F("load_u", depth + x)

    if form == "look":
        some = b.var("some", F("vzero"))
        with b.while_(x < end):
            h = b.let("h", load())
            b.set(some, F("vor", some, gt(least4, mul(mul(mul(h, h), h), h))))
            b.set(x, x + isa.bytes)
        b.set(x, 0)
        with b.if_(Not(F("any_nonzero", some))):
            with b.while_(x < end):
                b.store_vec(out + x, div(F("load_u", flow + x), load()))
                b.set(x, x + isa.bytes)
            b.ret(0)
    if form == "run":
        some_dry = F("any_nonzero", gt(least4, mul(mul(mul(load(), load()), load()), load())))
        with b.while_(land(x < end, Not(some_dry))):
            b.store_vec(out + x, div(F("load_u", flow + x), load()))
            b.set(x, x + isa.bytes)
    with b.while_(x < end):
        h, q = b.let("h", F("load_u", depth + x)), b.let("q", F("load_u", flow + x))
        h4 = b.let("h4", mul(mul(mul(h, h), h), h))
        dry = b.let("dry", gt(least4, h4))

        def pick(p, r):                                     # p in a dry lane, else r
            return F("vor", both(p, dry), F("vandnot", r, dry))

        def slow():
            top, root = mul(mul(root2, h), q), F("vsqrtf32", add(h4, least4))
            b.store_vec(out + x, pick(div(top, root), div(q, h)) if form == "design" else div(pick(top, q), pick(root, h)))
        if form == "skip":
            with b.if_(F("any_nonzero", dry), likely=False):
                slow()
            with b.else_():
                b.store_vec(out + x, div(q, h))
        else:
            slow()
        b.set(x, x + isa.bytes)
    b.ret(0)
    return b.build()


def main(out):
    mod = Module("nvol_x86_64")
    mod.arch = "x86_64"
    names = {"SLOPES": [], "VELOCITY": []}
    for isa in ("avx2", "sse2"):
        for group, forms, make in (("SLOPES", SLOPES, slopes), ("VELOCITY", VELOCITY, velocity)):
            for form in forms:
                names[group].append(f"{isa}_{group.lower()}_{form}")
                mod.functions.append(make(names[group][-1], ISAS[isa], form))
    for d, kernels in (("c", ()), ("asm", ("x86_64",))):
        os.makedirs(f"{out}/{d}", exist_ok=True)
        for file, text in c_backend.generate({"x86_64": mod}, "c", asm_kernels=set(kernels)).items():
            with open(f"{out}/{d}/{file}", "w", newline="\n", encoding="utf-8") as fh:
                fh.write(text)
    with open(f"{out}/asm/k.asm", "w", newline="\n", encoding="utf-8") as fh:
        fh.write(library(mod, "sysv", "nasm"))
    with open(f"{out}/names.h", "w", newline="\n", encoding="utf-8") as fh:
        for group, list_ in names.items():
            fh.write(f"#define {group} " + " ".join(f"X({name})" for name in list_) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
