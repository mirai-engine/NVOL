"""AES-GCM (PENDING C6): GHASH on PCLMULQDQ and AES-GCM with a 96-bit IV and a 16-byte tag (SP
800-38D), on AES-NI. Every function is constant time (docs/CRYPTO_API.md): the key, the state and
the plaintext are secret; the lengths, the IV, the associated data and the ciphertext are public.

  nvol_aes128gcm_init(st[512], key[16])         the state of AES-128-GCM: the round keys and
  nvol_aes256gcm_init(st[512], key[32])         H^1..H^8; 0
  nvol_aes{128,256}gcm_encrypt(c, tag, m, mlen, ad, adlen, iv12, st)
                                                c = m encrypted, tag = its 16-byte tag;
                                                0, 1 for a length past SP 800-38D's limits
  nvol_aes{128,256}gcm_decrypt(m, c, clen, tag, ad, adlen, iv12, st)
                                                0 and m decrypted when the tag matches; 1 and
                                                m all zeros when it does not
  nvol_aes{128,256}gcm_verify(tag, c, clen, ad, adlen, iv12, st)
                                                1 when the tag matches, else 0

The state: rk[0, 240) the round keys (nvol_aes_expand_aes), then H^1..H^8 at [240, 368) and
their Karatsuba halves (lo ^ hi of each power, in the low 8 bytes) at [368, 496), the powers in
the byte-reflected form below; 512 bytes, 16 unused.

GHASH runs in the byte-reflected representation of Gueron and Kounavis (Intel's "Carry-Less
Multiplication Instruction and its Usage for Computing the GCM Mode", rev. 2.02, algorithm 5):
each block's 16 bytes reversed (pshufb), a 128x128 carry-less product in three pclmulqdq
(Karatsuba), the 256-bit product shifted left one bit, then reduced modulo x^128 + x^7 + x^2 +
x + 1 with shifts. Eight blocks are multiplied by H^8..H^1 and summed before one shift and one
reduction (the aggregated reduction of ipsec-mb and libsodium). Encryption and decryption are
one pass each (nvol_gcm_seal_aes128/256, nvol_gcm_open_aes128/256): CTR and GHASH stitched over
8-block steps, the AES rounds unrolled and each carrying one block's GHASH products (the
previous step's ciphertext when encrypting, the current step's when decrypting), as ipsec-mb's
by8 code; the counter is the counter block byte-reversed, so SP 800-38D's inc32 is a vadd32 on
its lane 0; the tail's blocks and J0 go through one AES pass (4 or 8 blocks), and its GHASH and
the lengths block through one aggregated reduction. Decryption writes the plaintext while it
computes the tag, then masks it with barrier64(0 - ok), as the ChaCha AEADs do
(nvol/kernels/aead.py): zeros on a bad tag. nvol_aes{128,256}gcm_verify computes the tag alone
(nvol_gcm_check_aes).
The oracle is nvol/oracle_crypto.py (ghash, aes_gcm_seal, aes_gcm_open).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, lor, prim
from . import aes_ct
from .aes import _cipher, isa_of

STATE = 512
HT, HK = 240, 368             # the powers of H and their Karatsuba halves
AGG = 8                       # blocks a GHASH step
MAX_TEXT = (1 << 36) - 32     # SP 800-38D: at most 2^39 - 256 bits of text
MAX_AD = 1 << 61              # and at most 2^64 - 1 bits of associated data


def _bswap_mask(b):
    """The pshufb mask reversing 16 bytes."""
    return b.let("bs", prim("vmake64x2", Const(0x08090A0B0C0D0E0F, U64), Const(0x0001020304050607, U64)))


def _reduce(b, lo, hi, mid):
    """The Karatsuba products (lo, hi, mid) of a reflected product: combine, shift the 256-bit
    value left one bit, reduce it modulo the GCM polynomial (Gueron-Kounavis, figure 5)."""
    x = lambda p, *a: prim(p, *a)
    mid = b.let("gm", x("vxor", x("vxor", mid, lo), hi))
    lo = b.let("gl", x("vxor", lo, x("vbsl_8", mid)))
    hi = b.let("gh", x("vxor", hi, x("vbsr_8", mid)))
    # [hi:lo] <<= 1
    c7 = b.let("c7", x("vshr32_31", lo))
    c8 = b.let("c8", x("vshr32_31", hi))
    lo = b.let("sl", x("vor", x("vshl32_1", lo), x("vbsl_4", c7)))
    hi = b.let("sh", x("vor", x("vor", x("vshl32_1", hi), x("vbsl_4", c8)), x("vbsr_12", c7)))
    # reduce: the first phase from lo's low bits, the second phase shifting right
    t = b.let("r7", x("vxor", x("vxor", x("vshl32_31", lo), x("vshl32_30", lo)), x("vshl32_25", lo)))
    lo = b.let("rl", x("vxor", lo, x("vbsl_12", t)))
    t2 = b.let("r2", x("vxor", x("vxor", x("vxor", x("vshr32_1", lo), x("vshr32_2", lo)), x("vshr32_7", lo)),
                       x("vbsr_4", t)))
    return x("vxor", hi, x("vxor", lo, t2))


def _products(y, h, hk):
    """(lo, hi, mid) of the reflected y times the power h, hk its Karatsuba half."""
    return (prim("clmul_00", y, h), prim("clmul_11", y, h),
            prim("clmul_00", prim("vxor", y, prim("vshuf32_4e", y)), hk))


def _mul(b, y, h, hk):
    lo, hi, mid = _products(y, h, hk)
    return _reduce(b, b.let("pl", lo), b.let("ph", hi), b.let("pm", mid))


def _ghash(b, acc, st, bs, data, length):
    """acc (a reflected variable) = GHASH of data[0..length), zero-padded to 16 bytes."""
    p, left = b.var("gp", data), b.var("gn", length)
    with b.while_(left >= 16 * AGG):
        sums = None
        for j in range(AGG):
            y = prim("vshuffle", prim("load_u", p + 16 * j if j else p), bs)
            if j == 0:
                y = prim("vxor", y, acc)
            y = b.let(f"y{j}", y)
            k = AGG - j                                           # y_j times H^(8 - j)
            h = prim("load_u", st + (HT + 16 * (k - 1)))
            hk = prim("load_u", st + (HK + 16 * (k - 1)))
            ps = _products(y, h, hk)
            if sums is None:
                sums = [b.var(n, v) for n, v in zip(("al", "ah", "am"), ps)]
            else:
                for s, v in zip(sums, ps):
                    b.set(s, prim("vxor", s, v))
        b.set(acc, _reduce(b, *sums))
        b.set(p, p + 16 * AGG)
        b.set(left, left - 16 * AGG)
    h1 = b.let("h1", prim("load_u", st + HT))
    k1 = b.let("k1", prim("load_u", st + HK))
    with b.while_(left >= 16):
        y = b.let("y1", prim("vxor", prim("vshuffle", prim("load_u", p), bs), acc))
        b.set(acc, _mul(b, y, h1, k1))
        b.set(p, p + 16)
        b.set(left, left - 16)
    with b.if_(left > 0):
        w = [b.var("w0", Const(0, U64)), b.var("w1", Const(0, U64))]
        for at in range(15):
            with b.if_(left > at):
                byte = (p + at if at else p).load8().cast(U64)
                b.set(w[at // 8], w[at // 8] | (byte << 8 * (at % 8) if at % 8 else byte))
        y = b.let("yp", prim("vxor", prim("vshuffle", prim("vmake64x2", w[0], w[1]), bs), acc))
        b.set(acc, _mul(b, y, h1, k1))


def _init_core(arch) -> Function:
    b = Builder("nvol_gcm_init_aes", USIZE, isa=isa_of(arch), ct=True, secret=("st", "key"), noinline=True,
                doc="AES-GCM state: the round keys, then H^1..H^8 and their Karatsuba halves")
    st, key, nk = b.param("st", MPTR), b.param("key", PTR), b.param("nk", U32)
    res = b.var("res", Const(0, USIZE))
    b.set(res, Call("nvol_aes_expand_aes", [st, key, nk], USIZE))
    rounds = b.let("rounds", nk + 6)
    z = b.var("hz", prim("vzero"))
    _cipher(b, [z], st, rounds)                                   # H = AES_K(0^128)
    bs = _bswap_mask(b)
    h = b.let("hp1", prim("vshuffle", z, bs))
    k = b.let("hq1", prim("vxor", h, prim("vshuf32_4e", h)))
    pw = b.var("pw", h)
    for i in range(1, AGG + 1):
        if i > 1:
            b.set(pw, _mul(b, pw, h, k))
        b.store_vec(st + (HT + 16 * (i - 1)), pw)
        b.store_vec(st + (HK + 16 * (i - 1)), prim("vxor", pw, prim("vshuf32_4e", pw)))
    b.ret(res)
    return b.build()


def _mac_core(arch, check) -> Function:
    """The tag of (ad, c) under st and iv: stored at tag (nvol_gcm_tag_aes, returns 0), or
    compared with tag (nvol_gcm_check_aes: 1 when equal, else 0)."""
    name = "nvol_gcm_check_aes" if check else "nvol_gcm_tag_aes"
    b = Builder(name, U64, isa=isa_of(arch), ct=True, secret=("st",), noinline=True,
                doc="AES-GCM's tag (GHASH of ad, c and the lengths, xor AES(J0)) "
                    + ("compared with tag: 1 when equal" if check else "stored at tag"))
    tag, st, iv = b.param("tag", PTR if check else MPTR), b.param("st", PTR), b.param("iv", PTR)
    ad, adlen = b.param("ad", PTR), b.param("adlen", USIZE)
    c, clen = b.param("c", PTR), b.param("clen", USIZE)
    rounds = b.param("rounds", U32)
    bs = _bswap_mask(b)
    acc = b.var("acc", prim("vzero"))
    _ghash(b, acc, st, bs, ad, adlen)
    _ghash(b, acc, st, bs, c, clen)
    # the lengths block, be64(bits of ad) || be64(bits of c), reflected
    y = b.let("yl", prim("vxor", acc, prim("vmake64x2", clen.cast(U64) << 3, adlen.cast(U64) << 3)))
    b.set(acc, _mul(b, y, b.let("hl", prim("load_u", st + HT)), b.let("kl", prim("load_u", st + HK))))
    j0 = b.var("j0", prim("vmake64x2", prim("load64", iv),
                          prim("load32u", iv + 8).cast(U64) | Const(1 << 56, U64)))   # IV || 1
    _cipher(b, [j0], st, rounds)
    t = b.let("t", prim("vxor", prim("vshuffle", acc, bs), j0))
    if not check:
        b.store_vec(tag, t)
        b.ret(Const(0, U64))
        return b.build()
    d = b.let("d", (prim("lane64_0", t) ^ prim("load64", tag)) | (prim("lane64_1", t) ^ prim("load64", tag + 8)))
    b.ret(((d | Const(0, U64).wsub(d)) >> 63) ^ 1)                # 1 when d == 0
    return b.build()


def _ctrs(b, cr, bs, name):
    """AGG counter blocks from cr (the counter block byte-reversed: its last word, the one
    inc32 counts, is u32 lane 0): lane 0 + j, reversed back."""
    return [b.var(f"{name}{j}", prim("vshuffle", prim("vadd32", cr, prim("vconst32x4", Const(j, U32), Const(0, U32),
                                                                          Const(0, U32), Const(0, U32))) if j else cr, bs))
            for j in range(AGG)]


def _stitched(b, out, inp, groups, st, nr, cr, acc, bs, dec):
    """groups steps of AGG blocks: out = inp XOR the CTR stream from cr (_ctrs), and acc = GHASH of
    the ciphertext (inp when decrypting, out when encrypting) folded in. Each step's AES rounds
    (nr of them, unrolled) carry the GHASH products of AGG ciphertext blocks, one block a round:
    the current step's input when decrypting; when encrypting the previous step's output (a
    prologue step without GHASH, an epilogue GHASH without AES), as ipsec-mb's by8 stitching."""
    def keys(r):
        return prim("load_u", st + 16 * r if r else st)

    c8 = b.let("c8", prim("vconst32x4", Const(AGG, U32), Const(0, U32), Const(0, U32), Const(0, U32)))

    def step(src, ghash_src):
        xs = _ctrs(b, cr, bs, "x")
        b.set(cr, prim("vadd32", cr, c8))
        k0 = b.let("sk0", keys(0))
        for x in xs:
            b.set(x, prim("vxor", x, k0))
        sums = None
        for r in range(1, nr):
            k = b.let(f"sk{r}", keys(r))
            for x in xs:
                b.set(x, prim("aes_enc", x, k))
            j = r % AGG if r <= AGG else AGG    # block 0 (acc in it) in the last slot: the previous reduction has the rounds before it
            if ghash_src is not None and j < AGG:
                y = prim("vshuffle", prim("load_u", ghash_src + 16 * j if j else ghash_src), bs)
                if j == 0:
                    y = prim("vxor", y, acc)
                y = b.let(f"sy{j}", y)
                kk = AGG - j
                ps = _products(y, b.let(f"sh{j}", prim("load_u", st + (HT + 16 * (kk - 1)))),
                               b.let(f"sq{j}", prim("load_u", st + (HK + 16 * (kk - 1)))))
                if sums is None:
                    sums = [b.var(n, v) for n, v in zip(("sl", "sh", "sm"), ps)]
                else:
                    for t, v in zip(sums, ps):
                        b.set(t, prim("vxor", t, v))
        kl = b.let("skl", keys(nr))
        for x in xs:
            b.set(x, prim("aes_enclast", x, kl))
        if sums is not None:
            b.set(acc, _reduce(b, *sums))
        for j, x in enumerate(xs):
            at = 16 * j
            b.store_vec(o + at if at else o, prim("vxor", prim("load_u", src + at if at else src), x))

    o, p, g = b.var("so", out), b.var("sp", inp), b.var("sg", groups)
    if dec:
        with b.while_(g > 0):
            step(p, p)
            b.set(o, o + 16 * AGG)
            b.set(p, p + 16 * AGG)
            b.set(g, g - 1)
        return
    with b.if_(g > 0):
        step(p, None)                              # the prologue: AES alone
        b.set(o, o + 16 * AGG)
        b.set(p, p + 16 * AGG)
        b.set(g, g - 1)
        with b.while_(g > 0):
            prev = b.let("prev", o - 16 * AGG)
            step(p, prev)
            b.set(o, o + 16 * AGG)
            b.set(p, p + 16 * AGG)
            b.set(g, g - 1)
        _ghash(b, acc, st, bs, b.let("last", o - 16 * AGG), Const(16 * AGG, USIZE))   # the epilogue


def _seal_core(arch, bits, dec) -> Function:
    """One pass of AES-GCM: GHASH of ad; CTR and GHASH stitched over the whole 8-block steps; the
    rest through the CTR core and _ghash; the lengths; the tag stored (seal), or compared (open:
    returns 1 when equal, the output written either way: the caller masks it)."""
    nr = 6 + bits // 32
    name = f"nvol_gcm_{'open' if dec else 'seal'}_aes{bits}"
    b = Builder(name, U64, isa=isa_of(arch), ct=True, secret=("out", "inp", "st") if dec else ("out", "inp", "st"),
                noinline=True, doc=f"AES-{bits}-GCM, CTR and GHASH stitched: " +
                ("the plaintext written, 1 when the tag matches" if dec else "the ciphertext and the tag"))
    out, tag, inp, n = b.param("out", MPTR), b.param("tag", PTR if dec else MPTR), b.param("inp", PTR), b.param("len", USIZE)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    bs = _bswap_mask(b)
    acc = b.var("acc", prim("vzero"))
    _ghash(b, acc, st, bs, ad, adlen)
    j0w = b.let("j0w", prim("load32u", iv + 8).cast(U64))
    cr = b.var("cr", prim("vshuffle", prim("vmake64x2", prim("load64", iv), j0w | Const(2 << 56, U64)), bs))
    groups = b.let("groups", n >> 7)
    _stitched(b, out, inp, groups, st, nr, cr, acc, bs, dec)
    done = b.let("done", groups << 7)
    rest = b.let("rest", n - done)
    j0 = b.var("j0", prim("vmake64x2", prim("load64", iv), j0w | Const(1 << 56, U64)))   # IV || 1
    lens = b.let("lens", prim("vmake64x2", n.cast(U64) << 3, adlen.cast(U64) << 3))   # reflected
    with b.if_(rest > 0):
        _tail(b, out + done, inp + done, rest, st, nr, cr, j0, acc, bs, dec, lens)
    with b.else_():
        _cipher(b, [j0], st, Const(nr, U32))
        y = b.let("yl", prim("vxor", acc, lens))
        b.set(acc, _mul(b, y, b.let("hl", prim("load_u", st + HT)), b.let("kl", prim("load_u", st + HK))))
    t = b.let("t", prim("vxor", prim("vshuffle", acc, bs), j0))
    if not dec:
        b.store_vec(tag, t)
        b.ret(Const(0, U64))
        return b.build()
    d = b.let("d", (prim("lane64_0", t) ^ prim("load64", tag)) | (prim("lane64_1", t) ^ prim("load64", tag + 8)))
    b.ret(((d | Const(0, U64).wsub(d)) >> 63) ^ 1)                # 1 when d == 0
    return b.build()


def _tail(b, out, inp, rest, st, nr, cr, j0, acc, bs, dec, lens):
    """The last rest (1..127) bytes: their counter blocks and J0 through one AES pass (4 blocks
    when 4 do, else 8), out = inp XOR the key stream (the partial block byte by byte), and the
    ciphertext's q blocks (the partial one zero-padded) and the lengths block folded into acc
    with H^(q+1)..H^1 and one reduction (q < 8; at 8, H^8..H^1, then the lengths alone)."""
    xs = _ctrs(b, cr, bs, "tx")
    full = b.let("tfull", rest >> 4)                       # whole blocks
    part = b.let("tpart", rest & 15)
    with b.if_(rest <= 64):
        _cipher(b, xs[:4] + [j0], st, Const(nr, U32))
    with b.else_():
        _cipher(b, xs + [j0], st, Const(nr, U32))
    pb = b.let("tpb", full << 4)

    def output():
        ks = b.var("tks", prim("vzero"))                   # the partial block's key stream
        for j, x in enumerate(xs):
            at = 16 * j
            with b.if_(full > j):
                b.store_vec(out + at if at else out, prim("vxor", prim("load_u", inp + at if at else inp), x))
            with b.if_(full.eq(j)):
                b.set(ks, x)
        with b.if_(part > 0):
            k = [b.let("tk0", prim("lane64_0", ks)), b.let("tk1", prim("lane64_1", ks))]
            for at in range(15):
                with b.if_(part > at):
                    byte = ((k[at // 8] >> 8 * (at % 8) if at % 8 else k[at // 8]) & 0xFF).cast(U8)
                    b.store8(out + pb + at, (inp + pb + at).load8() ^ byte)

    def ghash():
        # the ciphertext's blocks, the partial one zero-padded
        csrc = inp if dec else out
        w = [b.var("tw0", Const(0, U64)), b.var("tw1", Const(0, U64))]
        with b.if_(part > 0):
            for at in range(15):
                with b.if_(part > at):
                    byte = (csrc + pb + at).load8().cast(U64)
                    b.set(w[at // 8], w[at // 8] | (byte << 8 * (at % 8) if at % 8 else byte))
        padded = b.let("tpad", prim("vmake64x2", w[0], w[1]))
        # no comparison (a setcc the asm's constant-time check has no rule for): rest is 1..127
        q = b.let("tq", (rest + 15) >> 4)                  # blocks to hash, 1..8
        fold = b.let("tfold", Const(1, USIZE) - (q >> 3))  # the lengths block too (H^9 is not kept)
        e = b.let("te", q + fold)                          # the first block's power
        sums = [b.var(n, prim("vzero")) for n in ("tl", "th", "tm")]
        for j in range(AGG):
            with b.if_(q > j):
                y = b.var(f"ty{j}", padded)
                with b.if_(full > j):
                    b.set(y, prim("load_u", csrc + 16 * j if j else csrc))
                yy = prim("vshuffle", y, bs)
                if j == 0:
                    yy = prim("vxor", yy, acc)
                yy = b.let(f"tyy{j}", yy)
                at = b.let(f"tat{j}", (e - (j + 1)) << 4)   # H^(e - j)
                ps = _products(yy, prim("load_u", st + HT + at), prim("load_u", st + HK + at))
                for t, v in zip(sums, ps):
                    b.set(t, prim("vxor", t, v))
        with b.if_(fold.ne(0)):
            for t, v in zip(sums, _products(lens, prim("load_u", st + HT), prim("load_u", st + HK))):
                b.set(t, prim("vxor", t, v))
        b.set(acc, _reduce(b, *sums))
        with b.if_(fold.eq(0)):
            y = b.let("tyl", prim("vxor", acc, lens))
            b.set(acc, _mul(b, y, b.let("thl", prim("load_u", st + HT)), b.let("tkl", prim("load_u", st + HK))))

    # decrypting in place, the ciphertext is read before the plaintext overwrites it
    if dec:
        ghash()
        output()
    else:
        output()
        ghash()


def _ctr(b, out, inp, length, st, rounds, iv):
    """out = inp XOR the CTR stream from IV || 2 (nvol_aes_ctr_xor_aes; returns 0)."""
    hi = prim("bswap64", prim("load64", iv))
    lo = prim("bswap64", prim("load32u", iv + 8).cast(U64) | Const(2 << 56, U64))
    r = b.var("cr", Const(0, USIZE))
    b.set(r, Call("nvol_aes_ctr_xor_aes", [out, inp, length, st, rounds, hi, lo], USIZE))
    return r


# ---- the constant-time fallback (no AES-NI, PCLMULQDQ; no ARMv8 AES, PMULL) ----
HCT = 496                     # the fallback's H (16 bytes, big-endian) in the state's unused tail


def _init_ct() -> Function:
    b = Builder("nvol_gcm_init_ct", USIZE, ct=True, secret=("st", "key"), noinline=True,
                doc="AES-GCM state, constant-time fallback: the round keys, then H at 496")
    st, key, nk = b.param("st", MPTR), b.param("key", PTR), b.param("nk", U32)
    res = b.var("res", Const(0, USIZE))
    b.set(res, Call("nvol_aes_expand_ct", [st, key, nk], USIZE))
    z = Const(0, U32)
    q = aes_ct.load4(b, [[z] * 4] * 4, "hq")
    aes_ct.encrypt4(b, q, st, nk + 6)                        # H = AES_K(0^128)
    w = aes_ct.store4(b, q, "hs")[0]
    for k in range(4):
        b.store32(st + HCT + 4 * k, w[k].cast(U32))
    b.ret(res)
    return b.build()


def _ghash_ct(b, y, hk, data, length):
    """y (y1, y0) folded with data[0..length), zero-padded, block by block (aes_ct.ghash_block)."""
    p, left = b.var("cgp", data), b.var("cgn", length)
    y1, y0 = y
    with b.while_(left >= 16):
        b.set(y1, y1 ^ prim("bswap64", prim("load64", p)))
        b.set(y0, y0 ^ prim("bswap64", prim("load64", p + 8)))
        aes_ct.ghash_block(b, y, hk, "cg")
        b.set(p, p + 16)
        b.set(left, left - 16)
    with b.if_(left > 0):
        w = [b.var("cw0", Const(0, U64)), b.var("cw1", Const(0, U64))]
        for at in range(15):
            with b.if_(left > at):
                byte = (p + at if at else p).load8().cast(U64)
                b.set(w[at // 8], w[at // 8] | (byte << 8 * (at % 8) if at % 8 else byte))
        b.set(y1, y1 ^ prim("bswap64", w[0]))
        b.set(y0, y0 ^ prim("bswap64", w[1]))
        aes_ct.ghash_block(b, y, hk, "cp")


def _ct_core(kind, bits) -> Function:
    """seal: out = inp encrypted, its tag stored; open: out = inp decrypted (the ciphertext hashed
    first: in place works), 1 when the tag matches; check: 1 when it matches, nothing written."""
    nr = 6 + bits // 32
    b = Builder(f"nvol_gcm_{kind}_ct{bits}", U64, ct=True, secret=("out", "inp", "st") if kind != "check" else ("st",),
                noinline=True, doc=f"AES-{bits}-GCM {kind}, constant-time fallback (bitsliced AES, ghash_ctmul64)")
    if kind == "check":
        tag, inp, n = b.param("tag", PTR), b.param("inp", PTR), b.param("len", USIZE)
        out = None
    else:
        out, tag = b.param("out", MPTR), b.param("tag", PTR if kind == "open" else MPTR)
        inp, n = b.param("inp", PTR), b.param("len", USIZE)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    h1 = b.let("ch1", prim("bswap64", prim("load64", st + HCT)))
    h0 = b.let("ch0", prim("bswap64", prim("load64", st + HCT + 8)))
    hk = aes_ct.ghash_key(b, h1, h0, "ck")
    y = (b.var("cy1", Const(0, U64)), b.var("cy0", Const(0, U64)))
    _ghash_ct(b, y, hk, ad, adlen)
    hi = b.let("chi", prim("bswap64", prim("load64", iv)))
    lo = b.let("clo", prim("bswap64", prim("load32u", iv + 8).cast(U64) | Const(2 << 56, U64)))
    cr = b.var("ccr", Const(0, USIZE))
    if kind == "seal":
        b.set(cr, Call("nvol_aes_ctr_xor_ct", [out, inp, n, st, Const(nr, U32), hi, lo], USIZE))
        _ghash_ct(b, y, hk, out, n)
    else:
        _ghash_ct(b, y, hk, inp, n)
        if kind == "open":
            b.set(cr, Call("nvol_aes_ctr_xor_ct", [out, inp, n, st, Const(nr, U32), hi, lo], USIZE))
    y1, y0 = y
    b.set(y1, y1 ^ (adlen.cast(U64) << 3))
    b.set(y0, y0 ^ (n.cast(U64) << 3))
    aes_ct.ghash_block(b, y, hk, "cl")
    j = [prim("load32u", iv), prim("load32u", iv + 4), prim("load32u", iv + 8), Const(1 << 24, U32)]  # IV || 1
    z = Const(0, U32)
    q = aes_ct.load4(b, [j, [z] * 4, [z] * 4, [z] * 4], "jq")
    aes_ct.encrypt4(b, q, st, Const(nr, U32))
    e = aes_ct.store4(b, q, "js")[0]
    t0 = b.let("ct0", prim("bswap64", y1) ^ (e[0] | (e[1] << 32)))
    t1 = b.let("ct1", prim("bswap64", y0) ^ (e[2] | (e[3] << 32)))
    if kind == "seal":
        b.store64(tag, t0)
        b.store64(tag + 8, t1)
        b.ret(cr.cast(U64))                                      # 0
        return b.build()
    d = b.let("cd", (t0 ^ prim("load64", tag)) | (t1 ^ prim("load64", tag + 8)))
    b.ret((((d | Const(0, U64).wsub(d)) >> 63) ^ 1) | cr.cast(U64))   # 1 when d == 0 (cr is 0)
    return b.build()


def _hw(b):
    return prim("cpu_aes").cast(U32).ne(0)



def _too_long(text, adlen):
    return lor(text > Const(MAX_TEXT, USIZE), adlen >= Const(MAX_AD, USIZE))


def init(bits, arch) -> Function:
    nk = bits // 32
    b = Builder(f"nvol_aes{bits}gcm_init", USIZE, public=True, ct=True, secret=("st", "key"),
                doc=f"st[0..{STATE}) = the AES-{bits}-GCM state of key[0..{4 * nk}): the round keys "
                    "and the powers of H (or, without the CPU's AES and carry-less multiply, the "
                    "constant-time fallback's H). Returns 0.")
    st, key = b.param("st", MPTR), b.param("key", PTR)
    res = b.var("res", Const(0, USIZE))
    with b.if_(_hw(b)):
        b.set(res, Call("nvol_gcm_init_aes", [st, key, Const(nk, U32)], USIZE))
    with b.else_():
        b.set(res, Call("nvol_gcm_init_ct", [st, key, Const(nk, U32)], USIZE))
    b.ret(res)
    return b.build()


def encrypt(bits, arch) -> Function:
    rounds = Const(6 + bits // 32, U32)
    b = Builder(f"nvol_aes{bits}gcm_encrypt", USIZE, public=True, ct=True, secret=("m", "st"),
                doc=f"AES-{bits}-GCM (SP 800-38D), 96-bit IV: c[0..mlen) = m encrypted, tag[0..16) its "
                    "tag over ad[0..adlen) and c, under the state of nvol_aes{bits}gcm_init. Returns 0; "
                    "1, with nothing written, past the standard's lengths (2^36 - 32 bytes of text, "
                    "2^61 of ad).")
    c, tag, m, mlen = b.param("c", MPTR), b.param("tag", MPTR), b.param("m", PTR), b.param("mlen", USIZE)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    with b.if_(_too_long(mlen, adlen)):
        b.ret(Const(1, USIZE))
    t = b.var("tr", Const(0, U64))
    with b.if_(_hw(b)):
        b.set(t, Call(f"nvol_gcm_seal_aes{bits}", [c, tag, m, mlen, ad, adlen, iv, st], U64))
    with b.else_():
        b.set(t, Call(f"nvol_gcm_seal_ct{bits}", [c, tag, m, mlen, ad, adlen, iv, st], U64))
    b.ret(t.cast(USIZE))                                       # 0
    return b.build()


def decrypt(bits, arch) -> Function:
    rounds = Const(6 + bits // 32, U32)
    b = Builder(f"nvol_aes{bits}gcm_decrypt", USIZE, public=True, ct=True, secret=("m", "st"),
                doc=f"AES-{bits}-GCM: checks tag[0..16) over ad and c[0..clen), then m[0..clen) = c "
                    "decrypted. Returns 0; 1 when the tag does not match (or past the lengths), m "
                    "all zeros.")
    m, c, clen, tag = b.param("m", MPTR), b.param("c", PTR), b.param("clen", USIZE), b.param("tag", PTR)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    with b.if_(_too_long(clen, adlen)):
        i = b.var("z", Const(0, USIZE))
        with b.while_(i < clen):
            b.store8(m + i, Const(0, U8))
            b.set(i, i + 1)
        b.ret(Const(1, USIZE))
    ok = b.var("ok", Const(0, U64))
    # one pass: the plaintext written while the tag is computed, then masked by the check
    with b.if_(_hw(b)):
        b.set(ok, Call(f"nvol_gcm_open_aes{bits}", [m, tag, c, clen, ad, adlen, iv, st], U64))
    with b.else_():
        b.set(ok, Call(f"nvol_gcm_open_ct{bits}", [m, tag, c, clen, ad, adlen, iv, st], U64))
    cr = b.let("cr0", Const(0, USIZE))
    # all ones when the tag matched, through barrier64 (nvol/kernels/aead.py)
    keep = b.let("keep", prim("barrier64", Const(0, U64).wsub(ok)))
    keep8 = b.let("keep8", keep & 0xFF)
    i = b.var("i", Const(0, USIZE))
    with b.while_(i + 8 <= clen):
        b.store64(m + i, prim("load64", m + i) & keep)
        b.set(i, i + 8)
    with b.while_(i < clen):
        b.store8(m + i, ((m + i).load8().cast(U64) & keep8).cast(U8))
        b.set(i, i + 1)
    b.ret((ok ^ 1).cast(USIZE) | cr)                          # cr is 0
    return b.build()


def verify(bits, arch) -> Function:
    rounds = Const(6 + bits // 32, U32)
    b = Builder(f"nvol_aes{bits}gcm_verify", U32, public=True, ct=True, secret=("st",),
                doc=f"AES-{bits}-GCM: 1 when tag[0..16) is the tag of ad and c[0..clen), else 0 (also "
                    "past the lengths).")
    tag, c, clen = b.param("tag", PTR), b.param("c", PTR), b.param("clen", USIZE)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    with b.if_(_too_long(clen, adlen)):
        b.ret(Const(0, U32))
    ok = b.var("ok", Const(0, U64))
    with b.if_(_hw(b)):
        b.set(ok, Call("nvol_gcm_check_aes", [tag, st, iv, ad, adlen, c, clen, rounds], U64))
    with b.else_():
        b.set(ok, Call(f"nvol_gcm_check_ct{bits}", [tag, c, clen, ad, adlen, iv, st], U64))
    b.ret(ok.cast(U32))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    mod.functions += [_init_core(arch), _mac_core(arch, True)]
    mod.functions += [_seal_core(arch, bits, dec) for bits in (128, 256) for dec in (False, True)]
    mod.functions += [_init_ct()] + [_ct_core(k, bits) for bits in (128, 256) for k in ("seal", "open", "check")]
    for bits in (128, 256):
        mod.functions += [init(bits, arch), encrypt(bits, arch), decrypt(bits, arch), verify(bits, arch)]
