#!/usr/bin/env bash
# The cryptography oracle against libsodium, intel-ipsec-mb, BLAKE3, BLAKE2's SSE code and
# RustCrypto's chacha20 (oracle_diff.py), on random inputs. Linux (WSL) only, after setup.sh
# has built the libraries in $W; cargo fetches the Rust filter's locked crates once.
#
#   bash harness/crypto-e2e/oracle-diff.sh [--cases N] [--seed S]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
W="${W:-$HOME/crypto-ref}"
for f in libsodium/src/libsodium/.libs/libsodium.a intel-ipsec-mb/build/lib/libIPSec_MB.a \
         BLAKE3/c/build/libblake3.a BLAKE2/sse/blake2b.c BLAKE2/sse/blake2s.c; do
  [ -f "$W/$f" ] || { echo "missing $W/$f: run harness/crypto-e2e/setup.sh first" >&2; exit 1; }
done
# libsodium exports blake2b_init, blake2b_update, ... of its own: BLAKE2's are renamed b2ref_*
# (in refs.c too, through the same defines). crypto_stream_salsa208 is deprecated in libsodium
# but still built, and it is the reference for Salsa20/8.
B2=""
for w in b s; do
  for f in "" _init _init_key _init_param _update _final; do B2="$B2 -Dblake2$w$f=b2ref_blake2$w$f"; done
done
# shellcheck disable=SC2086
gcc -O2 -march=native -Wall -Wextra -Wno-deprecated-declarations $B2 -o "$W/refs" "$HERE/refs.c" \
  "$W/BLAKE2/sse/blake2b.c" "$W/BLAKE2/sse/blake2s.c" \
  -I"$W/libsodium/src/libsodium/include" -I"$W/intel-ipsec-mb/lib" -I"$W/BLAKE3/c" \
  -I"$W/BLAKE2/sse" \
  "$W/libsodium/src/libsodium/.libs/libsodium.a" \
  "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a" \
  "$W/BLAKE3/c/build/libblake3.a"
cargo build -q --release --locked --manifest-path "$HERE/refs-rust/Cargo.toml" \
  --target-dir "$W/refs-rust"
python3 "$HERE/oracle_diff.py" "$W/refs" "$W/refs-rust/release/refs-rust" "$@"
