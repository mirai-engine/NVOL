"""AES-GCM (PENDING C6): GHASH on PCLMULQDQ and AES-GCM with a 96-bit IV and a 16-byte tag (SP
800-38D), on AES-NI. Every function is constant time (docs/CRYPTO_API.md): the key, the state and
the plaintext are secret; the lengths, the IV, the associated data and the ciphertext are public.

  nvol_aes128gcm_init(st[512], key[16])         the state of AES-128-GCM: the round keys and
  nvol_aes256gcm_init(st[512], key[32])         H^1..H^8; 0, or 2 unavailable
  nvol_aes{128,256}gcm_encrypt(c, tag, m, mlen, ad, adlen, iv12, st)
                                                c = m encrypted, tag = its 16-byte tag;
                                                0, 1 for a length past SP 800-38D's limits,
                                                2 unavailable
  nvol_aes{128,256}gcm_decrypt(m, c, clen, tag, ad, adlen, iv12, st)
                                                0 and m decrypted when the tag matches; 1 and
                                                m all zeros when it does not; 2 unavailable
  nvol_aes{128,256}gcm_verify(tag, c, clen, ad, adlen, iv12, st)
                                                1 when the tag matches, else 0 (2 unavailable)

The state: rk[0, 240) the round keys (nvol_aes_expand_aes), then H^1..H^8 at [240, 368) and
their Karatsuba halves (lo ^ hi of each power, in the low 8 bytes) at [368, 496), the powers in
the byte-reflected form below; 512 bytes, 16 unused.

GHASH runs in the byte-reflected representation of Gueron and Kounavis (Intel's "Carry-Less
Multiplication Instruction and its Usage for Computing the GCM Mode", rev. 2.02, algorithm 5):
each block's 16 bytes reversed (pshufb), a 128x128 carry-less product in three pclmulqdq
(Karatsuba), the 256-bit product shifted left one bit, then reduced modulo x^128 + x^7 + x^2 +
x + 1 with shifts. Eight blocks are multiplied by H^8..H^1 and summed before one shift and one
reduction (the aggregated reduction of ipsec-mb and libsodium). The encryption is
nvol_aes_ctr_xor_aes from the counter block IV || 2 (with a 96-bit IV the 128-bit increment
equals SP 800-38D's inc32: the low word starts at 2 and a message has at most 2^32 - 2 blocks).
Decryption checks the tag first, then decrypts and masks the output with barrier64(0 - ok), as
the ChaCha AEADs do (nvol/kernels/aead.py).
The oracle is nvol/oracle_crypto.py (ghash, aes_gcm_seal, aes_gcm_open).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, lor, prim
from .aes import UNAVAILABLE, _cipher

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


def _init_core() -> Function:
    b = Builder("nvol_gcm_init_aes", USIZE, isa="aes", ct=True, secret=("st", "key"), noinline=True,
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


def _mac_core(check) -> Function:
    """The tag of (ad, c) under st and iv: stored at tag (nvol_gcm_tag_aes, returns 0), or
    compared with tag (nvol_gcm_check_aes: 1 when equal, else 0)."""
    name = "nvol_gcm_check_aes" if check else "nvol_gcm_tag_aes"
    b = Builder(name, U64, isa="aes", ct=True, secret=("st",), noinline=True,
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


def _ctr(b, out, inp, length, st, rounds, iv):
    """out = inp XOR the CTR stream from IV || 2 (nvol_aes_ctr_xor_aes; returns 0)."""
    hi = prim("bswap64", prim("load64", iv))
    lo = prim("bswap64", prim("load32u", iv + 8).cast(U64) | Const(2 << 56, U64))
    r = b.var("cr", Const(0, USIZE))
    b.set(r, Call("nvol_aes_ctr_xor_aes", [out, inp, length, st, rounds, hi, lo], USIZE))
    return r


def _unavailable(b, arch):
    if arch != "x86_64":
        b.ret(Const(UNAVAILABLE, b.ret_ty))
        return True
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.ret(Const(UNAVAILABLE, b.ret_ty))
    return False


def _too_long(text, adlen):
    return lor(text > Const(MAX_TEXT, USIZE), adlen >= Const(MAX_AD, USIZE))


def init(bits, arch) -> Function:
    nk = bits // 32
    b = Builder(f"nvol_aes{bits}gcm_init", USIZE, public=True, ct=True, secret=("st", "key"),
                doc=f"st[0..{STATE}) = the AES-{bits}-GCM state of key[0..{4 * nk}): the round keys "
                    "and the powers of H. Returns 0; 2, with nothing written, when the CPU has no "
                    "AES-NI with PCLMULQDQ.")
    st, key = b.param("st", MPTR), b.param("key", PTR)
    if not _unavailable(b, arch):
        res = b.var("res", Const(0, USIZE))
        b.set(res, Call("nvol_gcm_init_aes", [st, key, Const(nk, U32)], USIZE))
        b.ret(res)
    return b.build()


def encrypt(bits, arch) -> Function:
    rounds = Const(6 + bits // 32, U32)
    b = Builder(f"nvol_aes{bits}gcm_encrypt", USIZE, public=True, ct=True, secret=("m", "st"),
                doc=f"AES-{bits}-GCM (SP 800-38D), 96-bit IV: c[0..mlen) = m encrypted, tag[0..16) its "
                    "tag over ad[0..adlen) and c, under the state of nvol_aes{bits}gcm_init. Returns 0; "
                    "1, with nothing written, past the standard's lengths (2^36 - 32 bytes of text, "
                    "2^61 of ad); 2, with nothing written, when the CPU has no AES-NI with PCLMULQDQ.")
    c, tag, m, mlen = b.param("c", MPTR), b.param("tag", MPTR), b.param("m", PTR), b.param("mlen", USIZE)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    with b.if_(_too_long(mlen, adlen)):
        b.ret(Const(1, USIZE))
    if _unavailable(b, arch):
        return b.build()
    cr = _ctr(b, c, m, mlen, st, rounds, iv)
    t = b.var("tr", Const(0, U64))
    b.set(t, Call("nvol_gcm_tag_aes", [tag, st, iv, ad, adlen, c, mlen, rounds], U64))
    b.ret(t.cast(USIZE) | cr)                                  # both 0
    return b.build()


def decrypt(bits, arch) -> Function:
    rounds = Const(6 + bits // 32, U32)
    b = Builder(f"nvol_aes{bits}gcm_decrypt", USIZE, public=True, ct=True, secret=("m", "st"),
                doc=f"AES-{bits}-GCM: checks tag[0..16) over ad and c[0..clen), then m[0..clen) = c "
                    "decrypted. Returns 0; 1 when the tag does not match (or past the lengths), m "
                    "all zeros; 2, with nothing written, when the CPU has no AES-NI with PCLMULQDQ.")
    m, c, clen, tag = b.param("m", MPTR), b.param("c", PTR), b.param("clen", USIZE), b.param("tag", PTR)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    with b.if_(_too_long(clen, adlen)):
        i = b.var("z", Const(0, USIZE))
        with b.while_(i < clen):
            b.store8(m + i, Const(0, U8))
            b.set(i, i + 1)
        b.ret(Const(1, USIZE))
    if _unavailable(b, arch):
        return b.build()
    ok = b.var("ok", Const(0, U64))
    b.set(ok, Call("nvol_gcm_check_aes", [tag, st, iv, ad, adlen, c, clen, rounds], U64))
    cr = _ctr(b, m, c, clen, st, rounds, iv)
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
                    "past the lengths); 2 when the CPU has no AES-NI with PCLMULQDQ.")
    tag, c, clen = b.param("tag", PTR), b.param("c", PTR), b.param("clen", USIZE)
    ad, adlen, iv, st = b.param("ad", PTR), b.param("adlen", USIZE), b.param("iv", PTR), b.param("st", PTR)
    with b.if_(_too_long(clen, adlen)):
        b.ret(Const(0, U32))
    if _unavailable(b, arch):
        return b.build()
    ok = b.var("ok", Const(0, U64))
    b.set(ok, Call("nvol_gcm_check_aes", [tag, st, iv, ad, adlen, c, clen, rounds], U64))
    b.ret(ok.cast(U32))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    if arch == "x86_64":
        mod.functions += [_init_core(), _mac_core(False), _mac_core(True)]
    for bits in (128, 256):
        mod.functions += [init(bits, arch), encrypt(bits, arch), decrypt(bits, arch), verify(bits, arch)]
