"""harness/verify.sh's selection: the steps and the pytest scope a set of changed files gets
(verify-1). A scope that is too narrow would let a change through untested, so each case says
which suites must be in it, and which changes must keep the whole suites."""
import os
import re
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")


def plan(*files):
    out = subprocess.run([BASH, "harness/verify.sh", "--plan-files", *files], cwd=ROOT,
                         capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTEST_K": "", "NVOL_SCOPE": "1"}).stdout
    lines = dict(l.split(":", 1) for l in out.splitlines() if ":" in l)
    return lines["steps"].split(), lines["scope"].strip()


@pytest.mark.parametrize("files, must", [
    (["nvol/kernels/poly1305.py", "generated/c/nvol.c"], ["poly1305", "secretbox", "aead", "test_ct", "generated_sync"]),
    (["nvol/kernels/chacha.py"], ["chacha", "salsa", "secretbox", "aead", "spills", "test_ct",
                                  "ctcheck", "generated_sync"]),
    (["nvol/kernels/salsa.py"], ["salsa", "secretbox", "spills", "ctcheck", "generated_sync"]),
    (["nvol/kernels/aes.py"], ["aes", "gcm", "xts", "aegis", "ctcheck", "generated_sync"]),
    (["nvol/kernels/gcm.py"], ["gcm", "ctcheck", "generated_sync"]),
    (["nvol/kernels/blake3.py", "generated/odin/nvol.odin"], ["blake3", "ctcheck", "generated_sync"]),
    (["nvol/kernels/memchr.py", "generated/rust/nvol.rs"], ["memchr", "differential", "generated_sync"]),
    (["nvol/kernels/rank.py"], ["memmem", "generated_sync"]),
    (["tests/test_teddy.py"], ["test_teddy", "generated_sync"]),
])
def test_local_change_is_scoped(files, must):
    steps, scope = plan(*files)
    assert "pytest" in steps
    for term in must:
        assert term in scope, (files, scope)


@pytest.mark.parametrize("files", [
    ["nvol/ir.py"], ["nvol/interp.py"], ["nvol/kernels/dispatch.py"], ["nvol/kernels/new_kernel.py"],
    ["nvol/asm/x86.py", "nvol/kernels/teddy.py"], ["tests/conftest.py"], ["tests/test_prims.py"],
    ["generated/c/nvol.c"], ["harness/verify.sh"], ["nvol/kernels/teddy.py", "harness/ct/driver.c"],
])
def test_shared_change_runs_whole_suites(files):
    steps, scope = plan(*files)
    assert scope.startswith("none"), (files, scope)
    assert steps


def test_docs_reach_no_step():
    assert plan("docs/PENDING.md", "README.md") == ([], "none (the whole suites)")


def family_plan(name):
    out = subprocess.run([BASH, "harness/verify.sh", "--family", name, "--plan"], cwd=ROOT,
                         capture_output=True, text=True,
                         env={**os.environ, "PYTEST_K": ""})
    lines = dict(l.split(":", 1) for l in out.stdout.splitlines() if ":" in l)
    return out.returncode, lines


def test_every_family_has_a_plan():
    """--family (PENDING 54): every kernel family maps to its kernels, which build on their own
    and include it, and to a pytest scope that names it and keeps generated_sync. A family
    missing from the table would fail its own verify, not pass it untested."""
    from nvol.kernels import ALL, build_modules
    for name in ALL:
        rc, lines = family_plan(name)
        assert rc == 0, name
        kernels = lines["kernels"].strip().split(",")
        assert name in kernels, (name, kernels)
        assert set(kernels) <= set(ALL), (name, kernels)
        build_modules(kernels)
        scope = lines["scope"].strip()
        assert "generated_sync" in scope, (name, scope)
    rc, _ = family_plan("no-such-family")
    assert rc == 2


# the harnesses that take NVOL_CASES, and the families each one has no case for
SIMDJSON = {"json", "utf8", "numbers", "strings"}
HARNESSES = {
    "harness/odin/tests/main.odin": {"ct"},
    "harness/cpp/smoke.cpp": {"search", "memmem", "teddy", "ct"},
    "harness/ct/driver.c": {"search", "memmem", "teddy", "byteset", "fft", "conv", "fixed", "gs7", "turns", "mollify27", "transpose", "biquad8", "rfft", "shallow", "convert", "fwht16", "ct"} | SIMDJSON,
    "harness/ct/driver.rs": {"search", "memmem", "teddy", "byteset", "fft", "conv", "fixed", "gs7", "turns", "mollify27", "transpose", "biquad8", "rfft", "shallow", "convert", "fwht16", "ct"} | SIMDJSON,
    "harness/ct/odin/main.odin": {"search", "memmem", "teddy", "byteset", "fft", "conv", "fixed", "gs7", "turns", "mollify27", "transpose", "biquad8", "rfft", "shallow", "convert", "fwht16", "ct"} | SIMDJSON,
}


def test_family_cases_exist_in_every_harness():
    """The case names --family passes (NVOL_CASES) are the ones each harness asks for: a name
    only one side knows would leave a family untested, or a case that no family reaches."""
    from nvol.kernels import ALL
    cases = {c for name in ALL for c in family_plan(name)[1]["cases"].split()}
    for path, absent in HARNESSES.items():
        with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
            asked = set(re.findall(r'want\("(\w+)"\)', fh.read()))
        assert asked == cases - absent, (path, asked ^ (cases - absent))


def test_family_rust_filters_match_tests():
    """Every cargo filter of a family is part of the name of a test of the Rust harness."""
    from nvol.kernels import ALL
    with open(os.path.join(ROOT, "harness/rust/src/lib.rs"), encoding="utf-8") as fh:
        tests = ["tests::" + t for t in re.findall(r"#\[test\]\s+fn (\w+)", fh.read())]
    for name in ALL:
        for f in family_plan(name)[1]["rust"].split():
            if f == "tests::ct":            # not in Rust's harness
                continue
            assert any(f in t for t in tests), (name, f)


def test_every_family_has_a_benchmark():
    """harness/bench-family.sh knows every family of --family (PENDING 54 c)."""
    from nvol.kernels import ALL
    with open(os.path.join(ROOT, "harness/bench-family.sh"), encoding="utf-8") as fh:
        known = set(re.findall(r"(?m)^    (\w+)\) ", fh.read()))
    assert known == set(ALL), known ^ set(ALL)


def test_every_native_suite_runs_on_aarch64():
    """harness/asm/run-a64.sh names its test files: every one whose tests take the `native`
    fixture must be there (the FFT's and the correlation's were not, until 2026-12-23)."""
    with open(os.path.join(ROOT, "harness/asm/run-a64.sh"), encoding="utf-8") as fh:
        listed = set(re.findall(r"tests/(test_\w+)\.py", fh.read()))
    native = {p.stem for p in (ROOT / "tests").glob("test_*.py")
              if re.search(r"(?m)^def \w+\([^)]*\bnative\b", p.read_text(encoding="utf-8"))}
    assert native and native <= listed, sorted(native - listed)
