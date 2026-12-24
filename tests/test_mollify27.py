"""A row of the 3 x 3 x 3 mollifier between walls (nvol/kernels/mollify27.py): the interpreter on both
architectures, and every native backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON
on aarch64), against the scalar loop (nvol/oracle_fft.py mollify27_row) bit for bit.

The rows: every length from 0 to 19 (each tail of 4 and of 8 lanes, rows under a vector) and mirai's
24 and 32; no wall, a few, half, all, and a row between two walls (a vessel's). The data: values over
many magnitudes, signed zeros, whole rows of -0 (their sum is +0), subnormals, values whose sum
overflows, infinities of one sign, and a NaN or an infinity in every wall, which must not reach a
result. The arrays end where the contract says a read may: the last cell of the last neighbour."""
import ctypes
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32, is_nan, to_f32
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.mollify27 import NAME
from test_differential import _guarded

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ = ctypes.c_void_p, ctypes.c_size_t
WALL = 0xFFFF_FFFF
LENGTHS = tuple(range(20)) + (24, 31, 32)
WALLS = ("none", "few", "half", "all", "vessel")
KINDS = ("mixed", "zeros", "subnormal", "huge", "infinite")


def _value(rng, kind):
    if kind == "zeros":
        return 0x8000_0000
    if kind == "subnormal":
        return rng.randrange(1, 200) | rng.choice([0, 0x8000_0000])
    if kind == "huge":
        return rng.choice([0x7F7F_FFFF, 0x7E80_0000, 0x7F00_0001])
    if kind == "infinite" and rng.random() < 0.1:
        return 0x7F80_0000
    if rng.random() < 0.1:
        return rng.choice([0, 0x8000_0000, 0x0000_0001, 0x8000_0003])
    return from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-12, 12))


def _bytes(words):
    return b"".join(x.to_bytes(4, "little") for x in words)


def _words(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


class Row:
    """A row of n cells, its eight neighbours, and a cell at each end of the nine: no more."""

    def __init__(self, rng, n, walls="few", kind="mixed"):
        self.n = n
        self.stride_y = n + 2 + rng.randrange(3)
        self.stride_z = 3 * self.stride_y + rng.randrange(4)
        self.at = self.stride_z + self.stride_y + 1
        size = 2 * self.at + n
        chance = {"none": 0, "few": 0.03, "half": 0.5, "all": 1, "vessel": 0}[walls]
        self.solid = [WALL if rng.random() < chance else 0 for _ in range(size)]
        if walls == "vessel":                            # cells -1 and n, and the row below
            for dk in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    for i in range(-1, n + 1):
                        if i in (-1, n) or dj == -1:
                            self.solid[self.at + i + dj * self.stride_y + dk * self.stride_z] = WALL
        self.field = [rng.choice([0x7FC0_0000, 0xFF80_0000]) if s else _value(rng, kind) for s in self.solid]
        near = [d + dj * self.stride_y + dk * self.stride_z for dk in (-1, 0, 1) for dj in (-1, 0, 1) for d in (-1, 0, 1)]
        self.near = [rng.randrange(1, 256) if any(self.solid[self.at + c + d] for d in near) else 0 for c in range(n)]

    def want(self):
        out = of.mollify27_row(self.field, self.solid, self.at, self.stride_y, self.stride_z, self.n)
        assert not any(map(is_nan, out))
        return out

    def arrays(self):
        """The bytes of out, field, solid and near_wall."""
        return [_bytes([0xEEEE_EEEE] * self.n), _bytes(self.field), _bytes(self.solid), bytes(self.near)]

    def offsets(self):
        """The byte of each array where its argument points."""
        return [0, 4 * self.at, 4 * self.at, 0]

    def lengths(self):
        return [self.stride_y, self.stride_z, self.n]


def _rows(rng, lengths=LENGTHS):
    for n in lengths:
        for walls in WALLS:
            for kind in KINDS:
                yield Row(rng, n, walls, kind), (n, walls, kind)


def _check(row, got, tag):
    want = row.want()
    assert got == want, (tag, [(i, hex(a), hex(b)) for i, (a, b) in enumerate(zip(got, want)) if a != b][:4])


class Watched(Memory):
    """A Memory that keeps the bytes read."""

    def __init__(self, *args):
        super().__init__(*args)
        self.seen = set()

    def read(self, p, n):
        self.seen.update(range(p, p + n))
        return super().read(p, n)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """The oracle's bits, and no byte read outside the nine rows from cell -1 to cell n."""
    mod = build_modules(["mollify27"])[arch]
    rng = random.Random(1)
    base = [0x10000 * (k + 1) for k in range(4)]
    for row, tag in _rows(rng, (0, 1, 3, 4, 5, 7, 8, 9, 13, 16)):
        for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
            arrays = row.arrays()
            mem = Watched(arrays[0], base[0])
            for data, at in zip(arrays[1:], base[1:]):
                mem.add(data, at)
            r = Interpreter(mod, mem, cpu).call(NAME, [b + o for b, o in zip(base, row.offsets())] + row.lengths())
            assert r == 0
            _check(row, _words(mem.region(base[0])), (arch, cpu, tag))
            rows = {4 * (row.at + dj * row.stride_y + dk * row.stride_z - 1) + b
                    for dj in (-1, 0, 1) for dk in (-1, 0, 1) for b in range(4 * (row.n + 2))} if row.n else set()
            allowed = {base[1] + b for b in rows} | {base[2] + b for b in rows} | {base[3] + i for i in range(row.n)}
            assert mem.seen <= allowed, (arch, cpu, tag, sorted(mem.seen - allowed)[:4])


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    f = getattr(L, NAME)
    f.argtypes = [P] * 4 + [SZ] * 3
    f.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, row, shift=0):
    guard = bytes([0xEE]) * 32
    bufs = []
    for data in row.arrays():
        buf = ctypes.create_string_buffer(len(data) + shift + 64)
        ctypes.memmove(ctypes.addressof(buf) + shift, guard + data + guard, len(data) + 64)
        bufs.append((buf, data))
    at = [ctypes.addressof(b) + shift + 32 + o for (b, _), o in zip(bufs, row.offsets())]
    assert getattr(L, NAME)(*at, *row.lengths()) == 0
    for k, (buf, data) in enumerate(bufs):
        raw = buf.raw[shift:]
        assert raw[:32] == guard and raw[32 + len(data):64 + len(data)] == guard, (k, "wrote outside an array")
        assert k == 0 or raw[32:32 + len(data)] == data, (k, "wrote to an input")
    return _words(bufs[0][0].raw[shift + 32:shift + 32 + 4 * row.n])


def test_against_scalar(lib):
    for row, tag in _rows(random.Random(2)):
        _check(row, _run(lib, row), tag)


def test_unaligned(lib):
    rng = random.Random(3)
    for shift in (1, 2, 4, 12, 20):
        for n in (3, 7, 13, 24):
            for walls in WALLS:
                row = Row(rng, n, walls)
                _check(row, _run(lib, row, shift), (shift, n, walls))


def test_page_boundaries(lib):
    """Every array at the start, then at the end, of a page between two without access: a read or a
    write past either end faults. field and solid end at the last cell the contract lets be read."""
    pages = [_guarded(4096) for _ in range(4)]
    rng = random.Random(4)
    for at_end in (False, True):
        for n in LENGTHS:
            for walls in ("none", "half"):
                row = Row(rng, n, walls)
                start = [mid + page - len(d) if at_end else mid for (mid, page, _), d in zip(pages, row.arrays())]
                for p, d in zip(start, row.arrays()):
                    ctypes.memmove(p, d, len(d))
                assert getattr(lib, NAME)(*(p + o for p, o in zip(start, row.offsets())), *row.lengths()) == 0
                _check(row, _words(ctypes.string_at(start[0], 4 * n)), (at_end, n, walls))


def test_the_two_ways_agree(lib):
    """near_wall may say more than there is: with every byte set, a row takes its terms by masks and
    gives the bits of the straight way."""
    rng = random.Random(5)
    for n in LENGTHS:
        for walls in ("none", "few"):
            row = Row(rng, n, walls)
            row.near = [1] * n
            _check(row, _run(lib, row), (n, walls))


def test_a_level_surface_meets_the_walls_level(lib):
    """What the rule of the walls is for, on a field and walls laid out here and not by the oracle: a
    field that changes with the height alone, between upright walls, is smoothed as if there were
    none, (a + 2 b + c) / 4 of the row below, the row and the row above; and a constant stays."""
    rng = random.Random(6)
    for n in (5, 8, 24, 32):
        for below, level, above in ((1.0, 0.5, 0.0), (0.75, 0.75, 0.75), (1.0, 1.0, 0.25)):
            row = Row(rng, n, "none")
            for dk in (-1, 0, 1):
                for i in range(-1, n + 1):
                    wall = rng.random() < 0.3
                    for dj, height in ((-1, below), (0, level), (1, above)):
                        c = row.at + i + dj * row.stride_y + dk * row.stride_z
                        row.solid[c], row.field[c] = (WALL, 0x7FC0_0000) if wall else (0, from_f32(height))
            row.near = [1] * n
            got = _run(lib, row)
            for i, x in enumerate(got):
                want = 0.0 if row.solid[row.at + i] else (below + 2 * level + above) / 4
                assert to_f32(x) == want, (n, below, level, above, i)
