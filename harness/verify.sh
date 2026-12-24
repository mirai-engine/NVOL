#!/usr/bin/env bash
# Full verification of NVOL: every step must pass before a change is committed.
#
#   bash harness/verify.sh                    # all steps (the default; required to close an item)
#   bash harness/verify.sh pytest rust        # only these steps
#   bash harness/verify.sh --changed [REV]    # only the steps the changed files reach (below)
#   SKIP="rust-a64 odin-a64" bash harness/verify.sh
#   PYTEST_K="teddy" bash harness/verify.sh --changed   # -k for every pytest step
#   bash harness/verify.sh --plan [REV]       # print the steps and scope --changed would use
#   bash harness/verify.sh --family chacha    # every step, narrowed to one algorithm family
#   bash harness/verify.sh --family chacha --plan   # print its kernels and scope (tests/test_verify_plan.py)
#   bash harness/verify.sh --plan-files F...  # the same for a list of files (tests/test_verify_plan.py)
#   PARALLEL=1 bash harness/verify.sh         # the Linux/WSL steps beside the native ones
#
# Scope (verify-1): when every changed file is a kernel (nvol/kernels/<k>.py), a test file
# (tests/test_<x>.py), generated/ regenerated from such a kernel, or docs, --changed also sets
# PYTEST_K to the suites they reach (kernel_terms below), so the long steps (pytest, c-clang,
# c-msvc, asm-sysv, asm-a64) run those suites only; anything shared keeps the whole suites.
# NVOL_SCOPE=0 or an explicit PYTEST_K turns it off. A scoped run is for intermediate
# commits: the full run (no --changed) is the one that closes an item and precedes a merge
# to main (verify-4).
# Family (PENDING 54, CONTRIBUTING "Tests and benchmarks go by algorithm family"): --family F
# runs every step, every language and syntax, narrowed to F: PYTEST_K to F's suites
# (kernel_terms) and `nvol check --kernels` to F's kernels and what they need
# (family_kernels). On one machine it closes an item that changes only F; a change to shared
# code runs the whole suite once before the merge to main. --changed stays the mode for bulk
# work spread over several machines.
# Logs (verify-3): every run keeps its step logs and verify.out in
# harness/logs/<date>-<commit>/ (untracked; the last 30 runs; NVOL_LOGS moves them).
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
#   harness/asm/run-a64.sh, a64_runner.c  asm-a64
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
#   odin      harness/odin/coexist (odin check, four targets), harness/odin/tests, native
#             (every forced x86 path); harness/odin/race, the first call from several
#             threads under ThreadSanitizer (natively on Linux or through WSL)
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

# the files that differ from $1 (tracked changes and untracked files)
changed_files() {
    # --no-renames: a move (git mv nvol/x.py archive/) lists its source too, not only the
    # destination that reaches no step; a git error (a bad revision) fails (audit A11)
    local rev=$1 files
    files=$(git diff --name-only --no-renames "$rev" --) || return 1
    files+=$'\n'$(git ls-files --others --exclude-standard) || return 1
    echo "$files" | sort -u
}

# files (one per line, on stdin) -> the steps they reach
changed_steps() {
    local f out=""
    while read -r f; do
        [ -n "$f" ] || continue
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
            harness/asm/run-a64.sh|harness/asm/a64_runner.c)  out+=" asm-a64" ;;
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

# verify-1: the pytest -k of the suites a kernel's change reaches (the steps that honour
# PYTEST_K: pytest, c-clang, c-msvc, asm-sysv, asm-a64). pytest's -k matches file and test
# names, test_asm's ids carry each function's name, and test_generated_sync always runs.
kernel_terms() {
    case $1 in
        memchr)   echo "memchr or differential" ;;
        count)    echo "count or differential" ;;
        ascii)    echo "ascii or differential" ;;
        memmem|rank) echo "memmem" ;;
        teddy)    echo "teddy" ;;
        byteset)  echo "byteset" ;;
        chacha)   echo "chacha or salsa or secretbox or aead or spills or test_ct or ctcheck" ;;
        poly1305) echo "poly1305 or secretbox or aead or test_ct or ctcheck" ;;
        aead)     echo "aead or test_ct or ctcheck" ;;
        salsa)    echo "salsa or secretbox or spills or test_ct or ctcheck" ;;
        secretbox) echo "secretbox or test_ct or ctcheck" ;;
        aes)      echo "aes or gcm or xts or aegis or ctcheck" ;;
        gcm|xts|aegis|blake3|blake2) echo "$1 or ctcheck" ;;
        ct)       echo "test_ct or ctcheck" ;;
        fft|conv|gs7|turns|mollify27|transpose|biquad8|rfft|fwht16) echo "$1" ;;
        shallow)  echo "shallow or minmod" ;;
        convert)  echo "convert or f32_to_q15 or q15_to_f32 or i32_to_f32 or max_abs or int32 or vpacks32 or vcvti32f32 or vcvtf32i32 or vmaxf32 or load16sx" ;;
        fft16)    echo "fft or fixed" ;;
        conv16)   echo "conv or fixed" ;;
        json)     echo "json" ;;
        utf8)     echo "utf8 or json" ;;      # stage 1 validates with it
        numbers)  echo "numbers or eight_digits" ;;
        strings)  echo "strings or copy_and_find" ;;
        *)        return 1 ;;          # dispatch.py, __init__.py, a new file: shared
    esac
}

# a family -> its kernels and the ones they need (nvol check --kernels; each set builds alone)
family_kernels() {
    case $1 in
        memchr|count|ascii|byteset|ct|blake3|blake2|fft|fft16|conv|conv16|gs7|turns|mollify27|transpose|biquad8|rfft|shallow|convert|fwht16|json|utf8|numbers|strings) echo "$1" ;;
        memmem)    echo "memchr,memmem" ;;
        teddy)     echo "memchr,memmem,teddy" ;;
        chacha|poly1305|aes) echo "ct,$1" ;;
        aead)      echo "ct,chacha,poly1305,aead" ;;
        salsa)     echo "ct,chacha,salsa" ;;
        secretbox) echo "ct,chacha,salsa,poly1305,secretbox" ;;
        gcm|xts|aegis) echo "ct,aes,$1" ;;
        *)         return 1 ;;
    esac
}

# a family -> the cases of the Rust, Odin, C++ and ct harnesses its change reaches (NVOL_CASES),
# as kernel_terms does for pytest. `ct` is ct_eq and wipe: the ct drivers always run them
family_cases() {
    case $1 in
        memchr|count|ascii) echo "search" ;;
        chacha)    echo "chacha salsa secretbox aead ct" ;;
        poly1305)  echo "poly1305 secretbox aead ct" ;;
        aead|secretbox) echo "$1 ct" ;;
        salsa)     echo "salsa secretbox ct" ;;
        aes)       echo "aes gcm xts aegis" ;;
        fft16)     echo "fft fixed" ;;
        conv16)    echo "conv fixed" ;;
        utf8)      echo "utf8 json" ;;
        *)         echo "$1" ;;
    esac
}

# NVOL_CASES -> cargo test's filters (a test runs when its name contains one of them)
rust_filters() {
    local c
    for c in ${NVOL_CASES:-}; do
        case $c in
            search) echo "positional_ count_saturation random_vs iterators_vs" ;;
            memmem|teddy|byteset) echo "tests::${c}_vs" ;;
            gcm|xts) echo "tests::aes_$c" ;;
            *) echo "tests::$c" ;;
        esac
    done | tr '\n' ' '
}

# files (stdin) -> a -k expression, or nothing when any file is shared (the IR, the backends,
# the asm, the interpreter, the harness, conftest, test_prims): then every suite runs whole.
# generated/ scopes only with a kernel change, which is what regenerated it.
kernel_scope() {
    local f k t terms="" full=0 kern=0 gen=0
    while read -r f; do
        [ -n "$f" ] || continue
        case $f in
            nvol/kernels/*.py)
                k=${f#nvol/kernels/}; k=${k%.py}
                if t=$(kernel_terms "$k"); then terms+=" or $t"; kern=1; else full=1; fi ;;
            tests/test_prims.py|tests/test_generated_sync.py) full=1 ;;
            tests/test_*.py)             k=${f#tests/}; terms+=" or ${k%.py}" ;;
            generated/*)                 gen=1 ;;
            docs/*|*.md|archive/*)       ;;
            *)                           full=1 ;;
        esac
    done
    [ $full = 0 ] && [ -n "$terms" ] || return 0
    [ $gen = 1 ] && [ $kern = 0 ] && return 0
    echo "(${terms# or }) or generated_sync"
}

in_order() { local s; for s in $STEPS; do [[ " $1 " == *" $s "* ]] && printf ' %s' "$s"; done; }

SELECTED=""
SCOPE=""
FAMILY=""
NVOL_KERNELS=""
export NVOL_CASES=""      # --family alone sets it: one inherited would narrow a full run
if [ $# -gt 0 ] && [ "$1" = --family ]; then
    FAMILY=${2:-}
    NVOL_KERNELS=$(family_kernels "$FAMILY") && SCOPE=$(kernel_terms "$FAMILY") || {
        echo "--family: unknown family '$FAMILY' (one of: memchr count ascii memmem teddy byteset ct"
        echo "  chacha poly1305 aead salsa secretbox aes gcm xts aegis blake3 blake2 fft fft16 conv conv16 gs7 turns mollify27"
        echo "  transpose biquad8 rfft shallow convert fwht16 json utf8 numbers strings)"; exit 2; }
    [ -n "${PYTEST_K:-}" ] && { echo "--family sets PYTEST_K itself; unset it"; exit 2; }
    SCOPE="($SCOPE) or generated_sync"
    export NVOL_CASES; NVOL_CASES=$(family_cases "$FAMILY")
    if [ "${3:-}" = --plan ]; then
        echo "kernels: $NVOL_KERNELS"
        echo "scope: $SCOPE"
        echo "cases: $NVOL_CASES"
        echo "rust: $(rust_filters)"
        exit 0
    fi
    PYTEST_K=$SCOPE
    echo "--family $FAMILY: every step; PYTEST_K=\"$SCOPE\"; nvol check --kernels $NVOL_KERNELS"
elif [ $# -gt 0 ] && { [ "$1" = --changed ] || [ "$1" = --plan ] || [ "$1" = --plan-files ]; }; then
    MODE=$1
    if [ "$MODE" = --plan-files ]; then
        shift; FILES=$(printf '%s\n' "$@" | sort -u); WHAT="--plan-files"
    else
        REV=${2:-HEAD}; WHAT="$MODE $REV"
        FILES=$(changed_files "$REV") || { echo "$WHAT: git diff failed (not a revision?)"; exit 2; }
    fi
    SELECTED=$(echo "$FILES" | changed_steps)
    # verify-1: a change local to kernels or test files narrows the pytest steps, unless
    # PYTEST_K is given or NVOL_SCOPE=0 (verify-4: the full run still closes an item)
    if [ -z "${PYTEST_K:-}" ] && [ "${NVOL_SCOPE:-1}" != 0 ]; then
        SCOPE=$(echo "$FILES" | kernel_scope)
    fi
    if [ "$MODE" != --changed ]; then
        echo "steps:$(in_order "$SELECTED")"
        echo "scope: ${SCOPE:-none (the whole suites)}"
        exit 0
    fi
    if [ -z "${SELECTED// /}" ]; then
        echo "$WHAT: no file reaches a step; nothing to verify"
        exit 0
    fi
    echo "$WHAT: steps$(in_order "$SELECTED")"
    if [ -n "$SCOPE" ]; then
        PYTEST_K=$SCOPE
        echo "$WHAT: scope PYTEST_K=\"$SCOPE\" (the change is local to kernels or test files)"
    fi
elif [ $# -gt 0 ]; then
    for s in "$@"; do
        [[ " $STEPS " == *" $s "* ]] || { echo "unknown step: $s (steps: $STEPS)"; exit 2; }
    done
    SELECTED="$*"
fi
SELECTED=" $SELECTED "

# verify-3: each run's logs stay in harness/logs/<date>-<commit>/ (untracked; the last 30 runs)
LOG_ROOT=${NVOL_LOGS:-$ROOT/harness/logs}
# the process id: two runs started in the same second must not share a directory
LOG="$LOG_ROOT/$(date +%Y%m%d-%H%M%S)-$(git rev-parse --short HEAD 2>/dev/null || echo norev)-$$"
mkdir -p "$LOG" || { echo "cannot create $LOG"; exit 2; }
ls -1dt "$LOG_ROOT"/*/ 2>/dev/null | tail -n +31 | while read -r d; do rm -rf "$d"; done
say() { echo "$*"; echo "$*" >> "$LOG/verify.out"; }
SKIP=" ${SKIP:-} "
CXX=${CXX:-g++}
export PY=${PY:-python}
PYTEST_K=${PYTEST_K:-}
export PYTEST_K
# a pytest skip fails its step unless its reason is one the step expects (tests/conftest.py,
# audit A12): a missing assembler or compiler must not pass as "ok"
export NVOL_STRICT_SKIPS=1
WSLENV="${WSLENV:+$WSLENV:}PYTEST_K/u:NVOL_STRICT_SKIPS/u:NVOL_ALLOWED_SKIPS/u:NVOL_CASES/u"     # into WSL for its scripts
export WSLENV
if [ -z "${QEMU:-}" ]; then
    if command -v qemu-aarch64 >/dev/null 2>&1; then QEMU=qemu-aarch64
    elif command -v wsl >/dev/null 2>&1; then QEMU="wsl -d ${WSL_DISTRO:-Alpine} -- qemu-aarch64"
    fi
fi
export QEMU

# step NAME REQUIRED_TOOL COMMAND...
step() {
    local name=$1 tool=$2; shift 2
    if [ -n "${SELECTED// /}" ] && [[ "$SELECTED" != *" $name "* ]]; then
        say "=== $name: not selected"
        return
    fi
    if [[ "$SKIP" == *" $name "* ]]; then
        say "=== $name: skipped (SKIP)"
        return
    fi
    if [ -n "$tool" ] && ! command -v "$tool" >/dev/null 2>&1; then
        say "=== $name: SKIPPED ($tool not found)"
        echo skipped > "$LOG/$name.status"
        return
    fi
    local t0=$SECONDS rc
    if "$@" >"$LOG/$name.log" 2>&1; then
        say "=== $name: ok ($((SECONDS - t0)) s)"
        echo ok > "$LOG/$name.status"
    else
        rc=$?
        say "=== $name: FAILED (exit $rc, $((SECONDS - t0)) s)"
        tail -n 30 "$LOG/$name.log" | sed 's/^/    /' | tee -a "$LOG/verify.out"
        echo failed > "$LOG/$name.status"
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
rust_native() { (cd "$ROOT/harness/rust" && RUSTFLAGS="${RUSTFLAGS:-} --cfg nvol_testing" cargo test --release -- $(rust_filters)); }

need_qemu() {
    if [ -z "${QEMU:-}" ]; then echo "no qemu-aarch64 and no WSL (set QEMU)"; return 1; fi
}
rust_a64() { need_qemu && bash "$ROOT/harness/run-aarch64.sh" $(rust_filters); }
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
# coexist: first the package with core:simd and core:crypto in one program, with -vet, on every
# target it has a branch for (a drifted intrinsic declaration is a redeclaration error), without
# the test hook, as a program builds it, and with it (NVOL_TESTING), as the tests do
odin_native() {
    local o P t
    for t in windows_amd64 linux_amd64 linux_arm64 darwin_arm64; do
        odin check "$ROOT/harness/odin/coexist" -collection:nvol="$ROOT/generated" -vet -target:$t || return 1
        odin check "$ROOT/harness/odin/coexist" -collection:nvol="$ROOT/generated" -define:NVOL_TESTING=true -vet -target:$t || return 1
    done
    P=$(mktemp -d) && "$PY" "$ROOT/tests/odin_prims.py" "$P" || return 1
    P=$(cygpath -m "$P" 2>/dev/null || echo "$P")
    for o in speed none; do
        echo "--- odin -o:$o"
        odin run "$ROOT/harness/odin/tests" -collection:nvol="$ROOT/generated" -define:NVOL_TESTING=true -o:$o || return 1
        (cd "$P" && odin run main -collection:prims="$P" -o:$o) || return 1
    done
    # the first call from several threads, under ThreadSanitizer (Linux)
    arch_sh "$ROOT/harness/odin/race/run.sh"
}
odin_a64() { need_qemu && bash "$ROOT/harness/odin/run-aarch64.sh"; }
asm_a64() { need_qemu && linux_sh "$ROOT/harness/asm/run-a64.sh"; }
# a script that needs glibc, rustc or odin: in archlinux, not in Alpine (WSL_DISTRO, the QEMU
# steps' distro)
arch_sh() {
    local script=$1
    if [[ "$(uname -s)" == Linux ]]; then sh "$script"
    elif command -v wsl >/dev/null 2>&1; then
        local win path
        win=$(cygpath -w "$script" 2>/dev/null || echo "$script")
        path=$(echo "$win" | sed -E 's#^([A-Za-z]):#/mnt/\L\1#; s#\\#/#g')
        MSYS_NO_PATHCONV=1 wsl -d "${CT_DISTRO:-archlinux}" -- sh "$path"
    else echo "no Linux and no WSL"; return 1
    fi
}
ct_valgrind() { arch_sh "$ROOT/harness/ct/run-valgrind.sh"; }

# one worker per CPU when pytest-xdist is installed (each worker builds its own libraries);
# PYTEST_K narrows it to the tests whose names match that -k expression
pytest_native() {
    local k=()
    [ -n "$PYTEST_K" ] && k=(-k "$PYTEST_K")
    if "$PY" -c "import xdist" 2>/dev/null; then "$PY" -m pytest -q -n auto "${k[@]}" tests
    else "$PY" -m pytest -q "${k[@]}" tests
    fi
}

run_step() {
    case $1 in
        check)    step check    "$PY"   "$PY" -m nvol check ${NVOL_KERNELS:+--kernels "$NVOL_KERNELS"} ;;
        pytest)   step pytest   "$PY"   pytest_native ;;
        c-clang)  step c-clang  ""      c_clang ;;
        c-msvc)   step c-msvc   "$PY"   c_msvc ;;
        cpp)      step cpp      "$CXX"  cpp_header ;;
        cpp-a64)  step cpp-a64  ""      cpp_a64 ;;
        rust)     step rust     cargo   rust_native ;;
        rust-a64) step rust-a64 cargo   rust_a64 ;;
        odin)     step odin     odin    odin_native ;;
        odin-a64) step odin-a64 odin    odin_a64 ;;
        asm)      step asm      nasm    asm_win ;;
        asm-sysv) step asm-sysv ""      asm_sysv ;;
        asm-a64)  step asm-a64  ""      asm_a64 ;;
        ct)       step ct       ""      ct_valgrind ;;
    esac
}

# verify-2: PARALLEL=1 runs the steps that work in Linux (WSL from Windows: their own
# processes, no shared files) in the background, beside the native ones. Opt-in: on a Linux
# host both groups share the same CPUs.
LINUX_GROUP=" c-clang cpp-a64 asm-sysv asm-a64 ct "
if [ "${PARALLEL:-0}" = 1 ]; then
    t0=$SECONDS
    ( for s in $STEPS; do [[ "$LINUX_GROUP" == *" $s "* ]] && run_step "$s"; done ) > "$LOG/linux-group.out" 2>&1 &
    group=$!
    for s in $STEPS; do [[ "$LINUX_GROUP" == *" $s "* ]] || run_step "$s"; done
    wait $group
    echo "--- in parallel:$LINUX_GROUP"
    cat "$LOG/linux-group.out"
    say "(both groups: $((SECONDS - t0)) s)"
else
    for s in $STEPS; do run_step "$s"; done
fi

passed=() skipped=() failed=()
for s in $STEPS; do
    case $(cat "$LOG/$s.status" 2>/dev/null) in
        ok) passed+=("$s") ;;
        skipped) skipped+=("$s") ;;
        failed) failed+=("$s") ;;
    esac
done
say ""
say "passed:  ${passed[*]:-none}"
[ ${#skipped[@]} -gt 0 ] && say "skipped: ${skipped[*]} (not requested: counts as a failure)"
[ ${#failed[@]} -gt 0 ] && say "FAILED:  ${failed[*]}"
if [ -n "${SELECTED// /}" ]; then
    say "(a selection: only the steps above ran; the full run is still the one that closes an item)"
fi
if [ -n "$FAMILY" ]; then
    say "(family $FAMILY: every step, narrowed to it; it closes an item that changes only this family)"
elif [ -n "$SCOPE" ]; then
    say "(scoped: PYTEST_K=\"$SCOPE\"; the full run is still the one that closes an item)"
fi
say "logs: $LOG"
if [ ${#failed[@]} -eq 0 ] && [ ${#skipped[@]} -eq 0 ]; then
    say "overall: OK"
    exit 0
fi
say "overall: FAIL"
exit 1
