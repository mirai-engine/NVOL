"""The FFT and the 13x13 correlation in the Rust and C++ harnesses: both run the kernels on inputs
drawn from one xorshift and compare a signature (64-bit FNV-1a) of every output byte with a
constant. This test computes those constants from the scalar oracles (nvol/oracle_fft.py), so
they are not whatever the kernels gave the day they were written."""
import os
import re

import pytest

from nvol import oracle_fft as of

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M64 = (1 << 64) - 1


class Draw:
    def __init__(self):
        self.s = 0x9E3779B97F4A7C15

    def next(self):
        self.s ^= self.s << 13 & M64
        self.s ^= self.s >> 7
        self.s ^= self.s << 17 & M64
        return self.s

    def f32(self, n):
        """+-[0.5, 1), as bits."""
        return [self.next() & 0x807FFFFF | 0x3F000000 for _ in range(n)]

    def ints(self, n, most):
        return [(self.next() >> 16) % (2 * most + 1) - most for _ in range(n)]


def _fnv(h, values, size):
    for v in values:
        for b in (v & (1 << 8 * size) - 1).to_bytes(size, "little"):
            h = (h ^ b) * 0x100000001B3 & M64
    return h


def _fft(draw, twiddle, kernel, size):
    h = 0xCBF29CE484222325
    for m in (16, 128):                     # log2 even, and odd: the trailing radix-2 stage
        for inverse in (False, True):
            batch, tw = draw(2 * m * 16), twiddle(m)
            got = [kernel(t, of.bit_reverse(m), tw, inverse) for t in of.from_planar(batch, 16)]
            h = _fnv(h, of.to_planar(got), size)
    return h


def _conv(src, taps, kernel):
    h = 0xCBF29CE484222325
    for w, rows in ((16, 3), (32, 5)):
        s = src((w + 12) * (rows + 12))
        h = _fnv(h, kernel(s, taps(169), w, rows), 4)
    return h


def _signatures():
    d = [Draw() for _ in range(4)]
    return {
        "fft": _fft(d[0].f32, d[0].f32, of.fft_complex, 4),
        "conv": _conv(d[1].f32, d[1].f32, of.conv13),
        "fft16": _fft(lambda n: d[2].ints(n, 23170), lambda n: d[2].ints(n, 32767), of.fft_q15, 2),
        "conv16": _conv(lambda n: d[3].ints(n, 32767), lambda n: d[3].ints(n, 387), of.conv13_q15),
    }


@pytest.fixture(scope="module")
def signatures():
    return _signatures()


@pytest.mark.parametrize("path,form", [("harness/rust/src/lib.rs", r"const SIGN_{}: u64 = (0x\w+);"),
                                       ("harness/cpp/smoke.cpp", r"constexpr std::uint64_t SIGN_{} = (0x\w+)u;")])
def test_harness_constants(signatures, path, form):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        text = fh.read()
    for name, want in signatures.items():
        got = re.search(form.format(name.upper()), text)
        assert got and int(got[1], 16) == want, (path, name, hex(want))
