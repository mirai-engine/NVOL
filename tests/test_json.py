"""simdjson stage 1 (nvol_json_index_raw): the compiled library against the byte-by-byte oracle,
over documents split into several calls (the state carried between them), on each forced
dispatch path."""
import ctypes
import random
import re

import pytest

from nvol import oracle
from nvol.kernels import build_modules
from nvol.__main__ import json_cases
from nvol.__main__ import json_same
from nvol.kernels.json import STATE_BYTES, STATE_WORDS
from conftest import paths

PATHS = paths({"ssse3": 0, "avx2": 1, "sse42": 2, "scalar": 3})
P = ctypes.c_void_p


@pytest.fixture(params=list(PATHS))
def lib(request, native):
    L = native._lib
    L.nvol_json_index_raw.argtypes = [P, P, ctypes.c_size_t, ctypes.c_size_t, P]
    L.nvol_json_index_raw.restype = ctypes.c_size_t
    L.nvol_test_set_avx2(PATHS[request.param])
    yield L
    L.nvol_test_set_avx2(-1)


def _index(L, data, splits, state, off):
    """Positions and final state words; the blocks sit `off` bytes into their buffer."""
    buf = ctypes.create_string_buffer(off + len(data))
    ctypes.memmove(ctypes.addressof(buf) + off, data, len(data))
    st = (ctypes.c_uint64 * (STATE_BYTES // 8))(*state)
    out = (ctypes.c_uint32 * len(data))()
    pos, at = [], 0
    for k in splits:
        n = L.nvol_json_index_raw(st, ctypes.addressof(buf) + off + 64 * at, k, 64 * at, out)
        pos += list(out[:n])
        at += k
    return pos, tuple(st[:STATE_WORDS]) + (bytes(st)[-3:],)


def _same(got, want):
    return json_same(got, want)


def test_random(lib):
    rng = random.Random(35)
    for data, splits, state in json_cases(rng, 1500):
        got = _index(lib, data, splits, state, rng.randrange(64))
        want = oracle.json_index(data, 0, state)
        assert _same(got, want), (data, splits, state, got, want)


def test_document(lib):
    """A small document: the positions simdjson gives (an operator, or the first byte of a
    scalar or of a string), and nothing inside the strings."""
    doc = b'{"a": [1, 2.5, true, "x\\"y"], "b\\\\": null}'
    data = doc + b" " * (64 - len(doc))
    pos, st = _index(lib, data, [1], (0, 0, 0, 0), 0)
    assert bytes(data[i] for i in pos) == b'{":[1,2,t,"],":n}'
    assert st[:6] == (0, 0, 0, 0, 0, 0)


def test_state_size():
    assert STATE_BYTES == 80


def test_unclosed_string_and_control_byte(lib):
    data = b'"ab\x01' + b" " * 60
    pos, st = _index(lib, data, [1], (0, 0, 0, 0), 0)
    assert pos == [0]
    assert st[1] == (1 << 64) - 1 and st[3] != 0 and st[4] == 0


def test_utf8(lib):
    """Valid text, an invalid byte, and a code point cut at the end of the call."""
    pad = b" " * 64
    ok = ('["caf' + chr(0xE9) + ' ' + chr(0x20AC) + ' ' + chr(0x1F600) + '"]').encode()
    _, st = _index(lib, (ok + pad)[:64], [1], (0, 0, 0, 0), 0)
    assert st[4] == 0 and st[5] == 0
    _, st = _index(lib, (b'["a' + bytes([0xFF]) + b'"]' + pad)[:64], [1], (0, 0, 0, 0), 0)
    assert st[4] != 0
    cut = b" " * 62 + bytes([0xE2, 0x82])
    _, st = _index(lib, cut, [1], (0, 0, 0, 0), 0)
    assert st[4] == 0 and st[5] != 0 and st[6] == bytes([0x20, 0xE2, 0x82])
    _, st = _index(lib, cut + bytes([0xAC]) + b" " * 63, [1, 1], (0, 0, 0, 0), 0)
    assert st[4] == 0 and st[5] == 0


@pytest.mark.parametrize("lang", ["c", "cpp", "rust", "odin", "python"])
def test_the_family_alone_has_its_constant(lang):
    """`gen --kernels json`: STATE_BYTES comes with the family (C and C++ wrote it only next to
    the byte set's constants)."""
    from nvol.backends import c, odin, python, rust
    from nvol.kernels.json import STATE_BYTES
    mods = build_modules(["utf8", "json"])
    files = {"c": lambda: c.generate(mods, "c"), "cpp": lambda: c.generate(mods, "cpp"),
             "rust": lambda: rust.generate(mods), "odin": lambda: odin.generate(mods),
             "python": lambda: python.generate(mods)}[lang]()
    assert re.search(rf"JSON_STATE_BYTES\b.*\b{STATE_BYTES}\b", "\n".join(files.values()))
