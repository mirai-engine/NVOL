"""Extract the AES, CTR and GCM test vectors of NIST's documents into JSON.

    python -I tests/data/crypto/extract_aes_vectors.py FIPS197.txt SP800-38A.txt \
        KAT_AES.zip gcmtestvectors.zip XTSTestVectors.zip OUTDIR

The inputs:
- FIPS197.txt: `pdftotext -layout` (xpdf 4.00, Latin-1 text) of FIPS 197-upd1,
  https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.197-upd1.pdf; appendix A, the key
  expansions. (Appendix C's example vectors were removed in the 2023 update.)
- SP800-38A.txt: the same of SP 800-38A,
  https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-38a.pdf; appendix F.1
  (ECB) and F.5 (CTR).
- KAT_AES.zip: CAVP's AESAVS known-answer files, the ECB ones (GFSbox, KeySbox, VarKey, VarTxt),
  https://csrc.nist.gov/CSRC/media/Projects/Cryptographic-Algorithm-Validation-Program/documents/aes/KAT_AES.zip
- gcmtestvectors.zip: CAVP's GCM files,
  https://csrc.nist.gov/CSRC/media/Projects/Cryptographic-Algorithm-Validation-Program/documents/mac/gcmtestvectors.zip
  Each has 525 groups (IV 8/96/1024 bits, plaintext 0-408, AAD 0-720, tag 32-128) of 15
  vectors; kept are the first vector of every encryption group and the first FAIL of every
  decryption group, so every group is covered once each way.
- XTSTestVectors.zip: CAVP's XTSGen files for XTS-AES-128 and -256, in both tweak formats (a
  16-byte hex string, a data unit sequence number),
  https://csrc.nist.gov/CSRC/media/Projects/Cryptographic-Algorithm-Validation-Program/documents/aes/XTSTestVectors.zip
  Kept are the first 50 vectors of every (tweak format, key size, direction, data unit length)
  whose data unit is whole bytes (128, 200, 256, 384 bits): 1000 vectors. The 130, 140 and
  250-bit ones need bit-level ciphertext stealing, which IEEE 1619's byte interface (and every
  reference here) does not have; their count is recorded.

The SHA-256 of every input is checked (the PDFs' too, recorded in the JSON). The extraction
checks what each document states about its own values: the key expansion's temp column is the
previous word; the ECB input and output blocks are the plaintext and ciphertext; the CTR input
blocks count up from the initial counter and ciphertext = plaintext XOR output block; every CAVP
field has the length its group header gives.
Outputs: aes-fips197.json, aes-sp800-38a.json, aes-cavp-kat.json, aes-cavp-gcm.json,
aes-cavp-xts.json.
"""
import hashlib
import json
import os
import re
import sys
import zipfile

SHA256 = {
    "fips197.txt": "634afb88302ba41c71d0512795700781be287667f9132dfa31c4a2833edd0f72",
    "sp800-38a.txt": "900ddb0d4dad187acaee9df05f8c6ae4d48b922042246ecebf83cb1bc93bf85a",
    "KAT_AES.zip": "a203b16c9246b2ebae31dee5de21a606be80cf78ceabaca37150236fa098eb60",
    "gcmtestvectors.zip": "f9fc479e134cde2980b3bb7cddbcb567b2cd96fd753835243ed067699f26a023",
    "XTSTestVectors.zip": "67bb04b018182f65530596786e7783f817d2e56509bf3b1f066609b8e3e29c36",
}
PDF_SHA256 = {
    "NIST.FIPS.197-upd1.pdf": "62c86eb567f13edb8f71826e985da870b04ef6381634f303cdb16e84d47becd1",
    "nistspecialpublication800-38a.pdf": "66821162de1e7130c5fb5eedb22140d8d6d013ec51af4550bb095c2a9481a00e",
}


def read_checked(path, name):
    data = open(path, "rb").read()
    got = hashlib.sha256(data).hexdigest()
    if got != SHA256[name]:
        sys.exit("%s: SHA-256 %s, expected %s" % (path, got, SHA256[name]))
    return data


# ---- FIPS 197 appendix A ----

ROW = re.compile(r"^\s*(\d+)((?:\s+[0-9a-f]{8})+)\s*$")
WI = re.compile(r"\bw(\d+) = ([0-9a-f]{8})\b")
KEYLINE = re.compile(r"^\s*Key = ((?:[0-9a-f]{2} ?)+)\s*$")
SPACEDHEX = re.compile(r"^\s*((?:[0-9a-f]{2} )*[0-9a-f]{2})\s*$")


def text_lines(text):
    """The lines of a pdftotext output, without CRs, form feeds or trailing blanks."""
    return [l.rstrip() for l in text.replace("\r", "").replace("\f", "\n").split("\n")]


def fips197(text):
    lines = text_lines(text)
    start = [i for i, l in enumerate(lines) if re.match(r"^A\.[123] Expansion of a (128|192|256)-bit Key$", l)]
    end = next(i for i, l in enumerate(lines) if l.startswith("Appendix B -- Cipher Example") and i > start[0])
    if len(start) != 3:
        raise ValueError("appendix A: %d sections" % len(start))
    out = []
    for n, s in enumerate(start):
        sec = lines[s:start[n + 1] if n + 1 < 3 else end]
        bits = int(re.search(r"(\d+)-bit", sec[0]).group(1))
        nk = bits // 32
        k = next(i for i, l in enumerate(sec) if KEYLINE.match(l))
        key = KEYLINE.match(sec[k]).group(1).split()
        j = k + 1
        while SPACEDHEX.match(sec[j]):
            key += sec[j].split()
            j += 1
        key = bytes.fromhex("".join(key))
        if len(key) * 8 != bits:
            raise ValueError("A: key of %d bytes for %d bits" % (len(key), bits))
        w = {}
        for l in sec:
            for m in WI.finditer(l):
                w[int(m.group(1))] = int(m.group(2), 16)
            m = ROW.match(l)
            if m:
                i, toks = int(m.group(1)), m.group(2).split()
                if i in w:
                    raise ValueError("A: w%d twice" % i)
                if int(toks[0], 16) != w[i - 1]:
                    raise ValueError("A: row %d temp is not w[%d]" % (i, i - 1))
                w[i] = int(toks[-1], 16)
        total = 4 * (nk + 7)
        if sorted(w) != list(range(total)):
            raise ValueError("A.%d: words %s" % (n + 1, sorted(set(range(total)) ^ set(w))))
        if [w[i] for i in range(nk)] != [int.from_bytes(key[4 * i:4 * i + 4], "big") for i in range(nk)]:
            raise ValueError("A.%d: w0..w%d are not the key" % (n + 1, nk - 1))
        out.append({"source": "FIPS 197-upd1 A.%d" % (n + 1), "key": key.hex(),
                    "w": ["%08x" % w[i] for i in range(total)]})
    return out


# ---- SP 800-38A appendix F.1 and F.5 ----

SECTION = re.compile(r"^(F\.[15]\.\d) (ECB|CTR)-AES(128|192|256)\.(Encrypt|Decrypt)\s*$")
LABEL = re.compile(r"^\s*(Key|Init\. Counter|Block #\d|Plaintext|Ciphertext|Input Block|Output Block)\b(.*)$")
HEX32 = re.compile(r"\b[0-9a-f]{32,64}\b")    # a block, or a key on one line or two


def sp800_38a(text):
    lines = text_lines(text)
    heads = [i for i, l in enumerate(lines) if SECTION.match(l)]
    if len(heads) != 12:
        raise ValueError("SP 800-38A: %d F.1/F.5 sections" % len(heads))
    ecb, ctr = [], []
    for h in heads:
        src, mode, bits, op = SECTION.match(lines[h]).groups()
        j = h + 1
        fields = []          # (label, hex)
        while j < len(lines) and not re.match(r"^(F\.\d|Appendix )", lines[j]):
            m = LABEL.match(lines[j])
            if m:
                fields.append([m.group(1), "".join(HEX32.findall(m.group(2)))])
            elif fields:
                fields[-1][1] += "".join(HEX32.findall(lines[j]))
            j += 1
        key = bytes.fromhex(fields[0][1])
        if fields[0][0] != "Key" or len(key) * 8 != int(bits):
            raise ValueError("%s: key" % src)
        blocks, cur = [], None
        for lab, hx in fields[1:]:
            if lab.startswith("Block #"):
                cur = {}
                blocks.append(cur)
            elif lab == "Init. Counter":
                counter = bytes.fromhex(hx)
            else:
                if len(hx) != 32:
                    raise ValueError("%s: %s of %d hex digits" % (src, lab, len(hx)))
                cur[lab] = bytes.fromhex(hx)
        if len(blocks) != 4:
            raise ValueError("%s: %d blocks" % (src, len(blocks)))
        enc = op == "Encrypt"
        for n, b in enumerate(blocks):
            first, second = ("Plaintext", "Ciphertext") if enc else ("Ciphertext", "Plaintext")
            if mode == "ECB":
                if b["Input Block"] != b[first] or b["Output Block"] != b[second]:
                    raise ValueError("%s block %d: input/output blocks" % (src, n + 1))
            else:
                want = ((int.from_bytes(counter, "big") + n) % (1 << 128)).to_bytes(16, "big")
                if b["Input Block"] != want:
                    raise ValueError("%s block %d: input block is not the counter" % (src, n + 1))
                if bytes(x ^ y for x, y in zip(b["Plaintext"], b["Output Block"])) != b["Ciphertext"]:
                    raise ValueError("%s block %d: ciphertext is not plaintext XOR output" % (src, n + 1))
        v = {"source": "SP 800-38A " + src, "op": op.lower(), "key": key.hex(),
             "plaintext": b"".join(b["Plaintext"] for b in blocks).hex(),
             "ciphertext": b"".join(b["Ciphertext"] for b in blocks).hex()}
        if mode == "CTR":
            v["counter"] = counter.hex()
            ctr.append(v)
        else:
            ecb.append(v)
    return ecb, ctr


# ---- CAVP .rsp ----

def rsp_entries(text):
    """(section or group header dict, entry dict) for every entry of a CAVP response file."""
    header, entry = {}, None
    for l in text.replace("\r", "").split("\n"):
        l = l.strip()
        if not l or l.startswith("#"):
            continue
        m = re.match(r"^\[(\w+)(?: = (\d+))?\]$", l)
        if m:
            if entry is not None:
                yield dict(header), entry
                entry = None
            if m.group(2) is None:
                header = {"section": m.group(1)}
            else:
                header[m.group(1)] = int(m.group(2))
            continue
        m = re.match(r"^(\w+) = ?([0-9a-fA-F]*)$", l)
        if not m and l != "FAIL":
            raise ValueError("rsp line %r" % l)
        if m and m.group(1).lower() == "count":
            if entry is not None:
                yield dict(header), entry
            entry = {"count": int(m.group(2))}
        elif l == "FAIL":
            entry["fail"] = True
        else:
            entry[m.group(1).lower()] = m.group(2).lower()
    if entry is not None:
        yield dict(header), entry


def cavp_kat(zdata):
    z = zipfile.ZipFile(__import__("io").BytesIO(zdata))
    names = sorted(n for n in z.namelist() if re.match(r"^(.*/)?ECB(GFSbox|KeySbox|VarKey|VarTxt)(128|192|256)\.rsp$", n))
    if len(names) != 12:
        raise ValueError("KAT_AES.zip: %d ECB files" % len(names))
    out = []
    for n in names:
        bits = int(re.search(r"(\d+)\.rsp$", n).group(1))
        enc, dec = [], []
        for hdr, e in rsp_entries(z.read(n).decode("ascii")):
            if len(e["key"]) * 4 != bits or len(e["plaintext"]) != 32 or len(e["ciphertext"]) != 32:
                raise ValueError("%s count %d: lengths" % (n, e["count"]))
            (enc if hdr["section"] == "ENCRYPT" else dec).append([e["key"], e["plaintext"], e["ciphertext"]])
        # the decryption sections hold the same triples; say so instead of storing them twice
        if sorted(enc) != sorted(dec):
            raise ValueError("%s: the DECRYPT section differs from ENCRYPT" % n)
        out.append({"source": "CAVP KAT_AES " + os.path.basename(n), "key_pt_ct": enc})
    return out


def cavp_gcm(zdata):
    z = zipfile.ZipFile(__import__("io").BytesIO(zdata))
    names = sorted(n for n in z.namelist() if n.endswith(".rsp"))
    if len(names) != 6:
        raise ValueError("gcmtestvectors.zip: %d files" % len(names))
    seal, fail = [], []
    for n in names:
        decrypt = "Decrypt" in n
        seen = set()
        for hdr, e in rsp_entries(z.read(n).decode("ascii")):
            for f, lk in (("key", "Keylen"), ("iv", "IVlen"), ("aad", "AADlen"), ("tag", "Taglen")):
                if len(e[f]) * 4 != hdr[lk]:
                    raise ValueError("%s count %d: %s length" % (n, e["count"], f))
            if len(e["ct"]) * 4 != hdr["PTlen"] or ("pt" in e and len(e["pt"]) * 4 != hdr["PTlen"]):
                raise ValueError("%s count %d: text length" % (n, e["count"]))
            if decrypt and e.get("fail", False) == ("pt" in e):
                raise ValueError("%s count %d: FAIL and PT" % (n, e["count"]))
            group = tuple(sorted(hdr.items()))
            if group in seen or (decrypt and not e.get("fail")) or (not decrypt and e["count"] != 0):
                continue
            seen.add(group)
            v = {"source": "CAVP %s count %d" % (os.path.basename(n), e["count"]),
                 "key": e["key"], "iv": e["iv"], "aad": e["aad"], "ct": e["ct"], "tag": e["tag"]}
            if decrypt:
                fail.append(v)
            else:
                v["pt"] = e["pt"]
                seal.append(v)
        if len(seen) != 525:
            raise ValueError("%s: %d groups kept" % (n, len(seen)))
    return seal, fail


XTS_PER_GROUP = 50


def cavp_xts(zdata):
    z = zipfile.ZipFile(__import__("io").BytesIO(zdata))
    names = sorted(n for n in z.namelist() if n.endswith(".rsp"))
    if len(names) != 4:
        raise ValueError("XTSTestVectors.zip: %d files" % len(names))
    out, skipped = [], {}
    for n in names:
        bits = int(re.search(r"XTSGenAES(128|256)\.rsp$", n).group(1))
        seq = "seq no" in n
        kept, per_group = 0, {}
        for hdr, e in rsp_entries(z.read(n).decode("ascii")):
            dlen = int(e["dataunitlen"])
            if len(e["key"]) * 2 != bits or len(e["pt"]) * 4 < dlen or len(e["ct"]) != len(e["pt"]):
                raise ValueError("%s count %d: lengths" % (n, e["count"]))
            if e["key"][:len(e["key"]) // 2] == e["key"][len(e["key"]) // 2:]:
                raise ValueError("%s count %d: equal key halves" % (n, e["count"]))
            tag = "%s %s" % ("seq" if seq else "hex", os.path.basename(n))
            if dlen % 8:
                skipped[tag] = skipped.get(tag, 0) + 1
                continue
            if len(e["pt"]) * 4 != dlen:
                raise ValueError("%s count %d: data unit length" % (n, e["count"]))
            group = (hdr["section"], dlen)
            per_group[group] = per_group.get(group, 0) + 1
            if per_group[group] > XTS_PER_GROUP:
                continue
            v = {"source": "CAVP XTS %s %s count %d" % ("seq-no" if seq else "hex-tweak",
                                                        os.path.basename(n), e["count"]),
                 "op": hdr["section"].lower(), "key": e["key"], "pt": e["pt"], "ct": e["ct"]}
            if seq:
                v["data_unit"] = int(e["dataunitseqnumber"])
            else:
                if len(e["i"]) != 32:
                    raise ValueError("%s count %d: tweak length" % (n, e["count"]))
                v["tweak"] = e["i"]
            out.append(v)
            kept += 1
        if not kept:
            raise ValueError("%s: nothing kept" % n)
    return out, skipped


def write(outdir, name, obj):
    """JSON with one list item per line (the GCM file is ~3000 vectors)."""
    parts = []
    for k in sorted(obj):
        v = obj[k]
        if isinstance(v, list):
            items = ",\n  ".join(json.dumps(x, sort_keys=True, separators=(",", ":")) for x in v)
            parts.append("%s: [\n  %s\n ]" % (json.dumps(k), items))
        else:
            parts.append("%s: %s" % (json.dumps(k), json.dumps(v)))
    with open(os.path.join(outdir, name), "w", encoding="utf-8", newline="\n") as f:
        f.write("{\n " + ",\n ".join(parts) + "\n}\n")


def main(argv):
    if len(argv) != 7:
        sys.exit(__doc__)
    fips, sp, kat, gcm, xts, outdir = argv[1:]
    fips_t = read_checked(fips, "fips197.txt").decode("latin-1")
    sp_t = read_checked(sp, "sp800-38a.txt").decode("latin-1")
    kat_z = read_checked(kat, "KAT_AES.zip")
    gcm_z = read_checked(gcm, "gcmtestvectors.zip")
    note = "pdftotext -layout (xpdf 4.00)"
    write(outdir, "aes-fips197.json", {
        "document": "FIPS 197-upd1", "pdf_sha256": PDF_SHA256["NIST.FIPS.197-upd1.pdf"],
        "text": note, "text_sha256": SHA256["fips197.txt"], "key_expansion": fips197(fips_t)})
    ecb, ctr = sp800_38a(sp_t)
    write(outdir, "aes-sp800-38a.json", {
        "document": "NIST SP 800-38A (2001)", "pdf_sha256": PDF_SHA256["nistspecialpublication800-38a.pdf"],
        "text": note, "text_sha256": SHA256["sp800-38a.txt"], "ecb": ecb, "ctr": ctr})
    write(outdir, "aes-cavp-kat.json", {
        "document": "CAVP AESAVS KAT_AES.zip (ECB files)", "zip_sha256": SHA256["KAT_AES.zip"],
        "ecb": cavp_kat(kat_z)})
    seal, fail = cavp_gcm(gcm_z)
    write(outdir, "aes-cavp-gcm.json", {
        "document": "CAVP gcmtestvectors.zip", "zip_sha256": SHA256["gcmtestvectors.zip"],
        "selection": "first vector of every encryption group, first FAIL of every decryption group",
        "seal": seal, "fail": fail})
    xv, skipped = cavp_xts(read_checked(xts, "XTSTestVectors.zip"))
    write(outdir, "aes-cavp-xts.json", {
        "document": "CAVP XTSTestVectors.zip (XTSGen)", "zip_sha256": SHA256["XTSTestVectors.zip"],
        "selection": "first %d of every (tweak format, key size, direction, length) in whole bytes" % XTS_PER_GROUP,
        "skipped_bit_lengths": skipped, "xts": xv})


if __name__ == "__main__":
    main(sys.argv)
