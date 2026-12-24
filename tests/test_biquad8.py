"""The bank of eight cascades of biquads (nvol/kernels/biquad8.py): the interpreter on both architectures, and
every native backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64), against the scalar
loop (nvol/oracle_fft.py biquad8, a cascade for each column) bit for bit, samples and state.

The shapes: 0 to 13 stages (none, each length of a pass, two passes and three), and from 0 rows through the few that
go one at a time and the first counts that spread over the stages, to a whole chunk of 256. The filters: stable ones, as
mirai's, and any coefficients over a few rows. The data: signed zeros, subnormals, values that overflow, infinities,
and a decay to silence. A NaN compares as a NaN: which one is not specified."""
import ctypes
import functools
import math
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32
from nvol.interp import Interpreter
from nvol.kernels import build_modules
from nvol.kernels.biquad8 import NAME
from test_differential import _guarded
from test_transpose import Watched, _bytes, _list

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ = ctypes.c_void_p, ctypes.c_size_t
STAGES = range(14)
FRAMES = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 17, 33)
INF, NEG_ZERO, NAN = 0x7F80_0000, 0x8000_0000, 0x7FC0_0000
SPECIAL = (0, NEG_ZERO, 1, 0x8000_0001, 0x007F_FFFF, 0x8040_0000, 0x0080_0000, 0x7F7F_FFFF, 0xFF7F_FFFF)
KINDS = ("audio", "zeros", "subnormal", "wide", "infinite")


def _value(rng, kind):
    if kind == "audio":
        return from_f32(rng.uniform(-1, 1))
    if kind == "zeros":                                     # the sign of a zero is all there is to tell
        return rng.choice([0, NEG_ZERO, NEG_ZERO, from_f32(rng.uniform(-1, 1))])
    if kind == "subnormal":
        return rng.getrandbits(23) | rng.getrandbits(1) << 31
    if rng.random() < 0.15:
        return rng.choice(SPECIAL)
    return from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-60, 60))


def _peak(rng):
    """A peak of the Audio EQ Cookbook, as (b0, b1, b2, a1, a2): stable, its poles anywhere."""
    w, q, a = math.pi * rng.uniform(0.002, 0.98), rng.uniform(0.4, 6), 10 ** rng.uniform(-0.6, 0.6)
    alpha = math.sin(w) / (2 * q)
    n = 1 + alpha / a
    return [from_f32(v / n) for v in (1 + alpha * a, -2 * math.cos(w), 1 - alpha * a, -2 * math.cos(w), 1 - alpha / a)]


class Bank:
    """Eight cascades and their chunk: x, coeffs and state as the kernel takes them."""

    def __init__(self, rng, stages, frames, kind="audio"):
        self.stages, self.frames, self.kind = stages, frames, kind
        self.x = [_value(rng, kind) for _ in range(8 * frames)]
        self.state = [_value(rng, kind) for _ in range(16 * stages)]
        self.coeffs = [0] * (40 * stages)
        for k in range(stages):
            for f in range(8):
                stable = kind in ("audio", "subnormal", "infinite") or rng.random() < 0.3
                self.coeffs[40 * k + f:40 * k + 40:8] = _peak(rng) if stable else [_value(rng, kind) for _ in range(5)]
        if kind == "infinite":                              # in one filter, and a NaN in another
            for f, v in zip(rng.sample(range(8), 2), (INF | rng.getrandbits(1) << 31, NAN)):
                if frames:
                    self.x[8 * rng.randrange(frames) + f] = v

    def arrays(self):
        return [self.x, self.coeffs, self.state]

    def want(self):
        return of.biquad8(self.x, self.coeffs, self.state, self.stages, self.frames)


def _is_nan(w):
    return w & 0x7FFF_FFFF > INF


def _check(got, want, tag):
    for what, g, w in zip(("x", "state"), got, want, strict=True):
        assert len(g) == len(w)
        bad = [(i // 8, i % 8, hex(a), hex(b)) for i, (a, b) in enumerate(zip(g, w)) if a != b and not (_is_nan(a) and _is_nan(b))]
        assert not bad, (tag, what, "row, filter, got, want", bad[:4])


@functools.cache
def _banks(seed, stages, frames, kinds=("audio",)):
    """[(a bank, what the scalar loop makes of it)] for every shape and kind: the same for each backend and path."""
    rng = random.Random(seed)
    banks = [Bank(rng, s, n, kind) for s in stages for n in frames for kind in kinds]
    return [(bank, bank.want()) for bank in banks]


def test_oracle():
    """The oracle by hand: the impulse response of y = x + x1 / 2 + y1 / 2, and of two of them in a row."""
    one, half = from_f32(1.0), from_f32(0.5)
    stage = (one, half, 0, half ^ NEG_ZERO, 0)
    f = lambda *v: [from_f32(x) for x in v]
    assert of.biquad(f(1, 0, 0, 0), [stage], [(0, 0)]) == (f(1, 1, 0.5, 0.25), [(from_f32(0.125), 0)])
    assert of.biquad(f(1, 0, 0), [stage] * 2, [(0, 0)] * 2)[0] == f(1, 2, 2)
    # an identity stage is not the same as none: it turns -0 to +0
    assert of.biquad([NEG_ZERO], [(one, 0, 0, 0, 0)], [(0, 0)])[0] == [0]
    # the layout: filter 3 alone, in column 3
    column = lambda w: [w if i % 8 == 3 else 0 for i in range(8)]
    x, state = of.biquad8(column(one) + [0] * 24, sum((column(c) for c in stage), []), [0] * 16, 1, 4)
    assert x == sum((column(v) for v in f(1, 1, 0.5, 0.25)), []) and state == column(from_f32(0.125)) + [0] * 8


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """The oracle's bits; every byte of the three arrays read, x and state written, and no other. A pointer past
    an array's end is undefined behaviour, which the interpreter refuses. Without stages or without rows, nothing."""
    mod = build_modules(["biquad8"])[arch]
    rng = random.Random(1)
    bases = [0x10000, 0x20000, 0x30000]
    for stages in STAGES:
        for frames in FRAMES[:-2]:
            for kind in ("audio", KINDS[(stages + frames) % len(KINDS)]):
                bank = Bank(rng, stages, frames, kind)
                for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
                    mem = Watched(_bytes(bank.x), bases[0])
                    for words, base in zip(bank.arrays()[1:], bases[1:]):
                        mem.add(_bytes(words), base)
                    assert Interpreter(mod, mem, cpu).call(NAME, bases + [stages, frames]) == 0
                    tag = (arch, cpu, stages, frames, kind)
                    _check([_list(mem.region(bases[k])) for k in (0, 2)], bank.want(), tag)
                    spans = [set(range(base, base + 4 * len(words))) if stages and frames else set()
                             for words, base in zip(bank.arrays(), bases)]
                    assert mem.seen == set().union(*spans), tag
                    assert mem.written == spans[0] | spans[2], tag
                    assert _list(mem.region(bases[1])) == bank.coeffs, tag


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    f = getattr(L, NAME)
    f.argtypes = [P, P, P, SZ, SZ]
    f.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, bank, shifts=(0, 0, 0)):
    """(x, state) after the kernel, each array between two guards of 64 bytes, moved by its shift from an aligned address."""
    guard, bufs, at = bytes([0xEE]) * 64, [], []
    for words, shift in zip(bank.arrays(), shifts):
        data = guard + _bytes(words) + guard
        buf = ctypes.create_string_buffer(len(data) + 128)
        start = (ctypes.addressof(buf) + 63 & ~63) + shift
        ctypes.memmove(start, data, len(data))
        bufs.append(buf)
        at.append((start, len(data)))
    assert getattr(L, NAME)(*(a + 64 for a, _ in at), bank.stages, bank.frames) == 0
    out = [ctypes.string_at(a, n) for a, n in at]
    for name, o in zip(("x", "coeffs", "state"), out):
        assert o[:64] == guard and o[-64:] == guard, (bank.stages, bank.frames, "wrote outside", name)
    assert out[1][64:-64] == _bytes(bank.coeffs), "wrote to coeffs"
    return _list(out[0][64:-64]), _list(out[2][64:-64])


def test_against_scalar(lib):
    for bank, want in _banks(2, STAGES, FRAMES, KINDS):
        _check(_run(lib, bank), want, (bank.stages, bank.frames, bank.kind))


def test_whole_chunks(lib):
    """mirai's: 3, 4 and 5 stages over 256 rows, and the odd counts beside them."""
    for bank, want in _banks(3, (3, 4, 5), (64, 255, 256, 257)):
        _check(_run(lib, bank), want, (bank.stages, bank.frames))


def test_state_goes_on(lib):
    """A chunk cut in pieces of any length, 0 and the few rows that go one at a time included, is the whole chunk."""
    rng = random.Random(4)
    for stages in (1, 2, 3, 4, 5, 7):
        for cuts in ((1, 2, 3, 4, 5, 0, 6, 7, 8, 9, 11, 40), (40, 1, 1, 1, 1, 52), (3, 93), (32, 64)):
            bank = Bank(rng, stages, sum(cuts))
            whole = _run(lib, bank)
            got, at = [], 0
            piece = Bank(rng, stages, 0)
            piece.coeffs, piece.state = bank.coeffs, bank.state
            for n in cuts:
                piece.x, piece.frames = bank.x[8 * at:8 * (at + n)], n
                out, piece.state = _run(lib, piece)
                got += out
                at += n
            assert (got, piece.state) == whole, (stages, cuts)
            _check(whole, bank.want(), (stages, cuts))


def test_decay_through_the_subnormals(lib):
    """An impulse, then silence, until every filter is under the least normal value: its last bits, and the state that
    a filter may keep for ever, are the scalar loop's."""
    rng = random.Random(5)
    for stages in (1, 3, 4, 5):
        bank = Bank(rng, stages, 257)
        bank.x = [from_f32(2.0 ** -118)] * 8 + [0] * (8 * 256)
        bank.state = [0] * (16 * stages)
        for k in range(stages):                             # poles of modulus 0.71 to 0.87
            for f in range(8):
                r, w = rng.uniform(0.71, 0.87), rng.uniform(0.1, 3)
                bank.coeffs[40 * k + f:40 * k + 40:8] = [from_f32(v) for v in (0.9, -0.3, 0.2, -2 * r * math.cos(w), r * r)]
        x, state = want = bank.want()
        assert all(w & 0x7FFF_FFFF < 0x0080_0000 for w in x[-8:] + state) and any(w & 0x7FFF_FFFF for w in x[8 * 60:])
        _check(_run(lib, bank), want, stages)


def test_filters_do_not_mix(lib):
    """A NaN in one filter reaches no other: the seven beside it give the bits they give without it."""
    rng = random.Random(6)
    for stages in (1, 3, 5, 6):
        for f in range(8):
            bank = Bank(rng, stages, 20)
            clean = _run(lib, bank)
            bank.x[8 * 2 + f] = NAN
            x, state = _run(lib, bank)
            for got, want in ((x, clean[0]), (state, clean[1])):
                assert [w for i, w in enumerate(got) if i % 8 != f] == [w for i, w in enumerate(want) if i % 8 != f], (stages, f)
            assert all(_is_nan(w) for w in x[8 * 2 + f::8]) and x[f:16:8] == clean[0][f:16:8], (stages, f)


def test_unaligned(lib):
    """Each array at its own misalignment, a word's own bytes included."""
    for shifts in ((4, 0, 0), (0, 4, 0), (0, 0, 4), (1, 2, 3), (16, 8, 20), (31, 17, 5)):
        for bank, want in _banks(7, (1, 2, 3, 4, 5, 8), (2, 5, 12)):
            _check(_run(lib, bank, shifts), want, (shifts, bank.stages, bank.frames))


def test_page_boundaries(lib):
    """The three arrays at the start, then at the end, of pages between two without access: a read or a write past
    either end faults."""
    pages = [_guarded(4096) for _ in range(3)]
    size = pages[0][1]
    for at_end in (False, True):
        for bank, want in _banks(8, STAGES, FRAMES) + _banks(9, (4,), (128,)):
            at = [page + (size - 4 * len(words) if at_end else 0) for (page, _, _), words in zip(pages, bank.arrays())]
            for a, words in zip(at, bank.arrays()):
                ctypes.memmove(a, _bytes(words), 4 * len(words))
            assert getattr(lib, NAME)(*at, bank.stages, bank.frames) == 0
            got = [_list(ctypes.string_at(at[k], 4 * len(bank.arrays()[k]))) for k in (0, 2)]
            _check(got, want, (at_end, bank.stages, bank.frames))
    assert len(pages) == 3


def test_lines_through_the_transposition(lib):
    """What a caller with the samples of each filter together does: nvol_transpose_f32 before and after gives each
    line the scalar loop's bits."""
    turn = lib.nvol_transpose_f32
    turn.argtypes, turn.restype = [P, P, SZ, SZ], SZ
    rng = random.Random(10)
    for stages in (3, 4, 5):
        for frames in (1, 8, 31, 256):
            bank = Bank(rng, stages, frames)
            lines = [of.transpose(bank.x, 8, frames)[frames * f:frames * (f + 1)] for f in range(8)]
            words = sum(lines, [])
            buf, rows = (ctypes.create_string_buffer(_bytes(words), 32 * frames) for _ in range(2))
            coeffs, state = (ctypes.create_string_buffer(_bytes(a), 4 * len(a)) for a in (bank.coeffs, bank.state))
            turn(rows, buf, frames, 8)
            assert getattr(lib, NAME)(rows, coeffs, state, stages, frames) == 0
            turn(buf, rows, 8, frames)
            got = _list(buf.raw)
            for f, line in enumerate(lines):
                want, _ = of.biquad(line, [tuple(bank.coeffs[40 * k + f:40 * k + 40:8]) for k in range(stages)],
                                    [tuple(bank.state[16 * k + f:16 * k + 16:8]) for k in range(stages)])
                assert got[frames * f:frames * (f + 1)] == want, (stages, frames, f)
