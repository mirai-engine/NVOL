"""`generated/` must be exactly what the generator writes today.

The other tests regenerate into a temporary directory, while the Rust and Odin
harnesses and the end-to-end patches build the committed `generated/`: a stale
`generated/` would pass pytest and still ship. Fix a failure with
`python -m nvol gen --out generated`.

In parts that make the whole (the languages with the assembly's C glue, and each ABI's machine
code), so that xdist spreads them. They generate for real: no part reads tests/gencache.py.
"""
import difflib
import os

import pytest

from nvol.__main__ import LANGS, asm_files, generate
from nvol.asm import SYNTAX_ABIS, SYNTAX_EXT, library, lower_library
from nvol.kernels import build_modules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GENERATED = os.path.join(ROOT, "generated")
SOURCE_EXT = (".c", ".h", ".hpp", ".rs", ".py", ".odin", ".asm", ".s")


def _committed():
    out = set()
    for d, _, names in os.walk(GENERATED):
        for n in names:
            if n.endswith(SOURCE_EXT):
                out.add(os.path.relpath(os.path.join(d, n), GENERATED).replace(os.sep, "/"))
    return out


ABIS = sorted({a for abis in SYNTAX_ABIS.values() for a in abis})


def _asm_name(syntax, abi):
    return f"{syntax}/nvol_{'aarch64' if abi == 'aapcs64' else 'x86_64'}_{abi}{SYNTAX_EXT[syntax]}"


ASM = {_asm_name(s, a): (s, a) for s, abis in SYNTAX_ABIS.items() for a in abis}


class _NoCode(dict):
    """asm_files' machine code, left out: an ABI's text is its own part's."""
    def __contains__(self, abi):
        return True

    def __missing__(self, abi):
        return [], {}, {}


def _fresh(part, tmp_path) -> dict:
    """{path in generated/: bytes} of one part."""
    mods = build_modules()
    if part != "languages":
        lowered = lower_library(mods["aarch64" if part == "aapcs64" else "x86_64"], part)
        return {n: library(mods["aarch64" if a == "aapcs64" else "x86_64"], a, s, lowered=lowered).encode("utf-8")
                for n, (s, a) in ASM.items() if a == part}
    langs = [x for x in LANGS if x not in SYNTAX_ABIS]
    out = {os.path.relpath(p, tmp_path).replace(os.sep, "/"): open(p, "rb").read()
           for p in generate(mods, langs, str(tmp_path))}
    for s in SYNTAX_ABIS:
        out.update({f"{s}/{n}": t.encode("utf-8") for n, t in asm_files(mods, s, _NoCode()).items()
                    if f"{s}/{n}" not in ASM})
    return out


@pytest.mark.parametrize("part", ["languages"] + ABIS)
def test_generated_matches_generator(part, tmp_path):
    fresh = _fresh(part, tmp_path)
    problems = []
    for rel in sorted(fresh):
        new = fresh[rel]
        path = os.path.join(GENERATED, rel)
        if not os.path.exists(path):
            problems.append(f"{rel}: missing from generated/")
            continue
        old = open(path, "rb").read()
        if old != new:
            diff = difflib.unified_diff(old.decode("utf-8", "replace").splitlines(),
                                        new.decode("utf-8", "replace").splitlines(),
                                        f"generated/{rel}", "generator", lineterm="", n=1)
            problems.append(f"{rel}: differs\n" + "\n".join(list(diff)[:20]))
    # the files no part generates, once: the assembly ones are known by name
    for rel in sorted(_committed() - set(fresh) - set(ASM)) if part == "languages" else ():
        problems.append(f"{rel}: in generated/ but no longer generated")
    assert not problems, ("generated/ is out of date (python -m nvol gen --out generated):\n"
                          + "\n".join(problems))
