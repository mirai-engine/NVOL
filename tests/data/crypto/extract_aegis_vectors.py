"""Extract the AEGIS-128L and AEGIS-256 test vectors of draft-irtf-cfrg-aegis-aead-18 into JSON.

    python -I tests/data/crypto/extract_aegis_vectors.py DRAFT.txt OUTDIR

DRAFT.txt is https://www.ietf.org/archive/id/draft-irtf-cfrg-aegis-aead-18.txt; its SHA-256 is
checked and goes into aegis-18.json. Appendix A.1 (AESRound), A.2 (AEGIS-128L) and A.3
(AEGIS-256) are read: each Update vector's state before and after, and each AEAD vector, with
the ones the document says "MUST return a verification failed error" marked so. A.4 on
(AEGIS-128X/256X and the MACs) is outside phase C and not read. Every field's length is
checked: the key and nonce against the variant, both tags, and ct against msg.
"""
import hashlib
import json
import os
import re
import sys

DRAFT_SHA256 = "e32948d3aea77152b944122f4945c192c43edff33f4c2eb9d69124323cda2ca9"

PAGE = re.compile(r"^(Denis & Lucas|Internet-Draft)\b|\f")
HEAD = re.compile(r"^A\.(\d+)(?:\.(\d+))?\.\s+(.*\S)\s*$")
FIELD = re.compile(r"^ {3}(\w+(?:\[\d\])?)\s*:\s*([0-9a-f]*)\s*$")
MORE = re.compile(r"^ {11}([0-9a-f]+)\s*$")
VARIANT = {"2": ("aegis128l", 16, 8), "3": ("aegis256", 32, 6)}


def sections(text):
    """(section number, title, [(field, hex) or marker]) for A.1, A.2.x and A.3.x."""
    out, cur = [], None
    for l in text.replace("\r", "").split("\n"):
        if PAGE.search(l):
            continue
        m = HEAD.match(l)
        if m:
            if m.group(1) not in ("1", "2", "3"):
                cur = None
                if int(m.group(1)) > 3:
                    break
                continue
            cur = ("A.%s%s" % (m.group(1), "." + m.group(2) if m.group(2) else ""), m.group(3), [])
            out.append(cur)
            continue
        if cur is None:
            continue
        m = FIELD.match(l)
        if m:
            cur[2].append([m.group(1), m.group(2)])
        elif MORE.match(l) and cur[2]:
            cur[2][-1][1] += MORE.match(l).group(1)
        elif l.strip() == "After Update:":
            cur[2].append(["after", None])
        elif "MUST return a" in l and "verification failed" in l:
            cur[2].append(["fail", None])
        elif l.strip() and not l.startswith("   "):
            raise ValueError("%s: line %r" % (cur[0], l))
    return out


def main(argv):
    if len(argv) != 3:
        sys.exit(__doc__)
    data = open(argv[1], "rb").read()
    if hashlib.sha256(data).hexdigest() != DRAFT_SHA256:
        sys.exit("%s: not draft-irtf-cfrg-aegis-aead-18.txt" % argv[1])
    res = {"document": "draft-irtf-cfrg-aegis-aead-18", "sha256": DRAFT_SHA256,
           "aes_round": [], "aegis128l": {"update": [], "aead": []}, "aegis256": {"update": [], "aead": []}}
    for num, title, fields in sections(data.decode("utf-8")):
        src = "draft-irtf-cfrg-aegis-aead-18 %s" % num
        if num == "A.1":
            f = dict(fields)
            if [len(f[k]) for k in ("in", "rk", "out")] != [32, 32, 32]:
                raise ValueError("A.1 lengths")
            res["aes_round"].append({"source": src, "in": f["in"], "rk": f["rk"], "out": f["out"]})
            continue
        if num.count(".") != 2:
            continue                                  # the A.2 / A.3 headings themselves
        name, klen, nblocks = VARIANT[num.split(".")[1]]
        if title == "Update Test Vector":
            k = [i for i, f in enumerate(fields) if f[0] == "after"]
            before, after = dict(fields[:k[0]]), dict(fields[k[0] + 1:])
            names = ["S%d" % i for i in range(nblocks)]
            ms = ["M0", "M1"] if name == "aegis128l" else ["M"]
            if sorted(before) != sorted(names + ms) or sorted(after) != names or \
                    any(len(v) != 32 for v in list(before.values()) + list(after.values())):
                raise ValueError("%s: update vector fields" % num)
            res[name]["update"].append({"source": src, "state": [before[n] for n in names],
                                        "m": [before[m] for m in ms], "after": [after[n] for n in names]})
            continue
        if not re.match(r"^Test Vector \d+$", title):
            raise ValueError("%s: %r" % (num, title))
        f = {k: v for k, v in fields if v is not None}
        fail = any(k == "fail" for k, _ in fields)
        if len(f["key"]) != 2 * klen or len(f["nonce"]) != 2 * klen or len(f["tag128"]) != 32 \
                or len(f["tag256"]) != 64 or ("msg" in f) == fail or len(f.get("msg", f["ct"])) != len(f["ct"]):
            raise ValueError("%s: field lengths" % num)
        v = {"source": src, "key": f["key"], "nonce": f["nonce"], "ad": f["ad"], "ct": f["ct"],
             "tag128": f["tag128"], "tag256": f["tag256"], "fail": fail}
        if not fail:
            v["msg"] = f["msg"]
        res[name]["aead"].append(v)
    counts = (len(res["aes_round"]), [len(res[n][k]) for n in ("aegis128l", "aegis256") for k in ("update", "aead")])
    if counts != (1, [1, 9, 1, 9]):
        raise ValueError("vector counts %r" % (counts,))
    with open(os.path.join(argv[2], "aegis-18.json"), "w", encoding="utf-8", newline="\n") as fo:
        json.dump(res, fo, indent=1, sort_keys=True)
        fo.write("\n")


if __name__ == "__main__":
    main(sys.argv)
