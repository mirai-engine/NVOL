"""What the x86-64 frame and register allocation must never produce (audit A35, A36)."""
import pytest

import gencache

from nvol.asm import x86
from nvol.asm.abi import ABIS
from nvol.asm.mir import PHYS, VECS, Imm, Ins, Reg
from nvol.kernels import build_modules


def _tail_through_rax(callee_saved: str):
    """A function that writes a callee-saved register (so it pushes it: a frame) and leaves
    by `jmp rax`, as a tail call through a function table does."""
    r = PHYS[callee_saved]
    return [Ins("mov", [Reg(r, 64), Imm(1)], defs=[r]),
            Ins("tailcall", [Reg(PHYS["rax"], 64)], uses=[PHYS["rax"]])]


def test_win64_tail_call_through_register_needs_no_frame():
    """Audit A35: Win64 version-1 unwind info cannot describe `jmp rax` after an epilogue.
    It used to be generated; only nvol_teddy_find_raw being frameless kept it out."""
    with pytest.raises(NotImplementedError, match="Win64 tail call"):
        x86.frame(_tail_through_rax("rbx"), ABIS["win64"], 0)
    # frameless, and System V (DWARF CFI describes any epilogue): allowed
    x86.frame([_tail_through_rax("rbx")[1]], ABIS["win64"], 0)
    x86.frame(_tail_through_rax("rbx"), ABIS["sysv"], 0)


@pytest.mark.parametrize("abi", ["win64", "sysv"])
def test_vzeroupper_clobbers_every_vector(abi):
    """Audit A36: vzeroupper declared nothing, so a 256-bit value could be allocated across
    it; every one, in every AVX2 kernel, now clobbers all vector registers."""
    mod = build_modules()["x86_64"]
    vecs = {PHYS[v] for v in VECS}
    seen, code = 0, gencache.machine_code(abi)
    for f in mod.functions:
        if f.isa != "avx2":
            continue
        for ins in code[f.name]:
            if ins.op == "vzeroupper":
                seen += 1
                assert vecs <= set(ins.clobbers), (f.name, ins.clobbers)
    assert seen > 20, seen
