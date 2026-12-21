"""BLAKE2b and BLAKE2s (PENDING C9b; RFC 7693, with the salt and personalization of the BLAKE2
paper's parameter block, as libsodium's crypto_generichash_blake2b_salt_personal): incremental,
keyed, any digest length.

  nvol_blake2b_init(st[256], outlen, key, keylen)        outlen 1-64, keylen 0-64
  nvol_blake2b_init_salt_personal(st, outlen, key, keylen, salt16, personal16)
  nvol_blake2b_update(st, in, len)
  nvol_blake2b_final(st, out)                            out[0..outlen); consumes the state
  nvol_blake2s_init / _init_salt_personal / _update / _final: the same with outlen and keylen
  1-32 / 0-32 and 8-byte salt and personalization.

The inits return 0, or 1 (nothing written) for a length out of range; update and final return 0.
The state (256 bytes): h (8 words) at 0, the byte counter t (u64) at 64, the block buffer at
80 (128 or 64 bytes), its byte count (u32) and the digest length (u32) after it. A block is
compressed when more input follows it (the last one carries the final flag), straight from the
input when the buffer is empty; the buffer stays zero past its bytes. The compression is the
scalar RFC 7693 function (12 rounds of 64-bit words, 10 of 32-bit), the schedule folded into the
unrolled rounds; the vector row forms (libsodium's AVX2 BLAKE2b, BLAKE2's SSE4.1 BLAKE2s) are
an open item of C9b, after the measurement.

Constant time: the compressions are checked (`ct=True`: the state and the block are secret); the
rest branches only on lengths.
The oracle is nvol/oracle_crypto.py (blake2b, blake2s).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, lor, prim

SIGMA = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15),
    (14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3),
    (11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4),
    (7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8),
    (9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13),
    (2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9),
    (12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11),
    (13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10),
    (6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5),
    (10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0),
)
G_COLS = ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
          (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14))
STATE = 256
H, T, BUF = 0, 64, 80


class _W:
    def __init__(self, big):
        self.big = big
        self.name = "blake2b" if big else "blake2s"
        self.ty = U64 if big else U32
        self.wb = 8 if big else 4                     # bytes a word
        self.bb = 16 * self.wb                        # bytes a block
        self.rounds = 12 if big else 10
        self.rot = (32, 24, 16, 63) if big else (16, 12, 8, 7)
        self.iv = ((0x6A09E667F3BCC908, 0xBB67AE8584CAA73B, 0x3C6EF372FE94F82B, 0xA54FF53A5F1D36F1,
                    0x510E527FADE682D1, 0x9B05688C2B3E6C1F, 0x1F83D9ABFB41BD6B, 0x5BE0CD19137E2179) if big else
                   (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19))
        self.buflen = BUF + self.bb
        self.outlen = self.buflen + 4
        self.half = self.bb // 2                      # the largest digest and key
        self.extra = 2 * self.wb                      # salt and personalization bytes

    def load(self, p, i=0):
        at = p + self.wb * i if i else p
        return prim("load64", at) if self.big else prim("load32u", at)

    def store(self, b, p, v, i=0):
        at = p + self.wb * i if i else p
        (b.store64 if self.big else b.store32)(at, v)

    def rotr(self, x, n):
        return prim(f"rotr{64 if self.big else 32}_{n}", x)


def compress(w) -> Function:
    """h = F(h, block, t, last): t is read from the state (already counted), last is 0 or 1."""
    b = Builder(f"nvol_{w.name}_compress_scalar", U32, ct=True, secret=("st", "block"), noinline=True,
                doc=f"{w.name.upper()}'s compression F (RFC 7693 3.2) of one block into the state")
    st, block, last = b.param("st", MPTR), b.param("block", PTR), b.param("last", U32)
    h = [b.let(f"h{i}", w.load(st + H, i)) for i in range(8)]
    m = [b.let(f"m{i}", w.load(block, i)) for i in range(16)]
    t = b.let("t", prim("load64", st + T))
    lo, hi = (t, Const(0, U64)) if w.big else (t.cast(U32), (t >> 32).cast(U32))
    fin = b.let("fin", Const(0, w.ty).wsub(last.cast(w.ty)))       # all ones for the last block
    init = h + [Const(x, w.ty) for x in w.iv[:4]] + [Const(w.iv[4], w.ty) ^ lo, Const(w.iv[5], w.ty) ^ hi,
                                                    Const(w.iv[6], w.ty) ^ fin, Const(w.iv[7], w.ty)]
    v = [b.var(f"v{i}", x) for i, x in enumerate(init)]
    r1, r2, r3, r4 = w.rot
    for rnd in range(w.rounds):
        s = SIGMA[rnd % 10]
        for g, (a, bb, c, d) in enumerate(G_COLS):
            x, y = m[s[2 * g]], m[s[2 * g + 1]]
            b.set(v[a], v[a].wadd(v[bb]).wadd(x))
            b.set(v[d], w.rotr(v[d] ^ v[a], r1))
            b.set(v[c], v[c].wadd(v[d]))
            b.set(v[bb], w.rotr(v[bb] ^ v[c], r2))
            b.set(v[a], v[a].wadd(v[bb]).wadd(y))
            b.set(v[d], w.rotr(v[d] ^ v[a], r3))
            b.set(v[c], v[c].wadd(v[d]))
            b.set(v[bb], w.rotr(v[bb] ^ v[c], r4))
    for i in range(8):
        w.store(b, st + H, h[i] ^ v[i] ^ v[i + 8], i)
    b.ret(Const(0, U32))
    return b.build()


def compress_vec(w, isa) -> Function:
    """F with one row of the 4x4 state a vector: BLAKE2s on 128-bit ISAs (4 u32), BLAKE2b on
    AVX2 (4 u64). Each G step works on the four columns (then the four diagonals) at once; the
    diagonals are the rows turned by 1, 2 and 3 words (pshufd, vpermq) and turned back. The
    message words of a step are gathered from scalars (vmake64x2 of two packed words, vmake64x4)
    as BLAKE2's own SSE2 code does. BLAKE2b's AVX2 form is written but not built: measured
    (2026-12-21, GCC, 1 MiB) at 3.67 cycles a byte against the scalar words' 3.69 and
    libsodium's 3.03: the 48 vmake64x4 a block cost what the rows save; libsodium builds the
    schedule from four loaded vectors with blends and vpermq."""
    b = Builder(f"nvol_{w.name}_compress_{isa}", U32, isa=isa, ct=True, secret=("st", "block"),
                noinline=True, doc=f"{w.name.upper()}'s compression F, one row a vector ({isa})")
    st, block, last = b.param("st", MPTR), b.param("block", PTR), b.param("last", U32)
    m = [b.let(f"m{i}", w.load(block, i)) for i in range(16)]
    t = b.let("t", prim("load64", st + T))
    fin = b.let("fin", Const(0, w.ty).wsub(last.cast(w.ty)))
    if w.big:
        def gather(ix):
            return prim("vmake64x4", *[m[i] for i in ix])
        iv = lambda k: prim("vconst32x8", *[Const(x >> s & 0xFFFFFFFF, U32) for x in w.iv[4 * k:4 * k + 4]
                                            for s in (0, 32)])
        row4 = prim("vxor", iv(1), prim("vmake64x4", t, Const(0, U64), fin, Const(0, U64)))
        add, turn = (lambda a, c: prim("vadd64", a, c)), (lambda v, k: prim(f"vperm64_{k}", v))
        rot = lambda v, n: prim(f"vrotr64_{n}", v)
        off = 32
    else:
        def gather(ix):
            pk = [m[ix[2 * k]].cast(U64) | (m[ix[2 * k + 1]].cast(U64) << 32) for k in range(2)]
            return prim("vmake64x2", *pk)
        iv = lambda k: prim("vconst32x4", *[Const(x, U32) for x in w.iv[4 * k:4 * k + 4]])
        row4 = prim("vxor", iv(1), prim("vmake64x2", t, fin.cast(U64)))
        add, turn = (lambda a, c: prim("vadd32", a, c)), (lambda v, k: prim(f"vshuf32_{k}", v))
        rot = lambda v, n: prim(f"vrotl32_{32 - n}", v)
        off = 16
    h0 = b.let("h0", prim("load_u", st + H))
    h1 = b.let("h1", prim("load_u", st + H + off))
    r = [b.var("ra", h0), b.var("rb", h1), b.var("rc", iv(0)), b.var("rd", row4)]
    r1, r2, r3, r4 = w.rot

    def g(x, y):
        a, bb, c, d = r
        b.set(a, add(add(a, bb), x))
        b.set(d, rot(prim("vxor", d, a), r1))
        b.set(c, add(c, d))
        b.set(bb, rot(prim("vxor", bb, c), r2))
        b.set(a, add(add(a, bb), y))
        b.set(d, rot(prim("vxor", d, a), r3))
        b.set(c, add(c, d))
        b.set(bb, rot(prim("vxor", bb, c), r4))

    for rnd in range(w.rounds):
        s = SIGMA[rnd % 10]
        g(b.let("gx", gather(s[0:8:2])), b.let("gy", gather(s[1:8:2])))
        b.set(r[1], turn(r[1], "39"))
        b.set(r[2], turn(r[2], "4e"))
        b.set(r[3], turn(r[3], "93"))
        g(b.let("dx", gather(s[8:16:2])), b.let("dy", gather(s[9:16:2])))
        b.set(r[1], turn(r[1], "93"))
        b.set(r[2], turn(r[2], "4e"))
        b.set(r[3], turn(r[3], "39"))
    b.store_vec(st + H, prim("vxor", h0, prim("vxor", r[0], r[2])))
    b.store_vec(st + H + off, prim("vxor", h1, prim("vxor", r[1], r[3])))
    b.ret(Const(0, U32))
    return b.build()


def dispatcher(w, arch) -> Function:
    """nvol_<name>_compress: BLAKE2s on SSSE3 (its pshufb rotations) or SSE2 (the x86-64
    baseline), NEON; BLAKE2b on AVX2, else the scalar words."""
    b = Builder(f"nvol_{w.name}_compress", U32, ct=True, secret=("st", "block"),
                doc=f"{w.name.upper()}'s compression F of this CPU")
    ps = [b.param("st", MPTR), b.param("block", PTR), b.param("last", U32)]
    if arch != "x86_64" or w.big:
        b.ret(Call(f"nvol_{w.name}_compress_{'scalar' if w.big else 'neon'}", ps, U32))
        return b.build()
    f = b.build()
    f.ifunc = [(prim("cpu_ssse3"), "nvol_blake2s_compress_ssse3"), (None, "nvol_blake2s_compress_sse2")]
    return f


def _zero_buf(b, w, st):
    for k in range(w.bb // 8):
        b.store64(st + BUF + 8 * k, Const(0, U64))


def init(w, salted) -> Function:
    name = f"nvol_{w.name}_init" + ("_salt_personal" if salted else "")
    b = Builder(name, U32, public=True,
                doc=f"st[0..{STATE}) = a {w.name.upper()} state for an outlen-byte digest (1-{w.half}) "
                    f"under key[0..keylen) (0-{w.half} bytes)"
                    + (f", with the {w.extra}-byte salt and personalization" if salted else "")
                    + ". Returns 0; 1, with nothing written, for a length out of range.")
    st, outlen, key, keylen = b.param("st", MPTR), b.param("outlen", USIZE), b.param("key", PTR), b.param("keylen", USIZE)
    if salted:
        salt, personal = b.param("salt", PTR), b.param("personal", PTR)
    with b.if_(lor(lor(outlen.eq(0), outlen > w.half), keylen > w.half)):
        b.ret(Const(1, U32))
    p0 = (Const(0x01010000, w.ty) ^ (keylen.cast(w.ty) << 8)) ^ outlen.cast(w.ty)
    for i in range(8):
        x = Const(w.iv[i], w.ty)
        if i == 0:
            x = x ^ p0
        if salted and i in (4, 5):
            x = x ^ w.load(salt, i - 4)
        if salted and i in (6, 7):
            x = x ^ w.load(personal, i - 6)
        w.store(b, st + H, x, i)
    b.store64(st + T, Const(0, U64))
    _zero_buf(b, w, st)
    b.store32(st + w.outlen, outlen.cast(U32))
    # the key, zero-padded, is the first block
    i = b.var("i", Const(0, USIZE))
    with b.while_(i < keylen):
        b.store8(st + BUF + i, (key + i).load8())
        b.set(i, i + 1)
    b.store32(st + w.buflen, keylen.ne(0).cast(U32).wmul(w.bb))   # a key is a whole block
    b.ret(Const(0, U32))
    return b.build()


def update(w) -> Function:
    b = Builder(f"nvol_{w.name}_update", U32, public=True,
                doc=f"Hashes inp[0..len) into the {w.name.upper()} state st. Returns 0.")
    st, inp, length = b.param("st", MPTR), b.param("inp", PTR), b.param("len", USIZE)
    p, left = b.var("p", inp), b.var("left", length)
    acc = b.var("acc", Const(0, U32))
    with b.while_(left > 0):
        buflen = b.let("buflen", prim("load32u", st + w.buflen))
        with b.if_(buflen.eq(w.bb)):                     # a whole buffered block, and more input
            b.store64(st + T, prim("load64", st + T).wadd(w.bb))
            b.set(acc, acc | Call(f"nvol_{w.name}_compress", [st, st + BUF, Const(0, U32)], U32))
            _zero_buf(b, w, st)
            b.store32(st + w.buflen, Const(0, U32))
        with b.else_():
            with b.if_(lor(buflen.ne(0), left <= w.bb)):   # bytes into the buffer
                take = b.var("take", (w.bb - buflen).cast(USIZE))
                with b.if_(left < take):
                    b.set(take, left)
                i = b.var("i", Const(0, USIZE))
                dst = b.let("dst", st + BUF + buflen.cast(USIZE))
                with b.while_(i < take):
                    b.store8(dst + i, (p + i).load8())
                    b.set(i, i + 1)
                b.store32(st + w.buflen, buflen + take.cast(U32))
                b.set(p, p + take)
                b.set(left, left - take)
            with b.else_():                               # a block straight from the input
                b.store64(st + T, prim("load64", st + T).wadd(w.bb))
                b.set(acc, acc | Call(f"nvol_{w.name}_compress", [st, p, Const(0, U32)], U32))
                b.set(p, p + w.bb)
                b.set(left, left - w.bb)
    b.ret(acc)
    return b.build()


def final(w) -> Function:
    b = Builder(f"nvol_{w.name}_final", U32, public=True,
                doc=f"out[0..outlen) = the {w.name.upper()} digest of everything hashed into st (outlen "
                    "as given to init). The state is consumed. Returns 0.")
    st, out = b.param("st", MPTR), b.param("out", MPTR)
    buflen = b.let("buflen", prim("load32u", st + w.buflen))
    b.store64(st + T, prim("load64", st + T).wadd(buflen.cast(U64)))
    r = b.var("r", Const(0, U32))
    b.set(r, Call(f"nvol_{w.name}_compress", [st, st + BUF, Const(1, U32)], U32))
    n = b.let("n", prim("load32u", st + w.outlen).cast(USIZE))
    i = b.var("i", Const(0, USIZE))
    with b.while_(i < n):
        b.store8(out + i, (st + H + i).load8())
        b.set(i, i + 1)
    b.ret(r)
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for w in (_W(True), _W(False)):
        if w.big:                         # the scalar words (AVX2's rows measured no faster: compress_vec)
            mod.functions += [compress(w)]
        else:                             # rows on SSE2 (the baseline), SSSE3, NEON: no scalar F
            mod.functions += [compress_vec(w, i) for i in (("sse2", "ssse3") if arch == "x86_64" else ("neon",))]
        mod.functions += [dispatcher(w, arch), init(w, False), init(w, True), update(w), final(w)]
