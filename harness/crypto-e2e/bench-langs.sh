#!/usr/bin/env bash
# Every crypto kernel in every language NVOL generates, next to libsodium, ipsec-mb, BLAKE3 and
# BLAKE2, all through bench.c (best of 15 batches of 5 ms per row): bench.c built once per NVOL
# build, with that build's functions linked in under the C API's names (langs/gen_exports.py
# writes the C++, Rust and Odin shims):
#   c-gcc, c-clang       the generated C (-O2 -march=native, as bench.c)
#   cpp-g++, cpp-clang++ the generated C++ header (langs/nvol_cpp.cpp, -O2 -std=c++17 -march=native)
#   rust                 the generated Rust (langs/rust: a staticlib, release, LTO)
#   odin                 the generated Odin (langs/odin: a static library, -o:speed)
#   nasm, gas            NVOL's assembly (System V) from NASM and GNU as, with its C glue
# MASM is Win64 only: harness/crypto-e2e/bench-win.sh measures it on Windows (no references
# there). Linux (WSL) only, after setup.sh.
#
#   bash harness/crypto-e2e/bench-langs.sh [builds]       default: all of the above
#   env: OP (operations separated by spaces, `aes*` for a prefix; default all), REPEAT (default 1), CPU (pin to it)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$(cd "$HERE/../.." && pwd)/generated"
W="${W:-$HOME/crypto-ref}"
B="$W/langs"
mkdir -p "$B"
OP=${OP:-}
PIN=${CPU:+taskset -c $CPU}
REPEAT=${REPEAT:-1}
BUILDS=${1:-"c-gcc c-clang cpp-g++ cpp-clang++ rust odin nasm gas"}
REFS=(-I"$W/libsodium/src/libsodium/include" -I"$W/intel-ipsec-mb/lib" -I"$W/BLAKE3/c"
      "$W/libsodium/src/libsodium/.libs/libsodium.a" "$W/intel-ipsec-mb/build/lib/libIPSec_MB.a"
      "$W/BLAKE3/c/build/libblake3.a" -DBLAKE2_REF -I"$W/BLAKE2/sse" "$W/BLAKE2/sse/blake2s.c")

bench() {   # NAME OBJECTS...: bench.c with NVOL_LIB=NAME and the objects
    local name=$1; shift
    gcc -O2 -march=native -I"$G/c" -DNVOL_LIB="\"$name\"" -o "$B/bench-$name" "$HERE/bench.c" "$@" \
        "${REFS[@]}" -lpthread -ldl -lm
}
for b in $BUILDS; do
    case $b in
    c-gcc|c-clang)
        ${b#c-} -O2 -march=native -c -I"$G/c" -o "$B/$b.o" "$G/c/nvol.c"
        bench "$b" "$B/$b.o" ;;
    cpp-g++|cpp-clang++)
        ${b#cpp-} -O2 -std=c++17 -march=native -c -I"$G/cpp" -o "$B/$b.o" "$HERE/langs/nvol_cpp.cpp"
        bench "$b" "$B/$b.o" -lstdc++ ;;
    rust)
        cargo build -q --release --manifest-path "$HERE/langs/rust/Cargo.toml" --target-dir "$B/rust"
        bench rust "$B/rust/release/libnvol_chacha_rs.a" ;;
    odin)
        rm -f "$B/odin.a"      # odin adds its object to an archive that exists: the old one would link
        odin build "$HERE/langs/odin" -collection:nvol="$G" -o:speed -build-mode:static -no-entry-point -out:"$B/odin.a"
        bench odin "$B/odin.a" ;;
    nasm|gas)
        if [ "$b" = nasm ]; then nasm -f elf64 "$G/nasm/nvol_x86_64_sysv.asm" -o "$B/$b-k.o"
        else as --64 -o "$B/$b-k.o" "$G/gas/nvol_x86_64_sysv.s"; fi
        gcc -O2 -march=native -c -I"$G/$b" -o "$B/$b-glue.o" "$G/$b/nvol.c"
        bench "$b" "$B/$b-k.o" "$B/$b-glue.o" ;;
    *) echo "unknown build $b" >&2; exit 2 ;;
    esac
done
for r in $(seq "$REPEAT"); do                      # each round: the references, then every build
    first=1
    for b in $BUILDS; do
        if [ $first = 1 ]; then $PIN "$B/bench-$b" "$OP"; first=0
        else NVOL_ONLY=1 $PIN "$B/bench-$b" "$OP" | grep -v "^#\|^op"; fi
    done
done
