"""f32 to 16-bit fixed point and back (nvol/kernels/convert.py): the interpreter on both architectures, and every native
backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64), against the scalar loops of mirai's
fft_batch and conv13 (nvol/oracle_fft.py) bit for bit, and the promises for what those leave undefined.

The arrays: every length from 0 to 72, over two steps of the longest, the clients' and longer ones; the batches, 0 to 9 rows
of 0 to 64 columns and the client's 512. To i16: signals at their exponent, products at every half and at its two
neighbours, at the ends of i16, tiny, wide, infinite and NaN. Back: every i16, i32 whose conversion is a tie, scales that
give subnormals, zeros of both signs and infinities. A greatest magnitude: at each place, with NaN of either sign,
signalling ones too, beside it. Every value on the way to i16 has one answer; a NaN product on the way back compares as one."""
import ctypes
import functools
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32, is_nan, to_f32
from nvol.interp import Interpreter
from nvol.kernels import build_modules
from nvol.kernels.convert import BATCH, FROM_I32, FROM_Q15, MAX, NAMES, TO_Q15
from test_differential import _guarded
from test_transpose import Watched

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ, U32 = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32
MINUS, INF, NAN = 0x8000_0000, 0x7F80_0000, 0x7FC0_0000
NANS = (NAN, NAN | MINUS, 0x7F80_0001, 0xFFBF_FFFF, 0x7FFF_FFFF)          # quiet and signalling, of both signs
SPECIAL = (0, MINUS, 1, MINUS | 1, 0x007F_FFFF, 0x0080_0000, 0x7F7F_FFFF, 0xFF7F_FFFF, 0x3F80_0000, 0xBF80_0000)
bits = from_f32
ONE = bits(1.0)
LENGTHS = tuple(range(73)) + (100, 127, 169, 255, 256, 257, 1000)       # 169: the taps of the correlation
SHAPES = tuple((rows, count) for rows in (0, 1, 2, 3, 4, 5, 9) for count in (0, 16, 32, 48, 64))
KINDS = {TO_Q15: ("signal", "halves", "ends", "tiny", "wide", "infinite"), FROM_Q15: ("signal", "extremes", "tiny", "infinite"),
         FROM_I32: ("signal", "extremes", "ties", "tiny", "infinite"), MAX: ("signal", "zeros", "tiny", "wide", "infinite")}


def _pack(words, size):
    return b"".join((x & (1 << 8 * size) - 1).to_bytes(size, "little") for x in words)


def _unpack(data, size, signed):
    return [int.from_bytes(data[i:i + size], "little", signed=signed) for i in range(0, len(data), size)]


def _base(name):
    return name.removesuffix(BATCH)


def _any(rng):
    return rng.choice(SPECIAL) if rng.random() < 0.2 else bits(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-140, 128))


def _near_half(rng):
    """n + 1/2, or the f32 under or over it, of either sign, n within i16."""
    n = rng.choice([0, 0, 1, 2, rng.randrange(32768), 32766, 32767])
    return (bits(n + 0.5) + rng.choice([-1, 0, 0, 1])) | rng.getrandbits(1) << 31


def _near_end(rng):
    x = rng.choice([32767.0, 32767.5, 32768.0, 32768.5, 32769.0, 65536.0, 2.0 ** 31, 2.0 ** 32, 1e30])
    return (bits(x) + rng.choice([-1, 0, 1])) | rng.getrandbits(1) << 31


class Case:
    """The inputs of one call: n values of src with one scale, or rows of count columns with one each."""

    def __init__(self, rng, name, kind, n=None, shape=None):
        self.name, self.base, self.kind = name, _base(name), kind
        self.rows, self.count = shape or (n, 1)
        self.batch, self.n = shape is not None, self.rows * self.count
        self.scales = [] if self.base == MAX else [self.scale(rng) for _ in range(self.count)]
        self.src = [self.value(rng) for _ in range(self.n)]
        if self.base == TO_Q15 and kind == "signal":        # each column at its own exponent, as the client does
            for t in range(self.count):
                top = to_f32(of.max_abs(self.src[t::self.count]))
                self.scales[t] = bits(23170 / top) if top > 0 else 0

    def scale(self, rng):
        if self.base == TO_Q15:
            return {"halves": ONE, "ends": rng.choice([ONE, ONE, ONE | MINUS, bits(1e4)]), "tiny": rng.choice([ONE, bits(1e-3)]),
                    "wide": _any(rng), "infinite": rng.choice([ONE, INF, NAN, 0])}.get(self.kind, ONE)
        return {"tiny": rng.choice([bits(1e-40), 1, bits(1e-44) | MINUS]), "infinite": rng.choice([INF, INF | MINUS, NAN, bits(1e36)]),
                "extremes": rng.choice([0, MINUS, bits(-0.1), ONE])}.get(self.kind, bits(rng.uniform(1e-7, 1e-2)))

    def value(self, rng):
        kind = self.kind
        if self.base in (TO_Q15, MAX):
            if kind == "signal":
                return bits(rng.uniform(-1, 1))
            if kind == "halves":
                return _near_half(rng)
            if kind == "ends":
                return _near_end(rng)
            if kind == "zeros":
                return rng.choice([0, MINUS])
            if kind == "tiny":
                return rng.choice([rng.getrandbits(23), rng.randrange(4), bits(1e-37)]) | rng.getrandbits(1) << 31
            if kind == "infinite" and rng.random() < 0.4:
                return rng.choice([INF, INF | MINUS, *NANS])
            return _any(rng)
        size = 15 if self.base == FROM_Q15 else 31
        if kind == "extremes" or kind == "infinite":
            return rng.choice([-(1 << size), 1 - (1 << size), -1, 0, 1, (1 << size) - 1])
        if kind == "ties":                                  # half a unit of the f32 between two of them, and beside it
            e = rng.randrange(1, 8)
            return ((rng.randrange(1 << 23, 1 << 24) * 2 + 1) * (1 << e - 1) + rng.choice([-1, 0, 0, 1])) * rng.choice([-1, 1])
        return rng.randrange(-(1 << size), 1 << size)

    # the arrays, as bytes
    def inputs(self):
        src = _pack(self.src, 2 if self.base == FROM_Q15 else 4)
        return [src, _pack(self.scales, 4)] if self.batch and self.base != MAX else [src]

    def out_bytes(self):
        return 4 * self.count if self.base == MAX else (2 if self.base == TO_Q15 else 4) * self.n

    def arguments(self, out, *inputs):
        scale = [] if self.batch or self.base == MAX else self.scales
        return [out, *inputs, *scale] + ([self.rows, self.count] if self.batch else [self.n])

    def output(self, data):
        return _unpack(data, 2, True) if self.base == TO_Q15 else _unpack(data, 4, False)

    @functools.cached_property
    def want(self):
        f = {TO_Q15: of.f32_to_q15, FROM_Q15: of.int_to_f32, FROM_I32: of.int_to_f32, MAX: lambda src: [of.max_abs(src)]}[self.base]
        columns = [f(self.src[t::self.count], *self.scales[t:t + 1]) for t in range(self.count)]
        return [x for row in zip(*columns) for x in row]

    def check(self, data, tag=()):
        got = self.output(data)
        if got != self.want:
            nans = self.base in (FROM_Q15, FROM_I32)
            bad = [(i, a, b) for i, (a, b) in enumerate(zip(got, self.want)) if a != b and not (nans and is_nan(a) and is_nan(b))]
            assert not bad and len(got) == len(self.want), \
                (self.name, self.kind, self.rows, self.count, tag, "value, got, want", bad[:4], [hex(s) for s in self.scales[:4]])


@functools.cache
def _cases(seed, lengths, shapes, kinds=None):
    """Every kernel with every length or shape and every kind of data: the same for each backend and path."""
    rng = random.Random(seed)
    out = []
    for name in NAMES:
        for kind in kinds or KINDS[_base(name)]:
            if name.endswith(BATCH):
                out += [Case(rng, name, kind, shape=s) for s in shapes]
            else:
                out += [Case(rng, name, kind, n=n) for n in lengths]
    return out


def test_oracle():
    """The oracle by hand. Halves go away from zero: 0.5, 1.5, 2.5 to 1, 2, 3, and their negatives; the f32 on each side of a
    half to its own side; past the ends, the ends. 3 at a half gives 1.5. 2^24 + 1 is a tie of the f32, to even."""
    f = lambda *v: [bits(float(x)) for x in v]
    assert of.f32_to_q15(f(0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 0.49, -0.51), ONE) == [1, -1, 2, -2, 3, -3, 0, -1]
    under, over = 0x3EFF_FFFF, 0x3F00_0001                  # of a half
    assert of.f32_to_q15([under, under | MINUS, over, 0x3FBF_FFFF, 0x3FC0_0000], ONE) == [0, 0, 1, 1, 2]
    assert of.f32_to_q15(f(32767.4, 32767.5, -32768.4, -32768.5, 1e9) + [INF, INF | MINUS, NAN, MINUS], ONE) == \
        [32767, 32767, -32768, -32768, 32767, 32767, -32768, 0, 0]
    assert of.f32_to_q15(f(1, 3), bits(2.5)) == [3, 8]      # 7.5 to 8
    assert of.int_to_f32([3, -4, 0], bits(0.5)) == f(1.5, -2, 0)
    assert of.int_to_f32([(1 << 24) + 1, (1 << 24) + 3], ONE) == f(1 << 24, (1 << 24) + 4)
    assert of.max_abs(f(1, -3, 2)) == bits(3.0) and of.max_abs([]) == of.max_abs([MINUS]) == 0
    assert of.max_abs([bits(1.0), NAN, bits(-0.5)]) == ONE and of.max_abs([INF | MINUS, NAN]) == INF
    for x in (0.1, 0.5, 1.5, 7.49, 1e3, 8388607.5, 1e9):    # round_f32 itself
        assert to_f32(of.round_f32(bits(x))) == int(to_f32(bits(x)) + 0.5) == -to_f32(of.round_f32(bits(-x)))


def test_the_cases_reach_their_edges():
    """The products of the kind "halves" have ties and both of their neighbours, those of "ends" go past both ends, and the
    conversions of "ties" round both ways."""
    cases = _cases(2, LENGTHS, SHAPES)
    products = lambda kind: {of._mul(x, c.scales[i % c.count]) for c in cases if c.base == TO_Q15 and c.kind == kind for i, x in enumerate(c.src)}
    halves = products("halves")
    for x in (0x3F00_0000, 0x3EFF_FFFF, 0x3F00_0001, 0x3FC0_0000, 0x3FBF_FFFF):
        assert {x, x | MINUS} <= halves, hex(x)
    ends = {to_f32(x) for x in products("ends")}
    assert {32767.5, -32767.5, 32768.0, -32768.0, -32768.5, 2.0 ** 31, -2.0 ** 31} <= ends and max(ends) > 1e29 and min(ends) < -1e29
    rounded = {(int(to_f32(bits(float(x)))) > x) - (int(to_f32(bits(float(x)))) < x) for c in cases if c.kind == "ties" for x in c.src}
    assert rounded == {-1, 0, 1}


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """The oracle's values; the bytes read and written are the documented ones and no other. The least of two operands runs
    with both answers it may give for a NaN (nvol/floats.py). A pointer past an array's end is undefined behaviour, which
    the interpreter refuses."""
    mod = build_modules(["convert"])[arch]
    lengths = tuple(range(20)) + (31, 32, 33, 40, 63, 64, 65, 73, 80)
    cases = _cases(1, lengths, ((0, 16), (3, 0), (1, 16), (3, 16), (2, 32), (5, 48)))
    base = (0x100000, 0x200000, 0x300000)
    for case in cases:
        inputs, size = case.inputs(), case.out_bytes()
        for wide in ((True, False) if arch == "x86_64" else (None,)):
            for other in (False, True) if case.base == TO_Q15 else (False,):
                mem = Watched(bytes([0xEE]) * size, base[0])
                for data, at in zip(inputs, base[1:]):
                    mem.add(data, at)
                arguments = case.arguments(*base[:1 + len(inputs)])
                assert Interpreter(mod, mem, {"avx2": wide, "min_other": other}).call(case.name, arguments) == 0
                tag = (case.name, case.kind, case.rows, case.count, arch, wide)
                read = {at + i for data, at in zip(inputs, base[1:]) for i in range(len(data) if case.n else 0)}
                assert mem.seen == read, tag
                assert mem.written == set(range(base[0], base[0] + size)), tag
                case.check(mem.region(base[0])[:size], tag)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for name in NAMES:
        f = getattr(L, name)
        scale = [] if _base(name) == MAX else [P] if name.endswith(BATCH) else [U32]
        f.argtypes = [P, P] + scale + ([SZ, SZ] if name.endswith(BATCH) else [SZ])
        f.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, case, shifts=(0, 0, 0)):
    """The output's bytes, each array between two guards of 64 bytes, moved by its shift from an aligned address."""
    guard, held = bytes([0xEE]) * 64, []
    size = case.out_bytes()
    for data, shift in zip([bytes([0xEE]) * size] + case.inputs(), shifts):
        data = guard + data + guard
        buf = ctypes.create_string_buffer(len(data) + 128)
        start = (ctypes.addressof(buf) + 63 & ~63) + shift
        ctypes.memmove(start, data, len(data))
        held.append((buf, start, data))
    assert getattr(L, case.name)(*case.arguments(*(start + 64 for _, start, _ in held))) == 0
    got, *after = (ctypes.string_at(start, len(data)) for _, start, data in held)
    tag = (case.name, case.kind, case.rows, case.count)
    assert got[:64] == guard and got[64 + size:] == guard, (tag, "wrote outside")
    assert after == [data for _, _, data in held[1:]], (tag, "wrote to an input")
    return got[64:64 + size]


def test_against_scalar(lib):
    for case in _cases(2, LENGTHS, SHAPES) + _cases(3, (4096,), ((512, 16), (512, 32), (255, 64)), ("signal",)):
        case.check(_run(lib, case))


def test_nothing_to_do(lib):
    """With no value nothing is read, and nothing written but the greatest magnitudes, +0: the other pointers go nowhere."""
    assert lib.nvol_f32_to_q15(8, 8, ONE, 0) == lib.nvol_q15_to_f32(8, 8, ONE, 0) == lib.nvol_i32_to_f32(8, 8, ONE, 0) == 0
    for rows, count in ((0, 16), (4, 0), (0, 0)):
        assert lib.nvol_f32_to_q15_batch(8, 8, 8, rows, count) == lib.nvol_q15_to_f32_batch(8, 8, 8, rows, count) == 0
    tops = ctypes.create_string_buffer(b"\xEE" * 68, 68)
    assert lib.nvol_max_abs_f32(tops, 8, 0) == 0 and tops.raw == bytes(4) + b"\xEE" * 64
    assert lib.nvol_max_abs_f32_batch(tops, 8, 0, 16) == 0 and tops.raw == bytes(64) + b"\xEE" * 4
    assert lib.nvol_max_abs_f32_batch(8, 8, 5, 0) == 0


def test_unaligned(lib):
    """Each array at its own misalignment, a value's own bytes included."""
    for shifts in ((4, 0, 0), (0, 4, 0), (0, 0, 4), (2, 0, 0), (0, 2, 0), (1, 2, 3), (16, 8, 20), (31, 17, 5)):
        for case in _cases(4, (1, 3, 5, 7, 8, 13, 16, 29, 71), ((1, 16), (3, 32), (4, 48))):
            case.check(_run(lib, case, shifts), shifts)


def test_page_boundaries(lib):
    """Every array at the start, then at the end, of a page between two without access: a read or a write past either end
    faults."""
    pages = [_guarded(4096) for _ in range(3)]
    for at_end in (False, True):
        for case in _cases(5, tuple(range(73)) + (1024,), SHAPES + ((16, 64), (64, 16)), ("signal",)):
            sizes = [case.out_bytes()] + [len(d) for d in case.inputs()]
            at = [page + (size - n if at_end else 0) for (page, size, _), n in zip(pages, sizes)]
            for p, d in zip(at[1:], case.inputs()):
                ctypes.memmove(p, d, len(d))
            assert getattr(lib, case.name)(*case.arguments(*at)) == 0
            case.check(ctypes.string_at(at[0], sizes[0]), at_end)


def test_every_half(lib):
    """n + 1/2 and the f32 on each side of it, of both signs, for every n of i16 and past its ends: three hundred
    thousand products, 0.49999997 among them, each to the side Odin's math.round takes."""
    src = [w | s for n in range(32769) for w in range(bits(n + 0.5) - 1, bits(n + 0.5) + 2) for s in (0, MINUS)]
    want = [max(-32768, min(32767, n + (k > 0))) * (-1 if s else 1) if n + (k > 0) < 32768 else (-32768 if s else 32767)
            for n in range(32769) for k in range(3) for s in (0, 1)]
    out = ctypes.create_string_buffer(2 * len(src))
    assert lib.nvol_f32_to_q15(out, _pack(src, 4), ONE, len(src)) == 0
    got = _unpack(out.raw, 2, True)
    assert got == want, [(hex(src[i]), got[i], want[i]) for i in range(len(src)) if got[i] != want[i]][:4]


def test_every_i16(lib):
    """Every i16 back to f32, by scales that give the usual values, subnormals and infinities, and there and back
    at 2^-15: the i16 it was."""
    src = list(range(-32768, 32768))
    data, out = _pack(src, 2), ctypes.create_string_buffer(4 * 65536)
    for scale in (bits(2.0 ** -15), bits(1 / 23170), bits(-0.3), bits(1e-41), bits(1e35)):
        assert lib.nvol_q15_to_f32(out, data, scale, 65536) == 0
        assert _unpack(out.raw, 4, False) == of.int_to_f32(src, scale), hex(scale)
    assert lib.nvol_q15_to_f32(out, data, bits(2.0 ** -15), 65536) == 0
    back = ctypes.create_string_buffer(2 * 65536)
    assert lib.nvol_f32_to_q15(back, out, bits(2.0 ** 15), 65536) == 0
    assert back.raw == data


def test_the_greatest_anywhere(lib):
    """The greatest magnitude at each place of an array and of a batch, of either sign, a NaN just before it, just after it
    or in every other place."""
    rng = random.Random(6)
    for name, rows, count in ((MAX, 37, 1), (MAX, 70, 1), (MAX, 3, 1), (MAX + BATCH, 7, 32)):
        n = rows * count
        for i in range(n):
            case = Case(rng, name, "signal", **({"n": n} if count == 1 else {"shape": (rows, count)}))
            case.src[i] = bits(rng.choice([-1.5, 1.5]))
            around = i % 4
            for j in {0: (), 1: (i - count,), 2: (i + count,), 3: range(i % count, n, count)}[around]:
                if 0 <= j < n and j != i:
                    case.src[j] = rng.choice(NANS)
            assert case.want[i % count] == bits(1.5)
            case.check(_run(lib, case), (i, around))


def test_columns_and_values_do_not_mix(lib):
    """A NaN on the way to i16 gives one 0 and changes no other value, wherever it falls; in a column, only that column's
    greatest magnitude and scale are its own."""
    rng = random.Random(7)
    for n in (5, 8, 23, 40):
        for i in range(n):
            case = Case(rng, TO_Q15, "signal", n=n)
            clean = case.output(_run(lib, case))
            case.src[i] = rng.choice(NANS)
            got = case.output(_run(lib, case))
            assert got[i] == 0 and got[:i] + got[i + 1:] == clean[:i] + clean[i + 1:], (n, i)
    for t in range(32):
        for name in (TO_Q15 + BATCH, FROM_Q15 + BATCH):
            case = Case(rng, name, "signal", shape=(4, 32))
            clean = case.output(_run(lib, case))
            case.scales[t] = 0
            got = case.output(_run(lib, case))
            assert [x for i, x in enumerate(got) if i % 32 != t] == [x for i, x in enumerate(clean) if i % 32 != t], (name, t)
            assert set(got[t::32]) <= {0, MINUS}, (name, t)


def test_the_two_clients(lib):
    """What mirai's fft_batch and conv13 did in Q15, with these kernels in place of the scalar loops around the integer ones:
    the bits of the scalar loops, and transforms and sums that come near the exact ones."""
    rng = random.Random(8)
    m, count = 64, 16
    signals = [[bits(rng.uniform(-1, 1) * 10.0 ** (t - 8)) for _ in range(2 * m)] for t in range(count - 1)] + [[0] * 2 * m]
    planar = _pack(of.to_planar(signals), 4)
    tops, q15, back = (ctypes.create_string_buffer(k) for k in (4 * count, 4 * m * count, 8 * m * count))
    assert lib.nvol_max_abs_f32_batch(tops, planar, 2 * m, count) == 0
    scale = [bits(23170 / to_f32(x)) if x else 0 for x in _unpack(tops.raw, 4, False)]
    assert lib.nvol_f32_to_q15_batch(q15, planar, _pack(scale, 4), 2 * m, count) == 0
    fft = lib.nvol_fft_complex_batch_q15
    fft.argtypes, fft.restype = [P, SZ, SZ, P, P, U32], SZ
    assert fft(q15, m, count, _pack(of.bit_reverse(m), 4), _pack(of.twiddles_q15(m), 2), 0) == 0
    undo = [bits(m / to_f32(s)) if s else 0 for s in scale]
    assert lib.nvol_q15_to_f32_batch(back, q15, _pack(undo, 4), 2 * m, count) == 0
    got = of.from_planar(_unpack(back.raw, 4, False), count)
    for t, signal in enumerate(signals):
        s = bits(23170 / max(abs(to_f32(x)) for x in signal)) if any(signal) else 0
        exact = of.fft_q15(of.f32_to_q15(signal, s), of.bit_reverse(m), of.twiddles_q15(m), False)
        assert got[t] == of.int_to_f32(exact, undo[t]), t
        near = of.fft_complex(signal, of.bit_reverse(m), of.twiddles(m), False)
        size = max(abs(to_f32(x)) for x in near)
        assert all(abs(to_f32(a) - to_f32(b)) <= 0.02 * size for a, b in zip(got[t], near)), t

    w, h = 16, 5
    field = [bits(rng.uniform(-0.01, 0.01)) for _ in range((w + 12) * (h + 12))]
    taps = [bits(rng.uniform(-1, 1)) for _ in range(169)]
    top = ctypes.create_string_buffer(4)
    s, t = [], []
    for values, into in ((field, s), (taps, t)):
        assert lib.nvol_max_abs_f32(top, _pack(values, 4), len(values)) == 0
        greatest = to_f32(int.from_bytes(top.raw, "little"))
        into.append(bits(min(32767 / greatest, 65450 / sum(abs(to_f32(x)) for x in values) if into is t else 1e30)))
        q = ctypes.create_string_buffer(2 * len(values))
        assert lib.nvol_f32_to_q15(q, _pack(values, 4), into[0], len(values)) == 0
        assert _unpack(q.raw, 2, True) == of.f32_to_q15(values, into[0])
        into.append(q)
    sums, out = ctypes.create_string_buffer(4 * w * h), ctypes.create_string_buffer(4 * w * h)
    conv = lib.nvol_conv13_q15
    conv.argtypes, conv.restype = [P, P, P, SZ, SZ], SZ
    assert conv(sums, s[1], t[1], w, h) == 0
    undo = bits(1 / (to_f32(s[0]) * to_f32(t[0])))
    assert lib.nvol_i32_to_f32(out, sums, undo, w * h) == 0
    got = _unpack(out.raw, 4, False)
    assert got == of.int_to_f32(_unpack(sums.raw, 4, True), undo)
    near = of.conv13(field, taps, w, h)
    assert all(abs(to_f32(a) - to_f32(b)) < 1e-4 for a, b in zip(got, near))
