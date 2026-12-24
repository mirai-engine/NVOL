"""The rows of a 7-point operator on a grid split by colours (nvol/kernels/gs7.py): the interpreter
on both architectures, and every native backend (the `native` fixture) on every forced path (SSE2,
AVX2; NEON on aarch64), against the scalar loops (nvol/oracle_fft.py gs7_row) bit for bit.

The data: weights that are 0 or -0 a third of the time (walls), signed zeros, subnormals, values
over many magnitudes, cells whose t is 0 or negative (kept), sums that are -0 when every side is
skipped, and infinities behind the walls, which a product by a weight of 0 would turn into NaN."""
import ctypes
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.gs7 import ARRAYS, name

PATHS = paths({"sse2": 0, "avx2": 1})
OPS = tuple(ARRAYS)
P, SZ = ctypes.c_void_p, ctypes.c_size_t
INF = 0x7F80_0000
GUARD = bytes([0xEE]) * 32


def _value(rng):
    k = rng.random()
    if k < 0.1:
        return rng.choice([0, 0x8000_0000, 0x0000_0001, 0x8000_0003])
    return from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-12, 12))


def _bytes(words):
    return b"".join(x.to_bytes(4, "little") for x in words)


def _words(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


class Row:
    """A row of n cells in the middle of a grid of 3 x 3 rows of h, a cell and a slab of padding
    each side: the arrays of the whole grid, and where the row starts in them."""

    def __init__(self, rng, n, op, s, walls=False):
        self.n, self.s, self.h = n, s, n + 8 * rng.randrange(2) if n else 8
        self.hm = 3 * self.h
        self.at = 1 + self.hm + self.h
        cells = 3 * self.hm + 2
        self.q, self.o, self.r, self.d = ([_value(rng) for _ in range(cells)] for _ in range(4))
        self.stride = cells + rng.randrange(3)
        zero = lambda: rng.choice([0, 0, 0x8000_0000])
        self.w = [[zero() if rng.random() < 0.35 else abs(_value(rng)) for _ in range(cells)] for _ in range(6)]
        for c in range(self.at, self.at + n):
            if op == "relax":
                self.d[c] = rng.choice([0, 0x8000_0000, 0xBF80_0000]) if rng.random() < 0.15 else \
                    from_f32(rng.uniform(0.5, 9))
            if rng.random() < 0.1:                      # every side skipped: r or e q stays, -0 too
                for side in self.w:
                    side[c] = zero()
                self.r[c] = 0x8000_0000
        if walls:                                       # a wall above and behind, infinities past it
            for c in range(self.at, self.at + n):
                self.w[2][c] = self.w[5][c] = 0
            for c in range(n):
                self.o[self.at + c + self.h] = self.o[self.at + c - self.hm] = INF

    def want(self, op):
        return of.gs7_row(op, self.q, self.o, self.r, self.d, self.w, self.at, self.at, self.h, self.hm, self.s, self.n)

    def arrays(self, op):
        """{parameter: the words of its array}, in the order of the parameters."""
        flat = [x for side in self.w for x in side + [0x7FC0_0000] * (self.stride - len(side))]
        whole = {"out": [0xEEEE_EEEE] * len(self.q), "q": self.q, "o": self.o, "r": self.r, "t": self.d, "e": self.d, "w": flat}
        return {a: whole[a] for a in ARRAYS[op]}

    def lengths(self):
        return [self.stride, self.h, self.hm, self.s, self.n]


def _check(row, op, written, tag):
    """The array the kernel wrote: the row as the oracle leaves it, every other cell as it was."""
    before = row.arrays(op)[ARRAYS[op][0]]
    want = before[:row.at] + row.want(op) + before[row.at + row.n:]
    assert written == want, (op, tag, [(k - row.at, hex(a), hex(b)) for k, (a, b) in enumerate(zip(written, want)) if a != b][:4])


@pytest.mark.parametrize("op", OPS)
@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch, op):
    mod = build_modules(["gs7"])[arch]
    rng = random.Random(1)
    for n in (0, 8, 16, 24):
        for s in (0, 1):
            for walls in (False, True):
                row = Row(rng, n, op, s, walls)
                for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
                    arrays = row.arrays(op)
                    mem, bases = None, []
                    for k, words in enumerate(arrays.values()):
                        base = 0x10000 * (k + 1)
                        bases.append(base + 4 * row.at)
                        if mem is None:
                            mem = Memory(_bytes(words), base)
                        else:
                            mem.add(_bytes(words), base)
                    r = Interpreter(mod, mem, cpu).call(name(op), bases + row.lengths())
                    assert r == 0
                    _check(row, op, _words(mem.region(0x10000)), (arch, cpu, n, s, walls))


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for op in OPS:
        f = getattr(L, name(op))
        f.argtypes = [P] * len(ARRAYS[op]) + [SZ] * 5
        f.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, row, op, shift=0):
    bufs = []
    for words in row.arrays(op).values():
        data = _bytes(words)
        buf = ctypes.create_string_buffer(len(data) + shift + len(GUARD))
        ctypes.memmove(ctypes.addressof(buf) + shift, data + GUARD, len(data) + len(GUARD))
        bufs.append((buf, data))
    at = [ctypes.addressof(b) + shift + 4 * row.at for b, _ in bufs]
    assert getattr(L, name(op))(*at, *row.lengths()) == 0
    for k, (buf, data) in enumerate(bufs):
        assert buf.raw[shift + len(data):] == GUARD, (op, k, "wrote past an array")
        if k:
            assert buf.raw[shift:shift + len(data)] == data, (op, k, "wrote to an input")
    return _words(bufs[0][0].raw[shift:shift + len(bufs[0][1])])


@pytest.mark.parametrize("op", OPS)
def test_against_scalar(lib, op):
    rng = random.Random(2)
    for n in (0, 8, 16, 24, 32, 64):
        for s in (0, 1):
            for walls in (False, True):
                for _ in range(6):
                    row = Row(rng, n, op, s, walls)
                    _check(row, op, _run(lib, row, op), (n, s, walls))


@pytest.mark.parametrize("op", OPS)
def test_unaligned(lib, op):
    rng = random.Random(3)
    for shift in (1, 4, 20):
        row = Row(rng, 24, op, 1)
        _check(row, op, _run(lib, row, op, shift), shift)


def test_sweeps_solve_the_system(lib):
    """Red-black sweeps with the rows of a whole grid bring the residual of a Poisson problem down:
    the layout of the docstring is the 7-point operator, not only equal to an oracle that shares
    its indices. The cells and their neighbours are laid out here from (i, j, k)."""
    n, m = 16, 6
    h, hm = 8, 8 * m
    pad = hm + 1
    size = hm * n + 2 * pad
    f32 = ctypes.c_float * size
    q, r, t, e = ([f32() for _ in range(2)] for _ in range(4))
    w = [(ctypes.c_float * (6 * size))() for _ in range(2)]
    out = f32()
    rng = random.Random(4)
    place = lambda i, j, k: ((i + j + k) % 2, pad + (k * m + j) * h + i // 2)
    inside = lambda i, j, k: 0 <= i < n and 0 <= j < m and 0 <= k < n
    steps = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    cells = [(i, j, k) for k in range(n) for j in range(m) for i in range(n)]
    for i, j, k in cells:
        c, at = place(i, j, k)
        r[c][at] = rng.uniform(-1, 1)
        for side, (a, b, d) in enumerate(steps):
            if inside(i + a, j + b, k + d):
                w[c][side * size + at] = 1
                t[c][at] += 1
        if j == m - 1:                                   # the surface, at pressure 0
            e[c][at] = 2
            t[c][at] += 2
    at = lambda a, off: ctypes.addressof(a) + 4 * off

    def rows(c, call):
        for k in range(n):
            for j in range(m):
                call(pad + (k * m + j) * h, (c + j + k) % 2)

    def residual():
        worst = 0.0
        for c in (0, 1):
            rows(c, lambda a, s: lib.nvol_gs7_residual_row_f32(at(out, a), at(q[c], a), at(q[1 - c], a), at(r[c], a), at(e[c], a),
                                                               at(w[c], a), size, h, hm, s, h))
            for i, j, k in cells:
                cc, a = place(i, j, k)
                if cc == c:
                    near = sum(q[1 - c][place(i + x, j + y, k + z)[1]] - q[c][a] for x, y, z in steps if inside(i + x, j + y, k + z))
                    exact = r[c][a] - e[c][a] * q[c][a] + near
                    assert abs(out[a] - exact) < 1e-4, (i, j, k)
                    worst = max(worst, abs(exact))
        return worst
    first = residual()
    for _ in range(300):                                  # 0.956 a sweep: 150 leave 1.3e-3
        for c in (0, 1):
            rows(c, lambda a, s: lib.nvol_gs7_relax_row_f32(at(q[c], a), at(q[1 - c], a), at(r[c], a), at(t[c], a), at(w[c], a),
                                                            size, h, hm, s, h))
    assert residual() < 1e-3 * first
