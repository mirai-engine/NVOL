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
    h0, h1, h2 = h
    b.set(h0, h0.wadd(t0 & M44))
    b.set(h1, h1.wadd(((t0 >> 44) | (t1 << 20)) & M44))
    b.set(h2, h2.wadd(((t1 >> 24) & M42) | (hibit << 40)))
    _mul(b, r, s, h)


def _mul(b, r, s, h):
    """h = h * r mod 2^130 - 5, partly reduced (limbs under 2^44, 2^44 + a little, 2^42)."""
    r0, r1, r2 = r
    s1, s2 = s
    h0, h1, h2 = h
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
    return clamp(b, b.let("k0", prim("load64", key)), b.let("k1", prim("load64", key + 8)))


def clamp(b, t0, t1):
    """r from its 16 bytes as two little-endian u64, clamped, in radix 2^44."""
    return [b.let("r0", t0 & 0xFFC0FFFFFFF), b.let("r1", ((t0 >> 44) | (t1 << 20)) & 0xFFFFFC0FFFF),
            b.let("r2", (t1 >> 24) & 0x00FFFFFFC0F)]


def _s(b, r):
    return [b.let("s1", r[1].wmul(20)), b.let("s2", r[2].wmul(20))]


def _absorb(b, r, s, h, p, left, hibit):
    """Every whole 16-byte block left at p (variables: they move past the blocks)."""
    with b.while_(left >= 16):
        t0 = b.let("t0", prim("load64", p))
        t1 = b.let("t1", prim("load64", p + 8))
        _block(b, r, s, h, t0, t1, hibit)
        b.set(p, p + 16)
        b.set(left, left - 16)


# ---- AVX2: four blocks a step, one accumulator per u64 lane, in radix 2^26 ----
M26 = (1 << 26) - 1
VEC_MIN = 256           # below this many bytes the scalar loop runs (the powers of r cost ~4 blocks)
# NEON (PENDING C4b): two blocks a step, one power of r to make; not measured (QEMU only), so
# the threshold is the AVX2 one's reasoning for a single extra multiply
VEC_MIN_NEON = 128


def _to26(b, a, name):
    """A partly reduced radix-2^44 value (three limbs) as five radix-2^26 limbs (a1 may pass
    2^44 a little: its excess carries through the add into the top limb)."""
    a0, a1, a2 = a
    t = b.let(f"{name}t", (a1 >> 34).wadd(a2 << 10))
    return [b.let(f"{name}0", a0 & M26), b.let(f"{name}1", ((a0 >> 26) | (a1 << 18)) & M26),
            b.let(f"{name}2", (a1 >> 8) & M26), b.let(f"{name}3", t & M26), b.let(f"{name}4", t >> 26)]


def _vmul(b, h, r, s):
    """h (five vectors of u64 lanes, limbs in the low u32) times r, not carried: the schoolbook
    product, 5 r_i standing in for the limbs past 2^130 (vmuludq: u32 x u32 -> u64)."""
    d = []
    for i in range(5):
        fac = [r[i - j] if j <= i else s[5 + i - j] for j in range(5)]
        acc = prim("vmuludq", h[0], fac[0])
        for j in range(1, 5):
            acc = prim("vadd64", acc, prim("vmuludq", h[j], fac[j]))
        d.append(acc)
    return d


def _vcarry(b, d, m26):
    """The products' sums carried to limbs under 2^26 (limb 1 a little over)."""
    out = [None] * 5
    c = b.let("vc", prim("vshr64_26", d[0]))
    out[0] = prim("vand", d[0], m26)
    for i in range(1, 5):
        t = b.let("vt", prim("vadd64", d[i], c))
        c = b.let("vc", prim("vshr64_26", t))
        out[i] = prim("vand", t, m26)
    t0 = b.let("vt", prim("vadd64", out[0], prim("vadd64", c, prim("vshl64_2", c))))     # + 5c
    c = b.let("vc", prim("vshr64_26", t0))
    out[0] = prim("vand", t0, m26)
    out[1] = prim("vadd64", out[1], c)
    return out


def _absorb_vec(b, isa, r, s, h, p, left, hibit):
    """While at least VEC_MIN bytes are left (VEC_MIN_NEON on NEON), whole steps of W blocks
    (W = 4 on AVX2, 2 on NEON): lane j of step i takes block W i + j; every step but the last
    multiplies by r^W, the last lane j by r^(W - j) (on AVX2 the u64 lanes hold blocks 0, 2, 1, 3
    of a step: two 32-byte loads unpacked by 64 bits; on NEON blocks 0, 1). The lanes' sum is
    then h; p and left move past the steps."""
    W = 4 if isa == "avx2" else 2
    with b.if_(left >= (VEC_MIN if W == 4 else VEC_MIN_NEON)):
        pw = {1: list(r)}
        for k in range(2, W + 1):
            v = [b.var(f"pw{k}{i}", x) for i, x in enumerate(pw[k - 1])]
            _mul(b, r, s, v)
            pw[k] = v
        l26 = {k: _to26(b, pw[k], f"q{k}") for k in range(1, W + 1)}

        def sp(x):
            return prim("vsplat32", x.cast(U32))

        def five(v):
            return prim("vadd64", v, prim("vshl64_2", v))

        R4 = [b.let(f"R4{i}", sp(l26[W][i])) for i in range(5)]
        if W == 4:
            Rm = [b.let(f"Rm{i}", prim("vperm128_20", prim("unpacklo64", sp(l26[4][i]), sp(l26[2][i])),
                                       prim("unpacklo64", sp(l26[3][i]), sp(l26[1][i])))) for i in range(5)]
        else:
            Rm = [b.let(f"Rm{i}", prim("unpacklo64", sp(l26[2][i]), sp(l26[1][i]))) for i in range(5)]
        S4 = [None] + [b.let(f"S4{i}", five(R4[i])) for i in range(1, 5)]
        Sm = [None] + [b.let(f"Sm{i}", five(Rm[i])) for i in range(1, 5)]
        vc = "vconst32x8" if W == 4 else "vconst32x4"
        m26 = b.let("m26", prim(vc, *([Const(M26, U32), Const(0, U32)] * W)))
        lane0 = b.let("lane0", prim(vc, Const(0xFFFFFFFF, U32), *[Const(0, U32)] * (2 * W - 1)))
        hb = b.let("hb24", prim("vand", prim("vsplat32", hibit << 24), m26))
        h26 = _to26(b, h, "g")
        # D: the last step's products, not yet carried. The carry runs at the head of the next
        # step, in the block of its multiplies: there LLVM sees each limb come out of an AND and
        # keeps every vmuludq one pmuludq. Carried at the end of a step instead, the limbs
        # reached the next one through the loop's phi, where its instruction selection cannot
        # bound them (the IR had dropped the masks as redundant): 20 of the 25 products became
        # full 64-bit multiplies (two pmuludq, two shifts, an add each).
        D = [b.var(f"D{i}", prim("vand", sp(h26[i]), lane0)) for i in range(5)]

        def step(R, S):
            a = b.let("va", prim("load_u", p))
            c = b.let("vb", prim("load_u", p + 8 * W))
            t0 = b.let("vt0", prim("unpacklo64", a, c))
            t1 = b.let("vt1", prim("unpackhi64", a, c))
            m = [prim("vand", t0, m26), prim("vand", prim("vshr64_26", t0), m26),
                 prim("vand", prim("vor", prim("vshr64_52", t0), prim("vshl64_12", t1)), m26),
                 prim("vand", prim("vshr64_14", t1), m26), prim("vor", prim("vshr64_40", t1), hb)]
            H = _vcarry(b, D, m26)
            hm = [b.let(f"hm{i}", prim("vadd64", H[i], m[i])) for i in range(5)]
            for i, v in enumerate(_vmul(b, hm, R, S)):
                b.set(D[i], v)
            b.set(p, p + 16 * W)
            b.set(left, left - 16 * W)

        with b.while_(left >= 32 * W):
            step(R4, S4)
        step(Rm, Sm)
        H = [b.let(f"H{i}", v) for i, v in enumerate(_vcarry(b, D, m26))]
        # the lanes' sum, carried in radix 2^26, back in radix 2^44
        def lanes(v):
            t = prim("lane64_0", v).wadd(prim("lane64_1", v))
            return t.wadd(prim("lane64_2", v)).wadd(prim("lane64_3", v)) if W == 4 else t
        lv = [b.var(f"L{i}", lanes(H[i])) for i in range(5)]
        c = b.var("lc", lv[0] >> 26)
        b.set(lv[0], lv[0] & M26)
        for i in range(1, 5):
            b.set(lv[i], lv[i].wadd(c))
            b.set(c, lv[i] >> 26)
            b.set(lv[i], lv[i] & M26)
        b.set(lv[0], lv[0].wadd(c.wmul(5)))
        b.set(c, lv[0] >> 26)
        b.set(lv[0], lv[0] & M26)
        b.set(lv[1], lv[1].wadd(c))
        # back in radix 2^44 through a carry chain of adds: lv[1] can be exactly 2^26 here, and
        # an OR of the shifted limbs then dropped its top bit where it met lv[2]'s low bit
        # (2^52 lost: a wrong tag for a message built for it, audit A2)
        w0 = b.let("w0", lv[0] + (lv[1] << 26))                      # < 2^53
        w1 = b.let("w1", (w0 >> 44) + (lv[2] << 8) + (lv[3] << 34))  # < 2^61
        b.set(h[0], w0 & M44)
        b.set(h[1], w1 & M44)
        b.set(h[2], (w1 >> 44) + (lv[4] << 16))                      # < 2^42 + 2^17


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


def _tag(b, h, s0, s1, out=None):
    """(h mod 2^130 - 5) + s mod 2^128, h fully carried and reduced by masks: stored at out[0..16)
    when out is given; returned as two little-endian u64."""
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
    o1 = b.let("o1", w1.wadd(s1).wadd(_carry(o0, w0, s0)))
    if out is not None:
        b.store64(out, o0)
        b.store64(out + 8, o1)
    return o0, o1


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


BLOCKS, ONESHOT = "nvol_poly1305_blocks_core", "nvol_poly1305_core"


def _blocks_params(b):
    return b.param("st", MPTR), b.param("msg", PTR), b.param("len", USIZE), b.param("hibit", U32)


def _oneshot_params(b):
    return b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE), b.param("key", PTR)


def _ways(isa):
    return "four" if isa == "avx2" else "two"


def blocks_core(isa=None) -> Function:
    b = Builder(f"{BLOCKS}_{isa or 'scalar'}", USIZE, isa=isa, ct=True, secret=("st", "msg"),
                noinline=True, doc="Poly1305 blocks" + (f", {_ways(isa)} at a time ({isa})" if isa else ""))
    st, msg, length, hibit = _blocks_params(b)
    r, s, h = _load_state(b, st)
    p, left = b.var("p", msg), b.var("left", length)
    if isa:
        _absorb_vec(b, isa, r, s, h, p, left, hibit)
    _absorb(b, r, s, h, p, left, b.let("hb", hibit.cast(U64)))
    _store_h(b, st, h)
    b.ret(Const(0, USIZE))
    return b.build()


def oneshot_core(isa=None) -> Function:
    b = Builder(f"{ONESHOT}_{isa or 'scalar'}", USIZE, isa=isa, ct=True, secret=("msg", "key"),
                noinline=True, doc="Poly1305 one-shot" + (f", {_ways(isa)} blocks at a time ({isa})" if isa else ""))
    out, msg, length, key = _oneshot_params(b)
    r = _key_r(b, key)
    s = _s(b, r)
    h = [b.var(f"h{i}", Const(0, U64)) for i in range(3)]
    p, left = b.var("p", msg), b.var("left", length)
    if isa:
        _absorb_vec(b, isa, r, s, h, p, left, Const(1, U32))
    _absorb(b, r, s, h, p, left, Const(1, U64))
    _last(b, r, s, h, p, left)
    _tag(b, h, b.let("sk0", prim("load64", key + 16)), b.let("sk1", prim("load64", key + 24)), out)
    b.ret(Const(0, USIZE))
    return b.build()


def _dispatch(name, params, arch, secret) -> Function:
    """name: the AVX2 core on a CPU that has it, else the scalar one (aarch64: NEON, the
    baseline)."""
    b = Builder(name, USIZE, ct=True, secret=secret, doc=f"{name} of this CPU")
    ps = list(params(b))
    if arch != "x86_64":
        b.ret(Call(f"{name}_neon", ps, USIZE))
        return b.build()
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name}_avx2"), (None, f"{name}_scalar")]
    return f


def blocks() -> Function:
    b = Builder("nvol_poly1305_blocks", USIZE, public=True, ct=True, secret=("st", "msg"),
                doc="the Poly1305 state st after the whole 16-byte blocks of msg[0..len) (len a "
                    "multiple of 16), 2^128 added to each when hibit is 1. Returns 0.")
    b.ret(Call(BLOCKS, list(_blocks_params(b)), USIZE))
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
    b.ret(Call(ONESHOT, list(_oneshot_params(b)), USIZE))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    vec = ("avx2",) if arch == "x86_64" else ("neon",)
    for core in (blocks_core, oneshot_core):
        # aarch64 dispatches to NEON alone: its scalar core would be unused
        mod.functions += ([core()] if arch == "x86_64" else []) + [core(i) for i in vec]
    mod.functions += [_dispatch(BLOCKS, _blocks_params, arch, ("st", "msg")),
                      _dispatch(ONESHOT, _oneshot_params, arch, ("msg", "key")),
                      init(), blocks(), finish(), one_shot()]
