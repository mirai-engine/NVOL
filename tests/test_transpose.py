"""The transposition of an f32 matrix (nvol/kernels/transpose.py): the interpreter on both architectures,
and every native backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64), against
the definition (nvol/oracle_fft.py transpose) word for word.

The shapes: every w and h from 0 to 18 (no matrix, one under a block, each tail of 4 and of 8 lanes both
ways, the edge of a tile of 16 columns), longer ones with one side short, and those the clients have. The
values: random 32-bit words, so any NaN and its payload, with signaling NaNs, infinities, signed zeros and
subnormals put among them. No value repeats in a small matrix, so a move from a wrong place shows."""
import ctypes
import random

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.transpose import NAME
from test_differential import _guarded

PATHS = paths({"sse2": 0, "avx2": 1})
P, SZ = ctypes.c_void_p, ctypes.c_size_t
SMALL = [(w, h) for w in range(19) for h in range(19)]
LONG = [(w, h) for a in (31, 32, 33, 47, 48, 49, 100) for b in (1, 3, 4, 7, 8, 9, 16, 17, 33) for w, h in ((a, b), (b, a))]
# O6: 8 real sequences of 512 as complex ones of 256, and back; O10: 8 lines of 256 frames; O2: 128 x 128
CLIENTS = [(512, 8), (8, 512), (256, 8), (8, 256), (256, 16), (16, 256), (256, 128)]
SPECIAL = (0x7F80_0001, 0xFFBF_FFFF, 0x7FC1_2345, 0xFFC0_0000, 0x7F80_0000, 0xFF80_0000, 0x8000_0000, 0, 1, 0x807F_FFFF)


def _words(rng, n):
    """n words, no two alike: the special ones first drawn, then random ones."""
    seen = dict.fromkeys(rng.sample(SPECIAL, min(n // 2, len(SPECIAL))))
    while len(seen) < n:
        seen[rng.getrandbits(32)] = None
    words = list(seen)
    rng.shuffle(words)
    return words


def _bytes(words):
    return b"".join(x.to_bytes(4, "little") for x in words)


def _list(bs):
    return [int.from_bytes(bs[i:i + 4], "little") for i in range(0, len(bs), 4)]


def _check(src, w, h, got, tag=""):
    want = of.transpose(src, w, h)
    assert got == want, (tag, w, h, [(i, hex(a), hex(b)) for i, (a, b) in enumerate(zip(got, want)) if a != b][:4])


def test_oracle():
    """The oracle against a matrix written out by hand: two rows of three."""
    assert of.transpose([1, 2, 3, 4, 5, 6], 3, 2) == [1, 4, 2, 5, 3, 6]


class Watched(Memory):
    """A Memory that keeps the bytes read and the bytes written."""

    def __init__(self, *args):
        super().__init__(*args)
        self.seen, self.written = set(), set()

    def read(self, p, n):
        self.seen.update(range(p, p + n))
        return super().read(p, n)

    def write(self, p, data):
        self.written.update(range(p, p + len(data)))
        return super().write(p, data)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    """The oracle's words; every byte of src read, every byte of out written, and no other. A pointer past
    either array's end is undefined behaviour, which the interpreter refuses."""
    mod = build_modules(["transpose"])[arch]
    rng = random.Random(1)
    out, src = 0x10000, 0x20000
    for w, h in SMALL + [(33, 9), (9, 33), (48, 8), (49, 17), (17, 49)]:
        words = _words(rng, w * h)
        for cpu in ([{"avx2": True}, {"avx2": False}] if arch == "x86_64" else [{}]):
            mem = Watched(bytes([0xEE]) * (4 * w * h), out)
            mem.add(_bytes(words), src)
            assert Interpreter(mod, mem, cpu).call(NAME, [out, src, w, h]) == 0
            _check(words, w, h, _list(mem.region(out)), (arch, cpu))
            assert mem.seen == set(range(src, src + 4 * w * h)), (arch, cpu, w, h)
            assert mem.written == set(range(out, out + 4 * w * h)), (arch, cpu, w, h)


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    f = getattr(L, NAME)
    f.argtypes = [P, P, SZ, SZ]
    f.restype = SZ
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _run(L, words, w, h, out_shift=0, src_shift=0):
    """The kernel between two guards of 64 bytes, the arrays moved by their shifts from an aligned address."""
    guard, size = bytes([0xEE]) * 64, 4 * w * h
    bufs, at = [], []
    for data, shift in ((guard + bytes(size) + guard, out_shift), (guard + _bytes(words) + guard, src_shift)):
        buf = ctypes.create_string_buffer(len(data) + 128)
        start = (ctypes.addressof(buf) + 63 & ~63) + shift
        ctypes.memmove(start, data, len(data))
        bufs.append(buf)
        at.append(start)
    assert getattr(L, NAME)(at[0] + 64, at[1] + 64, w, h) == 0
    out, src = (ctypes.string_at(a, size + 128) for a in at)
    assert out[:64] == guard and out[64 + size:] == guard, (w, h, "wrote outside out")
    assert src == guard + _bytes(words) + guard, (w, h, "wrote to src")
    return _list(out[64:64 + size])


def test_against_definition(lib):
    rng = random.Random(2)
    for w, h in SMALL + LONG + CLIENTS:
        words = _words(rng, w * h)
        _check(words, w, h, _run(lib, words, w, h))


def test_unaligned(lib):
    """Each array at its own misalignment, a word's own bytes included."""
    rng = random.Random(3)
    for out_shift, src_shift in ((0, 4), (4, 0), (1, 2), (3, 1), (12, 20), (16, 8), (31, 17)):
        for w, h in ((3, 3), (4, 4), (5, 6), (8, 8), (13, 11), (17, 16), (33, 9), (256, 8), (8, 256)):
            words = _words(rng, w * h)
            _check(words, w, h, _run(lib, words, w, h, out_shift, src_shift), (out_shift, src_shift))


def test_page_boundaries(lib):
    """Both arrays at the start, then at the end, of a page between two without access: a read or a write
    past either end faults."""
    (out, page, _), (src, _, _) = pages = [_guarded(4096) for _ in range(2)]
    rng = random.Random(4)
    shapes = SMALL + [(w, h) for w, h in LONG if 4 * w * h <= page] + [(128, 8), (8, 128), (32, 32), (4, 256), (1024, 1)]
    for at_end in (False, True):
        for w, h in shapes:
            words, size = _words(rng, w * h), 4 * w * h
            o, s = (a + (page - size if at_end else 0) for a in (out, src))
            ctypes.memmove(s, _bytes(words), size)
            assert getattr(lib, NAME)(o, s, w, h) == 0
            _check(words, w, h, _list(ctypes.string_at(o, size)), at_end)
    assert len(pages) == 2


def test_there_and_back(lib):
    """With w and h exchanged, the same call undoes the first."""
    rng = random.Random(5)
    for w, h in [(512, 8), (100, 33), (129, 65), (3, 700), (257, 31)]:
        words = _words(rng, w * h)
        assert _run(lib, _run(lib, words, w, h), h, w) == words, (w, h)


def test_interleaved_sequences_reach_the_fft_layout(lib):
    """What O2 and O6 want: `count` sequences of m interleaved complex values, one call away from
    nvol_fft_complex_batch's layout (nvol/oracle_fft.py to_planar), and one more from it."""
    rng = random.Random(6)
    for m, count in ((1, 8), (16, 8), (64, 16), (256, 8), (32, 24)):
        words = _words(rng, 2 * m * count)
        batch = _run(lib, words, 2 * m, count)
        assert batch == of.to_planar([words[2 * m * t:2 * m * (t + 1)] for t in range(count)]), (m, count)
        assert _run(lib, batch, count, 2 * m) == words, (m, count)
