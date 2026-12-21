"""The AES, CTR and GCM oracle (nvol/oracle_crypto.py) against NIST's vectors.

tests/data/crypto/aes-*.json are extracted by tests/data/crypto/extract_aes_vectors.py from
FIPS 197-upd1 appendix A, SP 800-38A appendix F.1/F.5 and CAVP's KAT_AES, GCM and XTSGen
files; every vector there must pass, and GCM must refuse the CAVP FAIL vectors and any tampered
input."""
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
XTS = _load("aes-cavp-xts.json")
x = bytes.fromhex


def _ids(vs):
    return [v["source"] for v in vs]


def test_vector_counts():
    assert len(FIPS["key_expansion"]) == 3
    assert (len(SP["ecb"]), len(SP["ctr"])) == (6, 6)
    assert [len(f["key_pt_ct"]) for f in KAT["ecb"]] == [7, 6, 5, 21, 24, 16, 128, 192, 256, 128, 128, 128]
    assert (len(GCM["seal"]), len(GCM["fail"])) == (1575, 1575)
    assert len(XTS["xts"]) == 1000
    assert XTS["skipped_bit_lengths"] == {"hex XTSGenAES128.rsp": 200, "hex XTSGenAES256.rsp": 400,
                                          "seq XTSGenAES128.rsp": 200, "seq XTSGenAES256.rsp": 400}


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


def _xts_files():
    files = {}
    for v in XTS["xts"]:
        files.setdefault(" ".join(v["source"].split()[2:4]), []).append(v)
    return sorted(files.items())


@pytest.mark.parametrize("name,vs", _xts_files(), ids=[n for n, _ in _xts_files()])
def test_cavp_xts(name, vs):
    for v in vs:
        key, pt, ct = x(v["key"]), x(v["pt"]), x(v["ct"])
        tweak = x(v["tweak"]) if "tweak" in v else oc.xts_tweak(v["data_unit"])
        if v["op"] == "encrypt":
            assert oc.xts_encrypt(key, tweak, pt) == ct, v["source"]
        assert oc.xts_decrypt(key, tweak, ct) == pt, v["source"]


def test_xts_mul_alpha():
    # the 16 bytes are a little-endian integer: bit 0 is byte 0's low bit, the carry out of
    # byte 15's top bit folds back as x^7 + x^2 + x + 1 = 0x87 into byte 0
    assert oc.xts_mul_alpha(x("01" + "00" * 15)) == x("02" + "00" * 15)
    assert oc.xts_mul_alpha(x("80" + "00" * 15)) == x("0001" + "00" * 14)
    assert oc.xts_mul_alpha(x("00" * 15 + "80")) == x("87" + "00" * 15)


def test_xts_ciphertext_stealing_by_definition():
    # CAVP has no partial-block vector for XTS-AES-256; check stealing against its definition
    # for both key sizes: the whole blocks before the last two are plain XEX, the partial tail is
    # the head of the last whole block's XEX, and decryption inverts it
    for klen in (32, 64):
        key = bytes(range(1, klen + 1))
        tweak = oc.xts_tweak(0x1234)
        for n in (17, 31, 33, 47, 63, 79):
            pt = bytes((7 * i + 3) & 0xFF for i in range(n))
            m, r = divmod(n, 16)
            ct = oc.xts_encrypt(key, tweak, pt)
            plain = oc.xts_encrypt(key, tweak, pt[:16 * m])
            assert len(ct) == n
            assert ct[:16 * (m - 1)] == plain[:16 * (m - 1)]
            assert ct[16 * m:] == plain[16 * (m - 1):16 * (m - 1) + r]
            assert oc.xts_decrypt(key, tweak, ct) == pt


def test_xts_arguments(monkeypatch):
    key = bytes(range(32))
    assert oc.XTS_MAX_BLOCKS == 1 << 20
    with monkeypatch.context() as mp:
        # the limit, at a size this test can afford: 2 blocks pass, 2 blocks and a byte do not
        mp.setattr(oc, "XTS_MAX_BLOCKS", 2)
        assert len(oc.xts_encrypt(key, bytes(16), bytes(32))) == 32
        for f in (oc.xts_encrypt, oc.xts_decrypt):
            with pytest.raises(ValueError, match="data unit"):
                f(key, bytes(16), bytes(33))
    # each refused by XTS's own check (match=), not by a later failure inside AES
    for f in (oc.xts_encrypt, oc.xts_decrypt):
        with pytest.raises(ValueError, match="data unit"):
            f(key, bytes(16), bytes(15))                     # shorter than a block
        with pytest.raises(ValueError, match="halves"):
            f(bytes(16) * 2, bytes(16), bytes(16))           # equal key halves
        with pytest.raises(ValueError, match="32 or 64"):
            f(bytes(range(48)), bytes(16), bytes(16))
        with pytest.raises(ValueError, match="tweak"):
            f(key, bytes(12), bytes(16))


class _Sized:
    """Something only as long as it says: the limits are checked before a byte is read."""
    def __init__(self, n):
        self.n = n

    def __len__(self):
        return self.n


@pytest.mark.parametrize("which", ["text", "aad", "iv"])
def test_gcm_length_limits(which):
    """Audit A37: SP 800-38D 5.2.1.1 bounds the text to 2^39 - 256 bits and the AAD and IV
    to 2^64 - 1 bits; the oracle computed past them (a counter that wraps, lengths that do
    not fit their 64-bit fields)."""
    limit = {"text": oc.GCM_MAX_TEXT, "aad": oc.GCM_MAX_AAD, "iv": oc.GCM_MAX_IV}[which]
    assert oc.GCM_MAX_TEXT == (2 ** 39 - 256) // 8 and oc.GCM_MAX_AAD == (2 ** 64 - 1) // 8
    args = {"iv": bytes(12), "aad": b"", "text": b""}
    args[which] = _Sized(limit + 1)
    with pytest.raises(ValueError, match="at most"):
        oc.aes_gcm_seal(bytes(16), args["iv"], args["aad"], args["text"])
    with pytest.raises(ValueError, match="at most"):
        oc.aes_gcm_open(bytes(16), args["iv"], args["aad"], args["text"], bytes(16))
