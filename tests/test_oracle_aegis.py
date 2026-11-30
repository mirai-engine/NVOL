"""The AEGIS-128L and AEGIS-256 oracle (nvol/oracle_crypto.py) against the CFRG draft's vectors.

tests/data/crypto/aegis-18.json is extracted from draft-irtf-cfrg-aegis-aead-18 appendix A.1-A.3
by tests/data/crypto/extract_aegis_vectors.py: AESRound, each variant's Update, and nine AEAD
vectors each, four of which must fail. Both tag lengths are checked everywhere."""
import json
import os

import pytest

from nvol import oracle_crypto as oc

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto", "aegis-18.json"),
          encoding="utf-8") as f:
    AV = json.load(f)
x = bytes.fromhex
VARIANTS = {"aegis128l": (oc._Aegis128L, oc.aegis128l_seal, oc.aegis128l_open),
            "aegis256": (oc._Aegis256, oc.aegis256_seal, oc.aegis256_open)}
CASES = [(n, v) for n in VARIANTS for v in AV[n]["aead"]]


def test_vector_counts():
    assert len(AV["aes_round"]) == 1
    for n in VARIANTS:
        assert (len(AV[n]["update"]), len(AV[n]["aead"])) == (1, 9)
        assert [v["fail"] for v in AV[n]["aead"]] == [False] * 5 + [True] * 4


def test_aes_round_a_1():
    v = AV["aes_round"][0]
    assert oc.aes_round(x(v["in"]), x(v["rk"])) == x(v["out"])


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_update(name):
    cls = VARIANTS[name][0]
    v = AV[name]["update"][0]
    st = cls.__new__(cls)                    # the state as given, without Init
    st.s = [x(b) for b in v["state"]]
    st.update(*[x(m) for m in v["m"]])
    assert [b.hex() for b in st.s] == v["after"]


def _flip(b, i):
    return b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]


@pytest.mark.parametrize("name,v", CASES, ids=["%s %s" % (n, v["source"].split()[-1]) for n, v in CASES])
def test_aead(name, v):
    _, seal, opn = VARIANTS[name]
    key, nonce, ad, ct = x(v["key"]), x(v["nonce"]), x(v["ad"]), x(v["ct"])
    for tag in (x(v["tag128"]), x(v["tag256"])):
        if v["fail"]:
            assert opn(key, nonce, ad, ct, tag) is None
            continue
        msg = x(v["msg"])
        assert seal(key, nonce, ad, msg, len(tag)) == (ct, tag)
        assert opn(key, nonce, ad, ct, tag) == msg
        assert opn(key, nonce, ad, ct, _flip(tag, len(tag) - 1)) is None
        assert opn(key, _flip(nonce, 0), ad, ct, tag) is None
        if ct:
            assert opn(key, nonce, ad, _flip(ct, len(ct) - 1), tag) is None
        if ad:
            assert opn(key, nonce, _flip(ad, 0), ct, tag) is None
        assert opn(key, nonce, ad + b"\0", ct, tag) is None


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_round_trip_lengths(name):
    # every tail length around the rate (16 or 32 bytes) and the ad's padding
    cls, seal, opn = VARIANTS[name]
    key, nonce = bytes(range(cls.KEY)), bytes(range(100, 100 + cls.NONCE))
    for n in range(0, 3 * cls.RATE + 2):
        msg = bytes((5 * i + 1) & 0xFF for i in range(n))
        ad = msg[: n % 37]
        ct, tag = seal(key, nonce, ad, msg)
        assert len(ct) == n and opn(key, nonce, ad, ct, tag) == msg


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_arguments(name):
    cls, seal, opn = VARIANTS[name]
    key, nonce = bytes(cls.KEY), bytes(cls.NONCE)
    with pytest.raises(ValueError, match="key and nonce"):
        seal(key[:-1], nonce, b"", b"")
    with pytest.raises(ValueError, match="key and nonce"):
        seal(key, nonce + b"\0", b"", b"")
    for bad in (8, 15, 24, 33):
        with pytest.raises(ValueError, match="tag"):
            seal(key, nonce, b"", b"", bad)
        with pytest.raises(ValueError, match="tag"):
            opn(key, nonce, b"", b"", bytes(bad))
