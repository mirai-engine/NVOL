"""The aarch64 call frame information, followed instruction by instruction (audit A38).

An unwinder that stops at any instruction (perf --call-graph=dwarf, gdb stepping, a
signal-time backtrace) reads the `.cfi_*` rules in force there. At every `ret` and tail call
the frame must already be gone: CFA = sp + 0 and no register still saved on the stack. Between
an epilogue and the code after it, the body's rules must come back."""
import pytest

import gencache
from nvol.kernels import build_modules

MOD = build_modules()["aarch64"]
# what library() compiles (an ifunc is a jump, not a compiled body)
FUNCS = [f for f in MOD.functions if not f.ifunc]


@pytest.fixture(scope="module")
def machine():
    return gencache.machine_code("aapcs64")


def _walk(code):
    """[(index, cfa offset, registers saved on the stack)] at every ret / tail call."""
    cfa, saved, stack, exits = 0, set(), [], []
    for k, ins in enumerate(code):
        if ins.op == "cfi":
            step = ins.args[0].split()
            if step[0] == ".cfi_def_cfa_offset":
                cfa = int(step[1])
            elif step[0] == ".cfi_offset":
                saved.add(int(step[1].rstrip(",")))
            elif step[0] == ".cfi_restore":
                saved.discard(int(step[1]))
            elif step[0] == ".cfi_remember_state":
                stack.append((cfa, set(saved)))
            elif step[0] == ".cfi_restore_state":
                cfa, saved = stack.pop()
        elif ins.op in ("ret", "tailcall"):
            exits.append((k, cfa, set(saved)))
    assert not stack, "unbalanced .cfi_remember_state"
    return exits


def test_every_exit_has_an_empty_frame(machine):
    framed = 0
    for f in FUNCS:
        code = machine[f.name]
        if any(i.op == "cfi" for i in code):
            framed += 1
        for k, cfa, saved in _walk(code):
            assert cfa == 0 and not saved, (f.name, k, cfa, saved)
    assert framed > 20, framed


def test_body_rules_return_after_an_epilogue(machine):
    """Code laid out after an epilogue (a cold region, another exit) runs with the frame
    still there: its rules are the body's, not the emptied ones."""
    checked = 0
    for f in FUNCS:
        code = machine[f.name]
        body = next((int(i.args[0].split()[1]) for i in code
                     if i.op == "cfi" and i.args[0].startswith(".cfi_def_cfa_offset")), 0)
        if not body:
            continue
        exits = [k for k, *_ in _walk(code)]
        for k in exits[:-1]:
            nxt = next((i for i in code[k + 1:] if i.op not in ("label", "cfi")), None)
            if nxt is None:
                continue
            cfa = 0
            stack = []
            for ins in code[:k + 2]:
                if ins.op == "cfi":
                    s = ins.args[0].split()
                    if s[0] == ".cfi_def_cfa_offset":
                        cfa = int(s[1])
                    elif s[0] == ".cfi_remember_state":
                        stack.append(cfa)
                    elif s[0] == ".cfi_restore_state":
                        cfa = stack.pop()
            assert cfa == body, (f.name, k, cfa, body)
            checked += 1
    assert checked > 5, checked
