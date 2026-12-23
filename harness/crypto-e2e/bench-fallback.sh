#!/usr/bin/env bash
# NVOL's constant-time AES fallback (the bitsliced AES a CPU without AES-NI runs, forced with the
# test hook's path 3) next to BearSSL's aes_ct64, the implementation it comes from: bench.c with
# the generated C and with NVOL's assembly. Linux (WSL) only, after setup.sh.
#
#   bash harness/crypto-e2e/bench-fallback.sh [operations]     # default 'aes*'
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$(cd "$HERE/../.." && pwd)/generated"
W="${W:-$HOME/crypto-ref}"
PIN=${CPU:+taskset -c $CPU}
REFS=(-I"$W/libsodium/src/libsodium/include" -I"$W/intel-ipsec-mb/lib" -I"$W/BLAKE3/c"
      "$W/libsodium/src/libsodium/.libs/libsodium.a" "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a"
      "$W/BLAKE3/c/build/libblake3.a" -DBEARSSL_REF -I"$W/BearSSL/inc" -I"$W/BearSSL/src"
      "$W"/BearSSL/src/symcipher/aes_ct64{,_enc,_ctr}.c "$W"/BearSSL/src/codec/{enc,dec}32le.c
      "$W"/BearSSL/src/codec/{enc,dec}32be.c)
for b in c nasm; do
  obj=()
  if [ $b = nasm ]; then nasm -f elf64 "$G/nasm/nvol_x86_64_sysv.asm" -o "$W/fallback-k.o"; obj=("$W/fallback-k.o"); fi
  gcc -O2 -march=native -DNVOL_TESTING -DNVOL_LIB="\"fallback-$b\"" -o "$W/bench-fallback-$b" "$HERE/bench.c" -I"$G/$b" "$G/$b/nvol.c" "${obj[@]}" "${REFS[@]}"
done
NVOL_PATH=3 $PIN "$W/bench-fallback-c" "${1:-aes*}" | grep -v ipsec-mb
NVOL_ONLY=1 NVOL_PATH=3 $PIN "$W/bench-fallback-nasm" "${1:-aes*}" | grep -v "^#\|^op"
