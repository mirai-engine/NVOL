"""Constant time, second layer: NVOL's own machine code of every `ct` function (the rules of
nvol/ctcheck.py, docs/CRYPTO_API.md), x86-64 (System V and Win64) and A64.

It reads the allocated machine IR that the printers spell (NASM, MASM and GNU as print the same
instructions, which tests/test_asm_syntaxes.py checks byte for byte), so one check covers the
four assembly files. Secrecy starts in the argument registers (or stack slots) of the secret
parameters and flows forward through every instruction's `defs` and `uses`, through the flags,
and through the stack's spill slots, joined at every label until nothing changes. A pointer
parameter named secret points to secret data: what is loaded through it, or through a pointer
computed from it (mov, lea, add, sub), is secret. The code must not

  * jump on flags computed from a secret (jcc), or test a secret register (cbz, cbnz, tbz,
    tbnz);
  * select on such flags (cmov, csel, csinv), as docs/CRYPTO_API.md forbids. valgrind does
    not catch this one: memcheck carries the undefinedness through a conditional move and
    reports only a later branch or address, and the drivers mark results defined before they
    check them (audit A40). setcc and cset, which only copy a flag into a register, are
    allowed;
  * address memory with a secret base or index register;
  * call a function with a secret argument unless the callee is a `ct` function that takes
    that parameter as secret.

An instruction this module does not classify is an error, not a guess: a new opcode in the
lowering must be added to one of the sets below before a `ct` function can use it. As in the
first layer, memory other than the spill slots is not tracked: a secret stored through a public
pointer and loaded back reads as public."""
from __future__ import annotations

from .. import ir
from .abi import ABIS
from .mir import CONDJUMPS, JUMPS, Lab, Mem, Reg

# x86-64: every opcode the lowering emits, by what it does to the flags
X86_FLAGS = {"add", "and", "bsf", "bsr", "bt", "cmp", "imul", "or", "popcnt", "sar", "shl", "shr",
             "sub", "test", "xor", "pcmpistri", "vptest", "rol", "ror", "mul"}
X86_KEEP = {"align", "endprolog", "label", "lea", "mov", "movd", "movdqa", "movdqu", "movq",
            "movsxd", "movzx", "not", "pop", "push", "ret", "vzeroupper",
            "paddb", "paddq", "palignr", "pand", "pcmpeqb", "pminub", "pmovmskb", "por",
            "psadbw", "pshufb", "pshufd", "psrlw", "psubb", "punpckhqdq", "pxor",
            "vbroadcasti128", "vextracti128", "vmovd", "vmovdqa", "vmovdqu", "vmovq", "vpaddb",
            "vpaddq", "vpalignr", "vpand", "vpbroadcastb", "vpcmpeqb", "vperm2i128", "vpermq",
            "vpextrq", "vpminub", "vpmovmskb", "vpor", "vpsadbw", "vpshufb", "vpsrlw", "vpsubb",
            "vpunpckhbw", "vpunpcklbw", "vpxor",
            # phase C's lane primitives (nvol/lanes.py)
            "bswap", "paddd", "pmuludq", "punpckldq", "punpckhdq", "punpcklqdq", "pslld", "psrld",
            "psllq", "psrlq", "pslldq", "psrldq", "vpaddd", "vpmuludq", "vpunpckldq",
            "vpunpckhdq", "vpunpcklqdq", "vpunpckhqdq", "vpslld", "vpsrld", "vpsllq", "vpsrlq",
            "vpslldq", "vpsrldq", "vpbroadcastd", "vpshufd",
            # AES-NI (nvol/aesni.py): constant time in hardware
            "aesenc", "aesenclast", "aeskeygenassist", "vaesenc", "vaesenclast", "vaeskeygenassist",
            "aesdec", "aesdeclast", "aesimc", "vaesdec", "vaesdeclast", "vaesimc",
            # and the carry-less multiply (GHASH): fixed latency since Westmere
            "pclmulqdq", "vpclmulqdq",
            # f32 lanes (nvol/floats.py): no flags. Not constant-time in general (a subnormal
            # operand may take a microcode assist, and a division or a root takes as long as its
            # operands ask); no secret-dependent kernel uses them
            "addps", "subps", "mulps", "vaddps", "vsubps", "vmulps", "divps", "vdivps", "cmpps", "vcmpps",
            "sqrtps", "vsqrtps", "minps", "vminps",
            "addpd", "subpd", "mulpd", "cvtpd2ps", "vaddpd", "vsubpd", "vmulpd", "vcvtpd2ps", "vinserti128",
            # i16 lanes (nvol/ints16.py)
            "paddsw", "psubsw", "pmaddwd", "punpcklwd", "punpckhwd", "pmulhrsw", "pmulhw", "pmullw",
            "paddw", "psraw", "pshuflw", "vpaddsw", "vpsubsw", "vpmaddwd", "vpunpcklwd",
            "vpunpckhwd", "vpmulhrsw", "vpsraw", "vpbroadcastw",
            # between f32 and integers (nvol/ints32.py)
            "packssdw", "vpackssdw", "cvttps2dq", "vcvttps2dq", "cvtdq2ps", "vcvtdq2ps", "maxps", "vmaxps", "psrad", "vpmovsxwd"}
X86_SETCC = {"sete", "setne"}
X86_CMOV = {"cmova", "cmovb", "cmovne"}
X86_STORES = {"mov", "movd", "movdqa", "movdqu", "movq", "vmovd", "vmovdqa", "vmovdqu", "vmovq",
              "vextracti128", "vpextrq"}
# A64
A64_FLAGS = {"cmp", "cmn"}
A64_KEEP = {"add", "adrl", "align", "and", "bic", "cfi", "clz", "dup", "eor", "fmovdx", "fmovxd",
            "label", "ldp", "ldr", "ldrb", "ldrh", "ldrsw", "lsl", "lsr", "mov", "movi",
            "movimm", "mul", "mvn", "orr", "rbit", "ret", "stp", "str", "strb", "sub", "umovb",
            "umovd", "vadd", "vadd2d", "vaddpd", "vaddvb", "vand", "vcmeq", "vcnt8b", "vext",
            "vmov", "vorr", "vshrn", "vsshr", "vsub", "vtbl", "vuaddlp2d", "vuaddlp4s",
            "vuaddlp8h", "vumaxp", "vumin", "vushr",
            # phase C's lane primitives (nvol/lanes.py)
            "ror", "rev", "umulh", "vadd4s", "vzip1s", "vzip2s", "vzip1d", "vzip2d", "vshl4s",
            "vushr4s", "vshl2d", "vushr2d", "vsri4s", "vsri2d", "vrev32h", "vrev64s", "vxtn",
            "vumull", "dup4s", "vinsd1", "veor",
            # f32 lanes (nvol/floats.py)
            "vfadd4s", "vfsub4s", "vfmul4s", "vfdiv4s", "vfcmeq4s", "vfcmgt4s",
            "vfadd2d", "vfsub2d", "vfmul2d", "vfcvtn", "vfsqrt4s", "vfmin4s",
            # i16 lanes (nvol/ints16.py)
            "vsqadd8h", "vsqsub8h", "vsqrdmulh8h", "vzip1h", "vzip2h", "vsshr8h", "vsmull4s",
            "vsmull2_4s", "vaddp4s", "dup8h",
            # between f32 and integers (nvol/ints32.py)
            "vscvtf4s", "vfcvtzs4s", "vsxtl4s", "vsqxtn4h", "vsqxtn2_8h", "vbsl",
            # ARMv8 AES and PMULL (no data-dependent timing, as AES-NI's)
            "vaese", "vaesd", "vaesmc", "vaesimc", "vpmull", "vpmull2", "umovs"}
A64_SETCC = {"cset"}
A64_CMOV = {"csel", "csinv"}
A64_STORES = {"str", "strb", "stp"}
CALLS = {"call", "callind", "tailcall"}
ENDS = {"ret", "jmp", "tailjmp", "tailcall"}
# reg, reg forms that zero the destination whatever it held
ZEROING = {"xor", "sub", "pxor", "vpxor", "eor"}
# pointer arithmetic: a pointer to secret data stays one
PTR_OPS = {"mov", "lea", "add", "sub"}


class _State:
    __slots__ = ("s", "p", "slots", "pslots", "outs", "pouts", "flags")

    def __init__(self, s=(), p=(), slots=(), pslots=(), outs=(), pouts=(), flags=False):
        self.s, self.p = set(s), set(p)                    # registers: secret, pointer to secret
        self.slots, self.pslots = set(slots), set(pslots)  # spill slots: the same
        self.outs, self.pouts = set(outs), set(pouts)      # outgoing stack arguments ([rsp + d])
        self.flags = flags                                 # the flags hold a secret

    def copy(self):
        return _State(self.s, self.p, self.slots, self.pslots, self.outs, self.pouts, self.flags)

    def _n(self):
        return (len(self.s), len(self.p), len(self.slots), len(self.pslots), len(self.outs),
                len(self.pouts), self.flags)

    def join(self, o) -> bool:
        n = self._n()
        self.s |= o.s; self.p |= o.p; self.slots |= o.slots; self.pslots |= o.pslots
        self.outs |= o.outs; self.pouts |= o.pouts
        self.flags = self.flags or o.flags
        return n != self._n()


def _name(r) -> str:
    return getattr(r, "name", str(r))


class _Check:
    def __init__(self, f: ir.Function, abi_name: str, mod: ir.Module):
        self.f, self.abi, self.mod = f, ABIS[abi_name], mod
        a64 = abi_name == "aapcs64"
        self.flags_ops, self.keep = (A64_FLAGS, A64_KEEP) if a64 else (X86_FLAGS, X86_KEEP)
        self.setcc, self.cmov = (A64_SETCC, A64_CMOV) if a64 else (X86_SETCC, X86_CMOV)
        self.stores = A64_STORES if a64 else X86_STORES
        self.a64 = a64
        self.errors: list = []
        # the secret parameters: argument registers, or incoming stack arguments by index
        self.stack_s, self.stack_p = set(), set()
        init = _State()
        for i, prm in enumerate(f.params):
            if prm.name not in f.secret:
                continue
            assert prm.ty is not ir.VEC, (f.name, "vector parameters are not passed in registers here")
            ptr = prm.ty in (ir.PTR, ir.MPTR)
            r = self.abi.arg_reg(i)
            if r is None:
                (self.stack_p if ptr else self.stack_s).add(i)
            else:
                (init.p if ptr else init.s).add(r.name)
        self.init = init

    def bad(self, k: int, ins, what: str) -> None:
        msg = f"{self.f.name} [{self.abi.name}] #{k} {ins.op}: {what}"
        if msg not in self.errors:
            self.errors.append(msg)

    def mem_reads(self, ins) -> list:
        out = []
        for j, a in enumerate(ins.args):
            if isinstance(a, Mem) and not (j == 0 and ins.op in self.stores):
                out.append(a)
        return out

    def step(self, k: int, ins, st: _State) -> None:
        op = ins.op
        if op not in self.flags_ops and op not in self.keep and op not in self.setcc \
                and op not in self.cmov and op not in CALLS and op not in JUMPS \
                and op not in CONDJUMPS and op not in ENDS:
            raise ValueError(f"{self.f.name}: opcode {op!r} has no constant-time rule")
        uses = [_name(r) for r in ins.uses]
        for a in ins.args:
            if isinstance(a, Mem) and op != "lea":     # lea only computes the address
                if any(_name(r) in st.s for r in (a.base, a.index) if r is not None):
                    self.bad(k, ins, "a memory operand with a secret base or index")
        if op in CONDJUMPS:
            if op in ("cbz", "cbnz", "tbz", "tbnz"):
                if any(u in st.s for u in uses):
                    self.bad(k, ins, "a branch on a secret register")
            elif st.flags:
                self.bad(k, ins, "a branch on flags computed from a secret")
            return
        if op in self.cmov and st.flags:
            self.bad(k, ins, "a conditional move on flags computed from a secret")
        if op in CALLS:
            self.call(k, ins, st)
            return
        reads = self.mem_reads(ins)
        secret = any(u in st.s for u in uses)
        if (op in self.setcc or op in self.cmov) and st.flags:
            secret = True
        ptr = op in PTR_OPS and any(u in st.p for u in uses)
        for m in reads:
            base = [_name(r) for r in (m.base, m.index) if r is not None]
            if m.spill is not None:
                secret |= m.spill in st.slots
                ptr |= m.spill in st.pslots
            elif m.arg is not None:
                secret |= m.arg in self.stack_s
                ptr |= m.arg in self.stack_p
            elif op == "lea":
                ptr |= any(b in st.p for b in base)
            else:
                secret |= any(b in st.p for b in base)
        # a store into an outgoing stack argument ([rsp + d] before a call, audit A13): the
        # call reads it as the argument of that position
        m0 = ins.args[0] if ins.args else None
        if isinstance(m0, Mem) and op in self.stores and m0.spill is None and m0.arg is None \
                and m0.index is None and m0.sym is None and _name(m0.base) in ("rsp", "sp"):
            vals = [u for u in uses if u not in ("rsp", "sp")]
            st.outs.discard(m0.disp); st.pouts.discard(m0.disp)
            if any(v in st.s for v in vals):
                st.outs.add(m0.disp)
            if any(v in st.p for v in vals):
                st.pouts.add(m0.disp)
        # a store into a spill slot carries the stored register's secrecy
        if ins.args and isinstance(ins.args[0], Mem) and op in self.stores and ins.args[0].spill is not None:
            slot = ins.args[0].spill
            vals = [u for u in uses if u not in [_name(r) for r in (ins.args[0].base, ins.args[0].index) if r is not None]]
            st.slots.discard(slot); st.pslots.discard(slot)
            if any(v in st.s for v in vals):
                st.slots.add(slot)
            if any(v in st.p for v in vals):
                st.pslots.add(slot)
        if op in ZEROING and len(ins.args) >= 2 and all(isinstance(a, Reg) for a in ins.args[-2:]) \
                and _name(ins.args[-1].r) == _name(ins.args[-2].r):
            secret = ptr = False
        if op in self.flags_ops:
            st.flags = secret
        for d in ins.defs:
            n = _name(d)
            partial = not self.a64 and ins.args and isinstance(ins.args[0], Reg) \
                and _name(ins.args[0].r) == n and ins.args[0].w < 32 and op != "movzx"
            if not partial:
                st.s.discard(n); st.p.discard(n)
            if secret:
                st.s.add(n)
            if ptr:
                st.p.add(n)

    def call(self, k: int, ins, st: _State) -> None:
        target = ins.args[0].name if ins.args and isinstance(ins.args[0], Lab) else None
        sym = ins.args[0].sym if ins.args and isinstance(ins.args[0], Mem) else None
        if isinstance(sym, str) and sym.endswith("_ptr"):
            target = sym[:-4]       # through a dispatched function's pointer (lower._target)
        g = None
        if target and self.mod:
            try:
                g = self.mod.fn(target)
            except KeyError:
                g = None
        tainted = False
        # a known callee reads only its parameters' registers; an unknown one, any of them;
        # the C glue's CPU checks (nvol_cpu_*, the cpu_* primitives) take none
        glue = g is None and bool(target) and target.startswith("nvol_cpu_")
        regs = () if glue else self.abi.args[:len(g.params)] if g is not None else self.abi.args
        for i, r in enumerate(regs):
            if r in st.s or r in st.p:
                tainted = True
                q = g.params[i] if g and i < len(g.params) else None
                if q is None or not g.ct or q.name not in g.secret:
                    self.bad(k, ins, f"a secret argument ({r}) to {target or 'an indirect call'}, "
                                     "which does not take it as secret")
        # the arguments past the registers, on the stack (System V from the 7th, Win64 from
        # the 5th): [rsp + shadow + 8 * (i - registers)] at the call
        nreg = len(self.abi.args)
        stack = range(0) if glue else range(nreg, len(g.params)) if g is not None else \
            range(nreg, nreg + 1 + max([(d - self.abi.shadow) // 8 for d in st.outs | st.pouts], default=-1))
        for i in stack:
            d = self.abi.shadow + 8 * (i - nreg)
            if d in st.outs or d in st.pouts:
                tainted = True
                q = g.params[i] if g and i < len(g.params) else None
                if q is None or not g.ct or q.name not in g.secret:
                    self.bad(k, ins, f"a secret stack argument (#{i}) to "
                                     f"{target or 'an indirect call'}, which does not take it as secret")
        st.outs.clear(); st.pouts.clear()
        for c in ins.clobbers:
            st.s.discard(_name(c)); st.p.discard(_name(c))
        st.flags = False
        if tainted:
            st.s.add(self.abi.ret)

    def run(self, code: list) -> list:
        labels = {}
        while True:
            changed, cur = False, self.init.copy()
            self.errors = []
            for k, ins in enumerate(code):
                if ins.op == "label":
                    name = ins.args[0].name
                    if cur is None:
                        cur = labels.get(name, _State()).copy()
                    else:
                        if name not in labels:
                            labels[name] = _State()
                        changed |= labels[name].join(cur)
                        cur = labels[name].copy()
                    continue
                if cur is None:
                    continue
                self.step(k, ins, cur)
                if ins.op in JUMPS or ins.op in CONDJUMPS:
                    tgt = ins.args[0].name
                    labels.setdefault(tgt, _State())
                    changed |= labels[tgt].join(cur)
                if ins.op in ENDS:
                    cur = None
            if not changed:
                return self.errors


def check_function(f: ir.Function, abi_name: str, mod: ir.Module = None, code: list = None) -> list:
    """The violations of f's machine code for one ABI (empty when it keeps the rules). `code`:
    already compiled code (else compile_function's)."""
    assert f.ct, f.name
    if code is None:
        from . import compile_function
        code = compile_function(f, abi_name, None, mod)
    return _Check(f, abi_name, mod).run(code)


def abis_of(mod: ir.Module) -> tuple:
    return ("aapcs64",) if getattr(mod, "arch", "x86_64") == "aarch64" else ("sysv", "win64")


def check_module(mod: ir.Module, abis: tuple = None, lowered: dict = None) -> list:
    """Every ct function of mod, for every ABI of its architecture (or those in `abis`).
    lowered: {ABI: nvol.asm.lower_library's result}, for the ABIs whose code is known."""
    out = []
    for a in abis or abis_of(mod):
        code = {n: c for n, c, _ in lowered[a][0]} if lowered and a in lowered else {}
        for f in mod.functions:
            if f.ct and not f.ifunc:   # a dispatcher has no code of its own (the IR check checks it)
                out += check_function(f, a, mod, code.get(f.name))
    return out
