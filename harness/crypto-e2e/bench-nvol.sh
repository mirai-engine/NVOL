#!/usr/bin/env bash
# NVOL's rows of bench.c next to the references': bench.c built twice more, with the generated C
# (-DNVOL_LIB="nvol-c", GCC -O2 -march=native as bench) and with NVOL's assembly (System V,
# NASM) and its C glue (-DNVOL_LIB="nvol-asm"). Linux (WSL) only, after setup.sh.
#
#   bash harness/crypto-e2e/bench-nvol.sh [substring]      # e.g. chacha
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$(cd "$HERE/../.." && pwd)/generated"
W="${W:-$HOME/crypto-ref}"
REFS=(-I"$W/libsodium/src/libsodium/include" -I"$W/intel-ipsec-mb/lib" -I"$W/BLAKE3/c"
      "$W/libsodium/src/libsodium/.libs/libsodium.a" "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a"
      "$W/BLAKE3/c/build/libblake3.a"
      -DBLAKE2_REF -I"$W/BLAKE2/sse" "$W/BLAKE2/sse/blake2s.c")
gcc -O2 -march=native -DNVOL_LIB='"nvol-c"' -o "$W/bench-nvol-c" "$HERE/bench.c" -I"$G/c" "$G/c/nvol.c" "${REFS[@]}"
nasm -f elf64 "$G/nasm/nvol_x86_64_sysv.asm" -o "$W/nvol-nasm.o"
gcc -O2 -march=native -DNVOL_LIB='"nvol-asm"' -o "$W/bench-nvol-asm" "$HERE/bench.c" -I"$G/nasm" "$G/nasm/nvol.c" \
  "$W/nvol-nasm.o" "${REFS[@]}"
"$W/bench-nvol-c" "${1:-}"
"$W/bench-nvol-asm" "${1:-}" | grep -v "^#\|^op" | grep nvol-asm
