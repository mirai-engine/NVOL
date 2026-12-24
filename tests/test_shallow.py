"""The rows of a sheet of shallow water, the limited slopes and the velocities (nvol/kernels/shallow.py): the interpreter
on both architectures, and every native backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on
aarch64), against the scalar loops of mirai's shallow_step (nvol/oracle_fft.py) bit for bit.

The rows: every length from 0 to 40, the client's 32 among them, and longer ones. The slopes: neighbours that rise, fall,
peak, are equal or opposite, the three slopes tied, zeros of both signs, subnormals, differences that overflow, infinities
and NaN, with steps and thetas from the least to the greatest the contract allows. The velocities: depths over and under
the threshold, at it to the bit and one unit to each side, 0, negative, subnormal, infinite and NaN. A slope is never a
NaN; a velocity that is one compares as one, since which is not specified."""
import ctypes
import dataclasses
import functools
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32, is_nan, to_f32
from nvol.interp import Interpreter
from nvol.kernels import build_modules
from nvol.kernels.shallow import SLOPES, VELOCITY
from nvol.primitives import PRIMS
from test_differential import _guarded
from test_transpose import Watched, _bytes, _list

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ, U32 = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32
NAMES = (SLOPES, VELOCITY)
LENGTHS = tuple(range(41)) + (63, 64, 65, 100, 255, 256)
MINUS, INF, NAN = 0x8000_0000, 0x7F80_0000, 0x7FC0_0000
SPECIAL = (0, MINUS, 1, MINUS | 1, 0x007F_FFFF, 0x0080_0000, 0x7F7F_FFFF, 0xFF7F_FFFF, 0x3F80_0000, 0xBF80_0000)
KINDS = {SLOPES: ("waves", "mixed", "equal", "ties", "subnormal", "wide", "infinite"),
         VELOCITY: ("deep", "shore", "threshold", "zeros", "negative", "subnormal", "wide", "infinite")}
bits = from_f32


def _wide(rng):
    if rng.random() < 0.2:
        return rng.choice(SPECIAL)
    return bits(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-140, 128))


class Row:
    """A row of n cells of one kernel: its input arrays and its scalars, as f32 bits. No kind but "infinite" has an
    infinity or a NaN in its inputs."""

    def __init__(self, rng, name, n, kind):
        self.name, self.n, self.kind = name, n, kind
        if name == SLOPES:
            cells = [self.slope_cell(rng, kind) for _ in range(n)]
            dx, theta = 0.2 / 32, 1.3                                   # mirai's
            if kind == "ties":                                          # a = b = c in a cell of even steps
                dx, theta = 0.25, 1.0
            elif kind == "subnormal":                                   # quotients that round to 0, or not
                dx, theta = rng.choice([(1.0, 1.3), (3.0, 0.4), (0.01, 1.0), (8.0, 2.0)])
            elif kind != "waves":
                dx = rng.choice([dx, 1.0, 1e-40, 1.7e38, 3e-20])
                theta = rng.choice([theta, 1.0, 2.0, 1e-30, 1e30])
            self.scalars = [bits(dx), bits(theta)]
        else:
            self.scalars = [bits(1e-4 ** 4) if kind in ("deep", "shore", "zeros") else
                            bits(rng.choice([1e-16, 1.0, 1e-38, 1e-44, 1e30]))]
            cells = [self.velocity_cell(rng, kind) for _ in range(n)]
        self.arrays = [list(a) for a in zip(*cells)] if n else [[] for _ in range(3 if name == SLOPES else 2)]

    @staticmethod
    def slope_cell(rng, kind):
        if kind == "waves":
            m = rng.uniform(0, 0.02)
            return [bits(m + rng.uniform(-1e-3, 1e-3)), bits(m), bits(m + rng.uniform(-1e-3, 1e-3))]
        if kind == "equal":                                             # neighbours equal or opposite, zeros of both signs
            x = rng.choice([0, 0x3F80_0000, 0x3DCC_CCCD])
            return [rng.choice([x, x | MINUS, 0, MINUS]) for _ in range(3)]
        if kind == "ties":
            m, step = rng.randrange(-8, 8), rng.choice([-2, -1, 0, 1, 2])
            return [bits(float(v)) for v in (m - step, m, m + rng.choice([step, step, 2 * step, -step]))]
        if kind == "subnormal":
            return [rng.randrange(12) | rng.getrandbits(1) << 31 for _ in range(3)]
        cell = [_wide(rng) for _ in range(3)]
        if kind == "mixed":
            cell = sorted(cell, key=to_f32, reverse=rng.random() < 0.5)    # the three agree
        if kind == "infinite" and rng.random() < 0.7:
            for k in rng.sample(range(3), rng.randrange(1, 4)):
                cell[k] = rng.choice([INF, INF | MINUS, NAN])
        return cell

    def velocity_cell(self, rng, kind):
        h, q = bits(rng.uniform(0.001, 0.02)), bits(rng.uniform(-1e-3, 1e-3))
        if kind == "shore" and rng.random() < 0.4:
            h = rng.choice([0, bits(rng.uniform(0, 1e-4))])
        elif kind == "threshold":                                       # the least h with h^4 >= eps, and its neighbours
            h = self.least_deep(self.scalars[0]) + rng.choice([-1, 0, 0, 1]) | rng.getrandbits(1) << 31
        elif kind == "zeros":
            h, q = rng.choice([0, MINUS, h]), rng.choice([0, MINUS, q])
        elif kind == "negative":
            h |= MINUS
        elif kind == "subnormal":
            h, q = (rng.choice([rng.getrandbits(23), bits(1e-10 * rng.uniform(0.5, 2))]) | rng.getrandbits(1) << 31 for _ in "hq")
        elif kind in ("wide", "infinite"):
            h, q = _wide(rng), _wide(rng)
            if kind == "infinite" and rng.random() < 0.5:
                h, q = rng.choice([(h, v) for v in (INF, INF | MINUS, NAN)] + [(v, q) for v in (INF, INF | MINUS, NAN)])
        return h, q

    @staticmethod
    @functools.cache
    def least_deep(eps):
        low, high = 0, INF
        while high - low > 1:
            mid = (low + high) // 2
            low, high = (low, mid) if to_f32(_fourth(mid)) >= to_f32(eps) else (mid, high)
        return high

    def want(self):
        out = (of.minmod_slopes if self.name == SLOPES else of.shallow_velocity)(*self.arrays, *self.scalars)
        assert self.name == VELOCITY or not any(map(is_nan, out))
        return out


def _fourth(h):
    return of._mul(of._mul(of._mul(h, h), h), h)


def _check(row, got, want, tag=()):
    if got != want:
        bad = [(i, [hex(a[i]) for a in row.arrays], hex(a), hex(b)) for i, (a, b) in enumerate(zip(got, want))
               if a != b and not (is_nan(a) and is_nan(b) and row.name == VELOCITY)]
        assert not bad and len(got) == len(want), \
            (row.name, row.n, row.kind, [hex(s) for s in row.scalars], tag, "cell, inputs, got, want", bad[:4])


@functools.cache
def _rows(seed, lengths, kinds=None):
    """[(a row, what the scalar loop makes of it)] for both kernels: the same for each backend and path."""
    rng = random.Random(seed)
    rows = [Row(rng, name, n, kind) for name in NAMES for n in lengths for kind in kinds or KINDS[name]]
    return [(row, row.want()) for row in rows]


def test_oracle():
    """The oracle by hand. dx = 1/2 and theta = 1.5, cells 1, 2, 4: a = 3, b = 3, c = 6, so 3; 1, 3, 4: 6, 3, 3, so 3; 0, 4,
    5: 12, 5, 3, so 3; and each of them falling. A peak, a step and a flat give +0. The velocity of 6 over 2 is 3; under the
    threshold, with h = 1, q = 5, eps = 7: sqrt(2) 5 / sqrt(8) = 5/2, and at eps = 1 the threshold is met: 5."""
    f = lambda *v: [bits(float(x)) for x in v]
    rising = f(1, 1, 0), f(2, 3, 4), f(4, 4, 5)
    assert of.minmod_slopes(*rising, *f(0.5, 1.5)) == f(3, 3, 3)
    assert of.minmod_slopes(*reversed(rising), *f(0.5, 1.5)) == f(-3, -3, -3)
    assert of.minmod_slopes(f(1, 1, 1, 0), f(2, 1, 1, -1), f(1, 2, 1, 0), *f(1, 1)) == [0] * 4
    assert of.minmod_slopes([NAN, 0, 0, INF], [0, NAN, 0, INF], [0, 0, NAN, 0], *f(1, 1)) == [0] * 4
    assert of.shallow_velocity(f(2, -2), f(6, 6), *f(1)) == f(3, -3)
    assert abs(to_f32(of.shallow_velocity(f(1), f(5), *f(7))[0]) - 2.5) < 3e-7
    assert of.shallow_velocity(f(1), f(5), *f(1)) == f(5)
    assert of.shallow_velocity([0, 0, MINUS], f(3, -3, 3), *f(1e-16)) == [0, MINUS, MINUS]


def test_the_threshold_is_met():
    """The rows of the kind "threshold" have cells just under it, at the first depth over it, and, for an eps that is a
    fourth power itself, cells where h^4 is eps to the bit."""
    for eps in (bits(1e-16), bits(1.0), bits(1e30)):
        h = Row.least_deep(eps)
        assert to_f32(_fourth(h - 1)) < to_f32(eps) <= to_f32(_fourth(h)), hex(eps)
    assert _fourth(Row.least_deep(bits(1.0))) == bits(1.0)
    rows = [row for row, _ in _rows(2, LENGTHS) if row.kind == "threshold"]
    seen = {(to_f32(_fourth(h)) > to_f32(e)) - (to_f32(_fourth(h)) < to_f32(e)) for row in rows for h in row.arrays[0] for e in row.scalars}
    assert seen == {-1, 0, 1}


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch, monkeypatch):
    """The oracle's bits; the bytes read are those of the n cells of each input, the ones written those of out. The least
    of two operands runs with both of the answers it may give where it is not specified (nvol/floats.py), and no lane
    is divided by 0, discarded or not."""
    mod = build_modules(["shallow"])[arch]
    divide = PRIMS["vdivf32"]

    def checked(c, a, b):
        assert all(w & 0x7FFF_FFFF for w in _list(bytes(b))), "a division by 0"
        return divide.ref(c, a, b)
    monkeypatch.setitem(PRIMS, "vdivf32", dataclasses.replace(divide, ref=checked))
    base = [0x100000 * (k + 1) for k in range(4)]
    for row, want in _rows(1, tuple(range(18)) + (23, 32, 33)):
        for wide in ((True, False) if arch == "x86_64" else (None,)):
            for other in (False, True):
                mem = Watched(bytes([0xEE]) * 4 * row.n, base[0])
                for data, at in zip(row.arrays, base[1:]):
                    mem.add(_bytes(data), at)
                at = base[:1 + len(row.arrays)]
                assert Interpreter(mod, mem, {"avx2": wide, "min_other": other}).call(row.name, at + row.scalars + [row.n]) == 0
                tag = (arch, wide, other)
                assert mem.seen == {p + i for p in at[1:] for i in range(4 * row.n)}, (row.name, row.n, tag)
                assert mem.written == {at[0] + i for i in range(4 * row.n)}, (row.name, row.n, tag)
                _check(row, _list(mem.region(at[0])), want, tag)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for name, arrays, scalars in ((SLOPES, 4, 2), (VELOCITY, 3, 1)):
        f = getattr(L, name)
        f.argtypes = [P] * arrays + [U32] * scalars + [SZ]
        f.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, row, shifts=(0, 0, 0, 0)):
    """The output row, each array between two guards of 64 bytes, moved by its shift from an aligned address."""
    guard, held = bytes([0xEE]) * 64, []
    for data, shift in zip([bytes([0xEE]) * 4 * row.n] + [_bytes(a) for a in row.arrays], shifts):
        data = guard + data + guard
        buf = ctypes.create_string_buffer(len(data) + 128)
        start = (ctypes.addressof(buf) + 63 & ~63) + shift
        ctypes.memmove(start, data, len(data))
        held.append((buf, start, data))
    assert getattr(L, row.name)(*(start + 64 for _, start, _ in held), *row.scalars, row.n) == 0
    got, *after = (ctypes.string_at(start, len(data)) for _, start, data in held)
    assert got[:64] == guard and got[-64:] == guard, (row.name, row.n, "wrote outside")
    assert after == [data for _, _, data in held[1:]], (row.name, row.n, "wrote to an input")
    return _list(got[64:64 + 4 * row.n])


def test_against_scalar(lib):
    for row, want in _rows(2, LENGTHS) + _rows(3, (32,) * 12):
        _check(row, _run(lib, row), want)


def test_nothing_to_do(lib):
    """With n = 0 nothing is read or written: the pointers go nowhere."""
    assert lib.nvol_minmod_slopes_f32(8, 8, 8, 8, bits(1.0), bits(1.0), 0) == 0
    assert lib.nvol_shallow_velocity_f32(8, 8, 8, bits(1.0), 0) == 0


def test_unaligned(lib):
    """Each array at its own misalignment, a word's own bytes included."""
    for shifts in ((4, 0, 0, 0), (0, 4, 0, 0), (0, 0, 4, 0), (0, 0, 0, 4), (1, 2, 3, 5), (16, 8, 20, 12), (31, 17, 5, 9)):
        for row, want in _rows(4, (1, 3, 4, 7, 8, 13, 32)):
            _check(row, _run(lib, row, shifts), want, shifts)


def test_page_boundaries(lib):
    """Every array at the start, then at the end, of a page between two without access: a read or a write past either end
    faults."""
    pages = [_guarded(4096) for _ in range(4)]
    for at_end in (False, True):
        for row, want in _rows(5, tuple(range(41)) + (1024,)):
            data = [_bytes(a) for a in row.arrays]
            at = [page + (size - 4 * row.n if at_end else 0) for page, size, _ in pages[:1 + len(data)]]
            for p, d in zip(at[1:], data):
                ctypes.memmove(p, d, len(d))
            assert getattr(lib, row.name)(*at, *row.scalars, row.n) == 0
            _check(row, _list(ctypes.string_at(at[0], 4 * row.n)), want, at_end)


def test_cells_do_not_mix(lib):
    """A NaN in one cell reaches no other, wherever it falls in a vector or in the tail: a slope gives +0 there, a velocity a
    NaN."""
    rng = random.Random(6)
    for name in NAMES:
        for n in (3, 7, 13, 21):
            for i in range(n):
                for k in range(3 if name == SLOPES else 2):
                    row = Row(rng, name, n, KINDS[name][0])
                    clean = _run(lib, row)
                    row.arrays[k][i] = NAN
                    got = _run(lib, row)
                    assert got[:i] + got[i + 1:] == clean[:i] + clean[i + 1:], (name, n, i, k)
                    assert got[i] == 0 if name == SLOPES else is_nan(got[i]), (name, n, i, k)


def test_a_dry_cell_anywhere(lib):
    """One cell under the threshold at each place of a row of deep ones, and one deep cell among dry ones: the loop without
    the root stops where it must."""
    rng = random.Random(7)
    for n in (8, 13, 24, 32, 37):
        for i in range(n):
            for dry in (True, False):
                row = Row(rng, VELOCITY, n, "deep")
                depths = [bits(rng.uniform(0, 1e-4) if dry == (k == i) else 0.01) for k in range(n)]
                row.arrays[0] = depths
                _check(row, _run(lib, row), row.want(), (i, dry))


def test_a_slope_and_a_crest(lib):
    """What the limiter is for, on values laid out here and not by the oracle: a plane keeps its slope, a crest and a trough
    are flat, and at a front the slope is at most theta times the gentler side."""
    n = 21
    plane = [bits(0.25 * i) for i in range(-1, n + 1)]
    step, theta = bits(0.5), bits(1.5)
    row = lambda values: (_bytes(values[:-2]), _bytes(values[1:-1]), _bytes(values[2:]))

    def slopes(values):
        out = ctypes.create_string_buffer(4 * n)
        assert lib.nvol_minmod_slopes_f32(out, *row(values), step, theta, n) == 0
        return [to_f32(x) for x in _list(out.raw)]
    assert slopes(plane) == [0.5] * n
    assert slopes([x ^ MINUS for x in plane]) == [-0.5] * n
    assert slopes([bits(float(i % 2)) for i in range(n + 2)]) == [0.0] * n
    front = slopes([bits(0.25 * i if i < 10 else 100.0 + 0.25 * i) for i in range(n + 2)])     # cell k has value k + 1
    assert front == [0.5] * 8 + [0.75] * 2 + [0.5] * (n - 10)
