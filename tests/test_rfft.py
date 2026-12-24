"""The split of a complex FFT of m into the real one of 2 m and its inverse (nvol/kernels/rfft.py): the
interpreter on both architectures, and every native backend (the `native` fixture) on every forced path (SSE2, AVX2;
NEON on aarch64), against the scalar loops of mirai's fft_forward and fft_inverse (nvol/oracle_fft.py) bit for bit.

The shapes: every m a power of two from 1 to 1024, and counts from 0 past the lanes and past a row of 64 bytes. The data:
values over many magnitudes, signed zeros, subnormals, values that overflow, infinities, and rows k and m - k that are equal
or opposite, whose sums and differences are zeros: there a sign taken the wrong way shows. The table is
mirai's, and in half the cases any values, for the kernel may not lean on its symmetries. Each case runs with the two
arrays apart and with one for both. A NaN compares as a NaN: which one is not specified."""
import cmath
import ctypes
import functools
import math
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.floats import from_f32, to_f32
from nvol.interp import Interpreter
from nvol.kernels import build_modules
from nvol.kernels.rfft import MERGE, SPLIT
from test_differential import _guarded
from test_transpose import Watched, _bytes, _list

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ, U32 = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32
NAMES = (SPLIT, MERGE)
SIZES = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024)
COUNTS = (0, 8, 16, 24, 40)
INF, NEG_ZERO, NAN = 0x7F80_0000, 0x8000_0000, 0x7FC0_0000
SPECIAL = (0, NEG_ZERO, 1, 0x8000_0001, 0x007F_FFFF, 0x8040_0000, 0x0080_0000, 0x7F7F_FFFF, 0xFF7F_FFFF)
KINDS = ("audio", "zeros", "subnormal", "wide", "mirrored", "infinite")


def _value(rng, kind):
    if kind == "zeros":                                     # the sign of a zero is all there is to tell
        return rng.choice([0, NEG_ZERO, NEG_ZERO, from_f32(rng.uniform(-1, 1))])
    if kind == "subnormal":
        return rng.getrandbits(23) | rng.getrandbits(1) << 31
    if kind == "wide":
        return rng.choice(SPECIAL) if rng.random() < 0.15 else from_f32(rng.uniform(-1, 1) * 2.0 ** rng.randrange(-60, 60))
    return from_f32(rng.uniform(-1, 1))


class Batch:
    """count sequences of the source of a kernel (z's m elements, or the m + 1 bins), interleaved, and the table."""

    def __init__(self, rng, name, m, count, kind="audio", table=True):
        self.name, self.m, self.count, self.kind = name, m, count, kind
        self.rows = m + (name == MERGE)                     # of the source; out has m + 1 or m
        self.out_rows = m + (name == SPLIT)
        self.seqs = [[_value(rng, kind) for _ in range(2 * self.rows)] for _ in range(count)]
        for s in self.seqs if kind == "mirrored" else ():
            for k in range(1, (m + 1) // 2):
                for part in range(2):
                    if rng.random() < 0.7:
                        s[2 * (m - k) + part] = s[2 * k + part] ^ rng.getrandbits(1) << 31
        if kind == "infinite" and count:                    # in one sequence, and a NaN in another
            for s, v in zip(rng.sample(self.seqs, 2), (INF | rng.getrandbits(1) << 31, NAN)):
                s[rng.randrange(len(s))] = v
        self.post = of.post_twiddles(m) if table else [_value(rng, kind if kind != "infinite" else "audio") for _ in range(2 * m)]

    def source(self):
        return of.to_planar(self.seqs) if self.count else []

    def want(self):
        f = of.rfft_split if self.name == SPLIT else of.rfft_merge
        return of.to_planar([f(s, self.post) for s in self.seqs]) if self.count else []


def _is_nan(w):
    return w & 0x7FFF_FFFF > INF


def _check(got, want, count, tag):
    assert len(got) == len(want), tag
    if got != want:
        bad = [(i // (2 * count), i // count % 2, i % count, hex(a), hex(b)) for i, (a, b) in enumerate(zip(got, want))
               if a != b and not (_is_nan(a) and _is_nan(b))]
        assert not bad, (tag, "row, part, sequence, got, want", bad[:4])


@functools.cache
def _batches(seed, sizes, counts, kinds=("audio",)):
    """[(a batch, what the scalar loop makes of it)] for both kernels and every shape and kind: the same for each backend and path."""
    rng = random.Random(seed)
    batches = [Batch(rng, name, m, count, kind, table=(m.bit_length() + count // 8 + i) % 2 == 0)
               for name in NAMES for m in sizes for count in counts for i, kind in enumerate(kinds)]
    return [(batch, batch.want()) for batch in batches]


def _dft(x):
    n = len(x)
    return [sum(v * cmath.exp(-2j * math.pi * j * k / n) for j, v in enumerate(x)) for k in range(n // 2 + 1)]


def test_oracle():
    """The oracle by hand: the real DFT of 1, 2, 3, 4 is 10, -2 + 2i, -2, exactly; and the split alone, at the
    middle bin of m = 2, whose factor is -i. Then the whole transform against a direct DFT, and back."""
    f = lambda *v: [from_f32(float(x)) for x in v]
    minus_i = f(1, 0, 0, -1)
    # z = (1 + 2i) + (3 + 4i), (1 + 2i) - (3 + 4i); at k = 1: e = -2, o = -2, so s = -2 - i (-2)
    assert of.rfft_split(f(4, 6, -2, -2), minus_i) == f(10, 0, -2, 2, -2, 0)
    assert of.rfft_merge(f(10, 0, -2, 2, -2, 0), minus_i) == f(4, 6, -2, -2)
    assert [abs(to_f32(a) - b) < 1e-6 for a, b in zip(of.rfft_forward(f(1, 2, 3, 4)), (10, 0, -2, 2, -2, 0))] == [True] * 6
    assert of.rfft_forward(f(3, 5)) == f(8, 0, -2, 0) and of.rfft_inverse(f(8, 0, -2, 0)) == f(3, 5)
    rng = random.Random(1)
    for m in (1, 2, 4, 8, 32, 64):
        x = [from_f32(rng.uniform(-1, 1)) for _ in range(2 * m)]
        spectrum = of.rfft_forward(x)
        for k, want in enumerate(_dft([to_f32(v) for v in x])):
            got = complex(to_f32(spectrum[2 * k]), to_f32(spectrum[2 * k + 1]))
            assert abs(got - want) < 1e-6 * math.sqrt(m) * (1 + m.bit_length()), (m, k, got, want)
        assert spectrum[1] == spectrum[-1] == 0
        assert max(abs(to_f32(a) - to_f32(b)) for a, b in zip(of.rfft_inverse(spectrum), x)) < 1e-6, m


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """The oracle's bits; the bytes read and written are the documented ones and no other: the split does not read
    post[0]. A pointer past an array's end is undefined behaviour, which the interpreter refuses. With m or count 0,
    nothing."""
    mod = build_modules(["rfft"])[arch]
    rng = random.Random(1)
    out, src, post = 0x100000, 0x200000, 0x300000
    for name in NAMES:
        for m in (0, 1, 2, 4, 8, 16, 32):
            for count in COUNTS if m < 16 else (8, 24):
                for kind in KINDS if m in (2, 4, 8) else ("audio", "mirrored"):
                    batch = Batch(rng, name, m, count, kind, table=rng.random() < 0.5)
                    nothing = m == 0 or count == 0
                    row = 8 * count
                    want = [] if nothing else batch.want()
                    for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
                        for same in (False, True):
                            tag = (name, arch, cpu, m, count, kind, same)
                            source, size = _bytes(batch.source()), row * batch.out_rows
                            mem = Watched(source.ljust(size, b"\xEE") if same else bytes([0xEE]) * size, out)
                            if not same:
                                mem.add(source, src)
                            mem.add(_bytes(batch.post), post)
                            at = out if same else src
                            assert Interpreter(mod, mem, cpu).call(name, [out, at, post, m, count]) == 0
                            seen = set(range(at, at + row * batch.rows)) | set(range(post + 8 * (name == SPLIT), post + 8 * m))
                            assert mem.seen == (set() if nothing else seen), tag
                            assert mem.written == (set() if nothing else set(range(out, out + size))), tag
                            if not nothing:
                                _check(_list(mem.region(out)[:size]), want, count, tag)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for name in NAMES:
        f = getattr(L, name)
        f.argtypes = [P, P, P, SZ, SZ]
        f.restype = SZ
    L.nvol_transpose_f32.argtypes, L.nvol_transpose_f32.restype = [P, P, SZ, SZ], SZ
    L.nvol_fft_complex_batch.argtypes, L.nvol_fft_complex_batch.restype = [P, SZ, SZ, P, P, U32], SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, batch, shifts=(0, 0, 0), same=False):
    """The output rows, each array between two guards of 64 bytes, moved by its shift from an aligned address; with
    `same`, the source and the output in one array."""
    guard, bufs, at = bytes([0xEE]) * 64, [], []
    source, size = _bytes(batch.source()), 8 * batch.count * batch.out_rows
    filler = source.ljust(size, b"\xEE") if same else bytes([0xEE]) * size
    for data, shift in zip((filler, source, _bytes(batch.post)), shifts):
        data = guard + data + guard
        buf = ctypes.create_string_buffer(len(data) + 128)
        start = (ctypes.addressof(buf) + 63 & ~63) + shift
        ctypes.memmove(start, data, len(data))
        bufs.append(buf)
        at.append((start, len(data)))
    out, src, post = (a + 64 for a, _ in at)
    assert getattr(L, batch.name)(out, out if same else src, post, batch.m, batch.count) == 0
    got, source_after, post_after = (ctypes.string_at(a, n) for a, n in at)
    tag = (batch.name, batch.m, batch.count, same)
    assert got[:64] == guard and got[-64:] == guard, (tag, "wrote outside")
    assert source_after == guard + source + guard and post_after == guard + _bytes(batch.post) + guard, (tag, "wrote to an input")
    return _list(got[64:64 + size])


def _run_both(L, batches, shifts=(0, 0, 0)):
    for batch, want in batches:
        for same in (False, True):
            _check(_run(L, batch, shifts, same), want, batch.count, (batch.name, batch.m, batch.count, batch.kind, shifts, same))


def test_against_scalar(lib):
    """Every m and every count, every kind of data in the small ones."""
    _run_both(lib, _batches(2, (1, 2, 4, 8, 16), COUNTS, KINDS))
    _run_both(lib, _batches(3, (32, 64, 128), COUNTS))
    _run_both(lib, _batches(4, (256, 512, 1024), (8, 16), ("wide",)))


def test_nothing_to_do(lib):
    """With m or count 0 nothing is read or written: the pointers go nowhere."""
    for name in NAMES:
        for m, count in ((0, 8), (8, 0), (0, 0)):
            assert getattr(lib, name)(8, 8, 8, m, count) == 0


def test_unaligned(lib):
    """Each array at its own misalignment, a word's own bytes included."""
    for shifts in ((4, 0, 0), (0, 4, 0), (0, 0, 4), (1, 2, 3), (16, 8, 20), (31, 17, 5)):
        _run_both(lib, _batches(5, (1, 2, 8, 32), (8, 24)), shifts)


def test_page_boundaries(lib):
    """The three arrays at the start, then at the end, of pages between two without access: a read or a write past
    either end faults. One array for both takes its place too, at the end of its own rows."""
    pages = [_guarded(4096) for _ in range(3)]
    size = pages[0][1]
    shapes = _batches(6, (1, 2, 4, 8), (8, 16, 40)) + _batches(7, (16,), (8, 16, 24)) + _batches(8, (32,), (8,))
    for at_end in (False, True):
        for batch, want in shapes:
            source, out_bytes = _bytes(batch.source()), 8 * batch.count * batch.out_rows
            for same in (False, True):
                lengths = [max(out_bytes, len(source)) if same else out_bytes, len(source), 8 * batch.m]
                out, src, post = (page + (size - n if at_end else 0) for (page, _, _), n in zip(pages, lengths))
                src = out if same else src
                ctypes.memmove(src, source, len(source))
                ctypes.memmove(post, _bytes(batch.post), 8 * batch.m)
                assert getattr(lib, batch.name)(out, src, post, batch.m, batch.count) == 0
                _check(_list(ctypes.string_at(out, out_bytes)), want, batch.count, (batch.name, batch.m, batch.count, at_end, same))
    assert len(pages) == 3


def test_sequences_do_not_mix(lib):
    """A NaN in one sequence reaches no other: the rest give the bits they give without it."""
    rng = random.Random(10)
    for name in NAMES:
        for m in (1, 4, 16):
            for t in range(16):
                batch = Batch(rng, name, m, 16)
                clean = _run(lib, batch)
                batch.seqs[t][rng.randrange(2 * m)] = NAN
                got = _run(lib, batch)
                assert [w for i, w in enumerate(got) if i % 16 != t] == [w for i, w in enumerate(clean) if i % 16 != t], (name, m, t)
                assert any(_is_nan(w) for w in got[t::16]), (name, m, t)


def _chain(L, seqs, m, inverse):
    """What a caller with each sequence together does (nvol/kernels/rfft.py): the samples to the bins, or back."""
    count = len(seqs)
    rows_in, rows_out = (2 * m + 2, 2 * m) if inverse else (2 * m, 2 * m + 2)
    size = 4 * (2 * m + 2) * count
    lines, work, back = (ctypes.create_string_buffer(size) for _ in range(3))
    ctypes.memmove(lines, _bytes(sum(seqs, [])), 4 * rows_in * count)
    rev, tw, post = (ctypes.create_string_buffer(_bytes(t) or bytes(8)) for t in (of.bit_reverse(m), of.twiddles(m), of.post_twiddles(m)))
    assert L.nvol_transpose_f32(work, lines, rows_in, count) == 0
    if inverse:
        assert L.nvol_rfft_merge_batch(work, work, post, m, count) == 0
    assert L.nvol_fft_complex_batch(work, m, count, rev, tw, int(inverse)) == 0
    if not inverse:
        assert L.nvol_rfft_split_batch(work, work, post, m, count) == 0
    assert L.nvol_transpose_f32(back, work, count, rows_out) == 0
    words = _list(back.raw[:4 * rows_out * count])
    if inverse:
        words = [of._mul(w, from_f32(1 / m)) for w in words]
    return [words[rows_out * t:rows_out * (t + 1)] for t in range(count)]


@functools.cache
def _signals():
    """[(m, signals, their spectra, the signals back)] by mirai's scalar transforms: three signals of audio, then one
    of values from the subnormals up to 2^60, which overflow nowhere."""
    rng, out = random.Random(9), []
    for m, count in ((1, 8), (2, 8), (4, 8), (8, 16), (64, 8), (128, 24), (256, 8), (512, 8)):
        signals = [[from_f32(rng.uniform(-1, 1) * 2.0 ** (rng.randrange(-149, 60) if t % 4 == 3 else 0)) for _ in range(2 * m)]
                   for t in range(count)]
        spectra = [of.rfft_forward(s) for s in signals]
        out.append((m, signals, spectra, [of.rfft_inverse(s) for s in spectra]))
    return out


def test_whole_real_transform(lib):
    """nvol_transpose_f32, nvol_fft_complex_batch, the split and nvol_transpose_f32 give the bits of mirai's
    fft_forward of each sequence, and the inverse chain those of its fft_inverse: the first within 1e-6 of the
    signal it started from."""
    for m, signals, spectra, back in _signals():
        assert _chain(lib, signals, m, False) == spectra, m
        assert _chain(lib, spectra, m, True) == back, m
        for t in range(0, len(signals), 4):
            assert max(abs(to_f32(a) - to_f32(b)) for a, b in zip(back[t], signals[t])) < 1e-6, (m, t)
