"""AES-NI primitives (PENDING C5): the AES round instructions and what AES-CTR's counters need.

  aes_enc(s, rk)       x86 aesenc: MixColumns(ShiftRows(SubBytes(s))) XOR rk, one 16-byte block
  aes_enclast(s, rk)   x86 aesenclast: ShiftRows(SubBytes(s)) XOR rk (the last round)
  aes_subword(w)       the S-box on each byte of a u32 (FIPS 197's SubWord; byte order does not
                       matter to it): aeskeygenassist on the word broadcast, lane 0
  vmake64x2(lo, hi)    a 16-byte vector of two u64 lanes (lo at the lower address)
  cpu_aes()            runtime: the CPU has AES-NI, PCLMULQDQ and SSSE3

The state's byte r + 4c is row r, column c, as in FIPS 197 section 3.4 and in the oracle
(nvol/oracle_crypto.py); a round key is its four words written big-endian, as the key schedule
lays them out in memory. They are 16-byte operations: the `aes` ISA (SSSE3, PCLMULQDQ and
AES-NI, nvol/isa.py; AES-GCM needs all three, as libsodium's aes256gcm checks AES-NI and
PCLMULQDQ) is a 128-bit ISA (no VAES on the i5-7400). aarch64 has no `aes` ISA yet: its
ARMv8 crypto lowering (aese, aesmc, and HWCAP_AES for the check) is PENDING C5b.
"""
from __future__ import annotations

from .ir import BOOL, U32, U64, VEC


def _sbox():
    from .oracle_crypto import SBOX
    return SBOX


def _rounds(s, rk, last):
    from .oracle_crypto import MIX, _mix_columns, _shift_rows
    sb = _sbox()
    t = _shift_rows([sb[b] for b in s])
    if not last:
        t = _mix_columns(t, MIX)
    return tuple(x ^ k for x, k in zip(t, rk))


def _per_block(last):
    def f(c, s, rk):
        assert c.nbytes == 16, "aes_enc/aes_enclast: 16-byte vectors only"
        return _rounds(list(s), list(rk), last)
    return f


def _subword(c, w):
    sb = _sbox()
    return int.from_bytes(bytes(sb[b] for b in w.to_bytes(4, "little")), "little")


def _make64x2(c, lo, hi):
    assert c.nbytes == 16, "vmake64x2: 16-byte vectors only"
    return tuple((lo & ((1 << 64) - 1)).to_bytes(8, "little") + (hi & ((1 << 64) - 1)).to_bytes(8, "little"))


def prim_defs(PrimDef):
    return [
        PrimDef("aes_enc", (VEC, VEC), VEC, "one AES round (aesenc): MixColumns(ShiftRows(SubBytes(s))) ^ rk",
                _per_block(False)),
        PrimDef("aes_enclast", (VEC, VEC), VEC, "the last AES round (aesenclast): ShiftRows(SubBytes(s)) ^ rk",
                _per_block(True)),
        PrimDef("aes_subword", (U32,), U32, "the AES S-box on each byte of w (SubWord)", _subword),
        PrimDef("vmake64x2", (U64, U64), VEC, "a 16-byte vector: u64 lane 0 = lo, lane 1 = hi", _make64x2),
        PrimDef("cpu_aes", (), BOOL, "runtime: CPU supports AES-NI, PCLMULQDQ and SSSE3", lambda c: c.cpu.get("aes", True)),
    ]


def isa_lowerings():
    """The `aes` ISA's C and Rust templates (on top of SSE2's)."""
    c = {
        "aes_enc": "_mm_aesenc_si128({0}, {1})",
        "aes_enclast": "_mm_aesenclast_si128({0}, {1})",
        "aes_subword": "((uint32_t)_mm_cvtsi128_si32(_mm_aeskeygenassist_si128("
                       "_mm_shuffle_epi32(_mm_cvtsi32_si128((int){0}), 0), 0)))",
        "vmake64x2": "_mm_set_epi64x((long long){1}, (long long){0})",
    }
    r = {
        "aes_enc": "_mm_aesenc_si128({0}, {1})",
        "aes_enclast": "_mm_aesenclast_si128({0}, {1})",
        "aes_subword": "(_mm_cvtsi128_si32(_mm_aeskeygenassist_si128::<0>("
                       "_mm_shuffle_epi32::<0>(_mm_cvtsi32_si128({0} as i32)))) as u32)",
        "vmake64x2": "_mm_set_epi64x({1} as i64, {0} as i64)",
    }
    return {**{("c", k): v for k, v in c.items()}, **{("rust", k): v for k, v in r.items()}}


SCALAR = {("c", "cpu_aes"): "nvol_cpu_aes()", ("rust", "cpu_aes"): "nvol_cpu_aes()"}


def odin_lowerings():
    return {
        "aes_enc": "transmute(V16)nvol_aesenc(transmute(U64x2){0}, transmute(U64x2){1})",
        "aes_enclast": "transmute(V16)nvol_aesenclast(transmute(U64x2){0}, transmute(U64x2){1})",
        "aes_subword": "intrinsics.simd_extract(transmute(U32x4)nvol_aeskeygenassist("
                       "transmute(U64x2)U32x4({0}), 0), 0)",
        "vmake64x2": "transmute(V16)U64x2{{{0}, {1}}}",
    }


ODIN_FOREIGN = """		@(link_name = "llvm.x86.aesni.aesenc")      nvol_aesenc :: proc(a, b: U64x2) -> U64x2 ---
		@(link_name = "llvm.x86.aesni.aesenclast")  nvol_aesenclast :: proc(a, b: U64x2) -> U64x2 ---
		@(link_name = "llvm.x86.aesni.aeskeygenassist") nvol_aeskeygenassist :: proc(a: U64x2, imm: i8) -> U64x2 ---
"""
