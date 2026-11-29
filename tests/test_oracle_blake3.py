"""The BLAKE3 oracle (nvol/oracle_crypto.py) against BLAKE3's own test vectors.

tests/data/crypto/blake3-test_vectors.json is BLAKE3 1.8.8's test_vectors/test_vectors.json
(commit 282d066), copied as is: 35 input lengths from 0 to 102400 bytes, each with 131-byte
outputs of the three modes. The tree shape is also checked against section 2.1 directly,
from compressions built by hand."""
import hashlib
import json
import os
import struct

import pytest

from nvol import oracle_crypto as oc

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "crypto", "blake3-test_vectors.json")
with open(PATH, encoding="utf-8") as f:
    TV = json.load(f)
KEY = TV["key"].encode()
CONTEXT = TV["context_string"].encode()


def _input(n):
    return bytes(i % 251 for i in range(n))


def test_vector_file():
    with open(PATH, "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == \
            "dcb91ea8accc77e6d6e632af7cdc1a99a9f3ae78cf648da595c7d064db32f624"
    assert [c["input_len"] for c in TV["cases"]] == [
        0, 1, 2, 3, 4, 5, 6, 7, 8, 63, 64, 65, 127, 128, 129, 1023, 1024, 1025, 2048, 2049,
        3072, 3073, 4096, 4097, 5120, 5121, 6144, 6145, 7168, 7169, 8192, 8193, 16384, 31744, 102400]
    assert (KEY, CONTEXT) == (b"whats the Elvish word for friend",
                              b"BLAKE3 2019-12-27 16:29:52 test vectors context")


@pytest.mark.parametrize("c", TV["cases"], ids=[str(c["input_len"]) for c in TV["cases"]])
def test_vectors(c):
    data = _input(c["input_len"])
    for name, f in (("hash", lambda n: oc.blake3(data, n)),
                    ("keyed_hash", lambda n: oc.blake3_keyed(KEY, data, n)),
                    ("derive_key", lambda n: oc.blake3_derive_key(CONTEXT, data, n))):
        want = bytes.fromhex(c[name])
        assert f(len(want)) == want, name
        # the vectors' own instruction: the default length is the extended output's first 32
        # bytes; other lengths are prefixes too (the XOF does not depend on the length asked)
        assert f(32) == want[:32], name
        assert f(65) == want[:65], name


def _chunk_cv(data, index):
    # section 2.4 by hand: one chunk of whole 64-byte blocks
    h = list(oc.B3_IV)
    blocks = [data[i:i + 64] for i in range(0, len(data), 64)]
    for j, b in enumerate(blocks):
        d = (oc.CHUNK_START if j == 0 else 0) | (oc.CHUNK_END if j == len(blocks) - 1 else 0)
        h = oc.b3_compress(h, struct.unpack("<16I", b), index, 64, d)[:8]
    return h


def _parent(l, r, root=False):
    out = oc.b3_compress(list(oc.B3_IV), l + r, 0, 64, oc.PARENT | (oc.ROOT if root else 0))
    return out[:8]


def test_tree_shape_section_2_1():
    # figure 1: three chunks are ((c0 c1) c2), four are ((c0 c1) (c2 c3)); five put four in
    # the left subtree, so the left one is full and at least as big as the right
    data = _input(5 * 1024)
    c = [_chunk_cv(data[1024 * i:1024 * i + 1024], i) for i in range(5)]
    root = lambda l, r: struct.pack("<8I", *_parent(l, r, root=True))
    assert oc.blake3(data[:3072]) == root(_parent(c[0], c[1]), c[2])
    assert oc.blake3(data[:4096]) == root(_parent(c[0], c[1]), _parent(c[2], c[3]))
    assert oc.blake3(data) == root(_parent(_parent(c[0], c[1]), _parent(c[2], c[3])), c[4])


def test_xof_blocks_section_2_6():
    # output block i is the root compression repeated with t = i, all 16 words
    one = oc.blake3(b"abc", 200)
    node = oc._b3_tree(list(oc.B3_IV), b"abc", 0, 0)
    for i in range(4):
        blk = struct.pack("<16I", *oc.b3_compress(node.h, node.m, i, node.b, node.d | oc.ROOT))
        assert one[64 * i:64 * i + 64] == blk[:len(one[64 * i:64 * i + 64])]


def test_arguments():
    with pytest.raises(ValueError):
        oc.blake3_keyed(bytes(31), b"")
    assert oc.blake3(b"", 0) == b""
