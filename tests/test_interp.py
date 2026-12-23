"""The kernels themselves (IR) against the oracle, under strict UB checks, for every
generated architecture (x86_64 and aarch64)."""
import pytest

import gencache

from nvol.__main__ import check
from nvol.kernels import build_modules

MODULES = build_modules()


@pytest.mark.parametrize("arch", sorted(MODULES))
def test_interpreter_matches_oracle(arch):
    abis = ("aapcs64",) if arch == "aarch64" else ("sysv", "win64")
    code = {abi: gencache.lowered(abi) for abi in abis}
    assert check(MODULES[arch], cases=20, seed=1234, lowered=code) == 0


@pytest.mark.parametrize("name", [f"nvol_{base}_scalar" for base in
                                  ("memchr", "memchr2", "memchr3", "memrchr", "memrchr2", "memrchr3")])
def test_swar_scalar_kernels(name):
    """The word-at-a-time kernels on their own, at every length 0..80 and alignment 0..7: the
    dispatch reaches them only under 16 bytes, but on a target without SIMD they take every
    length. The bytes are the ones that make SWAR's borrow mark a false byte (the needle +-1,
    its high bit flipped, 0x00, 0x7F, 0x80, 0xFF)."""
    import random
    from nvol.interp import Interpreter, Memory
    mod = MODULES["x86_64"]
    n = int(name[-8]) if name[-8].isdigit() else 1
    rev = "memrchr" in name
    rng = random.Random(5)
    for L in range(0, 81):
        for off in range(8):
            for _ in range(6):
                needles = [rng.randrange(256) for _ in range(n)]
                pool = [x for nd in needles for x in (nd, (nd + 1) & 255, (nd - 1) & 255, nd ^ 0x80)]
                pool += [0, 0x7F, 0x80, 0xFF]
                hits = rng.random() < 0.3
                hay = bytes(rng.choice(pool) if hits else rng.choice([x for x in pool if x not in needles] or [0])
                            for _ in range(L))
                base = 0x10000 + off
                got = Interpreter(mod, Memory(hay, base, readonly=True)).call(name, needles + [base, base + L])
                idx = [i for i, c in enumerate(hay) if c in needles]
                want = 0 if not idx else base + (idx[-1] if rev else idx[0])
                assert got == want, (name, L, off, needles, hay.hex(), got, want)
