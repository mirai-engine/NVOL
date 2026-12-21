"""harness/verify.sh's selection: the steps and the pytest scope a set of changed files gets
(verify-1). A scope that is too narrow would let a change through untested, so each case says
which suites must be in it, and which changes must keep the whole suites."""
import os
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
