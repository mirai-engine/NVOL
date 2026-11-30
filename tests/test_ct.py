"""nvol_ct_eq and nvol_wipe (nvol/kernels/ct.py, docs/CRYPTO_API.md): the interpreter, the
compiled C and NVOL's own assembly (the `native` fixture) against plain Python."""
import ctypes
import random

import pytest

from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

P = ctypes.c_void_p
LENS = [0, 1, 2, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 100, 1024]


def _pairs(seed=0):
    """(a, b) pairs: equal, and one bit flipped at the first, middle and last byte."""
    rng = random.Random(seed)
    for n in LENS:
        a = rng.randbytes(n)
        yield a, a
        for at in sorted({0, n // 2, n - 1}) if n else ():
            b = bytearray(a)
            b[at] ^= 1 << rng.randrange(8)
            yield a, bytes(b)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["ct"])[arch]
    for a, b in _pairs():
        mem = Memory(a, 0x10000)
        mem.add(b, 0x40000)
        got = Interpreter(mod, mem, {}).call("nvol_ct_eq", [0x10000, 0x40000, len(a)])
        assert got == int(a == b), (len(a), a != b)
    for n in LENS:
        for off in range(3):
            buf = bytes(range(1, 256)) * 6
            mem = Memory(buf, 0x10000)
            assert Interpreter(mod, mem, {}).call("nvol_wipe", [0x10000 + 8 + off, n]) is None
            want = buf[:8 + off] + bytes(n) + buf[8 + off + n:]
            assert mem.region(0x10000) == want, (n, off)


@pytest.fixture
def lib(native):
    L = native._lib
    L.nvol_ct_eq.argtypes = [P, P, ctypes.c_size_t]
    L.nvol_ct_eq.restype = ctypes.c_uint32
    L.nvol_wipe.argtypes = [P, ctypes.c_size_t]
    L.nvol_wipe.restype = None
    return L


def test_ct_eq(lib):
    for a, b in _pairs(1):
        ba, bb = ctypes.create_string_buffer(a, max(1, len(a))), ctypes.create_string_buffer(b, max(1, len(b)))
        assert lib.nvol_ct_eq(ba, bb, len(a)) == int(a == b), (len(a), a != b)


def test_wipe(lib):
    for n in LENS:
        for off in range(3):
            init = bytes((i % 255) + 1 for i in range(n + 16))
            buf = ctypes.create_string_buffer(init, len(init))
            lib.nvol_wipe(ctypes.addressof(buf) + 8 + off, n)
            assert buf.raw == init[:8 + off] + bytes(n) + init[8 + off + n:], (n, off)
