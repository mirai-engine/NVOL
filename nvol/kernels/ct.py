"""Constant-time helpers of the cryptography (phase C, docs/CRYPTO_API.md):

  * `nvol_ct_eq(a, b, len)`: 1 when a[0..len) equals b[0..len), else 0, in a time that depends
    on len only: every byte pair is XORed and ORed into one accumulator, and the answer is
    computed from it without a comparison (libsodium's crypto_verify_n does the same). The
    AEAD opens compare their tags with it.
  * `nvol_wipe(p, len)`: zeroes p[0..len) with volatile stores, which no compiler may drop as
    dead (the buffer is usually freed right after), for key schedules and cipher states.

Both are `ct` functions: their secret parameters are named, and nvol/ctcheck.py (the IR),
nvol/asm/ctcheck.py (NVOL's assembly) and harness/ct/ (valgrind on every language) check
them. They are scalar on purpose: a tag is 16 or 32 bytes, a key state a few hundred."""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, U8, USIZE, VOID, Builder, Const, Module


def ct_eq():
    b = Builder("nvol_ct_eq", U32, public=True, ct=True, secret=("a", "b"),
                doc="1 if a[0..len) == b[0..len), else 0; the time depends on len only.")
    a, c, n = b.param("a", PTR), b.param("b", PTR), b.param("len", USIZE)
    d = b.var("d", Const(0, U8))
    i = b.var("i", 0)
    with b.while_(i < n):
        b.set(d, d | ((a + i).load8() ^ (c + i).load8()))
        b.set(i, i + 1)
    # d - 1 borrows into bit 8 only when d == 0
    b.ret((d.cast(U32).wsub(1) >> 8) & 1)
    return b.build()


def wipe():
    b = Builder("nvol_wipe", VOID, public=True, ct=True, secret=("p",),
                doc="Zeroes p[0..len) with stores no compiler may remove.")
    p, n = b.param("p", MPTR), b.param("len", USIZE)
    i = b.var("i", 0)
    with b.while_(i < n):
        b.store8(p + i, 0, volatile=True)
        b.set(i, i + 1)
    return b.build()


def build(isas: list, mod: Module) -> None:
    mod.functions += [ct_eq(), wipe()]
