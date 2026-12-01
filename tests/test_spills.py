"""The register allocator's cost on ChaCha's rounds loops: the spill memory operations (stack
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
}


@pytest.fixture(scope="module")
def mod():
    return build_modules(["chacha"])["x86_64"]


def rounds_loop(code):
    """The shortest loop (a backward jump to a label) that does vector adds: the rounds."""
    at = {ins.args[0].name: i for i, ins in enumerate(code) if ins.op == "label"}
    best = None
    for i, ins in enumerate(code):
        if ins.op.startswith("j") and ins.args and getattr(ins.args[0], "name", None) in at \
                and at[ins.args[0].name] < i:
            body = code[at[ins.args[0].name]:i + 1]
            if any(x.op in ("paddd", "vpaddd") for x in body) and (best is None or len(body) < len(best)):
                best = body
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
