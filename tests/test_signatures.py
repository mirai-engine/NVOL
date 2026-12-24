"""The FFT, the 13x13 correlation, the rows of the 7-point operator, the cosine and sine in turns,
the mollifier between walls, the transposition, the bank of biquads, the two steps of the real FFT, the rows of shallow water, the conversions to Q15 and back and the Walsh-Hadamard transform in the Rust and C++ harnesses, and simdjson's four kernels in those two and
Odin's: they run the kernels on inputs drawn from one xorshift and compare a signature (64-bit FNV-1a)
of every output byte with a constant. This test computes those constants from the scalar oracles
(nvol/oracle_fft.py, nvol/oracle.py), so they are not whatever the kernels gave the day they were
written."""
import os
import re

import pytest

from nvol import oracle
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


def _gs7(d):
    """The three kernels on a row of 16 cells (h 16, hm 32, a cell and a slab of padding), the first
    cell of either parity: +-[0.5, 1) everywhere, a weight 0 where its bits 20 and 21 are."""
    h, n, at = 0xCBF29CE484222325, 16, 33
    size = 2 * at + n
    for op in ("relax", "residual", "apply"):
        for s in (0, 1):
            q, o, r, e = (d.f32(size) for _ in range(4))
            w = [x if x >> 20 & 3 else 0 for x in d.f32(6 * size)]
            row = of.gs7_row(op, q, o, r, e, [w[k * size:(k + 1) * size] for k in range(6)], at, at, 16, 32, s, n)
            old = q if op == "relax" else [0] * size
            h = _fnv(h, old[:at] + row + old[at + n:], 4)
    return h


def _turns(d):
    """64 angles of 53 random bits."""
    t = [(d.next() >> 11) * 2.0 ** -53 for _ in range(64)]
    return _fnv(0xCBF29CE484222325, of.cossin_turns(t), 4)


def _mollify27(d):
    """Rows of 3, 5, 13 and 32 cells in a grid of three by three rows of n + 2, without walls, then with
    a wall where bits 20 to 22 of the value are 0."""
    h = 0xCBF29CE484222325
    for n in (3, 5, 13, 32):
        for walls in (False, True):
            row, slab = n + 2, 3 * (n + 2)
            field = d.f32(3 * slab)
            solid = [walls and not x >> 20 & 7 for x in field]
            h = _fnv(h, of.mollify27_row(field, solid, slab + row + 1, row, slab, n), 4)
    return h


def _transpose(d):
    """Random words, NaNs among them, in shapes under a block, of whole blocks and with tails, and there
    and back between 8 lines of 256 and 256 rows of 8. Then with strides (w, rows, stride_out, stride_src), the
    gaps of out hashed too."""
    h = 0xCBF29CE484222325
    for w, rows in ((3, 5), (5, 4), (8, 8), (17, 9), (33, 20), (256, 8), (8, 256)):
        h = _fnv(h, of.transpose([d.next() >> 32 for _ in range(w * rows)], w, rows), 4)
    for w, rows, stride_out, stride_src in STRIDED:
        src, out = [d.next() >> 32 for _ in range((rows - 1) * stride_src + w)], [0xEEEEEEEE] * ((w - 1) * stride_out + rows)
        h = _fnv(h, of.transpose_strided(out, stride_out, src, stride_src, w, rows), 4)
    return h


STRIDED = ((3, 5, 7, 4), (8, 8, 11, 13), (17, 9, 12, 20), (4, 8, 8, 256), (8, 4, 256, 8), (32, 8, 8, 256), (8, 32, 256, 8))



BIQUADS = ((1, 1), (2, 3), (3, 32), (4, 7), (5, 33), (6, 9), (11, 5))      # stages, rows


def _biquad8(d):
    """The samples, then the state, of eight cascades over a few rows: +-[0.5, 1) everywhere, so some filters
    grow, but none as far as an infinity in 33 rows."""
    h = 0xCBF29CE484222325
    for stages, frames in BIQUADS:
        x, coeffs, state = d.f32(8 * frames), d.f32(40 * stages), d.f32(16 * stages)
        for words in of.biquad8(x, coeffs, state, stages, frames):
            assert all(w & 0x7F800000 != 0x7F800000 for w in words)
            h = _fnv(h, words, 4)
    return h


def _rfft(d):
    """The split and the merge of 1 to 128 points, with any table: +-[0.5, 1) everywhere."""
    h = 0xCBF29CE484222325
    for m, count in ((1, 8), (2, 16), (16, 24), (128, 8)):
        for step, rows in ((of.rfft_split, m), (of.rfft_merge, m + 1)):
            x, post = d.f32(2 * rows * count), d.f32(2 * m)
            h = _fnv(h, of.to_planar([step(s, post) for s in of.from_planar(x, count)]), 4)
    return h


def _shallow(d):
    """The slopes of 3 to 32 cells, a step of 0.01 and a theta of 1.3, and the velocities over a threshold of 1/4,
    which some of the depths pass."""
    h = 0xCBF29CE484222325
    for n in (3, 5, 13, 32):
        h = _fnv(h, of.minmod_slopes(d.f32(n), d.f32(n), d.f32(n), 0x3C23D70A, 0x3FA66666), 4)
        h = _fnv(h, of.shallow_velocity(d.f32(n), d.f32(n), 0x3E800000), 4)
    return h


def _convert(d):
    """f32 to Q15 at 23170, back at 2^-14.5, their greatest magnitude, and the same words as i32, by 2^-32: 3 to 40 values.
    Then batches whose columns have a scale each: +-[2^14, 2^15) there, a 2^15th of it back."""
    h = 0xCBF29CE484222325
    for n in (3, 5, 13, 40):
        x = d.f32(n)
        q = of.f32_to_q15(x, 0x46B50400)
        h = _fnv(_fnv(_fnv(h, [of.max_abs(x)], 4), q, 2), of.int_to_f32(q, 0x383504F3), 4)
        h = _fnv(h, of.int_to_f32([w - (w >> 31 << 32) for w in x], 0x2F800000), 4)
    for rows, count in ((1, 16), (3, 16), (6, 32)):
        x, down = d.f32(rows * count), d.f32(count)
        q = [of.f32_to_q15([w], down[i % count] + (15 << 23))[0] for i, w in enumerate(x)]
        assert max(map(abs, q)) < 32767
        h = _fnv(_fnv(h, [of.max_abs(x[t::count]) for t in range(count)], 4), q, 2)
        h = _fnv(h, [of.int_to_f32([w], down[i % count])[0] for i, w in enumerate(q)], 4)
    return h


def _fwht16(d):
    """1, 2 and 5 vectors of 16: +-[0.5, 1) everywhere."""
    h = 0xCBF29CE484222325
    for n in (1, 2, 5):
        for _ in range(n):
            h = _fnv(h, of.fwht16(d.f32(16)), 4)
    return h


JSON_ALPHABET = b'{}[]:,"\\ \t\n\rabc019.-xyz"\\\\"true!'
# good units first (ASCII, 2, 3 and 4 bytes), then what must be refused: a lead byte alone, a
# continuation alone, an overlong form, a surrogate, a code point above U+10FFFF
UTF8_GOOD = [b"a", "\u00e9".encode(), "\u20ac".encode(), "\U0001f600".encode()]
UTF8_BAD = [b"\xc3", b"\x80", b"\xc0\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80"]
START = 0xCBF29CE484222325


def _pick(d, n):
    return (d.next() >> 16) % n


def _json():
    """8 documents of 8 blocks, in a call of 3 and one of 5: each count, its positions, the error."""
    d, h = Draw(), START
    for _ in range(8):
        data, state, at = bytes(JSON_ALPHABET[_pick(d, 32)] for _ in range(512)), (0, 0, 0, 0), 0
        for blocks in (3, 5):
            pos, state = oracle.json_index(data[:64 * (at + blocks)], 0)
            pos = [p for p in pos if p >= 64 * at]
            h = _fnv(_fnv(h, [len(pos)], 8), pos, 4)
            at += blocks
        h = _fnv(h, [int(state[3] != 0)], 1)
    return h


def _utf8():
    d, h, seen = Draw(), START, set()
    for _ in range(128):
        text = b""
        for _ in range(_pick(d, 90)):
            r = _pick(d, 64)
            text += UTF8_BAD[_pick(d, 5)] if r == 0 else UTF8_GOOD[r % 4]
        seen.add(oracle.utf8_valid(text))
        h = _fnv(h, [oracle.utf8_valid(text)], 1)
    assert seen == {0, 1}
    return h


def _numbers():
    d, h, seen = Draw(), START, set()
    for _ in range(256):
        digits = bytearray(0x30 + _pick(d, 10) for _ in range(8))
        r = _pick(d, 32)
        if r < 8:
            digits[r] = b"/:"[_pick(d, 2)]
        ok = oracle.is_eight_digits(bytes(digits))
        seen.add(ok)
        h = _fnv(h, [ok], 1)
        if ok:
            h = _fnv(h, [int(digits)], 4)
    assert seen == {0, 1}
    return h


def _strings():
    d, h = Draw(), START
    for _ in range(64):
        data = bytes(JSON_ALPHABET[_pick(d, 32)] for _ in range(32))
        h = _fnv(_fnv(h, [oracle.copy_and_find(data)], 8), data, 1)
    return h


def _signatures():
    d = [Draw() for _ in range(4)]
    return {
        "json": _json(), "utf8": _utf8(), "numbers": _numbers(), "strings": _strings(),
        "fft": _fft(d[0].f32, d[0].f32, of.fft_complex, 4),
        "conv": _conv(d[1].f32, d[1].f32, of.conv13),
        "fft16": _fft(lambda n: d[2].ints(n, 23170), lambda n: d[2].ints(n, 32767), of.fft_q15, 2),
        "conv16": _conv(lambda n: d[3].ints(n, 32767), lambda n: d[3].ints(n, 387), of.conv13_q15),
        "gs7": _gs7(Draw()), "turns": _turns(Draw()), "mollify27": _mollify27(Draw()),
        "transpose": _transpose(Draw()), "biquad8": _biquad8(Draw()), "rfft": _rfft(Draw()), "shallow": _shallow(Draw()),
        "convert": _convert(Draw()), "fwht16": _fwht16(Draw()),
    }


@pytest.fixture(scope="module")
def signatures():
    return _signatures()


TRANSFORMS = {"fft", "conv", "fft16", "conv16", "gs7", "turns", "mollify27", "transpose", "biquad8", "rfft", "shallow", "convert", "fwht16"}     # Odin's harness compares those with the scalar loops


@pytest.mark.parametrize("path,form,absent", [
    ("harness/rust/src/lib.rs", r"const SIGN_{}: u64 = (0x\w+);", set()),
    ("harness/cpp/smoke.cpp", r"constexpr std::uint64_t SIGN_{} = (0x\w+)u;", set()),
    ("harness/odin/tests/main.odin", r"SIGN_{} :: u64\((0x\w+)\)", TRANSFORMS)])
def test_harness_constants(signatures, path, form, absent):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        text = fh.read()
    for name, want in signatures.items():
        if name in absent:
            continue
        got = re.search(form.format(name.upper()), text)
        assert got and int(got[1], 16) == want, (path, name, hex(want))
