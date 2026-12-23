# Third-party notices

NVOL is licensed under either of [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your
option. It does not vendor third-party source files. Its kernels are rewrites, in NVOL's IR, of
the algorithms of the projects below, which keep their own licenses. Each entry says where the
derived work lives.

## Adapted code

- **memchr 2.8.3** (Unlicense or MIT; © 2015 Andrew Gallant),
  <https://github.com/BurntSushi/memchr>. NVOL uses it under the Unlicense.
  - `nvol/kernels/memchr.py`: `memchr`, `memrchr` and their 2- and 3-needle variants.
  - `nvol/kernels/count.py`: `count_raw`.
  - `nvol/kernels/memmem.py`: packed pair, Two-Way and Rabin-Karp.
  - `nvol/kernels/rank.py`: the byte frequency table, copied as is, which parity requires.
  - The generated iterators and `Finder` glue.
- **aho-corasick 1.1.5** (Unlicense or MIT; © 2015 Andrew Gallant),
  <https://github.com/BurntSushi/aho-corasick>. NVOL uses it under the Unlicense.
  - `nvol/kernels/teddy.py`: the Teddy packed searcher, with its Slim and Fat variants.
  - The generated Teddy glue.
  - aho-corasick's Teddy follows the algorithm of Intel's Hyperscan.
- **bstr 1.13** (MIT or Apache-2.0; © 2018-2019 Andrew Gallant),
  <https://github.com/BurntSushi/bstr>. `nvol/kernels/ascii.py`: the `first_non_ascii` scan.
- **BearSSL** (MIT; © 2016 Thomas Pornin), <https://bearssl.org/>.
  `nvol/kernels/aes_ct.py`: the constant-time AES fallback's bitsliced layout and steps
  (`aes_ct64`: interleave, ortho, the bit-plane round functions and key schedule) and GHASH
  without carry-less multiply (`ghash_ctmul64`). The S-box circuit is Boyar and Peralta's.

## Test data

The cryptography oracle's vectors in `tests/data/crypto/`. All but one are extracted, by the
scripts next to them, from the documents named in each file's header; those documents keep
their own terms.

- **BLAKE3 1.8.8** (CC0-1.0 or Apache-2.0; © 2019 Jack O'Connor and Samuel Neves),
  <https://github.com/BLAKE3-team/BLAKE3>. NVOL uses it under CC0-1.0.
  `tests/data/crypto/blake3-test_vectors.json` is `test_vectors/test_vectors.json` at commit
  `282d066`, copied as is.
- **C2SP Wycheproof `c0cfeee`** (Apache-2.0; © 2016-2026 The Wycheproof Authors),
  <https://github.com/C2SP/wycheproof>. `tests/data/crypto/wycheproof/*.json` are seven of its
  `testvectors_v1/` files, copied as is: `aegis128L_test`, `aegis256_test`, `aes_gcm_test`,
  `aes_xts_test`, `chacha20_counter_test`, `chacha20_poly1305_test`,
  `xchacha20_poly1305_test`. The Apache-2.0 text is [LICENSE-APACHE](LICENSE-APACHE).
- **BLAKE2 `ed1974e`** (CC0-1.0, its `COPYING`; © 2012 Samuel Neves),
  <https://github.com/BLAKE2/BLAKE2>. `tests/data/crypto/blake2-kat.json` holds the blake2b
  and blake2s entries of `testvectors/blake2-kat.json`, their inputs and keys (the bytes 0, 1,
  2, ...) stored as lengths by `extract_family_vectors.py`.
- RFC 8439 and draft-irtf-cfrg-xchacha-03 (the IETF): `rfc8439.json`, `xchacha-03.json`.
- draft-strombergson-chacha-test-vectors-01 (the IETF), RFC 7693 (the IETF), Bernstein's
  "Salsa20 specification" and "Cryptography in NaCl": `chacha-family.json`.
- draft-irtf-cfrg-aegis-aead-18 (the IRTF): `aegis-18.json`.
- FIPS 197-upd1, SP 800-38A and NIST CAVP's KAT_AES, GCM and XTS files (NIST):
  `aes-fips197.json`, `aes-sp800-38a.json`, `aes-cavp-kat.json`, `aes-cavp-gcm.json`,
  `aes-cavp-xts.json`.

## Patches to third-party projects

These patches build each project on top of NVOL, for the end-to-end tests. They contain lines
of the projects they patch, under those projects' licenses; nothing else of those projects is
in this repository.

- **memchr 2.8.3 and aho-corasick 1.1.5** (Unlicense or MIT; © 2015 Andrew Gallant), for
  **ripgrep** (Unlicense or MIT; © 2015 Andrew Gallant), <https://github.com/BurntSushi/ripgrep>.
  `harness/ripgrep-e2e/memchr-2.8.3.patch` and `harness/ripgrep-e2e/aho-corasick-1.1.5.patch`.
- **ugrep 7.8.5** (BSD-3-Clause; © 2023 Robert van Engelen, Genivia Inc.),
  <https://github.com/Genivia/ugrep>. `harness/ugrep-e2e/ugrep-7.8.5.patch`.
- **RapidJSON `297637b`** (MIT; © 2015 THL A29 Limited, a Tencent company, and Milo Yip),
  <https://github.com/Tencent/rapidjson>. `harness/rapidjson-e2e/rapidjson-297637b.patch`.
- **simdjson 5.2.0** (Apache-2.0 or MIT; The simdjson authors),
  <https://github.com/simdjson/simdjson>. `harness/simdjson-e2e/simdjson-5.2.0.patch`.

## Development tools

These are used to build, test or measure NVOL. None is distributed with it.

- **The compilers and assemblers** of the generated code:
  - GCC, Clang/LLVM, MSVC, rustc and Odin;
  - NASM, MASM (`ml64`) and GNU as.
- **ripgrep, ugrep and RapidJSON** are fetched and built by the end-to-end harnesses, with
  their own test suites.
- **simdjson** too, by its own harness (its test suite is run by hand). The RapidJSON harness also
  reads the `jsonexamples` and `tests` of a simdjson checkout that it is given, as a test corpus.
- **perf, valgrind and QEMU**, under WSL, for the measurements and the aarch64 tests.

## License texts

The license texts of each project are in its repository. NVOL takes memchr and aho-corasick
under the Unlicense, which asks for no notice; their copyright lines are kept here anyway. The
MIT terms of bstr and RapidJSON and the BSD-3-Clause terms of ugrep require that their copyright
notices be kept with copies of their code, which the entries above do.
