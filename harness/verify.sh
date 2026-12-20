#!/usr/bin/env bash
# Full verification of NVOL: every step must pass before a change is committed.
#
#   bash harness/verify.sh                    # all steps (the default; required to close an item)
#   bash harness/verify.sh pytest rust        # only these steps
#   bash harness/verify.sh --changed [REV]    # only the steps the changed files reach (below)
#   SKIP="rust-a64 odin-a64" bash harness/verify.sh
#   PYTEST_K="teddy" bash harness/verify.sh --changed   # -k for every pytest step
#
# --changed takes the files that differ from REV (default HEAD: the uncommitted changes,
# untracked files included; e.g. `--changed HEAD~1` checks the last commit) and maps them to
# steps:
#   nvol/ (the generator)                 check, pytest (it also checks generated/ is in sync), ct
#   generated/c/                          pytest, cpp-a64, asm-a64, ct
#   generated/cpp/                        cpp, cpp-a64, ct
#   generated/rust/                       rust, rust-a64, ct
#   generated/odin/                       odin, odin-a64, ct
#   generated/python/                     pytest
#   generated/nasm/, masm/, gas/ x86_64   asm, asm-sysv, pytest, ct
#   generated/gas/ aarch64, gas/nvol.c    asm-a64 (gas/nvol.c: also asm, asm-sysv)
#   tests/                                pytest, asm-sysv, asm-a64, ct
#   harness/rust/, harness/run-aarch64.sh rust, rust-a64
#   harness/odin/                         odin, odin-a64
#   harness/cpp/                          cpp, cpp-a64, asm-a64 (the aarch64 sysroot)
#   harness/asm/run-sysv.sh               asm-sysv
#   harness/asm/run-a64.sh                asm-a64
#   harness/asm/assemble.py, build_msvc.py, smoke.py   asm, asm-sysv, asm-a64
#   harness/ct/                           ct
#   docs/, *.md, archive/ (nothing builds it), harness/*-e2e/, the measurement tools in
#   harness/asm/ and harness/parity/, harness/c/compile_commands.py       nothing
#   anything else (harness/verify.sh, pyproject.toml, ...)            every step
# A generator change regenerates generated/, so the languages it touched show up there.
# Steps a selection leaves out are "not selected", not failures.
#
# Steps (names usable in SKIP and as arguments):
#   check     python -m nvol check: kernels (IR) vs oracle, x86_64 and aarch64
#   pytest    the generated C via ctypes, on the forced CPU paths
#   c-clang   the whole pytest suite with Clang as the C compiler (NVOL_CC=clang):
#             harness/c/run-clang.sh, natively on Linux or through WSL (needs clang there)
#   c-msvc    the native C suite with MSVC (NVOL_CC=cl: the library built by cl /W4 /WX in
#             vcvars64's environment, found with vswhere); native Windows only
#   cpp       the generated C++ header compiles (raw layer C++17, wrappers C++20) and
#             harness/cpp/smoke.cpp (the C++20 wrappers) builds and passes, native
#   cpp-a64   the generated C and C++ for aarch64: compiled with clang -Werror, smoke.cpp
#             linked statically and run under QEMU (harness/cpp/run-aarch64.sh; needs
#             harness/cpp/setup-aarch64-sysroot.sh once, in Alpine)
#   rust      harness/rust: cargo test, native
#   rust-a64  harness/rust for aarch64 under QEMU (emulated: correctness only)
#   odin      harness/odin/tests, native (every forced x86 path)
#   odin-a64  harness/odin/tests for aarch64 under QEMU
#   asm       the committed generated/nasm, generated/masm and generated/gas (NVOL's own
#             x86_64 assembly, Win64) assembled with NASM, ml64 and GNU as
#             (harness/asm/assemble.py), each linked with the C glue by gcc and by MSVC
#             (cl + link.exe, found with vswhere: harness/asm/build_msvc.py) and smoke-tested
#             (harness/asm/smoke.py); native Windows only (the pytest step already runs every
#             asm test, all three syntaxes, natively)
#   asm-sysv  the same under System V for NASM and GNU as: harness/asm/run-sysv.sh, natively
#             on Linux or through WSL (needs nasm, binutils, gcc, python3, pytest there),
#             smoke plus every asm test of pytest
#   asm-a64   NVOL's own aarch64 assembly (GNU as syntax, AAPCS64): harness/asm/run-a64.sh in
#             Alpine (WSL or native; needs harness/cpp/setup-aarch64-sysroot.sh once): GNU as
#             and Clang give the same bytes, the committed generated/gas library built and
#             smoke-tested, then test_asm and the native suites under QEMU (emulated:
#             correctness only)
#   ct        constant time, the third layer of docs/CRYPTO_API.md: harness/ct/run-valgrind.sh,
#             the ct functions of the C (GCC, Clang), C++, NVOL's System V assembly (NASM,
#             GNU as), Rust and Odin run under valgrind memcheck with their secrets marked
#             undefined; natively on Linux or through WSL (CT_DISTRO, default archlinux:
#             needs valgrind, gcc, g++, clang, nasm, binutils, rustc, odin there)
#
# A step passes only on exit status 0 of its own command; nothing is decided by
# reading its output. A step that cannot run (tool missing) is SKIPPED and makes
# the whole run fail unless it was asked for in SKIP.
#
# QEMU: qemu-aarch64 from PATH, else through WSL (WSL_DISTRO, default Alpine);
# override with QEMU="...".
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
STEPS="check pytest c-clang c-msvc cpp cpp-a64 rust rust-a64 odin odin-a64 asm asm-sysv asm-a64 ct"

# the files that differ from $1 (tracked changes and untracked files) -> the steps they reach
changed_steps() {
    # --no-renames: a move (git mv nvol/x.py archive/) lists its source too, not only the
    # destination that reaches no step; a git error (a bad revision) fails (audit A11)
    local rev=$1 f out="" files
    files=$(git diff --name-only --no-renames "$rev" --) || return 1
    files+=$'\n'$(git ls-files --others --exclude-standard) || return 1
    for f in $(echo "$files" | sort -u); do
        case $f in
            # odin, odin-a64: tests/odin_prims.py prints its functions with nvol's Odin backend
            nvol/*)                              out+=" check pytest c-clang c-msvc asm-a64 ct odin odin-a64" ;;
            generated/c/*)                       out+=" pytest c-clang c-msvc cpp-a64 asm-a64 ct" ;;
            generated/cpp/*)                     out+=" pytest cpp cpp-a64 ct" ;;
            generated/rust/*)                    out+=" pytest rust rust-a64 ct" ;;
            generated/odin/*)                    out+=" pytest odin odin-a64 ct" ;;
            generated/python/*)                  out+=" pytest" ;;
            generated/gas/nvol.c|generated/gas/nvol.h)  out+=" pytest asm asm-sysv asm-a64 ct" ;;
            generated/gas/*aarch64*)             out+=" pytest asm-a64" ;;
            generated/nasm/*|generated/masm/*|generated/gas/*)  out+=" asm asm-sysv pytest ct" ;;
            tests/odin_prims.py|tests/test_prims.py)
                                                 out+=" pytest c-clang c-msvc asm-sysv asm-a64 ct odin odin-a64" ;;
            tests/*)                             out+=" pytest c-clang c-msvc asm-sysv asm-a64 ct" ;;
            harness/rust/*|harness/run-aarch64.sh)  out+=" rust rust-a64" ;;
            harness/odin/*)                      out+=" odin odin-a64" ;;
            harness/cpp/*)                       out+=" cpp cpp-a64 asm-a64" ;;
            harness/asm/run-sysv.sh)             out+=" asm-sysv" ;;
            harness/c/run-clang.sh)              out+=" c-clang" ;;
            harness/asm/run-a64.sh)              out+=" asm-a64" ;;
            harness/ct/*)                        out+=" ct" ;;
            harness/asm/build_msvc.py)           out+=" asm asm-sysv asm-a64 c-msvc" ;;
            harness/asm/assemble.py|harness/asm/smoke.py)
                                                 out+=" asm asm-sysv asm-a64" ;;
            docs/*|*.md|archive/*|harness/*-e2e/*|harness/asm/*|harness/parity/*|harness/c/compile_commands.py) ;;
            *)                                   out+=" $STEPS" ;;
        esac
    done
    echo "$out"
}

SELECTED=""
if [ $# -gt 0 ] && [ "$1" = --changed ]; then
    REV=${2:-HEAD}
    SELECTED=$(changed_steps "$REV") || { echo "--changed $REV: git diff failed (not a revision?)"; exit 2; }
    if [ -z "${SELECTED// /}" ]; then
        echo "--changed $REV: no file reaches a step; nothing to verify"
        exit 0
    fi
    echo "--changed $REV: steps$(for s in $STEPS; do [[ " $SELECTED " == *" $s "* ]] && printf ' %s' "$s"; done)"
elif [ $# -gt 0 ]; then
    for s in "$@"; do
        [[ " $STEPS " == *" $s "* ]] || { echo "unknown step: $s (steps: $STEPS)"; exit 2; }
    done
    SELECTED="$*"
fi
SELECTED=" $SELECTED "

LOG="$(mktemp -d)"
SKIP=" ${SKIP:-} "
CXX=${CXX:-g++}
PY=${PY:-python}
PYTEST_K=${PYTEST_K:-}
export PYTEST_K
# a pytest skip fails its step unless its reason is one the step expects (tests/conftest.py,
# audit A12): a missing assembler or compiler must not pass as "ok"
export NVOL_STRICT_SKIPS=1
WSLENV="${WSLENV:+$WSLENV:}PYTEST_K/u:NVOL_STRICT_SKIPS/u:NVOL_ALLOWED_SKIPS/u"     # into WSL for run-sysv.sh and run-a64.sh
export WSLENV
if [ -z "${QEMU:-}" ]; then
    if command -v qemu-aarch64 >/dev/null 2>&1; then QEMU=qemu-aarch64
    elif command -v wsl >/dev/null 2>&1; then QEMU="wsl -d ${WSL_DISTRO:-Alpine} -- qemu-aarch64"
    fi
fi
export QEMU

failed=()
skipped=()
passed=()

# step NAME REQUIRED_TOOL COMMAND...
step() {
    local name=$1 tool=$2; shift 2
    if [ -n "${SELECTED// /}" ] && [[ "$SELECTED" != *" $name "* ]]; then
        echo "=== $name: not selected"
        return
    fi
    if [[ "$SKIP" == *" $name "* ]]; then
        echo "=== $name: skipped (SKIP)"
        return
    fi
    if [ -n "$tool" ] && ! command -v "$tool" >/dev/null 2>&1; then
        echo "=== $name: SKIPPED ($tool not found)"
        skipped+=("$name")
        return
    fi
    local t0=$SECONDS
    if "$@" >"$LOG/$name.log" 2>&1; then
        echo "=== $name: ok ($((SECONDS - t0)) s)"
        passed+=("$name")
    else
        echo "=== $name: FAILED (exit $?, $((SECONDS - t0)) s)"
        tail -n 30 "$LOG/$name.log" | sed 's/^/    /'
        failed+=("$name")
    fi
}

cpp_header() {
    local tu='#include <nvol.hpp>
int main() { return 0; }'
    echo "$tu" | "$CXX" -x c++ -std=c++17 -Wall -Wextra -Werror -I"$ROOT/generated/cpp" -fsyntax-only - &&
    echo "$tu" | "$CXX" -x c++ -std=c++20 -Wall -Wextra -Werror -I"$ROOT/generated/cpp" -fsyntax-only - &&
    "$CXX" -std=c++20 -O2 -Wall -Wextra -Werror -DNVOL_TESTING "$ROOT/harness/cpp/smoke.cpp" -o "$LOG/smoke.exe" &&
    "$LOG/smoke.exe" &&
    cpp_two_units
}

# Two units, one with -mavx2, both calling a dispatched function: they must define no NVOL
# symbol in common, or the linker may keep the AVX2 unit's copy of a baseline entry (audit A8).
cpp_two_units() {
    local f='#include <nvol.hpp>
const std::uint8_t *F(const std::uint8_t *a, const std::uint8_t *b) { return nvol::raw::nvol_memchr2_raw(1, 2, a, b); }'
    local shared
    echo "${f/F(/base(}" | "$CXX" -x c++ -std=c++17 -O0 -c -I"$ROOT/generated/cpp" -o "$LOG/base.o" - &&
    echo "${f/F(/wide(}" | "$CXX" -x c++ -std=c++17 -O0 -mavx2 -c -I"$ROOT/generated/cpp" -o "$LOG/wide.o" - &&
    nm --defined-only "$LOG/base.o" | awk '{print $NF}' | grep nvol | sort -u > "$LOG/base.sym" &&
    nm --defined-only "$LOG/wide.o" | awk '{print $NF}' | grep nvol | sort -u > "$LOG/wide.sym" &&
    [ -s "$LOG/base.sym" ] && [ -s "$LOG/wide.sym" ] || { echo "two units: no NVOL symbol found"; return 1; }
    shared=$(comm -12 "$LOG/base.sym" "$LOG/wide.sym")
    if [ -n "$shared" ]; then echo "NVOL symbols defined in both units:"; echo "$shared" | head; return 1; fi
    echo "two units (-mavx2 and not): no NVOL definition in common"
}

# a script meant for Linux: directly when QEMU is native, through WSL otherwise
linux_sh() {
    local script=$1
    if [[ "$QEMU" == wsl* ]]; then
        local win path
        win=$(cygpath -w "$script" 2>/dev/null || echo "$script")
        path=$(echo "$win" | sed -E 's#^([A-Za-z]):#/mnt/\L\1#; s#\\#/#g')
        MSYS_NO_PATHCONV=1 wsl -d "${WSL_DISTRO:-Alpine}" -- sh "$path"
    else
        sh "$script"
    fi
}
cpp_a64() { need_qemu && linux_sh "$ROOT/harness/cpp/run-aarch64.sh"; }

# --cfg nvol_testing: the test hook, so every x86 path runs (audit A24)
rust_native() { (cd "$ROOT/harness/rust" && RUSTFLAGS="${RUSTFLAGS:-} --cfg nvol_testing" cargo test --release); }

need_qemu() {
    if [ -z "${QEMU:-}" ]; then echo "no qemu-aarch64 and no WSL (set QEMU)"; return 1; fi
}
rust_a64() { need_qemu && bash "$ROOT/harness/run-aarch64.sh"; }
asm_win() {
    local syntax d ext
    for syntax in nasm masm gas; do
        d="$LOG/asm-$syntax"
        ext=asm; [ "$syntax" = gas ] && ext=s
        mkdir -p "$d"
        "$PY" "$ROOT/harness/asm/assemble.py" "$syntax" \
            "$ROOT/generated/$syntax/nvol_x86_64_win64.$ext" "$d/kernels.obj" win64 &&
        gcc -static -O2 -Wall -Wextra -Werror -std=c99 -shared -DNVOL_BUILD_DLL -DNVOL_TESTING \
            -o "$d/nvol_gcc.dll" "$ROOT/generated/$syntax/nvol.c" "$d/kernels.obj" &&
        "$PY" "$ROOT/harness/asm/smoke.py" "$d/nvol_gcc.dll" &&
        "$PY" "$ROOT/harness/asm/build_msvc.py" "$d/kernels.obj" "$d/nvol_msvc.dll" "$syntax" &&
        "$PY" "$ROOT/harness/asm/smoke.py" "$d/nvol_msvc.dll" || return 1
    done
}
asm_sysv() {
    if [[ "$(uname -s)" == Linux ]]; then sh "$ROOT/harness/asm/run-sysv.sh"
    elif command -v wsl >/dev/null 2>&1; then linux_sh "$ROOT/harness/asm/run-sysv.sh"
    else echo "no Linux and no WSL"; return 1
    fi
}
c_clang() {
    if [[ "$(uname -s)" == Linux ]]; then sh "$ROOT/harness/c/run-clang.sh"
    elif command -v wsl >/dev/null 2>&1; then linux_sh "$ROOT/harness/c/run-clang.sh"
    else echo "no Linux and no WSL"; return 1
    fi
}
# the native C suite only: the asm backends' glue is gcc's and MSVC's in the asm step
c_msvc() {
    [[ "$(uname -s)" == MINGW* || "$(uname -s)" == MSYS* ]] || { echo "MSVC: native Windows only"; return 1; }
    local k="not nasm and not masm and not gas and not test_asm"
    [ -n "$PYTEST_K" ] && k="($k) and ($PYTEST_K)"
    if "$PY" -c "import xdist" 2>/dev/null; then NVOL_CC=cl "$PY" -m pytest -q -n auto -k "$k" tests
    else NVOL_CC=cl "$PY" -m pytest -q -k "$k" tests
    fi
}
# -o:speed and -o:none: at -o:none Odin inlines nothing, so a value crossing a #force_inline
# proc is really passed (audit A3, A15: a downstream -debug build is -o:none)
# then the Odin lowerings, primitive by primitive, against the interpreter (tests/odin_prims.py,
# audit A16), at the same two levels
odin_native() {
    local o P
    P=$(mktemp -d) && "$PY" "$ROOT/tests/odin_prims.py" "$P" || return 1
    P=$(cygpath -m "$P" 2>/dev/null || echo "$P")
    for o in speed none; do
        echo "--- odin -o:$o"
        odin run "$ROOT/harness/odin/tests" -collection:nvol="$ROOT/generated" -o:$o || return 1
        (cd "$P" && odin run main -collection:prims="$P" -o:$o) || return 1
    done
}
odin_a64() { need_qemu && bash "$ROOT/harness/odin/run-aarch64.sh"; }
asm_a64() { need_qemu && linux_sh "$ROOT/harness/asm/run-a64.sh"; }
# valgrind, rustc and odin: in archlinux, not in Alpine (WSL_DISTRO, the QEMU steps' distro)
ct_valgrind() {
    local script="$ROOT/harness/ct/run-valgrind.sh"
    if [[ "$(uname -s)" == Linux ]]; then sh "$script"
    elif command -v wsl >/dev/null 2>&1; then
        local win path
        win=$(cygpath -w "$script" 2>/dev/null || echo "$script")
        path=$(echo "$win" | sed -E 's#^([A-Za-z]):#/mnt/\L\1#; s#\\#/#g')
        MSYS_NO_PATHCONV=1 wsl -d "${CT_DISTRO:-archlinux}" -- sh "$path"
    else echo "no Linux and no WSL"; return 1
    fi
}

# one worker per CPU when pytest-xdist is installed (each worker builds its own libraries);
# PYTEST_K narrows it to the tests whose names match that -k expression
pytest_native() {
    local k=()
    [ -n "$PYTEST_K" ] && k=(-k "$PYTEST_K")
    if "$PY" -c "import xdist" 2>/dev/null; then "$PY" -m pytest -q -n auto "${k[@]}" tests
    else "$PY" -m pytest -q "${k[@]}" tests
    fi
}

step check    "$PY"   "$PY" -m nvol check
step pytest   "$PY"   pytest_native
step c-clang  ""      c_clang
step c-msvc   "$PY"   c_msvc
step cpp      "$CXX"  cpp_header
step cpp-a64  ""     cpp_a64
step rust     cargo   rust_native
step rust-a64 cargo   rust_a64
step odin     odin    odin_native
step odin-a64 odin    odin_a64
step asm      nasm    asm_win
step asm-sysv ""      asm_sysv
step asm-a64  ""      asm_a64
step ct       ""      ct_valgrind

echo
echo "passed:  ${passed[*]:-none}"
[ ${#skipped[@]} -gt 0 ] && echo "skipped: ${skipped[*]} (not requested: counts as a failure)"
[ ${#failed[@]} -gt 0 ] && echo "FAILED:  ${failed[*]}  (logs in $LOG)"
if [ -n "${SELECTED// /}" ]; then
    echo "(a selection: only the steps above ran; the full run is still the one that closes an item)"
fi
if [ ${#failed[@]} -eq 0 ] && [ ${#skipped[@]} -eq 0 ]; then
    echo "overall: OK"
    rm -rf "$LOG"
    exit 0
fi
echo "overall: FAIL"
exit 1
