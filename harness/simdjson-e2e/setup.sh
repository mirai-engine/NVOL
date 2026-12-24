#!/bin/sh
# simdjson 5.2.0 end to end on NVOL, inside Linux (WSL). The patch replaces, under SIMDJSON_NVOL,
# what simdjson hand-writes with intrinsics on the parser's path, for each architecture:
#   stage 1 (json_structural_indexer::index, with its UTF-8 check)   nvol_json_index_raw
#   validate_utf8                                                    nvol_utf8_valid
#   is_made_of_eight_digits_fast, parse_eight_digits_unrolled        nvol_is/parse_eight_digits
#   backslash_and_quote::copy_and_find                               nvol_json_copy_and_find
# The first two are C symbols, so any language's build of NVOL is linked (nvol-lib.sh); the last
# two are inlined from the generated C++ header, as simdjson's own are inlined. Without
# SIMDJSON_NVOL the patch changes nothing: the same tree gives the stock library.
#
#   sh setup.sh <simdjson git repo> [builds]     default builds: "gcc clang gxx clangxx rust odin asm"
#   env: W (default ${E2E:-$HOME/e2e}/simdjson), CXX (what builds simdjson itself, default g++)
#
# Leaves $W/src (the patched tree), $W/nvol (header and libraries), $W/e2e-stock-$CXX and one
# $W/e2e-<build>-$CXX per build, and $W/corpus.
set -e
SRC=${1:?usage: setup.sh <simdjson git repo> [builds]}
BUILDS=${2:-"gcc clang gxx clangxx rust odin asm"}
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
W=${W:-${E2E:-$HOME/e2e}/simdjson}
CXX=${CXX:-g++}
TAG=v5.2.0
mkdir -p "$W/nvol" "$W/corpus"
if [ ! -d "$W/src" ] || [ -n "$FRESH" ]; then
    rm -rf "$W/src"
    git -c core.autocrlf=false clone -q "$SRC" "$W/src"
    (cd "$W/src" && git checkout -q $TAG && tr -d '\r' < "$HERE/simdjson-5.2.0.patch" | git apply)
fi
cp "$W"/src/jsonexamples/*.json "$W/corpus/"
# the four families alone: simdjson.h includes it in every unit
(cd "$ROOT" && python3 -m nvol gen --lang cpp --kernels json,utf8,numbers,strings --out "$W/nvol/gen" > /dev/null)
cp "$W/nvol/gen/cpp/nvol.hpp" "$W/nvol/nvol_simdjson.hpp"
gcc -O2 -c -o "$W/nvol/path.o" "$HERE/path.c"
FLAGS="-O3 -DNDEBUG -std=c++17 -I$W/src/include -I$W/src/src"
( $CXX $FLAGS -o "$W/e2e-stock-$CXX" "$HERE/e2e.cpp" "$W/src/src/simdjson.cpp" -lpthread ) &
NF="$FLAGS -DSIMDJSON_NVOL=1 -I$W/nvol"
$CXX $NF -c -o "$W/nvol/e2e-$CXX.o" "$HERE/e2e.cpp" &
$CXX $NF -c -o "$W/nvol/simdjson-$CXX.o" "$W/src/src/simdjson.cpp" &
wait
for b in $BUILDS; do
    sh "$HERE/nvol-lib.sh" "$b" "$W/nvol"
    $CXX -o "$W/e2e-$b-$CXX" "$W/nvol/e2e-$CXX.o" "$W/nvol/simdjson-$CXX.o" "$W/nvol/path.o" \
        "$W/nvol/libnvol-$b.a" -lpthread -ldl -lm
done
echo "built $W/e2e-stock-$CXX and e2e-{$(echo $BUILDS | tr ' ' ',')}-$CXX"
