"""XSalsa20-Poly1305, crypto_secretbox (nvol/kernels/secretbox.py): the interpreter, and every
native backend (the `native` fixture) on the scalar and AVX2 MACs (the test hook; NEON's
scalar MAC on aarch64), against the oracle (nvol/oracle_crypto.py secretbox_seal and
secretbox_open) and NaCl's vector.

The lengths cross the 32 bytes block 0 encrypts, Poly1305's 16-byte blocks and its AVX2
threshold (256 bytes), and the Salsa20 cores' steps (256 and 512 bytes)."""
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
PATHS = paths({"scalar": 0, "avx2": 1})
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
LENS = [0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 95, 96, 97, 255, 256, 257, 288, 289, 480, 511, 512,
        543, 544, 545,         # 32 + SHORT: the inline tail against the core
        1023, 1031, 2049]
x = bytes.fromhex
FAMILIES = ["ct", "chacha", "poly1305", "salsa", "secretbox"]


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(FAMILIES)[arch]
    rng = random.Random(1)
    for n in LENS[::4]:
        k, nn, m = rng.randbytes(32), rng.randbytes(24), rng.randbytes(n)
        c, tag = oc.secretbox_seal(k, nn, m)
        mem = Memory(m, 0x10000)
        for base, data in ((0x80000, bytes(n)), (0x90000, bytes(16)), (0x200000, k), (0x201000, nn)):
            mem.add(data, base)
        assert Interpreter(mod, mem, {}).call(
            "nvol_secretbox_detached", [0x80000, 0x90000, 0x10000, n, 0x201000, 0x200000]) == 0
        assert mem.region(0x80000)[:n] == c and mem.region(0x90000) == tag, (arch, n)
        for good in (True, False):
            t = tag if good else bytes([tag[0] ^ 1]) + tag[1:]
            mem = Memory(c, 0x10000)
            for base, data in ((0x80000, b"\xAA" * n), (0x90000, t), (0x200000, k), (0x201000, nn)):
                mem.add(data, base)
            r = Interpreter(mod, mem, {}).call(
                "nvol_secretbox_open_detached", [0x80000, 0x10000, 0x90000, n, 0x201000, 0x200000])
            assert r == (0 if good else 1), (arch, n, good)
            assert mem.region(0x80000)[:n] == (m if good else bytes(n)), (arch, n, good)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    L.nvol_secretbox_detached.argtypes = [P, P, P, SZ, P, P]
    L.nvol_secretbox_detached.restype = SZ
    L.nvol_secretbox_open_detached.argtypes = [P, P, P, SZ, P, P]
    L.nvol_secretbox_open_detached.restype = ctypes.c_uint32
    L.nvol_secretbox_verify.argtypes = [P, P, SZ, P, P]
    L.nvol_secretbox_verify.restype = ctypes.c_uint32
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 16


def _seal(L, k, nn, m, inplace=False):
    src = ctypes.create_string_buffer(m + GUARD, len(m) + 16)
    dst = src if inplace else ctypes.create_string_buffer(bytes(len(m)) + GUARD, len(m) + 16)
    tag = ctypes.create_string_buffer(16)
    assert L.nvol_secretbox_detached(dst, tag, src, len(m), nn, k) == 0
    assert dst.raw[len(m):len(m) + 16] == GUARD, (len(m), "wrote past mlen")
    return dst.raw[:len(m)], tag.raw


def _open(L, k, nn, c, tag, inplace=False):
    src = ctypes.create_string_buffer(c + GUARD, len(c) + 16)
    dst = src if inplace else ctypes.create_string_buffer(b"\xAA" * len(c) + GUARD, len(c) + 16)
    r = L.nvol_secretbox_open_detached(dst, src, tag, len(c), nn, k)
    assert dst.raw[len(c):len(c) + 16] == GUARD, (len(c), "wrote past clen")
    return r, dst.raw[:len(c)]


def test_against_oracle(lib):
    rng = random.Random(3)
    for n in LENS:
        k, nn, m = rng.randbytes(32), rng.randbytes(24), rng.randbytes(n)
        c, tag = oc.secretbox_seal(k, nn, m)
        assert _seal(lib, k, nn, m) == (c, tag), n
        assert _open(lib, k, nn, c, tag) == (0, m), n
        assert lib.nvol_secretbox_verify(tag, c, n, nn, k) == 1, n


def test_in_place(lib):
    rng = random.Random(4)
    for n in LENS[::3]:
        k, nn, m = rng.randbytes(32), rng.randbytes(24), rng.randbytes(n)
        c, tag = oc.secretbox_seal(k, nn, m)
        assert _seal(lib, k, nn, m, inplace=True) == (c, tag), n
        assert _open(lib, k, nn, c, tag, inplace=True) == (0, m), n


def test_tampered_refused(lib):
    """A changed tag, ciphertext byte, nonce or key: open returns 1 and zeros, verify 0."""
    rng = random.Random(5)
    for n in (0, 1, 33, 300, 1031):
        k, nn, m = rng.randbytes(32), rng.randbytes(24), rng.randbytes(n)
        c, tag = oc.secretbox_seal(k, nn, m)
        bad = [(c, bytes([tag[0] ^ 1]) + tag[1:], nn, k), (c, tag[:15] + bytes([tag[15] ^ 0x80]), nn, k),
               (c, tag, bytes([nn[0] ^ 1]) + nn[1:], k), (c, tag, nn, bytes([k[31] ^ 1]) + k[:31])]
        if n:
            i = rng.randrange(n)
            bad.append((c[:i] + bytes([c[i] ^ 4]) + c[i + 1:], tag, nn, k))
        for cc, tt, n2, k2 in bad:
            assert _open(lib, k2, n2, cc, tt) == (1, bytes(n)), n
            assert lib.nvol_secretbox_verify(tt, cc, n, n2, k2) == 0, n


def test_nacl_vector(lib):
    with open(os.path.join(DATA, "chacha-family.json"), encoding="utf-8") as f:
        for v in json.load(f)["nacl"]["secretbox"]:
            k, nn, m = x(v["key"]), x(v["nonce"]), x(v["msg"])
            assert _seal(lib, k, nn, m) == (x(v["ciphertext"]), x(v["tag"])), v["source"]
            assert _open(lib, k, nn, x(v["ciphertext"]), x(v["tag"])) == (0, m), v["source"]
