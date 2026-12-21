"""AES-GCM (nvol/kernels/gcm.py): the interpreter, and every native backend (the `native` fixture)
with AES-NI and without it (the test hook's 3), against the oracle (nvol/oracle_crypto.py
aes_gcm_seal, aes_gcm_open), CAVP's GCM vectors (96-bit IVs; a shorter tag is the prefix of
NVOL's 16 bytes) and Wycheproof's 96-bit-IV groups.

The lengths of the text and of the associated data cross the 8-block (128-byte) GHASH step,
single blocks and a partial last block."""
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
STATE = 512
LENS = [0, 1, 15, 16, 17, 31, 32, 127, 128, 129, 143, 144, 255, 256, 257, 1000, 1024, 4103]
ADS = [0, 1, 13, 16, 20, 128, 129, 300]
GUARD = bytes([0xEE]) * 16


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


# ---- the interpreter ----

def test_interpreter():
    mods = build_modules(["aes", "gcm"])
    for mod in mods.values():          # AES-NI on x86_64, ARMv8 AES on aarch64
        rng = random.Random(1)
        for bits in (128, 256):
            k = rng.randbytes(bits // 8)
            mem = Memory(k, 0x10000)
            mem.add(bytes(STATE), 0x20000)
            assert Interpreter(mod, mem, {}).call(f"nvol_aes{bits}gcm_init", [0x20000, 0x10000]) == 0
            st = mem.region(0x20000)
            for n, a in ((0, 0), (15, 20), (129, 1), (300, 129)):
                iv, m, ad = rng.randbytes(12), rng.randbytes(n), rng.randbytes(a)
                ct, tag = oc.aes_gcm_seal(k, iv, ad, m)
                mem = Memory(m, 0x10000)
                for base, d in ((0x80000, bytes(n)), (0x90000, bytes(16)), (0x100000, ad),
                                (0x200000, st), (0x300000, iv)):
                    mem.add(d, base)
                r = Interpreter(mod, mem, {}).call(f"nvol_aes{bits}gcm_encrypt", [
                    0x80000, 0x90000, 0x10000, n, 0x100000, a, 0x300000, 0x200000])
                assert r == 0 and mem.region(0x80000)[:n] == ct and mem.region(0x90000) == tag, (bits, n, a)
                for bad in (0, 1):
                    t = bytes([tag[0] ^ bad]) + tag[1:]
                    mem = Memory(ct, 0x10000)
                    for base, d in ((0x80000, bytes(n)), (0x90000, t), (0x100000, ad),
                                    (0x200000, st), (0x300000, iv)):
                        mem.add(d, base)
                    r = Interpreter(mod, mem, {}).call(f"nvol_aes{bits}gcm_decrypt", [
                        0x80000, 0x10000, n, 0x90000, 0x100000, a, 0x300000, 0x200000])
                    assert (r, mem.region(0x80000)[:n]) == ((1, bytes(n)) if bad else (0, m)), (bits, n, a, bad)
    # without the CPU's AES (cpu_aes false) every function returns 2
    a64 = mods["aarch64"]
    mem = Memory(bytes(32), 0x10000)
    mem.add(bytes(STATE), 0x20000)
    assert Interpreter(a64, mem, {"aes": False}).call("nvol_aes256gcm_init", [0x20000, 0x10000]) == 2


# ---- native ----

@pytest.fixture(params=list(paths({"aesni": 0, "none": 3}, {"armv8": -1, "none": 3})))
def lib(native, request):
    L = native._lib
    for bits in (128, 256):
        f = getattr(L, f"nvol_aes{bits}gcm_init")
        f.argtypes, f.restype = [P, P], SZ
        f = getattr(L, f"nvol_aes{bits}gcm_encrypt")
        f.argtypes, f.restype = [P, P, P, SZ, P, SZ, P, P], SZ        # c, tag, m, mlen, ad, adlen, iv, st
        f = getattr(L, f"nvol_aes{bits}gcm_decrypt")
        f.argtypes, f.restype = [P, P, SZ, P, P, SZ, P, P], SZ        # m, c, clen, tag, ad, adlen, iv, st
        f = getattr(L, f"nvol_aes{bits}gcm_verify")
        f.argtypes, f.restype = [P, P, SZ, P, SZ, P, P], U32
    hook = {"aesni": 0, "none": 3}.get(request.param, -1)
    L.nvol_test_set_avx2(hook)
    L.aes = hook != 3
    yield L
    L.nvol_test_set_avx2(-1)


def _init(L, key):
    st = ctypes.create_string_buffer(b"\xAA" * STATE + GUARD, STATE + 16)
    r = getattr(L, f"nvol_aes{len(key) * 8}gcm_init")(st, key)
    return r, st


def _seal(L, bits, st, iv, ad, m):
    c = ctypes.create_string_buffer(bytes(len(m)) + GUARD, len(m) + 16)
    tag = ctypes.create_string_buffer(bytes(16) + GUARD, 32)
    r = getattr(L, f"nvol_aes{bits}gcm_encrypt")(c, tag, m, len(m), ad, len(ad), iv, st)
    assert c.raw[len(m):] == GUARD and tag.raw[16:] == GUARD, "wrote past the end"
    return r, c.raw[:len(m)], tag.raw[:16]


def _open(L, bits, st, iv, ad, c, tag):
    m = ctypes.create_string_buffer(b"\x55" * len(c) + GUARD, len(c) + 16)
    r = getattr(L, f"nvol_aes{bits}gcm_decrypt")(m, c, len(c), tag, ad, len(ad), iv, st)
    v = getattr(L, f"nvol_aes{bits}gcm_verify")(tag, c, len(c), ad, len(ad), iv, st)
    assert m.raw[len(c):] == GUARD, "wrote past the end"
    return r, m.raw[:len(c)], v


def _refused(lib):
    """Without AES-NI (the test hook's 3) a test has no vector to check: encrypt returns 2 and
    writes nothing (not a skip: verify.sh fails on skips, audit A12)."""
    assert _seal(lib, 128, ctypes.create_string_buffer(STATE), bytes(12), b"", bytes(40)) == (2, bytes(40), bytes(16))


def test_init(lib):
    rng = random.Random(2)
    for bits in (128, 256):
        r, st = _init(lib, rng.randbytes(bits // 8))
        if not lib.aes:
            assert r == 2 and st.raw == b"\xAA" * STATE + GUARD, "wrote while unavailable"
        else:
            assert r == 0 and st.raw[STATE:] == GUARD


def test_against_oracle(lib):
    rng = random.Random(3)
    for bits in (128, 256):
        k = rng.randbytes(bits // 8)
        r, st = _init(lib, k)
        for n in LENS:
            a = rng.choice(ADS)
            iv, m, ad = rng.randbytes(12), rng.randbytes(n), rng.randbytes(a)
            r, c, tag = _seal(lib, bits, st, iv, ad, m)
            if not lib.aes:
                assert r == 2 and c == bytes(n) and tag == bytes(16), "wrote while unavailable"
                ro, mo, v = _open(lib, bits, st, iv, ad, c, tag)
                assert ro == 2 and v == 2 and mo == b"\x55" * n
                continue
            want_c, want_t = oc.aes_gcm_seal(k, iv, ad, m)
            assert (r, c, tag) == (0, want_c, want_t), (bits, n, a)
            assert _open(lib, bits, st, iv, ad, c, tag) == (0, m, 1), (bits, n, a)
            # a changed tag, ciphertext or ad: refused, the output all zeros
            for t2, c2, a2 in ((bytes([tag[0] ^ 1]) + tag[1:], c, ad),
                               (tag, c[:-1] + bytes([c[-1] ^ 0x80]) if n else c, ad if n else ad + b"!")):
                assert _open(lib, bits, st, iv, a2, c2, t2) == (1, bytes(n), 0), (bits, n, a)


def test_ad_lengths(lib):
    """Associated data alone (an empty text: GMAC) at every length to 300."""
    if not lib.aes:
        return _refused(lib)
    rng = random.Random(4)
    k = rng.randbytes(16)
    _, st = _init(lib, k)
    for a in range(0, 300, 7):
        iv, ad = rng.randbytes(12), rng.randbytes(a)
        assert _seal(lib, 128, st, iv, ad, b"") == (0, b"", oc.aes_gcm_seal(k, iv, ad, b"")[1]), a


def test_cavp(lib):
    if not lib.aes:
        return _refused(lib)
    d = _load("aes-cavp-gcm.json")
    ran = 0
    for v in d["seal"]:
        key, iv = x(v["key"]), x(v["iv"])
        if len(key) == 24 or len(iv) != 12:
            continue                    # AES-192 is not offered; IVs other than 96 bits neither
        bits = len(key) * 8
        _, st = _init(lib, key)
        r, c, tag = _seal(lib, bits, st, iv, x(v["aad"]), x(v["pt"]))
        assert r == 0 and c == x(v["ct"]) and tag[:len(v["tag"]) // 2] == x(v["tag"]), v["source"]
        ran += 1
    for v in d["fail"]:
        key, iv, tag = x(v["key"]), x(v["iv"]), x(v["tag"])
        if len(key) == 24 or len(iv) != 12 or len(tag) != 16:
            continue
        bits = len(key) * 8
        _, st = _init(lib, key)
        c = x(v["ct"])
        assert _open(lib, bits, st, iv, x(v["aad"]), c, tag) == (1, bytes(len(c)), 0), v["source"]
        ran += 1
    assert ran > 100, ran


def test_wycheproof(lib):
    if not lib.aes:
        return _refused(lib)
    d = _load(os.path.join("wycheproof", "aes_gcm_test.json"))
    ran = 0
    for g in d["testGroups"]:
        if g["ivSize"] != 96 or g["keySize"] == 192 or g["tagSize"] != 128:
            continue
        for t in g["tests"]:
            key, iv, ad, msg, ct, tag = (x(t[k]) for k in ("key", "iv", "aad", "msg", "ct", "tag"))
            bits = len(key) * 8
            _, st = _init(lib, key)
            if t["result"] == "valid":
                assert _seal(lib, bits, st, iv, ad, msg) == (0, ct, tag), t["tcId"]
                assert _open(lib, bits, st, iv, ad, ct, tag) == (0, msg, 1), t["tcId"]
            else:
                assert _open(lib, bits, st, iv, ad, ct, tag) == (1, bytes(len(ct)), 0), t["tcId"]
            ran += 1
    assert ran > 100, ran


def test_in_place(lib):
    if not lib.aes:
        return _refused(lib)
    rng = random.Random(5)
    k = rng.randbytes(32)
    _, st = _init(lib, k)
    for n in (17, 300, 1031):
        iv, ad, m = rng.randbytes(12), rng.randbytes(9), rng.randbytes(n)
        buf = ctypes.create_string_buffer(m, n)
        tag = ctypes.create_string_buffer(16)
        assert lib.nvol_aes256gcm_encrypt(buf, tag, buf, n, ad, len(ad), iv, st) == 0
        assert (buf.raw, tag.raw) == oc.aes_gcm_seal(k, iv, ad, m), n
        assert lib.nvol_aes256gcm_decrypt(buf, buf, n, tag, ad, len(ad), iv, st) == 0
        assert buf.raw == m, n
