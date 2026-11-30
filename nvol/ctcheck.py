"""Constant time, first layer: the IR of every function marked `ct` (docs/CRYPTO_API.md).

A `ct` function names its secret parameters (`Function.secret`): an integer or vector
parameter holds a secret value, a pointer parameter points to secret data (a key, a state, a
plaintext, a tag being checked). Secrecy flows from them through every expression: a value
computed from a secret is secret, and so is every load through a pointer to secret data. The
function must not

  * branch on a secret: the condition of an `If` or a `While` (and a `While`'s `exit_first`),
    or the operands of `land`/`lor`, which the languages evaluate with a branch;
  * select with `max`/`min` on a secret, which a compiler may lower to a branch;
  * use a secret as an address: a pointer offset, a pointer that is itself secret, a table
    index, a function-table index;
  * pass a secret to a function that does not take it as secret (or to the caller's visitor).

A secret may be computed with, stored and returned: the caller decides what to do with the
result (a tag comparison's answer is the one value that is meant to leave).

What this layer does not see: memory. A secret stored through a public pointer and loaded back
through it reads as public here; every pointer a `ct` function reads secrets through must be
named secret. The second layer (nvol/asm/ctcheck.py) checks the same rules on NVOL's own
machine code, the third (harness/ct/run-valgrind.sh) on what each compiler made of the
generated languages, at run time."""
from __future__ import annotations

from . import ir

# expression operators a language evaluates with a branch, or may
BRANCHING = {"land": "short-circuit `and`", "lor": "short-circuit `or`", "max": "max", "min": "min"}


class _Taint:
    def __init__(self, f: ir.Function, mod: ir.Module):
        self.f, self.mod = f, mod
        self.secret: set = set()     # variables holding a secret value
        self.sptr: set = set()       # variables pointing to secret data
        for p in f.params:
            if p.name in f.secret:
                (self.sptr if p.ty in (ir.PTR, ir.MPTR) else self.secret).add(p.name)
        self.errors: list = []

    def bad(self, what: str) -> None:
        msg = f"{self.f.name}: {what}"
        if msg not in self.errors:
            self.errors.append(msg)

    def e(self, x) -> tuple:
        """(x holds a secret, x points to secret data)."""
        if isinstance(x, ir.Var):
            return x.name in self.secret, x.name in self.sptr
        if isinstance(x, ir.Const):
            return False, False
        if isinstance(x, ir.Bin):
            (sa, _), (sb, _) = self.e(x.a), self.e(x.b)
            if x.op in BRANCHING and (sa or sb):
                self.bad(f"{BRANCHING[x.op]} on a secret")
            return sa or sb, False
        if isinstance(x, (ir.Not, ir.Cast)):
            return self.e(x.a)
        if isinstance(x, (ir.PtrAdd, ir.PtrSub)):
            sp, pp = self.e(x.p)
            sn, _ = self.e(x.n)
            if sn:
                self.bad("a secret pointer offset")
            return sp or sn, pp
        if isinstance(x, ir.PtrDiff):
            return self.e(x.a)[0] or self.e(x.b)[0], False
        if isinstance(x, ir.PtrAddr):
            return self.e(x.p)[0], False
        if isinstance(x, ir.Load8):
            sp, pp = self.e(x.p)
            if sp:
                self.bad("a load at a secret address")
            return pp, False
        if isinstance(x, ir.TableLoad):
            if self.e(x.idx)[0]:
                self.bad(f"table {x.table} indexed by a secret")
            return False, False
        if isinstance(x, ir.Prim):
            s = False
            for a in x.args:
                sa, pa = self.e(a)
                if a.ty in (ir.PTR, ir.MPTR):
                    if sa:
                        self.bad(f"{x.name} at a secret address")
                    s = s or pa
                else:
                    s = s or sa
            return s, False
        if isinstance(x, ir.Call):
            g = self.mod.fn(x.fn) if self.mod else None
            s = False
            for a, q in zip(x.args, g.params if g else [None] * len(x.args)):
                sa, pa = self.e(a)
                if sa or pa:
                    s = True
                    if g is None or not g.ct or q.name not in g.secret:
                        self.bad(f"a secret passed to {x.fn}, which does not take it as secret")
            return s, False
        if isinstance(x, ir.CallTable):
            if self.e(x.idx)[0]:
                self.bad(f"function table {x.table} indexed by a secret")
            if any(any(self.e(a)) for a in x.args):
                self.bad(f"a secret passed through function table {x.table}")
            return False, False
        if isinstance(x, ir.Visit):
            if any(any(self.e(a)) for a in (x.cb, x.at, x.mask)):
                self.bad("a secret passed to the caller's visitor")
            return False, False
        raise TypeError(f"{self.f.name}: no constant-time rule for {type(x).__name__}")

    def assign(self, v: ir.Var, value) -> bool:
        s, p = self.e(value)
        grew = False
        if s and v.name not in self.secret:
            self.secret.add(v.name); grew = True
        if p and v.name not in self.sptr:
            self.sptr.add(v.name); grew = True
        return grew

    def block(self, stmts) -> bool:
        grew = False
        for s in stmts:
            if isinstance(s, (ir.Let, ir.Assign)):
                grew |= self.assign(s.var, s.value)
            elif isinstance(s, ir.While):
                if self.e(s.cond)[0] or (s.exit_first is not None and self.e(s.exit_first)[0]):
                    self.bad("a loop condition on a secret")
                grew |= self.block(s.body)
            elif isinstance(s, ir.If):
                if self.e(s.cond)[0]:
                    self.bad("a branch on a secret")
                grew |= self.block(s.then)
                if s.els:
                    grew |= self.block(s.els)
            elif isinstance(s, ir.Return):
                if s.value is not None:
                    self.e(s.value)
            elif isinstance(s, (ir.Store8, ir.Store32, ir.Store64, ir.StoreVec)):
                if self.e(s.ptr)[0]:
                    self.bad("a store at a secret address")
                self.e(s.value)
            else:
                raise TypeError(f"{self.f.name}: no constant-time rule for {type(s).__name__}")
        return grew


def check_function(f: ir.Function, mod: ir.Module = None) -> list:
    """The violations of f (empty when it keeps the rules). Variables are tainted for the whole
    function (no branch may depend on a secret, so no path can untaint one): the analysis runs
    until no variable becomes secret, then once more to report."""
    assert f.ct, f.name
    unknown = set(f.secret) - {p.name for p in f.params}
    if unknown:
        return [f"{f.name}: secret names no parameter: {sorted(unknown)}"]
    if f.ifunc:
        # dispatch on the CPU only (public): every target ct, with the same parameters secret
        errs = []
        for cond, target in f.ifunc:
            if cond is not None and not (isinstance(cond, ir.Prim) and cond.name.startswith("cpu_")):
                errs.append(f"{f.name}: dispatch on something other than the CPU")
            g = mod.fn(target) if mod is not None else None
            if g is None or not g.ct or set(g.secret) != set(f.secret):
                errs.append(f"{f.name}: dispatch target {target} is not ct with the same secrets")
        return errs
    t = _Taint(f, mod)
    while t.block(f.body):
        t.errors.clear()
    return t.errors


def check_module(mod: ir.Module) -> list:
    """Every ct function's violations."""
    out = []
    for f in mod.functions:
        if f.ct:
            out += check_function(f, mod)
    return out
