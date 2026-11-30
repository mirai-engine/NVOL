"""The machine code's constant-time check (nvol/asm/ctcheck.py), for System V, Win64 and A64:
the ct functions of both modules keep the rules, and the IR check's test kernels that break
one, lowered by NVOL, are refused (the layer's standing red checks)."""
import pytest

from nvol import ir
from nvol.asm import ctcheck
from nvol.ir import PTR, USIZE, Builder, Call
from nvol.kernels import build_modules
from test_ctcheck import RULES, _kernel

ABIS = ["sysv", "win64", "aapcs64"]


def test_kernels_keep_the_rules():
    for arch, mod in build_modules().items():
        assert any(f.ct for f in mod.functions), arch
        assert ctcheck.check_module(mod) == [], arch


# what each IR violation becomes in the machine code: a jump on the flags (x86, A64) or a
# test-and-branch on the register (A64), a conditional move, or a secret address. The call
# rule needs a call left in the code: g is inlined here, so it is tested on its own below.
EXPECT = {
    "a branch on a secret": ("a branch on",),
    "a loop condition on a secret": ("a branch on",),
    "short-circuit `and` on a secret": ("a branch on",),
    "max on a secret": ("a conditional move",),
    "a secret pointer offset": ("a memory operand with a secret base or index",),
    "table t indexed by a secret": ("a memory operand with a secret base or index",),
    "a store at a secret address": ("a memory operand with a secret base or index",),
}
CASES = [(body, why, abi) for body, why in RULES if why in EXPECT for abi in ABIS]


@pytest.mark.parametrize("body,why,abi", CASES, ids=[f"{w}-{a}" for _, w, a in CASES])
def test_refused(body, why, abi):
    f, mod = _kernel(body)
    errors = ctcheck.check_function(f, abi, mod)
    assert any(e in msg for msg in errors for e in EXPECT[why]), errors


def _caller(helper_ct):
    b = Builder("f", USIZE, ct=True, secret=("k",))
    k, p = b.param("k", PTR), b.param("p", PTR)
    b.ret(Call("g", [p.load8().cast(USIZE), k.load8().cast(USIZE)], USIZE))
    gb = Builder("g", USIZE, noinline=True, ct=helper_ct, secret=("x",) if helper_ct else ())
    y, x = gb.param("y", USIZE), gb.param("x", USIZE)
    gb.ret(x + y)
    f = b.build()
    return f, ir.Module("t", [f, gb.build()])


@pytest.mark.parametrize("abi", ABIS)
def test_call(abi):
    f, mod = _caller(False)
    errors = ctcheck.check_function(f, abi, mod)
    assert len(errors) == 1 and "to g, which does not take it as secret" in errors[0], errors
    f, mod = _caller(True)
    assert ctcheck.check_function(f, abi, mod) == []


def test_unknown_opcode():
    f, mod = _kernel(lambda b, k, p, out, n: b.ret(0))
    from nvol.asm.mir import Ins
    with pytest.raises(ValueError, match="opcode 'rdrand' has no constant-time rule"):
        ctcheck.check_function(f, "sysv", mod, code=[Ins("rdrand", [])])
