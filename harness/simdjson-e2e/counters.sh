#!/bin/sh
# Instructions and cycles per parse (user mode, harness/parity/count.c): simdjson stock against
# each build on NVOL, with e2e.cpp's `count`; (N passes - none) / N, the best of R.
#
#   sh counters.sh [builds] [files]      after setup.sh, on an idle machine
#   env: W, CXX (g++), R (7), MODES ("dom ondemand validate"), IMPLS ("haswell westmere"), MB (work
#        per run, 30). C++ and Rust have no test hook: they run on haswell only
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
W=${W:-${E2E:-$HOME/e2e}/simdjson}
CXX=${CXX:-g++}
R=${R:-7}
MB=${MB:-30}
BUILDS=${1:-"gcc clang gxx clangxx rust odin asm"}
FILES=${2:-"twitter citm_catalog"}
gcc -O2 -o "$W/count" "$HERE/../parity/count.c"
"$W/count" true > /dev/null || { echo "no hardware counters here (perf_event_open)" >&2; exit 1; }
one() {     # build impl mode file n path
    i=0
    while [ $i -lt "$R" ]; do
        echo "$(NVOL_PATH=$6 "$W/count" "$W/e2e-$1-$CXX" count "$2" "$5" "$3" "$4")" \
             "$(NVOL_PATH=$6 "$W/count" "$W/e2e-$1-$CXX" count "$2" 0 "$3" "$4")"
        i=$((i + 1))
    done | awk -v n="$5" '{a = $1 - $3; b = $2 - $4} NR == 1 || a < i {i = a} NR == 1 || b < c {c = b} END {print i / n, c / n}'
}
printf '%-9s %-13s %-9s %-8s %12s %12s %8s %8s\n' impl file mode build instr cycles d-instr d-cycles
for impl in ${IMPLS:-haswell westmere}; do
    path=; [ "$impl" = westmere ] && path=2
    for f in $FILES; do
        size=$(wc -c < "$W/corpus/$f.json")
        n=$((MB * 1000000 / size + 1))
        for m in ${MODES:-dom ondemand validate}; do
            k=$n; [ "$m" = validate ] && k=$((n * 16))      # a tenth of a parse: more passes
            s=$(one stock "$impl" "$m" "$W/corpus/$f.json" "$k" "")
            for b in stock $BUILDS; do
                case "$impl $b" in "westmere gxx"|"westmere clangxx"|"westmere rust") continue ;; esac
                if [ "$b" = stock ]; then v=$s; else v=$(one "$b" "$impl" "$m" "$W/corpus/$f.json" "$k" "$path"); fi
                echo "$impl $f $m $b $v $s" | awk '{printf "%-9s %-13s %-9s %-8s %12.0f %12.0f %+7.1f%% %+7.1f%%\n", $1, $2, $3, $4, $5, $6, ($5 / $7 - 1) * 100, ($6 / $8 - 1) * 100}'
            done
        done
    done
done
