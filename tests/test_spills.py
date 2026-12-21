"""The register allocator's cost on ChaCha's and Salsa20's rounds loops: the spill memory operations (stack
loads and stores) in each core's innermost vector loop, on both x86-64 ABIs, at most a bound.
The bound is what the allocator reaches today; a change that spills more there fails here
before it shows in a benchmark (the asm at half the C's speed was this count: docs/PENDING.md
C3)."""
import pytest

from nvol.asm import compile_function
from nvol.kernels import build_modules

# core -> the most stack loads and stores its rounds loop may take
# (C3x, 2026-12-21: a spilled source read as the memory operand, and the scratch registers held
# back sized by the loops alone, took ChaCha's AVX2 loop from 16 to 10, SSE2/SSSE3 to 12, and
# Salsa20's from 23 to 17)
BOUND = {
    "nvol_chacha_core_sse2": 12,
    "nvol_chacha_core_ssse3": 12,
    "nvol_chacha_core_avx2": 10,
    # Salsa20's quarter round keeps a sum and a rotation live beside the 16 state vectors
    "nvol_salsa_core_sse2": 17,
    "nvol_salsa_core_avx2": 17,
}
# the scalar rounds loops of HChaCha20 and HSalsa20 (16 state words in 13 free registers):
# 14 and 37 before C3x, when a store after the loop of two spilled values held a second
# scratch register back for the whole function
SCALAR_BOUND = {"nvol_hchacha20": 10, "nvol_hsalsa20": 26}


@pytest.fixture(scope="module")
def mod():
    return build_modules(["chacha", "salsa"])["x86_64"]


def rounds_loop(code):
    """Of the innermost loops (a backward jump to a label, with no other inside), the one with
    the most vector adds: the B-block step's rounds (the one-block loop below it has a quarter
    of them)."""
    at = {ins.args[0].name: i for i, ins in enumerate(code) if ins.op == "label"}
    loops = [(at[ins.args[0].name], i) for i, ins in enumerate(code)
             if ins.op.startswith("j") and ins.args and getattr(ins.args[0], "name", None) in at
             and at[ins.args[0].name] < i]
    best, adds = None, 0
    for s, e in loops:
        if any(s <= s2 and e2 <= e and (s2, e2) != (s, e) for s2, e2 in loops):
            continue
        body = code[s:e + 1]
        n = sum(x.op in ("paddd", "vpaddd") for x in body)
        if n > adds:
            best, adds = body, n
    return best


def stack_ops(body):
    return sum(1 for ins in body if any(
        getattr(getattr(a, "base", None), "name", "") == "rsp" for a in ins.args))


@pytest.mark.parametrize("abi", ["sysv", "win64"])
@pytest.mark.parametrize("name", sorted(BOUND))
def test_chacha_rounds_spills(mod, name, abi):
    body = rounds_loop(compile_function(mod.fn(name), abi, mod=mod))
    assert body is not None, f"{name}: no rounds loop found"
    n = stack_ops(body)
    assert n <= BOUND[name], f"{name} ({abi}): {n} stack loads and stores in the rounds loop, bound {BOUND[name]}"


def innermost(code):
    """The innermost loops (a backward jump to a label, with no other inside), as code slices."""
    at = {ins.args[0].name: i for i, ins in enumerate(code) if ins.op == "label"}
    loops = [(at[ins.args[0].name], i) for i, ins in enumerate(code)
             if ins.op.startswith("j") and ins.args and getattr(ins.args[0], "name", None) in at
             and at[ins.args[0].name] < i]
    return [code[s:e + 1] for s, e in loops
            if not any(s <= s2 and e2 <= e and (s2, e2) != (s, e) for s2, e2 in loops)]


@pytest.mark.parametrize("abi", ["sysv", "win64"])
@pytest.mark.parametrize("name", sorted(SCALAR_BOUND))
def test_scalar_rounds_spills(mod, name, abi):
    loops = innermost(compile_function(mod.fn(name), abi, mod=mod))
    assert len(loops) == 1, f"{name}: {len(loops)} innermost loops"
    n = stack_ops(loops[0])
    assert n <= SCALAR_BOUND[name], f"{name} ({abi}): {n} stack loads and stores in the rounds loop, bound {SCALAR_BOUND[name]}"
