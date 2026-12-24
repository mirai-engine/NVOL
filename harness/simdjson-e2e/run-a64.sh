#!/bin/sh
# simdjson's arm64 implementation, stock against NVOL's NEON kernels (the generated C, and the
# A64 assembly), under QEMU: the same documents and errors (check.sh's comparison), then the
# instructions of each pass. EMULATED: `perf stat` counts the host instructions QEMU's
# translation runs, which compares two instruction streams, not the speed of an ARM core.
#
#   sh run-a64.sh <simdjson git repo>       where harness/asm/run-a64.sh runs (WSL Alpine, with
#                                           the sysroot of harness/cpp/setup-aarch64-sysroot.sh)
#   env: W (default $HOME/e2e/simdjson-a64), N (fuzz cases per file, default 300)
set -e
SRC=${1:?usage: run-a64.sh <simdjson git repo>}
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
R=${SYSROOT:-/opt/sysroot-aarch64}
W=${W:-$HOME/e2e/simdjson-a64}
N=${N:-300}
CC="clang --target=aarch64-alpine-linux-musl --sysroot=$R"
CXX="clang++ --target=aarch64-alpine-linux-musl --sysroot=$R"
RUN="qemu-aarch64 -L $R"
mkdir -p "$W/nvol"
if [ ! -d "$W/src" ] || [ -n "$FRESH" ]; then
    rm -rf "$W/src"
    git config --global --get-all safe.directory | grep -qx '\*' || export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*'
    git -c core.autocrlf=false -c advice.detachedHead=false clone -q -b v5.2.0 "$SRC" "$W/src"
    (cd "$W/src" && tr -d '\r' < "$HERE/simdjson-5.2.0.patch" | git apply)
fi
(cd "$ROOT" && python3 -m nvol gen --lang cpp --kernels json,utf8,numbers,strings --out "$W/nvol/gen" > /dev/null)
cp "$W/nvol/gen/cpp/nvol.hpp" "$W/nvol/nvol_simdjson.hpp"
G="$ROOT/generated"
F="-O3 -DNDEBUG -std=c++17 -I$W/src/include -I$W/src/src"
( $CXX $F -fuse-ld=lld -o "$W/e2e-stock" "$HERE/e2e.cpp" "$W/src/src/simdjson.cpp" ) &
$CXX $F -DSIMDJSON_NVOL=1 -I"$W/nvol" -c -o "$W/nvol/e2e.o" "$HERE/e2e.cpp" &
$CXX $F -DSIMDJSON_NVOL=1 -I"$W/nvol" -c -o "$W/nvol/simdjson.o" "$W/src/src/simdjson.cpp" &
$CC -O2 -c -I"$G/c" -o "$W/nvol/c.o" "$G/c/nvol.c" &
wait
$CC -c -o "$W/nvol/a64-k.o" "$G/gas/nvol_aarch64_aapcs64.s"
$CC -O2 -c -I"$G/gas" -o "$W/nvol/a64-glue.o" "$G/gas/nvol.c"
$CXX -fuse-ld=lld -o "$W/e2e-c" "$W/nvol/e2e.o" "$W/nvol/simdjson.o" "$W/nvol/c.o"
$CXX -fuse-ld=lld -o "$W/e2e-asm" "$W/nvol/e2e.o" "$W/nvol/simdjson.o" "$W/nvol/a64-k.o" "$W/nvol/a64-glue.o"
J="$W/src/jsonexamples"
SMALL=$(find "$J" -maxdepth 1 -name '*.json' -size -900k | sort)
for b in stock c asm; do
    ( $RUN "$W/e2e-$b" dump arm64 "$J"/*.json; $RUN "$W/e2e-$b" fuzz arm64 1 "$N" $SMALL ) > "$W/$b.out" 2> "$W/$b.err" &
done
wait
rc=0
for b in c asm; do
    if [ -s "$W/stock.out" ] && cmp "$W/stock.out" "$W/$b.out"; then echo "arm64 $b: OK ($(tail -1 "$W/$b.err"))"; else echo "arm64 $b: FAIL"; rc=1; fi
done
if perf stat -e instructions:u true > /dev/null 2>&1; then
    ins() { perf stat -x, -e instructions:u $RUN "$@" 2>&1 > /dev/null | awk -F, '/instructions/ {print $1}'; }
    echo "host instructions per pass under QEMU (emulated):"
    for f in twitter citm_catalog; do for m in dom ondemand validate; do for b in stock c asm; do
        [ -f "$J/$f.json" ] || continue
        echo "$f $m $b $(ins "$W/e2e-$b" count arm64 24 $m "$J/$f.json") $(ins "$W/e2e-$b" count arm64 4 $m "$J/$f.json")"
    done; done; done | awk '{v = ($4 - $5) / 20; if ($3 == "stock") s = v; printf "%-13s %-9s %-6s %12.0f %+6.1f%%\n", $1, $2, $3, v, (v / s - 1) * 100}'
fi
exit $rc
