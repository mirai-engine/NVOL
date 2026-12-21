"""ChaCha (PENDING C3): ChaCha20, ChaCha12 and ChaCha8 in RFC 8439's layout and in the original
one, HChaCha20, XChaCha20 and libsodium's deterministic stream. Every function is constant
time (docs/CRYPTO_API.md): the key and the message are secret; the lengths, nonces, counters,
the number of rounds and the layout are public.

The cores, one per ISA, all `(out, msg, len, key, nonce, counter, mode)` (seven arguments: every
one in a register on AAPCS64): out[0..len) = msg[0..len) XOR the key stream. `mode` is the
number of rounds (8, 12 or 20) plus one layout flag, which sets state words 12-15 and the key:
- IETF (RFC 8439): word 12 the low 32 bits of `counter`, wrapping alone; words 13-15 the
  12-byte nonce.
- ORIGINAL (Bernstein's paper, libsodium's crypto_stream_chacha20, rand_chacha): words 12-13
  the 64-bit counter, carried; words 14-15 the 8-byte nonce.
- XCHACHA (libsodium's crypto_stream_xchacha20): the key is HChaCha20(key, nonce[0..16)),
  then ORIGINAL with nonce[16..24).
- DRG (libsodium's randombytes_buf_deterministic): IETF with the nonce "LibsodiumDRG".
The scalar loop runs one block at a time and a last partial block byte by byte. The SSE2,
SSSE3 and NEON cores run 4 blocks a step, AVX2 8, as libsodium's dolbeau code and BLAKE3 do:
each vector holds one state word of every block (word i of block j in u32 lane j), the rounds
run on 16 such vectors, then a 4x4 u32 transpose (unpack 32 and 64, and on AVX2 vperm2i128
across the two 128-bit lanes) puts each block back in order for the XOR with the message.
Their tail, and any step whose block counter would wrap, run the scalar loop inline.
x86 dispatches once on the CPU (AVX2, SSSE3, else SSE2: SSE2 rotates by 16 and 8 with shifts,
SSSE3 with pshufb); aarch64 runs NEON.

The public functions take the key, nonce and counter as libsodium does and return 0. Keys are
32 bytes (the original paper's 16-byte keys are not offered: no reference here has them). The
oracle is nvol/oracle_crypto.py (chacha, chacha_ietf, hchacha20, xchacha20_original,
random_deterministic).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, U64, U8, USIZE, VOID, Builder, Call, Const, Function, Module, land, prim
from ..isa import ISA, ISAS

SIGMA = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)   # "expand 32-byte k"
DRG = tuple(int.from_bytes(b"LibsodiumDRG"[4 * j:4 * j + 4], "little") for j in range(3))
QR = ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
      (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14))
# mode = rounds | layout
IETF, ORIGINAL, XCHACHA, DRG_MODE = 0x100, 0x200, 0x400, 0x800
SECRET = ("msg", "key", "out")      # out: the key stream XOR msg is written through it (a decrypt's plaintext)
CORE = "nvol_chacha_core"


class _Scalar:
    add = staticmethod(lambda a, b: a.wadd(b))
    xor = staticmethod(lambda a, b: a ^ b)
    rot = staticmethod(lambda a, n: prim(f"rotl32_{n}", a))


class _Vector:
    add = staticmethod(lambda a, b: prim("vadd32", a, b))
    xor = staticmethod(lambda a, b: prim("vxor", a, b))
    rot = staticmethod(lambda a, n: prim(f"vrotl32_{n}", a))


def _rounds(b, x, rounds, ops):
    """`rounds` rounds on the 16 variables x (a column round, then a diagonal round, each a
    quarter round on four words: RFC 8439 2.1)."""
    r = b.var("r", Const(0, U32))
    with b.while_(r < rounds):
        for a, bb, c, d in QR:
            for (p, q, s, n) in ((a, bb, d, 16), (c, d, bb, 12), (a, bb, d, 8), (c, d, bb, 7)):
                b.set(x[p], ops.add(x[p], x[q]))
                b.set(x[s], ops.xor(x[s], x[p]))
                b.set(x[s], ops.rot(x[s], n))
        b.set(r, r + 2)


def _load32(b, ptr, i, name):
    return b.let(name, prim("load32u", ptr + 4 * i if i else ptr))


def _hchacha(b, k, n):
    """HChaCha20 (draft-irtf-cfrg-xchacha-03 2.2): 20 rounds of the state (sigma, k, n0..n3), no
    final addition; the subkey is words 0-3 and 12-15."""
    x = [b.var(f"h{i}", v) for i, v in enumerate([Const(s, U32) for s in SIGMA] + k + n)]
    _rounds(b, x, Const(20, U32), _Scalar)
    return x[0:4] + x[12:16]


def _setup(b, key, nonce, counter, mode):
    """The key words and state words 12-15 of `mode`'s layout, as variables; and the flags."""
    k = [b.var(f"k{i}", prim("load32u", key + 4 * i if i else key)) for i in range(8)]
    c12 = b.var("c12", (counter & 0xFFFFFFFF).cast(U32))
    c13, n14, n15 = (b.var(n, Const(0, U32)) for n in ("c13", "n14", "n15"))
    carry = b.let("carry", (mode & (ORIGINAL | XCHACHA)).ne(0))
    rounds = b.let("rounds", mode & 0xFF)
    with b.if_((mode & IETF).ne(0)):
        for v, i in ((c13, 0), (n14, 1), (n15, 2)):
            b.set(v, prim("load32u", nonce + 4 * i if i else nonce))
    with b.if_((mode & DRG_MODE).ne(0)):
        for v, w in zip((c13, n14, n15), DRG):
            b.set(v, Const(w, U32))
    with b.if_((mode & ORIGINAL).ne(0)):
        b.set(c13, (counter >> 32).cast(U32))
        b.set(n14, prim("load32u", nonce))
        b.set(n15, prim("load32u", nonce + 4))
    with b.if_((mode & XCHACHA).ne(0)):
        sub = _hchacha(b, list(k), [_load32(b, nonce, i, f"hn{i}") for i in range(4)])
        for v, w in zip(k, sub):
            b.set(v, w)
        b.set(c13, (counter >> 32).cast(U32))
        b.set(n14, prim("load32u", nonce + 16))
        b.set(n15, prim("load32u", nonce + 20))
    return k, c12, c13, n14, n15, carry, rounds


def _next_counter(b, c12, c13, carry, step):
    b.set(c12, c12.wadd(step))
    with b.if_(land(c12 < step, carry)):           # wrapped: carry into word 13
        b.set(c13, c13.wadd(1))


def _scalar_loop(b, o, p, left, k, c12, c13, n14, n15, carry, rounds):
    """One block at a time, then the last partial block byte by byte."""
    init = [Const(s, U32) for s in SIGMA] + k + [c12, c13, n14, n15]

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
        _next_counter(b, c12, c13, carry, 1)
    with b.if_(left > 0):
        z = block()
        for i in range(16):
            for j in range(4):
                at = 4 * i + j
                with b.if_(left > at):
                    ks = ((z[i] >> 8 * j if j else z[i]) & 0xFF).cast(U8)
                    b.store8(o + at if at else o, (p + at if at else p).load8() ^ ks)


def row_block(b, start, rounds):
    """The rounds on a state held as four row vectors (a block's row in each 128-bit lane), the
    diagonal round by turning rows 1-3 (pshufd), and the final addition: the four rows of the
    key stream."""
    a, bb, c, d = (b.var(f"y{i}", v) for i, v in enumerate(start))
    r = b.var("rr", Const(0, U32))
    with b.while_(r < rounds):
        for turn in (("39", "4e", "93"), ("93", "4e", "39")):
            for n1, n2 in ((16, 12), (8, 7)):
                b.set(a, prim("vadd32", a, bb))
                b.set(d, prim(f"vrotl32_{n1}", prim("vxor", d, a)))
                b.set(c, prim("vadd32", c, d))
                b.set(bb, prim(f"vrotl32_{n2}", prim("vxor", bb, c)))
            # to the diagonals, then back
            b.set(bb, prim(f"vshuf32_{turn[0]}", bb))
            b.set(c, prim(f"vshuf32_{turn[1]}", c))
            b.set(d, prim(f"vshuf32_{turn[2]}", d))
        b.set(r, r + 2)
    return [b.let(f"w{i}", prim("vadd32", x, s)) for i, (x, s) in enumerate(zip((a, bb, c, d), start))]


def row(ws):
    """Four u32 words as one row: in each 128-bit lane."""
    s = [prim("vsplat32", w) for w in ws]
    return prim("unpacklo64", prim("unpacklo32", s[0], s[1]), prim("unpacklo32", s[2], s[3]))


def _row_loop(b, o, p, left, k, c12, c13, n14, n15, carry, rounds, B):
    """Whole blocks with the state's four rows in four vectors (a block's row in each 128-bit
    lane: one block on 128-bit ISAs, two on AVX2), the diagonal round by turning rows 1-3
    (pshufd), as libsodium's SSSE3 code does for its last blocks: what a vector core runs below
    its B-block step instead of the scalar loop. Not across a 2^32 wrap of word 12 on AVX2 (the
    high lane's block would need the carry): the scalar loop takes those."""
    two = B == 8

    q0 = b.let("q0", prim("vconst32x4", *[Const(s, U32) for s in SIGMA]))
    q1 = b.let("q1", row(k[0:4]))
    q2 = b.let("q2", row(k[4:8]))
    inc = b.let("qinc", prim("vconst32x8", *[Const(int(i == 4), U32) for i in range(8)])) if two else None
    # one block per row on 128-bit ISAs: _next_counter carries any wrap, so no guard there
    with b.while_(land(left >= 64, c12 <= Const(0xFFFFFFFE, U32)) if two else left >= 64):
        q3 = row([c12, c13, n14, n15])
        q3 = b.let("q3", prim("vadd32", q3, inc) if two else q3)
        start = [q0, q1, q2, q3]
        z = row_block(b, start, rounds)

        def put(at, v):
            b.store_vec(o + at if at else o, prim("vxor", prim("load_u", p + at if at else p), v))

        if two:                     # the low lanes are block 0, the high lanes block 1
            put(0, prim("vperm128_20", z[0], z[1]))
            put(32, prim("vperm128_20", z[2], z[3]))
            with b.if_(left >= 128):
                put(64, prim("vperm128_31", z[0], z[1]))
                put(96, prim("vperm128_31", z[2], z[3]))
                b.set(o, o + 64)
                b.set(p, p + 64)
                b.set(left, left - 64)
                _next_counter(b, c12, c13, carry, 1)
        else:
            for i in range(4):
                put(16 * i, z[i])
        b.set(o, o + 64)
        b.set(p, p + 64)
        b.set(left, left - 64)
        _next_counter(b, c12, c13, carry, 1)


def _params(b):
    return (b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE), b.param("key", PTR),
            b.param("nonce", PTR), b.param("counter", U64), b.param("mode", U32))


def core_scalar() -> Function:
    b = Builder(f"{CORE}_scalar", USIZE, ct=True, secret=SECRET,
                doc="ChaCha core, one block at a time")
    out, msg, length, key, nonce, counter, mode = _params(b)
    k, c12, c13, n14, n15, carry, rounds = _setup(b, key, nonce, counter, mode)
    _scalar_loop(b, b.var("o", out), b.var("p", msg), b.var("left", length),
                 k, c12, c13, n14, n15, carry, rounds)
    b.ret(Const(0, USIZE))
    return b.build()


def core_vector(isa: ISA) -> Function:
    V = isa.bytes
    B = V // 4                      # blocks per step: one per u32 lane
    b = Builder(f"{CORE}_{isa.name}", USIZE, isa=isa.name, ct=True, secret=SECRET, noinline=True,
                doc=f"ChaCha core, {B} blocks at a time")
    out, msg, length, key, nonce, counter, mode = _params(b)
    k, c12, c13, n14, n15, carry, rounds = _setup(b, key, nonce, counter, mode)
    o, p, left = b.var("o", out), b.var("p", msg), b.var("left", length)
    fixed = {i: b.let(f"s{i}", prim("vsplat32", v))
             for i, v in enumerate([Const(s, U32) for s in SIGMA] + k)}
    fixed[14] = b.let("s14", prim("vsplat32", n14))
    fixed[15] = b.let("s15", prim("vsplat32", n15))
    inc = b.let("inc", prim("vconst32x8", *range(8)) if B == 8 else prim("vconst32x4", *range(4)))
    step = 64 * B
    with b.while_(land(left >= step, c12 <= Const(0xFFFFFFFF - (B - 1), U32))):
        v12 = b.let("v12", prim("vadd32", prim("vsplat32", c12), inc))
        v13 = b.let("v13", prim("vsplat32", c13))
        start = [fixed[i] for i in range(12)] + [v12, v13, fixed[14], fixed[15]]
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

        # one group of words at a time, so that few vectors are live at once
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
        _next_counter(b, c12, c13, carry, B)
    _row_loop(b, o, p, left, k, c12, c13, n14, n15, carry, rounds, B)
    _scalar_loop(b, o, p, left, k, c12, c13, n14, n15, carry, rounds)
    b.ret(Const(0, USIZE))
    return b.build()


def dispatcher(mod: Module, arch: str) -> None:
    """nvol_chacha_core: once per process the best core of this CPU (x86), NEON (aarch64)."""
    b = Builder(CORE, USIZE, ct=True, secret=SECRET, doc="ChaCha core of this CPU")
    params = list(_params(b))
    if arch == "aarch64":
        b.ret(Call(f"{CORE}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{CORE}_avx2"), (prim("cpu_ssse3"), f"{CORE}_ssse3"),
               (None, f"{CORE}_sse2")]
    mod.functions.append(f)


def blocks(length):
    """The 64-byte blocks of `length` bytes, rounded up (no overflow near 2^64), as a u64."""
    return ((length >> 6) + (((length & 63) + 63) >> 6)).cast(U64)


def refuse_wrap(b, length, ctr, limit_bits):
    """Return 1, writing nothing, when the blocks from `ctr` would pass 2^limit_bits (the
    counter would wrap onto block 0's key stream): the oracle's ValueError (audit A5)."""
    n = b.let("nblk", blocks(length))
    if limit_bits == 32:
        bad = ctr + n > Const(1 << 32, U64)
    else:       # ctr + n > 2^64, without overflowing
        bad = land(n.ne(0), n - 1 > Const((1 << 64) - 1, U64) - ctr)
    with b.if_(bad):
        b.ret(Const(1, USIZE))


def _xor_fn(name, doc, nonce_doc, counter_ty, layout, rounds=None) -> Function:
    limit = "2^32" if layout == IETF else "2^64"
    b = Builder(name, USIZE, public=True, ct=True, secret=SECRET,
                doc=f"out[0..len) = msg[0..len) XOR {doc}: 32-byte key, {nonce_doc}"
                    + (f", {rounds} rounds" if rounds else ", rounds 8, 12 or 20")
                    + f". Returns 0; 1, with nothing written, when counter plus the blocks of len "
                    f"passes {limit}" + ("" if rounds else " or rounds is not 8, 12 or 20") + ".")
    out, msg, length = b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE)
    key, nonce, counter = b.param("key", PTR), b.param("nonce", PTR), b.param("counter", counter_ty)
    if rounds:
        mode = Const(rounds | layout, U32)
    else:
        r = b.param("rounds", U32)
        # (audit A6: 0 rounds made the key stream 2 * state, the key in clear; 256 and up set
        # the layout flags)
        with b.if_(land(land(r.ne(8), r.ne(12)), r.ne(20))):
            b.ret(Const(1, USIZE))
        mode = r | layout
    ctr = counter if counter_ty is U64 else counter.cast(U64)
    refuse_wrap(b, length, ctr, 32 if layout == IETF else 64)
    b.ret(Call(CORE, [out, msg, length, key, nonce, ctr, mode], USIZE))
    return b.build()


IETF_DOC = ("the ChaCha key stream in RFC 8439's layout", "12-byte nonce, 32-bit block counter "
            "(RFC 8439 caps a message at 2^32 blocks)")
ORIG_DOC = ("the ChaCha key stream in the original layout (libsodium's crypto_stream_chacha20, "
            "rand_chacha)", "8-byte nonce, 64-bit block counter")


def hchacha20() -> Function:
    b = Builder("nvol_hchacha20", VOID, public=True, ct=True, secret=("key",),
                doc="out[0..32) = HChaCha20(key[0..32), in16[0..16)): XChaCha20's subkey")
    out, key, inp = b.param("out", MPTR), b.param("key", PTR), b.param("in16", PTR)
    k = [_load32(b, key, i, f"k{i}") for i in range(8)]
    sub = _hchacha(b, k, [_load32(b, inp, i, f"n{i}") for i in range(4)])
    for i, w in enumerate(sub):
        b.store32(out + 4 * i if i else out, w)
    b.ret()
    return b.build()


def random_deterministic() -> Function:
    b = Builder("nvol_random_deterministic", USIZE, public=True, ct=True, secret=("seed",),
                doc="out[0..len) = the ChaCha20 (RFC 8439) key stream of the 32-byte seed with the "
                    "nonce \"LibsodiumDRG\" from block 0: libsodium's randombytes_buf_deterministic "
                    "(len at most 2^38). Returns 0; 1, with nothing written, when len is over "
                    "2^38.")
    out, length, seed = b.param("out", MPTR), b.param("len", USIZE), b.param("seed", PTR)
    with b.if_(length > Const(1 << 38, USIZE)):        # the oracle's limit (audit A5)
        b.ret(Const(1, USIZE))
    i = b.var("i", 0)
    with b.while_(i < length):
        b.store8(out + i, Const(0, U8))
        b.set(i, i + 1)
    # (the nonce argument is unused in DRG mode: out, a public pointer, stands in)
    b.ret(Call(CORE, [out, out, length, seed, out, Const(0, U64), Const(20 | DRG_MODE, U32)], USIZE))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    # core_scalar is not built: every vector core runs the scalar loop for its tail, and x86's
    # baseline is the SSE2 core, so nothing would call it (kept, unreachable, as the plain form)
    for name in (("sse2", "ssse3", "avx2") if arch == "x86_64" else ("neon",)):
        mod.functions.append(core_vector(ISAS[name]))
    dispatcher(mod, arch)
    mod.functions += [
        _xor_fn("nvol_chacha_ietf_xor", *IETF_DOC, U32, IETF),
        _xor_fn("nvol_chacha_xor", *ORIG_DOC, U64, ORIGINAL),
        _xor_fn("nvol_chacha20_ietf_xor", *IETF_DOC, U32, IETF, 20),
        _xor_fn("nvol_chacha20_xor", *ORIG_DOC, U64, ORIGINAL, 20),
        _xor_fn("nvol_xchacha20_xor", "XChaCha20 (libsodium's crypto_stream_xchacha20: the HChaCha20 "
                "subkey of nonce[0..16), then ChaCha20 with nonce[16..24))",
                "24-byte nonce, 64-bit block counter", U64, XCHACHA, 20),
        hchacha20(),
        random_deterministic(),
    ]
