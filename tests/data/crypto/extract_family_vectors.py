"""Extract the test vectors of the ChaCha family (PENDING C1b) into JSON.

    python -I tests/data/crypto/extract_family_vectors.py DRAFT.txt SPEC.pdf NACL.pdf \\
        RFC7693.txt BLAKE2-KAT.json OUTDIR

The sources, each checked by its SHA-256 before anything is read:
- draft-strombergson-chacha-test-vectors-01.txt
  (https://www.ietf.org/archive/id/draft-strombergson-chacha-test-vectors-01.txt): ChaCha8,
  ChaCha12 and ChaCha20 with 128- and 256-bit keys, two key-stream blocks each;
- the Salsa20 specification (https://cr.yp.to/snuffle/spec.pdf): the quarterround, rowround,
  columnround, doubleround, littleendian, hash and expansion examples of its sections 3-9;
- "Cryptography in NaCl" (https://cr.yp.to/highspeed/naclcrypto-20090310.pdf): the HSalsa20,
  Salsa20 core, Salsa20/XSalsa20 stream, secretbox and Poly1305 examples of its sections 7-10;
- RFC 7693 (https://www.rfc-editor.org/rfc/rfc7693.txt): BLAKE2b-512("abc"),
  BLAKE2s-256("abc") and the self-test's parameters and grand hashes of Appendix E;
- BLAKE2's testvectors/blake2-kat.json (github.com/BLAKE2/BLAKE2 at ed1974e): the blake2b
  and blake2s entries, whose inputs and keys are checked to be the bytes 0, 1, 2, ... and
  stored as lengths.
The PDFs are read through `pdftotext -layout -enc UTF-8` (poppler; its version goes into the JSON).
Output: chacha-family.json and blake2-kat.json in OUTDIR.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

SHA256 = {
    "draft": "e0a49fddc11091989b018b0d4c7ffb73c44f849255659b938b464c65d1ab4d55",
    "spec": "2d1680c468f3b8c8dd05141553170a37f7b35507ba854a879515793395702810",
    "nacl": "c550cf8a1f0edf48989be04cf609cf4b24a6c0724a69ea34ed9dc15e22a1a392",
    "rfc7693": "c943754888364fe29bbd0bb3c71c6658ef392371497eaa4a9d9dde015b0721e5",
    "kat": None,     # filled from the file; its commit is the record
}
BLAKE2_COMMIT = "ed1974ea83433eba7b2d95c5dcd9ac33cb847913"
NUM = re.compile(r"0x[0-9a-fA-F]+|\d+")


def read_checked(path, name):
    with open(path, "rb") as f:
        raw = f.read()
    got = hashlib.sha256(raw).hexdigest()
    if SHA256[name] is not None and got != SHA256[name]:
        sys.exit("%s: SHA-256 %s, expected %s" % (path, got, SHA256[name]))
    return raw, got


def pdf_text(path):
    out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"], check=True, capture_output=True)
    return out.stdout.decode("utf-8")


def poppler_version():
    out = subprocess.run(["pdftotext", "-v"], capture_output=True)
    return (out.stderr or out.stdout).decode("utf-8").splitlines()[0].strip()


def nums(s):
    return [int(t, 16) if t.startswith("0x") else int(t) for t in NUM.findall(s)]


# ---- the draft: ChaCha8/12/20 ----

BYTE = re.compile(r"^0x[0-9a-fA-F]{2}$")


def draft_vectors(text):
    lines = text.split("\n")
    start = next(i for i, l in enumerate(lines) if l.startswith("3.  Test vectors for ChaCha"))
    end = next(i for i, l in enumerate(lines) if i > start and re.match(r"^\d+\.\s", l))
    out, tc, cur, field = [], None, None, None
    for l in lines[start:end]:
        m = re.match(r"^\s*(TC\d+): (.*)$", l)
        if m:
            tc = "%s: %s" % (m.group(1), m.group(2).strip())
            continue
        s = l.strip()
        if s.startswith("Key:"):
            cur = {"source": None, "key": [], "iv": [], "rounds": None, "block0": [], "block1": []}
            out.append(cur)
            field, s = "key", s[4:]
        elif s.startswith("IV:"):
            field, s = "iv", s[3:]
        elif s.startswith("Rounds:"):
            cur["rounds"] = int(s[7:])
            field = None
            continue
        elif s.startswith("Internal state"):
            field = None
            continue
        elif s == "Keystream block :":
            field = "block0"
            continue
        elif s == "Keystream block 1:":
            field = "block1"
            continue
        if field is None or cur is None:
            continue
        toks = s.split()
        if toks and all(BYTE.match(t) for t in toks):
            cur[field] += [int(t, 16) for t in toks]
            cur["source"] = cur["source"] or tc
    vs = []
    for v in out:
        assert len(v["key"]) in (16, 32) and len(v["iv"]) == 8, v
        assert v["rounds"] in (8, 12, 20) and len(v["block0"]) == 64 and len(v["block1"]) == 64, v
        vs.append({"source": "draft-strombergson-chacha-test-vectors-01 %s, %d-bit key, %d rounds"
                   % (v["source"], 8 * len(v["key"]), v["rounds"]),
                   "key": bytes(v["key"]).hex(), "iv": bytes(v["iv"]).hex(), "rounds": v["rounds"],
                   "keystream": bytes(v["block0"] + v["block1"]).hex()})
    return vs


# ---- the Salsa20 specification ----

CALL = re.compile(r"([A-Za-z0-9]+)\s*\(([^()]*)\)\s*=\s*\(([^()]*)\)")
LE = re.compile(r"littleendian\(([0-9, ]+)\) = (0x[0-9a-f]{8})")


def spec_vectors(text):
    """Every `f(args) = (result)` of the Examples, by section (3-9)."""
    flat = " ".join(text.split())
    sections = [(int(m.group(1)), m.start())
                for m in re.finditer(r"\s(\d{1,2})\s+The [A-Za-z0-9 ]+function\s", flat)]
    sections.append((99, len(flat)))
    res = {}
    for (sec, a), (_, b) in zip(sections, sections[1:]):
        for m in CALL.finditer(flat[a:b]):
            args, r = nums(m.group(2)), nums(m.group(3))
            if args and len(args) == len(r):      # not the definitions, f(y) = (z0, ...)
                res.setdefault(sec, []).append((m.group(1), args, r))
        if sec == 7:
            for m in LE.finditer(flat[a:b]):
                res.setdefault(sec, []).append(("littleendian", nums(m.group(1)),
                                                [int(m.group(2), 16)]))
    out = {"quarterround": [], "rowround": [], "columnround": [], "doubleround": [],
           "littleendian": [], "hash": [], "hash_iterated": [], "expansion": []}
    names = {3: "quarterround", 4: "rowround", 5: "columnround", 6: "doubleround",
             7: "littleendian"}
    for sec, calls in sorted(res.items()):
        for i, (f, args, r) in enumerate(calls):
            src = "Salsa20 specification section %d example %d" % (sec, i + 1)
            if sec in names:
                out[names[sec]].append({"source": src, "in": args, "out": r})
            elif sec == 8 and f == "Salsa20":
                assert len(args) == 64 and len(r) == 64
                out["hash"].append({"source": src, "in": bytes(args).hex(), "out": bytes(r).hex()})
            elif sec == 8:
                # Salsa20^1000000: the superscript flattened into the name
                assert f == "Salsa201000000" and len(args) == 64 and len(r) == 64, f
                out["hash_iterated"].append({"source": src, "iterations": 1000000,
                                             "in": bytes(args).hex(), "out": bytes(r).hex()})
            elif sec == 9:
                assert f == "Salsa20" and len(args) == 64 and len(r) == 64
                out["expansion"].append({"source": src, "input": bytes(args).hex(),
                                         "out": bytes(r).hex()})
    for k, n in (("quarterround", 7), ("rowround", 2), ("columnround", 2), ("doubleround", 2),
                 ("littleendian", 3), ("hash", 3), ("hash_iterated", 1), ("expansion", 2)):
        assert len(out[k]) == n, (k, len(out[k]))
    return out


# ---- NaCl ----

ARRAY = re.compile(r"unsigned char (\w+)\[(\d+)\]\s*=\s*\{")
OUTPUT = ("The program prints the following output:", "Here is the output of the program:",
          "The output of the program is", "The program prints")


def nacl_items(text):
    """The C arrays (name, bytes) and the printed outputs, in the order of the text."""
    lines = text.split("\n")
    items, i = [], 0
    while i < len(lines):
        m = ARRAY.search(lines[i])
        if m:
            name, n, body = m.group(1), int(m.group(2)), lines[i][m.end():]
            while "}" not in body:
                i += 1
                body += " " + lines[i]
            vals = nums(body[:body.index("}")])
            if vals == [0]:          # { 0 }: zero-initialized
                vals = [0] * n
            assert len(vals) == n, (name, n, len(vals))
            items.append(("array", name, bytes(vals), i))
        elif any(lines[i].strip().startswith(o) for o in OUTPUT):
            vals, j = [], i + 1
            while j < len(lines) and (not lines[j].strip() and not vals or
                                      re.fullmatch(r"[\s,0-9a-fx]+", lines[j]) and lines[j].strip()):
                vals += nums(lines[j])
                j += 1
            if vals:
                items.append(("output", None, bytes(vals), i))
        i += 1
    return items


def nacl_vectors(text):
    items = nacl_items(text)
    arrays = {}
    for kind, name, val, line in items:
        if kind == "array":
            arrays.setdefault(name, []).append((line, val))

    def one(name, near):
        """The array `name` declared closest after line `near`."""
        return min((l, v) for l, v in arrays[name] if l > near)[1]

    def output_after(line):
        return min((l, v) for kind, _, v, l in items if kind == "output" and l > line)[1]

    def at(pattern):
        return next(i for i, l in enumerate(text.split("\n")) if pattern in l)

    # every declaration of the same name in the long-stream and box sections agrees
    for name in ("shared", "firstkey", "nonceprefix", "secondkey", "noncesuffix", "nonce"):
        vals = {v for _, v in arrays[name]}
        assert len(vals) == 1, name
    sigma = bytes(b"expand 32-byte k")
    hs1 = at("crypto_core_hsalsa20(firstkey,zero,shared,c);")
    hs2 = at("crypto_core_hsalsa20(secondkey,nonceprefix,firstkey,c);")
    core = at("crypto_core_salsa20(out,in,k,c);")
    hs3 = at("crypto_core_hsalsa20(out,in,k,c);")
    box = at("crypto_secretbox_xsalsa20poly1305_open(")
    ota = at("crypto_onetimeauth_poly1305(a,c,131,rs);")
    assert one("c", hs1 - 20) == sigma and one("c", hs3 - 30) == sigma
    firstkey = output_after(hs1)
    assert firstkey == arrays["firstkey"][0][1]
    secondkey = output_after(hs2)
    assert secondkey == arrays["secondkey"][0][1]
    k3, in3 = one("k", hs3 - 30), one("in", hs3 - 30)
    sha = re.search(r"([0-9a-f]{64}) is\s+the SHA-256 checksum", " ".join(text.split()))
    m, c = one("m", box - 120), one("c", box - 60)
    assert m[:32] == bytes(32) and c[:16] == bytes(16) and len(m) == len(c) == 163
    rs, c131 = one("rs", ota - 30), one("c", ota - 30)
    assert c131 == c[32:]
    return {
        "hsalsa20": [
            {"source": "NaCl section 7, first-level key", "key": arrays["shared"][0][1].hex(),
             "in": bytes(16).hex(), "out": firstkey.hex()},
            {"source": "NaCl section 7, second-level key", "key": firstkey.hex(),
             "in": arrays["nonceprefix"][0][1].hex(), "out": secondkey.hex()},
            {"source": "NaCl section 8, core_salsa20 vs. core_hsalsa20", "key": k3.hex(),
             "in": in3.hex(), "out": output_after(hs3).hex()},
        ],
        "salsa20_core": [
            {"source": "NaCl section 8, Salsa20 specification vs. core_salsa20",
             "key": one("k", core - 30).hex(), "in": one("in", core - 30).hex(),
             "out": output_after(core).hex()},
        ],
        "salsa20_stream": [
            {"source": "NaCl section 8, the long stream", "key": secondkey.hex(),
             "nonce": arrays["noncesuffix"][0][1].hex(), "length": 4194304,
             "sha256": sha.group(1)},
        ],
        "xsalsa20_stream": [
            {"source": "NaCl section 8, core_salsa20 vs. stream_xsalsa20", "key": firstkey.hex(),
             "nonce": arrays["nonce"][0][1].hex(), "length": 4194304, "sha256": sha.group(1)},
        ],
        "secretbox": [
            {"source": "NaCl section 10, the boxed packet", "key": firstkey.hex(),
             "nonce": arrays["nonce"][0][1].hex(), "msg": m[32:].hex(), "tag": c[16:32].hex(),
             "ciphertext": c[32:].hex()},
        ],
        "poly1305": [
            {"source": "NaCl section 9, onetimeauth", "key": rs.hex(), "msg": c131.hex(),
             "tag": output_after(ota).hex()},
        ],
    }


# ---- RFC 7693 ----

def rfc7693_vectors(text):
    flat = " ".join(l for l in text.split("\n") if not re.match(r"^(RFC 7693|Saarinen)", l))
    flat = " ".join(flat.split())
    out = {}
    for name, n in (("BLAKE2b-512", 64), ("BLAKE2s-256", 32)):
        m = re.search(re.escape(name) + r'\("abc"\) = ((?:[0-9A-F]{2} ){%d}[0-9A-F]{2})' % (n - 1),
                      flat)
        out[name] = bytes.fromhex(m.group(1).replace(" ", "")).hex()
    st = {}
    for w in ("b", "s"):
        res = re.search(r"blake2%s_res\[32\] = \{([^}]*)\}" % w, flat)
        md = re.search(r"b2%s_md_len\[4\] = \{([^}]*)\}" % w, flat)
        inl = re.search(r"b2%s_in_len\[6\] = \{([^}]*)\}" % w, flat)
        st["blake2" + w] = {"grand_hash": bytes(nums(res.group(1))).hex(),
                            "md_len": nums(md.group(1)), "in_len": nums(inl.group(1))}
    seed = re.search(r"a = (0x[0-9A-F]+) \* seed;", flat)
    return {
        "abc": [
            {"source": "RFC 7693 Appendix A", "hash": "blake2b", "out_len": 64,
             "in": b"abc".hex(), "out": out["BLAKE2b-512"]},
            {"source": "RFC 7693 Appendix B", "hash": "blake2s", "out_len": 32,
             "in": b"abc".hex(), "out": out["BLAKE2s-256"]},
        ],
        "selftest": {"source": "RFC 7693 Appendix E", "seq_multiplier": int(seed.group(1), 16),
                     **st},
    }


def kat_vectors(raw):
    out = {"blake2b": [], "blake2s": []}
    for e in json.loads(raw):
        if e["hash"] not in out:
            continue
        data, key = bytes.fromhex(e["in"]), bytes.fromhex(e["key"])
        assert data == bytes(i & 0xFF for i in range(len(data)))
        assert key == bytes(range(len(key))) and len(key) in (0, 32, 64)
        out[e["hash"]].append({"in_len": len(data), "key_len": len(key), "out": e["out"]})
    assert {k: len(v) for k, v in out.items()} == {"blake2b": 512, "blake2s": 512}
    return out


def main(argv):
    if len(argv) != 7:
        sys.exit(__doc__)
    draft, spec, nacl, rfc, kat, outdir = argv[1:]
    draft_raw, _ = read_checked(draft, "draft")
    read_checked(spec, "spec")
    read_checked(nacl, "nacl")
    rfc_raw, _ = read_checked(rfc, "rfc7693")
    kat_raw, kat_sha = read_checked(kat, "kat")
    family = {
        "documents": {
            "draft-strombergson-chacha-test-vectors-01": SHA256["draft"],
            "Salsa20 specification (spec.pdf)": SHA256["spec"],
            "Cryptography in NaCl (naclcrypto-20090310.pdf)": SHA256["nacl"],
            "RFC 7693": SHA256["rfc7693"],
        },
        "pdftotext": poppler_version(),
        "extracted_by": "tests/data/crypto/extract_family_vectors.py",
        "chacha": draft_vectors(draft_raw.decode("utf-8")),
        "salsa20_spec": spec_vectors(pdf_text(spec)),
        "nacl": nacl_vectors(pdf_text(nacl)),
        "blake2_rfc7693": rfc7693_vectors(rfc_raw.decode("utf-8")),
    }
    katj = {"source": "github.com/BLAKE2/BLAKE2 testvectors/blake2-kat.json at " + BLAKE2_COMMIT,
            "sha256": kat_sha, "extracted_by": "tests/data/crypto/extract_family_vectors.py",
            "input": "bytes 0, 1, 2, ... (mod 256) of in_len; key: bytes 0, 1, ... of key_len",
            **kat_vectors(kat_raw)}
    for name, obj in (("chacha-family.json", family), ("blake2-kat.json", katj)):
        with open(os.path.join(outdir, name), "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, indent=1)
            f.write("\n")
    print("chacha %d, spec %s, nacl %s, kat %s" % (
        len(family["chacha"]), {k: len(v) for k, v in family["salsa20_spec"].items()},
        {k: len(v) for k, v in family["nacl"].items()},
        {k: len(v) for k, v in katj.items() if isinstance(v, list)}))


if __name__ == "__main__":
    main(sys.argv)
