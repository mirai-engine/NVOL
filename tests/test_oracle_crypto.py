"""The cryptography oracle (nvol/oracle_crypto.py) against the vectors of its documents.

tests/data/crypto/rfc8439.json and xchacha-03.json are extracted from RFC 8439 and
draft-irtf-cfrg-xchacha-03 by tests/data/crypto/extract_vectors.py; every vector there must
pass, and the AEADs must refuse a tampered tag, ciphertext, AAD or nonce."""
import json
import os

import pytest

from nvol import oracle_crypto as oc

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


RFC = _load("rfc8439.json")
XC = _load("xchacha-03.json")
x = bytes.fromhex


def _ids(vs):
    return [v["source"] for v in vs]


def test_vector_counts():
    # what the documents hold; a change in the extraction shows here first
    assert {k: len(v) for k, v in RFC.items() if isinstance(v, list)} == {
        "chacha20_block": 5, "chacha20": 4, "poly1305": 12, "poly1305_keygen": 4, "aead": 2}
    assert {k: len(v) for k, v in XC.items() if isinstance(v, list)} == {
        "hchacha20": 1, "xchacha20": 2, "xaead": 1}


def test_quarter_round_rfc_2_1_1():
    s = [0] * 16
    s[0:4] = [0x11111111, 0x01020304, 0x9B8D6F43, 0x01234567]
    oc.quarter_round(s, 0, 1, 2, 3)
    assert s[0:4] == [0xEA2A92F4, 0xCB1CF8CE, 0x4581472E, 0x5881C4BB]


@pytest.mark.parametrize("v", RFC["chacha20_block"], ids=_ids(RFC["chacha20_block"]))
def test_chacha20_block(v):
    assert oc.chacha20_block(x(v["key"]), v["counter"], x(v["nonce"])) == x(v["keystream"])


@pytest.mark.parametrize("v", RFC["chacha20"], ids=_ids(RFC["chacha20"]))
def test_chacha20(v):
    key, nonce, pt, ct = x(v["key"]), x(v["nonce"]), x(v["plaintext"]), x(v["ciphertext"])
    assert oc.chacha20(key, v["counter"], nonce, pt) == ct
    assert oc.chacha20(key, v["counter"], nonce, ct) == pt


@pytest.mark.parametrize("v", RFC["poly1305"], ids=_ids(RFC["poly1305"]))
def test_poly1305(v):
    assert oc.poly1305(x(v["key"]), x(v["msg"])) == x(v["tag"])


@pytest.mark.parametrize("v", RFC["poly1305_keygen"], ids=_ids(RFC["poly1305_keygen"]))
def test_poly1305_key_gen(v):
    assert oc.poly1305_key_gen(x(v["key"]), x(v["nonce"])) == x(v["otk"])


def _aead_cases(seal, opn, v):
    key, nonce, aad, pt = x(v["key"]), x(v["nonce"]), x(v["aad"]), x(v["plaintext"])
    ct, tag = seal(key, nonce, aad, pt)
    assert (ct, tag) == (x(v["ciphertext"]), x(v["tag"]))
    assert opn(key, nonce, aad, ct, tag) == pt
    flip = lambda b, i: b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]
    assert opn(key, nonce, aad, ct, flip(tag, 15)) is None
    assert opn(key, nonce, aad, flip(ct, 0), tag) is None
    assert opn(key, flip(nonce, 0), aad, ct, tag) is None
    if aad:
        assert opn(key, nonce, flip(aad, len(aad) - 1), ct, tag) is None
    assert opn(key, nonce, aad + b"\0", ct, tag) is None


@pytest.mark.parametrize("v", RFC["aead"], ids=_ids(RFC["aead"]))
def test_aead_chacha20_poly1305(v):
    _aead_cases(oc.aead_chacha20_poly1305_seal, oc.aead_chacha20_poly1305_open, v)


@pytest.mark.parametrize("v", XC["hchacha20"], ids=_ids(XC["hchacha20"]))
def test_hchacha20(v):
    assert oc.hchacha20(x(v["key"]), x(v["nonce"])) == x(v["out"])


@pytest.mark.parametrize("v", XC["xchacha20"], ids=_ids(XC["xchacha20"]))
def test_xchacha20(v):
    key, nonce, pt = x(v["key"]), x(v["nonce"]), x(v["plaintext"])
    assert oc.xchacha20(key, v["counter"], nonce, bytes(len(pt))) == x(v["keystream"])
    assert oc.xchacha20(key, v["counter"], nonce, pt) == x(v["ciphertext"])


@pytest.mark.parametrize("v", XC["xaead"], ids=_ids(XC["xaead"]))
def test_aead_xchacha20_poly1305(v):
    _aead_cases(oc.aead_xchacha20_poly1305_seal, oc.aead_xchacha20_poly1305_open, v)


def test_original_layout_matches_rfc_where_they_meet():
    # with a nonce whose first word is the high half of the 64-bit counter, the original block
    # (counter words 12-13, nonce 14-15) is RFC 8439's block (counter 12, nonce 13-15)
    key = bytes(range(32))
    for counter in (0, 1, 0xFFFF_FFFF):
        hi = 0x0102_0304
        n8 = bytes(range(40, 48))
        rfc = oc.chacha20_block(key, counter, hi.to_bytes(4, "little") + n8)
        assert oc.chacha20_block_original(key, (hi << 32) | counter, n8) == rfc


def test_counter_limits():
    key, nonce = bytes(32), bytes(12)
    with pytest.raises(ValueError):
        oc.chacha20(key, 0xFFFF_FFFF, nonce, bytes(65))      # a second block would wrap
    assert len(oc.chacha20(key, 0xFFFF_FFFF, nonce, bytes(64))) == 64
    # the original form carries into word 13 instead
    a = oc.chacha20_original(key, 0xFFFF_FFFF, bytes(8), bytes(128))[64:]
    assert a == oc.chacha20_block_original(key, 1 << 32, bytes(8))
