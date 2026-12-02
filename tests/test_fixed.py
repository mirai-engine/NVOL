"""The fixed-point kernels (nvol/kernels/fft16.py, conv16.py): the interpreter on both
architectures, and every native backend (the `native` fixture) on every forced path (SSE2 with
pmulhrsw emulated, SSSE3, AVX2; NEON on aarch64), against their integer oracles
(nvol/oracle_fft.py) bit for bit; and the Q15 transform against an f64 DFT, its error measured."""
import cmath
import ctypes
import math
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

PATHS = paths({"sse2": 3, "ssse3": 0, "avx2": 1})
P, SZ, U32 = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32


def _i16(xs):
    return b"".join((x & 0xFFFF).to_bytes(2, "little") for x in xs)


def _u32(xs):
    return b"".join(x.to_bytes(4, "little") for x in xs)


def _from_i16(bs):
    return [int.from_bytes(bs[i:i + 2], "little", signed=True) for i in range(0, len(bs), 2)]


def _from_i32(bs):
    return [int.from_bytes(bs[i:i + 4], "little", signed=True) for i in range(0, len(bs), 4)]


def _q15_case(rng, m, count, edge=False):
    """Values within +-23170 (any phase within 32767), with extremes and zeros; edge adds
    -32768, which the saturating negation must hold."""
    def v():
        k = rng.random()
        if k < 0.05:
            return rng.choice([0, 23170, -23170, 1, -1] + ([-32768, 32767] if edge else []))
        return rng.randint(-23170, 23170)
    return [[v() for _ in range(2 * m)] for _ in range(count)]


def _planar(ts):
    return [x for row in of.to_planar(ts) for x in [row]]


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter_fft(arch):
    mod = build_modules(["fft16"])[arch]
    rng = random.Random(1)
    cpus = [{"avx2": True}, {"avx2": False}, {"avx2": False, "ssse3": False}] if arch == "x86_64" else [{}]
    for m in (1, 2, 4, 8, 16, 32):
        for inverse in (0, 1):
            ts = _q15_case(rng, m, 16, edge=True)
            rev, tw = of.bit_reverse(m), of.twiddles_q15(m)
            want = [of.fft_q15(t, rev, tw, bool(inverse)) for t in ts]
            for cpu in cpus:
                mem = Memory(_i16(of.to_planar(ts)), 0x10000)
                mem.add(_u32(rev), 0x80000)
                mem.add(_i16(tw) or bytes(4), 0x90000)
                r = Interpreter(mod, mem, cpu).call("nvol_fft_complex_batch_q15",
                                                    [0x10000, m, 16, 0x80000, 0x90000, inverse])
                got = of.from_planar(_from_i16(mem.region(0x10000)[:4 * m * 16]), 16)
                assert r == 0 and got == want, (arch, cpu, m, inverse)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter_conv(arch):
    mod = build_modules(["conv16"])[arch]
    rng = random.Random(2)
    cpus = [{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]
    for w, h in ((16, 1), (16, 3), (32, 2)):
        src = [rng.randint(-32767, 32767) for _ in range((w + 12) * (h + 12))]
        taps = [rng.randint(-387, 387) for _ in range(169)]        # sum |taps| < 65535
        want = of.conv13_q15(src, taps, w, h)
        for cpu in cpus:
            mem = Memory(_i16(src), 0x10000)
            mem.add(_i16(taps), 0x80000)
            mem.add(bytes(4 * w * h), 0x90000)
            r = Interpreter(mod, mem, cpu).call("nvol_conv13_q15", [0x90000, 0x10000, 0x80000, w, h])
            assert r == 0 and _from_i32(mem.region(0x90000)[:4 * w * h]) == want, (arch, cpu, w, h)


def test_q15_is_the_dft():
    """The oracle is the DFT / m, to within the error fixed point costs: its SNR against an f64
    DFT on white noise of the full range (the worst case: no bin stands out)."""
    rng = random.Random(3)
    floor = {8: 68, 64: 57, 128: 54, 256: 50}
    for m, least in floor.items():
        for inverse in (False, True):
            x = [rng.randint(-23170, 23170) for _ in range(2 * m)]
            got = of.fft_q15(x, of.bit_reverse(m), of.twiddles_q15(m), inverse)
            s = 1 if inverse else -1
            err = ref = 0.0
            for k in range(m):
                want = sum(complex(x[2 * n], x[2 * n + 1]) * cmath.exp(s * 2j * math.pi * k * n / m)
                           for n in range(m)) / m
                err += abs(complex(got[2 * k], got[2 * k + 1]) - want) ** 2
                ref += abs(want) ** 2
            assert 10 * math.log10(ref / err) > least, (m, inverse)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    L.nvol_fft_complex_batch_q15.argtypes = [P, SZ, SZ, P, P, U32]
    L.nvol_fft_complex_batch_q15.restype = SZ
    L.nvol_conv13_q15.argtypes = [P, P, P, SZ, SZ]
    L.nvol_conv13_q15.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 32


@pytest.mark.parametrize("m", [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024])
def test_fft_against_oracle(lib, m):
    rng = random.Random(m)
    for count in ((16, 32) if m <= 128 else (16,)):
        for inverse in (0, 1):
            ts = _q15_case(rng, m, count, edge=True)
            rev, tw = of.bit_reverse(m), of.twiddles_q15(m)
            data = _i16(of.to_planar(ts))
            buf = ctypes.create_string_buffer(data + GUARD, len(data) + len(GUARD))
            r = lib.nvol_fft_complex_batch_q15(buf, m, count, _u32(rev), _i16(tw) or bytes(4), inverse)
            assert r == 0 and buf.raw[len(data):] == GUARD, (m, count)
            got = of.from_planar(_from_i16(buf.raw[:len(data)]), count)
            assert got == [of.fft_q15(t, rev, tw, bool(inverse)) for t in ts], (m, count, inverse)


@pytest.mark.parametrize("w,h", [(16, 1), (16, 5), (32, 3), (64, 64)])
def test_conv_against_oracle(lib, w, h):
    rng = random.Random(w * 100 + h)
    src = [rng.randint(-32768, 32767) for _ in range((w + 12) * (h + 12))]
    taps = [rng.randint(-387, 387) for _ in range(169)]
    out = ctypes.create_string_buffer(4 * w * h + len(GUARD))
    ctypes.memmove(ctypes.addressof(out) + 4 * w * h, GUARD, len(GUARD))
    assert lib.nvol_conv13_q15(out, _i16(src), _i16(taps), w, h) == 0
    assert out.raw[4 * w * h:] == GUARD, (w, h, "wrote past the output")
    assert _from_i32(out.raw[:4 * w * h]) == of.conv13_q15(src, taps, w, h), (w, h)
