"""The IR's constant-time check (nvol/ctcheck.py): the ct functions of both modules keep the
rules, and a test kernel breaking each rule is refused (the layer's standing red checks)."""
import pytest

from nvol import ctcheck, ir
from nvol.ir import MPTR, PTR, U8, USIZE, Builder, Call, Const, TableLoad, land, max_
from nvol.kernels import build_modules


def test_kernels_keep_the_rules():
    for arch, mod in build_modules().items():
        cts = [f.name for f in mod.functions if f.ct]
        assert cts, arch
        assert ctcheck.check_module(mod) == [], arch


def _kernel(body, secret=("k",), helper_ct=False):
    """A ct function f(k: PTR, p: PTR, out: MPTR, n: USIZE) -> USIZE whose body `body(b, k, p,
    out, n)` builds, in a module with a helper g(x: USIZE) (ct when helper_ct, taking x as
    secret) and a 256-byte table t."""
    b = Builder("f", USIZE, ct=True, secret=secret)
    k, p, out, n = b.param("k", PTR), b.param("p", PTR), b.param("out", MPTR), b.param("n", USIZE)
    body(b, k, p, out, n)
    f = b.build()
    gb = Builder("g", USIZE, ct=helper_ct, secret=("x",) if helper_ct else ())
    gb.ret(gb.param("x", USIZE))
    mod = ir.Module("t", [f, gb.build()], tables={"t": bytes(256)})
    return f, mod


def _secret(k):
    return k.load8().cast(USIZE)


def _ret0(b, *_):
    b.ret(0)


def _branch(b, k, p, out, n):
    with b.if_(_secret(k).ne(0)):
        b.ret(1)
    b.ret(0)


def _loop(b, k, p, out, n):
    i = b.var("i", 0)
    with b.while_(i < _secret(k)):
        b.set(i, i + 1)
    b.ret(i)


def _short_circuit(b, k, p, out, n):
    b.ret(land(n.ne(0), _secret(k).ne(0)).cast(USIZE))


def _max(b, k, p, out, n):
    b.ret(max_(n, _secret(k)))


def _offset(b, k, p, out, n):
    b.ret((p + _secret(k)).load8().cast(USIZE))


def _table(b, k, p, out, n):
    b.ret(TableLoad("t", k.load8()).cast(USIZE))


def _call(b, k, p, out, n):
    b.ret(Call("g", [_secret(k)], USIZE))


def _store(b, k, p, out, n):
    b.store8(out + _secret(k), 0)
    b.ret(0)


RULES = [
    (_branch, "a branch on a secret"),
    (_loop, "a loop condition on a secret"),
    (_short_circuit, "short-circuit `and` on a secret"),
    (_max, "max on a secret"),
    (_offset, "a secret pointer offset"),
    (_table, "table t indexed by a secret"),
    (_call, "a secret passed to g, which does not take it as secret"),
    (_store, "a store at a secret address"),
]


@pytest.mark.parametrize("body,why", RULES, ids=[w for _, w in RULES])
def test_refused(body, why):
    f, mod = _kernel(body)
    assert f"f: {why}" in ctcheck.check_function(f, mod)


def test_allowed():
    # the same shapes on public values, a secret computed with and returned, and a secret
    # passed to a ct function that takes it as secret
    def ok(b, k, p, out, n):
        i = b.var("i", 0)
        acc = b.var("acc", Const(0, U8))
        with b.while_(i < n):
            b.set(acc, acc | (k + i).load8())
            with b.if_(land(n.ne(0), (p + i).load8().ne(0))):
                b.store8(out + i, (k + i).load8())
            b.set(i, i + 1)
        b.ret(Call("g", [acc.cast(USIZE)], USIZE) + max_(n, 3))
    f, mod = _kernel(ok, helper_ct=True)
    assert ctcheck.check_function(f, mod) == []


def test_secret_flows_through_variables():
    # a secret copied through a mutable variable assigned after its use in the loop condition
    def late(b, k, p, out, n):
        i = b.var("i", 0)
        j = b.var("j", 0)
        with b.while_(j < n):
            b.set(j, i)
            b.set(i, _secret(k))
        b.ret(0)
    f, mod = _kernel(late)
    assert "f: a loop condition on a secret" in ctcheck.check_function(f, mod)


def test_secret_must_name_a_parameter():
    f, mod = _kernel(_ret0, secret=("key",))
    assert ctcheck.check_function(f, mod) == ["f: secret names no parameter: ['key']"]
