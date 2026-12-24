"""The Walsh-Hadamard transform of 16 (nvol/kernels/fwht16.py): the interpreter on both architectures, and every native
backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64), against mirai's loop
(nvol/oracle_fft.py) bit for bit.

0 to 13 vectors, over two steps of the longest and what a step leaves, the client's one among them, and longer rows, each into another array and in place. The values: audio, zeros
of both signs, subnormals (the quarter rounds them), many magnitudes, which overflow, and infinities. A NaN compares as a
NaN: which one is not specified."""
import ctypes
import functools
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32, is_nan, to_f32
from nvol.interp import Interpreter
from nvol.kernels import build_modules
from nvol.kernels.fwht16 import NAME
from test_differential import _guarded
from test_transpose import Watched, _bytes, _list

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ = ctypes.c_void_p, ctypes.c_size_t
MINUS, INF, NAN = 0x8000_0000, 0x7F80_0000, 0x7FC0_0000
SPECIAL = (0, MINUS, 1, MINUS | 1, 0x007F_FFFF, 0x0080_0000, 0x7F7F_FFFF, 0xFF7F_FFFF)
KINDS = ("audio", "zeros", "subnormal", "wide", "infinite")
COUNTS = tuple(range(14)) + (16, 33)


def _value(rng, kind):
    if kind == "zeros":
        return rng.choice([0, MINUS, MINUS, from_f32(rng.uniform(-1, 1)), 0x3F80_0000, 0xBF80_0000])
    if kind == "subnormal":
        return rng.choice([rng.randrange(16), rng.getrandbits(23)]) | rng.getrandbits(1) << 31
    if kind == "infinite" and rng.random() < 0.04:
        return rng.choice([INF, INF | MINUS, NAN])
    if kind in ("wide", "infinite"):
        return rng.choice(SPECIAL) if rng.random() < 0.1 else from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-140, 128))
    return from_f32(rng.uniform(-1, 1))


def _row(rng, n, kind):
    return [_value(rng, kind) for _ in range(16 * n)]


def _want(row):
    return [x for i in range(0, len(row), 16) for x in of.fwht16(row[i:i + 16])]


@functools.cache
def _rows(seed, counts, kinds=KINDS):
    """[(kind, values, what the scalar loop makes of them)]: the same for each backend and path."""
    rng = random.Random(seed)
    rows = [(kind, _row(rng, n, kind)) for n in counts for kind in kinds]
    return [(kind, row, _want(row)) for kind, row in rows]


def _check(got, want, tag):
    assert len(got) == len(want), tag
    if got != want:
        bad = [(i // 16, i % 16, hex(a), hex(b)) for i, (a, b) in enumerate(zip(got, want)) if a != b and not (is_nan(a) and is_nan(b))]
        assert not bad, (tag, "vector, value, got, want", bad[:4])


def test_oracle():
    """The oracle against the matrix: a unit vector gives its column, 1/4 with the sign of (-1)^(ones of i & j); whole numbers,
    exact, give the sum over the matrix, and twice gives them back. By hand: 1 to 16 sum to 136, a quarter 34, and the
    neighbours' differences to -8, a quarter -2."""
    f = lambda xs: [from_f32(float(x)) for x in xs]
    sign = lambda i, j: -1 if bin(i & j).count("1") % 2 else 1
    for j in range(16):
        assert of.fwht16(f(i == j for i in range(16))) == f(sign(i, j) / 4 for i in range(16)), j
    count = of.fwht16(f(range(1, 17)))
    assert [to_f32(x) for x in count] == [34, -2, -4, 0, -8, 0, 0, 0, -16] + [0] * 7
    rng = random.Random(1)
    for _ in range(20):
        x = [rng.randrange(-1000, 1000) for _ in range(16)]
        y = of.fwht16(f(x))
        assert [to_f32(v) for v in y] == [sum(sign(i, j) * x[j] for j in range(16)) / 4 for i in range(16)]
        assert of.fwht16(y) == [v & 0x7FFF_FFFF if v == MINUS else v for v in f(x)]


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """The oracle's bits; every byte of src read, every byte of out written, and no other. A pointer past an array's end is
    undefined behaviour, which the interpreter refuses."""
    mod = build_modules(["fwht16"])[arch]
    out, src = 0x100000, 0x200000
    for kind, row, want in _rows(1, tuple(range(10))):
        for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
            for same in (False, True):
                tag = (arch, cpu, kind, len(row) // 16, same)
                mem = Watched(_bytes(row) if same else bytes([0xEE]) * 4 * len(row), out)
                if not same:
                    mem.add(_bytes(row), src)
                at = out if same else src
                assert Interpreter(mod, mem, cpu).call(NAME, [out, at, len(row) // 16]) == 0
                assert mem.seen == set(range(at, at + 4 * len(row))), tag
                assert mem.written == set(range(out, out + 4 * len(row))), tag
                _check(_list(mem.region(out)), want, tag)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    L.nvol_fwht16_f32.argtypes, L.nvol_fwht16_f32.restype = [P, P, SZ], SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, row, shifts=(0, 0), same=False):
    """The output, each array between two guards of 64 bytes, moved by its shift from an aligned address; with `same`, one
    array for both."""
    guard, held = bytes([0xEE]) * 64, []
    for data, shift in zip((_bytes(row) if same else bytes([0xEE]) * 4 * len(row), _bytes(row)), shifts):
        data = guard + data + guard
        buf = ctypes.create_string_buffer(len(data) + 128)
        start = (ctypes.addressof(buf) + 63 & ~63) + shift
        ctypes.memmove(start, data, len(data))
        held.append((buf, start, data))
    (_, out, _), (_, src, before) = held
    assert L.nvol_fwht16_f32(out + 64, (out if same else src) + 64, len(row) // 16) == 0
    got = ctypes.string_at(out, len(before))
    assert got[:64] == guard and got[-64:] == guard, (len(row), same, "wrote outside")
    assert ctypes.string_at(src, len(before)) == before, (len(row), same, "wrote to the input")
    return _list(got[64:-64])


def test_against_scalar(lib):
    for kind, row, want in _rows(2, COUNTS) + _rows(3, (1,) * 40) + _rows(4, (256,), ("audio",)):
        for same in (False, True):
            _check(_run(lib, row, same=same), want, (kind, same))


def test_nothing_to_do(lib):
    """With n = 0 nothing is read or written: the pointers go nowhere."""
    assert lib.nvol_fwht16_f32(8, 8, 0) == 0


def test_unaligned(lib):
    """Each array at its own misalignment, a value's own bytes included."""
    for shifts in ((4, 0), (0, 4), (1, 2), (16, 8), (31, 17)):
        for kind, row, want in _rows(5, (1, 2, 3, 7)):
            for same in (False, True):
                _check(_run(lib, row, shifts, same), want, (kind, shifts, same))


def test_page_boundaries(lib):
    """Both arrays at the start, then at the end, of a page between two without access: a read or a write past either end
    faults."""
    pages = [_guarded(4096) for _ in range(2)]
    for at_end in (False, True):
        for kind, row, want in _rows(6, (1, 2, 3, 4, 5, 7, 64), ("audio", "wide")):
            data = _bytes(row)
            out, src = (page + (size - len(data) if at_end else 0) for page, size, _ in pages)
            for same in (False, True):
                ctypes.memmove(out if same else src, data, len(data))
                assert lib.nvol_fwht16_f32(out, out if same else src, len(row) // 16) == 0
                _check(_list(ctypes.string_at(out, len(data))), want, (kind, at_end, same))


def test_vectors_do_not_mix(lib):
    """A NaN fills its 16 values and reaches no other vector."""
    rng = random.Random(7)
    for t in range(7):
        for i in range(16):
            row = _row(rng, 7, "audio")
            clean = _run(lib, row)
            row[16 * t + i] = NAN
            got = _run(lib, row)
            assert got[:16 * t] + got[16 * t + 16:] == clean[:16 * t] + clean[16 * t + 16:], (t, i)
            assert all(map(is_nan, got[16 * t:16 * t + 16])), (t, i)


def test_the_matrix(lib):
    """Without the oracle: the unit vectors give the matrix's columns, and the transform undoes itself on whole numbers."""
    f = lambda xs: [from_f32(float(x)) for x in xs]
    unit = _run(lib, f(i == j for j in range(16) for i in range(16)))
    assert unit == f((-1) ** bin(i & j).count("1") / 4 for j in range(16) for i in range(16))
    rng = random.Random(8)
    row = f(rng.randrange(1, 1 << 16) * rng.choice([-1, 1]) for _ in range(16 * 9))
    once = _run(lib, row)
    assert once != row and _run(lib, once) == row
