"""ARCHIVED, not used. The forms that nvol/kernels/convert.py was chosen from (PENDING, O8), each the kernel with one
piece changed:

    to_q15      kernel    a NaN cleared (a comparison and an AND a vector)
                no_nan    a NaN left to the instructions: 32767 on x86, another answer on A64
    to_q15_batch          the same two
    from_q15    kernel    two vectors a step
                one       one
    max_abs_batch  kernel four rows a step on AVX2, two on SSE2: eight greatest magnitudes at once
                one       one row a step: two and four

The cycles of each are in docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md ("O8, the kernel").

To run it again (Linux with perf_event_open; WSL Arch), from the root of the repository:

    python archive/convert_forms.py /tmp/forms
    gcc -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/gcc archive/convert_forms.c /tmp/forms/c/nvol.c
    clang -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/clang archive/convert_forms.c /tmp/forms/c/nvol.c
    nasm -f elf64 /tmp/forms/asm/k.asm -o /tmp/forms/k.o
    gcc -O2 -I/tmp/forms -I/tmp/forms/asm -o /tmp/forms/asm-bench archive/convert_forms.c /tmp/forms/asm/nvol.c /tmp/forms/k.o
    taskset -c 2 /tmp/forms/gcc"""
import inspect
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nvol.asm import library
from nvol.backends import c as c_backend
from nvol.ir import Module
from nvol.isa import ISAS
from nvol.kernels import convert

SOURCE = inspect.getsource(convert)


def variant(old, new):
    """The kernel's module with a piece of its text replaced."""
    assert SOURCE.count(old) == 1, old
    scope = {"__name__": "nvol.kernels.form", "__package__": "nvol.kernels"}
    exec(compile(SOURCE.replace(old, new), "form", "exec"), scope)
    return scope


FORMS = {
    "kernel": variant("AHEAD = 8 ", "AHEAD = 8 "),
    "no_nan": variant('prim("vand", prim("vcvtf32i32", r), prim("vcmpeqf32", v, v))', 'prim("vcvtf32i32", r)'),
    "one_row": variant("down = AHEAD // across", "down = 1"),
}
ONE_VECTOR = variant('''        step(p, q)
        step(p + size, q + V)
        b.set(p, p + 2 * size)
        b.set(q, q + 2 * V)
        b.set(left, left - 2 * k)
    with b.if_(left > k):
        step(p, q)
''', '''        step(p, q)
        b.set(p, p + size)
        b.set(q, q + V)
        b.set(left, left - k)
''')
WHICH = {convert.TO_Q15: ("kernel", "no_nan"), convert.TO_Q15 + "_batch": ("kernel", "no_nan"), convert.FROM_Q15: ("kernel", "one"),
         convert.MAX: ("kernel",), convert.MAX + "_batch": ("kernel", "one_row"), convert.FROM_Q15 + "_batch": ("kernel",)}


def main(out):
    mod, names = Module("nvol_x86_64"), []
    mod.arch = "x86_64"
    for isa in ("sse2", "avx2"):
        for name, forms in WHICH.items():
            for form in forms:
                f = (ONE_VECTOR if form == "one" else FORMS[form])["CORES"][name](ISAS[isa])
                f.public = True
                if form != "kernel":
                    f.name += "_" + form
                mod.functions.append(f)
                kind = {"nvol_f32_to_q15": 0, "nvol_q15_to_f32": 1, "nvol_max_abs_f32": 2}[name.removesuffix("_batch")]
                names.append(f"X({f.name}, {kind}, {int(name.endswith('_batch'))})")
    for d, kernels in (("c", ()), ("asm", ("x86_64",))):
        os.makedirs(f"{out}/{d}", exist_ok=True)
        for file, text in c_backend.generate({"x86_64": mod}, "c", asm_kernels=set(kernels)).items():
            with open(f"{out}/{d}/{file}", "w", newline="\n", encoding="utf-8") as fh:
                fh.write(text)
    with open(f"{out}/asm/k.asm", "w", newline="\n", encoding="utf-8") as fh:
        fh.write(library(mod, "sysv", "nasm"))
    with open(f"{out}/names.h", "w", newline="\n", encoding="utf-8") as fh:
        fh.write("#define ALL " + " ".join(names) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
