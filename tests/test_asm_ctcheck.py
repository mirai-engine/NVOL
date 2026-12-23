"""The machine code's constant-time check (nvol/asm/ctcheck.py), for System V, Win64 and A64:
the ct functions of both modules keep the rules, and the IR check's test kernels that break
one, lowered by NVOL, are refused (the layer's standing red checks)."""
import pytest

import gencache

from nvol import ir
from nvol.asm import ctcheck
from nvol.ir import PTR, USIZE, Builder, Call
from nvol.kernels import build_modules
from test_ctcheck import RULES, _kernel

ABIS = ["sysv", "win64", "aapcs64"]


def _stack_cases():
    """f passes a secret as the 8th argument (on the stack on both x86 ABIs) to g; f2 branches
    on the answer of a ct callee h whose only secret argument went on the stack."""
    from nvol.ir import MPTR, U8, Const
    b = Builder("f", USIZE, ct=True, secret=("k",))
    k = b.param("k", PTR)
    b.ret(Call("g", [Const(0, USIZE)] * 7 + [k.load8().cast(USIZE)], USIZE))
    f = b.build()
    gb = Builder("g", USIZE, noinline=True)
    ps = [gb.param(f"a{i}", USIZE) for i in range(8)]
    gb.ret(ps[7] + ps[0])
    b = Builder("f2", USIZE, ct=True, secret=("k",))
    k, out = b.param("k", PTR), b.param("out", MPTR)
    r = b.let("r", Call("h", [Const(0, USIZE)] * 7 + [k.load8().cast(USIZE)], USIZE))
    with b.if_(r.ne(0)):          # two stores: a branch, not a select
        b.store8(out, Const(1, U8))
        b.store8(out + 1, Const(2, U8))
    b.ret(Const(0, USIZE))
    f2 = b.build()
    hb = Builder("h", USIZE, noinline=True, ct=True, secret=("a7",))
    ps = [hb.param(f"a{i}", USIZE) for i in range(8)]
    hb.ret(ps[7] + ps[0])
    return (f, ir.Module("t", [f, gb.build()])), (f2, ir.Module("t2", [f2, hb.build()]))


@pytest.mark.parametrize("abi", ABIS)
def test_stack_arguments(abi):
    """Audit A13: a secret passed on the stack is followed like one in a register."""
    (f, mod), (f2, mod2) = _stack_cases()
    e1, e2 = ctcheck.check_function(f, abi, mod), ctcheck.check_function(f2, abi, mod2)
    assert any("secret" in m and "argument" in m for m in e1), e1
    assert any("a branch on" in m for m in e2), e2


def test_kernels_keep_the_rules():
    for arch, mod in build_modules().items():
        assert any(f.ct for f in mod.functions), arch
        code = {abi: gencache.lowered(abi) for abi in ctcheck.abis_of(mod)}
        assert ctcheck.check_module(mod, lowered=code) == [], arch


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


@pytest.mark.parametrize("abi", ABIS)
def test_lane_primitives_are_classified(abi):
    """Every lane primitive (nvol/lanes.py) of tests/test_prims.py, as a ct function whose input
    is secret: each opcode its lowering emits is classified (an unknown one raises), and none
    branches, moves conditionally or addresses memory on the secret."""
    import dataclasses
    import test_prims
    isas = ("neon",) if abi == "aapcs64" else ("sse2", "ssse3", "avx2")
    mod = ir.Module("lanes")
    mod.arch = "aarch64" if abi == "aapcs64" else "x86_64"
    for isa in isas:
        mod.functions += [dataclasses.replace(f, ct=True, secret=("src",))
                          for f in test_prims._lane_functions(isa)]
    assert len(mod.functions) > 700
    errors = [e for f in mod.functions for e in ctcheck.check_function(f, abi, mod)]
    assert errors == [], errors[:5]
