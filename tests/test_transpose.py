"""The transposition of an f32 matrix (nvol/kernels/transpose.py): the interpreter on both architectures,
and every native backend (the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64), against
the definition (nvol/oracle_fft.py transpose, transpose_strided) word for word.

The shapes: every w and h from 0 to 18 (no matrix, one under a block, each tail of 4 and of 8 lanes both
ways, the edge of a tile of 16 columns), longer ones with one side short, and those the clients have. The
values: random 32-bit words, so any NaN and its payload, with signaling NaNs, infinities, signed zeros and
subnormals put among them. No value repeats in a small matrix, so a move from a wrong place shows.

The strides: the rows one after another, a word apart, a vector apart, and at the clients' 256. The gaps hold words of
their own: those of out must stay, and those of src may not be read, which the interpreter sees byte by byte and the
native kernels by gaps without access (test_gaps_without_access)."""
import ctypes
import mmap
import random
import sys

import pytest

from conftest import paths
from nvol import oracle_fft as of
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.transpose import NAME, STRIDED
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
    """The oracles against a matrix written out by hand: two rows of three, then with 9 and 0 between the rows."""
    assert of.transpose([1, 2, 3, 4, 5, 6], 3, 2) == [1, 4, 2, 5, 3, 6]
    assert of.transpose_strided([0] * 8, 3, [1, 2, 3, 9, 4, 5, 6], 4, 3, 2) == [1, 4, 0, 2, 5, 0, 3, 6]


class Strided:
    """A matrix whose rows start stride_src apart, and room for its transposition, stride_out apart. Each array ends
    with the last value of its last row. The gaps of both hold random words."""

    def __init__(self, rng, w, h, more_out, more_src):
        self.w, self.h, self.stride_out, self.stride_src = w, h, h + more_out, w + more_src
        self.src = _words(rng, (h - 1) * self.stride_src + w if w and h else 0)
        self.out = _words(rng, (w - 1) * self.stride_out + h if w and h else 0)

    def want(self):
        return of.transpose_strided(self.out, self.stride_out, self.src, self.stride_src, self.w, self.h)

    def moved(self):
        """The places of src that are read, and those of out that are written."""
        cells = [(x, y) for x in range(self.w) for y in range(self.h)]
        return {y * self.stride_src + x for x, y in cells}, {x * self.stride_out + y for x, y in cells}


GAPS = [(0, 0), (1, 0), (0, 1), (3, 5), (8, 16), (40, 7)]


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


CPUS = {"x86_64": [{"avx2": True}, {"avx2": False}], "aarch64": [{}]}


def _interpret(mod, cpu, out, stride_out, src, stride_src, w, h):
    """(out, the places of src read, the places of out written), the latter as the bytes / 4 when whole words."""
    at_out, at_src = 0x10000, 0x80000
    mem = Watched(_bytes(out), at_out)
    mem.add(_bytes(src), at_src)
    assert Interpreter(mod, mem, cpu).call(STRIDED, [at_out, stride_out, at_src, stride_src, w, h]) == 0
    seen, written = ({(p - at) // 4 for p in s} for s, at in ((mem.seen, at_src), (mem.written, at_out)))
    assert len(mem.seen) == 4 * len(seen) and len(mem.written) == 4 * len(written)
    return _list(mem.region(at_out)), seen, written


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_strided_interpreter(arch):
    """The oracle's words and the gaps of out as they were; every value of src read, every place of out written, and
    no byte of a gap."""
    mod = build_modules(["transpose"])[arch]
    rng = random.Random(7)
    shapes = [(w, h) for w in (0, 1, 3, 4, 5, 7, 8, 9, 13, 16, 17) for h in (0, 1, 3, 4, 5, 8, 11, 17)] + [(33, 9), (9, 33)]
    for w, h in shapes:
        for more in GAPS:
            m = Strided(rng, w, h, *more)
            for cpu in CPUS[arch]:
                got, seen, written = _interpret(mod, cpu, m.out, m.stride_out, m.src, m.stride_src, w, h)
                assert got == m.want(), (cpu, w, h, more)
                assert (seen, written) == m.moved(), (cpu, w, h, more)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_strides_under_a_row(arch):
    """The contract of a stride less than the row. In src the rows overlap and the result is the definition's. In out
    each place keeps one of the values that fall on it, and nothing else is written."""
    mod = build_modules(["transpose"])[arch]
    rng = random.Random(8)
    for w, h in ((2, 3), (4, 4), (7, 5), (8, 8), (9, 17), (17, 9), (20, 20)):
        for stride in (0, 1, 3, min(w, h) - 1):
            src, out = _words(rng, (h - 1) * stride + w), _words(rng, w * h)
            for cpu in CPUS[arch]:
                got, seen, _ = _interpret(mod, cpu, out, h, src, stride, w, h)
                assert got == of.transpose_strided(out, h, src, stride, w, h), (cpu, w, h, stride)
                assert seen == {y * stride + x for x in range(w) for y in range(h)}
            src, out = _words(rng, w * h), _words(rng, (w - 1) * stride + h)
            fall = {}
            for x in range(w):
                for y in range(h):
                    fall.setdefault(x * stride + y, set()).add(src[y * w + x])
            for cpu in CPUS[arch]:
                got, _, written = _interpret(mod, cpu, out, stride, src, w, w, h)
                assert written == set(fall), (cpu, w, h, stride)
                assert all(got[p] in fall[p] if p in fall else got[p] == out[p] for p in range(len(out))), (cpu, w, h, stride)


# strides whose product by 4 wraps, or by anything: nothing may be computed from them that matters
ANY = (0, 1, (1 << 62) - 1, 1 << 62, (1 << 63) + 5, (1 << 64) - 1)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_the_stride_of_one_row_is_not_used(arch):
    mod = build_modules(["transpose"])[arch]
    rng = random.Random(9)
    for n in (0, 1, 2, 4, 9, 33):
        words = _words(rng, n)
        for stride in ANY:
            for cpu in CPUS[arch]:
                # a row of n -> n rows of one, and back: src has one row in the first, out in the second
                assert _interpret(mod, cpu, [0] * n, 1, words, stride, n, 1)[0] == words, (cpu, n, stride)
                assert _interpret(mod, cpu, [0] * n, stride, words, 1, 1, n)[0] == words, (cpu, n, stride)
                assert _interpret(mod, cpu, [], stride, [], stride, 0, n)[0] == []
                assert _interpret(mod, cpu, [], stride, [], stride, n, 0)[0] == []


@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    f = getattr(L, NAME)
    f.argtypes = [P, P, SZ, SZ]
    f.restype = SZ
    f = getattr(L, STRIDED)
    f.argtypes = [P, SZ, P, SZ, SZ, SZ]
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


def test_strided_against_definition(lib):
    """Each array at its own misalignment, the gaps and what lies past both ends checked after the call."""
    rng = random.Random(10)
    shapes = SMALL + [(33, 9), (9, 33), (100, 17), (17, 100), (64, 64)]
    lines = [Strided(rng, frames, 8, 0, 256 - frames) for frames in (1, 2, 4, 8, 16, 32, 64, 255, 256)]     # O10's
    lines += [Strided(rng, 8, frames, 256 - frames, 0) for frames in (1, 2, 4, 8, 16, 32, 64, 255, 256)]
    for m in [Strided(rng, w, h, *more) for w, h in shapes for more in rng.sample(GAPS, 2)] + lines:
        shift_out, shift_src = rng.choice(((0, 0), (4, 0), (0, 4), (1, 2), (12, 20), (16, 8), (31, 17)))
        guard, at, bufs = bytes([0xEE]) * 64, [], []
        for words, shift in ((m.out, shift_out), (m.src, shift_src)):
            data = guard + _bytes(words) + guard
            buf = ctypes.create_string_buffer(len(data) + 128)
            at.append((ctypes.addressof(buf) + 63 & ~63) + shift)
            ctypes.memmove(at[-1], data, len(data))
            bufs.append(buf)
        assert getattr(lib, STRIDED)(at[0] + 64, m.stride_out, at[1] + 64, m.stride_src, m.w, m.h) == 0
        out, src = (ctypes.string_at(a, 4 * len(x) + 128) for a, x in zip(at, (m.out, m.src)))
        tag = (m.w, m.h, m.stride_out, m.stride_src, shift_out, shift_src)
        assert out == guard + _bytes(m.want()) + guard, tag
        assert src == guard + _bytes(m.src) + guard, (tag, "wrote to src")


def test_the_same_matrix_by_either_entry(lib):
    """nvol_transpose_f32 is the strided one with the rows one after another."""
    rng = random.Random(11)
    for w, h in [(3, 5), (8, 8), (17, 9), (256, 8), (8, 256), (100, 33)]:
        words, out = _words(rng, w * h), ctypes.create_string_buffer(4 * w * h)
        assert getattr(lib, STRIDED)(out, h, _bytes(words), w, w, h) == 0
        assert _list(out.raw) == _run(lib, words, w, h), (w, h)


def _striped(rows):
    """`rows` pages that can be read and written, a page without access before each and after the last: (the address of
    the first, the distance between two, keep-alive)."""
    page, n = mmap.PAGESIZE, 2 * rows + 1
    if sys.platform == "win32":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.VirtualAlloc.restype = P
        k32.VirtualAlloc.argtypes = [P, SZ, ctypes.c_uint32, ctypes.c_uint32]
        k32.VirtualProtect.argtypes = [P, SZ, ctypes.c_uint32, P]
        base, keep, old = k32.VirtualAlloc(None, n * page, 0x3000, 0x04), None, ctypes.c_uint32()
        for k in range(0, n, 2):
            assert k32.VirtualProtect(base + k * page, page, 0x01, ctypes.byref(old))
    else:
        keep = mmap.mmap(-1, n * page)
        base = ctypes.addressof(ctypes.c_char.from_buffer(keep))
        libc = ctypes.CDLL(None)
        libc.mprotect.argtypes = [P, SZ, ctypes.c_int]
        for k in range(0, n, 2):
            assert libc.mprotect(base + k * page, page, 0) == 0
    return base + page, 2 * page, keep


def test_gaps_without_access(lib):
    """Every row of src, then of out, at the start and at the end of a page of its own, and no access between
    them: a read or a write in a gap faults."""
    rng = random.Random(12)
    rows, step, _keep = _striped(33)
    page = step // 2
    for w, h in [(w, h) for w in (1, 3, 4, 5, 7, 8, 9, 15, 16, 17, 33) for h in (1, 3, 4, 5, 8, 9, 16, 17, 33)]:
        words = _words(rng, w * h)
        for at_end in (False, True):
            first = rows + (page - 4 * w if at_end else 0)
            for y in range(h):
                ctypes.memmove(first + y * step, _bytes(words[y * w:(y + 1) * w]), 4 * w)
            out = ctypes.create_string_buffer(4 * w * h)
            assert getattr(lib, STRIDED)(out, h, first, step // 4, w, h) == 0
            _check(words, w, h, _list(out.raw), ("src", at_end))
            first = rows + (page - 4 * h if at_end else 0)
            assert getattr(lib, STRIDED)(first, step // 4, _bytes(words), w, w, h) == 0
            got = [x for k in range(w) for x in _list(ctypes.string_at(first + k * step, 4 * h))]
            _check(words, w, h, got, ("out", at_end))
