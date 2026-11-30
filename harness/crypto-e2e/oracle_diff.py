"""The cryptography oracle (nvol/oracle_crypto.py) against independent implementations, on
random inputs: libsodium (the ChaCha20 family, Poly1305, the AEADs it has; Salsa20/20, /12,
/8, HSalsa20, XSalsa20, secretbox, BLAKE2b, the deterministic stream), intel-ipsec-mb (AES-GCM
with any IV length and tag length, for AES-128/192/256), BLAKE3's C library, BLAKE2's own SSE
code (BLAKE2b and BLAKE2s at any digest and key length, with salt and personalization), and in
Rust RustCrypto's chacha20 (ChaCha8 and ChaCha12 in RFC 8439's layout) and rand_chacha (the
original layout at 8, 12 and 20 rounds, as its RNGs).
The oracle and the references share no code; a disagreement is a bug in one of them.

Run by oracle-diff.sh, which builds the `refs` and `refs-rust` filters; usage:
    python3 oracle_diff.py REFS REFS_RUST [--cases N] [--seed S]
Every case is checked both ways for the AEADs: the reference's seal must equal the oracle's,
and both must refuse the same ciphertext with one bit of its tag, ciphertext or AD flipped.
AES-CTR and AES-XTS have no reference here (docs/CRYPTO_SIMD_INVENTORY.md); their oracles are
checked by the NIST and Wycheproof vectors only."""
import argparse
import os
import random
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from nvol import oracle_crypto as oc  # noqa: E402

# lengths around every block size of the algorithms (16, 32, 64, 1024-byte chunks), plus a few
# larger ones
EDGES = [0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 255, 256, 1023, 1024, 1025,
         2047, 2048, 2049, 3072, 4097]


def h(b):
    return b.hex() if b else "-"


def flip(b, rng):
    if not b:
        return None
    b = bytearray(b)
    b[rng.randrange(len(b))] ^= 1 << rng.randrange(8)
    return bytes(b)


def gen(rng, cases):
    """(line for refs, expected output, label)"""
    def r(n):
        return rng.randbytes(n)

    def length(cap=4097):
        return rng.choice([e for e in EDGES if e <= cap]) if rng.random() < 0.5 else rng.randrange(cap + 1)

    out = []
    for _ in range(cases):
        k, m = r(32), r(length())
        ctr = rng.choice([0, 1, rng.randrange(1 << 31)])
        n = r(12)
        out.append((f"chacha20_ietf {h(k)} {h(n)} {ctr.to_bytes(4, 'little').hex()} {h(m)}",
                    h(oc.chacha20(k, ctr, n, m)), "chacha20_ietf"))
        # the original layout's 64-bit counter crosses 2^32 (libsodium carries into word 13)
        ctr = rng.choice([0, (1 << 32) - 1 - rng.randrange(4), rng.randrange(1 << 62)])
        n = r(8)
        out.append((f"chacha20 {h(k)} {h(n)} {ctr.to_bytes(8, 'little').hex()} {h(m)}",
                    h(oc.chacha20_original(k, ctr, n, m)), "chacha20"))
        n = r(24)
        out.append((f"xchacha20 {h(k)} {h(n)} {ctr.to_bytes(8, 'little').hex()} {h(m)}",
                    h(oc.xchacha20_original(k, ctr, n, m)), "xchacha20"))
        n = r(16)
        out.append((f"hchacha20 {h(k)} {h(n)}", h(oc.hchacha20(k, n)), "hchacha20"))
        # Poly1305 keys with r's clamped bits set and s near 2^128 reach the final carries
        pk = r(32) if rng.random() < 0.7 else bytes([0xFF] * 32)
        out.append((f"poly1305 {h(pk)} {h(m)}", h(oc.poly1305(pk, m)), "poly1305"))

        ad, m = r(length(300)), r(length(2049))
        aeads = [
            ("chachapoly", 32, 12, 16, oc.aead_chacha20_poly1305_seal, oc.aead_chacha20_poly1305_open),
            ("xchachapoly", 32, 24, 16, oc.aead_xchacha20_poly1305_seal, oc.aead_xchacha20_poly1305_open),
            ("aes256gcm", 32, 12, 16, lambda k, n, a, p: oc.aes_gcm_seal(k, n, a, p), oc.aes_gcm_open),
            ("aegis128l", 16, 16, 32, lambda k, n, a, p: oc.aegis128l_seal(k, n, a, p, 32), oc.aegis128l_open),
            ("aegis256", 32, 32, 32, lambda k, n, a, p: oc.aegis256_seal(k, n, a, p, 32), oc.aegis256_open),
        ]
        for bits in (128, 192, 256):
            tl = rng.choice([4, 8, 12, 13, 14, 15, 16])
            iv = rng.choice([12, 12, 1, 8, 16, 17, 64])
            aeads.append((f"gcm{bits}", bits // 8, iv, tl,
                          lambda k, n, a, p, tl=tl: oc.aes_gcm_seal(k, n, a, p, tl), oc.aes_gcm_open))
        for name, kl, nl, tl, seal, opn in aeads:
            k, n = r(kl), r(nl)
            c, t = seal(k, n, ad, m)
            extra = f" {tl:02x}" if name.startswith("gcm") else ""
            out.append((f"seal_{name} {h(k)} {h(n)} {h(ad)} {h(m)}{extra}", h(c + t), "seal_" + name))
            out.append((f"open_{name} {h(k)} {h(n)} {h(ad)} {h(c)} {h(t)}", h(m), "open_" + name))
            # one bit flipped in the tag, the ciphertext or the AD: the oracle and the reference
            # must both refuse
            which = rng.choice([w for w, v in (("t", t), ("c", c), ("a", ad)) if v])
            t2, c2, a2 = (flip(t, rng) if which == "t" else t, flip(c, rng) if which == "c" else c,
                          flip(ad, rng) if which == "a" else ad)
            assert opn(k, n, a2, c2, t2) is None, (name, "oracle accepted a flipped " + which)
            out.append((f"open_{name} {h(k)} {h(n)} {h(a2)} {h(c2)} {h(t2)}", "FAIL", "refuse_" + name))

        m, ol = r(length()), rng.choice([32, 1, 31, 64, 65, 200])
        out.append((f"blake3 {h(m)} {ol:02x}", h(oc.blake3(m, ol)), "blake3"))
        k = r(32)
        out.append((f"blake3_keyed {h(k)} {h(m)} {ol:02x}", h(oc.blake3_keyed(k, m, ol)), "blake3_keyed"))
        ctx = r(rng.randrange(1, 60))
        out.append((f"blake3_derive {h(ctx)} {h(m)} {ol:02x}", h(oc.blake3_derive_key(ctx, m, ol)),
                    "blake3_derive"))
    return out


def gen_family(rng, cases):
    """The ChaCha family (PENDING C1b): (filter, line, expected output, label)."""
    def r(n):
        return rng.randbytes(n)

    def length(cap=4097):
        return rng.choice([e for e in EDGES if e <= cap]) if rng.random() < 0.5 else rng.randrange(cap + 1)

    out = []
    for _ in range(cases):
        k, m = r(32), r(length())
        n8, n24 = r(8), r(24)
        ctr = rng.choice([0, 1, (1 << 32) - 1 - rng.randrange(3), rng.randrange(1 << 62)])
        c8 = ctr.to_bytes(8, "little").hex()
        out.append(("c", f"salsa20 {h(k)} {h(n8)} {c8} {h(m)}", h(oc.salsa20(k, ctr, n8, m)), "salsa20"))
        for rounds, name in ((12, "salsa2012"), (8, "salsa208")):
            out.append(("c", f"{name} {h(k)} {h(n8)} {h(m)}", h(oc.salsa20(k, 0, n8, m, rounds)), name))
        out.append(("c", f"xsalsa20 {h(k)} {h(n24)} {c8} {h(m)}", h(oc.xsalsa20(k, n24, m, ctr)),
                    "xsalsa20"))
        n16 = r(16)
        out.append(("c", f"hsalsa20 {h(k)} {h(n16)}", h(oc.hsalsa20(k, n16)), "hsalsa20"))
        c, t = oc.secretbox_seal(k, n24, m)
        out.append(("c", f"seal_secretbox {h(k)} {h(n24)} {h(m)}", h(c + t), "seal_secretbox"))
        out.append(("c", f"open_secretbox {h(k)} {h(n24)} {h(c)} {h(t)}", h(m), "open_secretbox"))
        which = rng.choice([w for w, v in (("t", t), ("c", c)) if v])
        t2, c2 = (flip(t, rng) if which == "t" else t, flip(c, rng) if which == "c" else c)
        assert oc.secretbox_open(k, n24, c2, t2) is None, "oracle accepted a flipped " + which
        out.append(("c", f"open_secretbox {h(k)} {h(n24)} {h(c2)} {h(t2)}", "FAIL", "refuse_secretbox"))
        size = length()
        out.append(("c", f"drg {h(k)} {size.to_bytes(4, 'little').hex()}",
                    h(oc.random_deterministic(k, size)), "drg"))

        # BLAKE2: libsodium (digest 16-64, key none or 16-64), BLAKE2's SSE code (any lengths)
        for name, w in (("blake2b", 64), ("blake2s", 32)):
            data = r(rng.choice([0, 1, 2 * w - 1, 2 * w, 2 * w + 1, 4 * w, 4 * w + 1]) if rng.random() < 0.5
                     else rng.randrange(3000))
            nn, key = rng.randint(1, w), r(rng.choice([0, 0, 1, w // 2, w, rng.randint(1, w)]))
            salt = r(w // 4) if rng.random() < 0.5 else b""
            person = r(w // 4) if rng.random() < 0.5 else b""
            f = oc.blake2b if name == "blake2b" else oc.blake2s
            args = f"{h(data)} {nn:02x} {h(key)} {h(salt)} {h(person)}"
            out.append(("c", f"{name} {args}", h(f(data, nn, key, salt, person)), name))
            if name == "blake2b":
                nn, key = rng.randint(16, 64), r(rng.choice([0, 16, 32, 64, rng.randint(16, 64)]))
                args = f"{h(data)} {nn:02x} {h(key)} {h(salt)} {h(person)}"
                out.append(("c", f"blake2b_sodium {args}", h(oc.blake2b(data, nn, key, salt, person)),
                            "blake2b_sodium"))

        # ChaCha8, ChaCha12 (and 20) in Rust: RFC 8439's layout, and rand_chacha's original
        for rounds in (8, 12, 20):
            n12 = r(12)
            c32 = rng.choice([0, 1, rng.randrange(1 << 31)])
            out.append(("rust", f"chacha_ietf {rounds:02x} {h(k)} {h(n12)} {c32.to_bytes(4, 'little').hex()} {h(m)}",
                        h(oc.chacha_ietf(k, c32, n12, m, rounds)), f"chacha{rounds}_ietf"))
            stream = r(8)
            c64 = rng.choice([0, 1, (1 << 32) - 1 - rng.randrange(3), rng.randrange(1 << 58)])
            ln = length()
            out.append(("rust", f"chacha_rng {rounds:02x} {h(k)} {h(stream)} {c64.to_bytes(8, 'little').hex()} "
                        f"{ln.to_bytes(4, 'little').hex()}",
                        h(oc.chacha(k, c64, stream, bytes(ln), rounds)), f"chacha{rounds}_rng"))
    return out


def run(exe, cases):
    if not cases:
        return []
    r = subprocess.run([exe], input="".join(c + "\n" for c in cases), capture_output=True,
                       text=True, check=True)
    got = r.stdout.split("\n")[:-1]
    assert len(got) == len(cases), (exe, len(got), len(cases))
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("refs")
    ap.add_argument("refs_rust")
    ap.add_argument("--cases", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    cases = [("c",) + c for c in gen(rng, a.cases)] + gen_family(rng, a.cases)
    exe = {"c": a.refs, "rust": a.refs_rust}
    outs = {f: iter(run(exe[f], [c[1] for c in cases if c[0] == f])) for f in exe}
    got = [next(outs[c[0]]) for c in cases]
    cases = [c[1:] for c in cases]
    counts, bad = {}, 0
    for (line, want, label), g in zip(cases, got):
        counts[label] = counts.get(label, 0) + 1
        if g != want:
            bad += 1
            print(f"MISMATCH {label}: {line[:160]}\n  oracle: {want[:96]}\n  ref:    {g[:96]}")
    for label in sorted(counts):
        print(f"  {label:20} {counts[label]}")
    print(f"oracle vs references: {len(cases) - bad}/{len(cases)} equal (seed {a.seed})")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
