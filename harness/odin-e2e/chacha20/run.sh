#!/usr/bin/env bash
# PENDING C3's audit of Odin's ChaCha20 (odin-lang/Odin#7780): main.odin built with each Odin
# given and each optimization level, one line per build. A build that crashes says so (the
# bug's other face: the stale pointer is sometimes 0); then each implementation runs alone.
#
#   bash harness/odin-e2e/chacha20/run.sh ODIN [ODIN ...]
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$(cd "$HERE/../../.." && pwd)/generated"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
for odin in "$@"; do
    ver="$("$odin" version | awk '{print $NF}')"
    for opt in "-debug" "-o:none" "-o:minimal" "-o:speed"; do
        exe="$OUT/audit.exe"
        rm -f "$exe"
        # shellcheck disable=SC2086
        if ! "$odin" build "$HERE" -collection:nvol="$G" $opt -out:"$exe" > "$OUT/build.log" 2>&1; then
            echo "$ver $opt: build failed: $(tail -1 "$OUT/build.log")"
            continue
        fi
        res="$("$exe" 2>&1)"
        rc=$?
        if [ $rc -gt 1 ] || [ -z "$res" ]; then
            echo "$ver $opt: crashed (exit $rc) $res"
            for impl in Portable Simd128 Simd256; do     # which implementation crashes
                r="$("$exe" $impl 2>&1)"
                c=$?
                if [ $c -gt 1 ] || [ -z "$r" ]; then r="crashed (exit $c)"; fi
                echo "    $impl alone: $r"
            done
        else
            echo "$ver $opt: $res"
        fi
    done
done
