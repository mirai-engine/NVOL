"""AES (nvol/kernels/aes.py): the interpreter, and every native backend (the `native` fixture)
with AES-NI and without it (the test hook's 3: SSE2 alone, no AES-NI), against the oracle
(nvol/oracle_crypto.py key_expansion, aes_ctr) and the documents' vectors (FIPS 197's key
expansions, SP 800-38A's CTR, CAVP's ECB known answers through CTR: the cipher of a counter
block is the key stream of a zero message).

The lengths cross the 8-block (128-byte) step, single blocks and the partial last block; the
counters cross 2^64 and wrap at 2^128."""
import ctypes
import json
import os
import random

import pytest

from conftest import A64, paths
from nvol import oracle_crypto as oc
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

P = ctypes.c_void_p
SZ = ctypes.c_size_t
U32 = ctypes.c_uint32
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
x = bytes.fromhex
LENS = [0, 1, 15, 16, 17, 31, 32, 127, 128, 129, 143, 144, 255, 256, 257, 1000, 1024, 4103]
CTRS = [bytes(16), b"\xff" * 16, bytes(8) + b"\xff" * 8, bytes(15) + b"\xfa", None]


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def _rk(key):
    return b"".join(w.to_bytes(4, "big") for w in oc.key_expansion(key))


# ---- the interpreter ----

def test_interpreter():
    mods = build_modules(["aes"])
    for mod in mods.values():          # AES-NI on x86_64, ARMv8 AES on aarch64
        rng = random.Random(1)
        for bits in (128, 256):
            k = rng.randbytes(bits // 8)
            mem = Memory(k, 0x10000)
            mem.add(bytes(240), 0x20000)
            assert Interpreter(mod, mem, {}).call(f"nvol_aes{bits}_expand", [0x20000, 0x10000]) == 0
            assert mem.region(0x20000)[:len(_rk(k))] == _rk(k), bits
            for n in (0, 15, 129, 300):
                ctr, m = rng.randbytes(16), rng.randbytes(n)
                mem = Memory(m, 0x10000)
                for base, d in ((0x80000, bytes(n)), (0x200000, _rk(k)), (0x300000, ctr)):
                    mem.add(d, base)
                r = Interpreter(mod, mem, {}).call("nvol_aes_ctr_xor", [0x80000, 0x10000, n, 0x200000,
                                                                         6 + bits // 32, 0x300000])
                assert r == 0 and mem.region(0x80000)[:n] == oc.aes_ctr(k, ctr, m), (bits, n)
    # without the CPU's AES (cpu_aes false) every function returns 2
    a64 = mods["aarch64"]
    mem = Memory(bytes(32), 0x10000)
    mem.add(bytes(240), 0x20000)
    assert Interpreter(a64, mem, {"aes": False}).call("nvol_aes256_expand", [0x20000, 0x10000]) == 2
    assert Interpreter(a64, mem, {"aes": False}).call("nvol_aes_available", []) == 0


# ---- native ----

@pytest.fixture(params=list(paths({"aesni": 0, "none": 3}, {"armv8": -1, "none": 3})))
def lib(native, request):
    L = native._lib
    L.nvol_aes_available.restype = U32
    for bits in (128, 256):
        f = getattr(L, f"nvol_aes{bits}_expand")
        f.argtypes, f.restype = [P, P], SZ
    L.nvol_aes_ctr_xor.argtypes = [P, P, SZ, P, U32, P]
    L.nvol_aes_ctr_xor.restype = SZ
    hook = {"aesni": 0, "none": 3}.get(request.param, -1)
    L.nvol_test_set_avx2(hook)
    L.aes = hook != 3
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 16


def _expand(L, key):
    rk = ctypes.create_string_buffer(b"\xAA" * 240 + GUARD, 256)
    r = getattr(L, f"nvol_aes{len(key) * 8}_expand")(rk, key)
    return r, rk.raw


def _ctr(L, rk, rounds, ctr, m, inplace=False):
    src = ctypes.create_string_buffer(m + GUARD, len(m) + 16)
    dst = src if inplace else ctypes.create_string_buffer(bytes(len(m)) + GUARD, len(m) + 16)
    r = L.nvol_aes_ctr_xor(dst, src, len(m), rk, rounds, ctr)
    assert dst.raw[len(m):len(m) + 16] == GUARD, (len(m), "wrote past len")
    return r, dst.raw[:len(m)]


def _refused(lib):
    """Without AES-NI (the test hook's 3) a test has no vector to check: CTR returns 2 and writes
    nothing (not a skip: verify.sh fails on skips, audit A12)."""
    assert _ctr(lib, _rk(bytes(16)), 10, bytes(16), bytes(40)) == (2, bytes(40))


def test_available(lib):
    assert lib.nvol_aes_available() == int(lib.aes)


def test_expand(lib):
    rng = random.Random(2)
    for bits in (128, 256):
        for _ in range(10):
            k = rng.randbytes(bits // 8)
            r, rk = _expand(lib, k)
            n = len(_rk(k))
            if not lib.aes:
                assert r == 2 and rk == b"\xAA" * 240 + GUARD, "wrote while unavailable"
                continue
            assert r == 0 and rk[:n] == _rk(k) and rk[n:240] == b"\xAA" * (240 - n), bits


def test_fips197_key_expansion(lib):
    if not lib.aes:
        return _refused(lib)
    for v in _load("aes-fips197.json")["key_expansion"]:
        k = x(v["key"])
        if len(k) == 24:
            continue                    # AES-192 is not offered
        r, rk = _expand(lib, k)
        assert r == 0
        assert ["%08x" % int.from_bytes(rk[4 * i:4 * i + 4], "big") for i in range(len(v["w"]))] == v["w"]


def test_ctr_against_oracle(lib):
    rng = random.Random(3)
    for bits in (128, 256):
        k = rng.randbytes(bits // 8)
        rk = _rk(k)
        for n in LENS:
            for ctr in CTRS:
                ctr = ctr or rng.randbytes(16)
                m = rng.randbytes(n)
                r, out = _ctr(lib, rk, 6 + bits // 32, ctr, m)
                if not lib.aes:
                    assert r == 2 and out == bytes(n), "wrote while unavailable"
                    continue
                assert r == 0 and out == oc.aes_ctr(k, ctr, m), (bits, n, ctr.hex())


def test_ctr_in_place(lib):
    if not lib.aes:
        return _refused(lib)
    rng = random.Random(4)
    k, ctr = rng.randbytes(32), rng.randbytes(16)
    for n in (17, 300, 1031):
        m = rng.randbytes(n)
        assert _ctr(lib, _rk(k), 14, ctr, m, inplace=True) == (0, oc.aes_ctr(k, ctr, m)), n


def test_sp800_38a_ctr(lib):
    if not lib.aes:
        return _refused(lib)
    for v in _load("aes-sp800-38a.json")["ctr"]:
        key, ctr, pt, ct = x(v["key"]), x(v["counter"]), x(v["plaintext"]), x(v["ciphertext"])
        if len(key) == 24:
            continue
        rounds = 6 + len(key) // 4
        assert _ctr(lib, _rk(key), rounds, ctr, pt) == (0, ct), v["source"]
        assert _ctr(lib, _rk(key), rounds, ctr, ct[:37]) == (0, pt[:37]), v["source"]


def test_cavp_kat_through_ctr(lib):
    if not lib.aes:
        return _refused(lib)
    for f in _load("aes-cavp-kat.json")["ecb"]:
        for key, pt, ct in f["key_pt_ct"]:
            key = x(key)
            if len(key) == 24:
                continue
            r, rk = _expand(lib, key)
            assert r == 0
            assert _ctr(lib, rk, 6 + len(key) // 4, x(pt), bytes(16)) == (0, x(ct)), f["source"]


def test_rounds_refused(lib):
    rk = _rk(bytes(16))
    for rounds in (0, 9, 11, 12, 13, 15, 0xFFFFFFFF):
        r, out = _ctr(lib, rk, rounds, bytes(16), bytes(40))
        assert r == 1 and out == bytes(40), rounds
