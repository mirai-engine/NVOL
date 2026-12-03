"""The batched complex FFT (nvol/kernels/fft.py): the interpreter on both architectures, and
every native backend (the C, NASM, MASM and GNU as, the `native` fixture) on every forced path
(SSE2, AVX2; NEON on aarch64), against the scalar loop (nvol/oracle_fft.py) bit for bit.

Sizes 1 to 1024 cover both stage shapes (radix-4 only for even log2 m, a trailing radix-2 for
odd); counts cross the AVX2 vector (8 lanes) and the SSE2/NEON one (4). The data: random values
over many magnitudes, signed zeros, subnormals and values that cancel, so that a reordered or
fused operation would show."""
import ctypes
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ, U32 = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32


def _value(rng):
    k = rng.random()
    if k < 0.05:
        return rng.choice([0, 0x8000_0000, 0x0000_0001, 0x8000_0003, 0x007F_FFFF])
    if k < 0.15:
        return from_f32(rng.choice([1.0, -1.0, 0.5, 3.0]) * (1 + rng.randrange(-8, 8) * 2.0 ** -23))
    return from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-30, 30))


def _case(rng, m, count):
    return [[_value(rng) for _ in range(2 * m)] for _ in range(count)]


def _bytes(words):
    return b"".join(w.to_bytes(4, "little") for w in words)


def _words(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["fft"])[arch]
    rng = random.Random(1)
    cpus = [{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]
    for m in (1, 2, 4, 8, 16, 32, 64):
        for inverse in (0, 1):
            count = 8
            ts = _case(rng, m, count)
            rev, tw = of.bit_reverse(m), of.twiddles(m)
            want = [of.fft_complex(t, rev, tw, bool(inverse)) for t in ts]
            for cpu in cpus:
                mem = Memory(_bytes(of.to_planar(ts)), 0x10000)
                mem.add(_bytes(rev), 0x80000)
                mem.add(_bytes(tw) or bytes(8), 0x90000)
                r = Interpreter(mod, mem, cpu).call("nvol_fft_complex_batch",
                                                    [0x10000, m, count, 0x80000, 0x90000, inverse])
                got = of.from_planar(_words(mem.region(0x10000)[:8 * m * count]), count)
                assert r == 0 and got == want, (arch, cpu, m, inverse)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    L.nvol_fft_complex_batch.argtypes = [P, SZ, SZ, P, P, U32]
    L.nvol_fft_complex_batch.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


GUARD = bytes([0xEE]) * 32


def _run(L, ts, m, inverse):
    count = len(ts)
    data = _bytes(of.to_planar(ts))
    buf = ctypes.create_string_buffer(data + GUARD, len(data) + len(GUARD))
    rev = ctypes.create_string_buffer(_bytes(of.bit_reverse(m)), 4 * m)
    tw = ctypes.create_string_buffer(_bytes(of.twiddles(m)) or bytes(8), max(8, 4 * m))
    assert L.nvol_fft_complex_batch(buf, m, count, rev, tw, inverse) == 0
    assert buf.raw[len(data):] == GUARD, (m, count, "wrote past the data")
    return of.from_planar(_words(buf.raw[:len(data)]), count)


@pytest.mark.parametrize("m", [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024])
def test_against_scalar(lib, m):
    """Every lane is the scalar transform of its sequence, bit for bit, both directions."""
    rng = random.Random(m)
    for count in ((8, 16) if m <= 128 else (8,)):
        for inverse in (0, 1):
            ts = _case(rng, m, count)
            rev, tw = of.bit_reverse(m), of.twiddles(m)
            want = [of.fft_complex(t, rev, tw, bool(inverse)) for t in ts]
            assert _run(lib, ts, m, inverse) == want, (m, count, inverse)


def test_round_trip(lib):
    """Forward then inverse gives m times the data back (neither scales), to within the f32
    error of 2 log2 m stages: the transform is the DFT, not only equal to the oracle."""
    rng = random.Random(9)
    for m in (8, 64, 128):
        ts = [[from_f32(rng.uniform(-1, 1)) for _ in range(2 * m)] for _ in range(8)]
        back = _run(lib, _run(lib, ts, m, 0), m, 1)
        from nvol.floats import to_f32
        for t, u in zip(ts, back):
            err = max(abs(to_f32(b) / m - to_f32(a)) for a, b in zip(t, u))
            assert err < 1e-5 * m.bit_length(), (m, err)


def test_unaligned_and_wide(lib):
    """The data at an odd address (the kernel loads and stores unaligned) and a batch wider than
    the cache's sweet spot: 128 transforms of 128."""
    rng = random.Random(10)
    m, count = 128, 128
    ts = _case(rng, m, count)
    data = _bytes(of.to_planar(ts))
    raw = ctypes.create_string_buffer(len(data) + 8)
    ctypes.memmove(ctypes.addressof(raw) + 3, data, len(data))
    rev = ctypes.create_string_buffer(_bytes(of.bit_reverse(m)))
    tw = ctypes.create_string_buffer(_bytes(of.twiddles(m)))
    lib.nvol_fft_complex_batch(ctypes.addressof(raw) + 3, m, count, rev, tw, 1)
    got = of.from_planar(_words(raw.raw[3:3 + len(data)]), count)
    rev_l, tw_l = of.bit_reverse(m), of.twiddles(m)
    for t in (0, 1, 63, 127):
        assert got[t] == of.fft_complex(ts[t], rev_l, tw_l, True), t
