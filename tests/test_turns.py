"""The cosine and sine of angles in turns (nvol/kernels/turns.py): the interpreter on both
architectures, and every native backend (the `native` fixture) on every forced path (SSE2, AVX2;
NEON on aarch64), against the scalar form (nvol/oracle_fft.py cossin_turns) bit for bit; and that
scalar form against the exact values, in rational arithmetic.

The angles: random ones, the quarters and the eighths of a turn (where the quadrant changes: a tie of
the rounding) with their neighbours in f64, 0, the smallest subnormal and the largest value under 1."""
import ctypes
import math
import random
import struct
from fractions import Fraction

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import to_f32
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.turns import NAME

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ = ctypes.c_void_p, ctypes.c_size_t
GUARD = bytes([0xEE]) * 32
EDGES = [0.0, 5e-324, 2.0 ** -60, math.nextafter(1, 0)] + \
    [x for k in range(1, 8) for x in (math.nextafter(k / 8, 0), k / 8, math.nextafter(k / 8, 1))]


def _angles(rng, n):
    return [rng.choice(EDGES) if rng.random() < 0.3 else rng.random() for _ in range(n)]


def _bytes(t):
    return struct.pack(f"<{len(t)}d", *t)


def _words(bs):
    return list(struct.unpack(f"<{len(bs) // 4}I", bs))


# pi to 60 digits (the terms of Machin's formula, exact)
def _pi():
    def atan_inv(n):
        return sum(Fraction((-1) ** k, (2 * k + 1) * n ** (2 * k + 1)) for k in range(50))
    return 4 * (4 * atan_inv(5) - atan_inv(239))


def test_the_scalar_form_is_accurate():
    """Within 0.50001 units in the last place of the exact cosine and sine (Taylor series of the angle
    reduced exactly to an eighth of a turn, 11 terms in rational arithmetic), and exact at the quarters."""
    pi = _pi().limit_denominator(10 ** 60)
    assert of.cossin_turns([0.0, 0.25, 0.5, 0.75]) == [
        0x3F80_0000, 0, 0x8000_0000, 0x3F80_0000, 0xBF80_0000, 0x8000_0000, 0, 0xBF80_0000]
    rng = random.Random(1)
    worst = 0.0
    for x in EDGES + [rng.random() for _ in range(400)]:
        k = round(4 * Fraction(x))
        r = (Fraction(x) - Fraction(k, 4)) * 2 * pi
        s = sum(Fraction((-1) ** j, math.factorial(2 * j + 1)) * r ** (2 * j + 1) for j in range(11))
        c = sum(Fraction((-1) ** j, math.factorial(2 * j)) * r ** (2 * j) for j in range(11))
        s, c = ((s, c), (c, -s), (-s, -c), (-c, s))[k % 4]
        for exact, bits in zip((c, s), of.cossin_turns([x])):
            got = to_f32(bits)
            if abs(exact) > 2.0 ** -126:
                ulp = Fraction(2) ** (math.frexp(float(exact))[1] - 24)
                worst = max(worst, float(abs(Fraction(got) - exact) / ulp))
    assert worst < 0.50001, worst


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["turns"])[arch]
    rng = random.Random(2)
    for n in (0, 4, 8, 12, 28, 64):
        t = _angles(rng, n)
        for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
            mem = Memory(bytes(8 * n) + GUARD, 0x10000)
            mem.add(_bytes(t), 0x80000)
            assert Interpreter(mod, mem, cpu).call(NAME, [0x10000, 0x80000, n]) == 0
            got = mem.region(0x10000)
            assert _words(got[:8 * n]) == of.cossin_turns(t) and got[8 * n:] == GUARD, (arch, cpu, n)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    f = getattr(L, NAME)
    f.argtypes, f.restype = [P, P, SZ], SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


@pytest.mark.parametrize("shift", [0, 1, 12])
def test_against_scalar(lib, shift):
    rng = random.Random(3 + shift)
    for n in (0, 4, 8, 12, 16, 100, 1024):
        t = _angles(rng, n)
        data = _bytes(t)
        src = ctypes.create_string_buffer(len(data) + shift)
        ctypes.memmove(ctypes.addressof(src) + shift, data, len(data))
        out = ctypes.create_string_buffer(len(data) + shift + len(GUARD))
        ctypes.memmove(ctypes.addressof(out) + shift + len(data), GUARD, len(GUARD))
        assert getattr(lib, NAME)(ctypes.addressof(out) + shift, ctypes.addressof(src) + shift, n) == 0
        assert out.raw[shift + len(data):] == GUARD, (n, "wrote past the output")
        assert _words(out.raw[shift:shift + len(data)]) == of.cossin_turns(t), n
