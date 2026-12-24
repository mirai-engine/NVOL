"""ARCHIVED, not used. The forms that nvol/kernels/fwht16.py was chosen from (PENDING, O9), each the kernel with one
piece changed:

    kernel     a stage inside a register is one shuffle, one XOR and one sum; eight vectors at once (4 transforms in
               lanes of 8, 2 in lanes of 4), a stage of all before the next
    two        four vectors at once
    single     a transform at a time
    shuffles   two shuffles, one XOR and one sum: the prototype's
    joined     AVX2 only: the stages of 4 and of 8 each gather their firsts and their seconds with two vperm2i128, and
               take a sum and a difference

The cycles of each are in docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md ("O9, the kernel").

To run it again (Linux with perf_event_open; WSL Arch), from the root of the repository:

    python archive/fwht16_forms.py /tmp/forms
    gcc -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/gcc archive/fwht16_forms.c /tmp/forms/c/nvol.c
    clang -O2 -I/tmp/forms -I/tmp/forms/c -o /tmp/forms/clang archive/fwht16_forms.c /tmp/forms/c/nvol.c
    nasm -f elf64 /tmp/forms/asm/k.asm -o /tmp/forms/k.o
    gcc -O2 -I/tmp/forms -I/tmp/forms/asm -o /tmp/forms/asm-bench archive/fwht16_forms.c /tmp/forms/asm/nvol.c /tmp/forms/k.o
    taskset -c 2 /tmp/forms/gcc"""
import inspect
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nvol.asm import library
from nvol.backends import c as c_backend
from nvol.ir import Module
from nvol.isa import ISAS
from nvol.kernels import fwht16

SOURCE = inspect.getsource(fwht16)


def variant(*changes):
    """The kernel's module with pieces of its text replaced."""
    text = SOURCE
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    scope = {"__name__": "nvol.kernels.form", "__package__": "nvol.kernels"}
    exec(compile(text, "form", "exec"), scope)
    return scope["core"]


TURN = 'v = [b.let("x", prim("vaddf32", prim(turn, x), prim("vxor", x, minus))) for x in v]'
AHEAD = "with b.while_(left >= AT_ONCE * V // 32):\n        transforms(AT_ONCE * V // 32)\n    "
FORMS = {
    "kernel": variant(),
    "two": variant(("AT_ONCE = 4 ", "AT_ONCE = 2 ")),
    "single": variant((AHEAD, "")),
    "shuffles": variant((TURN, '''first, second = {"vshuf32_b1": ("vshuf32_a0", "vshuf32_f5"), "vshuf32_4e": ("vshuf32_44", "vshuf32_ee"),
                             "swap_halves": ("vperm64_44", "vperm64_ee")}[turn]
            v = [b.let("x", prim("vaddf32", prim(first, x), prim("vxor", prim(second, x), minus))) for x in v]''')),
    "joined": variant(("    if wide:\n        turns.append(", "    if 0:\n        turns.append("),
                      ("        for half in (1, 2)[:1 if wide else 2]:", '''        for _ in range(2):
            halves = [[b.let("y", prim(f"vperm128_{k}", *v[i:i + 2])) for k in ("20", "31")] for i in range(0, len(v), 2)]
            v = [b.let("x", prim(f, lo, hi)) for lo, hi in halves for f in ("vaddf32", "vsubf32")]
        for half in ():''')),
}


def main(out):
    mod, names = Module("nvol_x86_64"), []
    mod.arch = "x86_64"
    for isa in ("sse2", "avx2"):
        for form, core in FORMS.items():
            if form == "joined" and isa == "sse2":
                continue
            f = core(ISAS[isa])
            f.public, f.name = True, f"{isa}_{form}"
            mod.functions.append(f)
            names.append(f.name)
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
