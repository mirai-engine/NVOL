#!/usr/bin/env bash
# NVOL's ChaCha20 on Windows (Git Bash): bench-win.c linked with each Win64 build: MASM (ml64),
# NASM and GNU as (NVOL's assembly with its C glue, gcc), the generated C with gcc and with MSVC
# (cl, through harness/asm/build_msvc.py's environment). MB/s, best of 15 runs of 20 ms.
#
#   bash harness/crypto-e2e/bench-win.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
G="$ROOT/generated"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
PY=${PY:-python}
# NVOL's assembly: harness/asm/assemble.py assembles any syntax for Win64
for syntax in masm nasm gas; do
    ext=asm; [ "$syntax" = gas ] && ext=s
    "$PY" "$ROOT/harness/asm/assemble.py" "$syntax" "$G/$syntax/nvol_x86_64_win64.$ext" "$W/$syntax.obj" win64
    gcc -O2 -o "$W/bench-$syntax.exe" "$HERE/bench-win.c" "$G/$syntax/nvol.c" "$W/$syntax.obj"
done
gcc -O2 -march=native -o "$W/bench-c-gcc.exe" "$HERE/bench-win.c" "$G/c/nvol.c"
for b in masm nasm gas c-gcc; do "$W/bench-$b.exe" "$b"; done
# MSVC: the generated C built by cl /O2 in vcvars64's environment (harness/asm/build_msvc.py's way)
"$PY" - "$HERE/bench-win.c" "$G/c/nvol.c" "$(cygpath -w "$W")" "$ROOT/harness/asm" <<'EOF'
import os, subprocess, sys
bench, nvol, w, asm = sys.argv[1:]
sys.path.insert(0, asm)
import build_msvc
vs = build_msvc.vs_path()
if vs is None:
    sys.exit("no MSVC (vswhere found no VC tools)")
exe = os.path.join(w, "bench-c-msvc.exe")
bat = os.path.join(w, "bench_msvc.bat")
with open(bat, "w") as fh:
    nl = chr(10)
    fh.write(f'@call "{os.path.join(vs, "VC", "Auxiliary", "Build", "vcvars64.bat")}" >nul || exit /b 1{nl}')
    fh.write(f'cl /nologo /O2 /I"{os.path.dirname(nvol)}" "{bench}" "{nvol}" /Fe"{exe}" || exit /b 1{nl}')   # objects in cwd (w)
subprocess.run(["cmd", "/c", bat], cwd=w, check=True, stdout=subprocess.DEVNULL)
subprocess.run([exe, "c-msvc"], check=True)
EOF
