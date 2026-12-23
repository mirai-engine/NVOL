#!/bin/sh
# The first call of the Odin package from several threads, under ThreadSanitizer (main.odin).
#   needs: odin, and LLVM's compiler-rt (Linux)
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$(cd "$HERE/../../.." && pwd)/generated"
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
for testing in false true; do
    "${ODIN:-odin}" build "$HERE" -collection:nvol="$G" -define:NVOL_TESTING=$testing \
        -o:speed -debug -sanitize:thread -out:"$W/race"
    # -R: a fixed address space, which ThreadSanitizer needs on recent kernels
    echo "NVOL_TESTING=$testing"
    setarch -R "$W/race"
done
