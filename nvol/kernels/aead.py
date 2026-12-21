"""ChaCha20-Poly1305 (RFC 8439 2.8) and XChaCha20-Poly1305 (draft-irtf-cfrg-xchacha-03 2.3), as
libsodium's crypto_aead_chacha20poly1305_ietf_* and crypto_aead_xchacha20poly1305_ietf_*
detached functions (PENDING C4). Every function is constant time (docs/CRYPTO_API.md): the key,
the plaintext and the computed tag are secret; the lengths, the nonce, the associated data, the
ciphertext and a received tag are public.

  encrypt(c, tag16, m, mlen, ad, adlen, nonce, key)    c = m XOR ChaCha20 from block 1, tag16 =
                                                        Poly1305 of ad, pad, c, pad, the two
                                                        lengths; returns 0
  verify(tag16, c, clen, ad, adlen, nonce, key)        1 when tag16 is c's tag, else 0
  decrypt(m, c, clen, tag16, ad, adlen, nonce, key)    0 and m = the plaintext when tag16 is c's
                                                        tag; else 1 and m all zeros

A `ct` function may not branch on the comparison's answer (it is derived from the key), so
decrypt checks the tag, decrypts, then ANDs the output with a mask that is all ones only when the
tag matched: a failed open leaves no plaintext byte in m (docs/CRYPTO_API.md 2). A caller that
branches itself can call verify, then nvol_chacha20_ietf_xor from counter 1 (or
nvol_xchacha20_xor from counter 1 for the X form), and skip the masking pass.

The one-time Poly1305 key is block 0 of the key stream, computed in registers (no buffer): the
ChaCha20 rounds of nvol/kernels/chacha.py on the key, counter 0 and the nonce, words 0-7. The
AVX2 cores run blocks 0 and 1 together in one 256-bit row state (ipsec-mb's way for short
messages) and XOR block 1 with the first 64 bytes themselves; the scalar cores run block 0 alone. The
cipher calls nvol_chacha_core (the CPU's ChaCha core); the MAC runs Poly1305's AVX2 steps
(nvol/kernels/poly1305.py) over the ciphertext where the CPU has AVX2, its scalar blocks
elsewhere. XChaCha20-Poly1305's key is HChaCha20(key, nonce[0..16)) and its nonce 4 zero bytes
and nonce[16..24): ChaCha's XCHACHA layout from counter 1 (the original layout's 64-bit counter
equals RFC 8439's 32-bit one with word 13 zero, as long as no message reaches 2^32 blocks).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, prim
from . import chacha as cc
from . import poly1305 as pp

ENC, DEC, VER = "encrypt", "decrypt", "verify"


def _otk(b, key, nonce, x):
    """r (clamped, radix 2^44) and s (two u64) of the one-time key: block 0 of ChaCha20 under the
    key (HChaCha20's subkey for the X form) with counter 0, words 0-7."""
    k = [b.let(f"k{i}", prim("load32u", key + 4 * i if i else key)) for i in range(8)]
    if x:
        k = cc._hchacha(b, k, [cc._load32(b, nonce, i, f"hn{i}") for i in range(4)])
        n = [Const(0, U32), cc._load32(b, nonce, 4, "n1"), cc._load32(b, nonce, 5, "n2")]
    else:
        n = [cc._load32(b, nonce, i, f"n{i}") for i in range(3)]
    init = [Const(s, U32) for s in cc.SIGMA] + k + [Const(0, U32)] + n
    w = [b.var(f"x{i}", v) for i, v in enumerate(init)]
    cc._rounds(b, w, Const(20, U32), cc._Scalar)
    z = [b.let(f"z{i}", w[i].wadd(init[i]).cast(U64)) for i in range(8)]
    r = pp.clamp(b, b.let("ot0", z[0] | (z[1] << 32)), b.let("ot1", z[2] | (z[3] << 32)))
    return r, b.let("ot2", z[4] | (z[5] << 32)), b.let("ot3", z[6] | (z[7] << 32))


def _otk_rows(b, key, nonce, x):
    """The one-time key and block 1's key stream together: blocks 0 and 1 in the two 128-bit
    lanes of one 256-bit row state (chacha.row_block, ipsec-mb's way): what the scalar block of
    _otk costs, block 1 comes with. Returns r, s0, s1 and block 1 as two 32-byte vectors."""
    k = [b.let(f"k{i}", prim("load32u", key + 4 * i if i else key)) for i in range(8)]
    if x:
        k = cc._hchacha(b, k, [cc._load32(b, nonce, i, f"hn{i}") for i in range(4)])
        n = [Const(0, U32), cc._load32(b, nonce, 4, "n1"), cc._load32(b, nonce, 5, "n2")]
    else:
        n = [cc._load32(b, nonce, i, f"n{i}") for i in range(3)]
    inc = prim("vconst32x8", *[Const(int(i == 4), U32) for i in range(8)])   # word 12 + 1, high lane
    start = [b.let("q0", prim("vconst32x4", *[Const(w, U32) for w in cc.SIGMA])),
             b.let("q1", cc.row(k[0:4])), b.let("q2", cc.row(k[4:8])),
             b.let("q3", prim("vadd32", cc.row([Const(0, U32)] + n), inc))]
    z = cc.row_block(b, start, Const(20, U32))
    r = pp.clamp(b, b.let("ot0", prim("lane64_0", z[0])), b.let("ot1", prim("lane64_1", z[0])))
    ks = [b.let("ks0", prim("vperm128_31", z[0], z[1])), b.let("ks1", prim("vperm128_31", z[2], z[3]))]
    return r, b.let("ot2", prim("lane64_0", z[1])), b.let("ot3", prim("lane64_1", z[1])), ks


def _cipher_rest(b, out, msg, n, key, nonce, x, ks):
    """out = msg XOR the key stream from block 1: block 1 from ks, then the core from block 2,
    when that takes a block off the core's tail (n mod 512 >= 64: the AVX2 core runs 512-byte
    steps, then one or two blocks at a time); else the core from block 1 (taking 64 bytes off a
    whole 512-byte step would leave 448 for the slower tail: ChaCha20-Poly1305 at 1 KiB fell
    from 1373 to 1130 MB/s). The core's result (0) is returned."""
    res = b.var("res", Const(0, USIZE))
    with b.if_((n & 511) >= 64):
        b.store_vec(out, prim("vxor", prim("load_u", msg), ks[0]))
        b.store_vec(out + 32, prim("vxor", prim("load_u", msg + 32), ks[1]))
        mode = Const(20 | (cc.XCHACHA if x else cc.IETF), U32)
        b.set(res, Call(cc.CORE, [out + 64, msg + 64, n - 64, key, nonce, Const(2, U64), mode], USIZE))
    with b.else_():
        b.set(res, _cipher(b, out, msg, n, key, nonce, x))
    return res


def _partial(b, p, n):
    """The n (< 16, public) bytes at p as a block padded with zeros (RFC 8439 2.8's pad16):
    two little-endian u64."""
    t0, t1 = b.var("u0", Const(0, U64)), b.var("u1", Const(0, U64))
    i = b.var("i", Const(0, USIZE))
    with b.while_(i < n):
        byte = b.let("by", (p + i).load8().cast(U64))
        with b.if_(i < 8):
            b.set(t0, t0 | (byte << (i.cast(U64) << 3)))
        with b.else_():
            b.set(t1, t1 | (byte << ((i.cast(U64) - 8) << 3)))
        b.set(i, i + 1)
    return t0, t1


def _mac(b, r, s, sk0, sk1, ad, adlen, c, clen, isa):
    """Poly1305 of ad, pad16, c, pad16, adlen and clen as u64 (RFC 8439 2.8), as two u64."""
    h = [b.var(f"h{i}", Const(0, U64)) for i in range(3)]
    one = Const(1, U64)
    for src, n, vec in ((ad, adlen, False), (c, clen, True)):
        p, left = b.var("p", src), b.var("left", n)
        if vec and isa:
            pp._absorb_vec(b, isa, r, s, h, p, left, Const(1, U32))
        pp._absorb(b, r, s, h, p, left, one)
        with b.if_(left > 0):
            t0, t1 = _partial(b, p, left)
            pp._block(b, r, s, h, t0, t1, one)
    pp._block(b, r, s, h, adlen.cast(U64), clen.cast(U64), one)
    return pp._tag(b, h, sk0, sk1)


def _params(b, kind):
    if kind == ENC:
        return [b.param("c", MPTR), b.param("tag", MPTR), b.param("m", PTR), b.param("mlen", USIZE),
                b.param("ad", PTR), b.param("adlen", USIZE), b.param("nonce", PTR), b.param("key", PTR)]
    if kind == DEC:
        return [b.param("m", MPTR), b.param("c", PTR), b.param("clen", USIZE), b.param("tag", PTR),
                b.param("ad", PTR), b.param("adlen", USIZE), b.param("nonce", PTR), b.param("key", PTR)]
    return [b.param("tag", PTR), b.param("c", PTR), b.param("clen", USIZE), b.param("ad", PTR),
            b.param("adlen", USIZE), b.param("nonce", PTR), b.param("key", PTR)]


SECRET = {ENC: ("m", "key", "tag"), DEC: ("m", "key"), VER: ("key",)}
RET = {ENC: USIZE, DEC: U32, VER: U32}


def _name(x, kind):
    return f"nvol_{'x' if x else ''}chacha20_poly1305_ietf_{kind}"


def _cipher(b, out, msg, n, key, nonce, x):
    """out = msg XOR the ChaCha20 key stream from block 1."""
    mode = Const(20 | (cc.XCHACHA if x else cc.IETF), U32)
    return Call(cc.CORE, [out, msg, n, key, nonce, Const(1, U64), mode], USIZE)


def core(kind, x, isa=None) -> Function:
    b = Builder(f"{_name(x, kind)}_{isa or 'scalar'}", RET[kind], isa=isa, ct=True,
                secret=SECRET[kind], noinline=True,
                doc=f"{'X' if x else ''}ChaCha20-Poly1305 {kind}" + (f" ({isa} MAC)" if isa else ""))
    ps = _params(b, kind)
    if kind == ENC:
        c, tag, m, mlen, ad, adlen, nonce, key = ps
        # (the core returns 0; its result is the function's, which keeps the call: the IR
        # takes every expression as pure and drops a let nobody reads)
        if isa == "avx2":                # NEON: the scalar key stream, the vector MAC alone
            r, sk0, sk1, ks = _otk_rows(b, key, nonce, x)
            res = _cipher_rest(b, c, m, mlen, key, nonce, x, ks)
        else:
            r, sk0, sk1 = _otk(b, key, nonce, x)
            res = b.let("res", _cipher(b, c, m, mlen, key, nonce, x))
        s = pp._s(b, r)
        o0, o1 = _mac(b, r, s, sk0, sk1, ad, adlen, c, mlen, isa)
        b.store64(tag, o0)
        b.store64(tag + 8, o1)
        b.ret(res)
        return b.build()
    if kind == VER:
        tag, c, clen, ad, adlen, nonce, key = ps
    else:
        m, c, clen, tag, ad, adlen, nonce, key = ps
    ks = None
    if isa == "avx2" and kind == DEC:
        r, sk0, sk1, ks = _otk_rows(b, key, nonce, x)
    else:
        r, sk0, sk1 = _otk(b, key, nonce, x)
    s = pp._s(b, r)
    o0, o1 = _mac(b, r, s, sk0, sk1, ad, adlen, c, clen, isa)
    d = b.let("d", (o0 ^ prim("load64", tag)) | (o1 ^ prim("load64", tag + 8)))
    ok = b.let("ok", ((d | (Const(0, U64).wsub(d))) >> 63) ^ 1)      # 1 when d == 0
    if kind == VER:
        b.ret(ok.cast(U32))
        return b.build()
    if ks:
        res = _cipher_rest(b, m, c, clen, key, nonce, x, ks)       # 0 (see encrypt)
    else:
        res = b.let("res", _cipher(b, m, c, clen, key, nonce, x))
    # all ones when the tag matched, through barrier64: knowing it is 0 or all ones, LLVM
    # (clang, rustc, Odin) unswitched the masking loop below into a branch on the check
    keep = b.let("keep", prim("barrier64", Const(0, U64).wsub(ok)))
    keep8 = b.let("keep8", keep & 0xFF)
    i = b.var("i", Const(0, USIZE))
    with b.while_(i + 8 <= clen):
        b.store64(m + i, prim("load64", m + i) & keep)
        b.set(i, i + 8)
    with b.while_(i < clen):
        b.store8(m + i, ((m + i).load8().cast(U64) & keep8).cast(U8))
        b.set(i, i + 1)
    b.ret(((ok ^ 1) | res.cast(U64)).cast(U32))
    return b.build()


def _dispatch(kind, x, arch) -> Function:
    name = _name(x, kind)
    b = Builder(f"{name}_core", RET[kind], ct=True, secret=SECRET[kind], doc=f"{name} of this CPU")
    ps = _params(b, kind)
    if arch != "x86_64":                # NEON is aarch64's baseline: its MAC (PENDING C4b)
        b.ret(Call(f"{name}_neon", ps, RET[kind]))
        return b.build()
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name}_avx2"), (None, f"{name}_scalar")]
    return f


# RFC 8439 2.8's P_MAX, 2^38 - 64 bytes: the blocks from counter 1 up to 2^32 - 1. Past it the
# 32-bit counter wraps onto block 0, the Poly1305 key (audit A5). XChaCha20's counter carries
# into word 13: no limit a length can reach.
MAX_IETF = 64 * ((1 << 32) - 1)

DOCS = {
    ENC: "c[0..mlen) = m XOR ChaCha20 from block 1, tag[0..16) = the Poly1305 tag of ad and c "
         "(RFC 8439 2.8, libsodium's crypto_aead_{n}_encrypt_detached): 32-byte key, {nb}-byte "
         "nonce. Returns 0{lim_enc}.",
    DEC: "When tag[0..16) is c's tag under the key, nonce and ad: m[0..clen) = the plaintext and "
         "0; else m[0..clen) = zeros and 1 (no plaintext byte is released){lim_dec}. libsodium's "
         "crypto_aead_{n}_decrypt_detached; 32-byte key, {nb}-byte nonce.",
    VER: "1 when tag[0..16) is c[0..clen)'s tag under the key, nonce and ad (RFC 8439 2.8), else "
         "0{lim_ver}, in constant time: 32-byte key, {nb}-byte nonce.",
}
LIMITS = {"lim_enc": "; 1, with nothing written, when mlen is over 2^38 - 64 (RFC 8439's limit)",
          "lim_dec": "; 1 with m untouched when clen is over 2^38 - 64 (RFC 8439's limit)",
          "lim_ver": " (also when clen is over RFC 8439's 2^38 - 64)"}


def public(kind, x) -> Function:
    name = _name(x, kind)
    lib = f"{'x' if x else ''}chacha20poly1305_ietf"
    b = Builder(name, RET[kind], public=True, ct=True, secret=SECRET[kind],
                doc=DOCS[kind].format(n=lib, nb=24 if x else 12,
                                      **({k: "" for k in LIMITS} if x else LIMITS)))
    ps = _params(b, kind)
    if not x:
        with b.if_(ps[3 if kind == ENC else 2] > Const(MAX_IETF, USIZE)):
            b.ret(Const(0 if kind == VER else 1, RET[kind]))
    b.ret(Call(f"{name}_core", ps, RET[kind]))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    vec = ("avx2",) if arch == "x86_64" else ("neon",)
    for x in (False, True):
        for kind in (ENC, DEC, VER):
            mod.functions += ([core(kind, x)] if arch == "x86_64" else []) + [core(kind, x, i) for i in vec]
            mod.functions += [_dispatch(kind, x, arch), public(kind, x)]
