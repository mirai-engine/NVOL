"""AES-XTS (PENDING C7): XTS-AES-128 and XTS-AES-256 (IEEE 1619, SP 800-38E), encryption and
decryption of one data unit, with ciphertext stealing, on AES-NI. Every function is constant
time (docs/CRYPTO_API.md): the key, the state, the tweak's encryption and the data are secret;
the length and the tweak value are public.

  nvol_aes128xts_init(st[768], key[32])         the state: key 1's encryption and decryption
  nvol_aes256xts_init(st[768], key[64])         round keys, key 2's encryption round keys;
                                                0
  nvol_aes{128,256}xts_encrypt(out, in, len, tweak16, st)
  nvol_aes{128,256}xts_decrypt(out, in, len, tweak16, st)
                                                one data unit of len bytes, 16 to 2^24 (2^20
                                                blocks); the tweak value i as 16 bytes
                                                (little-endian for a sector number); out may
                                                be in; 0, 1 for a length outside the range

The key is key 1 || key 2, which must differ (FIPS 140-3 IG C.I): NVOL does not check it. The
state: key 1's encryption round keys at [0, 240), its decryption round keys (the equivalent
inverse cipher: aesimc of the middle ones, in reverse order) at [240, 480), key 2's at [480,
720). The tweak T = AES_K2(i) is multiplied by alpha after each block (a 128-bit shift left of
its little-endian value, 0x87 folded in from the top bit through a mask, not a branch); eight
blocks a step, then one at a time, then the stolen tail (IEEE 1619 5.3.2, 5.4.2), the last whole
block staged in out so that in == out works.
The oracle is nvol/oracle_crypto.py (xts_encrypt, xts_decrypt).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, lor, prim
from . import aes_ct
from .aes import _cipher, isa_of

STATE = 768
DK, K2 = 240, 480
STEP = 8
MAX_LEN = 1 << 24             # 2^20 blocks


def _decipher(b, blocks, dk, rounds):
    """The inverse cipher on each vector of `blocks`, the decryption round keys at dk."""
    k0 = b.let("dk0", prim("load_u", dk))
    for x in blocks:
        b.set(x, prim("vxor", x, k0))
    r = b.var("r", Const(1, U32))
    with b.while_(r < rounds):
        k = b.let("dkr", prim("load_u", dk + (r.cast(USIZE) << 4)))
        for x in blocks:
            b.set(x, prim("aes_dec", x, k))
        b.set(r, r + 1)
    kl = b.let("dkl", prim("load_u", dk + (rounds.cast(USIZE) << 4)))
    for x in blocks:
        b.set(x, prim("aes_declast", x, kl))


def _init_core(arch) -> Function:
    b = Builder("nvol_xts_init_aes", USIZE, isa=isa_of(arch), ct=True, secret=("st", "key"), noinline=True,
                doc="AES-XTS state: key 1's encryption and decryption round keys, key 2's")
    st, key, nk = b.param("st", MPTR), b.param("key", PTR), b.param("nk", U32)
    res = b.var("res", Const(0, USIZE))
    b.set(res, Call("nvol_aes_expand_aes", [st, key, nk], USIZE))
    b.set(res, Call("nvol_aes_expand_aes", [st + K2, key + (nk.cast(USIZE) << 2), nk], USIZE))
    nr = b.let("nr", (nk + 6).cast(USIZE))
    b.store_vec(st + DK, prim("load_u", st + (nr << 4)))
    i = b.var("i", Const(1, USIZE))
    with b.while_(i < nr):
        b.store_vec(st + DK + (i << 4), prim("aes_imc", prim("load_u", st + ((nr - i) << 4))))
        b.set(i, i + 1)
    b.store_vec(st + DK + (nr << 4), prim("load_u", st))
    b.ret(res)
    return b.build()


def _double(b, lo, hi):
    """(lo, hi) *= alpha: the 128-bit little-endian value shifted left, 0x87 in when bit 127 fell
    out (a mask, not a branch: the tweak is secret)."""
    top = b.let("top", hi >> 63)
    b.set(hi, (hi << 1) | (lo >> 63))
    b.set(lo, (lo << 1) ^ (Const(0, U64).wsub(top) & 0x87))


def _xex(b, blocks, tw, st, rounds, dec):
    """blocks ^= their tweaks; cipher (or inverse cipher); ^= the tweaks again."""
    for x, t in zip(blocks, tw):
        b.set(x, prim("vxor", x, t))
    if dec:
        _decipher(b, blocks, st + DK, rounds)
    else:
        _cipher(b, blocks, st, rounds)
    for x, t in zip(blocks, tw):
        b.set(x, prim("vxor", x, t))


def _core(arch, dec) -> Function:
    name = f"nvol_xts_{'decrypt' if dec else 'encrypt'}_aes"
    b = Builder(name, USIZE, isa=isa_of(arch), ct=True, secret=("out", "inp", "st"), noinline=True,
                doc=f"AES-XTS {'decryption' if dec else 'encryption'} of one data unit, {STEP} blocks a step")
    out, inp, length = b.param("out", MPTR), b.param("inp", PTR), b.param("len", USIZE)
    tweak, st, rounds = b.param("tweak", PTR), b.param("st", PTR), b.param("rounds", U32)
    t = b.var("t", prim("load_u", tweak))
    _cipher(b, [t], st + K2, rounds)                            # T = AES_K2(i)
    lo = b.var("tlo", prim("lane64_0", t))
    hi = b.var("thi", prim("lane64_1", t))
    tail = b.let("tail", length & 15)
    # the whole blocks before the stolen pair (decryption) or before the tail (encryption)
    whole = b.let("whole", (length - tail) - ((tail.ne(0).cast(USIZE) << 4) if dec else Const(0, USIZE)))
    o, p, left = b.var("o", out), b.var("p", inp), b.var("left", whole)
    with b.while_(left >= 16 * STEP):
        tw, xs = [], []
        for j in range(STEP):
            tw.append(b.let(f"tw{j}", prim("vmake64x2", lo, hi)))
            _double(b, lo, hi)
            xs.append(b.var(f"x{j}", prim("load_u", p + 16 * j if j else p)))
        _xex(b, xs, tw, st, rounds, dec)
        for j, x in enumerate(xs):
            b.store_vec(o + 16 * j if j else o, x)
        b.set(o, o + 16 * STEP)
        b.set(p, p + 16 * STEP)
        b.set(left, left - 16 * STEP)
    with b.while_(left >= 16):
        tw = b.let("tw", prim("vmake64x2", lo, hi))
        _double(b, lo, hi)
        x = b.var("y", prim("load_u", p))
        _xex(b, [x], [tw], st, rounds, dec)
        b.store_vec(o, x)
        b.set(o, o + 16)
        b.set(p, p + 16)
        b.set(left, left - 16)
    with b.if_(tail.ne(0)):
        # encryption: o, p at the tail; the last whole block's ciphertext CC is at o - 16.
        # decryption: o, p at the last whole block; PP = its decryption under the next tweak.
        if dec:
            t1 = b.let("t1", prim("vmake64x2", lo, hi))
            _double(b, lo, hi)
            t2 = b.let("t2", prim("vmake64x2", lo, hi))
            x = b.var("z", prim("load_u", p))
            _xex(b, [x], [t2], st, rounds, True)
            b.store_vec(o, x)                                  # PP
            last, src = b.let("last", o), b.let("src", p + 16)
            tl = t1
        else:
            last, src = b.let("last", o - 16), b.let("src", p)
            tl = b.let("t2", prim("vmake64x2", lo, hi))
        # swap: the tail's bytes of the staged block go to the tail, the input tail comes in
        i = b.var("i", Const(0, USIZE))
        with b.while_(i < tail):
            v = b.let("v", (src + i).load8())
            b.store8(last + 16 + i, (last + i).load8())
            b.store8(last + i, v)
            b.set(i, i + 1)
        x = b.var("w", prim("load_u", last))
        _xex(b, [x], [tl], st, rounds, dec)
        b.store_vec(last, x)
    b.ret(Const(0, USIZE))
    return b.build()


# ---- the constant-time fallback (no AES-NI; no ARMv8 AES) ----

def _init_ct() -> Function:
    b = Builder("nvol_xts_init_ct", USIZE, ct=True, secret=("st", "key"), noinline=True,
                doc="AES-XTS state, constant-time fallback: key 1's and key 2's round keys (the inverse "
                    "cipher runs from key 1's)")
    st, key, nk = b.param("st", MPTR), b.param("key", PTR), b.param("nk", U32)
    res = b.var("res", Const(0, USIZE))
    b.set(res, Call("nvol_aes_expand_ct", [st, key, nk], USIZE))
    b.set(res, res | Call("nvol_aes_expand_ct", [st + K2, key + (nk.cast(USIZE) << 2), nk], USIZE))
    b.ret(res)
    return b.build()


def _tw_words(b, lo, hi, tag):
    return [b.let(f"{tag}{k}", x) for k, x in enumerate((
        (lo & 0xFFFFFFFF).cast(U32), (lo >> 32).cast(U32), (hi & 0xFFFFFFFF).cast(U32), (hi >> 32).cast(U32)))]


def _xex_ct(b, blocks, tws, st, rounds, dec, tag):
    """Up to four blocks (lists of four u32 word expressions) xor their tweaks' words, through the
    bitsliced cipher (or its inverse), xor the tweaks again: the output words."""
    z = Const(0, U32)
    ins = [[x ^ t for x, t in zip(blk, tw)] for blk, tw in zip(blocks, tws)]
    ins += [[z] * 4] * (4 - len(ins))
    q = aes_ct.load4(b, ins, f"{tag}q")
    (aes_ct.decrypt4 if dec else aes_ct.encrypt4)(b, q, st, rounds)
    outs = aes_ct.store4(b, q, f"{tag}s")
    return [[w.cast(U32) ^ t for w, t in zip(outs[j], tws[j])] for j in range(len(blocks))]


def _core_ct(dec) -> Function:
    name = f"nvol_xts_{'decrypt' if dec else 'encrypt'}_ct"
    b = Builder(name, USIZE, ct=True, secret=("out", "inp", "st"), noinline=True,
                doc=f"AES-XTS {'decryption' if dec else 'encryption'}, constant-time fallback (bitsliced, "
                    "4 blocks at a time)")
    out, inp, length = b.param("out", MPTR), b.param("inp", PTR), b.param("len", USIZE)
    tweak, st, rounds = b.param("tweak", PTR), b.param("st", PTR), b.param("rounds", U32)
    ld = lambda p: [prim("load32u", p + 4 * k if k else p) for k in range(4)]
    z = Const(0, U32)
    q = aes_ct.load4(b, [ld(tweak), [z] * 4, [z] * 4, [z] * 4], "tq")
    aes_ct.encrypt4(b, q, st + K2, rounds)                    # T = AES_K2(i)
    e = aes_ct.store4(b, q, "ts")[0]
    lo = b.var("tlo", e[0] | (e[1] << 32))
    hi = b.var("thi", e[2] | (e[3] << 32))
    tail = b.let("tail", length & 15)
    whole = b.let("whole", (length - tail) - ((tail.ne(0).cast(USIZE) << 4) if dec else Const(0, USIZE)))
    o, p, left = b.var("o", out), b.var("p", inp), b.var("left", whole)

    def store(dst, words):
        for k, w in enumerate(words):
            b.store32(dst + 4 * k if k else dst, w)

    # whole blocks, up to 4 a step, through one cipher site (the count is public)
    with b.while_(left >= 16):
        nb = b.let("nb", left >> 4)
        blocks, tws = [], []
        for j in range(4):
            if j == 0:
                tws.append(_tw_words(b, lo, hi, "w0"))
                _double(b, lo, hi)
                blocks.append(ld(p))
                continue
            tv = [b.var(f"w{j}{k}", Const(0, U32)) for k in range(4)]
            xv = [b.var(f"x{j}{k}", Const(0, U32)) for k in range(4)]
            with b.if_(nb > j):
                for k, w in enumerate(_tw_words(b, lo, hi, f"t{j}")):
                    b.set(tv[k], w)
                _double(b, lo, hi)
                for k, w in enumerate(ld(p + 16 * j)):
                    b.set(xv[k], w)
            tws.append(tv)
            blocks.append(xv)
        res = _xex_ct(b, blocks, tws, st, rounds, dec, "m")
        for j in range(4):
            if j == 0:
                store(o, res[0])
                continue
            with b.if_(nb > j):
                store(o + 16 * j, res[j])
        took = b.var("took", Const(4, USIZE))
        with b.if_(nb < 4):
            b.set(took, nb)
        b.set(o, o + (took << 4))
        b.set(p, p + (took << 4))
        b.set(left, left - (took << 4))
    with b.if_(tail.ne(0)):
        if dec:
            t1 = _tw_words(b, lo, hi, "u")
            _double(b, lo, hi)
            t2 = _tw_words(b, lo, hi, "v")
            store(o, _xex_ct(b, [ld(p)], [t2], st, rounds, True, "pp")[0])     # PP
            last, src = b.let("last", o), b.let("src", p + 16)
            tl = t1
        else:
            last, src = b.let("last", o - 16), b.let("src", p)
            tl = _tw_words(b, lo, hi, "v")
        i = b.var("i", Const(0, USIZE))
        with b.while_(i < tail):
            v = b.let("v", (src + i).load8())
            b.store8(last + 16 + i, (last + i).load8())
            b.store8(last + i, v)
            b.set(i, i + 1)
        store(last, _xex_ct(b, [ld(last)], [tl], st, rounds, dec, "l")[0])
    b.ret(Const(0, USIZE))
    return b.build()



def init(bits, arch) -> Function:
    nk = bits // 32
    b = Builder(f"nvol_aes{bits}xts_init", USIZE, public=True, ct=True, secret=("st", "key"),
                doc=f"st[0..{STATE}) = the XTS-AES-{bits} state of key[0..{8 * nk}) "
                    "(key 1 || key 2, which must differ). Returns 0; 2, with nothing written, when "
                    "the CPU has no AES-NI.")
    st, key = b.param("st", MPTR), b.param("key", PTR)
    res = b.var("res", Const(0, USIZE))
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.set(res, Call("nvol_xts_init_ct", [st, key, Const(nk, U32)], USIZE))
    with b.else_():
        b.set(res, Call("nvol_xts_init_aes", [st, key, Const(nk, U32)], USIZE))
    b.ret(res)
    return b.build()


def crypt(bits, arch, dec) -> Function:
    op = "decrypt" if dec else "encrypt"
    b = Builder(f"nvol_aes{bits}xts_{op}", USIZE, public=True, ct=True, secret=("out", "inp", "st"),
                doc=f"XTS-AES-{bits} {op}ion (IEEE 1619) of the data unit inp[0..len) into out (which "
                    "may be inp) with the 16-byte tweak value, under the state of "
                    f"nvol_aes{bits}xts_init. Returns 0; 1, with nothing written, for len under 16 or "
                    "past 2^24 (2^20 blocks); 2, with nothing written, when the CPU has no AES-NI.")
    out, inp, length = b.param("out", MPTR), b.param("inp", PTR), b.param("len", USIZE)
    tweak, st = b.param("tweak", PTR), b.param("st", PTR)
    with b.if_(lor(length < 16, length > Const(MAX_LEN, USIZE))):
        b.ret(Const(1, USIZE))
    res = b.var("res", Const(0, USIZE))
    args = [out, inp, length, tweak, st, Const(6 + bits // 32, U32)]
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.set(res, Call(f"nvol_xts_{op}_ct", args, USIZE))
    with b.else_():
        b.set(res, Call(f"nvol_xts_{op}_aes", args, USIZE))
    b.ret(res)
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    mod.functions += [_init_core(arch), _core(arch, False), _core(arch, True)]
    mod.functions += [_init_ct(), _core_ct(False), _core_ct(True)]
    for bits in (128, 256):
        mod.functions += [init(bits, arch), crypt(bits, arch, False), crypt(bits, arch, True)]
