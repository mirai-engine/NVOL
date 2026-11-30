"""The ChaCha family's oracles (nvol/oracle_crypto.py, PENDING C1b) against their documents.

tests/data/crypto/chacha-family.json and blake2-kat.json come from
tests/data/crypto/extract_family_vectors.py: draft-strombergson-chacha-test-vectors-01 (ChaCha8,
ChaCha12, ChaCha20, 128- and 256-bit keys), the Salsa20 specification's examples, the NaCl
paper's (HSalsa20, Salsa20, XSalsa20, secretbox, Poly1305), RFC 7693's (BLAKE2b and BLAKE2s,
its Appendix E self-test) and BLAKE2's blake2-kat.json. Python's hashlib.blake2b/2s, an
implementation independent of the oracle, is a second check on random parameters.

The NaCl paper's two 4 MiB streams (checked by their SHA-256) and the specification's
Salsa20^1000000 take 153 s together in pure Python (measured 2026-11-30): they run with
NVOL_SLOW=1.
"""
import hashlib
import json
import os
import random
import struct

import pytest

from nvol import oracle_crypto as oc

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")
SLOW = pytest.mark.skipif(not os.environ.get("NVOL_SLOW"), reason="NVOL_SLOW=1 runs it")


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


F = _load("chacha-family.json")
KAT = _load("blake2-kat.json")
SPEC, NACL, RFC = F["salsa20_spec"], F["nacl"], F["blake2_rfc7693"]
x = bytes.fromhex


def _ids(vs):
    return [v["source"] for v in vs]


def test_vector_counts():
    assert len(F["chacha"]) == 48
    assert {(len(x(v["key"])), v["rounds"]) for v in F["chacha"]} == {
        (k, r) for k in (16, 32) for r in (8, 12, 20)}
    assert {k: len(v) for k, v in SPEC.items()} == {
        "quarterround": 7, "rowround": 2, "columnround": 2, "doubleround": 2,
        "littleendian": 3, "hash": 3, "hash_iterated": 1, "expansion": 2}
    assert {k: len(v) for k, v in NACL.items()} == {
        "hsalsa20": 3, "salsa20_core": 1, "salsa20_stream": 1, "xsalsa20_stream": 1,
        "secretbox": 1, "poly1305": 1}
    assert len(KAT["blake2b"]) == len(KAT["blake2s"]) == 512


# ---- ChaCha8, ChaCha12, ChaCha20 ----

@pytest.mark.parametrize("v", F["chacha"], ids=_ids(F["chacha"]))
def test_chacha_rounds(v):
    key, iv, ks = x(v["key"]), x(v["iv"]), x(v["keystream"])
    assert oc.chacha_block(key, 0, iv, v["rounds"]) + oc.chacha_block(key, 1, iv, v["rounds"]) == ks
    assert oc.chacha(key, 0, iv, bytes(128), v["rounds"]) == ks


def test_chacha20_is_the_original_layout():
    # chacha at 20 rounds and a 32-byte key is chacha20_original
    r = random.Random(1)
    for _ in range(20):
        key, nonce = r.randbytes(32), r.randbytes(8)
        ctr, data = r.randrange(1 << 40), r.randbytes(r.randrange(300))
        assert oc.chacha(key, ctr, nonce, data) == oc.chacha20_original(key, ctr, nonce, data)


def test_chacha_ietf_at_20_rounds_is_rfc8439():
    r = random.Random(2)
    for _ in range(20):
        key, nonce = r.randbytes(32), r.randbytes(12)
        ctr, data = r.randrange(1 << 20), r.randbytes(r.randrange(300))
        assert oc.chacha_ietf(key, ctr, nonce, data) == oc.chacha20(key, ctr, nonce, data)


def test_chacha_refuses():
    with pytest.raises(ValueError):
        oc.chacha_block(bytes(32), 0, bytes(8), 10)
    with pytest.raises(ValueError):
        oc.chacha_block(bytes(24), 0, bytes(8))
    with pytest.raises(ValueError):
        oc.chacha_ietf(bytes(32), 0xFFFFFFFF, bytes(12), bytes(65), 8)    # the counter wraps


def test_random_deterministic():
    seed = bytes(range(32))
    assert oc.random_deterministic(seed, 0) == b""
    out = oc.random_deterministic(seed, 200)
    assert out == oc.chacha20(seed, 0, b"LibsodiumDRG", bytes(200))
    assert oc.random_deterministic(seed, 77) == out[:77]
    with pytest.raises(ValueError):
        oc.random_deterministic(bytes(31), 1)


# ---- Salsa20 ----

@pytest.mark.parametrize("v", SPEC["quarterround"], ids=_ids(SPEC["quarterround"]))
def test_salsa_quarterround(v):
    assert list(oc.salsa_quarterround(*v["in"])) == v["out"]


@pytest.mark.parametrize("name", ["rowround", "columnround", "doubleround"])
def test_salsa_rounds(name):
    f = getattr(oc, "salsa_" + name)
    for v in SPEC[name]:
        assert f(v["in"]) == v["out"], v["source"]


def test_salsa_littleendian():
    for v in SPEC["littleendian"]:
        assert list(struct.unpack("<I", bytes(v["in"]))) == v["out"], v["source"]


@pytest.mark.parametrize("v", SPEC["hash"], ids=_ids(SPEC["hash"]))
def test_salsa20_hash(v):
    assert oc.salsa20_hash(x(v["in"])) == x(v["out"])


@SLOW
def test_salsa20_hash_iterated():
    v = SPEC["hash_iterated"][0]
    b = x(v["in"])
    for _ in range(v["iterations"]):
        b = oc.salsa20_hash(b)
    assert b == x(v["out"])


def test_salsa20_expansion():
    # section 9: k0 = 1..16, k1 = 201..216, n = 101..116; the 32-byte and the 16-byte key
    k0, k1, n = bytes(range(1, 17)), bytes(range(201, 217)), bytes(range(101, 117))
    a, b = SPEC["expansion"]
    assert struct.pack("<16I", *oc._salsa_input(k0 + k1, n)) == x(a["input"])
    assert struct.pack("<16I", *oc._salsa_input(k0, n)) == x(b["input"])
    assert oc.salsa20_expand(k0 + k1, n) == x(a["out"])
    assert oc.salsa20_expand(k0, n) == x(b["out"])


def test_salsa20_reduced_rounds_differ():
    k, n = bytes(range(32)), bytes(16)
    outs = {oc.salsa20_expand(k, n, r) for r in (8, 12, 20)}
    assert len(outs) == 3
    with pytest.raises(ValueError):
        oc.salsa20_expand(k, n, 10)


@pytest.mark.parametrize("v", NACL["hsalsa20"], ids=_ids(NACL["hsalsa20"]))
def test_hsalsa20(v):
    assert oc.hsalsa20(x(v["key"]), x(v["in"])) == x(v["out"])


def test_hsalsa20_from_salsa20():
    # NaCl section 8: HSalsa20 is Salsa20's output minus the input at words 0, 5, 10, 15,
    # 6, 7, 8, 9
    r = random.Random(3)
    for _ in range(10):
        k, n = r.randbytes(32), r.randbytes(16)
        inp = oc._salsa_input(k, n)
        out = struct.unpack("<16I", oc.salsa20_expand(k, n))
        want = [(out[i] - inp[i]) & oc.MASK32 for i in (0, 5, 10, 15, 6, 7, 8, 9)]
        assert oc.hsalsa20(k, n) == struct.pack("<8I", *want)


def test_salsa20_core():
    v = NACL["salsa20_core"][0]
    k, n = x(v["key"]), x(v["in"])
    assert oc.salsa20_expand(k, n) == x(v["out"])
    assert x(v["out"]) == x(SPEC["expansion"][0]["out"])     # the paper repeats the spec's


def test_salsa20_stream_start():
    # the first blocks of the NaCl long stream, cheaply: block j is the expansion of
    # (nonce, j); the full 4 MiB is the slow test below
    v = NACL["salsa20_stream"][0]
    k, n = x(v["key"]), x(v["nonce"])
    s = oc.salsa20(k, 0, n, bytes(64 * 3))
    assert s == b"".join(oc.salsa20_expand(k, n + struct.pack("<Q", j)) for j in range(3))
    w = NACL["xsalsa20_stream"][0]
    assert oc.xsalsa20(x(w["key"]), x(w["nonce"]), bytes(64 * 3)) == s


@SLOW
@pytest.mark.parametrize("name", ["salsa20_stream", "xsalsa20_stream"])
def test_nacl_long_stream(name):
    v = NACL[name][0]
    if name == "salsa20_stream":
        s = oc.salsa20(x(v["key"]), 0, x(v["nonce"]), bytes(v["length"]))
    else:
        s = oc.xsalsa20(x(v["key"]), x(v["nonce"]), bytes(v["length"]))
    assert hashlib.sha256(s).hexdigest() == v["sha256"]


def test_xsalsa20_counter():
    r = random.Random(4)
    k, n, d = r.randbytes(32), r.randbytes(24), r.randbytes(200)
    full = oc.xsalsa20(k, n, bytes(64) + d)
    assert oc.xsalsa20(k, n, d, counter=1) == full[64:]


def test_secretbox():
    v = NACL["secretbox"][0]
    k, n, m, tag, ct = x(v["key"]), x(v["nonce"]), x(v["msg"]), x(v["tag"]), x(v["ciphertext"])
    assert oc.secretbox_seal(k, n, m) == (ct, tag)
    assert oc.secretbox_open(k, n, ct, tag) == m


def test_secretbox_refuses():
    v = NACL["secretbox"][0]
    k, n, tag, ct = x(v["key"]), x(v["nonce"]), x(v["tag"]), x(v["ciphertext"])
    flip = lambda b, i: b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]
    assert oc.secretbox_open(k, n, ct, flip(tag, 0)) is None
    assert oc.secretbox_open(k, n, flip(ct, len(ct) - 1), tag) is None
    assert oc.secretbox_open(k, flip(n, 23), ct, tag) is None
    assert oc.secretbox_open(flip(k, 0), n, ct, tag) is None


def test_secretbox_empty():
    k, n = bytes(range(32)), bytes(range(24))
    ct, tag = oc.secretbox_seal(k, n, b"")
    assert ct == b"" and oc.secretbox_open(k, n, ct, tag) == b""
    assert tag == oc.poly1305(oc.xsalsa20(k, n, bytes(32)), b"")


def test_nacl_poly1305():
    v = NACL["poly1305"][0]
    assert oc.poly1305(x(v["key"]), x(v["msg"])) == x(v["tag"])
    assert x(v["tag"]) == x(NACL["secretbox"][0]["tag"])


# ---- BLAKE2b, BLAKE2s ----

def _seq(n):
    return bytes(i & 0xFF for i in range(n))


@pytest.mark.parametrize("v", RFC["abc"], ids=_ids(RFC["abc"]))
def test_blake2_abc(v):
    f = oc.blake2b if v["hash"] == "blake2b" else oc.blake2s
    assert f(x(v["in"]), v["out_len"]) == x(v["out"])


def _selftest_seq(n, seed, mult):
    """RFC 7693 Appendix E's selftest_seq: a Fibonacci generator, the top byte of each word."""
    a, b, out = (mult * seed) & oc.MASK32, 1, bytearray()
    for _ in range(n):
        t = (a + b) & oc.MASK32
        a, b = b, t
        out.append(t >> 24)
    return bytes(out)


@pytest.mark.parametrize("name", ["blake2b", "blake2s"])
def test_blake2_rfc_selftest(name):
    st, mult = RFC["selftest"][name], RFC["selftest"]["seq_multiplier"]
    f = getattr(oc, name)
    acc = b""
    for outlen in st["md_len"]:
        for inlen in st["in_len"]:
            data = _selftest_seq(inlen, inlen, mult)
            acc += f(data, outlen)
            acc += f(data, outlen, key=_selftest_seq(outlen, outlen, mult))
    assert f(acc, 32) == x(st["grand_hash"])


@pytest.mark.parametrize("name", ["blake2b", "blake2s"])
def test_blake2_kat(name):
    f = getattr(oc, name)
    for v in KAT[name]:
        assert f(_seq(v["in_len"]), len(x(v["out"])), key=_seq(v["key_len"])) == x(v["out"]), v


@pytest.mark.parametrize("name,width", [("blake2b", 64), ("blake2s", 32)])
def test_blake2_against_hashlib(name, width):
    f, h = getattr(oc, name), getattr(hashlib, name)
    r = random.Random(5)
    for _ in range(150):
        data = r.randbytes(r.choice([0, 1, width - 1, width, width + 1, 2 * width - 1,
                                     2 * width, 2 * width + 1, 1000]))
        nn, key = r.randint(1, width), r.randbytes(r.randint(0, width))
        salt = r.randbytes(width // 4) if r.random() < 0.5 else b""
        person = r.randbytes(width // 4) if r.random() < 0.5 else b""
        assert f(data, nn, key, salt, person) == \
            h(data, digest_size=nn, key=key, salt=salt, person=person).digest()


def test_blake2_refuses():
    for f, w in ((oc.blake2b, 64), (oc.blake2s, 32)):
        for bad in (dict(out_len=0), dict(out_len=w + 1), dict(key=bytes(w + 1)),
                    dict(salt=bytes(3)), dict(person=bytes(w // 4 + 1))):
            with pytest.raises(ValueError):
                f(b"", **bad)
