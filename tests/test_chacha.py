"""ChaCha (nvol/kernels/chacha.py): the interpreter, and every native backend (the C, NASM,
MASM and GNU as, the `native` fixture) on every forced path (SSE2, SSSE3, AVX2; NEON on
aarch64), against the oracle (nvol/oracle_crypto.py) and the documents' vectors.

The lengths cross every step of the cores (64-byte blocks, 256-byte SSE2/SSSE3/NEON steps,
512-byte AVX2 steps, the scalar tail); the counters cross 2^32 (the original layout carries
into word 13 there, and the vector cores hand a step that would wrap to the scalar loop)."""
import ctypes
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
PATHS = paths({"sse2": 3, "ssse3": 0, "avx2": 1})
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
LENS = [0, 1, 3, 4, 63, 64, 65, 127, 128, 191, 255, 256, 257, 319, 383, 511, 512, 513, 575,
        767, 768, 1023, 1024, 1025, 1536, 2049, 4103]


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


x = bytes.fromhex


def _cases(seed):
    """(function, args after out/msg/len as Python values, msg, expected)."""
    rng = random.Random(seed)
    out = []
    for n in LENS:
        k, m = rng.randbytes(32), rng.randbytes(n)
        n12, n8, n24 = rng.randbytes(12), rng.randbytes(8), rng.randbytes(24)
        c32 = rng.choice([0, 1, rng.randrange(1 << 20)])
        c64 = rng.choice([0, (1 << 32) - 3, (1 << 32) - 9, rng.randrange(1 << 62)])
        for r in (8, 12, 20):
            out.append(("nvol_chacha_ietf_xor", [k, n12, c32, r], m, oc.chacha_ietf(k, c32, n12, m, r)))
            out.append(("nvol_chacha_xor", [k, n8, c64, r], m, oc.chacha(k, c64, n8, m, r)))
        out.append(("nvol_chacha20_ietf_xor", [k, n12, c32], m, oc.chacha20(k, c32, n12, m)))
        out.append(("nvol_chacha20_xor", [k, n8, c64], m, oc.chacha20_original(k, c64, n8, m)))
        out.append(("nvol_xchacha20_xor", [k, n24, c64], m, oc.xchacha20_original(k, c64, n24, m)))
    return out


SIGS = {"nvol_chacha_ietf_xor": [P, P, U32, U32], "nvol_chacha_xor": [P, P, U64, U32],
        "nvol_chacha20_ietf_xor": [P, P, U32], "nvol_chacha20_xor": [P, P, U64],
        "nvol_xchacha20_xor": [P, P, U64]}


# ---- the interpreter ----

@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter(arch):
    mod = build_modules(["chacha"])[arch]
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


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_interpreter_hchacha_drg(arch):
    mod = build_modules(["chacha"])[arch]
    rng = random.Random(2)
    for _ in range(4):
        k, n = rng.randbytes(32), rng.randbytes(16)
        mem = Memory(k, 0x10000)
        mem.add(n, 0x20000)
        mem.add(bytes(32), 0x30000)
        Interpreter(mod, mem, {}).call("nvol_hchacha20", [0x30000, 0x10000, 0x20000])
        assert mem.region(0x30000)[:32] == oc.hchacha20(k, n)
    for n in (0, 1, 300, 1030):
        seed = rng.randbytes(32)
        mem = Memory(seed, 0x10000)
        mem.add(b"\xAA" * n, 0x40000)
        Interpreter(mod, mem, {}).call("nvol_random_deterministic", [0x40000, n, 0x10000])
        assert mem.region(0x40000)[:n] == oc.random_deterministic(seed, n), n


# ---- native ----

@pytest.fixture(params=list(PATHS))
def lib(native, request):
    L = native._lib
    for name, rest in SIGS.items():
        f = getattr(L, name)
        f.argtypes = [P, P, SZ] + rest
        f.restype = SZ
    L.nvol_hchacha20.argtypes = [P, P, P]
    L.nvol_hchacha20.restype = None
    L.nvol_random_deterministic.argtypes = [P, SZ, P]
    L.nvol_random_deterministic.restype = SZ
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


def test_in_place(lib):
    for name, args, m, want in _cases(4)[::3]:
        assert _call(lib, name, args, m, inplace=True) == want, (name, len(m))


def test_unaligned(lib):
    """The message and the output at odd addresses (the cores load and store unaligned)."""
    rng = random.Random(5)
    for n in (257, 515, 1031):
        k, nonce, m = rng.randbytes(32), rng.randbytes(12), rng.randbytes(n)
        src, dst = ctypes.create_string_buffer(m, n + 8), ctypes.create_string_buffer(n + 8)
        src2 = ctypes.create_string_buffer(n + 8)
        ctypes.memmove(ctypes.addressof(src2) + 3, m, n)
        lib.nvol_chacha20_ietf_xor(ctypes.addressof(dst) + 5, ctypes.addressof(src2) + 3, n,
                                   _buf(k), _buf(nonce), 7)
        assert dst.raw[5:5 + n] == oc.chacha20(k, 7, nonce, m), n


def test_vectors(lib):
    rfc, fam, xc = _load("rfc8439.json"), _load("chacha-family.json"), _load("xchacha-03.json")
    for v in rfc["chacha20"]:
        m = x(v["plaintext"])
        assert _call(lib, "nvol_chacha20_ietf_xor", [x(v["key"]), x(v["nonce"]), v["counter"]], m) \
            == x(v["ciphertext"]), v["source"]
    for v in rfc["chacha20_block"]:
        assert _call(lib, "nvol_chacha20_ietf_xor", [x(v["key"]), x(v["nonce"]), v["counter"]],
                     bytes(64)) == x(v["keystream"]), v["source"]
    for v in fam["chacha"]:
        if len(x(v["key"])) != 32:
            continue                 # 128-bit keys: not offered (the module's docstring)
        assert _call(lib, "nvol_chacha_xor", [x(v["key"]), x(v["iv"]), 0, v["rounds"]], bytes(128)) \
            == x(v["keystream"]), v["source"]
    for v in xc["hchacha20"]:
        out = ctypes.create_string_buffer(32)
        lib.nvol_hchacha20(out, _buf(x(v["key"])), _buf(x(v["nonce"])))
        assert out.raw == x(v["out"]), v["source"]


def test_hchacha_drg(lib):
    rng = random.Random(6)
    for _ in range(20):
        k, n = rng.randbytes(32), rng.randbytes(16)
        out = ctypes.create_string_buffer(32)
        lib.nvol_hchacha20(out, _buf(k), _buf(n))
        assert out.raw == oc.hchacha20(k, n)
    for n in (0, 1, 63, 64, 257, 513, 4100):
        seed = rng.randbytes(32)
        out = ctypes.create_string_buffer(b"\xAA" * n, max(1, n))
        assert lib.nvol_random_deterministic(out, n, _buf(seed)) == 0
        assert out.raw[:n] == oc.random_deterministic(seed, n), n


def test_counter_wraps(lib):
    """Across 2^32 blocks: the original layout carries into word 13 (libsodium); the IETF cores
    wrap word 12 alone (the public IETF functions refuse that: test_limits_refused)."""
    rng = random.Random(7)
    k, n8, n12 = rng.randbytes(32), rng.randbytes(8), rng.randbytes(12)
    for start in ((1 << 32) - 1, (1 << 32) - 5, (1 << 32) - 8, (1 << 33) - 2):
        m = rng.randbytes(64 * 20 + 7)
        assert _call(lib, "nvol_chacha20_xor", [k, n8, start], m) == oc.chacha20_original(k, start, n8, m)
    m = rng.randbytes(64 * 5)
    assert _call(lib, "nvol_chacha20_ietf_xor", [k, n12, 0xFFFFFFFB], m) == oc.chacha20(k, 0xFFFFFFFB, n12, m)


def _refused(L, name, args, n):
    """name(out, msg, n, ...) returns 1 and writes nothing (n may exceed the buffers: a refusal
    reads no input)."""
    out = ctypes.create_string_buffer(GUARD * 8)
    src = ctypes.create_string_buffer(bytes(128))
    keep = [_buf(a) if isinstance(a, bytes) else a for a in args]
    assert getattr(L, name)(out, src, n, *keep) == 1, (name, n, args[2:])
    assert out.raw[:128] == GUARD * 8, (name, n, "wrote on a refusal")


def test_limits_refused(lib):
    """Audit A5, A6: what the oracle refuses (a counter past 2^32 or 2^64 blocks, rounds other
    than 8, 12, 20, a DRG output over 2^38) returns 1 with nothing written; the last block
    before the limit is still taken."""
    rng = random.Random(8)
    k, n8, n12, n24 = rng.randbytes(32), rng.randbytes(8), rng.randbytes(12), rng.randbytes(24)
    top = 1 << 64
    for name, args, limit in (("nvol_chacha20_ietf_xor", [k, n12], 1 << 32),
                              ("nvol_chacha_ietf_xor", [k, n12], 1 << 32),
                              ("nvol_chacha20_xor", [k, n8], top), ("nvol_chacha_xor", [k, n8], top),
                              ("nvol_xchacha20_xor", [k, n24], top)):
        r = [] if "chacha20" in name else [20]
        for ctr, n in ((limit - 1, 65), (limit - 3, 64 * 3 + 1), (limit - 1, 1 << 40)):
            _refused(lib, name, args + [ctr] + r, n)
        if limit == top:        # a length near 2^64 (the block count must not overflow)
            _refused(lib, name, args + [top - (1 << 57)] + r, (1 << 64) - 1)
        m = rng.randbytes(64 * 2 + 9)
        assert _call(lib, name, args + [limit - 3] + r, m) is not None   # 3 blocks: allowed
    for rounds in (0, 1, 7, 10, 21, 256 + 20, 0xFFFFFFFF):
        _refused(lib, "nvol_chacha_ietf_xor", [k, n12, 0, rounds], 64)
        _refused(lib, "nvol_chacha_xor", [k, n8, 0, rounds], 64)
    out = ctypes.create_string_buffer(GUARD * 8)
    assert lib.nvol_random_deterministic(out, (1 << 38) + 1, _buf(k)) == 1
    assert out.raw[:128] == GUARD * 8
