"""Executable specifications of phase C's cryptography (the test oracle).

Like `oracle.py`: the most obvious Python, independent of the IR and of the references
(libsodium, intel-ipsec-mb, BLAKE3), each function written from its document:

- ChaCha20, Poly1305, the AEAD: RFC 8439 (sections 2.1-2.8);
- HChaCha20, XChaCha20, XChaCha20-Poly1305: draft-irtf-cfrg-xchacha-03 (sections 2.2-2.3);
- ChaCha20 with the original 64-bit nonce and 64-bit counter: Bernstein's "ChaCha, a variant
  of Salsa20" (2008) and libsodium's `crypto_stream_chacha20`, which share RFC 8439's block
  function and differ only in the layout of words 12-15.

Nothing here is constant time or fast; it is what the kernels are checked against.
Test vectors: tests/data/crypto/ (tests/test_oracle_crypto.py).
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
