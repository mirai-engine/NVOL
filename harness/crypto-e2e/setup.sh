#!/usr/bin/env bash
# Phase C's references (docs/CRYPTO_SIMD_INVENTORY.md): libsodium, intel-ipsec-mb and BLAKE3
# cloned at their pinned release commits into $W and built as static libraries, then bench.c
# linked against all three. Linux (WSL) only: ipsec-mb's NASM build and libsodium's configure.
#
#   bash harness/crypto-e2e/setup.sh           # clone (once), build, and build $W/bench
#   $W/bench [substring]                       # every row, or only the ops containing it
#   bash harness/crypto-e2e/oracle-diff.sh     # the oracle against them (oracle_diff.py)
#
# Needs git, gcc, cmake, nasm, make. Clones are made here, not copied from a Windows checkout,
# whose CRLF endings break libsodium's configure.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
W="${W:-$HOME/crypto-ref}"
mkdir -p "$W"

clone() {   # name tag url commit
  [ -d "$W/$1" ] || git -c core.autocrlf=false -c advice.detachedHead=false \
    clone -q --depth 1 --branch "$2" "$3" "$W/$1"
  local got; got="$(git -C "$W/$1" rev-parse HEAD)"
  [ "$got" = "$4" ] || { echo "$1: HEAD $got, expected $4" >&2; exit 1; }
}
clone libsodium      1.0.22-RELEASE https://github.com/jedisct1/libsodium.git    77e1ce5d6dee871c49ef211222ba18ef0c486bda
clone intel-ipsec-mb v3.0.1         https://github.com/intel/intel-ipsec-mb.git  0d026dc7e53061e53554d1121a641dad8df344b4
clone BLAKE3         1.8.8          https://github.com/BLAKE3-team/BLAKE3.git    282d06646f0f47d90091e3413d0be2ba5bee3b1e
# BLAKE2's reference and SSE code (oracle-diff.sh compiles sse/ itself): no release tag since
# 20190724, so master at its last commit
clone BLAKE2         master         https://github.com/BLAKE2/BLAKE2.git         ed1974ea83433eba7b2d95c5dcd9ac33cb847913
# BearSSL's bitsliced AES (bench-fallback.sh): master at its last commit
clone BearSSL        master         https://www.bearssl.org/git/BearSSL          7bea48e5e850ab4cafbe68d3765cdaba13a86d6f

if [ ! -f "$W/libsodium/src/libsodium/.libs/libsodium.a" ]; then
  (cd "$W/libsodium" && ./configure --disable-shared --enable-static CFLAGS="-O3 -march=native" \
     > "$W/libsodium.log" 2>&1 && make -j"$(nproc)" >> "$W/libsodium.log" 2>&1)
fi
if [ ! -f "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a" ]; then
  cmake -S "$W/intel-ipsec-mb" -B "$W/intel-ipsec-mb/build" -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_SHARED_LIBS=OFF > "$W/ipsec-mb.log" 2>&1
  cmake --build "$W/intel-ipsec-mb/build" --parallel "$(nproc)" >> "$W/ipsec-mb.log" 2>&1
fi
if [ ! -f "$W/BLAKE3/c/build/libblake3.a" ]; then
  # CMake's default on x86-64 is the hand-written asm (BLAKE3_SIMD_TYPE=amd64-asm)
  cmake -S "$W/BLAKE3/c" -B "$W/BLAKE3/c/build" -DCMAKE_BUILD_TYPE=Release > "$W/blake3.log" 2>&1
  cmake --build "$W/BLAKE3/c/build" --parallel "$(nproc)" >> "$W/blake3.log" 2>&1
fi

gcc -O2 -march=native -o "$W/bench" "$HERE/bench.c" \
  -I"$W/libsodium/src/libsodium/include" -I"$W/intel-ipsec-mb/lib" -I"$W/BLAKE3/c" \
  "$W/libsodium/src/libsodium/.libs/libsodium.a" \
  "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a" \
  "$W/BLAKE3/c/build/libblake3.a"
echo "built $W/bench"
