#!/usr/bin/env bash
# The cryptography oracle against libsodium, intel-ipsec-mb and BLAKE3 (oracle_diff.py), on
# random inputs. Linux (WSL) only, after setup.sh has built the three libraries in $W.
#
#   bash harness/crypto-e2e/oracle-diff.sh [--cases N] [--seed S]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
W="${W:-$HOME/crypto-ref}"
for f in libsodium/src/libsodium/.libs/libsodium.a intel-ipsec-mb/build/lib/libIPSec_MB.a \
         BLAKE3/c/build/libblake3.a; do
  [ -f "$W/$f" ] || { echo "missing $W/$f: run harness/crypto-e2e/setup.sh first" >&2; exit 1; }
done
gcc -O2 -march=native -Wall -Wextra -o "$W/refs" "$HERE/refs.c" \
  -I"$W/libsodium/src/libsodium/include" -I"$W/intel-ipsec-mb/lib" -I"$W/BLAKE3/c" \
  "$W/libsodium/src/libsodium/.libs/libsodium.a" \
  "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a" \
  "$W/BLAKE3/c/build/libblake3.a"
python3 "$HERE/oracle_diff.py" "$W/refs" "$@"
