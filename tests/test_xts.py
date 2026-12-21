"""AES-XTS (nvol/kernels/xts.py): the interpreter, and every native backend (the `native` fixture)
with AES-NI and without it (the test hook's 3: no AES-NI, so the bitsliced constant-time
fallback of nvol/kernels/aes_ct.py), against the oracle (nvol/oracle_crypto.py
xts_encrypt, xts_decrypt), CAVP's XTSGen vectors (whole bytes) and Wycheproof's.

The lengths cross the 8-block (128-byte) step, single blocks and ciphertext stealing (every
tail length 1-15), in place too."""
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
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
x = bytes.fromhex
STATE = 768
LENS = [16, 17, 31, 32, 33, 47, 127, 128, 129, 143, 144, 145, 255, 256, 257, 1000, 1024, 4103]
GUARD = bytes([0xEE]) * 16


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def _key(rng, bits):
    """key 1 || key 2, the halves different (the oracle refuses equal halves)."""
    while True:
        k = rng.randbytes(bits // 4)
        if k[:len(k) // 2] != k[len(k) // 2:]:
            return k


# ---- the interpreter ----

def test_interpreter():
    mods = build_modules(["aes", "xts"])
    for mod in mods.values():          # AES-NI on x86_64, ARMv8 AES on aarch64
        rng = random.Random(1)
        for bits in (128, 256):
            k = _key(rng, bits)
            mem = Memory(k, 0x10000)
            mem.add(bytes(STATE), 0x20000)
            assert Interpreter(mod, mem, {}).call(f"nvol_aes{bits}xts_init", [0x20000, 0x10000]) == 0
            st = mem.region(0x20000)
            for n in (16, 17, 31, 129, 150):
                tw, m = rng.randbytes(16), rng.randbytes(n)
                for dec, f in ((0, oc.xts_encrypt), (1, oc.xts_decrypt)):
                    mem = Memory(m, 0x10000)
                    for base, d in ((0x80000, bytes(n)), (0x200000, st), (0x300000, tw)):
                        mem.add(d, base)
                    op = "decrypt" if dec else "encrypt"
                    r = Interpreter(mod, mem, {}).call(f"nvol_aes{bits}xts_{op}", [0x80000, 0x10000, n, 0x300000, 0x200000])
                    assert r == 0 and mem.region(0x80000)[:n] == f(k, tw, m), (bits, n, op)
    # without the CPU's AES (cpu_aes false) the same functions run the bitsliced fallback
    rng = random.Random(9)
    for mod in mods.values():
        for bits in (128, 256):
            for n, dec in ((16, 0), (75, 0), (75, 1), (150, 1)):
                k, tw, m = _key(rng, bits), rng.randbytes(16), rng.randbytes(n)
                f = oc.xts_decrypt if dec else oc.xts_encrypt
                mem = Memory(k, 0x10000)
                for base, d in ((0x20000, bytes(STATE)), (0x80000, bytes(n)), (0x300000, tw), (0x400000, m)):
                    mem.add(d, base)
                assert Interpreter(mod, mem, {"aes": False}).call(f"nvol_aes{bits}xts_init", [0x20000, 0x10000]) == 0
                op = "decrypt" if dec else "encrypt"
                r = Interpreter(mod, mem, {"aes": False}).call(f"nvol_aes{bits}xts_{op}",
                                                               [0x80000, 0x400000, n, 0x300000, 0x20000])
                assert r == 0 and mem.region(0x80000)[:n] == f(k, tw, m), (bits, n, op)


# ---- native ----

@pytest.fixture(params=list(paths({"aesni": 0, "none": 3}, {"armv8": -1, "none": 3})))
def lib(native, request):
    L = native._lib
    for bits in (128, 256):
        f = getattr(L, f"nvol_aes{bits}xts_init")
        f.argtypes, f.restype = [P, P], SZ
        for op in ("encrypt", "decrypt"):
            f = getattr(L, f"nvol_aes{bits}xts_{op}")
            f.argtypes, f.restype = [P, P, SZ, P, P], SZ
    hook = {"aesni": 0, "none": 3}.get(request.param, -1)
    L.nvol_test_set_avx2(hook)
    yield L
    L.nvol_test_set_avx2(-1)


def _init(L, key):
    st = ctypes.create_string_buffer(b"\xAA" * STATE + GUARD, STATE + 16)
    r = getattr(L, f"nvol_aes{len(key) * 4}xts_init")(st, key)
    return r, st


def _run(L, bits, st, op, tweak, data, inplace=False):
    src = ctypes.create_string_buffer(data + GUARD, len(data) + 16)
    dst = src if inplace else ctypes.create_string_buffer(bytes(len(data)) + GUARD, len(data) + 16)
    r = getattr(L, f"nvol_aes{bits}xts_{op}")(dst, src, len(data), tweak, st)
    assert dst.raw[len(data):] == GUARD, "wrote past len"
    return r, dst.raw[:len(data)]


def test_init(lib):
    rng = random.Random(2)
    for bits in (128, 256):
        r, st = _init(lib, _key(rng, bits))
        assert r == 0 and st.raw[STATE:] == GUARD


def test_against_oracle(lib):
    rng = random.Random(3)
    for bits in (128, 256):
        k = _key(rng, bits)
        _, st = _init(lib, k)
        for n in LENS:
            tw, m = rng.randbytes(16), rng.randbytes(n)
            r, c = _run(lib, bits, st, "encrypt", tw, m)
            assert (r, c) == (0, oc.xts_encrypt(k, tw, m)), (bits, n)
            assert _run(lib, bits, st, "decrypt", tw, c) == (0, m), (bits, n)


def test_every_tail(lib):
    rng = random.Random(4)
    k = _key(rng, 256)
    _, st = _init(lib, k)
    for base in (16, 128, 256):
        for t in range(16):
            tw, m = rng.randbytes(16), rng.randbytes(base + t)
            c = oc.xts_encrypt(k, tw, m)
            assert _run(lib, 256, st, "encrypt", tw, m, inplace=True) == (0, c), (base, t)
            assert _run(lib, 256, st, "decrypt", tw, c, inplace=True) == (0, m), (base, t)


def test_lengths_refused(lib):
    _, st = _init(lib, bytes(range(32)))
    for n in (0, 1, 15):
        for op in ("encrypt", "decrypt"):
            assert _run(lib, 128, st, op, bytes(16), bytes(n)) == (1, bytes(n)), (n, op)


def test_cavp(lib):
    ran = 0
    for v in _load("aes-cavp-xts.json")["xts"]:      # whole bytes only (see its skipped_bit_lengths)
        key, pt, ct = x(v["key"]), x(v["pt"]), x(v["ct"])
        tw = x(v["tweak"]) if "tweak" in v else oc.xts_tweak(v["data_unit"])
        bits = len(key) * 4
        _, st = _init(lib, key)
        assert _run(lib, bits, st, "encrypt", tw, pt) == (0, ct), v["source"]
        assert _run(lib, bits, st, "decrypt", tw, ct) == (0, pt), v["source"]
        ran += 1
    assert ran > 100, ran


def test_wycheproof(lib):
    d = _load(os.path.join("wycheproof", "aes_xts_test.json"))
    ran = 0
    for g in d["testGroups"]:
        if g["keySize"] not in (256, 512):
            continue
        for t in g["tests"]:
            key, iv, msg, ct = (x(t[k]) for k in ("key", "iv", "msg", "ct"))
            if t["result"] != "valid" or len(msg) < 16:
                continue
            tw = iv + bytes(16 - len(iv))         # the tweak zero-extended (test_oracle_wycheproof)
            bits = len(key) * 4
            _, st = _init(lib, key)
            assert _run(lib, bits, st, "encrypt", tw, msg) == (0, ct), t["tcId"]
            assert _run(lib, bits, st, "decrypt", tw, ct) == (0, msg), t["tcId"]
            ran += 1
    assert ran == 82, ran
