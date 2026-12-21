"""AES without AES-NI or ARMv8 AES, constant time (PENDING C5's fallback): bitsliced, four blocks
in eight u64 words, scalar operations only (any backend, any CPU). The layout and the steps are
BearSSL's aes_ct64 (interleave, ortho, the bit-plane round functions; Thomas Pornin, MIT); the
S-box is Boyar and Peralta's 113-gate circuit; the inverse S-box is A^-1(S(A^-1(y ^ 0x63)) ^
0x63) through the same circuit; InvShiftRows is ShiftRows' bit permutation inverted; and
InvMixColumns is MixColumns applied three times (MixColumns^4 is the identity). GHASH without
PCLMULQDQ is BearSSL's ghash_ctmul64 (multiplications of masked words, Karatsuba, the
bit-reversed high halves). No table, no branch and no index depends on a secret.

Helpers emit IR into a Builder; they take and return lists of u64 expressions (let-bound)."""
from __future__ import annotations

from ..ir import U32, U64, Const

M64 = (1 << 64) - 1
ONES = Const(M64, U64)


def _c(v):
    return Const(v & M64, U64)


def interleave_in(b, w, tag):
    """Four little-endian u32 words of a block -> its two words (q0, q1) before ortho."""
    x = [b.let(f"{tag}w{i}", w[i].cast(U64)) for i in range(4)]
    x = [b.let(f"{tag}a{i}", (v | (v << 16)) & _c(0x0000FFFF0000FFFF)) for i, v in enumerate(x)]
    x = [b.let(f"{tag}b{i}", (v | (v << 8)) & _c(0x00FF00FF00FF00FF)) for i, v in enumerate(x)]
    return b.let(f"{tag}q0", x[0] | (x[2] << 8)), b.let(f"{tag}q1", x[1] | (x[3] << 8))


def interleave_out(b, q0, q1, tag):
    """(q0, q1) after ortho -> the block's four u32 words (as u64 values under 2^32)."""
    m = _c(0x00FF00FF00FF00FF)
    x = [q0 & m, q1 & m, (q0 >> 8) & m, (q1 >> 8) & m]
    x = [b.let(f"{tag}c{i}", (v | (v >> 8)) & _c(0x0000FFFF0000FFFF)) for i, v in enumerate(x)]
    return [b.let(f"{tag}o{i}", (v | (v >> 16)) & _c(0xFFFFFFFF)) for i, v in enumerate(x)]


def ortho(b, q, tag):
    q = list(q)
    for k, ((cl, ch, s), pairs) in enumerate((
            ((0x5555555555555555, 0xAAAAAAAAAAAAAAAA, 1), ((0, 1), (2, 3), (4, 5), (6, 7))),
            ((0x3333333333333333, 0xCCCCCCCCCCCCCCCC, 2), ((0, 2), (1, 3), (4, 6), (5, 7))),
            ((0x0F0F0F0F0F0F0F0F, 0xF0F0F0F0F0F0F0F0, 4), ((0, 4), (1, 5), (2, 6), (3, 7))))):
        for i, j in pairs:
            x, y = q[i], q[j]
            q[i] = b.let(f"{tag}{k}x{i}", (x & _c(cl)) | ((y & _c(cl)) << s))
            q[j] = b.let(f"{tag}{k}y{j}", ((x & _c(ch)) >> s) | (y & _c(ch)))
    return q


def sbox(b, q, tag):
    """Boyar-Peralta's circuit on the eight bit planes (q[i]: bit i of every byte)."""
    L = {}

    def let(n, e):
        L[n] = b.let(f"{tag}{n}", e)
        return L[n]
    x0, x1, x2, x3, x4, x5, x6, x7 = q[7], q[6], q[5], q[4], q[3], q[2], q[1], q[0]
    y14 = let("y14", x3 ^ x5); y13 = let("y13", x0 ^ x6); y9 = let("y9", x0 ^ x3); y8 = let("y8", x0 ^ x5)
    t0 = let("t0", x1 ^ x2); y1 = let("y1", t0 ^ x7); y4 = let("y4", y1 ^ x3); y12 = let("y12", y13 ^ y14)
    y2 = let("y2", y1 ^ x0); y5 = let("y5", y1 ^ x6); y3 = let("y3", y5 ^ y8); t1 = let("t1", x4 ^ y12)
    y15 = let("y15", t1 ^ x5); y20 = let("y20", t1 ^ x1); y6 = let("y6", y15 ^ x7); y10 = let("y10", y15 ^ t0)
    y11 = let("y11", y20 ^ y9); y7 = let("y7", x7 ^ y11); y17 = let("y17", y10 ^ y11); y19 = let("y19", y10 ^ y8)
    y16 = let("y16", t0 ^ y11); y21 = let("y21", y13 ^ y16); y18 = let("y18", x0 ^ y16)
    t2 = let("t2", y12 & y15); t3 = let("t3", y3 & y6); t4 = let("t4", t3 ^ t2); t5 = let("t5", y4 & x7)
    t6 = let("t6", t5 ^ t2); t7 = let("t7", y13 & y16); t8 = let("t8", y5 & y1); t9 = let("t9", t8 ^ t7)
    t10 = let("t10", y2 & y7); t11 = let("t11", t10 ^ t7); t12 = let("t12", y9 & y11); t13 = let("t13", y14 & y17)
    t14 = let("t14", t13 ^ t12); t15 = let("t15", y8 & y10); t16 = let("t16", t15 ^ t12); t17 = let("t17", t4 ^ t14)
    t18 = let("t18", t6 ^ t16); t19 = let("t19", t9 ^ t14); t20 = let("t20", t11 ^ t16); t21 = let("t21", t17 ^ y20)
    t22 = let("t22", t18 ^ y19); t23 = let("t23", t19 ^ y21); t24 = let("t24", t20 ^ y18); t25 = let("t25", t21 ^ t22)
    t26 = let("t26", t21 & t23); t27 = let("t27", t24 ^ t26); t28 = let("t28", t25 & t27); t29 = let("t29", t28 ^ t22)
    t30 = let("t30", t23 ^ t24); t31 = let("t31", t22 ^ t26); t32 = let("t32", t31 & t30); t33 = let("t33", t32 ^ t24)
    t34 = let("t34", t23 ^ t33); t35 = let("t35", t27 ^ t33); t36 = let("t36", t24 & t35); t37 = let("t37", t36 ^ t34)
    t38 = let("t38", t27 ^ t36); t39 = let("t39", t29 & t38); t40 = let("t40", t25 ^ t39); t41 = let("t41", t40 ^ t37)
    t42 = let("t42", t29 ^ t33); t43 = let("t43", t29 ^ t40); t44 = let("t44", t33 ^ t37); t45 = let("t45", t42 ^ t41)
    z0 = let("z0", t44 & y15); z1 = let("z1", t37 & y6); z2 = let("z2", t33 & x7); z3 = let("z3", t43 & y16)
    z4 = let("z4", t40 & y1); z5 = let("z5", t29 & y7); z6 = let("z6", t42 & y11); z7 = let("z7", t45 & y17)
    z8 = let("z8", t41 & y10); z9 = let("z9", t44 & y12); z10 = let("z10", t37 & y3); z11 = let("z11", t33 & y4)
    z12 = let("z12", t43 & y13); z13 = let("z13", t40 & y5); z14 = let("z14", t29 & y2); z15 = let("z15", t42 & y9)
    z16 = let("z16", t45 & y14); z17 = let("z17", t41 & y8)
    t46 = let("t46", z15 ^ z16); t47 = let("t47", z10 ^ z11); t48 = let("t48", z5 ^ z13); t49 = let("t49", z9 ^ z10)
    t50 = let("t50", z2 ^ z12); t51 = let("t51", z2 ^ z5); t52 = let("t52", z7 ^ z8); t53 = let("t53", z0 ^ z3)
    t54 = let("t54", z6 ^ z7); t55 = let("t55", z16 ^ z17); t56 = let("t56", z12 ^ t48); t57 = let("t57", t50 ^ t53)
    t58 = let("t58", z4 ^ t46); t59 = let("t59", z3 ^ t54); t60 = let("t60", t46 ^ t57); t61 = let("t61", z14 ^ t57)
    t62 = let("t62", t52 ^ t58); t63 = let("t63", t49 ^ t58); t64 = let("t64", z4 ^ t59); t65 = let("t65", t61 ^ t62)
    t66 = let("t66", z1 ^ t63)
    s0 = let("s0", t59 ^ t63); s6 = let("s6", t56 ^ (t62 ^ ONES)); s7 = let("s7", t48 ^ (t60 ^ ONES))
    t67 = let("t67", t64 ^ t65); s3 = let("s3", t53 ^ t66); s4 = let("s4", t51 ^ t66); s5 = let("s5", t47 ^ t65)
    s1 = let("s1", t64 ^ (s3 ^ ONES)); s2 = let("s2", t55 ^ (t67 ^ ONES))
    return [s7, s6, s5, s4, s3, s2, s1, s0]


def _ainv(b, q, tag):
    return [b.let(f"{tag}{i}", q[(i + 2) % 8] ^ q[(i + 5) % 8] ^ q[(i + 7) % 8]) for i in range(8)]


def _x63(q):
    return [x ^ ONES if 0x63 >> i & 1 else x for i, x in enumerate(q)]


def inv_sbox(b, q, tag):
    """S^-1(y) = A^-1(S(A^-1(y ^ 0x63)) ^ 0x63), A^-1 the inverse affine map's linear part."""
    return _ainv(b, _x63(sbox(b, _ainv(b, _x63(q), f"{tag}u"), f"{tag}s")), f"{tag}v")


SR = (0x000000000000FFFF, 0, 0x00000000FFF00000, -4, 0x00000000000F0000, 12, 0x0000FF0000000000, -8,
      0x000000FF00000000, 8, 0xF000000000000000, -12, 0x0FFF000000000000, 4)
ISR = (0x000000000000FFFF, 0, 0x000000000FFF0000, 4, 0x00000000F0000000, -12, 0x000000FF00000000, 8,
       0x0000FF0000000000, -8, 0x000F000000000000, 12, 0xFFF0000000000000, -4)


def _permute(b, q, terms, tag):
    out = []
    for i, x in enumerate(q):
        e = None
        for k in range(0, len(terms), 2):
            m, s = terms[k], terms[k + 1]
            t = x & _c(m)
            t = t << s if s > 0 else t >> -s if s < 0 else t
            e = t if e is None else e | t
        out.append(b.let(f"{tag}{i}", e))
    return out


def shift_rows(b, q, tag):
    return _permute(b, q, SR, tag)


def inv_shift_rows(b, q, tag):
    return _permute(b, q, ISR, tag)


def _rot(x, n):
    return (x >> n) | (x << (64 - n))


def mix_columns(b, q, tag):
    r = [b.let(f"{tag}r{i}", _rot(x, 16)) for i, x in enumerate(q)]
    q0, q1, q2, q3, q4, q5, q6, q7 = q
    r0, r1, r2, r3, r4, r5, r6, r7 = r
    e = [q7 ^ r7 ^ r0 ^ _rot(q0 ^ r0, 32), q0 ^ r0 ^ q7 ^ r7 ^ r1 ^ _rot(q1 ^ r1, 32),
         q1 ^ r1 ^ r2 ^ _rot(q2 ^ r2, 32), q2 ^ r2 ^ q7 ^ r7 ^ r3 ^ _rot(q3 ^ r3, 32),
         q3 ^ r3 ^ q7 ^ r7 ^ r4 ^ _rot(q4 ^ r4, 32), q4 ^ r4 ^ r5 ^ _rot(q5 ^ r5, 32),
         q5 ^ r5 ^ r6 ^ _rot(q6 ^ r6, 32), q6 ^ r6 ^ r7 ^ _rot(q7 ^ r7, 32)]
    return [b.let(f"{tag}m{i}", x) for i, x in enumerate(e)]


# ---- whole operations ----

def _tag(b, p):
    """A name prefix unique within b's function. The count lives on the Builder, never in the
    module: a process-wide counter made the names depend on what was built before, so a second
    generation in one process differed from the first (tests/test_aes.py test_build_is_pure)."""
    n = getattr(b, "_aes_ct_tags", 0) + 1
    b._aes_ct_tags = n
    return f"{p}{n}_"


def subword(b, w):
    """The S-box on each byte of the u32 w: bit planes of the 4 bytes (bit i of byte k at bit
    8k), the circuit, back."""
    t = _tag(b, "sw")
    x = b.let(f"{t}x", w.cast(U64))
    q = [b.let(f"{t}p{i}", (x >> i) & _c(0x01010101) if i else x & _c(0x01010101)) for i in range(8)]
    s = sbox(b, q, f"{t}s")
    e = None
    for i, v in enumerate(s):
        y = (v & _c(0x01010101)) << i if i else v & _c(0x01010101)
        e = y if e is None else e | y
    return b.let(f"{t}o", e.cast(U32))


def round_key(b, p, tag):
    """The bitsliced round key at p (16 bytes, FIPS 197's words big-endian as the key schedule
    writes them) for all four blocks: BearSSL's keysched (compressed) then skey_expand."""
    from ..ir import prim
    w = [prim("load32u", p + 4 * i if i else p) for i in range(4)]
    a, c = interleave_in(b, w, f"{tag}i")
    q = ortho(b, [a, a, a, a, c, c, c, c], f"{tag}o")
    out = []
    for k, base in enumerate((0, 4)):
        comp = b.let(f"{tag}c{k}", (q[base] & _c(0x1111111111111111)) | (q[base + 1] & _c(0x2222222222222222))
                     | (q[base + 2] & _c(0x4444444444444444)) | (q[base + 3] & _c(0x8888888888888888)))
        for j, m in enumerate((0x1111111111111111, 0x2222222222222222, 0x4444444444444444, 0x8888888888888888)):
            x = b.let(f"{tag}e{k}{j}", (comp & _c(m)) >> j if j else comp & _c(m))
            out.append(b.let(f"{tag}k{k}{j}", (x << 4).wsub(x)))
    return out


def load4(b, words, tag):
    """Four blocks, each four little-endian u32 words -> eight bitsliced words (variables)."""
    q = [None] * 8
    for i in range(4):
        q[i], q[i + 4] = interleave_in(b, words[i], f"{tag}{i}")
    return [b.var(f"{tag}q{i}", x) for i, x in enumerate(ortho(b, q, f"{tag}o"))]


def store4(b, q, tag):
    """Eight bitsliced words -> four blocks of four u32 words (u64 values under 2^32)."""
    q = ortho(b, q, f"{tag}o")
    return [interleave_out(b, q[i], q[i + 4], f"{tag}{i}") for i in range(4)]


def encrypt4(b, q, rk, nr):
    """q (eight variables) encrypted under the round keys at rk (nr rounds; nr an expression):
    AddRoundKey, then the nr rounds in one loop, the last one without MixColumns (one copy of
    each step: the round count is public, its branch is no secret's)."""
    from ..ir import USIZE
    t = _tag(b, "en")
    k0 = round_key(b, rk, f"{t}k0")
    for x, k in zip(q, k0):
        b.set(x, x ^ k)
    r = b.var(f"{t}r", Const(1, U32))
    with b.while_(r <= nr):
        s = shift_rows(b, sbox(b, q, f"{t}s"), f"{t}h")
        for x, y in zip(q, s):
            b.set(x, y)
        with b.if_(r < nr):
            m = mix_columns(b, q, f"{t}m")
            for x, y in zip(q, m):
                b.set(x, y)
        k = round_key(b, rk + (r.cast(USIZE) << 4), f"{t}k")
        for x, kk in zip(q, k):
            b.set(x, x ^ kk)
        b.set(r, r + 1)


def decrypt4(b, q, rk, nr):
    """The inverse cipher (FIPS 197 5.3) with the encryption round keys at rk, in reverse, in one
    loop (InvMixColumns, as MixColumns three times, in all but the last)."""
    from ..ir import USIZE
    t = _tag(b, "de")
    kl = round_key(b, rk + (nr.cast(USIZE) << 4), f"{t}kl")
    for x, k in zip(q, kl):
        b.set(x, x ^ k)
    r = b.var(f"{t}r", nr)
    with b.while_(r > 0):
        b.set(r, r - 1)
        s = inv_sbox(b, inv_shift_rows(b, q, f"{t}h"), f"{t}s")
        k = round_key(b, rk + (r.cast(USIZE) << 4), f"{t}k")
        for x, y, kk in zip(q, s, k):
            b.set(x, y ^ kk)
        with b.if_(r > 0):
            m = mix_columns(b, mix_columns(b, mix_columns(b, q, f"{t}m1"), f"{t}m2"), f"{t}m3")
            for x, y in zip(q, m):
                b.set(x, y)


def aes_round4(b, q, tag):
    """MixColumns(ShiftRows(SubBytes(q))): one AES round without its key (AEGIS's AESRound)."""
    return mix_columns(b, shift_rows(b, sbox(b, q, f"{tag}s"), f"{tag}h"), f"{tag}m")


# ---- GHASH without carry-less multiplication (BearSSL's ghash_ctmul64) ----

def bmul64(b, x, y, tag):
    """The low 64 bits of the carry-less product x * y: four masked words each, whose integer
    products cannot carry into the bits kept (holes of 3 zero bits)."""
    ms = (0x1111111111111111, 0x2222222222222222, 0x4444444444444444, 0x8888888888888888)
    xs = [b.let(f"{tag}x{i}", x & _c(m)) for i, m in enumerate(ms)]
    ys = [b.let(f"{tag}y{i}", y & _c(m)) for i, m in enumerate(ms)]
    z = [None] * 4
    for i in range(4):
        for j in range(4):
            p = xs[i].wmul(ys[j])
            k = (i + j) % 4
            z[k] = p if z[k] is None else z[k] ^ p
    return b.let(f"{tag}z", (z[0] & _c(ms[0])) | (z[1] & _c(ms[1])) | (z[2] & _c(ms[2])) | (z[3] & _c(ms[3])))


def rev64(b, x, tag):
    for k, (m, s) in enumerate(((0x5555555555555555, 1), (0x3333333333333333, 2), (0x0F0F0F0F0F0F0F0F, 4),
                                (0x00FF00FF00FF00FF, 8), (0x0000FFFF0000FFFF, 16))):
        x = b.let(f"{tag}{k}", ((x & _c(m)) << s) | ((x >> s) & _c(m)))
    return b.let(f"{tag}r", (x << 32) | (x >> 32))


def ghash_block(b, y, h, tag):
    """(y1, y0) = (y1, y0) times H (h = (h1, h0, h0r, h1r, h2, h2r)) in GF(2^128), GCM's bit
    order (y1 the first 8 bytes, big-endian): BearSSL's ghash_ctmul64 step."""
    y1, y0 = y
    h1, h0, h0r, h1r, h2, h2r = h
    y0r, y1r = rev64(b, y0, f"{tag}a"), rev64(b, y1, f"{tag}b")
    y2, y2r = b.let(f"{tag}y2", y0 ^ y1), b.let(f"{tag}y2r", y0r ^ y1r)
    z0, z1, z2 = bmul64(b, y0, h0, f"{tag}m0"), bmul64(b, y1, h1, f"{tag}m1"), bmul64(b, y2, h2, f"{tag}m2")
    z0h, z1h = bmul64(b, y0r, h0r, f"{tag}m3"), bmul64(b, y1r, h1r, f"{tag}m4")
    z2h = bmul64(b, y2r, h2r, f"{tag}m5")
    z2 = b.let(f"{tag}z2", z2 ^ z0 ^ z1)
    z2h = b.let(f"{tag}z2h", z2h ^ z0h ^ z1h)
    z0h = b.let(f"{tag}z0r", rev64(b, z0h, f"{tag}c") >> 1)
    z1h = b.let(f"{tag}z1r", rev64(b, z1h, f"{tag}d") >> 1)
    z2h = b.let(f"{tag}z2r", rev64(b, z2h, f"{tag}e") >> 1)
    v0, v1, v2, v3 = z0, b.let(f"{tag}v1", z0h ^ z2), b.let(f"{tag}v2", z1 ^ z2h), z1h
    v3 = b.let(f"{tag}w3", (v3 << 1) | (v2 >> 63))
    v2 = b.let(f"{tag}w2", (v2 << 1) | (v1 >> 63))
    v1 = b.let(f"{tag}w1", (v1 << 1) | (v0 >> 63))
    v0 = b.let(f"{tag}w0", v0 << 1)
    v2 = b.let(f"{tag}u2", v2 ^ v0 ^ (v0 >> 1) ^ (v0 >> 2) ^ (v0 >> 7))
    v1 = b.let(f"{tag}u1", v1 ^ (v0 << 63) ^ (v0 << 62) ^ (v0 << 57))
    v3 = b.let(f"{tag}u3", v3 ^ v1 ^ (v1 >> 1) ^ (v1 >> 2) ^ (v1 >> 7))
    v2 = b.let(f"{tag}u4", v2 ^ (v1 << 63) ^ (v1 << 62) ^ (v1 << 57))
    b.set(y0, v2)
    b.set(y1, v3)


def ghash_key(b, h1, h0, tag):
    h0r, h1r = rev64(b, h0, f"{tag}a"), rev64(b, h1, f"{tag}b")
    return (h1, h0, h0r, h1r, b.let(f"{tag}h2", h0 ^ h1), b.let(f"{tag}h2r", h0r ^ h1r))
