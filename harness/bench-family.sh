#!/usr/bin/env bash
# The benchmark of one algorithm family in every language NVOL generates, side by side: the rule
# in CONTRIBUTING.md ("Tests and benchmarks go by algorithm family"), next to
# `verify.sh --family <name>`, which is its test.
#
#   bash harness/bench-family.sh <family>          Linux on an idle machine (WSL Arch has the tools)
#   env: CPU (pin to it), REPEAT (rounds of the crypto families, default 3), R (parity.sh's, 5)
#
# - the search families and the transforms: harness/parity/parity.sh, each build against NVOL's
#   own assembly (instructions and cycles per call);
# - the cryptography: harness/crypto-e2e/bench-langs.sh (after its setup.sh), each build against
#   the best of libsodium, ipsec-mb, BLAKE3 and BLAKE2 (cycles per byte), through table.py.
# `ct` has no benchmark: ct_eq and wipe are bound by their length on purpose.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
FAMILY=${1:-}
OPS="" SIZES="16 64 256 4096 65536" ROWS=""
case $FAMILY in
    memchr)    OPS="memchr memrchr memchr2 memchr3" ;;
    count)     OPS="count count_parity" ;;
    ascii)     OPS="first_non_ascii" ;;
    memmem)    OPS="memmem memmem2" ;;
    teddy)     OPS="teddy" ;;
    byteset)   OPS="byteset byteset_not pair" ;;
    fft)       OPS="fft"; SIZES="16 64 256 1024" ;;
    fft16)     OPS="fft_q15"; SIZES="16 64 256 1024" ;;
    conv)      OPS="conv13"; SIZES="16 64 256" ;;
    conv16)    OPS="conv13_q15"; SIZES="16 64 256" ;;
    gs7)       OPS="gs7_relax gs7_residual gs7_apply"; SIZES="16 64 256" ;;
    turns)     OPS="cossin"; SIZES="16 64 1024" ;;
    mollify27) OPS="mollify27 mollify27_walls"; SIZES="16 32 256" ;;
    transpose) OPS="transpose transpose_back transpose_square"; SIZES="16 64 256" ;;
    biquad8)   OPS="biquad8_3 biquad8_4 biquad8_5"; SIZES="16 64 256" ;;
    rfft)      OPS="rfft_split rfft_merge"; SIZES="64 256 512" ;;
    shallow)   OPS="shallow_slopes shallow_deep shallow_dry"; SIZES="16 32 256" ;;
    convert)   OPS="convert_to convert_from convert_max convert_to_16 convert_from_16 convert_max_16"; SIZES="16 64 256" ;;
    fwht16)    OPS="fwht16"; SIZES="16 64 256" ;;
    json)      OPS="json"; SIZES="64 256 4096 65536" ;;
    utf8)      OPS="utf8" ;;
    numbers)   OPS="digits"; SIZES="64 256 4096" ;;
    strings)   OPS="copy_and_find"; SIZES="64 256 4096 65536" ;;
    chacha)    ROWS="chacha20 xchacha20 chacha12 chacha8" ;;
    poly1305)  ROWS="poly1305" ;;
    aead)      ROWS="chacha20-poly1305 xchacha20-poly1305" ;;
    salsa)     ROWS="salsa20 xsalsa20" ;;
    secretbox) ROWS="secretbox" ;;
    aes)       ROWS="aes128-ctr aes256-ctr" ;;
    gcm)       ROWS="aes128-gcm aes256-gcm" ;;
    xts)       ROWS="aes128-xts aes256-xts" ;;
    aegis)     ROWS="aegis128l aegis256" ;;
    blake3)    ROWS="blake3" ;;
    blake2)    ROWS="blake2b blake2s" ;;
    ct)        echo "ct has no benchmark: its functions are bound by their length on purpose"; exit 0 ;;
    *)         echo "usage: bench-family.sh <family>   (the names of verify.sh --family)" >&2; exit 2 ;;
esac
echo "# family $FAMILY, $(sed -n 's/^model name[^:]*: //p' /proc/cpuinfo | head -1), load $(cut -d' ' -f1 /proc/loadavg)"
if [ -n "$OPS" ]; then
    ${CPU:+taskset -c "$CPU"} sh "$HERE/parity/parity.sh" "$OPS" "$SIZES"
else
    OUT=$(mktemp)
    trap 'rm -f "$OUT"' EXIT
    OP="$ROWS" REPEAT=${REPEAT:-3} bash "$HERE/crypto-e2e/bench-langs.sh" > "$OUT"
    python3 "$HERE/crypto-e2e/table.py" "$OUT"
fi
