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
# each build and its run is one job, CT_JOBS at a time (default: one per CPU, and no more than
# one per 700 MB of memory: rustc and the -O3 compilers take 300 to 600 MB); the outputs are printed in
# this order whatever ends first, and a build that fails counts as a failure like its run
mem=$(awk '/MemAvailable/ {print int($2 / 700000)}' /proc/meminfo)
if [ -r /sys/fs/cgroup/memory.max ] && [ "$(cat /sys/fs/cgroup/memory.max)" != max ]; then
    lim=$(( $(cat /sys/fs/cgroup/memory.max) / 700000000 ))
    [ "$lim" -ge "$mem" ] || mem=$lim
fi
JOBS=${CT_JOBS:-$(nproc)}
[ "$JOBS" -le "$mem" ] || JOBS=$mem
[ "$JOBS" -ge 1 ] || JOBS=1

build() {    # build N: compiles variant N to $W/N; its name on the first line
    case $1 in
        1|2|3|4)
            cc=gcc; opt="-O2"
            case $1 in 2|4) opt="-O3 -march=native" ;; esac
            case $1 in 3|4) cc=clang ;; esac
            echo "C, $cc $opt"
            # shellcheck disable=SC2086
            $cc $opt -std=c99 -Wall -Wextra -Werror -DNVOL_TESTING -o "$W/$1" -I"$G/c" "$HERE/driver.c" "$G/c/nvol.c" "$W/poison.o" ;;
        5|6)
            cxx=g++; [ "$1" = 5 ] || cxx=clang++
            echo "C++, $cxx -O2"
            $cxx -O2 -std=c++17 -Wall -Wextra -DNVOL_CT_CPP -DNVOL_TESTING -x c++ -o "$W/$1" -I"$G/cpp" "$HERE/driver.c" -x none "$W/poison.o" ;;
        7|8)
            if [ "$1" = 7 ]; then
                syntax=nasm; echo "NVOL's assembly, nasm (System V)"
                nasm -f elf64 "$G/nasm/nvol_x86_64_sysv.asm" -o "$W/nasm.o"
            else
                syntax=gas; echo "NVOL's assembly, gas (System V)"
                as --64 -o "$W/gas.o" "$G/gas/nvol_x86_64_sysv.s"
            fi &&
            gcc -O2 -std=c99 -DNVOL_TESTING -o "$W/$1" -I"$G/$syntax" "$HERE/driver.c" "$G/$syntax/nvol.c" "$W/$syntax.o" "$W/poison.o" ;;
        9)
            echo "Rust, rustc -O"
            cp "$G/rust/nvol.rs" "$HERE/driver.rs" "$W/" &&
            rustc -O --edition 2021 --cfg nvol_testing -o "$W/9" "$W/driver.rs" -L "$W" -l static=poison ;;
        10|11)
            opt=speed; [ "$1" = 10 ] || opt=none
            echo "Odin, -o:$opt"
            # its own copy: main.odin's foreign import finds libpoison.a next to it
            mkdir "$W/odin-$opt" && cp "$HERE/odin/main.odin" "$W/libpoison.a" "$W/odin-$opt/" &&
            odin build "$W/odin-$opt" -collection:nvol="$G" -define:NVOL_TESTING=true -o:$opt -out:"$W/$1" ;;
        *) echo "no variant $1"; return 1 ;;
    esac
}
VARIANTS="1 2 3 4 5 6 7 8 9 10 11"
job() {
    if build "$1" > "$W/$1.log" 2>&1 && $VG "$W/$1" >> "$W/$1.log" 2>&1; then echo ok > "$W/$1.status"; fi
}
# POSIX sh has no `wait -n`: a pipe holds one token per free job
mkfifo "$W/tokens"
exec 3<>"$W/tokens"
for i in $(seq "$JOBS"); do echo >&3; done
for v in $VARIANTS; do
    read -r _ <&3
    ( job "$v"; echo >&3 ) &
done
wait
runs=0
failed=""
for v in $VARIANTS; do
    runs=$((runs + 1))
    name=$(head -1 "$W/$v.log")
    echo "--- $name"
    tail -n +2 "$W/$v.log"
    if [ "$(cat "$W/$v.status" 2>/dev/null)" != ok ]; then
        echo "FAILED: $name"
        failed="$failed
  $name"
    fi
done
if [ -n "$failed" ]; then
    echo "valgrind: FAILED in$failed"
    exit 1
fi
echo "valgrind: $runs builds${NVOL_CASES:+ (cases: $NVOL_CASES)}, no secret-dependent branch, move or address"
