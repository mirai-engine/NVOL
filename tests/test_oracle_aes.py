"""The AES, CTR and GCM oracle (nvol/oracle_crypto.py) against NIST's vectors.

tests/data/crypto/aes-*.json are extracted by tests/data/crypto/extract_aes_vectors.py from
FIPS 197-upd1 appendix A, SP 800-38A appendix F.1/F.5 and CAVP's KAT_AES and GCM files; every
vector there must pass, and GCM must refuse the CAVP FAIL vectors and any tampered input."""
import json
import os

import pytest

from nvol import oracle_crypto as oc

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto")


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


FIPS = _load("aes-fips197.json")
SP = _load("aes-sp800-38a.json")
KAT = _load("aes-cavp-kat.json")
GCM = _load("aes-cavp-gcm.json")
x = bytes.fromhex


def _ids(vs):
    return [v["source"] for v in vs]


def test_vector_counts():
    assert len(FIPS["key_expansion"]) == 3
    assert (len(SP["ecb"]), len(SP["ctr"])) == (6, 6)
    assert [len(f["key_pt_ct"]) for f in KAT["ecb"]] == [7, 6, 5, 21, 24, 16, 128, 192, 256, 128, 128, 128]
    assert (len(GCM["seal"]), len(GCM["fail"])) == (1575, 1575)


def test_sbox():
    # FIPS 197 table 4 corners and figure 7's example {53} -> {ed}; a permutation with no fixed point
    assert (oc.SBOX[0x00], oc.SBOX[0x53], oc.SBOX[0xFF]) == (0x63, 0xED, 0x16)
    assert sorted(oc.SBOX) == list(range(256))
    assert all(oc.SBOX[b] != b and oc.INV_SBOX[oc.SBOX[b]] == b for b in range(256))


def test_gmul_section_4():
    # section 4.2's example: {57} * {83} = {c1}; 4.2.1's {57} * {13} = {fe}
    assert oc.gmul(0x57, 0x83) == 0xC1
    assert oc.gmul(0x57, 0x13) == 0xFE


@pytest.mark.parametrize("v", FIPS["key_expansion"], ids=_ids(FIPS["key_expansion"]))
def test_key_expansion(v):
    assert ["%08x" % w for w in oc.key_expansion(x(v["key"]))] == v["w"]


@pytest.mark.parametrize("v", SP["ecb"], ids=_ids(SP["ecb"]))
def test_sp800_38a_ecb(v):
    key, pt, ct = x(v["key"]), x(v["plaintext"]), x(v["ciphertext"])
    for i in range(0, len(pt), 16):
        assert oc.aes_encrypt_block(key, pt[i:i + 16]) == ct[i:i + 16]
        assert oc.aes_decrypt_block(key, ct[i:i + 16]) == pt[i:i + 16]


@pytest.mark.parametrize("v", SP["ctr"], ids=_ids(SP["ctr"]))
def test_sp800_38a_ctr(v):
    key, ctr, pt, ct = x(v["key"]), x(v["counter"]), x(v["plaintext"]), x(v["ciphertext"])
    assert oc.aes_ctr(key, ctr, pt) == ct
    assert oc.aes_ctr(key, ctr, ct) == pt
    assert oc.aes_ctr(key, ctr, pt[:37]) == ct[:37]          # a partial last block


@pytest.mark.parametrize("f", KAT["ecb"], ids=_ids(KAT["ecb"]))
def test_cavp_kat(f):
    for key, pt, ct in f["key_pt_ct"]:
        w = oc.key_expansion(x(key))
        assert oc.cipher(x(pt), w) == x(ct)
        assert oc.inv_cipher(x(ct), w) == x(pt)


def _flip(b, i):
    return b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]


def _by_file(vs):
    """The vectors grouped by CAVP file, one test each, so pytest-xdist spreads them."""
    files = {}
    for v in vs:
        files.setdefault(v["source"].split()[1], []).append(v)
    return sorted(files.items())


@pytest.mark.parametrize("name,vs", _by_file(GCM["seal"]), ids=[n for n, _ in _by_file(GCM["seal"])])
def test_cavp_gcm_seal(name, vs):
    for n, v in enumerate(vs):
        key, iv, aad, pt, ct, tag = (x(v[k]) for k in ("key", "iv", "aad", "pt", "ct", "tag"))
        assert oc.aes_gcm_seal(key, iv, aad, pt, len(tag)) == (ct, tag), v["source"]
        assert oc.aes_gcm_open(key, iv, aad, ct, tag) == pt, v["source"]
        if n % 25 == 0:      # tampering, on every 25th vector (the rest is the same code path)
            assert oc.aes_gcm_open(key, iv, aad, ct, _flip(tag, len(tag) - 1)) is None
            assert oc.aes_gcm_open(key, _flip(iv, 0), aad, ct, tag) is None
            if ct:
                assert oc.aes_gcm_open(key, iv, aad, _flip(ct, 0), tag) is None
            if aad:
                assert oc.aes_gcm_open(key, iv, _flip(aad, len(aad) - 1), ct, tag) is None
            assert oc.aes_gcm_open(key, iv, aad + b"\0", ct, tag) is None


@pytest.mark.parametrize("name,vs", _by_file(GCM["fail"]), ids=[n for n, _ in _by_file(GCM["fail"])])
def test_cavp_gcm_fail(name, vs):
    for v in vs:
        key, iv, aad, ct, tag = (x(v[k]) for k in ("key", "iv", "aad", "ct", "tag"))
        assert oc.aes_gcm_open(key, iv, aad, ct, tag) is None, v["source"]


def test_gcm_mcgrew_viega_cases_1_2():
    # the GCM submission's test cases 1-2 (zero key, zero IV), independent of CAVP
    assert oc.aes_gcm_seal(bytes(16), bytes(12), b"", b"") == (b"", x("58e2fccefa7e3061367f1d57a4e7455a"))
    assert oc.aes_gcm_seal(bytes(16), bytes(12), b"", bytes(16)) == (
        x("0388dace60b6a392f328c2b971b2fe78"), x("ab6e47d42cec13bdf53a67b21257bddf"))


def test_incrementing_function():
    # inc32 carries only within the low 32 bits; inc128 through the whole block
    assert oc.inc_m(x("00" * 11 + "07" + "ffffffff"), 32) == x("00" * 11 + "07" + "00000000")
    assert oc.inc_m(b"\xff" * 16, 128) == bytes(16)
    assert oc.inc_m(x("00" * 15 + "ff"), 128) == x("00" * 14 + "0100")


def test_ctr_limits_and_gcm_arguments():
    key = bytes(16)
    with pytest.raises(ValueError):
        oc.aes_ctr(key, bytes(16), bytes(16 * 257), m=8)      # 257 blocks repeat with m = 8
    assert len(oc.aes_ctr(key, bytes(16), bytes(16 * 256), m=8)) == 16 * 256
    with pytest.raises(ValueError):
        oc.aes_gcm_seal(key, b"", b"", b"")                   # empty IV
    for bad in (0, 5, 9, 11, 17):
        with pytest.raises(ValueError):
            oc.aes_gcm_seal(key, bytes(12), b"", b"", bad)
    with pytest.raises(ValueError):
        oc.key_expansion(bytes(20))
