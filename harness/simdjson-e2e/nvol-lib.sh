#!/bin/sh
# NVOL's simdjson kernels from one of the languages it generates, as C symbols in one library:
#
#   sh nvol-lib.sh BUILD OUT_DIR        writes OUT_DIR/libnvol-BUILD.a
#
# BUILD: gcc, clang (generated/c), gxx, clangxx (generated/cpp), rust, odin, asm (NASM, with its C
# glue). C, Odin and the assembly carry the test hook nvol_test_set_avx2, which forces the SSE
# paths; C++ has none, and Rust's needs TESTING=1 (every call then looks its path up again).
set -e
B=${1:?usage: nvol-lib.sh BUILD OUT_DIR}
D=${2:?usage: nvol-lib.sh BUILD OUT_DIR}
HERE=$(cd "$(dirname "$0")" && pwd)
G=$(cd "$HERE/../.." && pwd)/generated
mkdir -p "$D"
A="$D/libnvol-$B.a"
rm -f "$A"
case $B in
gcc|clang) $B -O2 -DNVOL_TESTING -c -I"$G/c" -o "$D/$B.o" "$G/c/nvol.c"; ar rcs "$A" "$D/$B.o" ;;
gxx|clangxx)
    case $B in gxx) CXX=g++ ;; *) CXX=clang++ ;; esac
    $CXX -O2 -std=c++17 -c -I"$G/cpp" -o "$D/$B.o" "$HERE/langs/nvol_cpp.cpp"; ar rcs "$A" "$D/$B.o" ;;
rust)
    RUSTFLAGS="${TESTING:+--cfg nvol_testing}" cargo build -q --release \
        --manifest-path "$HERE/langs/rust/Cargo.toml" --target-dir "$D/cargo"
    cp "$D/cargo/release/libnvol_simdjson_rs.a" "$A" ;;
odin) odin build "$HERE/langs/odin" -collection:nvol="$G" -o:speed -build-mode:static -no-entry-point -out:"$A" ;;
asm)
    nasm -f elf64 "$G/nasm/nvol_x86_64_sysv.asm" -o "$D/asm-k.o"
    gcc -O2 -DNVOL_TESTING -c -I"$G/nasm" -o "$D/asm-glue.o" "$G/nasm/nvol.c"
    ar rcs "$A" "$D/asm-k.o" "$D/asm-glue.o" ;;
*) echo "nvol-lib.sh: unknown build $B" >&2; exit 2 ;;
esac
