#!/bin/sh
# The stock simdjson and each build on NVOL give the same documents and the same errors: every
# file of the corpus, then N mutations of each small one (default 3000), through the DOM,
# On-Demand, validate_utf8 and parse_many (e2e.cpp), on every implementation this CPU runs.
#
#   sh check.sh [builds]       after setup.sh; env: W, CXX, N, SEED, EXTRA (more directories whose
#                              .json files are compared too: rapidjson's bin/, simdjson-data)
W=${W:-${E2E:-$HOME/e2e}/simdjson}
CXX=${CXX:-g++}
N=${N:-3000}
SEED=${SEED:-1}
BUILDS=${1:-"gcc clang gxx clangxx rust odin asm"}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
find "$W/corpus" $EXTRA -name '*.json' -type f -print0 | sort -z > "$T/files"
dump() { xargs -0 "$1" dump "$2" < "$T/files"; }
SMALL=$(find "$W/corpus" -name '*.json' -size -900k | sort)
rc=0
for impl in haswell westmere; do
    path=; [ $impl = westmere ] && path=2
    dump "$W/e2e-stock-$CXX" $impl > "$T/stock.dump" || exit 1
    "$W/e2e-stock-$CXX" fuzz $impl "$SEED" "$N" $SMALL > "$T/stock.fuzz" 2> "$T/stock.err" || exit 1
    echo "$impl: stock, $(wc -l < "$T/stock.dump") files; fuzz: $(cat "$T/stock.err")"
    for b in $BUILDS; do
        ( ok=OK
          NVOL_PATH=$path; export NVOL_PATH; dump "$W/e2e-$b-$CXX" $impl > "$T/$b.dump" || ok=FAIL
          NVOL_PATH=$path "$W/e2e-$b-$CXX" fuzz $impl "$SEED" "$N" $SMALL > "$T/$b.fuzz" 2> /dev/null || ok=FAIL
          cmp "$T/stock.dump" "$T/$b.dump" && cmp "$T/stock.fuzz" "$T/$b.fuzz" || ok=FAIL
          [ $ok = OK ] || touch "$T/failed"
          echo "$impl $b: $ok" ) &
    done
    wait
done
[ ! -e "$T/failed" ] && echo "overall: OK" || { echo "overall: FAIL"; rc=1; }
exit $rc
