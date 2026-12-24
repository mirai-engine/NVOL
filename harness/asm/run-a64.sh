#!/bin/sh
# NVOL's own aarch64 assembly (A64, AAPCS64, GNU as syntax), the `asm-a64` step of
# harness/verify.sh. With no arguments:
#   1. one reference: the library assembled by GNU as (binutils-aarch64) and by Clang gives the
#      same bytes, the same unwind rules, and the function sizes NVOL predicts
#      (python3 -m nvol.asm.samebytes aapcs64, natively);
#   2. the committed generated/gas/nvol_aarch64_aapcs64.s and nvol.c, built as a user builds
#      them (cross clang, a shared object), smoke-tested under QEMU (harness/asm/smoke.py);
#   3. pytest with NVOL_ARCH=aarch64, each test once, in two parts (NVOL_A64_PART in
#      tests/conftest.py), so that only aarch64 code is emulated:
#      native: tests/test_asm.py (every function and NEON primitive against the interpreter) and
#      test_asm_fuzz.py (random IR programs through the A64 backend), whose calls go to
#      harness/asm/a64_runner.c under QEMU, and every test that calls no library;
#      emulated: the aarch64 Python of the sysroot runs test_prims.py (the C lowerings of the
#      NEON primitives) and the native suites (differential, byteset, memmem, Teddy, the
#      cryptography) over the C and over the assembly (conftest backend gas-a64), through
#      ctypes. Inside the tests the native clang cross-compiles (a process under qemu-user
#      runs a native binary directly).
# With arguments, only step 3, over those test files and pytest arguments.
#
#   sh harness/asm/run-a64.sh [test files and pytest arguments]   # inside Alpine (WSL or native)
#
# Needs harness/cpp/setup-aarch64-sysroot.sh once (clang, lld, qemu-aarch64, binutils-aarch64,
# the sysroot with python3 and py3-pytest) and a native python3 with pytest. QEMU is emulation: this
# proves correctness, not speed.
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
R=${SYSROOT:-/opt/sysroot-aarch64}
export NVOL_ARCH=aarch64
export NVOL_A64_CC="clang --target=aarch64-alpine-linux-musl --sysroot=$R"
export NVOL_A64_QEMU="qemu-aarch64 -L $R"
export PYTHONDONTWRITEBYTECODE=1
cd "$ROOT"
if [ $# -eq 0 ]; then
    NVOL_ARCH= python3 -m nvol.asm.samebytes aapcs64
    W="$(mktemp -d)"
    trap 'rm -rf "$W"' EXIT
    $NVOL_A64_CC -c -o "$W/kernels.o" generated/gas/nvol_aarch64_aapcs64.s
    $NVOL_A64_CC -fuse-ld=lld -O2 -fPIC -Wall -Wextra -Werror -std=c99 -shared -DNVOL_TESTING \
        -o "$W/libnvol_a64.so" generated/gas/nvol.c "$W/kernels.o"
    qemu-aarch64 -L "$R" "$R/usr/bin/python3" harness/asm/smoke.py "$W/libnvol_a64.so"
    set -- tests/test_asm.py tests/test_asm_fuzz.py tests/test_prims.py tests/test_differential.py tests/test_byteset.py \
        tests/test_memmem.py tests/test_teddy.py tests/test_chacha.py tests/test_salsa.py tests/test_poly1305.py \
        tests/test_aead.py tests/test_secretbox.py tests/test_aes.py tests/test_gcm.py tests/test_xts.py tests/test_aegis.py tests/test_blake3.py tests/test_blake2.py tests/test_ct.py \
        tests/test_fft.py tests/test_conv.py tests/test_fixed.py tests/test_gs7.py tests/test_turns.py tests/test_mollify27.py tests/test_transpose.py tests/test_biquad8.py tests/test_rfft.py tests/test_shallow.py tests/test_convert.py tests/test_fwht16.py tests/test_json.py tests/test_utf8.py tests/test_numbers.py tests/test_strings.py
fi
if [ -n "${PYTEST_K:-}" ]; then set -- "$@" -k "$PYTEST_K"; fi     # verify.sh's PYTEST_K
# the generated sources, before the emulated Python would need ten times as long for them
NVOL_ARCH= python3 tests/gencache.py aapcs64 &
NVOL_ARCH= python3 tests/gencache.py langs
wait $!

# pytest's 5 is "no test collected": right for one part of a selection, not for both
ran=0
part() {
    rc=0
    "$@" || rc=$?
    case $rc in 0) ran=1 ;; 5) ;; *) exit $rc ;; esac
}
echo "--- native Python, the calls under QEMU"
N=""       # one worker per CPU with pytest-xdist
if python3 -c "import xdist" 2>/dev/null; then N="-n $(nproc)"; fi
part env NVOL_A64_PART=native python3 -m pytest -q -p no:cacheprovider $N "$@"

echo "--- aarch64 Python under QEMU"
# one QEMU process per CPU when the sysroot has pytest-xdist (QEMU user mode is single-threaded).
# Each worker is started through qemu-aarch64 too: without binfmt_misc (WSL) the aarch64
# python cannot be exec'd directly, and a process under qemu-user runs a native binary
if qemu-aarch64 -L "$R" "$R/usr/bin/python3" -c "import xdist" 2>/dev/null; then
    set -- --dist load --tx "$(nproc)*popen//python=qemu-aarch64 -L $R $R/usr/bin/python3" "$@"
fi
part env NVOL_A64_PART=emulated qemu-aarch64 -L "$R" "$R/usr/bin/python3" -m pytest -q -p no:cacheprovider "$@"
[ $ran = 1 ] || { echo "no test selected in either part" >&2; exit 5; }
