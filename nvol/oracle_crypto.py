"""Executable specifications of phase C's cryptography (the test oracle).

Like `oracle.py`: the most obvious Python, independent of the IR and of the references
(libsodium, intel-ipsec-mb, BLAKE3), each function written from its document:

- ChaCha20, Poly1305, the AEAD: RFC 8439 (sections 2.1-2.8);
- HChaCha20, XChaCha20, XChaCha20-Poly1305: draft-irtf-cfrg-xchacha-03 (sections 2.2-2.3);
- ChaCha20 with the original 64-bit nonce and 64-bit counter: Bernstein's "ChaCha, a variant
  of Salsa20" (2008) and libsodium's `crypto_stream_chacha20`, which share RFC 8439's block
  function and differ only in the layout of words 12-15;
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
test_oracle_blake3.py, test_oracle_aegis.py, test_oracle_wycheproof.py).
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


def rounds(s: list) -> list:
    """20 rounds: 10 times a column round then a diagonal round."""
    x = list(s)
    for _ in range(10):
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
    w, h, j0 = _gcm_setup(key, iv, tag_len)
    ct = _gctr(w, inc_m(j0, 32), pt)
    return ct, _gcm_tag(w, h, j0, aad, ct, tag_len)


def aes_gcm_open(key: bytes, iv: bytes, aad: bytes, ct: bytes, tag: bytes):
    """Section 7.2, Algorithm 5: the plaintext, or None when the tag does not match."""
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
