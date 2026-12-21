"""The IR's own passes (nvol/ir.py), on small functions built for the purpose."""
import pytest

from nvol import ir
from nvol.ir import BOOL, MPTR, USIZE, Builder


def _unread(value_of):
    b = Builder("f", USIZE)
    p = b.param("p", MPTR)
    b.let("x", value_of(b, p))
    b.ret(0)
    return b


def test_unread_pure_let_is_dropped():
    f = _unread(lambda b, p: ir.Bin("add", ir.PtrAddr(p), ir.Const(1, USIZE), USIZE)).build()
    assert not any(isinstance(s, ir.Let) for s in f.body)


@pytest.mark.parametrize("value_of", [
    lambda b, p: ir.Call("g", [p], USIZE),
    lambda b, p: ir.Bin("add", ir.Call("g", [p], USIZE), ir.Const(1, USIZE), USIZE),
    lambda b, p: ir.CallTable("t", ir.Const(0, USIZE), [p], USIZE),
    lambda b, p: ir.Visit(b.param("cb", ir.VISIT), p, ir.Const(1, ir.U64)),
], ids=["call", "inside-bin", "call-table", "visit"])
def test_unread_call_is_refused(value_of):
    """Audit A27: an unread `let` of a call used to be dropped with the call, and with the
    callee's writes (the IR has no "call for effect" statement). It is refused instead."""
    with pytest.raises(ValueError, match="A27"):
        _unread(value_of).build()


def test_unread_assign_of_call_is_refused():
    b = Builder("f", USIZE)
    p = b.param("p", MPTR)
    v = b.var("x", 0)
    b.set(v, ir.Call("g", [p], USIZE))
    b.ret(0)
    with pytest.raises(ValueError, match="A27"):
        b.build()
