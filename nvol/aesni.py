"""AES-NI primitives (PENDING C5): the AES round instructions and what AES-CTR's counters need.

  aes_enc(s, rk)       x86 aesenc: MixColumns(ShiftRows(SubBytes(s))) XOR rk, one 16-byte block
  aes_enclast(s, rk)   x86 aesenclast: ShiftRows(SubBytes(s)) XOR rk (the last round)
  aes_dec(s, rk)       x86 aesdec: InvMixColumns(InvSubBytes(InvShiftRows(s))) XOR rk, one
                       round of the equivalent inverse cipher (FIPS 197 5.3.5)
  aes_declast(s, rk)   x86 aesdeclast: InvSubBytes(InvShiftRows(s)) XOR rk
  aes_imc(k)           x86 aesimc: InvMixColumns(k), a round key of the inverse cipher
  aes_subword(w)       the S-box on each byte of a u32 (FIPS 197's SubWord; byte order does not
                       matter to it): aeskeygenassist on the word broadcast, lane 0
  vmake64x2(lo, hi)    a 16-byte vector of two u64 lanes (lo at the lower address)
  clmul_XY(a, b)       pclmulqdq with the immediate 0xXY: the 128-bit carry-less product of
                       a's u64 lane Y and b's u64 lane X (00, 01, 10, 11), for GHASH
  cpu_aes()            runtime: the CPU has AES-NI, PCLMULQDQ and SSSE3

The state's byte r + 4c is row r, column c, as in FIPS 197 section 3.4 and in the oracle
(nvol/oracle_crypto.py); a round key is its four words written big-endian, as the key schedule
lays them out in memory. They are 16-byte operations: the `aes` ISA (SSSE3, PCLMULQDQ and
AES-NI, nvol/isa.py; AES-GCM needs all three, as libsodium's aes256gcm checks AES-NI and
PCLMULQDQ) is a 128-bit ISA (no VAES on the i5-7400).

On aarch64 the same primitives make the `neon_aes` ISA (PENDING C5b): ARMv8's aese is
SubBytes(ShiftRows(s ^ k)), so aes_enc is aese with a zero key, aesmc, then the XOR of rk (and
aes_dec aesd, aesimc, XOR); aes_subword is aese of the word broadcast (ShiftRows moves bytes
between equal columns: nothing), lane 0; clmul_XY is pmull of the two u64 lanes (pmull2 for
11). cpu_aes there is HWCAP_AES and HWCAP_PMULL.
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


def _inv_rounds(s, rk, last):
    from .oracle_crypto import INV_MIX, INV_SBOX, _mix_columns, _shift_rows
    t = [INV_SBOX[b] for b in _shift_rows(s, inv=True)]
    if not last:
        t = _mix_columns(t, INV_MIX)
    return tuple(x ^ k for x, k in zip(t, rk))


def _inv_block(last):
    def f(c, s, rk):
        assert c.nbytes == 16, "aes_dec/aes_declast: 16-byte vectors only"
        return _inv_rounds(list(s), list(rk), last)
    return f


def _imc(c, k):
    from .oracle_crypto import INV_MIX, _mix_columns
    assert c.nbytes == 16, "aes_imc: 16-byte vectors only"
    return tuple(_mix_columns(list(k), INV_MIX))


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


CLMUL = {"clmul_00": 0x00, "clmul_01": 0x01, "clmul_10": 0x10, "clmul_11": 0x11}


def _clmul64(x, y):
    r = 0
    for i in range(64):
        if y >> i & 1:
            r ^= x << i
    return r


def _clmul(imm):
    def f(c, a, b):
        assert c.nbytes == 16, "clmul: 16-byte vectors only"
        i, j = 8 * (imm & 1), 8 * (imm >> 4 & 1)
        x, y = int.from_bytes(bytes(a[i:i + 8]), "little"), int.from_bytes(bytes(b[j:j + 8]), "little")
        return tuple(_clmul64(x, y).to_bytes(16, "little"))
    return f


def prim_defs(PrimDef):
    return [PrimDef(n, (VEC, VEC), VEC, f"pclmulqdq {i:#04x}: the carry-less product of a's u64 lane "
                    f"{i & 1} and b's u64 lane {i >> 4}", _clmul(i)) for n, i in CLMUL.items()] + [
        PrimDef("aes_enc", (VEC, VEC), VEC, "one AES round (aesenc): MixColumns(ShiftRows(SubBytes(s))) ^ rk",
                _per_block(False)),
        PrimDef("aes_enclast", (VEC, VEC), VEC, "the last AES round (aesenclast): ShiftRows(SubBytes(s)) ^ rk",
                _per_block(True)),
        PrimDef("aes_dec", (VEC, VEC), VEC, "one AES inverse round (aesdec): "
                "InvMixColumns(InvSubBytes(InvShiftRows(s))) ^ rk", _inv_block(False)),
        PrimDef("aes_declast", (VEC, VEC), VEC, "the last inverse round (aesdeclast): "
                "InvSubBytes(InvShiftRows(s)) ^ rk", _inv_block(True)),
        PrimDef("aes_imc", (VEC,), VEC, "InvMixColumns of a round key (aesimc)", _imc),
        PrimDef("aes_subword", (U32,), U32, "the AES S-box on each byte of w (SubWord)", _subword),
        PrimDef("vmake64x2", (U64, U64), VEC, "a 16-byte vector: u64 lane 0 = lo, lane 1 = hi", _make64x2),
        PrimDef("cpu_aes", (), BOOL, "runtime: CPU supports AES-NI, PCLMULQDQ and SSSE3", lambda c: c.cpu.get("aes", True)),
    ]


def isa_lowerings():
    """The `aes` ISA's C and Rust templates (on top of SSE2's)."""
    c = {
        "aes_enc": "_mm_aesenc_si128({0}, {1})",
        "aes_enclast": "_mm_aesenclast_si128({0}, {1})",
        "aes_dec": "_mm_aesdec_si128({0}, {1})",
        "aes_declast": "_mm_aesdeclast_si128({0}, {1})",
        "aes_imc": "_mm_aesimc_si128({0})",
        "aes_subword": "((uint32_t)_mm_cvtsi128_si32(_mm_aeskeygenassist_si128("
                       "_mm_shuffle_epi32(_mm_cvtsi32_si128((int){0}), 0), 0)))",
        "vmake64x2": "_mm_set_epi64x((long long){1}, (long long){0})",
        **{n: f"_mm_clmulepi64_si128({{0}}, {{1}}, {i:#04x})" for n, i in CLMUL.items()},
    }
    r = {
        "aes_enc": "_mm_aesenc_si128({0}, {1})",
        "aes_enclast": "_mm_aesenclast_si128({0}, {1})",
        "aes_dec": "_mm_aesdec_si128({0}, {1})",
        "aes_declast": "_mm_aesdeclast_si128({0}, {1})",
        "aes_imc": "_mm_aesimc_si128({0})",
        "aes_subword": "(_mm_cvtsi128_si32(_mm_aeskeygenassist_si128::<0>("
                       "_mm_shuffle_epi32::<0>(_mm_cvtsi32_si128({0} as i32)))) as u32)",
        "vmake64x2": "_mm_set_epi64x({1} as i64, {0} as i64)",
        **{n: f"_mm_clmulepi64_si128::<{i:#04x}>({{0}}, {{1}})" for n, i in CLMUL.items()},
    }
    return {**{("c", k): v for k, v in c.items()}, **{("rust", k): v for k, v in r.items()}}


def neon_lowerings():
    """The `neon_aes` ISA's C and Rust templates (on top of NEON's): ARMv8 AES and PMULL."""
    z = "vdupq_n_u8(0)"
    c = {
        "aes_enc": f"veorq_u8(vaesmcq_u8(vaeseq_u8({{0}}, {z})), {{1}})",
        "aes_enclast": f"veorq_u8(vaeseq_u8({{0}}, {z}), {{1}})",
        "aes_dec": f"veorq_u8(vaesimcq_u8(vaesdq_u8({{0}}, {z})), {{1}})",
        "aes_declast": f"veorq_u8(vaesdq_u8({{0}}, {z}), {{1}})",
        "aes_imc": "vaesimcq_u8({0})",
        "aes_subword": f"vgetq_lane_u32(vreinterpretq_u32_u8(vaeseq_u8(vreinterpretq_u8_u32(vdupq_n_u32({{0}})), {z})), 0)",
        "vmake64x2": "vreinterpretq_u8_u64(vcombine_u64(vcreate_u64({0}), vcreate_u64({1})))",
        "clmul_11": "vreinterpretq_u8_p128(vmull_high_p64(vreinterpretq_p64_u8({0}), vreinterpretq_p64_u8({1})))",
    }
    r = {
        "aes_enc": f"veorq_u8(vaesmcq_u8(vaeseq_u8({{0}}, {z})), {{1}})",
        "aes_enclast": f"veorq_u8(vaeseq_u8({{0}}, {z}), {{1}})",
        "aes_dec": f"veorq_u8(vaesimcq_u8(vaesdq_u8({{0}}, {z})), {{1}})",
        "aes_declast": f"veorq_u8(vaesdq_u8({{0}}, {z}), {{1}})",
        "aes_imc": "vaesimcq_u8({0})",
        "aes_subword": f"vgetq_lane_u32::<0>(vreinterpretq_u32_u8(vaeseq_u8(vreinterpretq_u8_u32(vdupq_n_u32({{0}})), {z})))",
        "vmake64x2": "vreinterpretq_u8_u64(vcombine_u64(vcreate_u64({0}), vcreate_u64({1})))",
        "clmul_11": "vreinterpretq_u8_p128(vmull_high_p64(vreinterpretq_p64_u8({0}), vreinterpretq_p64_u8({1})))",
    }
    for n, i in CLMUL.items():
        if i == 0x11:
            continue
        la, lb = i & 1, i >> 4          # a's lane (the immediate's bit 0), b's (bit 4)
        c[n] = (f"vreinterpretq_u8_p128(vmull_p64((poly64_t)vgetq_lane_u64(vreinterpretq_u64_u8({{0}}), {la}), "
                f"(poly64_t)vgetq_lane_u64(vreinterpretq_u64_u8({{1}}), {lb})))")
        r[n] = (f"vreinterpretq_u8_p128(vmull_p64(vgetq_lane_u64::<{la}>(vreinterpretq_u64_u8({{0}})), "
                f"vgetq_lane_u64::<{lb}>(vreinterpretq_u64_u8({{1}}))))")
    return {**{("c", k): v for k, v in c.items()}, **{("rust", k): v for k, v in r.items()}}


SCALAR = {("c", "cpu_aes"): "nvol_cpu_aes()", ("rust", "cpu_aes"): "nvol_cpu_aes()"}


def odin_lowerings():
    return {
        "aes_enc": "transmute(V16)nvol_aesenc(transmute(U64x2){0}, transmute(U64x2){1})",
        "aes_enclast": "transmute(V16)nvol_aesenclast(transmute(U64x2){0}, transmute(U64x2){1})",
        "aes_dec": "transmute(V16)nvol_aesdec(transmute(U64x2){0}, transmute(U64x2){1})",
        "aes_declast": "transmute(V16)nvol_aesdeclast(transmute(U64x2){0}, transmute(U64x2){1})",
        "aes_imc": "transmute(V16)nvol_aesimc(transmute(U64x2){0})",
        "aes_subword": "intrinsics.simd_extract(transmute(U32x4)nvol_aeskeygenassist("
                       "transmute(U64x2)U32x4({0}), 0), 0)",
        "vmake64x2": "transmute(V16)U64x2{{{0}, {1}}}",
        **{n: f"transmute(V16)nvol_pclmulqdq(transmute(U64x2){{0}}, transmute(U64x2){{1}}, {i:#04x})"
           for n, i in CLMUL.items()},
    }


def odin_neon_lowerings():
    """The `neon_aes` ISA's Odin templates: LLVM's aarch64 crypto intrinsics (ODIN_NEON_FOREIGN)."""
    lane = "intrinsics.simd_extract(transmute(U64x2){%d}, %d)"
    out = {
        "aes_enc": "(nvol_aesmc(nvol_aese({0}, V16{{}})) ~ {1})",
        "aes_enclast": "(nvol_aese({0}, V16{{}}) ~ {1})",
        "aes_dec": "(nvol_aesimc(nvol_aesd({0}, V16{{}})) ~ {1})",
        "aes_declast": "(nvol_aesd({0}, V16{{}}) ~ {1})",
        "aes_imc": "nvol_aesimc({0})",
        "aes_subword": "intrinsics.simd_extract(transmute(U32x4)nvol_aese(transmute(V16)U32x4({0}), V16{{}}), 0)",
        "vmake64x2": "transmute(V16)U64x2{{{0}, {1}}}",
    }
    for n, i in CLMUL.items():
        out[n] = f"nvol_pmull64({lane % (0, i & 1)}, {lane % (1, i >> 4)})"
    return out


ODIN_NEON_FOREIGN = """		@(link_name = "llvm.aarch64.crypto.aese")     nvol_aese :: proc(a, k: V16) -> V16 ---
		@(link_name = "llvm.aarch64.crypto.aesd")     nvol_aesd :: proc(a, k: V16) -> V16 ---
		@(link_name = "llvm.aarch64.crypto.aesmc")    nvol_aesmc :: proc(a: V16) -> V16 ---
		@(link_name = "llvm.aarch64.crypto.aesimc")   nvol_aesimc :: proc(a: V16) -> V16 ---
		@(link_name = "llvm.aarch64.neon.pmull64")    nvol_pmull64_raw :: proc(a, b: u64) -> I8x16 ---
"""
# pmull64 with core:simd/arm's exact types (int8x16_t), wrapped as the x86 ones below
ODIN_NEON_WRAPPERS = """	@(private, enable_target_feature = "aes") nvol_pmull64 :: #force_inline proc "contextless" (a, b: u64) -> V16 {
		return transmute(V16)nvol_pmull64_raw(a, b)
	}
"""


# declared with core:simd/x86's exact types (aes.odin: __m128i, imm8 u8): Odin refuses one program
# that declares a foreign procedure twice with different types, and core:crypto links these; the
# U64x2 forms the lowerings call are the wrappers in ODIN_WRAPPERS, each with its CPU feature: at
# -o:none a #force_inline body is compiled on its own too, and LLVM cannot select the instruction
ODIN_FOREIGN = """		@(link_name = "llvm.x86.aesni.aesdec")      nvol_aesdec_raw :: proc(a, b: I64x2) -> I64x2 ---
		@(link_name = "llvm.x86.aesni.aesdeclast")  nvol_aesdeclast_raw :: proc(a, b: I64x2) -> I64x2 ---
		@(link_name = "llvm.x86.aesni.aesimc")      nvol_aesimc_raw :: proc(a: I64x2) -> I64x2 ---
		@(link_name = "llvm.x86.aesni.aesenc")      nvol_aesenc_raw :: proc(a, b: I64x2) -> I64x2 ---
		@(link_name = "llvm.x86.aesni.aesenclast")  nvol_aesenclast_raw :: proc(a, b: I64x2) -> I64x2 ---
		@(link_name = "llvm.x86.aesni.aeskeygenassist") nvol_aeskeygenassist_raw :: proc(a: I64x2, imm8: u8) -> I64x2 ---
"""
ODIN_WRAPPERS = "".join(
    f"""	@(private, enable_target_feature = "aes") nvol_{n} :: #force_inline proc "contextless" (a, b: U64x2) -> U64x2 {{
		return transmute(U64x2)nvol_{n}_raw(transmute(I64x2)a, transmute(I64x2)b)
	}}
""" for n in ("aesdec", "aesdeclast", "aesenc", "aesenclast")) + """	@(private, enable_target_feature = "aes") nvol_aesimc :: #force_inline proc "contextless" (a: U64x2) -> U64x2 {
		return transmute(U64x2)nvol_aesimc_raw(transmute(I64x2)a)
	}
	@(private, enable_target_feature = "aes") nvol_aeskeygenassist :: #force_inline proc "contextless" (a: U64x2, $IMM: u8) -> U64x2 {
		return transmute(U64x2)nvol_aeskeygenassist_raw(transmute(I64x2)a, IMM)
	}
"""
