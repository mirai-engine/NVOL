#!/bin/sh
# Constant time, third layer (docs/CRYPTO_API.md): the ct functions of every generated x86-64
# backend, compiled, run under valgrind memcheck with their secret inputs marked undefined
# (poison.c, ctgrind's method). memcheck reports any branch or memory address computed from a
# secret (not a conditional move: it carries the undefinedness into its result, and the
# assembly layer is the one that refuses it); a build passes when valgrind reports nothing and the driver's checks
# pass. Linux only (from Windows through WSL, see harness/verify.sh's ct step).
#
# Builds: the C with GCC and Clang at -O2 and -O3 -march=native (with the test hook, so the
# ChaCha cases run on the SSE2, SSSE3 and AVX2 paths: valgrind's CPU has AVX2); the C++ header with g++ and
# clang++; NVOL's own assembly (System V) from NASM and GNU as, with its C glue; the Rust with
# rustc -O; the Odin with -o:speed and -o:none. aarch64 is not run: valgrind does not run
# under QEMU's user mode (the A64 code is checked by the second layer, nvol/asm/ctcheck.py).
# Needs valgrind (its headers), gcc, g++, clang, nasm, binutils, rustc, odin.
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/harness/ct"
G="$ROOT/generated"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
# valgrind needs ld.so's symbols; Arch ships them through debuginfod, whose URL only a login
# shell sets (verify.sh runs this through `wsl -- sh`, no login)
if [ -z "${DEBUGINFOD_URLS:-}" ] && [ -r /etc/profile.d/debuginfod.sh ]; then
    . /etc/profile.d/debuginfod.sh
fi
VG="valgrind -q --error-exitcode=99 --track-origins=yes"
gcc -O2 -c -o "$W/poison.o" "$HERE/poison.c"
ar rcs "$W/libpoison.a" "$W/poison.o"
runs=0
failed=""
run() {    # NAME BINARY: every build runs, the failures are counted
    echo "--- $1"
    runs=$((runs + 1))
    $VG "$2" || { echo "FAILED: $1"; failed="$failed
  $1"; }
}
for cc in gcc clang; do
    for opt in "-O2" "-O3 -march=native"; do
        # shellcheck disable=SC2086
        $cc $opt -std=c99 -Wall -Wextra -Werror -DNVOL_TESTING -o "$W/c" -I"$G/c" "$HERE/driver.c" "$G/c/nvol.c" "$W/poison.o"
        run "C, $cc $opt" "$W/c"
    done
done
for cxx in g++ clang++; do
    $cxx -O2 -std=c++17 -Wall -Wextra -DNVOL_CT_CPP -DNVOL_TESTING -x c++ -o "$W/cpp" -I"$G/cpp" "$HERE/driver.c" -x none "$W/poison.o"
    run "C++, $cxx -O2" "$W/cpp"
done
nasm -f elf64 "$G/nasm/nvol_x86_64_sysv.asm" -o "$W/nasm.o"
as --64 -o "$W/gas.o" "$G/gas/nvol_x86_64_sysv.s"
for syntax in nasm gas; do
    gcc -O2 -std=c99 -DNVOL_TESTING -o "$W/asm" -I"$G/$syntax" "$HERE/driver.c" "$G/$syntax/nvol.c" "$W/$syntax.o" "$W/poison.o"
    run "NVOL's assembly, $syntax (System V)" "$W/asm"
done
cp "$G/rust/nvol.rs" "$HERE/driver.rs" "$W/"
rustc -O --edition 2021 --cfg nvol_testing -o "$W/rust" "$W/driver.rs" -L "$W" -l static=poison
run "Rust, rustc -O" "$W/rust"
mkdir "$W/odin-src"     # main.odin's foreign import finds libpoison.a next to it
cp "$HERE/odin/main.odin" "$W/libpoison.a" "$W/odin-src/"
for opt in speed none; do
    odin build "$W/odin-src" -collection:nvol="$G" -o:$opt -out:"$W/odin"
    run "Odin, -o:$opt" "$W/odin"
done
if [ -n "$failed" ]; then
    echo "valgrind: FAILED in$failed"
    exit 1
fi
echo "valgrind: $runs builds, no secret-dependent branch, move or address"
