"""Contracts the interpreter checks instead of trusting (audit A34)."""
import pytest

from nvol import ir
from nvol.interp import UB, Interpreter, Memory
from nvol.ir import BOOL, PTR, USIZE, Builder
from nvol.primitives import PRIMS


class Ctx:
    def __init__(self, nbytes):
        self.nbytes = nbytes
        self.mem = Memory(bytes(64), 0x1000)


@pytest.mark.parametrize("name, args", [("load_half_bcast", lambda c: [0x1000]),
                                        ("swap_halves", lambda c: [tuple(range(c.nbytes))])])
def test_256_bit_only(name, args):
    """load_half_bcast and swap_halves are 256-bit only: on 128 bits the reference used to
    compute a value no lowering does."""
    assert len(PRIMS[name].ref(Ctx(32), *args(Ctx(32)))) == 32
    c = Ctx(16)
    with pytest.raises(AssertionError, match="256-bit"):
        PRIMS[name].ref(c, *args(c))


def test_unbounded_while_is_reported():
    """A While whose condition never turns false is a UB report, not a hung interpreter."""
    b = Builder("f", USIZE)
    p = b.param("p", PTR)
    i = b.var("i", 0)
    with b.while_(ir.Bin("lt", i, ir.Const(1, USIZE), BOOL)):
        b.set(i, ir.Bin("wmul", i, ir.Const(2, USIZE), USIZE))
    b.ret(ir.PtrAddr(p))
    mod = ir.Module("m", [b.build()])
    with pytest.raises(UB, match="While"):
        Interpreter(mod, Memory(bytes(16), 0x1000)).call("f", [0x1000])
