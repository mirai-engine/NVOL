"""x86-64 instruction choices that a benchmark found and the differential tests cannot see: the
result is the same without them, only slower (PENDING 37b)."""
import pytest

from nvol import ir
from nvol.asm import compile_function, x86
from nvol.asm.mir import PHYS, RSP, Imm, Ins, Lab, Mem, Reg, VReg
from nvol.ir import Builder
from nvol.kernels import build_modules
from test_prims import FOLDS, SPLATS, _fn_fold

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


# ---- a load folded into the operation that reads it (x86._fold_splats, _fold_halves and _mark_splats). That the results are right is
# tests/test_asm.py's and test_prims.py's, which run every case of FOLDS

@pytest.mark.parametrize("abi", ["sysv", "win64"])
def test_a_variable_loaded_twice_folds_its_second_load(abi):
    c = compile_function(_fn_fold("vector_replaced"), abi)
    folded = [i for i in c if i.op == "vpxor"]
    assert len(folded) == 1 and folded[0].args[2].disp == 32


@pytest.mark.parametrize("abi", ["sysv", "win64"])
@pytest.mark.parametrize("case", list(FOLDS))
def test_a_fold_applies_where_it_may_and_nowhere_else(abi, case):
    c = compile_function(_fn_fold(case), abi)
    if case.startswith("halves"):
        folded = case in ("halves", "halves_let")
        loads = {"halves_same": 1}.get(case, 2)
        want = {"vinserti128": folded, "vperm2i128": not folded, "vbroadcasti128": 0 if folded else loads}
    elif case.startswith("splat"):
        folded = case in ("splat", "splat_replaced")
        want = {"vmovd": 0 if folded else 2 if case == "splat_twice" else 1}
    else:
        want = {"vpxor": 1, "vmovdqa": 1}                    # the constant loaded, the second load in the vpxor
    assert {op: _count(c, op) for op in want} == want


@pytest.mark.parametrize("abi", ["sysv", "win64"])
@pytest.mark.parametrize("case", SPLATS)
def test_the_sse2_splat_loads_with_movd(abi, case):
    c = compile_function(_fn_fold(case, "ssse3"), abi)
    moves = [i for i in c if i.op == "movd"]
    assert [isinstance(i.args[1], Mem) for i in moves] == \
        ([True] if case in ("splat", "splat_replaced") else [False] * (2 if case == "splat_twice" else 1))
    if case.startswith("splat_") and case != "splat_replaced":
        return
    assert (moves[0].args[1].disp, moves[0].args[1].w) == (5 if case == "splat" else 8, 32)


G = [VReg("g", k) for k in range(4)]
V = [VReg("v", 10 + k) for k in range(4)]
WORD, LOW, HIGH = Mem(G[0], G[1], disp=8, w=32), Mem(G[0], disp=16, w=128), Mem(G[2], G[1], w=128)
SPLAT = [Ins("mov", [Reg(G[3], 32), WORD], [G[3]], [G[0], G[1]]),
         Ins("vmovd", [Reg(V[0], 128), Reg(G[3], 32)], [V[0]], [G[3]]),
         Ins("vpbroadcastd", [Reg(V[0], 256), Reg(V[0], 128)], [V[0]], [V[0]])]
HALVES = [Ins("vbroadcasti128", [Reg(V[0], 256), LOW], [V[0]], [G[0]]),
          Ins("vbroadcasti128", [Reg(V[1], 256), HIGH], [V[1]], [G[2], G[1]]),
          Ins("vperm2i128", [Reg(V[2], 256), Reg(V[0], 256), Reg(V[1], 256), Imm(0x20)], [V[2]], [V[0], V[1]])]


def _fold(code):
    return x86._fold_loads([Ins(i.op, list(i.args), list(i.defs), list(i.uses), hint=i.hint) for i in code], True)


def test_the_folded_instructions():
    c = _fold(SPLAT)
    assert [i.op for i in c] == ["vpbroadcastd"]
    assert c[0].args[1] == WORD and c[0].uses == [G[0], G[1]] and c[0].defs == [V[0]]
    c = _fold(HALVES)
    assert [i.op for i in c] == ["vmovdqu", "vinserti128"]
    assert c[0].args[0] == Reg(V[0], 128) and (c[0].args[1].base, c[0].args[1].disp) == (G[0], 16)
    assert c[1].args == [Reg(V[2], 256), Reg(V[0], 256), HIGH, Imm(1)] and c[1].uses == [V[0], G[2], G[1]]


ELSEWHERE = {
    "a store": Ins("mov", [Mem(G[2], w=64), Imm(0)], uses=[G[2]]),
    "a vector's store": Ins("vmovdqu", [Mem(G[2]), Reg(V[3], 256)], uses=[G[2], V[3]]),
    "a call": Ins("call", [Lab("f")], defs=[RAX]),
    "a call through a pointer": Ins("callind", [Reg(G[2], 64)], defs=[RAX], uses=[G[2]]),
    "a label": Ins("label", [Lab(".L")]),
    "a branch": Ins("jne", [Lab(".L")]),
    "a jump": Ins("jmp", [Lab(".L")]),
    "the base moved": Ins("add", [Reg(G[0], 64), Imm(4)], [G[0]], [G[0]]),
    "the index moved": Ins("add", [Reg(G[1], 64), Imm(4)], [G[1]], [G[1]]),
}


@pytest.mark.parametrize("what", list(ELSEWHERE))
@pytest.mark.parametrize("code", [SPLAT, HALVES], ids=["splat", "halves"])
def test_no_fold_past(code, what):
    """What would make the word at the operation another than the word at the load. In a join the second load is the
    one that moves; after it, before the operation."""
    at = len(code) - 1 if code is HALVES else 1
    assert [i.op for i in _fold(code[:at] + [ELSEWHERE[what]] + code[at:])] \
        == [i.op for i in code[:at] + [ELSEWHERE[what]] + code[at:]]


def _marked(code):
    code = [Ins(i.op, list(i.args), list(i.defs), list(i.uses)) for i in code]
    return [i.hint for i in x86._fold_loads(code, False)]


SPLAT_SSE = [SPLAT[0], Ins("movd", [Reg(V[0], 128), Reg(G[3], 32)], [V[0]], [G[3]]),
             Ins("pshufd", [Reg(V[0], 128), Reg(V[0], 128), Imm(0)], [V[0]], [V[0]])]


def test_the_sse2_mark_and_where_there_is_none():
    ld, mv, sh = SPLAT_SSE
    assert _marked(SPLAT_SSE) == [None, "load", None]
    wide = Ins("mov", [Reg(G[3], 64), Mem(G[0], w=64)], [G[3]], [G[0]])
    byte = Ins("movzx", [Reg(G[3], 32), Mem(G[0], w=8)], [G[3]], [G[0]])
    arg = Ins("mov", [Reg(G[3], 32), Mem(arg=5, w=32)], [G[3]])
    lane1 = Ins("pshufd", [Reg(V[0], 128), Reg(V[0], 128), Imm(0x55)], [V[0]], [V[0]])
    other = Ins("pshufd", [Reg(V[1], 128), Reg(V[0], 128), Imm(0)], [V[1]], [V[0]])              # aes_subword's
    again = Ins("mov", [Mem(G[2]), Reg(G[3], 64)], uses=[G[2], G[3]])
    unrelated = Ins("movd", [Reg(V[0], 128), Reg(G[2], 32)], [V[0]], [G[2]])
    for c in ([ld, unrelated, sh, again], [wide, mv, sh], [byte, mv, sh], [arg, mv, sh], [ld, mv, lane1], [ld, mv, other], SPLAT_SSE + [again],
              SPLAT_SSE + [ELSEWHERE["a label"], again], [ld, mv], [mv, sh]) + tuple(
              [ld, between, mv, sh] for between in ELSEWHERE.values()):
        assert _marked(c) == [None] * len(c)


def test_the_marked_movd_joins_only_its_own_load():
    """After the allocation: a spill put between the two, or a load of another register, leaves them as they were."""
    ld = Ins("mov", [Reg(RAX, 32), Mem(RCX, RDX, disp=8, w=32)], [RAX], [RCX, RDX])
    mv = Ins("movd", [Reg(PHYS["xmm3"], 128), Reg(RAX, 32)], [PHYS["xmm3"]], [RAX], hint="load")
    out, = x86._loaded_splats([ld, mv])
    assert out.op == "movd" and out.args == [mv.args[0], ld.args[1]] and out.uses == [RCX, RDX] and out.hint is None
    spill = Ins("mov", [Mem(RSP, disp=8, w=64), Reg(RAX, 64)], uses=[RSP, RAX])
    other = Ins("mov", [Reg(RDX, 32), Mem(RCX, w=32)], [RDX], [RCX])
    copy = Ins("mov", [Reg(RAX, 32), Reg(RCX, 32)], [RAX], [RCX])
    unmarked = Ins(mv.op, mv.args, mv.defs, mv.uses)
    for c in ([ld, spill, mv], [other, mv], [copy, mv], [ld, unmarked]):
        assert [i.op for i in x86._loaded_splats(c)] == [i.op for i in c]


def test_no_fold_of_what_is_read_twice():
    """A second reader anywhere in the function, before a label or after it."""
    far = Ins("label", [Lab(".L")])
    for load, code in ((SPLAT[0], SPLAT), (HALVES[0], HALVES), (HALVES[1], HALVES)):
        r = load.defs[0]
        again = Ins("mov" if r.cls == "g" else "vmovdqu", [Mem(G[2]), Reg(r, 64 if r.cls == "g" else 256)], uses=[G[2], r])
        for tail in ([again], [far, again]):
            assert [i.op for i in _fold(code + tail)] == [i.op for i in code + tail]


def test_no_fold_of_another_operation():
    ops = lambda c: [i.op for i in _fold(c)]
    wide = [Ins("mov", [Reg(G[3], 64), Mem(G[0], w=64)], [G[3]], [G[0]])] + SPLAT[1:]                # 8 bytes
    byte = [Ins("movzx", [Reg(G[3], 32), Mem(G[0], w=8)], [G[3]], [G[0]])] + SPLAT[1:]               # 1 byte
    arg = [Ins("mov", [Reg(G[3], 32), Mem(arg=5, w=32)], [G[3]])] + SPLAT[1:]                       # the caller's stack
    bytes_ = SPLAT[:2] + [Ins("vpbroadcastb", [Reg(V[0], 256), Reg(V[0], 128)], [V[0]], [V[0]])]
    lane0 = SPLAT[:2] + [Ins("vpbroadcastd", [Reg(V[1], 256), Reg(V[0], 128)], [V[1]], [V[0]])]     # V[0] may be read later
    others = SPLAT[:2] + [Ins("vpbroadcastd", [Reg(V[0], 256), Reg(V[1], 128)], [V[0]], [V[1]])]
    for c in (wide, byte, arg, bytes_, lane0, others):
        assert ops(c) == [i.op for i in c]
    for imm in (0x02, 0x21, 0x31, 0x08):
        c = HALVES[:2] + [Ins("vperm2i128", HALVES[2].args[:3] + [Imm(imm)], [V[2]], [V[0], V[1]])]
        assert ops(c) == [i.op for i in c]
    one = [Ins("vmovdqu", [Reg(V[0], 256), Mem(G[0])], [V[0]], [G[0]])] + HALVES[1:]               # 32 bytes, not twice 16
    assert ops(one) == [i.op for i in one]


@pytest.mark.parametrize("family,name,want", [
    ("transpose", "nvol_transpose_f32_avx2", {"vinserti128": 8, "vperm2i128": 0, "vbroadcasti128": 0}),
    ("transpose", "nvol_transpose_strided_f32_avx2", {"vinserti128": 8, "vperm2i128": 0, "vbroadcasti128": 0}),
    ("fft", "nvol_fft_complex_batch_avx2", {"vmovd": 2}),                   # the two signs, which are not loaded words
    ("conv", "nvol_conv13_f32_avx2", {"vmovd": 0}),
    ("conv16", "nvol_conv13_q15_avx2", {"vmovd": 1}),                       # the last tap, of 16 bits
    ("rfft", "nvol_rfft_split_batch_avx2", {"vmovd": 0}),
    ("rfft", "nvol_rfft_merge_batch_avx2", {"vmovd": 0}),
    ("conv16", "nvol_conv13_q15_sse2", {"movd": 7}),                        # six from memory, and the last tap
    ("mollify27", "nvol_mollify27_row_f32_sse2", {"movd": 54})])
def test_kernels_read_memory_with_the_operation(family, name, want):
    mod = build_modules([family])["x86_64"]
    c = compile_function(mod.fn(name), "sysv", None, mod)
    assert {op: _count(c, op) for op in want} == want
    if name.endswith("_sse2"):
        assert sum(i.op == "movd" and isinstance(i.args[1], Mem) for i in c) == {"conv16": 6}.get(family, want["movd"])


def test_the_c_joins_two_halves_as_the_assembly_does():
    """GCC keeps two broadcasts and a permute as they are, so the C is written with the insertion."""
    from nvol.backends import c as c_backend
    join = "_mm256_inserti128_si256(_mm256_castsi128_si256(_mm_loadu_si128("
    for lang in ("c", "cpp"):
        text = "".join(c_backend.generate(build_modules(["transpose"]), lang).values())
        assert text.count(join) == 16 and "permute2x128" not in text and "broadcastsi128" not in text
    mod = ir.Module("folds")
    mod.functions += [_fn_fold(case) for case in FOLDS]
    text = c_backend.generate(mod, "c")["nvol.c"]
    bodies = {case: text.split(f"t_avx2_fold_{case}(")[1].split("\n}")[0] for case in FOLDS}
    assert [case for case, body in bodies.items() if join in body] == ["halves"]       # two operands of the join, no lets
