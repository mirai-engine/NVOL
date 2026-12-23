"""AES (PENDING C5): the AES-128 and AES-256 key schedules and AES-CTR (FIPS 197, SP 800-38A),
on AES-NI, ARMv8 AES, or a constant-time bitsliced fallback. Every function is constant time (docs/CRYPTO_API.md): the key, the round keys and
the message are secret; the lengths, the counter block and the number of rounds are public.

  nvol_aes_available()                          1 when the AES functions run on the CPU's AES
                                                (AES-NI, PCLMULQDQ and SSSE3; ARMv8 AES and
                                                PMULL), 0 when they run the fallback
  nvol_aes128_expand(rk[176], key[16])          the 11 round keys of AES-128; 0
  nvol_aes256_expand(rk[240], key[32])          the 15 round keys of AES-256; 0
  nvol_aes_ctr_xor(out, msg, len, rk, rounds, ctr16)
                                                out = msg XOR AES-CTR from the 16-byte counter
                                                block, incremented as one 128-bit big-endian
                                                integer (SP 800-38A B.1, m = 128); rounds 10
                                                (AES-128) or 14 (AES-256); 0, 1 for other
                                                rounds

The round keys are FIPS 197's words written big-endian, 16 bytes a round, as aesenc takes them.
The expansion runs in scalar words, its SubWord through aeskeygenassist (aes_subword), not a
table: no index depends on the key. CTR runs 8 blocks a step (the counter blocks built from two
u64, byte-swapped), each round's key loaded once for the 8; then one block at a time, then the
last partial block byte by byte. Without the CPU's AES every function runs a constant-time
bitsliced fallback (nvol/kernels/aes_ct.py, scalar u64 words, four blocks a step) that writes
the same round keys and output; nvol_aes_available says which one runs. On aarch64 the same cores run on ARMv8 AES (the neon_aes ISA, PENDING C5b), where
cpu_aes is HWCAP_AES and HWCAP_PMULL.
The oracle is nvol/oracle_crypto.py (key_expansion, aes_ctr).
"""
from __future__ import annotations

from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, land, prim
from . import aes_ct



def isa_of(arch) -> str:
    """The AES ISA of an architecture: AES-NI on x86-64, ARMv8 AES on aarch64 (nvol/isa.py)."""
    return "aes" if arch == "x86_64" else "neon_aes"

STEP = 8                      # blocks a CTR step


def _expand_core(arch, ct=False) -> Function:
    """rk[0 .. 16 (nr + 1)) from key[0 .. 4 nk), nk 4 or 8 (FIPS 197 5.2, Algorithm 2), words in
    the little-endian order load32u reads them: RotWord is rotr32_8, Rcon goes in the low byte.
    ct: SubWord through the bitsliced S-box circuit (nvol/kernels/aes_ct.py), no AES ISA."""
    b = Builder("nvol_aes_expand_ct" if ct else "nvol_aes_expand_aes", USIZE, isa=None if ct else isa_of(arch),
                ct=True, secret=("key", "rk"), noinline=True,
                doc="AES key expansion, nk words of key (4 or 8)" + (", constant-time fallback" if ct else ""))
    sub = (lambda x: aes_ct.subword(b, x)) if ct else (lambda x: prim("aes_subword", x))
    rk, key, nk = b.param("rk", MPTR), b.param("key", PTR), b.param("nk", U32)
    n = b.let("n", nk.cast(USIZE))
    i = b.var("i", Const(0, USIZE))
    with b.while_(i < n):
        at = b.let("at", i << 2)
        b.store32(rk + at, prim("load32u", key + at))
        b.set(i, i + 1)
    total = b.let("total", (n + 7) << 2)           # 4 (nr + 1), nr = nk + 6
    rcon = b.var("rcon", Const(1, U32))
    j = b.var("j", Const(0, USIZE))                 # i mod nk, kept beside i
    with b.while_(i < total):
        t = b.var("t", prim("load32u", rk + ((i - 1) << 2)))
        with b.if_(j.eq(0)):
            b.set(t, sub(prim("rotr32_8", t)) ^ rcon)
            b.set(rcon, ((rcon << 1) ^ (rcon >> 7).wmul(0x1B)) & 0xFF)
        with b.if_(land(n.eq(8), j.eq(4))):
            b.set(t, sub(t))
        b.store32(rk + (i << 2), prim("load32u", rk + ((i - n) << 2)) ^ t)
        b.set(i, i + 1)
        b.set(j, j + 1)
        with b.if_(j.eq(n)):
            b.set(j, Const(0, USIZE))
    b.ret(Const(0, USIZE))
    return b.build()


def _ctr_block(b, hi, lo):
    """The counter block (hi, lo) as a vector: big-endian bytes, so each u64 byte-swapped."""
    return prim("vmake64x2", prim("bswap64", hi), prim("bswap64", lo))


def _inc(b, hi, lo):
    b.set(lo, lo.wadd(1))
    with b.if_(lo.eq(0)):
        b.set(hi, hi.wadd(1))


def _cipher(b, blocks, rk, rounds):
    """The AES rounds on each vector of `blocks` (variables), the round keys at rk."""
    k0 = b.let("rk0", prim("load_u", rk))
    for x in blocks:
        b.set(x, prim("vxor", x, k0))
    r = b.var("r", Const(1, U32))
    with b.while_(r < rounds):
        k = b.let("rkr", prim("load_u", rk + (r.cast(USIZE) << 4)))
        for x in blocks:
            b.set(x, prim("aes_enc", x, k))
        b.set(r, r + 1)
    kl = b.let("rkl", prim("load_u", rk + (rounds.cast(USIZE) << 4)))
    for x in blocks:
        b.set(x, prim("aes_enclast", x, kl))


def _ctr_core(arch) -> Function:
    b = Builder("nvol_aes_ctr_xor_aes", USIZE, isa=isa_of(arch), ct=True, secret=("out", "msg", "rk"),
                noinline=True, doc=f"AES-CTR, {STEP} blocks at a time")
    out, msg, length = b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE)
    rk, rounds = b.param("rk", PTR), b.param("rounds", U32)
    hi, lo = b.param("hi", U64), b.param("lo", U64)        # the counter block, big-endian halves
    hi, lo = b.var("h", hi), b.var("l", lo)
    o, p, left = b.var("o", out), b.var("p", msg), b.var("left", length)
    with b.while_(left >= 16 * STEP):
        xs = []
        for j in range(STEP):
            xs.append(b.var(f"x{j}", _ctr_block(b, hi, lo)))
            _inc(b, hi, lo)
        _cipher(b, xs, rk, rounds)
        for j, x in enumerate(xs):
            at = 16 * j
            b.store_vec(o + at if at else o, prim("vxor", prim("load_u", p + at if at else p), x))
        b.set(o, o + 16 * STEP)
        b.set(p, p + 16 * STEP)
        b.set(left, left - 16 * STEP)
    with b.while_(left >= 16):
        x = b.var("y", _ctr_block(b, hi, lo))
        _inc(b, hi, lo)
        _cipher(b, [x], rk, rounds)
        b.store_vec(o, prim("vxor", prim("load_u", p), x))
        b.set(o, o + 16)
        b.set(p, p + 16)
        b.set(left, left - 16)
    with b.if_(left > 0):
        x = b.var("z", _ctr_block(b, hi, lo))
        _cipher(b, [x], rk, rounds)
        ks = [b.let("ks0", prim("lane64_0", x)), b.let("ks1", prim("lane64_1", x))]
        for at in range(15):
            with b.if_(left > at):
                byte = ((ks[at // 8] >> 8 * (at % 8) if at % 8 else ks[at // 8]) & 0xFF).cast(U8)
                b.store8(o + at if at else o, (p + at if at else p).load8() ^ byte)
    b.ret(Const(0, USIZE))
    return b.build()


def _ct_words(b, hi, lo, tag):
    """The counter block (hi, lo), big-endian, as its four little-endian u32 words."""
    return [b.let(f"{tag}{k}", prim("bswap32", (x & 0xFFFFFFFF).cast(U32) if k % 2 else x.cast(U32))) for k, x in
            enumerate((hi >> 32, hi, lo >> 32, lo))]


def _ctr_core_ct() -> Function:
    """AES-CTR without AES-NI: four blocks a step through the bitsliced cipher (aes_ct), the
    last partial step's key stream byte by byte."""
    b = Builder("nvol_aes_ctr_xor_ct", USIZE, ct=True, secret=("out", "msg", "rk"), noinline=True,
                doc="AES-CTR, constant-time fallback (bitsliced, 4 blocks at a time)")
    out, msg, length = b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE)
    rk, rounds = b.param("rk", PTR), b.param("rounds", U32)
    hi, lo = b.param("hi", U64), b.param("lo", U64)
    hi, lo = b.var("h", hi), b.var("l", lo)
    o, p, left = b.var("o", out), b.var("p", msg), b.var("left", length)

    def keystream():
        words = []
        for j in range(4):
            words.append(_ct_words(b, hi, lo, f"cw{j}"))
            _inc(b, hi, lo)
        q = aes_ct.load4(b, words, "cq")
        aes_ct.encrypt4(b, q, rk, rounds)
        return aes_ct.store4(b, q, "cs")

    with b.while_(left > 0):                 # one cipher site: whole 64 bytes, or the tail's bytes
        ks = keystream()
        with b.if_(left >= 64):
            for j in range(4):
                for k in range(4):
                    at = 16 * j + 4 * k
                    b.store32(o + at if at else o, prim("load32u", p + at if at else p) ^ ks[j][k].cast(U32))
            b.set(o, o + 64)
            b.set(p, p + 64)
            b.set(left, left - 64)
        with b.else_():
            for at in range(63):
                with b.if_(left > at):
                    w = ks[at // 16][(at % 16) // 4]
                    byte = ((w >> 8 * (at % 4) if at % 4 else w) & 0xFF).cast(U8)
                    b.store8(o + at if at else o, (p + at if at else p).load8() ^ byte)
            b.set(left, Const(0, USIZE))
    b.ret(Const(0, USIZE))
    return b.build()


def available(arch) -> Function:
    b = Builder("nvol_aes_available", U32, public=True,
                doc="1 when this CPU runs NVOL's AES functions on its AES instructions (x86-64: AES-NI, "
                    "PCLMULQDQ and SSSE3; aarch64: the AES and PMULL extensions), 0 when they run on the "
                    "constant-time bitsliced fallback (every AES function works either way)")
    b.ret(prim("cpu_aes").cast(U32))
    return b.build()


def expand(bits, arch) -> Function:
    nk = bits // 32
    b = Builder(f"nvol_aes{bits}_expand", USIZE, public=True, ct=True, secret=("key", "rk"),
                doc=f"rk[0..{16 * (nk + 7)}) = the {nk + 7} round keys of AES-{bits} (FIPS 197 5.2) "
                    f"from key[0..{4 * nk}), as nvol_aes_ctr_xor takes them. Returns 0.")
    rk, key = b.param("rk", MPTR), b.param("key", PTR)
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.ret(Call("nvol_aes_expand_ct", [rk, key, Const(nk, U32)], USIZE))
    b.ret(Call("nvol_aes_expand_aes", [rk, key, Const(nk, U32)], USIZE))
    return b.build()


def ctr(arch) -> Function:
    b = Builder("nvol_aes_ctr_xor", USIZE, public=True, ct=True, secret=("out", "msg", "rk"),
                doc="out[0..len) = msg[0..len) XOR AES-CTR (SP 800-38A 6.5) from the 16-byte counter "
                    "block ctr, incremented as one 128-bit big-endian integer (B.1, m = 128), under "
                    "the round keys rk of nvol_aes128_expand (rounds 10) or nvol_aes256_expand "
                    "(rounds 14). Returns 0; 1, with nothing written, for other rounds.")
    out, msg, length = b.param("out", MPTR), b.param("msg", PTR), b.param("len", USIZE)
    rk, rounds, c = b.param("rk", PTR), b.param("rounds", U32), b.param("ctr", PTR)
    with b.if_(land(rounds.ne(10), rounds.ne(14))):
        b.ret(Const(1, USIZE))
    hi = b.let("chi", prim("bswap64", prim("load64", c)))
    lo = b.let("clo", prim("bswap64", prim("load64", c + 8)))
    with b.if_(prim("cpu_aes").cast(U32).eq(0)):
        b.ret(Call("nvol_aes_ctr_xor_ct", [out, msg, length, rk, rounds, hi, lo], USIZE))
    b.ret(Call("nvol_aes_ctr_xor_aes", [out, msg, length, rk, rounds, hi, lo], USIZE))
    return b.build()


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    mod.functions += [_expand_core(arch), _ctr_core(arch), _expand_core(arch, ct=True), _ctr_core_ct()]
    mod.functions += [available(arch), expand(128, arch), expand(256, arch), ctr(arch)]
