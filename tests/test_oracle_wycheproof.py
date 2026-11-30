"""The cryptography oracle (nvol/oracle_crypto.py) against C2SP Wycheproof.

tests/data/crypto/wycheproof/ holds Wycheproof's testvectors_v1 files for the algorithms of
phase C, copied as is from https://github.com/C2SP/wycheproof at commit c0cfeee (2026-11-29),
Apache-2.0. A "valid" vector must seal (or encrypt) to its ciphertext and open back; an
"invalid" one must be refused, by returning None or by raising ValueError for parameters the
algorithm does not take (a nonce of the wrong size, a counter that would wrap).

Two conventions of the XTS file: its iv is the tweak with zeros appended (a little-endian data
unit number, as xts_tweak gives), and its 48-byte keys are XTS with AES-192, which neither
IEEE 1619 nor SP 800-38E defines: those are skipped and counted."""
import hashlib
import json
import os

import pytest

from nvol import oracle_crypto as oc

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto", "wycheproof")
SHA256 = {
    "aegis128L_test.json":
        "989af8d7bd21d027ef62f38d94e920d3ddf406344a1b215400e480bde013d37e",
    "aegis256_test.json":
        "b5f9b1c171563e76b9fca3906297ee2b6afe7526754f401227d1ac669ad569c9",
    "aes_gcm_test.json":
        "985e5ecc172e181eaf49e89508b9470dcf478002eb7e8559c707eb42dc97dfe7",
    "aes_xts_test.json":
        "5a50a889fb0554843dfff65432ef23038fcd5b960e12464a0e2861336a14186d",
    "chacha20_counter_test.json":
        "9d6f49de8bbcd75f97c41911f8132a44b8b968fcf50129ee7fada261b6f75f01",
    "chacha20_poly1305_test.json":
        "fe61d25f90e1bde4461d00eafe61049e5f29bd999f36b766df9cda90906ad53d",
    "xchacha20_poly1305_test.json":
        "a79de072571b90eb40c3a63ce0c7f75dcb4b62323c8870228e1f61dcc61d63a9",
}
x = bytes.fromhex


def _load(name):
    with open(os.path.join(DIR, name), encoding="utf-8") as f:
        return json.load(f)


def _tests(name):
    return [t for g in _load(name)["testGroups"] for t in g["tests"]]


def test_files():
    for name, want in SHA256.items():
        with open(os.path.join(DIR, name), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == want, name


def _refused(f, *args):
    try:
        return f(*args) is None
    except ValueError:
        return True


AEAD = {
    "aes_gcm_test.json": (lambda k, n, a, m, tl: oc.aes_gcm_seal(k, n, a, m, tl), oc.aes_gcm_open),
    "chacha20_poly1305_test.json": (lambda k, n, a, m, tl: oc.aead_chacha20_poly1305_seal(k, n, a, m),
                                    oc.aead_chacha20_poly1305_open),
    "xchacha20_poly1305_test.json": (lambda k, n, a, m, tl: oc.aead_xchacha20_poly1305_seal(k, n, a, m),
                                     oc.aead_xchacha20_poly1305_open),
    "aegis128L_test.json": (oc.aegis128l_seal, oc.aegis128l_open),
    "aegis256_test.json": (oc.aegis256_seal, oc.aegis256_open),
}


# the AEGIS files take ~12 s each in pure Python: 4 shards each, so pytest-xdist spreads them
SHARDS = {n: (4 if n.startswith("aegis") else 1) for n in AEAD}
AEAD_CASES = [(n, i) for n in sorted(AEAD) for i in range(SHARDS[n])]


@pytest.mark.parametrize("name,shard", AEAD_CASES, ids=["%s/%d" % c for c in AEAD_CASES])
def test_aead(name, shard):
    seal, opn = AEAD[name]
    seen = {"valid": 0, "invalid": 0}
    for t in _tests(name)[shard::SHARDS[name]]:
        k, n, a, m, c, tag = (x(t[f]) for f in ("key", "iv", "aad", "msg", "ct", "tag"))
        if t["result"] == "valid":
            assert seal(k, n, a, m, len(tag)) == (c, tag), t["tcId"]
            assert opn(k, n, a, c, tag) == m, t["tcId"]
        else:
            assert t["result"] == "invalid", t["tcId"]
            assert _refused(opn, k, n, a, c, tag), (t["tcId"], t["comment"])
        seen[t["result"]] += 1
    assert seen["valid"] and seen["invalid"]


def test_xts():
    done = skipped = 0
    for t in _tests("aes_xts_test.json"):
        k, iv, m, c = (x(t[f]) for f in ("key", "iv", "msg", "ct"))
        assert t["result"] == "valid"
        if len(k) == 48:
            with pytest.raises(ValueError):
                oc.xts_encrypt(k, iv + bytes(16 - len(iv)), m)
            skipped += 1
            continue
        tweak = iv + bytes(16 - len(iv))
        assert oc.xts_encrypt(k, tweak, m) == c, t["tcId"]
        assert oc.xts_decrypt(k, tweak, c) == m, t["tcId"]
        done += 1
    assert (done, skipped) == (82, 41)


def test_chacha20_counter():
    # paragonie's boundary cases: ChaCha20-IETF's 32-bit counter must not wrap; libsodium's
    # XChaCha20 (crypto_stream_xchacha20_xor_ic) carries its 64-bit counter and must not wrap
    seen = 0
    for g in _load("chacha20_counter_test.json")["testGroups"]:
        f = {"ChaCha20-IETF": oc.chacha20, "XChaCha20": oc.xchacha20_original}[g["algorithm"]]
        for t in g["tests"]:
            k, n, m = x(t["key"]), x(t["iv"]), x(t["msg"])
            ctr = int.from_bytes(x(t["initialCounter"]), "little")
            if t["result"] == "valid":
                assert f(k, ctr, n, m) == x(t["ct"]), t["tcId"]
            else:
                with pytest.raises(ValueError):
                    f(k, ctr, n, m)
            seen += 1
    assert seen == 42
