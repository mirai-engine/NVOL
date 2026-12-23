"""Salsa20 (nvol/kernels/salsa.py): the interpreter, and every native backend (the C, NASM,
MASM and GNU as, the `native` fixture) on every forced path (SSE2, AVX2; NEON on aarch64),
against the oracle (nvol/oracle_crypto.py) and the documents' vectors (the Salsa20
specification's expansion, NaCl's HSalsa20 and its Salsa20 and XSalsa20 streams).

The lengths cross every step of the cores (64-byte blocks, 256-byte SSE2/NEON steps, 512-byte
AVX2 steps, the scalar tail); the counters cross 2^32 (word 8 carries into word 9, and the
vector cores hand a step that would wrap to the scalar loop)."""
import ctypes
import hashlib
import json
import os
import random

import pytest

from conftest import paths
from nvol import oracle_crypto as oc
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules

P = ctypes.c_void_p
SZ = ctypes.c_size_t
U32 = ctypes.c_uint32
U64 = ctypes.c_uint64
# the hook's 3 (SSE2 alone) and 0 (SSE2/SSSE3) both take the SSE2 core: Salsa20 has no SSSE3 one
PATHS = paths({"sse2": 3, "avx2": 1})
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
LENS = [0, 1, 3, 4, 63, 64, 65, 127, 128, 191, 255, 256, 257, 319, 383, 511, 512, 513, 575,
        767, 768, 1023, 1024, 1025, 1536, 2049, 4103]
x = bytes.fromhex


def _family():
    with open(os.path.join(DATA, "chacha-family.json"), encoding="utf-8") as f:
        return json.load(f)


def _cases(seed):
    """(function, args after out/msg/len as Python values, msg, expected)."""
    rng = random.Random(seed)
    out = []
    for n in LENS:
        k, m = rng.randbytes(32), rng.randbytes(n)
        n8, n24 = rng.randbytes(8), rng.randbytes(24)
        c64 = rng.choice([0, 1, (1 << 32) - 3, (1 << 32) - 9, rng.randrange(1 << 62)])
        for r in (8, 12, 20):
            out.append(("nvol_salsa_xor", [k, n8, c64, r], m, oc.salsa20(k, c64, n8, m, r)))
        out.append(("nvol_salsa20_xor", [k, n8, c64], m, oc.salsa20(k, c64, n8, m)))
        out.append(("nvol_salsa2012_xor", [k, n8, c64], m, oc.salsa20(k, c64, n8, m, 12)))
        out.append(("nvol_salsa208_xor", [k, n8, c64], m, oc.salsa20(k, c64, n8, m, 8)))
        out.append(("nvol_xsalsa20_xor", [k, n24, c64], m, oc.xsalsa20(k, n24, m, c64)))
    return out


SIGS = {"nvol_salsa_xor": [P, P, U64, U32], "nvol_salsa20_xor": [P, P, U64],
        "nvol_salsa2012_xor": [P, P, U64], "nvol_salsa208_xor": [P, P, U64],
        "nvol_xsalsa20_xor": [P, P, U64]}


# ---- the interpreter ----

@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["chacha", "salsa"])[arch]
    for name, args, m, want in _cases(1)[::7]:         # the interpreter is slow: every 7th
        mem = Memory(m, 0x10000)
        mem.add(bytes(len(m)), 0x80000)
        ptrs, at = [], 0x200000
        for a in args:
            if isinstance(a, bytes):
                mem.add(a, at)
                ptrs.append(at)
                at += 0x1000
            else:
                ptrs.append(a)
        got = Interpreter(mod, mem, {}).call(name, [0x80000, 0x10000, len(m)] + ptrs)
        assert got == 0 and mem.region(0x80000)[:len(m)] == want, (arch, name, len(m), args[2:])


def _wrap_cases():
    """Tails of the row loop (every residue of a block and one to six blocks) with the counter's
    low word wrapping before, inside and after them: the AVX2 pair may not straddle the wrap."""
    rng = random.Random(8)
    k, n8 = rng.randbytes(32), rng.randbytes(8)
    for n in list(range(1, 64, 5)) + [63, 64, 65, 127, 128, 129, 191, 192, 200, 256, 330, 384]:
        for back in (1, 2, 3, 4):
            c = (7 << 32) + (1 << 32) - back
            m = rng.randbytes(n)
            yield k, n8, c, m, oc.salsa20(k, c, n8, m)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter_wrap(arch):
    mod = build_modules(["chacha", "salsa"])[arch]
    for avx2 in ((True, False) if arch == "x86_64" else (False,)):
        for k, n8, c, m, want in list(_wrap_cases())[::3]:
            mem = Memory(m, 0x10000)
            for at, x in ((0x80000, bytes(len(m))), (0x200000, k), (0x201000, n8)):
                mem.add(x, at)
            got = Interpreter(mod, mem, {"avx2": avx2}).call(
                "nvol_salsa20_xor", [0x80000, 0x10000, len(m), 0x200000, 0x201000, c])
            assert got == 0 and mem.region(0x80000)[:len(m)] == want, (arch, avx2, len(m), hex(c))


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter_hsalsa(arch):
    mod = build_modules(["chacha", "salsa"])[arch]
    rng = random.Random(2)
    for _ in range(4):
        k, n = rng.randbytes(32), rng.randbytes(16)
        mem = Memory(k, 0x10000)
        mem.add(n, 0x20000)
        mem.add(bytes(32), 0x30000)
        Interpreter(mod, mem, {}).call("nvol_hsalsa20", [0x30000, 0x10000, 0x20000])
        assert mem.region(0x30000)[:32] == oc.hsalsa20(k, n)


# ---- native ----

@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for name, rest in SIGS.items():
        f = getattr(L, name)
        f.argtypes = [P, P, SZ] + rest
        f.restype = SZ
    L.nvol_hsalsa20.argtypes = [P, P, P]
    L.nvol_hsalsa20.restype = None
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _buf(b):
    return ctypes.create_string_buffer(b, max(1, len(b)))


GUARD = bytes([0xEE]) * 16


def _call(L, name, args, m, inplace=False):
    """out = name(m, ...); the 16 bytes after the output must stay untouched."""
    src = ctypes.create_string_buffer(m + GUARD, len(m) + 16)
    dst = src if inplace else ctypes.create_string_buffer(bytes(len(m)) + GUARD, len(m) + 16)
    keep = [_buf(a) if isinstance(a, bytes) else a for a in args]
    assert getattr(L, name)(dst, src, len(m), *keep) == 0
    assert dst.raw[len(m):len(m) + 16] == GUARD, (name, len(m), "wrote past len")
    return dst.raw[:len(m)]


def test_against_oracle(lib):
    for name, args, m, want in _cases(3):
        assert _call(lib, name, args, m) == want, (name, len(m), args[2:])


def test_counter_wrap(lib):
    for k, n8, c, m, want in _wrap_cases():
        assert _call(lib, "nvol_salsa20_xor", [k, n8, c], m) == want, (len(m), hex(c))


def test_in_place(lib):
    for name, args, m, want in _cases(4)[::3]:
        assert _call(lib, name, args, m, inplace=True) == want, (name, len(m))


def test_unaligned(lib):
    """The message and the output at odd addresses (the cores load and store unaligned)."""
    rng = random.Random(5)
    for n in (257, 515, 1031):
        k, nonce, m = rng.randbytes(32), rng.randbytes(8), rng.randbytes(n)
        dst = ctypes.create_string_buffer(n + 8)
        src = ctypes.create_string_buffer(n + 8)
        ctypes.memmove(ctypes.addressof(src) + 3, m, n)
        lib.nvol_salsa20_xor(ctypes.addressof(dst) + 5, ctypes.addressof(src) + 3, n,
                             _buf(k), _buf(nonce), 7)
        assert dst.raw[5:5 + n] == oc.salsa20(k, 7, nonce, m), n


def test_vectors(lib):
    fam = _family()
    spec, nacl = fam["salsa20_spec"], fam["nacl"]
    # the specification's section 9 example: a 32-byte key, n = nonce (8 bytes) || counter
    k = bytes(range(1, 17)) + bytes(range(201, 217))
    n = bytes(range(101, 117))
    assert _call(lib, "nvol_salsa20_xor", [k, n[:8], int.from_bytes(n[8:], "little")], bytes(64)) \
        == x(spec["expansion"][0]["out"])
    for v in nacl["hsalsa20"]:
        out = ctypes.create_string_buffer(32)
        lib.nvol_hsalsa20(out, _buf(x(v["key"])), _buf(x(v["in"])))
        assert out.raw == x(v["out"]), v["source"]
    for v in nacl["salsa20_stream"]:
        s = _call(lib, "nvol_salsa20_xor", [x(v["key"]), x(v["nonce"]), 0], bytes(v["length"]))
        assert hashlib.sha256(s).hexdigest() == v["sha256"], v["source"]
    for v in nacl["xsalsa20_stream"]:
        s = _call(lib, "nvol_xsalsa20_xor", [x(v["key"]), x(v["nonce"]), 0], bytes(v["length"]))
        assert hashlib.sha256(s).hexdigest() == v["sha256"], v["source"]


def test_hsalsa(lib):
    rng = random.Random(6)
    for _ in range(20):
        k, n = rng.randbytes(32), rng.randbytes(16)
        out = ctypes.create_string_buffer(32)
        lib.nvol_hsalsa20(out, _buf(k), _buf(n))
        assert out.raw == oc.hsalsa20(k, n)


def test_counter_carries(lib):
    """Across 2^32 blocks word 8 carries into word 9 (libsodium's crypto_stream_salsa20)."""
    rng = random.Random(7)
    k, n8, n24 = rng.randbytes(32), rng.randbytes(8), rng.randbytes(24)
    for start in ((1 << 32) - 1, (1 << 32) - 5, (1 << 32) - 8, (1 << 33) - 2):
        m = rng.randbytes(64 * 20 + 7)
        assert _call(lib, "nvol_salsa20_xor", [k, n8, start], m) == oc.salsa20(k, start, n8, m)
        assert _call(lib, "nvol_xsalsa20_xor", [k, n24, start], m) == oc.xsalsa20(k, n24, m, start)


def _refused(L, name, args, n):
    """name(out, msg, n, ...) returns 1 and writes nothing (n may exceed the buffers: a refusal
    reads no input)."""
    out = ctypes.create_string_buffer(GUARD * 8)
    src = ctypes.create_string_buffer(bytes(128))
    keep = [_buf(a) if isinstance(a, bytes) else a for a in args]
    assert getattr(L, name)(out, src, n, *keep) == 1, (name, n, args[2:])
    assert out.raw[:128] == GUARD * 8, (name, n, "wrote on a refusal")


def test_limits_refused(lib):
    """What the oracle refuses (a counter past 2^64 blocks, rounds other than 8, 12, 20) returns
    1 with nothing written; the last blocks before the limit are still taken."""
    rng = random.Random(8)
    k, n8, n24 = rng.randbytes(32), rng.randbytes(8), rng.randbytes(24)
    top = 1 << 64
    for name, args in (("nvol_salsa20_xor", [k, n8]), ("nvol_salsa2012_xor", [k, n8]),
                       ("nvol_salsa208_xor", [k, n8]), ("nvol_salsa_xor", [k, n8]),
                       ("nvol_xsalsa20_xor", [k, n24])):
        r = [20] if name == "nvol_salsa_xor" else []
        for ctr, n in ((top - 1, 65), (top - 3, 64 * 3 + 1), (top - 1, 1 << 40)):
            _refused(lib, name, args + [ctr] + r, n)
        _refused(lib, name, args + [top - (1 << 57)] + r, (1 << 64) - 1)
        m = rng.randbytes(64 * 2 + 9)
        assert _call(lib, name, args + [top - 3] + r, m) is not None   # 3 blocks: allowed
    for rounds in (0, 1, 7, 10, 21, 256 + 20, 0xFFFFFFFF):
        _refused(lib, "nvol_salsa_xor", [k, n8, 0, rounds], 64)
