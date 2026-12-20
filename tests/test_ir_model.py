"""The IR's memory and value model, as the interpreter enforces it (audit A31-A33)."""
import pytest

from nvol import ir
from nvol.interp import UB, Interpreter, Memory
from nvol.ir import BOOL, MPTR, PTR, U32, USIZE, Builder

HAY, OUT = 0x1000, 0x9000


def _run(build, args, out=bytes(16)):
    b = Builder("f", USIZE)
    build(b)
    mod = ir.Module("m", [b.build()])
    mem = Memory(bytes(16), HAY, readonly=True)
    mem.add(out, OUT)
    return Interpreter(mod, mem).call("f", args)


def _p(b, name="p", ty=PTR):
    return b.param(name, ty)


def test_regions_hold_in_bounds():
    """The checks below refuse only what crosses regions: inside one, all of it runs."""
    def f(b):
        p, q = _p(b), _p(b, "q")
        with b.if_(ir.Bin("lt", p, q, BOOL)):
            b.ret(q - p)
        b.ret(0)
    assert _run(f, [HAY + 2, HAY + 16]) == 14


@pytest.mark.parametrize("case", ["cross", "compare", "diff", "store-haystack"])
def test_pointer_tied_to_its_region(case):
    """Audit A31: a pointer moved into another region, a comparison or difference of
    pointers of two regions, and a store into the haystack all used to pass."""
    def f(b):
        p, q = _p(b), _p(b, "q", MPTR)
        if case == "cross":
            b.ret(ir.PtrAddr(p + (OUT - HAY)))
        elif case == "compare":
            with b.if_(ir.Bin("lt", p, q, BOOL)):
                b.ret(1)
            b.ret(0)
        elif case == "diff":
            b.ret(q - p)
        else:
            b.store8(_p(b, "h", MPTR), 1)
            b.ret(0)
    args = [HAY, OUT] + ([HAY] if case == "store-haystack" else [])
    with pytest.raises(UB):
        _run(f, args)


def test_mptr_arithmetic_is_pointer_arithmetic():
    """Audit A32: mptr - n was an integer Bin (no bounds check) and mptr - mptr was typed
    MPTR."""
    b = Builder("f", USIZE)
    p, q = b.param("p", MPTR), b.param("q", MPTR)
    back = p - 1
    assert type(back) is ir.PtrSub and back.ty is MPTR
    d = q - p
    assert type(d) is ir.PtrDiff and d.ty is USIZE
    def f(b):
        b.ret(ir.PtrAddr(_p(b, "p", MPTR) - 1))
    with pytest.raises(UB):
        _run(f, [OUT])


@pytest.mark.parametrize("value, ty", [(None, U32), (None, ir.U64), (None, MPTR), (-1, USIZE), (-1, U32)])
def test_constants_refused(value, ty):
    """Audit A33: Const(None) of a type other than USIZE/PTR, and negative constants, meant
    different values to the interpreter and to C."""
    with pytest.raises(ValueError):
        ir.Const(value, ty)


def test_constants_kept():
    assert ir.Const(None, USIZE).value is None and ir.Const(None, PTR).value is None
    assert ir.Const(0, U32).value == 0
