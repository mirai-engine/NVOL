"""ARCHIVED, not used. nvol_transpose_f32 as a call to nvol_transpose_strided_f32, with the matrix's sides for strides: one copy
of the blocks where nvol/kernels/transpose.py now emits two (PENDING, O5, rows that are not contiguous).

Why it left: it loses at the shapes of its clients. Only 256 x 1 and 256 x 3 gain, 3-6 %. ns a value in Odin on an i5-7400, the median of five rounds
(docs/benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md, "O5, with strides"):

    w x h      blocks of its own    as a call
    8 x 256         0.095             0.104     +9.1 %
    8 x 512         0.096             0.102     +7.2 %
    256 x 8         0.077             0.077     +0.7 %
    8 x 8           0.194             0.209     +7.9 %
    12 x 12         0.206             0.236    +14.2 %
    1 x 1          10.622            12.345    +16.2 %

The strides and the sides are four values where the matrix alone has two, and the registers do not reach; and the call takes
1.7 ns. What it saved is 1.5 KiB of code.

To run it again, put this in nvol/kernels/transpose.py in place of dispatcher and build, and generate."""
from nvol.ir import MPTR, PTR, USIZE, Builder, Call
from nvol.isa import ISAS
from nvol.kernels.transpose import DOC, NAME, STRIDED, STRIDED_DOC, core, dispatcher


def build(isas, mod):
    arch = getattr(mod, "arch", "x86_64")
    for isa in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
        mod.functions.append(core(ISAS[isa], STRIDED))
    dispatcher(mod, arch, STRIDED, STRIDED_DOC)
    b = Builder(NAME, USIZE, public=True, doc=DOC, noinline=True)
    out, src, w, h = b.param("out", MPTR), b.param("src", PTR), b.param("w", USIZE), b.param("h", USIZE)
    b.ret(Call(STRIDED, [out, h, src, w, w, h], USIZE))
    mod.functions.append(b.build())
