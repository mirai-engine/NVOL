"""Extract the test vectors of RFC 8439 and draft-irtf-cfrg-xchacha-03 into JSON.

    python -I tests/data/crypto/extract_vectors.py RFC8439.txt DRAFT.txt OUTDIR

The texts are the plain-text forms (https://www.rfc-editor.org/rfc/rfc8439.txt,
https://www.ietf.org/archive/id/draft-irtf-cfrg-xchacha-03.txt); their SHA-256 goes into the
JSON, and the extraction checks it, so the files below come from exactly those texts:
rfc8439.json and xchacha-03.json. Every hex dump's offsets are checked against the bytes read
so far, and every field's length against what the document says it is.
"""
import hashlib
import json
import re
import sys

RFC_SHA256 = "25bef70fbf7a07ff45c2fe4cb7c6ce954eac687413d8610603268b4e4415324c"
DRAFT_SHA256 = "fa796b50265eeee383d40e82fed880267c7835e1b3d64c50c4f06162adaa1cfd"

PAGE = re.compile(r"^(Nir & Langley|RFC 8439|Arciszewski|Internet-Draft)\b|\f")
HEXDUMP = re.compile(r"^\s*(\d{3})\s+([0-9a-fA-F]{2}(?: [0-9a-fA-F]{2})*)(?:\s{2,}.*)?$")
SPACED = re.compile(r"^\s*[0-9a-fA-F]{2}(?: [0-9a-fA-F]{2})*\s*$")
RUN = re.compile(r"^\s*((?:[0-9a-fA-F]{2})+)\s*$")
COLON = re.compile(r"^\s*([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2})*):?\s*$")


def body(text):
    """Lines without the page footers and headers."""
    return [l for l in text.split("\n") if not PAGE.search(l)]


def data_line(l):
    """The bytes of one line of data, (offset or None, bytes), or None for any other line."""
    m = HEXDUMP.match(l)
    if m:
        return int(m.group(1)), bytes.fromhex(m.group(2))
    for r in (SPACED, RUN):
        if r.match(l):
            return None, bytes.fromhex(l.strip())
    m = COLON.match(l)
    if m:
        return None, bytes.fromhex(m.group(1).replace(":", ""))
    return None


def field(lines, i):
    """The data after the label at lines[i], up to the first line that is neither data nor blank."""
    out = b""
    j = i + 1
    while j < len(lines):
        l = lines[j]
        if not l.strip():
            j += 1
            continue
        d = data_line(l)
        if d is None:
            break
        off, b = d
        if off is not None and off != len(out):
            raise ValueError("line %d: hex dump offset %d after %d bytes" % (j + 1, off, len(out)))
        out += b
        j += 1
    if not out:
        raise ValueError("line %d: no data after %r" % (i + 1, lines[i].strip()))
    return out


def inline(lines, i, after):
    """Colon-separated hex that starts on lines[i] after `after` and may wrap, even mid-byte."""
    s = lines[i].split(after, 1)[1]
    acc = ""
    while True:
        m = re.match(r"\s*\(?([0-9a-fA-F:]+)", s)
        if not m:
            break
        acc += m.group(1)
        last = acc.split(":")[-1]
        if not (acc.endswith(":") or len(last) == 1):
            break
        i += 1
        s = lines[i]
    return bytes.fromhex(acc.replace(":", ""))


def find(lines, pattern, start=0, end=None):
    r = re.compile(pattern)
    for i in range(start, len(lines) if end is None else end):
        if r.search(lines[i]):
            return i
    raise ValueError("not found: %r" % pattern)


def section(lines, header):
    """(start, end) of the section whose header line (at column 0) starts with `header`."""
    s = find(lines, r"^" + re.escape(header) + r"\s")
    e = s + 1
    while e < len(lines) and not re.match(r"^(\d+\.|[A-Z]\.)(\d+\.)*\s|^Appendix|^\d+\.\s", lines[e]):
        e += 1
    return s, e


def vectors(lines, s, e):
    """(start, end) of each "Test Vector #n" in lines[s:e]."""
    idx = [i for i in range(s, e) if re.match(r"^\s*Test Vector #\d+", lines[i])] + [e]
    return list(zip(idx, idx[1:]))


def label(lines, s, e, pattern):
    return field(lines, find(lines, pattern, s, e))


def need(v, n, what):
    if len(v) != n:
        raise ValueError("%s: %d bytes, expected %d" % (what, len(v), n))
    return v


def rfc8439(lines):
    out = {"chacha20_block": [], "chacha20": [], "poly1305": [], "poly1305_keygen": [], "aead": []}
    h = lambda b: b.hex()

    # 2.4.2, the sunscreen example of the cipher
    s, e = section(lines, "2.4.2.")
    out["chacha20"].append({
        "source": "RFC 8439 2.4.2",
        "key": h(need(inline(lines, find(lines, r"Key = ", s, e), "Key = "), 32, "2.4.2 key")),
        "nonce": h(need(inline(lines, find(lines, r"Nonce = ", s, e), "Nonce = "), 12, "2.4.2 nonce")),
        "counter": int(re.search(r"Initial Counter = (\d+)", lines[find(lines, r"Initial Counter", s, e)]).group(1)),
        "plaintext": h(label(lines, s, e, r"Plaintext Sunscreen:")),
        "ciphertext": h(label(lines, s, e, r"Ciphertext Sunscreen:")),
    })
    # 2.5.2, the Poly1305 example
    s, e = section(lines, "2.5.2.")
    tag_line = find(lines, r"Tag: [0-9a-f]{2}:", s, e)
    out["poly1305"].append({
        "source": "RFC 8439 2.5.2",
        "key": h(need(inline(lines, find(lines, r"Key Material:", s, e), "Key Material:"), 32, "2.5.2 key")),
        "msg": h(label(lines, s, e, r"Message to be Authenticated:")),
        "tag": h(need(inline(lines, tag_line, "Tag:"), 16, "2.5.2 tag")),
    })
    # 2.6.2, Poly1305 key generation
    s, e = section(lines, "2.6.2.")
    out["poly1305_keygen"].append({
        "source": "RFC 8439 2.6.2",
        "key": h(need(label(lines, s, e, r"^\s*Key:"), 32, "2.6.2 key")),
        "nonce": h(need(label(lines, s, e, r"^\s*Nonce:"), 12, "2.6.2 nonce")),
        "otk": h(label(lines, s, e, r"Output bytes:")[:32]),
    })
    # 2.8.2, the AEAD example: nonce = the 32-bit fixed-common part || the 64-bit IV
    s, e = section(lines, "2.8.2.")
    fixed = need(label(lines, s, e, r"32-bit fixed-common part:"), 4, "2.8.2 fixed part")
    iv = need(label(lines, s, e, r"^\s*IV:"), 8, "2.8.2 IV")
    out["aead"].append({
        "source": "RFC 8439 2.8.2",
        "key": h(need(label(lines, s, e, r"^\s*Key:"), 32, "2.8.2 key")),
        "nonce": h(fixed + iv),
        "aad": h(label(lines, s, e, r"^\s*AAD:")),
        "plaintext": h(label(lines, s, e, r"^\s*Plaintext:")),
        "ciphertext": h(label(lines, s, e, r"^\s*Ciphertext:")),
        "tag": h(need(label(lines, s, e, r"^\s*Tag:"), 16, "2.8.2 tag")),
    })

    s, e = section(lines, "A.1.")
    for n, (a, b) in enumerate(vectors(lines, s, e), 1):
        out["chacha20_block"].append({
            "source": "RFC 8439 A.1 #%d" % n,
            "key": h(need(label(lines, a, b, r"^\s*Key:"), 32, "A.1 key")),
            "nonce": h(need(label(lines, a, b, r"^\s*Nonce:"), 12, "A.1 nonce")),
            "counter": int(re.search(r"Block Counter = (\d+)", lines[find(lines, r"Block Counter = ", a, b)]).group(1)),
            "keystream": h(need(label(lines, a, b, r"^\s*Keystream:"), 64, "A.1 keystream")),
        })
    s, e = section(lines, "A.2.")
    for n, (a, b) in enumerate(vectors(lines, s, e), 1):
        pt = label(lines, a, b, r"^\s*Plaintext:")
        out["chacha20"].append({
            "source": "RFC 8439 A.2 #%d" % n,
            "key": h(need(label(lines, a, b, r"^\s*Key:"), 32, "A.2 key")),
            "nonce": h(need(label(lines, a, b, r"^\s*Nonce:"), 12, "A.2 nonce")),
            "counter": int(re.search(r"Initial Block Counter = (\d+)", lines[find(lines, r"Initial Block Counter = ", a, b)]).group(1)),
            "plaintext": h(pt),
            "ciphertext": h(need(label(lines, a, b, r"^\s*Ciphertext:"), len(pt), "A.2 ciphertext")),
        })
    s, e = section(lines, "A.3.")
    for n, (a, b) in enumerate(vectors(lines, s, e), 1):
        if any(re.search(r"One-time Poly1305 Key:", lines[i]) for i in range(a, b)):
            key = label(lines, a, b, r"One-time Poly1305 Key:")
            msg = label(lines, a, b, r"Text to MAC:")
            tag = label(lines, a, b, r"^\s*Tag:")
        else:   # #5-#11: R, S, data, tag
            key = need(label(lines, a, b, r"^\s*R:"), 16, "A.3 R") + need(label(lines, a, b, r"^\s*S:"), 16, "A.3 S")
            msg = label(lines, a, b, r"^\s*data:")
            tag = label(lines, a, b, r"^\s*tag:")
        out["poly1305"].append({"source": "RFC 8439 A.3 #%d" % n, "key": h(need(key, 32, "A.3 key")),
                                "msg": h(msg), "tag": h(need(tag, 16, "A.3 tag"))})
    s, e = section(lines, "A.4.")
    for n, (a, b) in enumerate(vectors(lines, s, e), 1):
        out["poly1305_keygen"].append({
            "source": "RFC 8439 A.4 #%d" % n,
            "key": h(need(label(lines, a, b, r"The ChaCha20 Key"), 32, "A.4 key")),
            "nonce": h(need(label(lines, a, b, r"The nonce:"), 12, "A.4 nonce")),
            "otk": h(need(label(lines, a, b, r"Poly1305 one-time key:"), 32, "A.4 otk")),
        })
    s, e = section(lines, "A.5.")
    ct = label(lines, s, e, r"^\s*Ciphertext:")
    out["aead"].append({
        "source": "RFC 8439 A.5",
        "key": h(need(label(lines, s, e, r"The ChaCha20 Key"), 32, "A.5 key")),
        "nonce": h(need(label(lines, s, e, r"The nonce:"), 12, "A.5 nonce")),
        "aad": h(label(lines, s, e, r"The AAD:")),
        "plaintext": h(need(label(lines, s, e, r"^\s*Plaintext::"), len(ct), "A.5 plaintext")),
        "ciphertext": h(ct),
        "tag": h(need(label(lines, s, e, r"Received Tag:"), 16, "A.5 tag")),
    })
    return out


def draft(lines):
    out = {"hchacha20": [], "xchacha20": [], "xaead": []}
    h = lambda b: b.hex()
    s, e = section(lines, "2.2.1.")
    i = find(lines, r"resulting in the following 256-bit key:", s, e)
    words = ""
    for l in lines[i + 1:e]:
        if re.match(r"^\s*([0-9a-f]{8}\s+){3}[0-9a-f]{8}\s*$", l):
            words += l.replace(" ", "")
        elif words:
            break
    out["hchacha20"].append({
        "source": "draft-irtf-cfrg-xchacha-03 2.2.1",
        "key": h(need(inline(lines, find(lines, r"Key = ", s, e), "Key = "), 32, "2.2.1 key")),
        "nonce": h(need(inline(lines, find(lines, r"Nonce = ", s, e), "Nonce = "), 16, "2.2.1 nonce")),
        "out": h(need(bytes.fromhex(words), 32, "2.2.1 output")),
    })
    s, e = section(lines, "A.3.1.")
    pt = label(lines, s, e, r"^\s*Plaintext:")
    out["xaead"].append({
        "source": "draft-irtf-cfrg-xchacha-03 A.3.1",
        "key": h(need(label(lines, s, e, r"^\s*Key:"), 32, "A.3.1 key")),
        "nonce": h(need(label(lines, s, e, r"^\s*IV:"), 24, "A.3.1 IV")),
        "aad": h(label(lines, s, e, r"^\s*AAD:")),
        "plaintext": h(pt),
        "ciphertext": h(need(label(lines, s, e, r"^\s*Ciphertext:"), len(pt), "A.3.1 ciphertext")),
        "tag": h(need(label(lines, s, e, r"^\s*Tag:"), 16, "A.3.1 tag")),
    })
    for sub in ("A.3.2.1.", "A.3.2.2."):
        s, e = section(lines, sub)
        pt = label(lines, s, e, r"^\s*Plaintext:")
        out["xchacha20"].append({
            "source": "draft-irtf-cfrg-xchacha-03 " + sub.rstrip("."),
            "key": h(need(label(lines, s, e, r"^\s*Key:"), 32, sub + " key")),
            "nonce": h(need(label(lines, s, e, r"^\s*IV:"), 24, sub + " IV")),
            "counter": int(re.search(r"Counter: (\d+)", lines[find(lines, r"^\s*Counter: ", s, e)]).group(1)),
            "plaintext": h(pt),
            "keystream": h(need(label(lines, s, e, r"^\s*Keystream:"), len(pt), sub + " keystream")),
            "ciphertext": h(need(label(lines, s, e, r"^\s*Ciphertext:"), len(pt), sub + " ciphertext")),
        })
    return out


def main():
    rfc_path, draft_path, outdir = sys.argv[1:4]
    for path, want, fn, name, doc in ((rfc_path, RFC_SHA256, rfc8439, "rfc8439.json", "RFC 8439"),
                                      (draft_path, DRAFT_SHA256, draft, "xchacha-03.json",
                                       "draft-irtf-cfrg-xchacha-03")):
        raw = open(path, "rb").read()
        got = hashlib.sha256(raw).hexdigest()
        if got != want:
            sys.exit("%s: SHA-256 %s, expected %s" % (path, got, want))
        data = {"document": doc, "sha256": got,
                "extracted_by": "tests/data/crypto/extract_vectors.py"}
        data.update(fn(body(raw.decode("utf-8").replace("\r", ""))))
        with open(outdir + "/" + name, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1)
            f.write("\n")
        print(name, {k: len(v) for k, v in data.items() if isinstance(v, list)})


if __name__ == "__main__":
    main()
