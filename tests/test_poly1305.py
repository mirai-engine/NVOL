"""Poly1305 (nvol/kernels/poly1305.py): the interpreter, and every native backend (the C, NASM,
MASM and GNU as, the `native` fixture) on every forced path, against the oracle
(nvol/oracle_crypto.py poly1305), RFC 8439's vectors (2.5.2 and appendix A.3, with its carry
and reduction edge cases) and edge values of the key and the message (all ones: the largest r,
s and h; h landing in [p, 2^130) before the final reduction). The lengths cross the AVX2 path's
threshold (256 bytes), its 64-byte steps and the scalar blocks after them.

The one-shot form and the incremental one (init, blocks, finish) run the same cases; the
incremental one also with the message split at every 16-byte boundary."""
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
U32 = ctypes.c_uint32
PATHS = paths({"sse2": 3, "ssse3": 0, "avx2": 1})
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
LENS = [0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 192, 255, 256, 257, 271, 319,
        320, 321, 336, 383, 384, 400, 447, 448, 449, 511, 512, 513, 1023, 1024, 1025, 2047, 2064,
        4103]
x = bytes.fromhex


def _rfc():
    with open(os.path.join(DATA, "rfc8439.json"), encoding="utf-8") as f:
        return json.load(f)["poly1305"]


# audit A2: a message built so that the AVX2 path's last limb carry lands on 2^26 exactly
# (with an odd third limb): packing back into radix 2^44 with OR lost 2^52
CRAFTED = (x("cd072cd8be6f9f62ac4c09c28206e7e35594aa6b342f5d0a3a5e4842fab428f7"), x(
    "62e6e282e5c1657c78c3a967b36711eb3906a7c8603d71d409e7a54d87bdc1f70442027aaf1fa95b7f86589578df43e4"
    "13167ae8d9dceb37762833811a71a723738626482f61c62379627cc124d446183c6e4d9ea1a5a5ccf72e2140c304bdfc"
    "6a21e5e81217568835d497fb212b86b49e656acf0641169a0b59f4e629439f25d9d4654fec8d4819fb40d6bab2c8e012"
    "1c441ae614a7b8d92a9219af1ece87545758de781ef34f8ff48dc7198711925aa2e2256f5544f250b916639cbfc9f2a3"
    "bc17bbe948a75834c18373f70431728d06501d7a135a54719ef384dd9a6e7785c39faf42028ef10fba4d16cee68320eb"
    "7a3aae0e216e08fdcd70b2ad8108126c"))
CRAFTED_TAG = x("5994aa6b342f3d6d9f18df8b1b1a83fd")


def _cases(seed):
    """(key, msg): random ones at every length, then the edge values."""
    rng = random.Random(seed)
    out = [(rng.randbytes(32), rng.randbytes(n)) for n in LENS]
    ones = b"\xff" * 32
    out += [(ones, b"\xff" * n) for n in (16, 17, 64, 256, 257, 320, 1024, 4096 + 15)]
    out += [(ones, bytes(n)) for n in (0, 16, 48)]
    out += [(bytes(16) + ones[:16], b"\xff" * 33), (b"\x01" + bytes(31), b"\xff" * 16)]
    out += [CRAFTED, (CRAFTED[0], CRAFTED[1] + bytes(16))]
    return out


# ---- the interpreter ----

@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["poly1305"])[arch]
    for k, m in _cases(1)[::3]:
        n = len(m)
        mem = Memory(m + bytes(16), 0x10000)
        mem.add(k, 0x20000)
        mem.add(bytes(16), 0x30000)
        mem.add(bytes(64), 0x40000)
        it = Interpreter(mod, mem, {})
        assert it.call("nvol_poly1305", [0x30000, 0x10000, n, 0x20000]) == 0
        assert mem.region(0x30000)[:16] == oc.poly1305(k, m), (arch, n)
        it.call("nvol_poly1305_init", [0x40000, 0x20000])
        whole = n - n % 16
        it.call("nvol_poly1305_blocks", [0x40000, 0x10000, whole, 1])
        it.call("nvol_poly1305_finish", [0x30000, 0x40000, 0x10000 + whole, n % 16])
        assert mem.region(0x30000)[:16] == oc.poly1305(k, m), (arch, n, "incremental")


@pytest.mark.parametrize("arch, fn", [("x86_64", "nvol_poly1305_core_avx2"), ("x86_64", "nvol_poly1305_core_scalar"),
                                      ("aarch64", "nvol_poly1305_core_neon")])
def test_interpreter_crafted(arch, fn):
    """The audit A2 message through each core, under the interpreter (the oracle agrees)."""
    assert oc.poly1305(*CRAFTED) == CRAFTED_TAG
    mod = build_modules(["poly1305"])[arch]
    k, m = CRAFTED
    mem = Memory(m + bytes(16), 0x10000)
    mem.add(k, 0x20000)
    mem.add(bytes(16), 0x30000)
    Interpreter(mod, mem, {}).call(fn, [0x30000, 0x10000, len(m), 0x20000])
    assert mem.region(0x30000)[:16] == CRAFTED_TAG


# ---- native ----

@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    L.nvol_poly1305.argtypes = [P, P, SZ, P]
    L.nvol_poly1305.restype = SZ
    L.nvol_poly1305_init.argtypes = [P, P]
    L.nvol_poly1305_init.restype = None
    L.nvol_poly1305_blocks.argtypes = [P, P, SZ, U32]
    L.nvol_poly1305_blocks.restype = None
    L.nvol_poly1305_finish.argtypes = [P, P, P, SZ]
    L.nvol_poly1305_finish.restype = None
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 16


def _tag(L, k, m, at=0):
    """nvol_poly1305 of m placed `at` bytes into its buffer; the 16 bytes after the tag stay."""
    src = ctypes.create_string_buffer(len(m) + at + 1)
    ctypes.memmove(ctypes.addressof(src) + at, m, len(m))
    out = ctypes.create_string_buffer(bytes(16) + GUARD, 32)
    assert L.nvol_poly1305(out, ctypes.addressof(src) + at, len(m), k) == 0
    assert out.raw[16:] == GUARD
    return out.raw[:16]


def _incremental(L, k, m, cuts):
    """init, blocks over m in pieces ending at `cuts` (multiples of 16), finish."""
    st = ctypes.create_string_buffer(64)
    src = ctypes.create_string_buffer(m, len(m) + 1)
    L.nvol_poly1305_init(st, k)
    whole = len(m) - len(m) % 16
    at = 0
    for c in [c for c in cuts if c < whole] + [whole]:
        L.nvol_poly1305_blocks(st, ctypes.addressof(src) + at, c - at, 1)
        at = c
    out = ctypes.create_string_buffer(16)
    L.nvol_poly1305_finish(out, st, ctypes.addressof(src) + whole, len(m) % 16)
    return out.raw


def test_against_oracle(lib):
    for k, m in _cases(3):
        assert _tag(lib, k, m) == oc.poly1305(k, m), (k.hex(), len(m))


def test_unaligned(lib):
    rng = random.Random(4)
    for n in (17, 255, 1031):
        k, m = rng.randbytes(32), rng.randbytes(n)
        for at in (1, 3, 7):
            assert _tag(lib, k, m, at) == oc.poly1305(k, m), (n, at)


def test_incremental(lib):
    for k, m in _cases(5):
        want = oc.poly1305(k, m)
        assert _incremental(lib, k, m, []) == want, len(m)
        assert _incremental(lib, k, m, list(range(16, len(m), 16))) == want, (len(m), "every block")
        assert _incremental(lib, k, m, list(range(48, len(m), 80))) == want, (len(m), "uneven")


def test_hibit_zero(lib):
    """blocks with hibit 0 takes each block without the 2^128 bit (a pre-padded last block)."""
    rng = random.Random(6)
    for _ in range(8):
        k, t = rng.randbytes(32), rng.randbytes(15)
        st = ctypes.create_string_buffer(64)
        lib.nvol_poly1305_init(st, k)
        padded = t + b"\x01"
        lib.nvol_poly1305_blocks(st, padded, 16, 0)
        out = ctypes.create_string_buffer(16)
        lib.nvol_poly1305_finish(out, st, None, 0)
        assert out.raw == oc.poly1305(k, t)


def test_hibit_zero_avx2_sized(lib):
    """hibit 0 over 256 bytes and more (the AVX2 path's length): blocks taken as already padded
    (audit A21: hibit 0 had only run on one block)."""
    rng = random.Random(10)
    for n in (256, 320, 512, 1040):
        k, m = rng.randbytes(32), rng.randbytes(n)
        st = ctypes.create_string_buffer(64)
        lib.nvol_poly1305_init(st, k)
        lib.nvol_poly1305_blocks(st, m, n, 0)
        out = ctypes.create_string_buffer(16)
        lib.nvol_poly1305_finish(out, st, None, 0)
        # without the 2^128 bit, each 16-byte block is the 17-byte block of the oracle minus
        # that bit: the same as the oracle over blocks whose top byte is 0 and padded by hand
        assert out.raw == _poly_nohibit(k, m), n


def _poly_nohibit(key, msg):
    """Poly1305 of whole 16-byte blocks without the 2^128 bit (RFC 8439 2.5's loop with hibit 0)."""
    p = (1 << 130) - 5
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:], "little")
    acc = 0
    for i in range(0, len(msg), 16):
        acc = (acc + int.from_bytes(msg[i:i + 16], "little")) * r % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def test_two_avx2_calls(lib):
    """Two and three blocks calls of 256 bytes and more in a row: an AVX2-produced state fed
    back into the AVX2 path (audit A21)."""
    rng = random.Random(11)
    for cuts in ([256], [512], [256, 512], [320, 768]):
        k, m = rng.randbytes(32), rng.randbytes(1088)
        assert _incremental(lib, k, m, cuts) == oc.poly1305(k, m), cuts


def test_vectors(lib):
    for v in _rfc():
        assert _tag(lib, x(v["key"]), x(v["msg"])) == x(v["tag"]), v["source"]
