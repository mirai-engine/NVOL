"""BLAKE2b and BLAKE2s (nvol/kernels/blake2.py): the interpreter, and every native backend (the
`native` fixture), against BLAKE2's KAT (blake2-kat.json: unkeyed and keyed, every input length
0-255) and the oracle (nvol/oracle_crypto.py blake2b, blake2s; digest lengths, keys, salt and
personalization), the input whole and in pieces."""
import ctypes
import json
import os
import random

from nvol import oracle_crypto as oc
from nvol.interp import Interpreter, Memory
from nvol.kernels import build_modules
from nvol.kernels.blake2 import STATE

P = ctypes.c_void_p
SZ = ctypes.c_size_t
U32 = ctypes.c_uint32
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
ALGS = {"blake2b": (64, oc.blake2b), "blake2s": (32, oc.blake2s)}


def _kat():
    with open(os.path.join(DATA, "blake2-kat.json"), encoding="utf-8") as f:
        return json.load(f)


def test_interpreter():
    mod = build_modules(["blake2"])["x86_64"]
    ST, IN, OUT, K, S = 0x100000, 0x200000, 0x300000, 0x400000, 0x500000
    rng = random.Random(1)
    for alg, (half, f) in ALGS.items():
        for n in (0, 1, 63, 64, 65, 129, 300):
            data, key = rng.randbytes(n), rng.randbytes(rng.randrange(half + 1))
            salt, pers = rng.randbytes(half // 4), rng.randbytes(half // 4)
            ol = rng.randrange(1, half + 1)
            mem = Memory(bytes(STATE), ST)
            for base, d in ((IN, data or b"\0"), (OUT, bytes(ol)), (K, key or b"\0"), (S, salt + pers)):
                mem.add(d, base)
            it = Interpreter(mod, mem, {})
            assert it.call(f"nvol_{alg}_init_salt_personal", [ST, ol, K, len(key), S, S + len(salt)]) == 0
            it.call(f"nvol_{alg}_update", [ST, IN, min(n, 5)])
            it.call(f"nvol_{alg}_update", [ST, IN + min(n, 5), n - min(n, 5)])
            it.call(f"nvol_{alg}_final", [ST, OUT])
            assert mem.region(OUT)[:ol] == f(data, ol, key, salt, pers), (alg, n)


def _setup(L):
    for alg in ALGS:
        for f, a in (("init", [P, SZ, P, SZ]), ("init_salt_personal", [P, SZ, P, SZ, P, P]),
                     ("update", [P, P, SZ]), ("final", [P, P])):
            fn = getattr(L, f"nvol_{alg}_{f}")
            fn.argtypes, fn.restype = a, U32
    return L


def _hash(L, alg, data, ol, key=b"", salt=None, pers=None, splits=(None,)):
    st = ctypes.create_string_buffer(STATE)
    if salt is None:
        r = getattr(L, f"nvol_{alg}_init")(st, ol, key, len(key))
    else:
        r = getattr(L, f"nvol_{alg}_init_salt_personal")(st, ol, key, len(key), salt, pers)
    if r:
        return r, None
    buf = ctypes.create_string_buffer(data, len(data) or 1)
    pos = 0
    for sp in splits:
        n = len(data) - pos if sp is None else sp
        getattr(L, f"nvol_{alg}_update")(st, ctypes.addressof(buf) + pos, n)
        pos += n
    out = ctypes.create_string_buffer(ol + 16)
    getattr(L, f"nvol_{alg}_final")(st, out)
    assert out.raw[ol:] == bytes(16), "wrote past outlen"
    return 0, out.raw[:ol]


def test_kat(native):
    L = _setup(native._lib)
    d = _kat()
    for alg in ALGS:
        for v in d[alg]:
            data, key = bytes(i % 256 for i in range(v["in_len"])), bytes(range(v["key_len"]))
            assert _hash(L, alg, data, len(v["out"]) // 2, key) == (0, bytes.fromhex(v["out"])), \
                (alg, v["in_len"], v["key_len"])


def test_against_oracle(native):
    L = _setup(native._lib)
    rng = random.Random(3)
    for alg, (half, f) in ALGS.items():
        for n in (0, 1, 2 * half - 1, 2 * half, 2 * half + 1, 1000, 4097):
            for _ in range(3):
                data, key = rng.randbytes(n), rng.randbytes(rng.randrange(half + 1))
                salt, pers = rng.randbytes(half // 4), rng.randbytes(half // 4)
                ol = rng.randrange(1, half + 1)
                cuts = (rng.randrange(n + 1), None)
                assert _hash(L, alg, data, ol, key, salt, pers, cuts) == (0, f(data, ol, key, salt, pers)), (alg, n)
                assert _hash(L, alg, data, ol, key) == (0, f(data, ol, key)), (alg, n)


def test_lengths_refused(native):
    L = _setup(native._lib)
    for alg, (half, _) in ALGS.items():
        for ol, kl in ((0, 0), (half + 1, 0), (1, half + 1)):
            st = ctypes.create_string_buffer(b"\xAA" * STATE, STATE)
            assert getattr(L, f"nvol_{alg}_init")(st, ol, bytes(kl), kl) == 1, (alg, ol, kl)
            assert st.raw == b"\xAA" * STATE, "wrote while refusing"
