"""The 13x13 f32 correlation (nvol/kernels/conv.py): the interpreter on both architectures, and
every native backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64),
against the scalar loop (nvol/oracle_fft.py conv13) bit for bit.

Widths cross the AVX2 vector (8 outputs) and the SSE2/NEON one (4); mirai's grid is 64 x 64.
The data: values over many magnitudes, signed zeros (the sum starts from +0: -0 * x must not
leave a -0) and subnormals."""
import ctypes
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ = ctypes.c_void_p, ctypes.c_size_t


def _value(rng):
    k = rng.random()
    if k < 0.05:
        return rng.choice([0, 0x8000_0000, 0x0000_0001, 0x8000_0002])
    return from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-20, 20))


def _bytes(words):
    return b"".join(x.to_bytes(4, "little") for x in words)


def _words(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


def _case(rng, w, h):
    return [_value(rng) for _ in range((w + 12) * (h + 12))], [_value(rng) for _ in range(169)]


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["conv"])[arch]
    rng = random.Random(1)
    cpus = [{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]
    for w, h in ((8, 1), (8, 3), (16, 2), (24, 1)):
        src, taps = _case(rng, w, h)
        want = of.conv13(src, taps, w, h)
        for cpu in cpus:
            mem = Memory(_bytes(src), 0x10000)
            mem.add(_bytes(taps), 0x80000)
            mem.add(bytes(4 * w * h), 0x90000)
            r = Interpreter(mod, mem, cpu).call("nvol_conv13_f32", [0x90000, 0x10000, 0x80000, w, h])
            assert r == 0 and _words(mem.region(0x90000)[:4 * w * h]) == want, (arch, cpu, w, h)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    L.nvol_conv13_f32.argtypes = [P, P, P, SZ, SZ]
    L.nvol_conv13_f32.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 32


@pytest.mark.parametrize("w,h", [(8, 1), (8, 8), (16, 5), (24, 3), (64, 64)])
def test_against_scalar(lib, w, h):
    rng = random.Random(w * 100 + h)
    src, taps = _case(rng, w, h)
    out = ctypes.create_string_buffer(4 * w * h + len(GUARD))
    ctypes.memmove(ctypes.addressof(out) + 4 * w * h, GUARD, len(GUARD))
    assert lib.nvol_conv13_f32(out, _bytes(src), _bytes(taps), w, h) == 0
    assert out.raw[4 * w * h:] == GUARD, (w, h, "wrote past the output")
    assert _words(out.raw[:4 * w * h]) == of.conv13(src, taps, w, h), (w, h)


def test_unaligned(lib):
    rng = random.Random(7)
    w, h = 16, 4
    src, taps = _case(rng, w, h)
    sb, tb = _bytes(src), _bytes(taps)
    sbuf, tbuf = ctypes.create_string_buffer(len(sb) + 8), ctypes.create_string_buffer(len(tb) + 8)
    obuf = ctypes.create_string_buffer(4 * w * h + 8)
    ctypes.memmove(ctypes.addressof(sbuf) + 1, sb, len(sb))
    ctypes.memmove(ctypes.addressof(tbuf) + 2, tb, len(tb))
    lib.nvol_conv13_f32(ctypes.addressof(obuf) + 3, ctypes.addressof(sbuf) + 1,
                        ctypes.addressof(tbuf) + 2, w, h)
    assert _words(obuf.raw[3:3 + 4 * w * h]) == of.conv13(src, taps, w, h)
