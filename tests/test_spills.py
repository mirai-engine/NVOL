"""The register allocator's cost on ChaCha's and Salsa20's rounds loops: the spill memory operations (stack
loads and stores) in each core's innermost vector loop, on both x86-64 ABIs, at most a bound.
The bound is what the allocator reaches today; a change that spills more there fails here
before it shows in a benchmark (the asm at half the C's speed was this count: docs/PENDING.md
C3)."""
import pytest

from nvol.asm import compile_function
from nvol.kernels import build_modules

# core -> the most stack loads and stores its rounds loop may take
BOUND = {
    "nvol_chacha_core_sse2": 16,
    "nvol_chacha_core_ssse3": 16,
    "nvol_chacha_core_avx2": 16,
    # Salsa20's quarter round keeps a sum and a rotation live beside the 16 state vectors
    # (measured 2026-12-20; the allocator's spill choice is PENDING C3x)
    "nvol_salsa_core_sse2": 23,
    "nvol_salsa_core_avx2": 23,
}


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
