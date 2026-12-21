"""AEGIS-128L and AEGIS-256 (nvol/kernels/aegis.py): the interpreter, and every native backend
(the `native` fixture) with AES-NI and without it (the test hook's 3), against the oracle
(nvol/oracle_crypto.py aegis128l_seal/open, aegis256_seal/open), the draft's vectors
(draft-irtf-cfrg-aegis-aead-18, both tag lengths, the failing ones refused) and Wycheproof's.

The lengths of the text and of the associated data cross whole and partial blocks (32 bytes for
AEGIS-128L, 16 for AEGIS-256)."""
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
LENS = [0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 256, 257, 1000, 4103]
ADS = [0, 1, 15, 16, 17, 32, 33, 100]
GUARD = bytes([0xEE]) * 16
ALGS = {"aegis128l": (16, oc.aegis128l_seal, oc.aegis128l_open),
        "aegis256": (32, oc.aegis256_seal, oc.aegis256_open)}


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


# ---- the interpreter ----

def test_interpreter():
    mods = build_modules(["aes", "aegis"])
    for mod in mods.values():          # AES-NI on x86_64, ARMv8 AES on aarch64
        rng = random.Random(1)
        for alg, (kl, seal, _) in ALGS.items():
            for n, a, tl in ((0, 0, 16), (1, 0, 32), (31, 5, 16), (32, 32, 32), (77, 40, 16), (130, 17, 32)):
                k, nn, m, ad = rng.randbytes(kl), rng.randbytes(kl), rng.randbytes(n), rng.randbytes(a)
                ct, tag = seal(k, nn, ad, m, tl)
                mem = Memory(m, 0x10000)
                for base, d in ((0x80000, bytes(n)), (0x90000, bytes(32)), (0x100000, ad), (0x200000, k), (0x300000, nn)):
                    mem.add(d, base)
                r = Interpreter(mod, mem, {}).call(f"nvol_{alg}_encrypt", [0x80000, 0x90000, tl, 0x10000, n, 0x100000, a,
                                                                           0x300000, 0x200000])
                assert r == 0 and mem.region(0x80000)[:n] == ct and mem.region(0x90000)[:tl] == tag, (alg, n, a, tl)
                for bad in (0, 1):
                    t = bytes([tag[0] ^ bad]) + tag[1:]
                    mem = Memory(ct, 0x10000)
                    for base, d in ((0x80000, bytes(n)), (0x90000, t), (0x100000, ad), (0x200000, k), (0x300000, nn)):
                        mem.add(d, base)
                    r = Interpreter(mod, mem, {}).call(f"nvol_{alg}_decrypt", [0x80000, 0x10000, n, 0x90000, tl, 0x100000,
                                                                               a, 0x300000, 0x200000])
                    assert (r, mem.region(0x80000)[:n]) == ((1, bytes(n)) if bad else (0, m)), (alg, n, a, tl, bad)
    # without the CPU's AES (cpu_aes false) every function returns 2
    a64 = mods["aarch64"]
    mem = Memory(bytes(64), 0x10000)
    mem.add(bytes(64), 0x20000)
    assert Interpreter(a64, mem, {"aes": False}).call("nvol_aegis256_encrypt", [0x20000, 0x20000, 16, 0x10000, 0, 0x10000, 0,
                                                                    0x10000, 0x10000]) == 2


# ---- native ----

@pytest.fixture(params=list(paths({"aesni": 0, "none": 3}, {"armv8": -1, "none": 3})))
def lib(native, request):
    L = native._lib
    for alg in ALGS:
        f = getattr(L, f"nvol_{alg}_encrypt")
        f.argtypes, f.restype = [P, P, U32, P, SZ, P, SZ, P, P], SZ      # c, tag, taglen, m, mlen, ad, adlen, nonce, key
        f = getattr(L, f"nvol_{alg}_decrypt")
        f.argtypes, f.restype = [P, P, SZ, P, U32, P, SZ, P, P], SZ      # m, c, clen, tag, taglen, ad, adlen, nonce, key
    hook = {"aesni": 0, "none": 3}.get(request.param, -1)
    L.nvol_test_set_avx2(hook)
    L.aes = hook != 3
    yield L
    L.nvol_test_set_avx2(-1)


def _seal(L, alg, key, nonce, ad, m, tl):
    c = ctypes.create_string_buffer(bytes(len(m)) + GUARD, len(m) + 16)
    tag = ctypes.create_string_buffer(bytes(32) + GUARD, 48)
    r = getattr(L, f"nvol_{alg}_encrypt")(c, tag, tl, m, len(m), ad, len(ad), nonce, key)
    assert c.raw[len(m):] == GUARD and tag.raw[32:] == GUARD, "wrote past the end"
    assert tl == 32 or tag.raw[16:32] == bytes(16), "a 16-byte tag wrote 32"
    return r, c.raw[:len(m)], tag.raw[:tl]


def _open(L, alg, key, nonce, ad, c, tag):
    m = ctypes.create_string_buffer(b"\x55" * len(c) + GUARD, len(c) + 16)
    r = getattr(L, f"nvol_{alg}_decrypt")(m, c, len(c), tag, len(tag), ad, len(ad), nonce, key)
    assert m.raw[len(c):] == GUARD, "wrote past the end"
    return r, m.raw[:len(c)]


def _refused(L):
    """Without AES-NI (the test hook's 3) a test has no vector to check: encrypt returns 2 and
    writes nothing (not a skip: verify.sh fails on skips, audit A12)."""
    assert _seal(L, "aegis128l", bytes(16), bytes(16), b"", bytes(40), 16) == (2, bytes(40), bytes(16))


def test_against_oracle(lib):
    rng = random.Random(3)
    for alg, (kl, seal, _) in ALGS.items():
        for n in LENS:
            for tl in (16, 32):
                a = rng.choice(ADS)
                k, nn, m, ad = rng.randbytes(kl), rng.randbytes(kl), rng.randbytes(n), rng.randbytes(a)
                r, c, tag = _seal(lib, alg, k, nn, ad, m, tl)
                if not lib.aes:
                    assert r == 2 and c == bytes(n) and tag == bytes(tl), "wrote while unavailable"
                    assert _open(lib, alg, k, nn, ad, c, tag) == (2, b"\x55" * n)
                    continue
                assert (r, c, tag) == (0, *seal(k, nn, ad, m, tl)), (alg, n, a, tl)
                assert _open(lib, alg, k, nn, ad, c, tag) == (0, m), (alg, n, a, tl)
                for t2, c2 in ((bytes([tag[0] ^ 1]) + tag[1:], c),
                               (tag, c[:-1] + bytes([c[-1] ^ 0x80]) if n else c)):
                    if c2 is c and t2 is tag:
                        continue
                    assert _open(lib, alg, k, nn, ad, c2, t2) == (1, bytes(n)), (alg, n, a, tl)


def test_taglen_refused(lib):
    for alg, (kl, _, _) in ALGS.items():
        for tl in (0, 8, 15, 17, 31, 33):
            r, c, _ = _seal(lib, alg, bytes(kl), bytes(kl), b"", bytes(20), tl)
            assert (r, c) == (1, bytes(20)), (alg, tl)
            assert _open(lib, alg, bytes(kl), bytes(kl), b"", bytes(20), bytes(tl))[0] in (1, 2), (alg, tl)


def test_draft_vectors(lib):
    if not lib.aes:
        return _refused(lib)
    d = _load("aegis-18.json")
    ran = 0
    for alg in ALGS:
        for v in d[alg]["aead"]:
            key, nonce, ad, ct = (x(v[f]) for f in ("key", "nonce", "ad", "ct"))
            msg = x(v.get("msg", ""))              # the failing vectors have none
            for tl, t in ((16, v["tag128"]), (32, v["tag256"])):
                tag = x(t)
                if v["fail"]:
                    assert _open(lib, alg, key, nonce, ad, ct, tag) == (1, bytes(len(ct))), v["source"]
                else:
                    assert _seal(lib, alg, key, nonce, ad, msg, tl) == (0, ct, tag), (v["source"], tl)
                    assert _open(lib, alg, key, nonce, ad, ct, tag) == (0, msg), (v["source"], tl)
                ran += 1
    assert ran >= 20, ran


def test_wycheproof(lib):
    if not lib.aes:
        return _refused(lib)
    ran = 0
    for alg, f in (("aegis128l", "aegis128L_test.json"), ("aegis256", "aegis256_test.json")):
        for g in _load(os.path.join("wycheproof", f))["testGroups"]:
            for t in g["tests"]:
                key, iv, ad, msg, ct, tag = (x(t[k]) for k in ("key", "iv", "aad", "msg", "ct", "tag"))
                if len(tag) not in (16, 32):
                    continue
                if t["result"] == "valid":
                    assert _seal(lib, alg, key, iv, ad, msg, len(tag)) == (0, ct, tag), (alg, t["tcId"])
                    assert _open(lib, alg, key, iv, ad, ct, tag) == (0, msg), (alg, t["tcId"])
                else:
                    assert _open(lib, alg, key, iv, ad, ct, tag) == (1, bytes(len(ct))), (alg, t["tcId"])
                ran += 1
    assert ran > 100, ran


def test_in_place(lib):
    if not lib.aes:
        return _refused(lib)
    rng = random.Random(5)
    for alg, (kl, seal, _) in ALGS.items():
        k, nn = rng.randbytes(kl), rng.randbytes(kl)
        for n in (17, 300, 1031):
            ad, m = rng.randbytes(9), rng.randbytes(n)
            buf = ctypes.create_string_buffer(m, n)
            tag = ctypes.create_string_buffer(32)
            assert getattr(lib, f"nvol_{alg}_encrypt")(buf, tag, 32, buf, n, ad, len(ad), nn, k) == 0
            assert (buf.raw, tag.raw) == seal(k, nn, ad, m, 32), (alg, n)
            assert getattr(lib, f"nvol_{alg}_decrypt")(buf, buf, n, tag, 32, ad, len(ad), nn, k) == 0
            assert buf.raw == m, (alg, n)
