#!/usr/bin/env python3
"""Writes the three export shims bench-langs.sh links (nvol_cpp.cpp, rust/lib.rs,
odin/exports.odin): the generated C++, Rust and Odin of the functions bench.c calls, as C symbols
with the C API's own signatures, read from generated/c/nvol.h so that they cannot drift from it.

    python harness/crypto-e2e/langs/gen_exports.py"""
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NAMES = """chacha20_ietf_xor xchacha20_xor chacha_ietf_xor poly1305
chacha20_poly1305_ietf_encrypt xchacha20_poly1305_ietf_encrypt
salsa20_xor xsalsa20_xor secretbox_detached
aes128_expand aes256_expand aes_ctr_xor aes128gcm_init aes128gcm_encrypt aes256gcm_init aes256gcm_encrypt
aes128xts_init aes128xts_encrypt aes256xts_init aes256xts_encrypt aegis128l_encrypt aegis256_encrypt
blake3_init blake3_update blake3_finalize blake2b_init blake2b_update blake2b_final
blake2s_init blake2s_update blake2s_final""".split()
NOTE = "Written by harness/crypto-e2e/langs/gen_exports.py from generated/c/nvol.h: do not edit."

RUST = {"uint8_t *": "*mut u8", "const uint8_t *": "*const u8", "size_t": "usize", "uint32_t": "u32", "uint64_t": "u64"}
ODIN = {"uint8_t *": "[^]u8", "const uint8_t *": "[^]u8", "size_t": "uint", "uint32_t": "u32", "uint64_t": "u64"}


def protos():
    text = (ROOT / "generated/c/nvol.h").read_text(encoding="utf-8")
    for n in NAMES:
        m = re.search(rf"^NVOL_API (\w+) nvol_{n}\((.*)\);$", text, re.M)
        if not m:
            raise SystemExit(f"nvol_{n}: not in generated/c/nvol.h")
        params = [re.fullmatch(r"((?:const )?\w+ \*|\w+ )(\w+)", p.strip()).groups() for p in m[2].split(",")]
        yield f"nvol_{n}", m[1], [(t.strip(), name.rstrip("_")) for t, name in params]


def write(path, text):
    path.write_bytes(text.encode("utf-8"))


cpp = [f"// The generated C++ header's kernels as C symbols, for bench.c (bench-langs.sh).\n// {NOTE}",
       '#include <cstddef>\n#include <cstdint>\n#include "nvol.hpp"\n\nextern "C" {']
rust = [f"//! The generated Rust's kernels as C symbols, for bench.c (bench-langs.sh).\n//! {NOTE}",
        '#![allow(clippy::missing_safety_doc)]\n#[path = "../../../../generated/rust/nvol.rs"]\n'
        "#[allow(dead_code, unused)]\nmod nvol;"]
odin = [f"// The generated Odin's kernels as C symbols, for bench.c (bench-langs.sh: a static library).\n// {NOTE}",
        'package nvol_crypto_odin\n\nimport nv "nvol:odin"']
for name, ret, ps in protos():
    args = ", ".join(p for _, p in ps)
    cpp.append(f"{ret} {name}({', '.join(t + ('' if t.endswith('*') else ' ') + p for t, p in ps)}) {{\n"
               f"    return nvol::raw::{name}({args});\n}}")
    rust.append(f'\n#[no_mangle]\npub unsafe extern "C" fn {name}({", ".join(f"{p}: {RUST[t]}" for t, p in ps)})'
                f" -> {RUST[ret]} {{\n    nvol::raw::{name}({args})\n}}")
    odin.append(f'\n@(export, link_name = "{name}")\n{name.removeprefix("nvol_")} :: proc "c" '
                f'({", ".join(f"{p}: {ODIN[t]}" for t, p in ps)}) -> {ODIN[ret]} {{\n\treturn nv.{name}({args})\n}}')
write(HERE / "nvol_cpp.cpp", "\n".join(cpp) + "\n}\n")
write(HERE / "rust/lib.rs", "\n".join(rust) + "\n")
write(HERE / "odin/exports.odin", "\n".join(odin) + "\n")
