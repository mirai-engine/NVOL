"""BLAKE3 (PENDING C9): the compression function, hash_many over whole chunks (SSE2 and SSSE3 4
chunks at a time, AVX2 8, NEON 4, a scalar loop elsewhere) and the incremental hasher (hash,
keyed_hash, derive_key, extendable output), from the BLAKE3 specification (2020-01-09).

  nvol_blake3_init(st[2048])                    the hash mode
  nvol_blake3_init_keyed(st, key32)             keyed_hash
  nvol_blake3_init_derive_key(st, ctx, ctxlen)  derive_key (the context string hashed first)
  nvol_blake3_update(st, in, len)               any number of times, any lengths
  nvol_blake3_finalize(st, out, outlen)         outlen bytes of the root's extendable output;
                                                it consumes the state (init again to reuse)

The state (2048 bytes): the key words [0, 32), the chunk's chaining value [32, 64), its block
buffer [64, 128), the chunk counter (u64) at 128, the buffered bytes (u32) at 136, the blocks
the chunk has compressed (u32) at 140, the flags (u32) at 144, the stack length (u32) at 148,
the chaining-value stack (54 entries of 32 bytes, enough for 2^64 bytes) at [160, 1888), and a
scratch area for hash_many's chaining values (8 of 32 bytes) at [1888, 2144) - 2048 rounded up:
2176 bytes. Sixteen whole chunks at a counter that is a multiple of 16 (a group) go through
hash_many into the stack's free entries, then their parents level by level through the wide
parent compression (nvol_blake3_parents, as hash_many but one 64-byte block a node), down to
the subtree's value when more input follows, or its two children when the group ends the
input (one of their parents may be the root, as in the reference's update). Other whole chunks
go through hash_many, 8 at a time (on AVX2 the rest 4 at a time, SSSE3's), the last one kept in
the chunk state; each value is pushed with the reference's lazy merge (a stack longer than
popcount(chunks) merges its top two into their parent first; not at the end of an update that
left the chunk state empty). finalize compresses the chunk (none when it is empty: the stack's
top two are then the root's children), rolls the stack up into parents and runs the root's
output compressions with counters 0, 1, ...
The compressions run in registers, the message permutation folded into the unrolled rounds (no
permutation at run time). hash_many transposes: each vector holds one state word of 4 (8)
chunks; the message words come from 4x4 (8x8) transposes of the blocks' loads.

Constant time: the compression functions and hash_many are checked (`ct=True`: the input and
the key are secret); the hasher's control flow depends only on the lengths it is given, and it
is not marked (its loads of its own counters would count as secret).
The oracle is nvol/oracle_crypto.py (blake3, blake3_keyed, blake3_derive_key).
"""
from __future__ import annotations

from ..isa import ISA
from ..ir import MPTR, PTR, U8, U32, U64, USIZE, Builder, Call, Const, Function, Module, land, lor, prim

IV = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)
PERM = (2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8)
CHUNK_START, CHUNK_END, PARENT, ROOT = 1, 2, 4, 8
KEYED_HASH, DERIVE_KEY_CONTEXT, DERIVE_KEY_MATERIAL = 16, 32, 64
STATE = 2176
KEY, CV, BUF, CTR, BUFLEN, BLOCKS, FLAGS, SLEN, STACK, SCRATCH = 0, 32, 64, 128, 136, 140, 144, 148, 160, 1888
MANY = 8                     # chunks a hash_many call (the scratch's chaining values)
GROUP = 16                   # aligned chunks whose parents update computes wide (a subtree)
G_COLS = ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
          (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14))


class _S:
    add = staticmethod(lambda a, b: a.wadd(b))
    xor = staticmethod(lambda a, b: a ^ b)
    rotr = staticmethod(lambda a, n: prim(f"rotr32_{n}", a))


class _V:
    add = staticmethod(lambda a, b: prim("vadd32", a, b))
    xor = staticmethod(lambda a, b: prim("vxor", a, b))
    rotr = staticmethod(lambda a, n: prim(f"vrotl32_{32 - n}", a))


def _rounds(b, v, m, ops):
    """The seven rounds on the 16 variables v with the message words m (expressions, read as
    often as the schedule needs them). (The four G functions of a half round interleaved step
    by step, as the reference's SIMD code writes them, measured slower here: 64 B 7.8 -> 14.7
    cycles a byte in the scalar compression, 1 MiB 1.16 -> 1.23 in the AVX2 hash_many, GCC.)"""
    sched = list(range(16))
    for rnd in range(7):
        for g, (a, bb, c, d) in enumerate(G_COLS):
            mx, my = m[sched[2 * g]], m[sched[2 * g + 1]]
            b.set(v[a], ops.add(ops.add(v[a], v[bb]), mx))
            b.set(v[d], ops.rotr(ops.xor(v[d], v[a]), 16))
            b.set(v[c], ops.add(v[c], v[d]))
            b.set(v[bb], ops.rotr(ops.xor(v[bb], v[c]), 12))
            b.set(v[a], ops.add(ops.add(v[a], v[bb]), my))
            b.set(v[d], ops.rotr(ops.xor(v[d], v[a]), 8))
            b.set(v[c], ops.add(v[c], v[d]))
            b.set(v[bb], ops.rotr(ops.xor(v[bb], v[c]), 7))
        sched = [sched[PERM[i]] for i in range(16)]


def _w(p, i):
    return prim("load32u", p + 4 * i if i else p)


def compress(xof) -> Function:
    """out = the first 8 output words (32 bytes), or all 16 (64 bytes, xof), of compressing
    block[0..64) under the chaining value cv. out may be cv or block (all is read first)."""
    name = "nvol_blake3_compress_xof" if xof else "nvol_blake3_compress"
    b = Builder(name, U32, ct=True, secret=("out", "cv", "block"),
                doc="BLAKE3's compression function: " + ("the 64-byte extended output" if xof else
                                                         "the 32-byte chaining value"))
    out, cv, block = b.param("out", MPTR), b.param("cv", PTR), b.param("block", PTR)
    blen, counter, flags = b.param("blen", U32), b.param("counter", U64), b.param("flags", U32)
    h = [b.let(f"h{i}", _w(cv, i)) for i in range(8)]
    m = [b.let(f"m{i}", _w(block, i)) for i in range(16)]
    init = h + [Const(IV[i], U32) for i in range(4)] + [counter.cast(U32), (counter >> 32).cast(U32), blen, flags]
    v = [b.var(f"v{i}", x) for i, x in enumerate(init)]
    _rounds(b, v, m, _S)
    for i in range(8):
        b.store32(out + 4 * i if i else out, v[i] ^ v[i + 8])
    if xof:
        for i in range(8):
            b.store32(out + 32 + 4 * i, v[i + 8] ^ h[i])
    b.ret(Const(0, U32))
    return b.build()


def _many_params(b):
    return (b.param("out", MPTR), b.param("inp", PTR), b.param("n", USIZE), b.param("key", PTR),
            b.param("counter", U64), b.param("flags", U32))


def _parents_params(b):
    return (b.param("out", MPTR), b.param("inp", PTR), b.param("n", USIZE), b.param("key", PTR),
            b.param("flags", U32))


def _scalar_parents(b, out, inp, n, key, flags):
    """Parents i in [0, n) one at a time: out[32i..) from inp[64i..), in order (out may be inp:
    parent i's output only covers inputs already read)."""
    i = b.var("pi", Const(0, USIZE))
    with b.while_(i < n):
        p = b.let("pp", inp + (i << 6))
        m = [b.let(f"pm{k}", _w(p, k)) for k in range(16)]
        init = [_w(key, k) for k in range(8)] + [Const(IV[k], U32) for k in range(4)] + \
            [Const(0, U32), Const(0, U32), Const(64, U32), flags | PARENT]
        v = [b.var(f"pv{k}", x) for k, x in enumerate(init)]
        _rounds(b, v, m, _S)
        o = b.let("po", out + (i << 5))
        for k in range(8):
            b.store32(o + 4 * k if k else o, v[k] ^ v[k + 8])
        b.set(i, i + 1)


def _scalar_chunks(b, out, inp, n, key, counter, flags):
    """Chunks i in [0, n) one at a time: 16 compressions each, the chaining value in registers."""
    i = b.var("ci", Const(0, USIZE))
    with b.while_(i < n):
        p = b.let("cp", inp + (i << 10))
        t = b.let("ct", counter.wadd(i.cast(U64)))
        h = [b.var(f"ch{k}", _w(key, k)) for k in range(8)]
        j = b.var("cj", Const(0, U32))
        with b.while_(j < 16):
            blk = b.let("cb", p + (j.cast(USIZE) << 6))
            d = b.let("cd", flags | j.eq(0).cast(U32) | (j.eq(15).cast(U32) << 1))
            m = [b.let(f"cm{k}", _w(blk, k)) for k in range(16)]
            init = list(h) + [Const(IV[k], U32) for k in range(4)] + [t.cast(U32), (t >> 32).cast(U32),
                                                                       Const(64, U32), d]
            v = [b.var(f"cv{k}", x) for k, x in enumerate(init)]
            _rounds(b, v, m, _S)
            for k in range(8):
                b.set(h[k], v[k] ^ v[k + 8])
            b.set(j, j + 1)
        o = b.let("co", out + (i << 5))
        for k in range(8):
            b.store32(o + 4 * k if k else o, h[k])
        b.set(i, i + 1)


def _transpose4(b, rows, tag):
    """4x4 transpose of u32 lanes: rows[r] lane c -> out[c] lane r (in each 128-bit lane)."""
    a, bb, c, d = rows
    t0 = b.let(f"{tag}a", prim("unpacklo32", a, bb))
    t1 = b.let(f"{tag}b", prim("unpacklo32", c, d))
    t2 = b.let(f"{tag}c", prim("unpackhi32", a, bb))
    t3 = b.let(f"{tag}d", prim("unpackhi32", c, d))
    return [prim("unpacklo64", t0, t1), prim("unpackhi64", t0, t1),
            prim("unpacklo64", t2, t3), prim("unpackhi64", t2, t3)]


def many_vector(isa: ISA, parents: bool = False) -> Function:
    """D = 4 (128-bit) or 8 (AVX2) chunks at a time, each vector one state word of the D chunks;
    the rest through the scalar loop. Not across a 2^32 wrap of the counter's low word (the
    scalar loop takes those). parents: D parent nodes at a time instead (nvol_blake3_parents_*:
    one 64-byte block each, two chaining values, counter 0, flags | PARENT)."""
    D = isa.bytes // 4
    kind = "parents" if parents else "many"
    b = Builder(f"nvol_blake3_{kind}_{isa.name}", USIZE, isa=isa.name, ct=True, secret=("out", "inp", "key"),
                noinline=True, doc=f"BLAKE3 {'parent nodes' if parents else 'hash_many'}, {D} at a time")
    if parents:
        out, inp, n, key, flags = _parents_params(b)
        counter = Const(0, U64)
    else:
        out, inp, n, key, counter, flags = _many_params(b)
    shift, blocks = (6, 1) if parents else (10, 16)          # an input's bytes (log2) and blocks
    i = b.var("i", Const(0, USIZE))
    lane = b.let("lane", prim("vconst32x8", *range(8)) if D == 8 else prim("vconst32x4", *range(4)))
    ivs = [b.let(f"iv{k}", prim("vsplat32", Const(IV[k], U32))) for k in range(4)]
    k64 = b.let("k64", prim("vsplat32", Const(64, U32)))
    loop = (i + D <= n) if parents else \
        land(i + D <= n, counter.wadd(i.cast(U64)).cast(U32) <= Const(0xFFFFFFFF - (D - 1), U32))
    with b.while_(loop):
        if parents:
            tlo = thi = b.let("tz", prim("vsplat32", Const(0, U32)))
        else:
            t = b.let("t", counter.wadd(i.cast(U64)))
            tlo = b.let("tlo", prim("vadd32", prim("vsplat32", t.cast(U32)), lane))
            thi = b.let("thi", prim("vsplat32", (t >> 32).cast(U32)))
        base = b.let("base", inp + (i << shift))
        h = [b.var(f"h{k}", prim("vsplat32", _w(key, k))) for k in range(8)]
        j = b.var("j", Const(0, U32))
        with b.while_(j < blocks):
            blk = b.let("blk", base + (j.cast(USIZE) << 6))
            d = b.let("d", prim("vsplat32", flags | PARENT) if parents else
                      prim("vsplat32", flags | j.eq(0).cast(U32) | (j.eq(15).cast(U32) << 1)))
            m = [None] * 16
            if D == 4:
                for g in range(4):         # words 4g..4g+3 of the 4 chunks
                    rows = [prim("load_u", blk + ((c << shift) + 16 * g)) for c in range(4)]
                    for r, x in enumerate(_transpose4(b, rows, f"q{g}")):
                        m[4 * g + r] = b.let(f"m{4 * g + r}", x)
            else:
                for hf in range(2):        # words 8hf..8hf+7, 32 bytes of each of the 8 chunks
                    rows = [b.let(f"r{hf}{c}", prim("load_u", blk + ((c << shift) + 32 * hf))) for c in range(8)]
                    # lo[r]: word 8hf+r of chunks 0-3 in the low lane, word 8hf+r+4 in the high
                    lo = [b.let(f"tl{hf}{r}", x) for r, x in enumerate(_transpose4(b, rows[0:4], f"l{hf}"))]
                    hi = [b.let(f"th{hf}{r}", x) for r, x in enumerate(_transpose4(b, rows[4:8], f"u{hf}"))]
                    for r in range(4):
                        m[8 * hf + r] = b.let(f"m{8 * hf + r}", prim("vperm128_20", lo[r], hi[r]))
                        m[8 * hf + r + 4] = b.let(f"m{8 * hf + r + 4}", prim("vperm128_31", lo[r], hi[r]))
            init = list(h) + ivs + [tlo, thi, k64, d]
            v = [b.var(f"v{k}", x) for k, x in enumerate(init)]
            _rounds(b, v, m, _V)
            for k in range(8):
                b.set(h[k], prim("vxor", v[k], v[k + 8]))
            b.set(j, j + 1)
        # the D chaining values: h[k] lane c is word k of chunk c
        o = b.let("o", out + (i << 5))
        cols = [[b.let(f"oc{g}{c}", x) for c, x in enumerate(_transpose4(b, h[4 * g:4 * g + 4], f"o{g}"))]
                for g in range(2)]
        for c in range(4):
            if D == 4:                     # cols[g][c]: words 4g..4g+3 of chunk c
                b.store_vec(o + 32 * c if c else o, cols[0][c])
                b.store_vec(o + (32 * c + 16), cols[1][c])
            else:                          # ... of chunk c in the low lane, chunk c + 4 in the high
                b.store_vec(o + 32 * c if c else o, prim("vperm128_20", cols[0][c], cols[1][c]))
                b.store_vec(o + 32 * (c + 4), prim("vperm128_31", cols[0][c], cols[1][c]))
        b.set(i, i + D)
    ro, ri, rest = b.let("ro", out + (i << 5)), b.let("ri", inp + (i << shift)), b.let("rest", n - i)
    if parents:
        if isa.name == "avx2":                 # the rest 4 at a time, then one at a time
            r = b.var("rr", Const(0, USIZE))
            b.set(r, Call("nvol_blake3_parents_ssse3", [ro, ri, rest, key, flags], USIZE))
            b.ret(r)
            return b.build()
        _scalar_parents(b, ro, ri, rest, key, flags)
        b.ret(Const(0, USIZE))
        return b.build()
    rt = b.let("rt", counter.wadd(i.cast(U64)))
    if isa.name == "avx2":
        # the rest 4 at a time (SSSE3, which every AVX2 CPU has), then its scalar loop: through
        # the scalar loop alone, 7 chunks left of 15 made 16 KiB 3x slower than the reference
        r = b.var("rr", Const(0, USIZE))
        b.set(r, Call("nvol_blake3_many_ssse3", [ro, ri, rest, key, rt, flags], USIZE))
        b.ret(r)
        return b.build()
    _scalar_chunks(b, ro, ri, rest, key, rt, flags)
    b.ret(Const(0, USIZE))
    return b.build()


def dispatcher(mod: Module, arch: str, kind: str = "many") -> None:
    """nvol_blake3_many (nvol_blake3_parents): AVX2, SSSE3 (its pshufb rotations), SSE2 on x86;
    NEON on aarch64."""
    b = Builder(f"nvol_blake3_{kind}", USIZE, ct=True, secret=("out", "inp", "key"),
                doc=f"BLAKE3 {'hash_many' if kind == 'many' else 'parent nodes'} of this CPU")
    params = list(_many_params(b) if kind == "many" else _parents_params(b))
    if arch == "aarch64":
        b.ret(Call(f"nvol_blake3_{kind}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"nvol_blake3_{kind}_avx2"), (prim("cpu_ssse3"), f"nvol_blake3_{kind}_ssse3"),
               (None, f"nvol_blake3_{kind}_sse2")]
    mod.functions.append(f)


# ---- the hasher ----

def _ld32(st, at):
    return prim("load32u", st + at)


def _popcount64(b, x):
    x = b.let("pc1", x - ((x >> 1) & 0x5555555555555555))
    x = b.let("pc2", (x & 0x3333333333333333) + ((x >> 2) & 0x3333333333333333))
    x = b.let("pc3", (x + (x >> 4)) & 0x0F0F0F0F0F0F0F0F)
    return (x.wmul(0x0101010101010101) >> 56).cast(U32)


def _keep(b, name, call):
    """A call's result kept (audit A27), and read."""
    r = b.var(name, Const(0, call.ty))
    b.set(r, call)
    return r


def _compress(b, out, cv, block, blen, counter, flags):
    return _keep(b, "cr", Call("nvol_blake3_compress", [out, cv, block, blen, counter, flags], U32))


def merge_fn() -> Function:
    """While the stack holds more chaining values than popcount(total), its top two become
    their parent (the reference's lazy merge)."""
    b = Builder("nvol_blake3_merge", U32, doc="BLAKE3: merge the chaining-value stack down to popcount(total)")
    st, total = b.param("st", MPTR), b.param("total", U64)
    want = b.let("want", _popcount64(b, total))
    acc = b.var("acc", Const(0, U32))
    with b.while_(_ld32(st, SLEN) > want):
        n = b.let("n", _ld32(st, SLEN).cast(USIZE))
        top = b.let("top", st + STACK + ((n - 2) << 5))
        r = _compress(b, top, st + KEY, top, Const(64, U32), Const(0, U64), _ld32(st, FLAGS) | PARENT)
        b.set(acc, acc | r)
        b.store32(st + SLEN, (n - 1).cast(U32))
    b.ret(acc)
    return b.build()


def push_fn() -> Function:
    b = Builder("nvol_blake3_push", U32, doc="BLAKE3: push the chaining value of chunk `index`")
    st, cv, index = b.param("st", MPTR), b.param("cv", PTR), b.param("index", U64)
    r = _keep(b, "mr", Call("nvol_blake3_merge", [st, index], U32))
    n = b.let("n", _ld32(st, SLEN).cast(USIZE))
    dst = b.let("dst", st + STACK + (n << 5))
    for k in range(4):
        b.store64(dst + 8 * k if k else dst, prim("load64", cv + 8 * k if k else cv))
    b.store32(st + SLEN, (n + 1).cast(U32))
    b.ret(r)
    return b.build()


def _reset_chunk(b, st):
    for k in range(4):
        b.store64(st + CV + 8 * k, prim("load64", st + KEY + 8 * k))
        b.store64(st + BUF + 16 * k, Const(0, U64))
        b.store64(st + BUF + 16 * k + 8, Const(0, U64))
    b.store32(st + BUFLEN, Const(0, U32))
    b.store32(st + BLOCKS, Const(0, U32))


def _init(b, st, key_words_from, flags):
    """The key words (from IV or the 32 bytes at key_words_from), the flags, an empty chunk 0 and
    an empty stack."""
    for k in range(8):
        w = Const(IV[k], U32) if key_words_from is None else prim("load32u", key_words_from + 4 * k if k else key_words_from)
        b.store32(st + KEY + 4 * k if k else st, w)
    b.store32(st + FLAGS, Const(flags, U32))
    b.store64(st + CTR, Const(0, U64))
    b.store32(st + SLEN, Const(0, U32))
    _reset_chunk(b, st)


def init() -> Function:
    b = Builder("nvol_blake3_init", U32, public=True,
                doc=f"st[0..{STATE}) = a BLAKE3 hasher in the hash mode. Returns 0.")
    st = b.param("st", MPTR)
    _init(b, st, None, 0)
    b.ret(Const(0, U32))
    return b.build()


def init_keyed() -> Function:
    b = Builder("nvol_blake3_init_keyed", U32, public=True,
                doc=f"st[0..{STATE}) = a BLAKE3 hasher in the keyed_hash mode, key[0..32). Returns 0.")
    st, key = b.param("st", MPTR), b.param("key", PTR)
    _init(b, st, key, KEYED_HASH)
    b.ret(Const(0, U32))
    return b.build()


def init_derive_key() -> Function:
    b = Builder("nvol_blake3_init_derive_key", U32, public=True,
                doc=f"st[0..{STATE}) = a BLAKE3 hasher in the derive_key mode: the context string "
                    "ctx[0..ctxlen) is hashed first (its 32-byte hash is the key); the key material "
                    "then goes through nvol_blake3_update. Returns 0.")
    st, ctx, ctxlen = b.param("st", MPTR), b.param("ctx", PTR), b.param("ctxlen", USIZE)
    _init(b, st, None, DERIVE_KEY_CONTEXT)
    r = _keep(b, "u", Call("nvol_blake3_update", [st, ctx, ctxlen], U32))
    b.set(r, r | Call("nvol_blake3_finalize", [st, st + SCRATCH + 64, Const(32, USIZE)], U32))
    _init(b, st, st + SCRATCH + 64, DERIVE_KEY_MATERIAL)
    b.ret(r)
    return b.build()


def update() -> Function:
    b = Builder("nvol_blake3_update", U32, public=True,
                doc="Hashes inp[0..len) into the BLAKE3 hasher st (any lengths, any number of "
                    "calls). Returns 0.")
    st, inp, length = b.param("st", MPTR), b.param("inp", PTR), b.param("len", USIZE)
    p, left = b.var("p", inp), b.var("left", length)
    acc = b.var("acc", Const(0, U32))
    with b.while_(left > 0):
        blocks = b.let("blocks", _ld32(st, BLOCKS))
        buflen = b.let("buflen", _ld32(st, BUFLEN))
        clen = b.let("clen", (blocks << 6) + buflen)
        ctr = b.let("ctr", prim("load64", st + CTR))
        flags = b.let("flags", _ld32(st, FLAGS))
        start = b.let("start", blocks.eq(0).cast(U32))          # CHUNK_START
        with b.if_(clen.eq(1024)):                           # the chunk is whole and more follows
            b.set(acc, acc | Call("nvol_blake3_compress", [st + CV, st + CV, st + BUF, Const(64, U32), ctr,
                                                          flags | CHUNK_END | start], U32))
            b.set(acc, acc | Call("nvol_blake3_push", [st, st + CV, ctr], U32))
            b.store64(st + CTR, ctr.wadd(1))
            _reset_chunk(b, st)
        with b.else_():
            with b.if_(land(land(clen.eq(0), left >= (GROUP << 10)), land((ctr & (GROUP - 1)).eq(0),
                                                                       _ld32(st, SLEN) <= 54 - GROUP))):
                # GROUP aligned chunks: their chaining values in the stack's free entries, then
                # the parents level by level, wide, down to the subtree's two children; pushed as
                # one value when more input follows, else as the two (one of their parents may be
                # the root: finalize makes it, as the reference does)
                free = b.let("free", st + STACK + (_ld32(st, SLEN).cast(USIZE) << 5))
                g = b.var("g", Const(0, USIZE))
                with b.while_(g < GROUP):
                    b.set(acc, acc | Call("nvol_blake3_many", [free + (g << 5), p + (g << 10), Const(MANY, USIZE),
                                                              st + KEY, ctr.wadd(g.cast(U64)), flags],
                                          USIZE).cast(U32))
                    b.set(g, g + MANY)
                for level in range(GROUP.bit_length() - 2):
                    b.set(acc, acc | Call("nvol_blake3_parents", [free, free, Const(GROUP >> (level + 1), USIZE),
                                                                  st + KEY, flags], USIZE).cast(U32))
                last = b.let("last", left.eq(GROUP << 10).cast(USIZE))      # 1: push the two children
                with b.if_(last.eq(0)):
                    b.set(acc, acc | Call("nvol_blake3_parents", [free, free, Const(1, USIZE), st + KEY, flags],
                                          USIZE).cast(U32))
                b.set(acc, acc | Call("nvol_blake3_merge", [st, ctr], U32))
                dst = b.let("dst", st + STACK + (_ld32(st, SLEN).cast(USIZE) << 5))
                # the values (at free) to the stack's top: dst <= free, and below free by 32 at
                # least when below it, so neither copy overwrites what the other reads
                for k in range(4):
                    b.store64(dst + 8 * k if k else dst, prim("load64", free + 8 * k if k else free))
                with b.if_(last.ne(0)):
                    for k in range(4, 8):
                        b.store64(dst + 8 * k, prim("load64", free + 8 * k))
                b.store32(st + SLEN, _ld32(st, SLEN) + 1 + last.cast(U32))
                b.store64(st + CTR, ctr.wadd(GROUP))
                b.set(p, p + (GROUP << 10))
                b.set(left, left - (GROUP << 10))
            with b.else_():
                with b.if_(land(clen.eq(0), left > 1024)):       # whole chunks, the last one kept
                    n = b.var("n", (left - 1) >> 10)
                    with b.if_(n > MANY):
                        b.set(n, Const(MANY, USIZE))
                    b.set(acc, acc | Call("nvol_blake3_many", [st + SCRATCH, p, n, st + KEY, ctr, flags],
                                          USIZE).cast(U32))
                    k = b.var("k", Const(0, USIZE))
                    with b.while_(k < n):
                        b.set(acc, acc | Call("nvol_blake3_push", [st, st + SCRATCH + (k << 5), ctr.wadd(k.cast(U64))],
                                              U32))
                        b.set(k, k + 1)
                    b.store64(st + CTR, ctr.wadd(n.cast(U64)))
                    b.set(p, p + (n << 10))
                    b.set(left, left - (n << 10))
                with b.else_():
                    with b.if_(buflen.eq(64)):                   # a buffered block, and more of the chunk
                        b.set(acc, acc | Call("nvol_blake3_compress", [st + CV, st + CV, st + BUF, Const(64, U32), ctr,
                                                                      flags | start], U32))
                        b.store32(st + BLOCKS, blocks + 1)
                        b.store32(st + BUFLEN, Const(0, U32))
                        for k in range(8):                   # the buffer stays zero past its bytes
                            b.store64(st + BUF + 8 * k, Const(0, U64))
                    with b.else_():
                        with b.if_(land(buflen.eq(0), land(left > 64, clen < 960))):   # a block from the input
                            b.set(acc, acc | Call("nvol_blake3_compress", [st + CV, st + CV, p, Const(64, U32), ctr,
                                                                          flags | start], U32))
                            b.store32(st + BLOCKS, blocks + 1)
                            b.set(p, p + 64)
                            b.set(left, left - 64)
                        with b.else_():                          # bytes into the buffer
                            take = b.var("take", (64 - buflen).cast(USIZE))
                            with b.if_(left < take):
                                b.set(take, left)
                            i = b.var("i", Const(0, USIZE))
                            dst = b.let("dst", st + BUF + buflen.cast(USIZE))
                            with b.while_(i + 8 <= take):    # 8 bytes at a time, then bytes
                                b.store64(dst + i, prim("load64", p + i))
                                b.set(i, i + 8)
                            with b.while_(i < take):
                                b.store8(dst + i, (p + i).load8())
                                b.set(i, i + 1)
                            b.store32(st + BUFLEN, buflen + take.cast(U32))
                            b.set(p, p + take)
                            b.set(left, left - take)
    # merged down to popcount(chunks) unless the chunk state is empty: then the stack's top two
    # may be the root's children (a group that ended the input), left for finalize or the next push
    with b.if_(lor(_ld32(st, BLOCKS).ne(0), _ld32(st, BUFLEN).ne(0))):
        b.set(acc, acc | Call("nvol_blake3_merge", [st, prim("load64", st + CTR)], U32))
    b.ret(acc)
    return b.build()


def finalize() -> Function:
    b = Builder("nvol_blake3_finalize", U32, public=True,
                doc="out[0..outlen) = the BLAKE3 output of everything hashed into st (the root's "
                    "extendable output, from its first byte). The state is consumed: init it again "
                    "before reuse. Returns 0.")
    st, out, outlen = b.param("st", MPTR), b.param("out", MPTR), b.param("outlen", USIZE)
    blocks, buflen = b.let("blocks", _ld32(st, BLOCKS)), b.let("buflen", _ld32(st, BUFLEN))
    flags = b.let("flags", _ld32(st, FLAGS))
    cflags = b.let("cflags", flags | CHUNK_END | blocks.eq(0).cast(U32))
    n = b.let("n", _ld32(st, SLEN).cast(USIZE))
    # the root's inputs: the chunk itself, or the stack rolled up into a parent
    cv, blk = b.var("rcv", st + CV), b.var("rblk", st + BUF)
    rlen, rctr, rflags = b.var("rlen", buflen), b.var("rctr", prim("load64", st + CTR)), b.var("rflags", cflags)
    acc = b.var("acc", Const(0, U32))
    # empty: nothing in the chunk state, chunks pushed (a group ended the input): the stack alone
    empty = b.let("empty", land(land(blocks.eq(0), buflen.eq(0)), prim("load64", st + CTR).ne(0)).cast(USIZE))
    with b.if_(n > 0):
        top = b.let("top", st + STACK + (n << 5))
        with b.if_(empty.eq(0)):
            b.set(acc, acc | Call("nvol_blake3_compress", [top, st + CV, st + BUF, buflen,
                                                          prim("load64", st + CTR), cflags], U32))
        i = b.var("i", n - empty)
        with b.while_(i > 1):
            at = b.let("at", st + STACK + ((i - 1) << 5))
            b.set(acc, acc | Call("nvol_blake3_compress", [at, st + KEY, at, Const(64, U32), Const(0, U64),
                                                          flags | PARENT], U32))
            b.set(i, i - 1)
        b.set(cv, st + KEY)
        b.set(blk, st + STACK)
        b.set(rlen, Const(64, U32))
        b.set(rctr, Const(0, U64))
        b.set(rflags, flags | PARENT)
    t = b.var("t", Const(0, U64))
    o, left = b.var("o", out), b.var("left", outlen)
    with b.while_(left > 0):
        b.set(acc, acc | Call("nvol_blake3_compress_xof", [st + SCRATCH, cv, blk, rlen, t, rflags | ROOT], U32))
        take = b.var("take", Const(64, USIZE))
        with b.if_(left < 64):
            b.set(take, left)
        i = b.var("j", Const(0, USIZE))
        with b.while_(i + 8 <= take):
            b.store64(o + i, prim("load64", st + SCRATCH + i))
            b.set(i, i + 8)
        with b.while_(i < take):
            b.store8(o + i, (st + SCRATCH + i).load8())
            b.set(i, i + 1)
        b.set(o, o + take)
        b.set(left, left - take)
        b.set(t, t.wadd(1))
    b.ret(acc)
    return b.build()


def build(isas: list, mod: Module) -> None:
    from ..isa import ISAS
    arch = getattr(mod, "arch", "x86_64")
    mod.functions += [compress(False), compress(True)]
    names = ("sse2", "ssse3", "avx2") if arch == "x86_64" else ("neon",)
    mod.functions += [many_vector(ISAS[n]) for n in names]
    mod.functions += [many_vector(ISAS[n], parents=True) for n in names]
    dispatcher(mod, arch)
    dispatcher(mod, arch, "parents")
    mod.functions += [merge_fn(), push_fn(), init(), init_keyed(), update(), finalize(), init_derive_key()]
