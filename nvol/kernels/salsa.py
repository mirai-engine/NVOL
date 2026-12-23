"""Salsa20 (PENDING C3b): Salsa20, Salsa20/12 and Salsa20/8 (Bernstein's "Salsa20
specification", sections 8-10; libsodium's crypto_stream_salsa20, _salsa2012, _salsa208),
HSalsa20 and XSalsa20 ("Cryptography in NaCl", section 7; libsodium's crypto_core_hsalsa20 and
crypto_stream_xsalsa20). Every function is constant time (docs/CRYPTO_API.md): the key and the
message are secret; the lengths, nonces, counters and the number of rounds are public.

The state (section 9, 32-byte keys): sigma in words 0, 5, 10, 15, the key in words 1-4 and
11-14, the 8-byte nonce in words 6-7, the 64-bit block counter in words 8-9 (carried). A double
round is a column round, then a row round (sections 4-6). XSalsa20 takes HSalsa20's subkey of
nonce[0..16) and runs Salsa20 with nonce[16..24).

The cores, one per ISA, all `(out, msg, len, key, nonce, counter, mode)` as ChaCha's
(nvol/kernels/chacha.py): out[0..len) = msg[0..len) XOR the key stream; `mode` is the number of
rounds plus one layout flag (SALSA, XSALSA). The scalar loop runs one block at a time and a last
partial block byte by byte. The SSE2 and NEON cores run 4 blocks a step, AVX2 8: each vector
holds one state word of every block (word i of block j in u32 lane j), as libsodium's xmm6 and
AVX2 Salsa20 code does, then a 4x4 u32 transpose puts each block back in order. Below that step
they run one block (two on AVX2) with the state's four diagonals in four vectors (_row_loop, as
Bernstein's SSE2 code and libsodium's for its last blocks), the last partial block too. The scalar
loop takes only the blocks where the counter's low word wraps on AVX2. x86 dispatches on AVX2, else SSE2 (the rotations by 7, 9, 13 and 18 are
not byte moves, so SSSE3's pshufb adds nothing); aarch64 runs NEON.

The public functions take the key, nonce and counter as libsodium's _xor_ic functions do and
return 0; 1, with nothing written, when the counter plus the blocks of len would pass 2^64. Keys
are 32 bytes (the specification's 16-byte keys are not offered: libsodium has none). The oracle
is nvol/oracle_crypto.py (salsa20, hsalsa20, xsalsa20).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, U64, U8, USIZE, VOID, Builder, Call, Const, Function, Module, land, prim
from ..isa import ISA, ISAS
from .chacha import SIGMA, SECRET, _Scalar, _Vector, _load32, _next_counter, refuse_wrap, row

# the column round, then the row round: (y0, y1, y2, y3) of each quarter round (sections 4-5)
COLUMNS = ((0, 4, 8, 12), (5, 9, 13, 1), (10, 14, 2, 6), (15, 3, 7, 11))
ROWS = ((0, 1, 2, 3), (5, 6, 7, 4), (10, 11, 8, 9), (15, 12, 13, 14))
# mode = rounds | layout
SALSA, XSALSA = 0x200, 0x400
CORE = "nvol_salsa_core"


def _rounds(b, x, rounds, ops):
    """`rounds` rounds on the 16 variables x: double rounds, each a column round and a row
    round, each four quarter rounds (y1 ^= (y0 + y3) <<< 7, y2 ^= (y1 + y0) <<< 9,
    y3 ^= (y2 + y1) <<< 13, y0 ^= (y3 + y2) <<< 18)."""
    r = b.var("r", Const(0, U32))
    with b.while_(r < rounds):
        for y0, y1, y2, y3 in COLUMNS + ROWS:
            for t, s, u, n in ((y1, y0, y3, 7), (y2, y1, y0, 9), (y3, y2, y1, 13), (y0, y3, y2, 18)):
                b.set(x[t], ops.xor(x[t], ops.rot(ops.add(x[s], x[u]), n)))
        b.set(r, r + 2)


def _input(k, n6, n7, c8, c9):
    """Section 9's 16 words: sigma, the key's halves, the nonce, the counter."""
    s = [Const(v, U32) for v in SIGMA]
    return [s[0]] + k[0:4] + [s[1], n6, n7, c8, c9, s[2]] + k[4:8] + [s[3]]


def _hsalsa(b, k, n):
    """HSalsa20 (NaCl section 7): 20 rounds of the input (key, n0..n3 in words 6-9), no final
    addition; the subkey is words 0, 5, 10, 15, 6, 7, 8, 9."""
    x = [b.var(f"h{i}", v) for i, v in enumerate(_input(k, *n))]
    _rounds(b, x, Const(20, U32), _Scalar)
    return [x[i] for i in (0, 5, 10, 15, 6, 7, 8, 9)]


def _setup(b, key, nonce, counter, mode):
    """The key words and words 6-9 of `mode`'s layout, as variables; and the rounds."""
    k = [b.var(f"k{i}", prim("load32u", key + 4 * i if i else key)) for i in range(8)]
    c8 = b.var("c8", (counter & 0xFFFFFFFF).cast(U32))
    c9 = b.var("c9", (counter >> 32).cast(U32))
    n6, n7 = b.var("n6", Const(0, U32)), b.var("n7", Const(0, U32))
    rounds = b.let("rounds", mode & 0xFF)
    with b.if_((mode & SALSA).ne(0)):
        b.set(n6, prim("load32u", nonce))
        b.set(n7, prim("load32u", nonce + 4))
    with b.if_((mode & XSALSA).ne(0)):
        sub = _hsalsa(b, list(k), [_load32(b, nonce, i, f"hn{i}") for i in range(4)])
        for v, w in zip(k, sub):
            b.set(v, w)
        b.set(n6, prim("load32u", nonce + 16))
        b.set(n7, prim("load32u", nonce + 20))
    return k, n6, n7, c8, c9, rounds


def _scalar_loop(b, o, p, left, k, n6, n7, c8, c9, rounds):
    """One block at a time, then the last partial block byte by byte."""
    init = _input(k, n6, n7, c8, c9)

    def block():
        x = [b.var(f"x{i}", v) for i, v in enumerate(init)]
        _rounds(b, x, rounds, _Scalar)
        return [b.let(f"z{i}", x[i].wadd(init[i])) for i in range(16)]

    with b.while_(left >= 64):
        z = block()
        for i in range(16):
            at = 4 * i
            b.store32(o + at if at else o, prim("load32u", p + at if at else p) ^ z[i])
        b.set(o, o + 64)
        b.set(p, p + 64)
        b.set(left, left - 64)
        _next_counter(b, c8, c9, Const(1, U32).ne(0), 1)
    with b.if_(left > 0):
        z = block()
        for i in range(16):
            for j in range(4):
                at = 4 * i + j
                with b.if_(left > at):
                    ks = ((z[i] >> 8 * j if j else z[i]) & 0xFF).cast(U8)
                    b.store8(o + at if at else o, (p + at if at else p).load8() ^ ks)


# the state's diagonals, the words of each row vector: a quarter round's y0, y1, y2, y3 in the
# columns; turning the last three (pshufd) gives the rows' (y1 and y3 trade places)
DIAGONALS = ((0, 5, 10, 15), (4, 9, 14, 3), (8, 13, 2, 7), (12, 1, 6, 11))


def _row_block(b, start, rounds, odd):
    """The rounds on a state held as its four diagonals (a block's in each 128-bit lane), and the
    final addition: the key stream's words 0-3, 4-7, 8-11, 12-15. odd: the mask of u32 lanes 0
    and 2 of each 128-bit lane."""
    y = [b.var(f"y{i}", v) for i, v in enumerate(start)]
    a, bb, c, d = y
    r = b.var("rr", Const(0, U32))
    with b.while_(r < rounds):
        for _ in range(2):                          # the columns, then the rows
            for t, s, u, n in ((bb, a, d, 7), (c, bb, a, 9), (d, c, bb, 13), (a, d, c, 18)):
                b.set(t, prim("vxor", t, prim(f"vrotl32_{n}", prim("vadd32", s, u))))
            turned = b.let("yt", prim("vshuf32_39", d))
            b.set(d, prim("vshuf32_93", bb))
            b.set(c, prim("vshuf32_4e", c))
            b.set(bb, turned)
        b.set(r, r + 2)
    a, bb, c, d = (b.let(f"w{i}", prim("vadd32", x, s)) for i, (x, s) in enumerate(zip(y, start)))

    def pick(name, x, z):                           # lanes 0 and 2 of x, 1 and 3 of z
        return b.let(name, prim("vxor", prim("vand", prim("vxor", x, z), odd), z))

    def halves(x, z):                               # the low half of x, the high half of z
        return prim("unpacklo64", x, prim("vshuf32_4e", z))

    ad, cb, ba, dc = pick("wad", a, d), pick("wcb", c, bb), pick("wba", bb, a), pick("wdc", d, c)
    return [b.let("wr", v) for v in (halves(ad, cb), halves(ba, dc), halves(cb, ad), halves(dc, ba))]


def _row_loop(b, isa, o, p, left, k, n6, n7, c8, c9, rounds):
    """The rest of the message a block (two on AVX2) at a time, the last partial block byte by
    byte. On AVX2 not across a 2^32 wrap of word 8 (the high lane would need the carry): the
    scalar loop takes that block and what follows it."""
    two = isa.bytes == 32
    vc = "vconst32x8" if two else "vconst32x4"
    odd = b.let("odd", prim(vc, *[Const(0xFFFFFFFF if i % 2 == 0 else 0, U32) for i in range(isa.bytes // 4)]))
    inc = b.let("qinc", prim(vc, *[Const(int(i == 4), U32) for i in range(8)])) if two else None
    w = _input(k, n6, n7, c8, c9)
    q0 = b.let("q0", prim(vc, *[w[i] for i in DIAGONALS[0]] * (2 if two else 1)))
    q3 = b.let("q3", row([w[i] for i in DIAGONALS[3]]))

    def stream():
        q1, q2 = (b.let(n, row([w[i] for i in DIAGONALS[j]])) for j, n in ((1, "q1"), (2, "q2")))
        if two:
            q2 = b.let("q2", prim("vadd32", q2, inc))
        return _row_block(b, [q0, q1, q2, q3], rounds, odd)

    def put(at, v):
        b.store_vec(o + at if at else o, prim("vxor", prim("load_u", p + at if at else p), v))

    def advance():
        b.set(o, o + 64)
        b.set(p, p + 64)
        b.set(left, left - 64)
        _next_counter(b, c8, c9, Const(1, U32).ne(0), 1)

    nowrap = c8 <= Const(0xFFFFFFFE, U32)
    with b.while_(land(left >= 64, nowrap) if two else left >= 64):
        z = stream()
        if two:                     # the low lanes are block 0, the high lanes block 1
            put(0, prim("vperm128_20", z[0], z[1]))
            put(32, prim("vperm128_20", z[2], z[3]))
            with b.if_(left >= 128):
                put(64, prim("vperm128_31", z[0], z[1]))
                put(96, prim("vperm128_31", z[2], z[3]))
                advance()
        else:
            for i in range(4):
                put(16 * i, z[i])
        advance()
    with b.if_(land(land(left > 0, left < 64), nowrap) if two else left > 0):
        z = stream()
        for i in range(8):
            ks = b.let("ks", prim(f"lane64_{i % 2}", z[i // 2]))
            for j in range(8):
                at = 8 * i + j
                with b.if_(left > at):
                    kb = ((ks >> 8 * j if j else ks) & 0xFF).cast(U8)
                    b.store8(o + at if at else o, (p + at if at else p).load8() ^ kb)
        b.set(left, Const(0, USIZE))
    if two:
        _scalar_loop(b, o, p, left, k, n6, n7, c8, c9, rounds)


def _params(b):
    return (b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE), b.param("key", PTR),
            b.param("nonce", PTR), b.param("counter", U64), b.param("mode", U32))


def core_vector(isa: ISA) -> Function:
    V = isa.bytes
    B = V // 4                      # blocks per step: one per u32 lane
    b = Builder(f"{CORE}_{isa.name}", USIZE, isa=isa.name, ct=True, secret=SECRET, noinline=True,
                doc=f"Salsa20 core, {B} blocks at a time")
    out, msg, length, key, nonce, counter, mode = _params(b)
    k, n6, n7, c8, c9, rounds = _setup(b, key, nonce, counter, mode)
    o, p, left = b.var("o", out), b.var("p", msg), b.var("left", length)
    words = _input(k, n6, n7, c8, c9)
    fixed = {i: b.let(f"s{i}", prim("vsplat32", w)) for i, w in enumerate(words) if i not in (8, 9)}
    inc = b.let("inc", prim("vconst32x8", *range(8)) if B == 8 else prim("vconst32x4", *range(4)))
    step = 64 * B
    # a step whose low counter word would wrap in a lane goes to the row loop, a block at a time
    with b.while_(land(left >= step, c8 <= Const(0xFFFFFFFF - (B - 1), U32))):
        v8 = b.let("v8", prim("vadd32", prim("vsplat32", c8), inc))
        v9 = b.let("v9", prim("vsplat32", c9))
        start = [fixed[i] for i in range(8)] + [v8, v9] + [fixed[i] for i in range(10, 16)]
        x = [b.var(f"x{i}", v) for i, v in enumerate(start)]
        _rounds(b, x, rounds, _Vector)

        def rows(g):
            """Words 4g..4g+3 of blocks 0-3 (and, on AVX2, of blocks 4-7 in the high lane)."""
            a, bb, c, d = (b.let(f"z{i}", prim("vadd32", x[i], start[i])) for i in range(4 * g, 4 * g + 4))
            t0 = b.let("t", prim("unpacklo32", a, bb))
            t1 = b.let("t", prim("unpacklo32", c, d))
            t2 = b.let("t", prim("unpackhi32", a, bb))
            t3 = b.let("t", prim("unpackhi32", c, d))
            return [b.let("r", prim("unpacklo64", t0, t1)), b.let("r", prim("unpackhi64", t0, t1)),
                    b.let("r", prim("unpacklo64", t2, t3)), b.let("r", prim("unpackhi64", t2, t3))]

        def put(at, v):
            b.store_vec(o + at if at else o, prim("vxor", prim("load_u", p + at if at else p), v))

        if B == 4:
            for g in range(4):
                r = rows(g)
                for j in range(4):
                    put(64 * j + 16 * g, r[j])
        else:                       # 32 bytes of block j, then of block j + 4
            for g in (0, 2):
                r0, r1 = rows(g), rows(g + 1)
                for j in range(4):
                    put(64 * j + 16 * g, prim("vperm128_20", r0[j], r1[j]))
                    put(64 * (j + 4) + 16 * g, prim("vperm128_31", r0[j], r1[j]))
        b.set(o, o + step)
        b.set(p, p + step)
        b.set(left, left - step)
        _next_counter(b, c8, c9, Const(1, U32).ne(0), B)
    _row_loop(b, isa, o, p, left, k, n6, n7, c8, c9, rounds)
    b.ret(Const(0, USIZE))
    return b.build()


def dispatcher(mod: Module, arch: str) -> None:
    """nvol_salsa_core: once per process AVX2 or SSE2 (x86), NEON (aarch64)."""
    b = Builder(CORE, USIZE, ct=True, secret=SECRET, doc="Salsa20 core of this CPU")
    params = list(_params(b))
    if arch == "aarch64":
        b.ret(Call(f"{CORE}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{CORE}_avx2"), (None, f"{CORE}_sse2")]
    mod.functions.append(f)


def _xor_fn(name, doc, nonce_doc, layout, rounds=None) -> Function:
    b = Builder(name, USIZE, public=True, ct=True, secret=SECRET,
                doc=f"out[0..len) = msg[0..len) XOR {doc}: 32-byte key, {nonce_doc}, 64-bit block "
                    "counter" + (f", {rounds} rounds" if rounds else ", rounds 8, 12 or 20")
                    + ". Returns 0; 1, with nothing written, when counter plus the blocks of len "
                    "passes 2^64" + ("" if rounds else " or rounds is not 8, 12 or 20") + ".")
    out, msg, length = b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE)
    key, nonce, counter = b.param("key", PTR), b.param("nonce", PTR), b.param("counter", U64)
    if rounds:
        mode = Const(rounds | layout, U32)
    else:
        r = b.param("rounds", U32)
        with b.if_(land(land(r.ne(8), r.ne(12)), r.ne(20))):
            b.ret(Const(1, USIZE))
        mode = r | layout
    refuse_wrap(b, length, counter, 64)
    b.ret(Call(CORE, [out, msg, length, key, nonce, counter, mode], USIZE))
    return b.build()


SALSA_DOC = "the Salsa20 key stream (libsodium's crypto_stream_salsa20 family)"


def hsalsa20() -> Function:
    b = Builder("nvol_hsalsa20", VOID, public=True, ct=True, secret=("key",),
                doc="out[0..32) = HSalsa20(key[0..32), in16[0..16)): XSalsa20's subkey "
                    "(libsodium's crypto_core_hsalsa20 with the default constant)")
    out, key, inp = b.param("out", MPTR), b.param("key", PTR), b.param("in16", PTR)
    k = [_load32(b, key, i, f"k{i}") for i in range(8)]
    sub = _hsalsa(b, k, [_load32(b, inp, i, f"n{i}") for i in range(4)])
    for i, w in enumerate(sub):
        b.store32(out + 4 * i if i else out, w)
    b.ret()
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
        mod.functions.append(core_vector(ISAS[name]))
    dispatcher(mod, arch)
    mod.functions += [
        _xor_fn("nvol_salsa_xor", SALSA_DOC, "8-byte nonce", SALSA),
        _xor_fn("nvol_salsa20_xor", SALSA_DOC, "8-byte nonce", SALSA, 20),
        _xor_fn("nvol_salsa2012_xor", SALSA_DOC, "8-byte nonce", SALSA, 12),
        _xor_fn("nvol_salsa208_xor", SALSA_DOC, "8-byte nonce", SALSA, 8),
        _xor_fn("nvol_xsalsa20_xor", "XSalsa20 (libsodium's crypto_stream_xsalsa20: the HSalsa20 "
                "subkey of nonce[0..16), then Salsa20 with nonce[16..24))", "24-byte nonce", XSALSA, 20),
        hsalsa20(),
    ]
