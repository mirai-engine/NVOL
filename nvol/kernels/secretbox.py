"""XSalsa20-Poly1305, NaCl's crypto_secretbox ("Cryptography in NaCl", section 9; libsodium's
crypto_secretbox_detached and crypto_secretbox_open_detached), PENDING C4b. Every function is
constant time (docs/CRYPTO_API.md): the key, the plaintext and the computed tag are secret; the
lengths, the nonce, the ciphertext and a received tag are public.

  detached(c, tag16, m, mlen, nonce24, key)        c = m XOR the XSalsa20 stream from byte 32,
                                                    tag16 = Poly1305 of c under the stream's
                                                    first 32 bytes; returns 0
  verify(tag16, c, clen, nonce24, key)             1 when tag16 is c's tag, else 0
  open_detached(m, c, tag16, clen, nonce24, key)   0 and m = the plaintext when tag16 is c's
                                                    tag; else 1 and m all zeros

Block 0 of the stream (HSalsa20's subkey of nonce[0..16), nonce[16..24), counter 0) is computed
in registers: words 0-7 are the Poly1305 key (r clamped, then s), words 8-15 encrypt the first 32
bytes. The rest goes through nvol_salsa_core in its XSALSA layout from counter 1, or, when it is
shorter than SHORT bytes, inline with the subkey already in registers (the core would derive it
again: one more HSalsa20, ~400 cycles). The MAC is
plain Poly1305 over the ciphertext (no associated data, no padding, no lengths: unlike RFC 8439's
AEAD), with Poly1305's AVX2 steps where the CPU has AVX2. open_detached checks the tag, decrypts,
then masks the output as the ChaCha AEADs do (nvol/kernels/aead.py), so a failed open leaves no
plaintext byte. The oracle is nvol/oracle_crypto.py (secretbox_seal, secretbox_open).
"""
from __future__ import annotations

from ..isa import ISAS
from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, land, prim
from . import poly1305 as pp
from . import salsa as ss
from .chacha import _Scalar, _load32

SEAL, OPEN, VER = "detached", "open_detached", "verify"
SECRET = {SEAL: ("m", "key", "tag"), OPEN: ("m", "key"), VER: ("key",)}
RET = {SEAL: USIZE, OPEN: U32, VER: U32}
SHORT = 512             # an AVX2 step of the Salsa20 core: below it the core has no use for its lanes


def _block0(b, key, nonce):
    """Block 0 of the XSalsa20 stream, as 16 u32 (the final addition done), and the subkey."""
    k = [b.let(f"k{i}", prim("load32u", key + 4 * i if i else key)) for i in range(8)]
    sub = ss._hsalsa(b, k, [_load32(b, nonce, i, f"hn{i}") for i in range(4)])
    init = ss._input(sub, _load32(b, nonce, 4, "n6"), _load32(b, nonce, 5, "n7"),
                     Const(0, U32), Const(0, U32))
    x = [b.var(f"x{i}", v) for i, v in enumerate(init)]
    ss._rounds(b, x, Const(20, U32), _Scalar)
    return [b.let(f"z{i}", x[i].wadd(init[i])) for i in range(16)], sub


def _otk(b, z):
    """r (clamped, radix 2^44) and s (two u64) from block 0's words 0-7."""
    w = [z[i].cast(U64) for i in range(8)]
    r = pp.clamp(b, b.let("ot0", w[0] | (w[1] << 32)), b.let("ot1", w[2] | (w[3] << 32)))
    return r, b.let("ot2", w[4] | (w[5] << 32)), b.let("ot3", w[6] | (w[7] << 32))


def _cipher(b, out, msg, n, key, nonce, z, sub, isa):
    """out = msg XOR the stream from byte 32: block 0's words 8-15 for the first 32 bytes, the
    Salsa20 core from block 1 for the rest. The core's result (0) is returned (kept: an unread
    call is refused, audit A27)."""
    with b.if_(n >= 32):
        for i in range(8):
            at = 4 * i
            b.store32(out + at if at else out, prim("load32u", msg + at if at else msg) ^ z[8 + i])
    with b.else_():
        for i in range(8):
            for j in range(4):
                at = 4 * i + j
                with b.if_(n > at):
                    ks = ((z[8 + i] >> 8 * j if j else z[8 + i]) & 0xFF).cast(U8)
                    b.store8(out + at if at else out, (msg + at if at else msg).load8() ^ ks)
    res = b.var("res", Const(0, USIZE))
    with b.if_(land(n > 32, n < 32 + SHORT)):
        k = [b.var(f"sk{i}", v) for i, v in enumerate(sub)]
        n6, n7 = _load32(b, nonce, 4, "sn6"), _load32(b, nonce, 5, "sn7")
        c8, c9 = b.var("c8", Const(1, U32)), b.var("c9", Const(0, U32))
        o, p, left = b.var("co", out + 32), b.var("cp", msg + 32), b.var("cleft", n - 32)
        if isa:
            ss._row_loop(b, ISAS[isa], o, p, left, k, n6, n7, c8, c9, Const(20, U32))
        else:
            ss._scalar_loop(b, o, p, left, k, n6, n7, c8, c9, Const(20, U32))
    with b.if_(n >= 32 + SHORT):
        b.set(res, Call(ss.CORE, [out + 32, msg + 32, n - 32, key, nonce, Const(1, U64),
                                  Const(20 | ss.XSALSA, U32)], USIZE))
    return res


def _mac(b, r, sk0, sk1, c, clen, isa):
    """Poly1305 of c[0..clen) (Poly1305's own padding of the last block), as two u64."""
    s = pp._s(b, r)
    h = [b.var(f"h{i}", Const(0, U64)) for i in range(3)]
    p, left = b.var("p", c), b.var("left", clen)
    if isa:
        pp._absorb_vec(b, isa, r, s, h, p, left, Const(1, U32))
    pp._absorb(b, r, s, h, p, left, Const(1, U64))
    pp._last(b, r, s, h, p, left)
    return pp._tag(b, h, sk0, sk1)


def _params(b, kind):
    if kind == SEAL:
        return [b.param("c", MPTR), b.param("tag", MPTR), b.param("m", PTR), b.param("mlen", USIZE),
                b.param("nonce", PTR), b.param("key", PTR)]
    if kind == OPEN:
        return [b.param("m", MPTR), b.param("c", PTR), b.param("tag", PTR), b.param("clen", USIZE),
                b.param("nonce", PTR), b.param("key", PTR)]
    return [b.param("tag", PTR), b.param("c", PTR), b.param("clen", USIZE), b.param("nonce", PTR),
            b.param("key", PTR)]


def _name(kind):
    return f"nvol_secretbox_{kind}"


def core(kind, isa=None) -> Function:
    b = Builder(f"{_name(kind)}_{isa or 'scalar'}", RET[kind], isa=isa, ct=True,
                secret=SECRET[kind], noinline=True,
                doc=f"XSalsa20-Poly1305 {kind}" + (f" ({isa} MAC)" if isa else ""))
    ps = _params(b, kind)
    if kind == SEAL:
        c, tag, m, mlen, nonce, key = ps
        z, sub = _block0(b, key, nonce)
        r, sk0, sk1 = _otk(b, z)
        res = _cipher(b, c, m, mlen, key, nonce, z, sub, isa)
        o0, o1 = _mac(b, r, sk0, sk1, c, mlen, isa)
        b.store64(tag, o0)
        b.store64(tag + 8, o1)
        b.ret(res)
        return b.build()
    if kind == VER:
        tag, c, clen, nonce, key = ps
    else:
        m, c, tag, clen, nonce, key = ps
    z, sub = _block0(b, key, nonce)
    r, sk0, sk1 = _otk(b, z)
    o0, o1 = _mac(b, r, sk0, sk1, c, clen, isa)
    d = b.let("d", (o0 ^ prim("load64", tag)) | (o1 ^ prim("load64", tag + 8)))
    ok = b.let("ok", ((d | (Const(0, U64).wsub(d))) >> 63) ^ 1)      # 1 when d == 0
    if kind == VER:
        b.ret(ok.cast(U32))
        return b.build()
    res = _cipher(b, m, c, clen, key, nonce, z, sub, isa)
    # all ones when the tag matched, through barrier64 (TOOLCHAINS T18)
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


def _dispatch(kind, arch) -> Function:
    name = _name(kind)
    b = Builder(f"{name}_core", RET[kind], ct=True, secret=SECRET[kind], doc=f"{name} of this CPU")
    ps = _params(b, kind)
    if arch != "x86_64":                # NEON is aarch64's baseline: its MAC (PENDING C4b)
        b.ret(Call(f"{name}_neon", ps, RET[kind]))
        return b.build()
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name}_avx2"), (None, f"{name}_scalar")]
    return f


DOCS = {
    SEAL: "c[0..mlen) = m XOR XSalsa20 from byte 32, tag[0..16) = the Poly1305 tag of c under the "
          "stream's first 32 bytes (NaCl's crypto_secretbox, libsodium's "
          "crypto_secretbox_detached): 32-byte key, 24-byte nonce. Returns 0.",
    OPEN: "When tag[0..16) is c's tag under the key and nonce: m[0..clen) = the plaintext and 0; "
          "else m[0..clen) = zeros and 1 (no plaintext byte is released). libsodium's "
          "crypto_secretbox_open_detached (which returns -1 where this returns 1); 32-byte key, "
          "24-byte nonce.",
    VER: "1 when tag[0..16) is c[0..clen)'s secretbox tag under the key and nonce, else 0, in "
         "constant time: 32-byte key, 24-byte nonce.",
}


def public(kind) -> Function:
    name = _name(kind)
    b = Builder(name, RET[kind], public=True, ct=True, secret=SECRET[kind], doc=DOCS[kind])
    ps = _params(b, kind)
    b.ret(Call(f"{name}_core", ps, RET[kind]))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    vec = ("avx2",) if arch == "x86_64" else ("neon",)
    for kind in (SEAL, OPEN, VER):
        mod.functions += ([core(kind)] if arch == "x86_64" else []) + [core(kind, i) for i in vec]
        mod.functions += [_dispatch(kind, arch), public(kind)]
