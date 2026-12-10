"""ChaCha20-Poly1305 and XChaCha20-Poly1305 (nvol/kernels/aead.py): the interpreter, and every
native backend (the C, NASM, MASM and GNU as) on every forced path, against the oracle
(nvol/oracle_crypto.py), RFC 8439's vectors (2.8.2, A.5), the XChaCha draft's (A.3.1) and C2SP
Wycheproof's (chacha20_poly1305_test.json, xchacha20_poly1305_test.json: every group with the
API's nonce size; the others name nonce sizes these functions do not take).

For each case: encrypt gives the oracle's ciphertext and tag; verify says 1; decrypt gives the
plaintext back and 0. With the tag, the ciphertext or the associated data changed (one bit),
verify says 0 and decrypt 1 with the output all zeros. The lengths cross Poly1305's AVX2
threshold (256 bytes) and steps, ChaCha's 64-byte blocks and 512-byte AVX2 steps, and pad16."""
import ctypes
import json
import os
import random

import pytest

from conftest import paths
from nvol import oracle_crypto as oc
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

P = ctypes.c_void_p
SZ = ctypes.c_size_t
PATHS = paths({"sse2": 3, "ssse3": 0, "avx2": 1})
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
LENS = [0, 1, 15, 16, 17, 63, 64, 65, 255, 256, 257, 319, 511, 512, 513, 1023, 1024, 1025, 4103]
ADLENS = [0, 1, 12, 16, 17, 255, 300]
x = bytes.fromhex
PRE = {False: "nvol_chacha20_poly1305_ietf_", True: "nvol_xchacha20_poly1305_ietf_"}


def _load(*name):
    with open(os.path.join(DATA, *name), encoding="utf-8") as f:
        return json.load(f)


def _seal(xf, key, nonce, ad, m):
    f = oc.aead_xchacha20_poly1305_seal if xf else oc.aead_chacha20_poly1305_seal
    return f(key, nonce, ad, m)


def _cases(seed):
    rng = random.Random(seed)
    out = []
    for i, n in enumerate(LENS):
        for xf in (False, True):
            key, m = rng.randbytes(32), rng.randbytes(n)
            ad = rng.randbytes(ADLENS[(i + xf) % len(ADLENS)])
            nonce = rng.randbytes(24 if xf else 12)
            out.append((xf, key, nonce, ad, m))
    return out


# ---- the interpreter ----

@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["chacha", "poly1305", "aead"])[arch]
    for xf, key, nonce, ad, m in _cases(1)[:12:3]:
        n, na = len(m), len(ad)
        c_want, t_want = _seal(xf, key, nonce, ad, m)
        mem = Memory(m + bytes(8), 0x10000)
        mem.add(ad + bytes(8), 0x20000)
        mem.add(nonce, 0x30000)
        mem.add(key, 0x40000)
        mem.add(bytes(n + 8), 0x50000)
        mem.add(bytes(16), 0x60000)
        mem.add(bytes(n + 8), 0x70000)
        it = Interpreter(mod, mem, {})
        assert it.call(PRE[xf] + "encrypt", [0x50000, 0x60000, 0x10000, n, 0x20000, na, 0x30000, 0x40000]) == 0
        assert mem.region(0x50000)[:n] == c_want and mem.region(0x60000)[:16] == t_want, (arch, xf, n)
        assert it.call(PRE[xf] + "verify", [0x60000, 0x50000, n, 0x20000, na, 0x30000, 0x40000]) == 1
        assert it.call(PRE[xf] + "decrypt", [0x70000, 0x50000, n, 0x60000, 0x20000, na, 0x30000, 0x40000]) == 0
        assert mem.region(0x70000)[:n] == m


@pytest.mark.parametrize("avx2", [True, False])
def test_interpreter_long(avx2):
    """Lengths that reach the AVX2 cores' two-block path ((n & 511) >= 64) and their AVX2
    Poly1305 (256 bytes and up), under the UB-checking interpreter (audit A21)."""
    mod = build_modules(["chacha", "poly1305", "aead"])["x86_64"]
    rng = random.Random(9)
    for n, xf in ((64, False), (300, True), (577, False)):
        key, m, ad = rng.randbytes(32), rng.randbytes(n), rng.randbytes(13)
        nonce = rng.randbytes(24 if xf else 12)
        c_want, t_want = _seal(xf, key, nonce, ad, m)
        mem = Memory(m + bytes(8), 0x10000)
        mem.add(ad + bytes(8), 0x20000)
        mem.add(nonce, 0x30000)
        mem.add(key, 0x40000)
        mem.add(bytes(n + 8), 0x50000)
        mem.add(bytes(16), 0x60000)
        mem.add(bytes(n + 8), 0x70000)
        it = Interpreter(mod, mem, {"avx2": avx2, "ssse3": True})
        assert it.call(PRE[xf] + "encrypt", [0x50000, 0x60000, 0x10000, n, 0x20000, 13, 0x30000, 0x40000]) == 0
        assert mem.region(0x50000)[:n] == c_want and mem.region(0x60000)[:16] == t_want, (avx2, xf, n)
        assert it.call(PRE[xf] + "decrypt", [0x70000, 0x50000, n, 0x60000, 0x20000, 13, 0x30000, 0x40000]) == 0
        assert mem.region(0x70000)[:n] == m


# ---- native ----

@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for xf in (False, True):
        f = getattr(L, PRE[xf] + "encrypt")
        f.argtypes, f.restype = [P, P, P, SZ, P, SZ, P, P], SZ
        f = getattr(L, PRE[xf] + "decrypt")
        f.argtypes, f.restype = [P, P, SZ, P, P, SZ, P, P], ctypes.c_uint32
        f = getattr(L, PRE[xf] + "verify")
        f.argtypes, f.restype = [P, P, SZ, P, SZ, P, P], ctypes.c_uint32
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 16


def _buf(b, extra=0):
    return ctypes.create_string_buffer(b + bytes(extra), max(1, len(b) + extra))


def test_ietf_limit_refused(lib):
    """Audit A5: ChaCha20-Poly1305 refuses a message over RFC 8439's 2^38 - 64 bytes (its
    32-bit counter would wrap onto block 0, the Poly1305 key) before reading any of it:
    encrypt and decrypt return 1 with nothing written, verify returns 0. XChaCha20-Poly1305 has
    no such limit (its counter carries into word 13)."""
    over = 64 * ((1 << 32) - 1) + 1
    k, n12 = _buf(bytes(range(32))), _buf(bytes(12))
    out, tag, src = _buf(GUARD * 4), _buf(GUARD), _buf(bytes(64))
    assert getattr(lib, PRE[False] + "encrypt")(out, tag, src, over, src, 0, n12, k) == 1
    assert getattr(lib, PRE[False] + "decrypt")(out, src, over, src, src, 0, n12, k) == 1
    assert getattr(lib, PRE[False] + "verify")(src, src, over, src, 0, n12, k) == 0
    assert out.raw[:64] == GUARD * 4 and tag.raw[:16] == GUARD, "wrote on a refusal"


def _encrypt(L, xf, key, nonce, ad, m):
    """(c, tag); the bytes after c and after the tag stay untouched."""
    c = _buf(bytes(len(m)) + GUARD)
    tag = _buf(bytes(16) + GUARD)
    assert getattr(L, PRE[xf] + "encrypt")(c, tag, _buf(m), len(m), _buf(ad), len(ad), _buf(nonce), _buf(key)) == 0
    assert c.raw[len(m):len(m) + 16] == GUARD and tag.raw[16:32] == GUARD, "wrote past the end"
    return c.raw[:len(m)], tag.raw[:16]


def _decrypt(L, xf, key, nonce, ad, c, tag):
    """(result, output, verify's answer); the output starts as 0xAA bytes."""
    out = _buf(b"\xAA" * len(c) + GUARD)
    res = getattr(L, PRE[xf] + "decrypt")(out, _buf(c), len(c), _buf(tag), _buf(ad), len(ad), _buf(nonce), _buf(key))
    assert out.raw[len(c):len(c) + 16] == GUARD, "wrote past the end"
    ver = getattr(L, PRE[xf] + "verify")(_buf(tag), _buf(c), len(c), _buf(ad), len(ad), _buf(nonce), _buf(key))
    return res, out.raw[:len(c)], ver


def _flip(b, i):
    return b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]


def test_against_oracle(lib):
    for xf, key, nonce, ad, m in _cases(3):
        c, tag = _encrypt(lib, xf, key, nonce, ad, m)
        assert (c, tag) == _seal(xf, key, nonce, ad, m), (xf, len(m), len(ad))
        assert _decrypt(lib, xf, key, nonce, ad, c, tag) == (0, m, 1), (xf, len(m), len(ad))


def test_forgeries(lib):
    """One bit changed in the tag, the ciphertext or the ad: refused, no plaintext out."""
    for xf, key, nonce, ad, m in _cases(4)[::2]:
        c, tag = _encrypt(lib, xf, key, nonce, ad, m)
        bad = [(c, _flip(tag, 0)), (c, _flip(tag, 15))]
        if c:
            bad.append((_flip(c, len(c) - 1), tag))
        for c2, t2 in bad:
            assert _decrypt(lib, xf, key, nonce, ad, c2, t2) == (1, bytes(len(c2)), 0), (xf, len(m))
        if ad:
            assert _decrypt(lib, xf, key, nonce, _flip(ad, 0), c, tag) == (1, bytes(len(c)), 0)


def test_in_place(lib):
    """c = m in one buffer, and back."""
    rng = random.Random(5)
    for n in (0, 17, 300, 1025):
        for xf in (False, True):
            key, nonce, ad = rng.randbytes(32), rng.randbytes(24 if xf else 12), rng.randbytes(9)
            m = rng.randbytes(n)
            buf, tag = _buf(m), _buf(bytes(16))
            getattr(lib, PRE[xf] + "encrypt")(buf, tag, buf, n, _buf(ad), len(ad), _buf(nonce), _buf(key))
            assert (buf.raw[:n], tag.raw[:16]) == _seal(xf, key, nonce, ad, m)
            assert getattr(lib, PRE[xf] + "decrypt")(buf, buf, n, tag, _buf(ad), len(ad), _buf(nonce), _buf(key)) == 0
            assert buf.raw[:n] == m


def test_vectors(lib):
    for v in _load("rfc8439.json")["aead"]:
        key, nonce, ad, m = x(v["key"]), x(v["nonce"]), x(v["aad"]), x(v["plaintext"])
        assert _encrypt(lib, False, key, nonce, ad, m) == (x(v["ciphertext"]), x(v["tag"])), v["source"]
    for v in _load("xchacha-03.json")["xaead"]:
        key, nonce, ad, m = x(v["key"]), x(v["nonce"]), x(v["aad"]), x(v["plaintext"])
        assert _encrypt(lib, True, key, nonce, ad, m) == (x(v["ciphertext"]), x(v["tag"])), v["source"]


@pytest.mark.parametrize("xf,name", [(False, "chacha20_poly1305_test.json"),
                                     (True, "xchacha20_poly1305_test.json")])
def test_wycheproof(lib, xf, name):
    w = _load("wycheproof", name)
    want_iv = 192 if xf else 96
    ran = 0
    for g in w["testGroups"]:
        if g["ivSize"] != want_iv or g["tagSize"] != 128:
            continue
        for t in g["tests"]:
            key, iv, ad, m, c, tag = (x(t[k]) for k in ("key", "iv", "aad", "msg", "ct", "tag"))
            res, out, ver = _decrypt(lib, xf, key, iv, ad, c, tag)
            if t["result"] == "valid":
                assert (res, out, ver) == (0, m, 1), t["tcId"]
                assert _encrypt(lib, xf, key, iv, ad, m) == (c, tag), t["tcId"]
            else:
                assert (res, out, ver) == (1, bytes(len(c)), 0), t["tcId"]
            ran += 1
    assert ran > 100, ran
