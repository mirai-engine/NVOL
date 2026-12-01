"""Poly1305 (PENDING C4): RFC 8439 2.5's one-time authenticator, libsodium's
crypto_onetimeauth_poly1305. Every function is constant time (docs/CRYPTO_API.md): the key, the
message and the state are secret; the lengths are public.

The arithmetic is poly1305-donna-64's (libsodium's scalar code): the accumulator h and the key's
r in radix 2^44 (three limbs of 44, 44 and 42 bits), each product of a block step a 128-bit sum
of three 64x64 -> 128-bit products (wmul for the low half, mulhi64 for the high), carried as a
(lo, hi) pair; the carry out of the low half is computed from bits ((a & b) | ((a | b) & ~s)) >>
63, never a comparison, so no backend can turn it into a branch.

The incremental form works on a 64-byte state the caller holds (8 u64, little-endian):
  0 r0, 8 r1, 16 r2 (r clamped, radix 2^44), 24 h0, 32 h1, 40 h2, 48 s_lo, 56 s_hi (key[16..32))
  nvol_poly1305_init(st, key)             r, s from the 32-byte key, h = 0
  nvol_poly1305_blocks(st, msg, len, hibit) whole 16-byte blocks of msg[0..len) (len a multiple
                                          of 16), each with 2^128 added when hibit is 1 (every
                                          block but a padded last one); RFC 8439's AEAD pads
                                          to 16 with zeros, so all of its blocks take hibit 1
  nvol_poly1305_finish(out16, st, msg, len) the last len (< 16) bytes, padded with 1 then zeros
                                          (none when len is 0), then the tag (h mod 2^130 - 5,
                                          plus s, mod 2^128)
nvol_poly1305 is the one-shot form. The oracle is nvol/oracle_crypto.py poly1305.
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, U64, U8, USIZE, VOID, Builder, Call, Const, Function, Module, prim

M44 = (1 << 44) - 1
M42 = (1 << 42) - 1
M64 = (1 << 64) - 1
STATE = 64


def _carry(s, a, b):
    """The carry out of s = a + b (64 bits), as 0 or 1, from bits alone."""
    return ((a & b) | ((a | b) & (s ^ Const(M64, U64)))) >> 63


class _Wide:
    """A 128-bit value as (lo, hi) variables."""

    def __init__(self, b, name, x, y):
        self.b = b
        self.lo = b.var(f"{name}l", x.wmul(y))
        self.hi = b.var(f"{name}h", prim("mulhi64", x, y))

    def add_mul(self, x, y):
        b = self.b
        lo = b.let("pl", x.wmul(y))
        hi = b.let("ph", prim("mulhi64", x, y))
        s = b.let("sl", self.lo.wadd(lo))
        b.set(self.hi, self.hi.wadd(hi).wadd(_carry(s, self.lo, lo)))
        b.set(self.lo, s)

    def add64(self, x):
        b = self.b
        s = b.let("sl", self.lo.wadd(x))
        b.set(self.hi, self.hi.wadd(_carry(s, self.lo, x)))
        b.set(self.lo, s)

    def shr(self, n):
        """The value >> n (n < 64), as a u64 (the products here stay under 2^108)."""
        return (self.lo >> n) | (self.hi << (64 - n))


def _block(b, r, s, h, t0, t1, hibit):
    """h = (h + block) * r mod 2^130 - 5, partly reduced: the block's 128 bits t1:t0 plus
    hibit << 128."""
    r0, r1, r2 = r
    s1, s2 = s
    h0, h1, h2 = h
    b.set(h0, h0.wadd(t0 & M44))
    b.set(h1, h1.wadd(((t0 >> 44) | (t1 << 20)) & M44))
    b.set(h2, h2.wadd(((t1 >> 24) & M42) | (hibit << 40)))
    d0 = _Wide(b, "d0", h0, r0)
    d0.add_mul(h1, s2)
    d0.add_mul(h2, s1)
    d1 = _Wide(b, "d1", h0, r1)
    d1.add_mul(h1, r0)
    d1.add_mul(h2, s2)
    d2 = _Wide(b, "d2", h0, r2)
    d2.add_mul(h1, r1)
    d2.add_mul(h2, r0)
    c = b.var("c", d0.shr(44))
    b.set(h0, d0.lo & M44)
    d1.add64(c)
    b.set(c, d1.shr(44))
    b.set(h1, d1.lo & M44)
    d2.add64(c)
    b.set(c, d2.shr(42))
    b.set(h2, d2.lo & M42)
    b.set(h0, h0.wadd(c.wmul(5)))
    b.set(c, h0 >> 44)
    b.set(h0, h0 & M44)
    b.set(h1, h1.wadd(c))


def _key_r(b, key):
    """r from key[0..16), clamped (RFC 8439 2.5: r &= 0x0ffffffc0ffffffc0ffffffc0fffffff), in
    radix 2^44; and s1, s2 = 20 r1, 20 r2 (a limb product that passes 2^130 comes back times 5,
    and radix 2^44 has 132 bits: 2^132 = 4 * 2^130 = 20 mod 2^130 - 5)."""
    t0 = b.let("k0", prim("load64", key))
    t1 = b.let("k1", prim("load64", key + 8))
    r = [b.let("r0", t0 & 0xFFC0FFFFFFF), b.let("r1", ((t0 >> 44) | (t1 << 20)) & 0xFFFFFC0FFFF),
         b.let("r2", (t1 >> 24) & 0x00FFFFFFC0F)]
    return r


def _s(b, r):
    return [b.let("s1", r[1].wmul(20)), b.let("s2", r[2].wmul(20))]


def _absorb(b, r, s, h, msg, length, hibit):
    """Every whole 16-byte block of msg[0..length)."""
    p, left = b.var("p", msg), b.var("left", length)
    with b.while_(left >= 16):
        t0 = b.let("t0", prim("load64", p))
        t1 = b.let("t1", prim("load64", p + 8))
        _block(b, r, s, h, t0, t1, hibit)
        b.set(p, p + 16)
        b.set(left, left - 16)
    return p, left


def _last(b, r, s, h, msg, length):
    """A last block of length (< 16, public) bytes, padded with 1 then zeros; none when 0."""
    with b.if_(length > 0):
        t0, t1 = b.var("t0", Const(0, U64)), b.var("t1", Const(0, U64))
        i = b.var("i", Const(0, USIZE))
        with b.while_(i < length):
            byte = b.let("by", (msg + i).load8().cast(U64))
            with b.if_(i < 8):
                b.set(t0, t0 | (byte << (i.cast(U64) << 3)))
            with b.else_():
                b.set(t1, t1 | (byte << ((i.cast(U64) - 8) << 3)))
            b.set(i, i + 1)
        with b.if_(length < 8):
            b.set(t0, t0 | (Const(1, U64) << (length.cast(U64) << 3)))
        with b.else_():
            b.set(t1, t1 | (Const(1, U64) << ((length.cast(U64) - 8) << 3)))
        _block(b, r, s, h, t0, t1, Const(0, U64))


def _tag(b, h, s0, s1, out):
    """out[0..16) = (h mod 2^130 - 5) + s mod 2^128, h fully carried and reduced by masks."""
    h0, h1, h2 = h
    c = b.var("c", h1 >> 44)
    b.set(h1, h1 & M44)
    for _ in range(2):
        b.set(h2, h2.wadd(c))
        b.set(c, h2 >> 42)
        b.set(h2, h2 & M42)
        b.set(h0, h0.wadd(c.wmul(5)))
        b.set(c, h0 >> 44)
        b.set(h0, h0 & M44)
        b.set(h1, h1.wadd(c))
        b.set(c, h1 >> 44)
        b.set(h1, h1 & M44)
    b.set(h2, h2.wadd(c))
    # g = h + 5 - 2^130; h = g when that does not borrow (g2's bit 63 clear), by masks
    g0 = b.let("g0", h0.wadd(5))
    g1 = b.let("g1", h1.wadd(g0 >> 44))
    g2 = b.let("g2", h2.wadd(g1 >> 44).wsub(Const(1 << 42, U64)))
    keep = b.let("keep", (g2 >> 63).wsub(1))            # all ones when g >= 0
    drop = b.let("drop", keep ^ Const(M64, U64))
    b.set(h0, (h0 & drop) | (g0 & M44 & keep))
    b.set(h1, (h1 & drop) | (g1 & M44 & keep))
    b.set(h2, (h2 & drop) | (g2 & keep))
    # h + s mod 2^128, in radix 2^64
    w0 = b.let("w0", h0 | (h1 << 44))
    w1 = b.let("w1", (h1 >> 20) | (h2 << 24))
    o0 = b.let("o0", w0.wadd(s0))
    b.store64(out, o0)
    b.store64(out + 8, w1.wadd(s1).wadd(_carry(o0, w0, s0)))


def _load_state(b, st):
    r = [b.let(f"r{i}", prim("load64", st + 8 * i if i else st)) for i in range(3)]
    h = [b.var(f"h{i}", prim("load64", st + 24 + 8 * i)) for i in range(3)]
    return r, _s(b, r), h


def _store_h(b, st, h):
    for i in range(3):
        b.store64(st + 24 + 8 * i, h[i])


def init() -> Function:
    b = Builder("nvol_poly1305_init", VOID, public=True, ct=True, secret=("st", "key"),
                doc="st[0..64) = the Poly1305 state of the 32-byte key (r clamped, h = 0)")
    st, key = b.param("st", MPTR), b.param("key", PTR)
    for i, v in enumerate(_key_r(b, key)):
        b.store64(st + 8 * i if i else st, v)
    for i in range(3):
        b.store64(st + 24 + 8 * i, Const(0, U64))
    b.store64(st + 48, prim("load64", key + 16))
    b.store64(st + 56, prim("load64", key + 24))
    b.ret()
    return b.build()


def blocks() -> Function:
    b = Builder("nvol_poly1305_blocks", VOID, public=True, ct=True, secret=("st", "msg"),
                doc="the Poly1305 state st after the whole 16-byte blocks of msg[0..len) (len a "
                    "multiple of 16), 2^128 added to each when hibit is 1")
    st, msg = b.param("st", MPTR), b.param("msg", PTR)
    length, hibit = b.param("len", USIZE), b.param("hibit", U32)
    r, s, h = _load_state(b, st)
    _absorb(b, r, s, h, msg, length, b.let("hb", hibit.cast(U64)))
    _store_h(b, st, h)
    b.ret()
    return b.build()


def finish() -> Function:
    b = Builder("nvol_poly1305_finish", VOID, public=True, ct=True, secret=("st", "msg"),
                doc="out[0..16) = the Poly1305 tag of the state st after msg[0..len) (len < 16: a "
                    "last block padded with 1 then zeros; none when len is 0)")
    out, st = b.param("out", MPTR), b.param("st", MPTR)
    msg, length = b.param("msg", PTR), b.param("len", USIZE)
    r, s, h = _load_state(b, st)
    _last(b, r, s, h, msg, length)
    _tag(b, h, b.let("sk0", prim("load64", st + 48)), b.let("sk1", prim("load64", st + 56)), out)
    b.ret()
    return b.build()


def one_shot() -> Function:
    b = Builder("nvol_poly1305", USIZE, public=True, ct=True, secret=("msg", "key"),
                doc="out[0..16) = Poly1305(key[0..32), msg[0..len)): RFC 8439 2.5, libsodium's "
                    "crypto_onetimeauth_poly1305. Returns 0.")
    out, msg = b.param("out", MPTR), b.param("msg", PTR)
    length, key = b.param("len", USIZE), b.param("key", PTR)
    r = _key_r(b, key)
    s = _s(b, r)
    h = [b.var(f"h{i}", Const(0, U64)) for i in range(3)]
    p, left = _absorb(b, r, s, h, msg, length, Const(1, U64))
    _last(b, r, s, h, p, left)
    _tag(b, h, b.let("sk0", prim("load64", key + 16)), b.let("sk1", prim("load64", key + 24)), out)
    b.ret(Const(0, USIZE))
    return b.build()


def build(isas: list, mod: Module) -> None:
    mod.functions += [init(), blocks(), finish(), one_shot()]
