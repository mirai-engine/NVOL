"""Executable specifications of phase C's cryptography (the test oracle).

Like `oracle.py`: the most obvious Python, independent of the IR and of the references
(libsodium, intel-ipsec-mb, BLAKE3), each function written from its document:

- ChaCha20, Poly1305, the AEAD: RFC 8439 (sections 2.1-2.8);
- HChaCha20, XChaCha20, XChaCha20-Poly1305: draft-irtf-cfrg-xchacha-03 (sections 2.2-2.3);
- ChaCha20 with the original 64-bit nonce and 64-bit counter: Bernstein's "ChaCha, a variant
  of Salsa20" (2008) and libsodium's `crypto_stream_chacha20`, which share RFC 8439's block
  function and differ only in the layout of words 12-15;
- ChaCha8 and ChaCha12, and ChaCha with a 128-bit key: the same paper (8 and 12 rounds; the
  constant "expand 16-byte k" and the key twice), checked against
  draft-strombergson-chacha-test-vectors-01;
- Salsa20 (20, 12 and 8 rounds): Bernstein's "Salsa20 specification" (2005), sections 3-10;
  HSalsa20, XSalsa20 and XSalsa20-Poly1305 (`secretbox`): "Cryptography in NaCl" (2009),
  sections 7-10;
- libsodium's deterministic stream (`randombytes_buf_deterministic`): RFC 8439's ChaCha20
  keyed by the seed with the nonce "LibsodiumDRG";
- BLAKE2b and BLAKE2s: RFC 7693 (sections 2-3), with the parameter block of the BLAKE2 paper
  (Aumasson, Neves, Wilcox-O'Hearn, Winnerlein, 2013) section 2.5 for the salt and
  personalization that libsodium exposes;
- AES-128/192/256: FIPS 197-upd1 (sections 4-5), the S-box computed from its definition
  (inverse in GF(2^8), then the affine map), not copied as a table;
- CTR: SP 800-38A (section 6.5, appendix B.1's incrementing function on the low m bits);
- GCM: SP 800-38D (sections 6-7), the multiplication bit by bit as Algorithm 1;
- XTS-AES: IEEE Std 1619-2007 as SP 800-38E approves it (see its section below);
- BLAKE3: the BLAKE3 specification (O'Connor, Aumasson, Neves, Wilcox-O'Hearn; version
  20211102173700, github.com/BLAKE3-team/BLAKE3-specs), section 2, its tree built by
  recursion from the rule of 2.1;
- AEGIS-128L and AEGIS-256: draft-irtf-cfrg-aegis-aead-18, sections 2-4 (with 3.2's form of
  decryption for both; see _aegis_open).

Nothing here is constant time or fast; it is what the kernels are checked against.
Test vectors: tests/data/crypto/ (tests/test_oracle_crypto.py, test_oracle_aes.py,
test_oracle_blake3.py, test_oracle_aegis.py, test_oracle_wycheproof.py,
test_oracle_chacha_family.py).
"""
import struct

MASK32 = 0xFFFF_FFFF
SIGMA = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)   # "expand 32-byte k"


def rotl32(x: int, n: int) -> int:
    return ((x << n) | (x >> (32 - n))) & MASK32


def quarter_round(s: list, a: int, b: int, c: int, d: int) -> None:
    """RFC 8439 2.2: the quarter round on four words of the state, in place."""
    s[a] = (s[a] + s[b]) & MASK32; s[d] = rotl32(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & MASK32; s[b] = rotl32(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b]) & MASK32; s[d] = rotl32(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & MASK32; s[b] = rotl32(s[b] ^ s[c], 7)


def rounds(s: list, n: int = 20) -> list:
    """n rounds (20; 12 and 8 for ChaCha12 and ChaCha8): n/2 times a column round then a
    diagonal round."""
    if n not in (8, 12, 20):
        raise ValueError("ChaCha takes 8, 12 or 20 rounds")
    x = list(s)
    for _ in range(n // 2):
        quarter_round(x, 0, 4, 8, 12)
        quarter_round(x, 1, 5, 9, 13)
        quarter_round(x, 2, 6, 10, 14)
        quarter_round(x, 3, 7, 11, 15)
        quarter_round(x, 0, 5, 10, 15)
        quarter_round(x, 1, 6, 11, 12)
        quarter_round(x, 2, 7, 8, 13)
        quarter_round(x, 3, 4, 9, 14)
    return x


def _words(b: bytes) -> list:
    return list(struct.unpack("<%dI" % (len(b) // 4), b))


def _state(key: bytes, tail: list) -> list:
    if len(key) != 32:
        raise ValueError("key must be 32 bytes")
    return list(SIGMA) + _words(key) + tail


def _block(state: list) -> bytes:
    x = rounds(state)
    return struct.pack("<16I", *[(a + b) & MASK32 for a, b in zip(x, state)])


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    """RFC 8439 2.3: one 64-byte block; 32-bit counter, 96-bit nonce."""
    if len(nonce) != 12 or not 0 <= counter <= MASK32:
        raise ValueError("RFC 8439 block: 12-byte nonce, 32-bit counter")
    return _block(_state(key, [counter] + _words(nonce)))


def chacha20_block_original(key: bytes, counter: int, nonce: bytes) -> bytes:
    """The original layout: words 12-13 a 64-bit counter (low word first), 14-15 the nonce."""
    if len(nonce) != 8 or not 0 <= counter < 1 << 64:
        raise ValueError("original block: 8-byte nonce, 64-bit counter")
    return _block(_state(key, [counter & MASK32, counter >> 32] + _words(nonce)))


def _xor(data: bytes, block_at, counter: int, limit: int) -> bytes:
    nblocks = (len(data) + 63) // 64
    if counter + nblocks > limit:
        raise ValueError("the counter would wrap")
    out = bytearray()
    for j in range(nblocks):
        ks = block_at(counter + j)
        chunk = data[64 * j:64 * j + 64]
        out += bytes(a ^ b for a, b in zip(chunk, ks))
    return bytes(out)


def chacha20(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    """RFC 8439 2.4: encryption and decryption (XOR with the key stream from `counter`)."""
    return _xor(data, lambda c: chacha20_block(key, c, nonce), counter, 1 << 32)


def chacha20_original(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    """The original 64-bit nonce, 64-bit counter form."""
    return _xor(data, lambda c: chacha20_block_original(key, c, nonce), counter, 1 << 64)


def hchacha20(key: bytes, nonce16: bytes) -> bytes:
    """draft-irtf-cfrg-xchacha-03 2.2: the state with a 128-bit nonce in words 12-15, 20
    rounds without the final addition; the output is words 0-3 and 12-15."""
    if len(nonce16) != 16:
        raise ValueError("HChaCha20 takes a 16-byte nonce")
    x = rounds(_state(key, _words(nonce16)))
    return struct.pack("<8I", *(x[0:4] + x[12:16]))


def xchacha20(key: bytes, counter: int, nonce24: bytes, data: bytes) -> bytes:
    """draft-irtf-cfrg-xchacha-03 2.3: HChaCha20 of the first 16 nonce bytes gives the subkey;
    the RFC 8439 cipher runs with the nonce 4 zero bytes || the last 8 nonce bytes."""
    if len(nonce24) != 24:
        raise ValueError("XChaCha20 takes a 24-byte nonce")
    return chacha20(hchacha20(key, nonce24[:16]), counter, b"\0" * 4 + nonce24[16:], data)


def xchacha20_original(key: bytes, counter: int, nonce24: bytes, data: bytes) -> bytes:
    """libsodium's crypto_stream_xchacha20: the HChaCha20 subkey as in the draft, then the
    original layout with nonce[16:24] and a 64-bit counter. It equals xchacha20 while the
    counter stays below 2^32; past that it carries into word 13 instead of refusing."""
    if len(nonce24) != 24:
        raise ValueError("XChaCha20 takes a 24-byte nonce")
    return chacha20_original(hchacha20(key, nonce24[:16]), counter, nonce24[16:], data)


TAU = (0x61707865, 0x3120646E, 0x79622D36, 0x6B206574)     # "expand 16-byte k"


def _key_words(key: bytes) -> list:
    """Words 0-11: the constant and the key; a 16-byte key goes in twice, after "expand
    16-byte k" (as Salsa20's section 9)."""
    if len(key) == 32:
        return list(SIGMA) + _words(key)
    if len(key) == 16:
        return list(TAU) + _words(key) * 2
    raise ValueError("ChaCha takes a 16- or 32-byte key")


def chacha_block(key: bytes, counter: int, nonce: bytes, n: int = 20) -> bytes:
    """The paper's block: a 16- or 32-byte key, a 64-bit counter, an 8-byte nonce, n rounds."""
    if len(nonce) != 8 or not 0 <= counter < 1 << 64:
        raise ValueError("ChaCha block: 8-byte nonce, 64-bit counter")
    st = _key_words(key) + [counter & MASK32, counter >> 32] + _words(nonce)
    x = rounds(st, n)
    return struct.pack("<16I", *[(a + b) & MASK32 for a, b in zip(x, st)])


def chacha(key: bytes, counter: int, nonce: bytes, data: bytes, n: int = 20) -> bytes:
    """The paper's cipher (ChaCha8, ChaCha12, ChaCha20; the layout of chacha20_original)."""
    return _xor(data, lambda c: chacha_block(key, c, nonce, n), counter, 1 << 64)


def chacha_ietf(key: bytes, counter: int, nonce: bytes, data: bytes, n: int = 20) -> bytes:
    """RFC 8439's layout (32-bit counter, 12-byte nonce) at n rounds: RustCrypto's ChaCha8
    and ChaCha12."""
    if len(nonce) != 12:
        raise ValueError("12-byte nonce")
    st0 = _state(key, [0] + _words(nonce))

    def block(c):
        st = st0[:12] + [c] + st0[13:]
        x = rounds(st, n)
        return struct.pack("<16I", *[(a + b) & MASK32 for a, b in zip(x, st)])
    return _xor(data, block, counter, 1 << 32)


DRG_NONCE = b"LibsodiumDRG"
DRG_MAX = 1 << 38     # libsodium's randombytes_BYTES_MAX: 2^32 blocks


def random_deterministic(seed: bytes, size: int) -> bytes:
    """libsodium's randombytes_buf_deterministic: the ChaCha20 (RFC 8439) key stream from
    counter 0 under the 32-byte seed and the nonce "LibsodiumDRG"."""
    if len(seed) != 32 or not 0 <= size <= DRG_MAX:
        raise ValueError("a 32-byte seed and at most 2^38 bytes")
    return chacha20(seed, 0, DRG_NONCE, bytes(size))


P1305 = (1 << 130) - 5


def poly1305(key: bytes, msg: bytes) -> bytes:
    """RFC 8439 2.5: the one-time authenticator; key = r (clamped here) || s."""
    if len(key) != 32:
        raise ValueError("Poly1305 key must be 32 bytes")
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:], "little")
    a = 0
    for i in range(0, len(msg), 16):
        n = int.from_bytes(msg[i:i + 16] + b"\x01", "little")
        a = (a + n) * r % P1305
    return ((a + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def poly1305_key_gen(key: bytes, nonce: bytes) -> bytes:
    """RFC 8439 2.6: the first 32 bytes of block 0."""
    return chacha20_block(key, 0, nonce)[:32]


def _pad16(b: bytes) -> bytes:
    return b"\0" * (-len(b) % 16)


def _aead_mac(otk: bytes, aad: bytes, ct: bytes) -> bytes:
    """RFC 8439 2.8: Poly1305 over aad, pad, ct, pad, len(aad) and len(ct) as u64 LE."""
    return poly1305(otk, aad + _pad16(aad) + ct + _pad16(ct) + struct.pack("<QQ", len(aad), len(ct)))


def aead_chacha20_poly1305_seal(key: bytes, nonce: bytes, aad: bytes, pt: bytes):
    """RFC 8439 2.8: (ciphertext, tag); the cipher starts at counter 1."""
    ct = chacha20(key, 1, nonce, pt)
    return ct, _aead_mac(poly1305_key_gen(key, nonce), aad, ct)


def aead_chacha20_poly1305_open(key: bytes, nonce: bytes, aad: bytes, ct: bytes, tag: bytes):
    """The plaintext, or None when the tag does not match (no plaintext is released)."""
    if _aead_mac(poly1305_key_gen(key, nonce), aad, ct) != tag:
        return None
    return chacha20(key, 1, nonce, ct)


def aead_xchacha20_poly1305_seal(key: bytes, nonce24: bytes, aad: bytes, pt: bytes):
    """draft-irtf-cfrg-xchacha-03 2.3.1: the RFC 8439 AEAD under the HChaCha20 subkey."""
    if len(nonce24) != 24:
        raise ValueError("XChaCha20-Poly1305 takes a 24-byte nonce")
    return aead_chacha20_poly1305_seal(hchacha20(key, nonce24[:16]), b"\0" * 4 + nonce24[16:], aad, pt)


def aead_xchacha20_poly1305_open(key: bytes, nonce24: bytes, aad: bytes, ct: bytes, tag: bytes):
    if len(nonce24) != 24:
        raise ValueError("XChaCha20-Poly1305 takes a 24-byte nonce")
    return aead_chacha20_poly1305_open(hchacha20(key, nonce24[:16]), b"\0" * 4 + nonce24[16:], aad, ct, tag)


# ---- AES (FIPS 197-upd1) ----

def xtime(b: int) -> int:
    """Multiplication by x in GF(2^8) modulo x^8 + x^4 + x^3 + x + 1 (section 4.2)."""
    b <<= 1
    return (b ^ 0x11B) if b & 0x100 else b


def gmul(a: int, b: int) -> int:
    """Multiplication in GF(2^8) (section 4.2), shift and add."""
    p = 0
    while b:
        if b & 1:
            p ^= a
        a, b = xtime(a), b >> 1
    return p


def _ginv(b: int) -> int:
    """The multiplicative inverse, b^254; 0 maps to 0 (section 5.1.1)."""
    r = 1
    for _ in range(254):
        r = gmul(r, b)
    return r if b else 0


def _sbox_entry(b: int) -> int:
    """Section 5.1.1: the inverse, then the affine map v ^ v<<<1 ^ v<<<2 ^ v<<<3 ^ v<<<4 ^ 0x63."""
    v = _ginv(b)
    rot = lambda x, n: ((x << n) | (x >> (8 - n))) & 0xFF
    return v ^ rot(v, 1) ^ rot(v, 2) ^ rot(v, 3) ^ rot(v, 4) ^ 0x63


SBOX = tuple(_sbox_entry(b) for b in range(256))
INV_SBOX = tuple(SBOX.index(b) for b in range(256))


def _word(b: bytes) -> int:
    return int.from_bytes(b, "big")


def _sub_word(w: int) -> int:
    return _word(bytes(SBOX[x] for x in w.to_bytes(4, "big")))


def _rot_word(w: int) -> int:
    return ((w << 8) | (w >> 24)) & MASK32


def key_expansion(key: bytes) -> list:
    """Section 5.2, Algorithm 2: the 4*(Nr+1) words w[i], big-endian as the document writes them."""
    if len(key) not in (16, 24, 32):
        raise ValueError("AES key must be 16, 24 or 32 bytes")
    nk = len(key) // 4
    nr = nk + 6
    w = [_word(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = w[i - 1]
        if i % nk == 0:
            t = _sub_word(_rot_word(t)) ^ (rcon << 24)
            rcon = xtime(rcon)
        elif nk > 6 and i % nk == 4:
            t = _sub_word(t)
        w.append(w[i - nk] ^ t)
    return w


# The state holds the 16 bytes in input order: byte r + 4c is row r, column c (section 3.4).

def _add_round_key(s: list, w: list, rnd: int) -> None:
    for c in range(4):
        k = w[4 * rnd + c].to_bytes(4, "big")
        for r in range(4):
            s[r + 4 * c] ^= k[r]


def _shift_rows(s: list, inv: bool = False) -> list:
    """Section 5.1.2: row r rotates left by r columns (right when decrypting, 5.3.1)."""
    sign = -1 if inv else 1
    return [s[r + 4 * ((c + sign * r) % 4)] for c in range(4) for r in range(4)]


def _mix_columns(s: list, m) -> list:
    out = [0] * 16
    for c in range(4):
        col = s[4 * c:4 * c + 4]
        for r in range(4):
            out[r + 4 * c] = (gmul(m[0], col[r]) ^ gmul(m[1], col[(r + 1) % 4])
                              ^ gmul(m[2], col[(r + 2) % 4]) ^ gmul(m[3], col[(r + 3) % 4]))
    return out


MIX = (2, 3, 1, 1)            # section 5.1.3
INV_MIX = (14, 11, 13, 9)     # section 5.3.3


def cipher(block: bytes, w: list) -> bytes:
    """Section 5.1, Algorithm 1."""
    if len(block) != 16:
        raise ValueError("AES block must be 16 bytes")
    nr = len(w) // 4 - 1
    s = list(block)
    _add_round_key(s, w, 0)
    for rnd in range(1, nr + 1):
        s = _shift_rows([SBOX[b] for b in s])
        if rnd != nr:
            s = _mix_columns(s, MIX)
        _add_round_key(s, w, rnd)
    return bytes(s)


def inv_cipher(block: bytes, w: list) -> bytes:
    """Section 5.3, Algorithm 3."""
    if len(block) != 16:
        raise ValueError("AES block must be 16 bytes")
    nr = len(w) // 4 - 1
    s = list(block)
    _add_round_key(s, w, nr)
    for rnd in range(nr - 1, -1, -1):
        s = [INV_SBOX[b] for b in _shift_rows(s, inv=True)]
        _add_round_key(s, w, rnd)
        if rnd != 0:
            s = _mix_columns(s, INV_MIX)
    return bytes(s)


def aes_encrypt_block(key: bytes, block: bytes) -> bytes:
    return cipher(block, key_expansion(key))


def aes_decrypt_block(key: bytes, block: bytes) -> bytes:
    return inv_cipher(block, key_expansion(key))


# ---- CTR (SP 800-38A) ----

def inc_m(block: bytes, m: int) -> bytes:
    """Appendix B.1: the standard incrementing function on the m low bits, modulo 2^m."""
    x = int.from_bytes(block, "big")
    low = (x + 1) & ((1 << m) - 1)
    return ((x >> m << m) | low).to_bytes(len(block), "big")


def aes_ctr(key: bytes, counter: bytes, data: bytes, m: int = 128) -> bytes:
    """Section 6.5: data XOR the cipher of counter, inc(counter), ...; refuses a message long
    enough to repeat a counter block (more than 2^m blocks)."""
    if len(counter) != 16 or not 1 <= m <= 128:
        raise ValueError("CTR: 16-byte initial counter block, 1 <= m <= 128")
    nblocks = (len(data) + 15) // 16
    if nblocks > 1 << m:
        raise ValueError("CTR: the counter blocks would repeat")
    w = key_expansion(key)
    out = bytearray()
    for j in range(nblocks):
        ks = cipher(counter, w)
        out += bytes(a ^ b for a, b in zip(data[16 * j:16 * j + 16], ks))
        counter = inc_m(counter, m)
    return bytes(out)


# ---- GCM (SP 800-38D) ----

GCM_R = 0xE1 << 120


def gf128_mul(x: int, y: int) -> int:
    """Section 6.3, Algorithm 1; a block is an integer whose top bit is the document's bit 0."""
    z, v = 0, y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        v = (v >> 1) ^ GCM_R if v & 1 else v >> 1
    return z


def ghash(h: bytes, x: bytes) -> bytes:
    """Section 6.4, Algorithm 2; x is a whole number of blocks."""
    if len(x) % 16:
        raise ValueError("GHASH input must be whole blocks")
    hi, y = _word(h), 0
    for i in range(0, len(x), 16):
        y = gf128_mul(y ^ _word(x[i:i + 16]), hi)
    return y.to_bytes(16, "big")


def _gctr(w: list, icb: bytes, x: bytes) -> bytes:
    """Section 6.5, Algorithm 3: CTR with inc32."""
    out = bytearray()
    cb = icb
    for i in range(0, len(x), 16):
        out += bytes(a ^ b for a, b in zip(x[i:i + 16], cipher(cb, w)))
        cb = inc_m(cb, 32)
    return bytes(out)


def _gcm_j0(h: bytes, iv: bytes) -> bytes:
    """Algorithm 4 step 2: IV || 0^31 || 1 for a 96-bit IV, otherwise GHASH of the padded IV
    and its 64-bit length."""
    if len(iv) == 12:
        return iv + b"\x00\x00\x00\x01"
    return ghash(h, iv + _pad16(iv) + bytes(8) + struct.pack(">Q", 8 * len(iv)))


# SP 800-38D section 5.2.1.1, in bytes: the plaintext (and so the ciphertext) at most
# 2^39 - 256 bits, the AAD and the IV at most 2^64 - 1 bits (audit A37: C6's kernels are
# checked against this oracle, which must refuse what GCM does not define)
GCM_MAX_TEXT = (1 << 36) - 32
GCM_MAX_AAD = GCM_MAX_IV = (1 << 61) - 1


def _gcm_lengths(iv, aad, text) -> None:
    if len(text) > GCM_MAX_TEXT:
        raise ValueError(f"GCM: the text is at most 2^36 - 32 bytes (SP 800-38D 5.2.1.1), not {len(text)}")
    if len(aad) > GCM_MAX_AAD:
        raise ValueError(f"GCM: the AAD is at most 2^61 - 1 bytes, not {len(aad)}")
    if len(iv) > GCM_MAX_IV:
        raise ValueError(f"GCM: the IV is at most 2^61 - 1 bytes, not {len(iv)}")


def _gcm_setup(key: bytes, iv: bytes, tag_len: int):
    if not iv:
        raise ValueError("GCM: the IV must not be empty")
    if tag_len not in (4, 8, 12, 13, 14, 15, 16):
        raise ValueError("GCM: the tag is 4, 8 or 12-16 bytes (section 5.2.1.2)")
    w = key_expansion(key)
    h = cipher(bytes(16), w)
    return w, h, _gcm_j0(h, iv)


def _gcm_tag(w, h, j0, aad, ct, tag_len):
    s = ghash(h, aad + _pad16(aad) + ct + _pad16(ct) + struct.pack(">QQ", 8 * len(aad), 8 * len(ct)))
    return _gctr(w, j0, s)[:tag_len]


def aes_gcm_seal(key: bytes, iv: bytes, aad: bytes, pt: bytes, tag_len: int = 16):
    """Section 7.1, Algorithm 4: (ciphertext, tag)."""
    _gcm_lengths(iv, aad, pt)
    w, h, j0 = _gcm_setup(key, iv, tag_len)
    ct = _gctr(w, inc_m(j0, 32), pt)
    return ct, _gcm_tag(w, h, j0, aad, ct, tag_len)


def aes_gcm_open(key: bytes, iv: bytes, aad: bytes, ct: bytes, tag: bytes):
    """Section 7.2, Algorithm 5: the plaintext, or None when the tag does not match."""
    _gcm_lengths(iv, aad, ct)
    w, h, j0 = _gcm_setup(key, iv, len(tag))
    if _gcm_tag(w, h, j0, aad, ct, len(tag)) != tag:
        return None
    return _gctr(w, inc_m(j0, 32), ct)


# ---- XTS (IEEE Std 1619-2007, approved by SP 800-38E) ----
# IEEE 1619 is not freely available and was not read here: this follows its algorithm as
# SP 800-38E names it (sections 5.3-5.4: XEX with ciphertext stealing), and CAVP's XTSGen
# vectors are the check.

XTS_MAX_BLOCKS = 1 << 20      # SP 800-38E: a data unit is at most 2^20 blocks


def xts_mul_alpha(t: bytes) -> bytes:
    """Multiplication by alpha in GF(2^128) mod x^128 + x^7 + x^2 + x + 1, the 16 bytes read
    as a little-endian integer (IEEE 1619 section 5.2)."""
    x = int.from_bytes(t, "little") << 1
    if x >> 128:
        x = (x ^ 0x87) & ((1 << 128) - 1)
    return x.to_bytes(16, "little")


def xts_tweak(data_unit: int) -> bytes:
    """The tweak value of a data unit sequence number: 16 bytes, little-endian."""
    return data_unit.to_bytes(16, "little")


def _xts_setup(key: bytes, tweak: bytes, n: int):
    if len(key) not in (32, 64):
        raise ValueError("XTS-AES key must be 32 or 64 bytes (two AES-128 or AES-256 keys)")
    if key[:len(key) // 2] == key[len(key) // 2:]:
        raise ValueError("XTS: the two key halves must differ (FIPS 140-3 IG C.I)")
    if len(tweak) != 16 or n < 16 or (n + 15) // 16 > XTS_MAX_BLOCKS:
        raise ValueError("XTS: 16-byte tweak, data unit of 16 bytes to 2^20 blocks")
    w1 = key_expansion(key[:len(key) // 2])
    t = cipher(tweak, key_expansion(key[len(key) // 2:]))
    return w1, t


def _xex(f, w, t: bytes, b: bytes) -> bytes:
    return bytes(a ^ c for a, c in zip(f(bytes(a ^ c for a, c in zip(b, t)), w), t))


def xts_encrypt(key: bytes, tweak: bytes, pt: bytes) -> bytes:
    """IEEE 1619 5.3: XEX on every whole block; a partial last block takes the head of the
    previous block's ciphertext, and the previous block is re-encrypted as its tail."""
    w, t = _xts_setup(key, tweak, len(pt))
    m, r = divmod(len(pt), 16)
    out = bytearray()
    for j in range(m):
        out += _xex(cipher, w, t, pt[16 * j:16 * j + 16])
        t = xts_mul_alpha(t)
    if r:
        cc = bytes(out[-16:])
        pp = pt[16 * m:] + cc[r:]
        out[-16:] = _xex(cipher, w, t, pp)
        out += cc[:r]
    return bytes(out)


def xts_decrypt(key: bytes, tweak: bytes, ct: bytes) -> bytes:
    """IEEE 1619 5.4: with a partial last block, the last whole block is decrypted with the
    next tweak, and the block it rebuilds with the current one."""
    w, t = _xts_setup(key, tweak, len(ct))
    m, r = divmod(len(ct), 16)
    out = bytearray()
    for j in range(m - (1 if r else 0)):
        out += _xex(inv_cipher, w, t, ct[16 * j:16 * j + 16])
        t = xts_mul_alpha(t)
    if r:
        pp = _xex(inv_cipher, w, xts_mul_alpha(t), ct[16 * (m - 1):16 * m])
        cc = ct[16 * m:] + pp[r:]
        out += _xex(inv_cipher, w, t, cc)
        out += pp[:r]
    return bytes(out)


# ---- BLAKE3 (the BLAKE3 specification, section 2) ----
# The tree is built by recursion from section 2.1's rule, not incrementally as the
# implementations do (section 5.1), so the oracle and the kernels share no structure.

B3_IV = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
         0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)          # table 1
B3_PERM = (2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8)  # table 2
CHUNK_START, CHUNK_END, PARENT, ROOT = 1 << 0, 1 << 1, 1 << 2, 1 << 3   # table 3
KEYED_HASH, DERIVE_KEY_CONTEXT, DERIVE_KEY_MATERIAL = 1 << 4, 1 << 5, 1 << 6
B3_CHUNK, B3_BLOCK = 1024, 64


def rotr32(x: int, n: int) -> int:
    return ((x >> n) | (x << (32 - n))) & MASK32


def b3_g(v: list, a: int, b: int, c: int, d: int, mx: int, my: int) -> None:
    """Section 2.2: the quarter round G, right rotations by 16, 12, 8, 7."""
    v[a] = (v[a] + v[b] + mx) & MASK32; v[d] = rotr32(v[d] ^ v[a], 16)
    v[c] = (v[c] + v[d]) & MASK32;      v[b] = rotr32(v[b] ^ v[c], 12)
    v[a] = (v[a] + v[b] + my) & MASK32; v[d] = rotr32(v[d] ^ v[a], 8)
    v[c] = (v[c] + v[d]) & MASK32;      v[b] = rotr32(v[b] ^ v[c], 7)


def b3_compress(h: list, m: list, t: int, b: int, d: int) -> list:
    """Section 2.2: the 16 output words (the first 8 are the truncated output)."""
    v = list(h) + list(B3_IV[:4]) + [t & MASK32, (t >> 32) & MASK32, b, d]
    m = list(m)
    for rnd in range(7):
        b3_g(v, 0, 4, 8, 12, m[0], m[1]);   b3_g(v, 1, 5, 9, 13, m[2], m[3])
        b3_g(v, 2, 6, 10, 14, m[4], m[5]);  b3_g(v, 3, 7, 11, 15, m[6], m[7])
        b3_g(v, 0, 5, 10, 15, m[8], m[9]);  b3_g(v, 1, 6, 11, 12, m[10], m[11])
        b3_g(v, 2, 7, 8, 13, m[12], m[13]); b3_g(v, 3, 4, 9, 14, m[14], m[15])
        if rnd != 6:
            m = [m[B3_PERM[i]] for i in range(16)]
    return [v[i] ^ v[i + 8] for i in range(8)] + [v[i + 8] ^ h[i] for i in range(8)]


class _B3Node:
    """The inputs of a node's last compression; the chaining value, or the root output."""

    def __init__(self, h, m, t, b, d):
        self.h, self.m, self.t, self.b, self.d = h, m, t, b, d

    def cv(self) -> list:
        return b3_compress(self.h, self.m, self.t, self.b, self.d)[:8]

    def root_output(self, out_len: int) -> bytes:
        """Section 2.6: the root compression repeated with t = 0, 1, ..., full 16 words each."""
        out = bytearray()
        t = 0
        while len(out) < out_len:
            out += struct.pack("<16I", *b3_compress(self.h, self.m, t, self.b, self.d | ROOT))
            t += 1
        return bytes(out[:out_len])


def _b3_chunk(k: list, chunk: bytes, index: int, flags: int) -> _B3Node:
    """Section 2.4; an empty chunk (only for an empty input) is one empty block."""
    blocks = [chunk[i:i + B3_BLOCK] for i in range(0, len(chunk), B3_BLOCK)] or [b""]
    h = list(k)
    for j, blk in enumerate(blocks):
        d = flags | (CHUNK_START if j == 0 else 0) | (CHUNK_END if j == len(blocks) - 1 else 0)
        m = list(struct.unpack("<16I", blk + bytes(B3_BLOCK - len(blk))))
        if j == len(blocks) - 1:
            return _B3Node(h, m, index, len(blk), d)
        h = b3_compress(h, m, index, len(blk), d)[:8]


def _b3_tree(k: list, data: bytes, index: int, flags: int) -> _B3Node:
    """Section 2.1: a left subtree of 2^(10 + floor(log2((n - 1) / 1024))) bytes; section 2.5."""
    n = len(data)
    if n <= B3_CHUNK:
        return _b3_chunk(k, data, index, flags)
    left = B3_CHUNK << (((n - 1) // B3_CHUNK).bit_length() - 1)
    lcv = _b3_tree(k, data[:left], index, flags).cv()
    rcv = _b3_tree(k, data[left:], index + left // B3_CHUNK, flags).cv()
    return _B3Node(list(k), lcv + rcv, 0, B3_BLOCK, flags | PARENT)


def blake3(data: bytes, out_len: int = 32) -> bytes:
    """Section 2.3, the hash mode."""
    return _b3_tree(list(B3_IV), data, 0, 0).root_output(out_len)


def blake3_keyed(key: bytes, data: bytes, out_len: int = 32) -> bytes:
    """Section 2.3, keyed_hash: the key words from the 32-byte key, little-endian."""
    if len(key) != 32:
        raise ValueError("BLAKE3 keyed_hash takes a 32-byte key")
    return _b3_tree(list(struct.unpack("<8I", key)), data, 0, KEYED_HASH).root_output(out_len)


def blake3_derive_key(context: bytes, material: bytes, out_len: int = 32) -> bytes:
    """Section 2.3, derive_key: the context hashed under DERIVE_KEY_CONTEXT gives the key words
    for hashing the material under DERIVE_KEY_MATERIAL."""
    ck = _b3_tree(list(B3_IV), context, 0, DERIVE_KEY_CONTEXT).root_output(32)
    return _b3_tree(list(struct.unpack("<8I", ck)), material, 0, DERIVE_KEY_MATERIAL).root_output(out_len)


# ---- AEGIS-128L and AEGIS-256 (draft-irtf-cfrg-aegis-aead-18, sections 2-4) ----

AEGIS_C0 = bytes.fromhex("000101020305080d1522375990e97962")
AEGIS_C1 = bytes.fromhex("db3d18556dc22ff12011314273b528dd")


def _bxor(*bs: bytes) -> bytes:
    out = bytes(len(bs[0]))
    for b in bs:
        out = bytes(x ^ y for x, y in zip(out, b))
    return out


def _band(a: bytes, b: bytes) -> bytes:
    return bytes(x & y for x, y in zip(a, b))


def aes_round(block: bytes, rk: bytes) -> bytes:
    """Section 2's AESRound: SubBytes, ShiftRows, MixColumns, then XOR with the round key
    (one middle round of FIPS 197's cipher)."""
    s = _mix_columns(_shift_rows([SBOX[b] for b in block]), MIX)
    return bytes(x ^ y for x, y in zip(s, rk))


def _zero_pad(b: bytes, n: int) -> bytes:
    return b + bytes(-len(b) % n)


def _aegis_lengths(ad: bytes, msg_len: int) -> bytes:
    return struct.pack("<QQ", 8 * len(ad), 8 * msg_len)


class _Aegis128L:
    """Section 3: eight AES blocks; 256-bit input blocks."""
    RATE, KEY, NONCE = 32, 16, 16

    def __init__(self, key: bytes, nonce: bytes):
        kn = _bxor(key, nonce)
        self.s = [kn, AEGIS_C1, AEGIS_C0, AEGIS_C1, kn,
                  _bxor(key, AEGIS_C0), _bxor(key, AEGIS_C1), _bxor(key, AEGIS_C0)]
        for _ in range(10):
            self.update(nonce, key)

    def update(self, m0: bytes, m1: bytes) -> None:
        """Section 3.3."""
        s = self.s
        self.s = [aes_round(s[7], _bxor(s[0], m0)), aes_round(s[0], s[1]), aes_round(s[1], s[2]),
                  aes_round(s[2], s[3]), aes_round(s[3], _bxor(s[4], m1)), aes_round(s[4], s[5]),
                  aes_round(s[5], s[6]), aes_round(s[6], s[7])]

    def absorb(self, a: bytes) -> None:
        self.update(a[:16], a[16:])

    def _z(self) -> bytes:
        s = self.s
        return _bxor(s[1], s[6], _band(s[2], s[3])) + _bxor(s[2], s[5], _band(s[6], s[7]))

    def enc(self, x: bytes) -> bytes:
        """Section 3.6."""
        c = _bxor(x, self._z())
        self.update(x[:16], x[16:])
        return c

    def dec(self, c: bytes) -> bytes:
        """Section 3.7."""
        x = _bxor(c, self._z())
        self.update(x[:16], x[16:])
        return x

    def dec_partial(self, cn: bytes) -> bytes:
        """Section 3.8: the tail is zero-padded, decrypted, truncated, and the truncated
        plaintext (zero-padded again) is what updates the state."""
        xn = _bxor(_zero_pad(cn, 32), self._z())[:len(cn)]
        v = _zero_pad(xn, 32)
        self.update(v[:16], v[16:])
        return xn

    def finalize(self, ad: bytes, msg_len: int, tag_len: int) -> bytes:
        """Section 3.9."""
        t = _bxor(self.s[2], _aegis_lengths(ad, msg_len))
        for _ in range(7):
            self.update(t, t)
        s = self.s
        if tag_len == 16:
            return _bxor(*s[0:7])
        return _bxor(*s[0:4]) + _bxor(*s[4:8])


class _Aegis256:
    """Section 4: six AES blocks; 128-bit input blocks."""
    RATE, KEY, NONCE = 16, 32, 32

    def __init__(self, key: bytes, nonce: bytes):
        k0, k1, n0, n1 = key[:16], key[16:], nonce[:16], nonce[16:]
        self.s = [_bxor(k0, n0), _bxor(k1, n1), AEGIS_C1, AEGIS_C0, _bxor(k0, AEGIS_C0), _bxor(k1, AEGIS_C1)]
        for _ in range(4):
            for m in (k0, k1, _bxor(k0, n0), _bxor(k1, n1)):
                self.update(m)

    def update(self, m: bytes) -> None:
        """Section 4.3."""
        s = self.s
        self.s = [aes_round(s[5], _bxor(s[0], m))] + [aes_round(s[i - 1], s[i]) for i in range(1, 6)]

    def absorb(self, a: bytes) -> None:
        self.update(a)

    def _z(self) -> bytes:
        s = self.s
        return _bxor(s[1], s[4], s[5], _band(s[2], s[3]))

    def enc(self, x: bytes) -> bytes:
        """Section 4.6: z is taken before the update."""
        z = self._z()
        self.update(x)
        return _bxor(x, z)

    def dec(self, c: bytes) -> bytes:
        x = _bxor(c, self._z())
        self.update(x)
        return x

    def dec_partial(self, cn: bytes) -> bytes:
        xn = _bxor(_zero_pad(cn, 16), self._z())[:len(cn)]
        self.update(_zero_pad(xn, 16))
        return xn

    def finalize(self, ad: bytes, msg_len: int, tag_len: int) -> bytes:
        """Section 4.9."""
        t = _bxor(self.s[3], _aegis_lengths(ad, msg_len))
        for _ in range(7):
            self.update(t)
        s = self.s
        if tag_len == 16:
            return _bxor(*s[0:6])
        return _bxor(*s[0:3]) + _bxor(*s[3:6])


def _aegis_state(cls, key: bytes, nonce: bytes, tag_len: int):
    if len(key) != cls.KEY or len(nonce) != cls.NONCE:
        raise ValueError("AEGIS: %d-byte key and nonce" % cls.KEY)
    if tag_len not in (16, 32):
        raise ValueError("AEGIS: the tag is 16 or 32 bytes")
    return cls(key, nonce)


def _aegis_seal(cls, key, nonce, ad, msg, tag_len):
    """Sections 3.1 / 4.1."""
    st = _aegis_state(cls, key, nonce, tag_len)
    r = cls.RATE
    for i in range(0, len(ad), r):
        st.absorb(_zero_pad(ad[i:i + r], r))
    ct = b"".join(st.enc(_zero_pad(msg[i:i + r], r)) for i in range(0, len(msg), r))
    return ct[:len(msg)], st.finalize(ad, len(msg), tag_len)


def _aegis_open(cls, key, nonce, ad, ct, tag):
    """Sections 3.2 / 4.2. Whole blocks go through Dec and the tail through DecPartial;
    draft -18's 4.2 writes Split(ZeroPad(ct, 128), 128), which would also put the tail through
    Dec, against 3.2's Split(ct, 256) and the vectors: this follows 3.2."""
    st = _aegis_state(cls, key, nonce, len(tag))
    r = cls.RATE
    for i in range(0, len(ad), r):
        st.absorb(_zero_pad(ad[i:i + r], r))
    whole = len(ct) - len(ct) % r
    msg = b"".join(st.dec(ct[i:i + r]) for i in range(0, whole, r))
    if whole < len(ct):
        msg += st.dec_partial(ct[whole:])
    if st.finalize(ad, len(msg), len(tag)) != tag:
        return None
    return msg


def aegis128l_seal(key: bytes, nonce: bytes, ad: bytes, msg: bytes, tag_len: int = 16):
    return _aegis_seal(_Aegis128L, key, nonce, ad, msg, tag_len)


def aegis128l_open(key: bytes, nonce: bytes, ad: bytes, ct: bytes, tag: bytes):
    """The plaintext, or None when the tag does not match (no plaintext is released)."""
    return _aegis_open(_Aegis128L, key, nonce, ad, ct, tag)


def aegis256_seal(key: bytes, nonce: bytes, ad: bytes, msg: bytes, tag_len: int = 16):
    return _aegis_seal(_Aegis256, key, nonce, ad, msg, tag_len)


def aegis256_open(key: bytes, nonce: bytes, ad: bytes, ct: bytes, tag: bytes):
    return _aegis_open(_Aegis256, key, nonce, ad, ct, tag)


# ---- Salsa20, HSalsa20, XSalsa20, XSalsa20-Poly1305 (Salsa20 specification; NaCl) ----
# The specification's functions as it defines them, on lists of 16 words: quarterround (3),
# rowround (4), columnround (5), doubleround (6), the hash (8), the expansion (9). Salsa20/12
# and Salsa20/8 run 6 and 4 doublerounds (eSTREAM's reduced versions, libsodium's
# crypto_stream_salsa2012 and _salsa208).

def salsa_quarterround(y0: int, y1: int, y2: int, y3: int) -> tuple:
    z1 = y1 ^ rotl32((y0 + y3) & MASK32, 7)
    z2 = y2 ^ rotl32((z1 + y0) & MASK32, 9)
    z3 = y3 ^ rotl32((z2 + z1) & MASK32, 13)
    z0 = y0 ^ rotl32((z3 + z2) & MASK32, 18)
    return z0, z1, z2, z3


def salsa_rowround(y: list) -> list:
    z = [0] * 16
    z[0], z[1], z[2], z[3] = salsa_quarterround(y[0], y[1], y[2], y[3])
    z[5], z[6], z[7], z[4] = salsa_quarterround(y[5], y[6], y[7], y[4])
    z[10], z[11], z[8], z[9] = salsa_quarterround(y[10], y[11], y[8], y[9])
    z[15], z[12], z[13], z[14] = salsa_quarterround(y[15], y[12], y[13], y[14])
    return z


def salsa_columnround(x: list) -> list:
    y = [0] * 16
    y[0], y[4], y[8], y[12] = salsa_quarterround(x[0], x[4], x[8], x[12])
    y[5], y[9], y[13], y[1] = salsa_quarterround(x[5], x[9], x[13], x[1])
    y[10], y[14], y[2], y[6] = salsa_quarterround(x[10], x[14], x[2], x[6])
    y[15], y[3], y[7], y[11] = salsa_quarterround(x[15], x[3], x[7], x[11])
    return y


def salsa_doubleround(x: list) -> list:
    return salsa_rowround(salsa_columnround(x))


def _salsa_rounds(x: list, n: int) -> list:
    if n not in (8, 12, 20):
        raise ValueError("Salsa20 takes 8, 12 or 20 rounds")
    z = list(x)
    for _ in range(n // 2):
        z = salsa_doubleround(z)
    return z


def salsa20_hash(b: bytes, n: int = 20) -> bytes:
    """Section 8: Salsa20(x) = x + doubleround^10(x), word by word, little-endian."""
    if len(b) != 64:
        raise ValueError("the Salsa20 hash takes 64 bytes")
    x = _words(b)
    return struct.pack("<16I", *[(a + c) & MASK32 for a, c in zip(_salsa_rounds(x, n), x)])


def _salsa_input(key: bytes, n16: bytes) -> list:
    """Section 9's input: (sigma0, k0, sigma1, n, sigma2, k1, sigma3), or tau and k twice."""
    if len(n16) != 16:
        raise ValueError("16 bytes of nonce and counter")
    if len(key) == 32:
        c, k0, k1 = SIGMA, _words(key[:16]), _words(key[16:])
    elif len(key) == 16:
        c, k0, k1 = TAU, _words(key), _words(key)
    else:
        raise ValueError("Salsa20 takes a 16- or 32-byte key")
    return [c[0]] + k0 + [c[1]] + _words(n16) + [c[2]] + k1 + [c[3]]


def salsa20_expand(key: bytes, n16: bytes, n: int = 20) -> bytes:
    """Section 9: Salsa20_k(n)."""
    return salsa20_hash(struct.pack("<16I", *_salsa_input(key, n16)), n)


def salsa20(key: bytes, counter: int, nonce: bytes, data: bytes, n: int = 20) -> bytes:
    """Section 10: data XOR Salsa20_k(v, counter), Salsa20_k(v, counter + 1), ...; v the
    8-byte nonce, the block number a 64-bit little-endian counter. n = 12 and 8 give
    Salsa20/12 and Salsa20/8."""
    if len(nonce) != 8:
        raise ValueError("Salsa20 takes an 8-byte nonce")
    return _xor(data, lambda c: salsa20_expand(key, nonce + struct.pack("<Q", c), n), counter,
                1 << 64)


def hsalsa20(key: bytes, n16: bytes) -> bytes:
    """NaCl section 7 (and its "core_salsa20 vs. core_hsalsa20" check): Salsa20's 20 rounds on
    the expansion input without the final addition, output words 0, 5, 10, 15, 6, 7, 8, 9
    (the diagonal, then the input's nonce positions)."""
    if len(key) != 32:
        raise ValueError("HSalsa20 takes a 32-byte key")
    z = _salsa_rounds(_salsa_input(key, n16), 20)
    return struct.pack("<8I", *[z[i] for i in (0, 5, 10, 15, 6, 7, 8, 9)])


def xsalsa20(key: bytes, nonce24: bytes, data: bytes, counter: int = 0) -> bytes:
    """NaCl section 7: Salsa20 under HSalsa20(k, n[0:16]) with the nonce n[16:24]."""
    if len(nonce24) != 24:
        raise ValueError("XSalsa20 takes a 24-byte nonce")
    return salsa20(hsalsa20(key, nonce24[:16]), counter, nonce24[16:], data)


def secretbox_seal(key: bytes, nonce24: bytes, msg: bytes):
    """NaCl section 9 (crypto_secretbox_xsalsa20poly1305): the XSalsa20 stream's first 32
    bytes are the Poly1305 key, the rest encrypts the message; (ciphertext, tag), the tag over
    the ciphertext alone. NaCl's API pads with 32 zero bytes in and 16 out; libsodium's
    crypto_secretbox_easy writes tag || ciphertext."""
    s = xsalsa20(key, nonce24, bytes(32) + msg)
    return s[32:], poly1305(s[:32], s[32:])


def secretbox_open(key: bytes, nonce24: bytes, ct: bytes, tag: bytes):
    """The message, or None when the tag does not match (no plaintext is released)."""
    if poly1305(xsalsa20(key, nonce24, bytes(32)), ct) != tag:
        return None
    return xsalsa20(key, nonce24, bytes(32) + ct)[32:]


# ---- BLAKE2b and BLAKE2s (RFC 7693) ----
# The RFC's G (3.1), F (3.2) and the hash (3.3), for both widths from one table each: word
# size, rounds, rotations, IV. The parameter block (the BLAKE2 paper's 2.5; the RFC's
# p[0] = 0x0101kknn) carries digest length, key length, fanout 1, depth 1, then the salt in
# h[4..5] and the personalization in h[6..7], zero unless given.

B2_SIGMA = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15),
    (14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3),
    (11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4),
    (7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8),
    (9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13),
    (2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9),
    (12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11),
    (13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10),
    (6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5),
    (10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0),
)   # RFC 7693 2.7

B2B_IV = (0x6A09E667F3BCC908, 0xBB67AE8584CAA73B, 0x3C6EF372FE94F82B, 0xA54FF53A5F1D36F1,
          0x510E527FADE682D1, 0x9B05688C2B3E6C1F, 0x1F83D9ABFB41BD6B, 0x5BE0CD19137E2179)
B2S_IV = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
          0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)


class _B2:
    """One width of BLAKE2 (RFC 7693 2.1): w bits a word, r rounds, rotations R1-R4, a block
    of 16 words, up to half a block of digest and of key."""
    def __init__(self, w, r, rot, iv, code):
        self.w, self.r, self.rot, self.iv, self.code = w, r, rot, iv, code
        self.mask = (1 << w) - 1
        self.bb = 2 * w            # 16 words of w/8 bytes

    def rotr(self, x, n):
        return ((x >> n) | (x << (self.w - n))) & self.mask

    def g(self, v, a, b, c, d, x, y):
        r1, r2, r3, r4 = self.rot
        m = self.mask
        v[a] = (v[a] + v[b] + x) & m; v[d] = self.rotr(v[d] ^ v[a], r1)
        v[c] = (v[c] + v[d]) & m;     v[b] = self.rotr(v[b] ^ v[c], r2)
        v[a] = (v[a] + v[b] + y) & m; v[d] = self.rotr(v[d] ^ v[a], r3)
        v[c] = (v[c] + v[d]) & m;     v[b] = self.rotr(v[b] ^ v[c], r4)

    def f(self, h, block, t, last):
        """3.2: the compression of one block; t the byte counter (2w bits)."""
        m = list(struct.unpack("<16" + self.code, block))
        v = list(h) + list(self.iv)
        v[12] ^= t & self.mask
        v[13] ^= t >> self.w
        if last:
            v[14] ^= self.mask
        for i in range(self.r):
            s = B2_SIGMA[i % 10]
            self.g(v, 0, 4, 8, 12, m[s[0]], m[s[1]])
            self.g(v, 1, 5, 9, 13, m[s[2]], m[s[3]])
            self.g(v, 2, 6, 10, 14, m[s[4]], m[s[5]])
            self.g(v, 3, 7, 11, 15, m[s[6]], m[s[7]])
            self.g(v, 0, 5, 10, 15, m[s[8]], m[s[9]])
            self.g(v, 1, 6, 11, 12, m[s[10]], m[s[11]])
            self.g(v, 2, 7, 8, 13, m[s[12]], m[s[13]])
            self.g(v, 3, 4, 9, 14, m[s[14]], m[s[15]])
        return [h[i] ^ v[i] ^ v[i + 8] for i in range(8)]

    def hash(self, data, nn, key, salt, person):
        half = self.bb // 2
        if not 1 <= nn <= half or len(key) > half:
            raise ValueError("digest 1..%d bytes, key at most %d" % (half, half))
        wb = self.w // 8
        if len(salt) not in (0, 2 * wb) or len(person) not in (0, 2 * wb):
            raise ValueError("salt and personalization are %d bytes" % (2 * wb))
        h = list(self.iv)
        h[0] ^= 0x01010000 ^ (len(key) << 8) ^ nn
        for i, extra in ((4, salt), (6, person)):
            for j in range(len(extra) // wb):
                h[i + j] ^= int.from_bytes(extra[j * wb:(j + 1) * wb], "little")
        d = (key + bytes(self.bb - len(key)) if key else b"") + data
        nblocks = max(1, (len(d) + self.bb - 1) // self.bb)
        for i in range(nblocks - 1):
            h = self.f(h, d[i * self.bb:(i + 1) * self.bb], (i + 1) * self.bb, False)
        tail = d[(nblocks - 1) * self.bb:]
        h = self.f(h, tail + bytes(self.bb - len(tail)), len(d), True)
        return struct.pack("<8" + self.code, *h)[:nn]


_B2B = _B2(64, 12, (32, 24, 16, 63), B2B_IV, "Q")
_B2S = _B2(32, 10, (16, 12, 8, 7), B2S_IV, "I")


def blake2b(data: bytes, out_len: int = 64, key: bytes = b"", salt: bytes = b"",
            person: bytes = b"") -> bytes:
    """RFC 7693: BLAKE2b, 1-64 bytes of digest, a key of up to 64 bytes; salt and
    personalization 16 bytes each (libsodium's crypto_generichash_blake2b_salt_personal)."""
    return _B2B.hash(data, out_len, key, salt, person)


def blake2s(data: bytes, out_len: int = 32, key: bytes = b"", salt: bytes = b"",
            person: bytes = b"") -> bytes:
    """RFC 7693: BLAKE2s, 1-32 bytes of digest, a key of up to 32 bytes; salt and
    personalization 8 bytes each."""
    return _B2S.hash(data, out_len, key, salt, person)
