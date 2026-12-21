"""BLAKE3 (nvol/kernels/blake3.py): the interpreter on both architectures, and every native backend
(the `native` fixture) on every forced path (SSE2, SSSE3 and AVX2 hash_many; NEON on aarch64),
against the official test vectors (BLAKE3's test_vectors.json: 35 input lengths, hash,
keyed_hash and derive_key, 131 bytes of extended output) and the oracle (nvol/oracle_crypto.py).

The inputs are fed whole and in pieces (splits across blocks and chunks), so that the buffered
path, the direct block path and hash_many (8 chunks a call; vectors of 4 or 8) all run."""
import ctypes
import json
import os
import random

import pytest

from conftest import paths
from nvol import oracle_crypto as oc
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.blake3 import STATE

P = ctypes.c_void_p
SZ = ctypes.c_size_t
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
PATHS = paths({"sse2": 3, "ssse3": 0, "avx2": 1})


def _vectors():
    with open(os.path.join(DATA, "blake3-test_vectors.json"), encoding="utf-8") as f:
        return json.load(f)


def _input(n):
    return bytes(i % 251 for i in range(n))


# ---- the interpreter ----

@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """Every mode against the vectors to 5121 bytes (hash_many's vectors start at 4 chunks on
    NEON; the 8-chunk AVX2 step runs in test_interpreter_many)."""
    mod = build_modules(["blake3"])[arch]
    d = _vectors()
    key, ctx = d["key"].encode(), d["context_string"].encode()
    for c in d["cases"]:
        n = c["input_len"]
        if n > 5121:
            continue
        for mode, field in (("hash", "hash"), ("keyed", "keyed_hash"), ("derive", "derive_key")):
            assert _interp_hash(mod, mode, key, ctx, _input(n), 131).hex() == c[field], (arch, n, mode)


def _interp_hash(mod, mode, key, ctx, data, outlen, splits=(None,)):
    ST, IN, OUT, K = 0x100000, 0x200000, 0x300000, 0x400000
    mem = Memory(bytes(STATE), ST)
    mem.add(data or b"\0", IN)
    mem.add(bytes(outlen), OUT)
    mem.add(key + ctx, K)
    it = Interpreter(mod, mem, {})
    if mode == "hash":
        it.call("nvol_blake3_init", [ST])
    elif mode == "keyed":
        it.call("nvol_blake3_init_keyed", [ST, K])
    else:
        it.call("nvol_blake3_init_derive_key", [ST, K + len(key), len(ctx)])
    pos = 0
    for sp in splits:
        n = len(data) - pos if sp is None else sp
        it.call("nvol_blake3_update", [ST, IN + pos, n])
        pos += n
    it.call("nvol_blake3_finalize", [ST, OUT, outlen])
    return mem.region(OUT)[:outlen]


@pytest.mark.parametrize("arch, cpu", [("x86_64", {}), ("x86_64", {"avx2": False}), ("aarch64", {})])
def test_interpreter_groups(arch, cpu):
    """16 aligned chunks hashed wide with their parents (update's group): pushed as one value
    when more input follows, as the two children when the group ends the input (finalize then
    makes the root from the stack); split updates on both sides of a group."""
    mod = build_modules(["blake3"])[arch]
    rng = random.Random(7)
    for n, splits in ((16 << 10, [16 << 10]), (16 << 10, [5000, (16 << 10) - 5000]),
                      (32 << 10, [16 << 10, 16 << 10]), (17 << 10, [16 << 10, 1 << 10]),
                      (16 << 10, [16 << 10, 0])):
        m = rng.randbytes(n)
        mem = Memory(m + bytes(8), 0x100000)
        mem.add(bytes(STATE), 0x10000)
        mem.add(bytes(64), 0x20000)
        it = Interpreter(mod, mem, cpu)
        it.call("nvol_blake3_init", [0x10000])
        at = 0
        for k in splits:
            it.call("nvol_blake3_update", [0x10000, 0x100000 + at, k])
            at += k
        it.call("nvol_blake3_finalize", [0x10000, 0x20000, 64])
        assert mem.region(0x20000)[:64] == oc.blake3(m, 64), (arch, cpu, n, splits)


def test_interpreter_many():
    """The AVX2 core's 8-chunk step (the interpreter takes the AVX2 path) at 9 and 17 chunks,
    whole and split."""
    mod = build_modules(["blake3"])["x86_64"]
    for n, splits in ((9 * 1024 + 1, (None,)), (17 * 1024, (100, 4000, None))):
        data = _input(n)
        assert _interp_hash(mod, "hash", b"", b"", data, 32, splits) == oc.blake3(data), n


# ---- native ----

@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for f, a in (("init", [P]), ("init_keyed", [P, P]), ("init_derive_key", [P, P, SZ]),
                 ("update", [P, P, SZ]), ("finalize", [P, P, SZ])):
        fn = getattr(L, f"nvol_blake3_{f}")
        fn.argtypes, fn.restype = a, ctypes.c_uint32
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _hash(L, mode, data, outlen, key=b"", ctx=b"", splits=(None,)):
    st = ctypes.create_string_buffer(STATE)
    if mode == "hash":
        L.nvol_blake3_init(st)
    elif mode == "keyed":
        L.nvol_blake3_init_keyed(st, key)
    else:
        L.nvol_blake3_init_derive_key(st, ctx, len(ctx))
    buf = ctypes.create_string_buffer(data, len(data) or 1)
    pos = 0
    for sp in splits:
        n = len(data) - pos if sp is None else sp
        assert L.nvol_blake3_update(st, ctypes.addressof(buf) + pos, n) == 0
        pos += n
    out = ctypes.create_string_buffer(outlen + 16)
    assert L.nvol_blake3_finalize(st, out, outlen) == 0
    assert out.raw[outlen:] == bytes(16), "wrote past outlen"
    return out.raw[:outlen]


def test_vectors(lib):
    d = _vectors()
    key, ctx = d["key"].encode(), d["context_string"].encode()
    for c in d["cases"]:
        data = _input(c["input_len"])
        assert _hash(lib, "hash", data, 131).hex() == c["hash"], c["input_len"]
        assert _hash(lib, "keyed", data, 131, key=key).hex() == c["keyed_hash"], c["input_len"]
        assert _hash(lib, "derive", data, 131, ctx=ctx).hex() == c["derive_key"], c["input_len"]


def test_splits(lib):
    """The same input fed in random pieces gives the same hash; every output length to 200."""
    rng = random.Random(7)
    for n in (0, 1, 63, 64, 65, 1023, 1024, 1025, 2048, 4097, 8193, 9 * 1024 + 5, 33 * 1024):
        data = rng.randbytes(n)
        want = oc.blake3(data, 200)
        cuts, left = [], n
        while left:
            k = min(left, rng.choice([1, 7, 64, 65, 1000, 1024, 3000, 9000]))
            cuts.append(k)
            left -= k
        assert _hash(lib, "hash", data, 200, splits=tuple(cuts) or (None,)) == want, n
        for outlen in (0, 1, 31, 32, 33, 64, 65, 128, 200):
            assert _hash(lib, "hash", data, outlen) == want[:outlen], (n, outlen)


def test_large(lib):
    """Past 2^5 chunks: the stack's lazy merges at many depths."""
    rng = random.Random(8)
    for n in (100 * 1024 + 3, 257 * 1024):
        data = rng.randbytes(n)
        key = rng.randbytes(32)
        assert _hash(lib, "keyed", data, 64, key=key) == oc.blake3_keyed(key, data, 64), n
