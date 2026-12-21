"""AEGIS-128L and AEGIS-256 (PENDING C8; draft-irtf-cfrg-aegis-aead, as libsodium's), on AES-NI.
Every function is constant time (docs/CRYPTO_API.md): the key and the plaintext are secret; the
lengths, the nonce, the associated data and the ciphertext are public.

  nvol_aegis128l_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce16, key16)
  nvol_aegis256_encrypt(c, tag, taglen, m, mlen, ad, adlen, nonce32, key32)
                                                c = m encrypted, tag its taglen-byte tag (16 or
                                                32: libsodium's is 32); 0, 1 for another taglen,
                                                2 unavailable
  nvol_aegis128l_decrypt(m, c, clen, tag, taglen, ad, adlen, nonce16, key16)
  nvol_aegis256_decrypt(m, c, clen, tag, taglen, ad, adlen, nonce32, key32)
                                                0 and m when the tag matches; 1 and m all zeros
                                                when it does not (or for another taglen);
                                                2 unavailable

The state lives in registers (8 vectors for AEGIS-128L, 6 for AEGIS-256): each update is one
aesenc a block, written in reverse order so that only the last block's old value needs a copy.
Partial blocks (associated data, the last text block) are zero-padded through two u64 a vector,
assembled byte by byte. Decryption releases its plaintext only when the tag matches: it writes
the plaintext (the state needs it), then masks the output with barrier64(0 - ok), as the ChaCha
AEADs do (nvol/kernels/aead.py). No message length limit applies below 2^61 bytes.
The oracle is nvol/oracle_crypto.py (aegis128l_seal, aegis128l_open, aegis256_seal, aegis256_open).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, land, lor, prim
from .aes import UNAVAILABLE, isa_of

C0 = bytes.fromhex("000101020305080d1522375990e97962")
C1 = bytes.fromhex("db3d18556dc22ff12011314273b528dd")


class _V:
    """AEGIS-128L (rate 32, 8 blocks) or AEGIS-256 (rate 16, 6 blocks)."""

    def __init__(self, wide):
        self.wide = wide
        self.n = 8 if wide else 6
        self.rate = 32 if wide else 16
        self.key = 16 if wide else 32
        self.name = "aegis128l" if wide else "aegis256"
        # blocks a step of the text's main loop (_core): AEGIS-128L's 8 state vectors leave no room
        # for the new values beside the old (its asm spilled in every loop), so 1: the copies
        self.unroll = 1 if wide else 6


def _const(b, name, c):
    return b.let(name, prim("vmake64x2", Const(int.from_bytes(c[:8], "little"), U64),
                            Const(int.from_bytes(c[8:], "little"), U64)))


def _update(b, v, s, ms):
    """s = Update(ms): AEGIS-128L takes two blocks (into s0 and s4), AEGIS-256 one (into s0)."""
    last = b.let("so", s[-1])
    for i in range(v.n - 1, 0, -1):
        x = s[i]
        if v.wide and i == 4:
            x = prim("vxor", s[4], ms[1])
        b.set(s[i], prim("aes_enc", s[i - 1], x))
    b.set(s[0], prim("aes_enc", last, prim("vxor", s[0], ms[0])))


def _update_lets(b, v, cur, ms):
    """Update(ms) as new values (lets) from cur, the state's current values: no variable is
    written, so the register allocator need not copy a value an aesenc destroys (each new
    S_i takes the register of the old S_(i-1), its last use)."""
    new = [None] * v.n
    # S_0 first (a copy of the old S_(n-1) for its data): then each old S_(i-1) is the data of
    # the new S_i after its last use as a key, and fewer old values stay live
    new[0] = b.let("u0", prim("aes_enc", cur[-1], prim("vxor", cur[0], ms[0])))
    for i in range(1, v.n):
        x = cur[i]
        if v.wide and i == 4:
            x = prim("vxor", cur[4], ms[1])
        new[i] = b.let(f"u{i}", prim("aes_enc", cur[i - 1], x))
    return new


def _z(v, s):
    """The key stream of one input block (a vector each 16 bytes)."""
    x = lambda *a: prim(*a)
    if v.wide:
        return [x("vxor", x("vxor", s[6], s[1]), x("vand", s[2], s[3])),
                x("vxor", x("vxor", s[2], s[5]), x("vand", s[6], s[7]))]
    return [x("vxor", x("vxor", x("vxor", s[1], s[4]), s[5]), x("vand", s[2], s[3]))]


def _padded(b, v, p, left, out=None, z=None):
    """The zero-padded vectors of p[0..left) (left < rate). With out and z (decryption's tail):
    each byte is first decrypted (xor the key stream's byte) and stored to out."""
    nw = v.rate // 8
    w = [b.var(f"w{k}", Const(0, U64)) for k in range(nw)]
    zl = None
    if z is not None:
        zl = [b.let(f"zl{k}", prim(f"lane64_{k % 2}", z[k // 2])) for k in range(nw)]
    for at in range(v.rate - 1):
        with b.if_(left > at):
            byte = (p + at if at else p).load8().cast(U64)
            if zl is not None:
                k = zl[at // 8]
                byte = b.let("db", (byte ^ ((k >> 8 * (at % 8)) if at % 8 else k)) & 0xFF)
                b.store8(out + at if at else out, byte.cast(U8))
            b.set(w[at // 8], w[at // 8] | (byte << 8 * (at % 8) if at % 8 else byte))
    return [prim("vmake64x2", w[2 * k], w[2 * k + 1]) for k in range(nw // 2)]


def _store_tail(b, v, out, left, vecs):
    """out[0..left) = the first left bytes of vecs (left < rate)."""
    lanes = [b.let(f"tl{k}", prim(f"lane64_{k % 2}", vecs[k // 2])) for k in range(v.rate // 8)]
    for at in range(v.rate - 1):
        with b.if_(left > at):
            k = lanes[at // 8]
            b.store8(out + at if at else out, ((k >> 8 * (at % 8) if at % 8 else k) & 0xFF).cast(U8))


def _core(v, arch, dec) -> Function:
    op = "dec" if dec else "enc"
    b = Builder(f"nvol_{v.name}_{op}_aes", U64, isa=isa_of(arch), ct=True,
                secret=("out", "key") + (() if dec else ("inp",)), noinline=True,
                doc=f"{v.name.upper()} {'decryption (returns 1 when the tag matches)' if dec else 'encryption'}")
    out, inp, length = b.param("out", MPTR), b.param("inp", PTR), b.param("len", USIZE)
    tag = b.param("tag", PTR if dec else MPTR)
    taglen, ad, adlen = b.param("taglen", U32), b.param("ad", PTR), b.param("adlen", USIZE)
    nonce, key = b.param("nonce", PTR), b.param("key", PTR)
    c0, c1 = _const(b, "c0", C0), _const(b, "c1", C1)
    ld = lambda p, at=0: prim("load_u", p + at if at else p)
    if v.wide:
        k, n = b.let("k", ld(key)), b.let("n", ld(nonce))
        kn = b.let("kn", prim("vxor", k, n))
        init = [kn, c1, c0, c1, kn, prim("vxor", k, c0), prim("vxor", k, c1), prim("vxor", k, c0)]
    else:
        k0, k1, n0, n1 = (b.let(nm, ld(p, at)) for nm, p, at in (("k0", key, 0), ("k1", key, 16),
                                                                  ("n0", nonce, 0), ("n1", nonce, 16)))
        kn0, kn1 = b.let("kn0", prim("vxor", k0, n0)), b.let("kn1", prim("vxor", k1, n1))
        init = [kn0, kn1, c1, c0, prim("vxor", k0, c0), prim("vxor", k1, c1)]
    s = [b.var(f"s{i}", x) for i, x in enumerate(init)]
    r = b.var("ir", Const(0, U32))
    with b.while_(r < (10 if v.wide else 4)):
        if v.wide:
            _update(b, v, s, [n, k])
        else:
            for m in (k0, k1, kn0, kn1):
                _update(b, v, s, [m])
        b.set(r, r + 1)
    nv = v.rate // 16
    # the associated data
    p, left = b.var("ap", ad), b.var("al", adlen)
    with b.while_(left >= v.rate):
        _update(b, v, s, [b.let(f"a{j}", ld(p, 16 * j)) for j in range(nv)])
        b.set(p, p + v.rate)
        b.set(left, left - v.rate)
    with b.if_(left > 0):
        _update(b, v, s, [b.let(f"ap{j}", x) for j, x in enumerate(_padded(b, v, p, left))])
    # the text: UNROLL blocks a step through new values (_update_lets), back into s at its end,
    # then one block at a time
    o, p, left = b.var("o", out), b.var("p", inp), b.var("left", length)
    un = v.unroll
    if un > 1:
        with b.while_(left >= un * v.rate):
            cur = list(s)
            for u in range(un):
                base = u * v.rate
                z = [b.let(f"z{j}", x) for j, x in enumerate(_z(v, cur))]
                if dec:
                    xs = [b.let(f"x{j}", prim("vxor", ld(p, base + 16 * j), z[j])) for j in range(nv)]
                    outs = xs
                else:
                    xs = [b.let(f"x{j}", ld(p, base + 16 * j)) for j in range(nv)]
                    outs = [prim("vxor", xs[j], z[j]) for j in range(nv)]
                for j, y in enumerate(outs):
                    at = base + 16 * j
                    b.store_vec(o + at if at else o, y)
                cur = _update_lets(b, v, cur, xs)
            for i in range(v.n):
                b.set(s[i], cur[i])
            b.set(o, o + un * v.rate)
            b.set(p, p + un * v.rate)
            b.set(left, left - un * v.rate)
    with b.while_(left >= v.rate):
        z = [b.let(f"z{j}", x) for j, x in enumerate(_z(v, s))]
        if dec:
            xs = [b.let(f"x{j}", prim("vxor", ld(p, 16 * j), z[j])) for j in range(nv)]
            outs = xs
        else:
            xs = [b.let(f"x{j}", ld(p, 16 * j)) for j in range(nv)]
            outs = [prim("vxor", xs[j], z[j]) for j in range(nv)]
        for j, y in enumerate(outs):
            b.store_vec(o + 16 * j if j else o, y)
        _update(b, v, s, xs)
        b.set(o, o + v.rate)
        b.set(p, p + v.rate)
        b.set(left, left - v.rate)
    with b.if_(left > 0):
        z = [b.let(f"zt{j}", x) for j, x in enumerate(_z(v, s))]
        if dec:
            xs = [b.let(f"xt{j}", x) for j, x in enumerate(_padded(b, v, p, left, o, z))]
        else:
            xs = [b.let(f"xt{j}", x) for j, x in enumerate(_padded(b, v, p, left))]
            _store_tail(b, v, o, left, [prim("vxor", xs[j], z[j]) for j in range(nv)])
        _update(b, v, s, xs)
    # finalize
    ti = 2 if v.wide else 3
    t = b.let("t", prim("vxor", s[ti], prim("vmake64x2", adlen.cast(U64) << 3, length.cast(U64) << 3)))
    f = b.var("f", Const(0, U32))
    with b.while_(f < 7):
        _update(b, v, s, [t] * nv)
        b.set(f, f + 1)
    half = v.n // 2

    def xs(lo, hi):
        a = s[lo]
        for i in range(lo + 1, hi):
            a = prim("vxor", a, s[i])
        return a
    t16 = b.let("t16", xs(0, v.n - 1 if v.wide else v.n))
    t32 = [b.let("ta", xs(0, half)), b.let("tb", xs(half, v.n))]
    if not dec:
        with b.if_(taglen.eq(16)):
            b.store_vec(tag, t16)
            b.ret(Const(0, U64))
        b.store_vec(tag, t32[0])
        b.store_vec(tag + 16, t32[1])
        b.ret(Const(0, U64))
        return b.build()
    lane = lambda x, i: prim(f"lane64_{i}", x)
    d16 = b.let("d16", (lane(t16, 0) ^ prim("load64", tag)) | (lane(t16, 1) ^ prim("load64", tag + 8)))
    d = b.var("d", d16)
    with b.if_(taglen.eq(32)):
        b.set(d, (lane(t32[0], 0) ^ prim("load64", tag)) | (lane(t32[0], 1) ^ prim("load64", tag + 8))
              | (lane(t32[1], 0) ^ prim("load64", tag + 16)) | (lane(t32[1], 1) ^ prim("load64", tag + 24)))
    b.ret(((d | Const(0, U64).wsub(d)) >> 63) ^ 1)              # 1 when d == 0
    return b.build()


def _bad_taglen(taglen):
    return land(taglen.ne(16), taglen.ne(32))


def encrypt(v, arch) -> Function:
    b = Builder(f"nvol_{v.name}_encrypt", USIZE, public=True, ct=True, secret=("c", "m", "key"),
                doc=f"{v.name.upper()} (draft-irtf-cfrg-aegis-aead): c[0..mlen) = m encrypted, tag[0..taglen) "
                    f"its tag (taglen 16 or 32) over ad[0..adlen), under the {v.key}-byte key and "
                    f"{v.key}-byte nonce. Returns 0; 1, with nothing written, for another taglen; 2, "
                    "with nothing written, when the CPU has no AES-NI.")
    c, tag, taglen = b.param("c", MPTR), b.param("tag", MPTR), b.param("taglen", U32)
    m, mlen, ad, adlen = b.param("m", PTR), b.param("mlen", USIZE), b.param("ad", PTR), b.param("adlen", USIZE)
    nonce, key = b.param("nonce", PTR), b.param("key", PTR)
    with b.if_(_bad_taglen(taglen)):
        b.ret(Const(1, USIZE))
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.ret(Const(UNAVAILABLE, USIZE))
    r = b.var("r", Const(0, U64))
    b.set(r, Call(f"nvol_{v.name}_enc_aes", [c, m, mlen, tag, taglen, ad, adlen, nonce, key], U64))
    b.ret(r.cast(USIZE))
    return b.build()


def decrypt(v, arch) -> Function:
    b = Builder(f"nvol_{v.name}_decrypt", USIZE, public=True, ct=True, secret=("m", "key"),
                doc=f"{v.name.upper()}: m[0..clen) = c decrypted when tag[0..taglen) (16 or 32) is its tag "
                    "over ad[0..adlen). Returns 0; 1, m all zeros, when it is not (or for another "
                    "taglen); 2, with nothing written, when the CPU has no AES-NI.")
    m, c, clen = b.param("m", MPTR), b.param("c", PTR), b.param("clen", USIZE)
    tag, taglen = b.param("tag", PTR), b.param("taglen", U32)
    ad, adlen, nonce, key = b.param("ad", PTR), b.param("adlen", USIZE), b.param("nonce", PTR), b.param("key", PTR)
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.ret(Const(UNAVAILABLE, USIZE))
    ok = b.var("ok", Const(0, U64))
    with b.if_(lor(taglen.eq(16), taglen.eq(32))):
        b.set(ok, Call(f"nvol_{v.name}_dec_aes", [m, c, clen, tag, taglen, ad, adlen, nonce, key], U64))
    keep = b.let("keep", prim("barrier64", Const(0, U64).wsub(ok)))
    keep8 = b.let("keep8", keep & 0xFF)
    i = b.var("i", Const(0, USIZE))
    with b.while_(i + 8 <= clen):
        b.store64(m + i, prim("load64", m + i) & keep)
        b.set(i, i + 8)
    with b.while_(i < clen):
        b.store8(m + i, ((m + i).load8().cast(U64) & keep8).cast(U8))
        b.set(i, i + 1)
    b.ret((ok ^ 1).cast(USIZE))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for v in (_V(True), _V(False)):
        mod.functions += [_core(v, arch, False), _core(v, arch, True)]
        mod.functions += [encrypt(v, arch), decrypt(v, arch)]
