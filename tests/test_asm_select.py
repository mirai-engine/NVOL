"""x86-64 instruction choices that a benchmark found and the differential tests cannot see: the
result is the same without them, only slower (PENDING 37b)."""
import pytest

from nvol import ir
from nvol.asm import compile_function, x86
from nvol.asm.mir import PHYS, RSP, Imm, Ins, Lab, Mem, Reg
from nvol.ir import Builder
from nvol.kernels import build_modules
from test_prims import _fn_fold

RAX, RCX, RDX = PHYS["rax"], PHYS["rcx"], PHYS["rdx"]


def _r(r, w=64):
    return Reg(r, w)


def _lea(d, m):
    return Ins("lea", [_r(d), m], defs=[d], uses=[x for x in (m.base, m.index) if x is not None])


def _ops(code):
    return [i.op for i in x86._lea_to_add(code)]


RET = Ins("ret", [])
CMP = Ins("cmp", [_r(RCX), Imm(4)], uses=[RCX])


def test_lea_becomes_add_where_the_flags_are_dead():
    assert _ops([_lea(RAX, Mem(RAX, RCX)), RET]) == ["add", "ret"]
    out = x86._lea_to_add([_lea(RAX, Mem(RCX, RAX)), RET])
    assert out[0].op == "add" and out[0].args[1].r is RCX          # [x + r]: r += x
    out = x86._lea_to_add([_lea(RAX, Mem(RAX, disp=128)), RET])
    assert out[0].op == "sub" and out[0].args[1].v == -128          # an 8-bit immediate


@pytest.mark.parametrize("m", [Mem(RCX, RDX), Mem(RAX, RCX, scale=4), Mem(RAX, RCX, disp=8),
                               Mem(RCX, disp=8), Mem(RAX)])
def test_lea_stays_when_an_add_is_not_the_same(m):
    assert _ops([_lea(RAX, m), RET]) == ["lea", "ret"]


L, M = Lab(".L"), Lab(".M")


@pytest.mark.parametrize("after", [
    [Ins("ja", [L]), Ins("label", [L]), RET],
    [Ins("cmova", [_r(RCX), _r(RDX)]), RET],
    [Ins("setb", [_r(RCX, 8)]), RET],
    # through a move, a label and a jump; and past a shift by cl, which may leave them alone
    [Ins("mov", [_r(RCX), _r(RDX)]), Ins("label", [M]), Ins("jmp", [L]), RET, Ins("label", [L]),
     Ins("setb", [_r(RCX, 8)]), RET],
    [Ins("shl", [_r(RDX), _r(RCX, 8)]), Ins("setb", [_r(RCX, 8)]), RET],
])
def test_lea_stays_when_the_flags_are_read(after):
    """`cmp; lea; ja`: an add there would change what the jump tests."""
    assert _ops([CMP, _lea(RAX, Mem(RAX, RCX))] + after)[1] == "lea"


def test_lea_becomes_add_when_every_path_writes_the_flags_first():
    code = [CMP, Ins("label", [L]), _lea(RAX, Mem(RAX, RCX)), CMP, Ins("jb", [L]), RET]
    assert _ops(code)[2] == "add"


@pytest.fixture(scope="module", params=["sysv", "win64"])
def code(request):
    """Stage 1's kernels alone: the whole library's code (gencache.machine_code) is 400 MB of
    objects in every pytest worker that loads it."""
    mod = build_modules(["utf8", "json"])["x86_64"]
    return {f.name: compile_function(f, request.param, None, mod) for f in mod.functions
            if f.name.startswith("nvol_json_index_") and f.isa}


def _count(code, op):
    return sum(i.op == op for i in code)


def test_stage1_avx2_uses_bmi1(code):
    ops = code["nvol_json_index_avx2"]
    assert _count(ops, "andn") and _count(ops, "blsr")
    for name in ("nvol_json_index_sse42", "nvol_json_index_ssse3"):      # no BMI1 there
        assert not _count(code[name], "andn") and not _count(code[name], "blsr")


def test_utf8_shares_the_lane_crossing_permute(code):
    """prev1..3 of a vector shift the same vperm2i128: 2 vectors a block, 3 scans in stage 1."""
    assert _count(code["nvol_json_index_avx2"], "vperm2i128") == 6


@pytest.mark.parametrize("name", ["nvol_json_index_avx2", "nvol_json_index_sse42"])
def test_the_indexers_second_step_stays_in_line(code, name):
    """The step of positions 4..7 (its first store is at [o + 16]) comes before the loop's back
    edge: laid out as a rare arm it cost 10 to 20 % of stage 1."""
    c = code[name]
    at = {i.args[0].name: k for k, i in enumerate(c) if i.op == "label"}
    back = next(k for k, i in enumerate(c) if i.op in x86.CONDJUMPS and at.get(i.args[0].name, k) < k)
    head = at[c[back].args[0].name]
    stores = [i for i in c[head:back] if i.op == "mov" and isinstance(i.args[0], Mem)
              and i.args[0].base not in (None, RSP) and i.args[0].disp == 16]
    assert len(stores) == 2                                   # the previous block's and this one's


def test_a_permute_is_not_shared_past_a_write():
    """shin1(a, b), then a new a, then shin2(a, b): the second needs its own vperm2i128."""
    def build(write):
        b = Builder("f", ir.VOID, isa="avx2")
        p, out = b.param("p", ir.PTR), b.param("out", ir.MPTR)
        a, v = b.var("a", ir.prim("load_u", p)), b.let("v", ir.prim("load_u", p + 32))
        b.store_vec(out, ir.prim("shin1", a, v))
        if write:
            b.set(a, ir.prim("vxor", a, v))
        b.store_vec(out + 32, ir.prim("shin2", a, v))
        b.ret()
        return _count(compile_function(b.build(), "sysv"), "vperm2i128")
    assert build(False) == 1
    assert build(True) == 2


# ---- a load folded into the operation that reads it (x86._fold_loads). That the results are right is tests/test_asm.py's
# and test_prims.py's, which run every case of FOLDS

@pytest.mark.parametrize("abi", ["sysv", "win64"])
def test_a_variable_loaded_twice_folds_its_second_load(abi):
    c = compile_function(_fn_fold("vector_replaced"), abi)
    folded = [i for i in c if i.op == "vpxor"]
    assert len(folded) == 1 and folded[0].args[2].disp == 32
