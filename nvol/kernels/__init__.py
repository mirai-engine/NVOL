from ..ir import Module
from ..isa import ARCH_ISAS, ISAS
from . import (aead, aegis, aes, ascii, biquad8, blake2, blake3, byteset, chacha, conv, conv16, convert, count, ct, fft, fft16, fwht16, gcm, gs7,
               json, memchr, memmem, mollify27, numbers, poly1305, rfft, salsa, secretbox, shallow, strings, teddy, transpose, turns, utf8, xts)

ALL = ("memchr", "count", "ascii", "memmem", "teddy", "byteset", "ct", "chacha", "poly1305", "aead", "salsa", "secretbox", "aes", "gcm", "xts", "aegis", "blake3", "blake2", "fft", "conv", "fft16", "conv16", "gs7", "turns", "mollify27", "transpose", "biquad8", "rfft", "shallow", "convert", "fwht16", "json", "utf8", "numbers", "strings")   # memmem needs memchr; teddy needs memmem
ARCHS = ("x86_64", "aarch64")
_FAMILIES = {"memchr": memchr, "count": count, "ascii": ascii, "memmem": memmem, "teddy": teddy, "byteset": byteset, "ct": ct, "chacha": chacha, "poly1305": poly1305, "aead": aead, "salsa": salsa, "secretbox": secretbox, "aes": aes, "gcm": gcm, "xts": xts, "aegis": aegis, "blake3": blake3, "blake2": blake2, "fft": fft, "conv": conv, "fft16": fft16, "conv16": conv16, "gs7": gs7, "turns": turns, "mollify27": mollify27, "transpose": transpose, "biquad8": biquad8, "rfft": rfft, "shallow": shallow, "convert": convert, "fwht16": fwht16, "json": json, "utf8": utf8, "numbers": numbers, "strings": strings}


def build_module(isa_names=None, kernels=ALL, arch="x86_64") -> Module:
    """One architecture's module, with runtime dispatch on x86_64 and NEON (baseline) on
    aarch64. `isa_names` is the ISA list of memchr, count, ascii and memmem (default SSE2 and
    AVX2 on x86_64). Teddy and byteset build their own fixed set (Teddy SSSE3/AVX2; byteset
    SSE2 chains, SSSE3/AVX2 lookups and the SSE4.2 pcmpistri kernel), which their entries
    dispatch to, whatever the list."""
    if isa_names is None:
        isa_names = ("sse2", "avx2") if arch == "x86_64" else ARCH_ISAS[arch]
    isas = [ISAS[n] for n in isa_names]
    mod = Module(f"nvol_{arch}")
    mod.arch = arch
    for k in kernels:
        _FAMILIES[k].build(isas, mod)
    return mod


def build_modules(kernels=ALL) -> dict:
    """{arch: Module} for every supported architecture (same public API)."""
    mods = {a: build_module(kernels=kernels, arch=a) for a in ARCHS}
    apis = {a: [x[1] for x in m.api] for a, m in mods.items()}
    assert len({tuple(v) for v in apis.values()}) == 1, f"public API differs between archs: {apis}"
    return mods
