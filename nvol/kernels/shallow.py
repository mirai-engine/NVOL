"""Two rows of the scheme of Kurganov and Petrova for a sheet of shallow water, in f32 lanes, each cell equal bit
for bit to the scalar loop's.

    nvol_minmod_slopes_f32(out, west, mine, east, dx, theta, n)
        a = theta ((mine - west) / dx),  b = (east - west) / (2 dx),  c = theta ((east - mine) / dx)
        out[i] = min(a, b, c) where the three are > 0,  max(a, b, c) where they are < 0,  else +0

    nvol_shallow_velocity_f32(out, h, q, eps, n)
        out[i] = q / h where h^4 >= eps,  else sqrt(2) h q / sqrt(h^4 + eps)

The first is the slope of a cell limited by the generalized minmod (eq. 3.18), the second the velocity of a discharge
q over a depth h that may be nearly 0 (eq. 3.24). They are the loops of mirai's shallow_step
(plugins/physics/runtime/sim/fluid_shallow.odin, shallow_minmod and shallow_velocity).

Reference: https://doi.org/10.4310/CMS.2007.v5.n1.a6
           Kurganov, A., & Petrova, G. (2007). A second-order well-balanced positivity preserving central-upwind scheme
           for the Saint-Venant system. Communications in Mathematical Sciences, 5(1), 133-160.

The caller mirrors the neighbours that are walls into west and east first. dx, theta and eps are the bits of an f32, in a
u32.

The same bits as the scalar loops: their operations in their order, one rounding each, no fusing, the division and the
root correctly rounded (nvol/floats.py). What is done in another way gives the same value:

- One division fewer in a slope. x -> theta (x / dx), each step rounded, never decreases, so the lesser of a and c is
  theta (near / dx), near being the lesser of the two differences. b keeps its own division.
- One sign for the three. Where a and c agree in sign, b has it too, or is 0. So the sign of east - west comes off the
  three differences, one least serves both signs, and the sign goes back on. A cell whose differences disagree, or are 0
  or a NaN, fails one of the two comparisons and gives +0.
- One division for a velocity. Its two forms are both quotients, so the numerator and the denominator are chosen first.

A row of depths starts without the root, up to the first vector with a cell under the threshold, and goes on with it to
its end: one branch to mispredict in a row, where one a vector costs up to twice as much on rows with scattered dry cells.

Contract: any n, 0 included; out overlaps no input (the last vector of a row whose length is not a multiple of the
lanes covers cells already written, and computes them again); any alignment. dx positive with 2 dx finite, theta positive
and finite, eps positive and finite: not checked.

- A slope is never a NaN: with one among a, b and c, the scalar loop's comparisons fail, and both give +0.
- A velocity is a NaN where the scalar's is; which one is not specified. A depth of 0 gives a zero, with the sign of
  h q. A negative depth is taken as any other: h^4 is positive.
- No lane divides by a denominator that the scalar loop would not divide by: h = 0 does not raise the flag of the
  division by zero. A lane whose result is discarded may raise the others (inexact, underflow, overflow), which neither
  loop reads.
- MXCSR and FPCR stay as they are. A depth under 3.3e-10 and not 0 can have a subnormal power, and then a cell
  takes some 15 times as long (26 times in the scalar loop) unless the caller sets the flush.

Paths: AVX2 (8 cells per vector; rows under 8 go to SSE2's), SSE2 (4) on x86_64; NEON (4) on aarch64.
A row under 4 goes a cell at a time, in a vector of copies of it."""
from __future__ import annotations

from ..ir import MPTR, PTR, U32, USIZE, Builder, Call, Function, Module, Not, land, prim
from ..isa import ISAS

SLOPES, VELOCITY = "nvol_minmod_slopes_f32", "nvol_shallow_velocity_f32"
TAIL = " Any n, 0 included; out apart from the inputs. Bit for bit the scalar loop. Returns 0."
DOC = {SLOPES: "The slopes of a row of cells limited by the generalized minmod (Kurganov and Petrova 2007, eq. 3.18): "
               "the least in size of theta (mine - west) / dx, (east - west) / (2 dx) and theta (east - mine) / dx "
               "where the three agree in sign, else +0, also with a NaN. dx and theta: the bits of a positive f32." + TAIL,
       VELOCITY: "The velocities of discharges q over depths h (Kurganov and Petrova 2007, eq. 3.24): q / h where "
                 "h^4 >= eps, else sqrt(2) h q / sqrt(h^4 + eps). eps: the bits of a positive f32." + TAIL}
SIGN, ROOT_2 = 0x8000_0000, 0x3FB5_04F3         # as f32 bits


def _add(x, y):
    return prim("vaddf32", x, y)


def _sub(x, y):
    return prim("vsubf32", x, y)


def _mul(x, y):
    return prim("vmulf32", x, y)


def _div(x, y):
    return prim("vdivf32", x, y)


def _above(x, y):
    return prim("vcmpgtf32", x, y)


def _params(b, name):
    arrays, scalars = (("west", "mine", "east"), ("dx", "theta")) if name == SLOPES else (("h", "q"), ("eps",))
    return (b.param("out", MPTR), *(b.param(a, PTR) for a in arrays), *(b.param(s, U32) for s in scalars),
            b.param("n", USIZE))


def core(isa, name) -> Function:
    b = Builder(f"{name}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{name}: the {isa.name} lanes ({isa.bytes // 4} cells per vector)")
    params = _params(b, name)
    out, n = params[0], params[-1]
    if isa.name == "avx2":
        with b.if_(n < 8, likely=False):
            b.ret(Call(f"{name}_sse2", list(params), USIZE))

    if name == SLOPES:
        west, mine, east, dx, theta = params[1:-1]
        width, limit = b.let("width", prim("vsplat32", dx)), b.let("limit", prim("vsplat32", theta))
        twice = b.let("twice", _add(width, width))
        zero, sign = b.let("zero", prim("vzero")), b.let("sign", prim("vsplat32", SIGN))

        def cells(load, x):
            w, m, e = (b.let(k, load(p + x)) for k, p in (("w", west), ("m", mine), ("e", east)))
            back, across, ahead = b.let("back", _sub(m, w)), b.let("across", _sub(e, w)), b.let("ahead", _sub(e, m))
            s = b.let("s", prim("vand", across, sign))
            back = b.let("back", prim("vxor", back, s))
            near = prim("vminf32", back, prim("vxor", ahead, s))
            central = _div(prim("vxor", across, s), twice)
            # a NaN of the one-sided slope must reach the comparison, so it is the second operand (nvol/floats.py)
            least = b.let("least", prim("vminf32", central, _mul(limit, _div(near, width))))
            keep = prim("vand", _above(back, zero), _above(least, zero))
            return prim("vand", prim("vxor", least, s), keep)
    else:
        h, q, eps = params[1:-1]
        shore, root_2 = b.let("shore", prim("vsplat32", eps)), b.let("root_2", prim("vsplat32", ROOT_2))

        def fourth(depth):
            return _mul(_mul(_mul(depth, depth), depth), depth)

        def cells(load, x):
            depth, flow = b.let("depth", load(h + x)), b.let("flow", load(q + x))
            h4 = b.let("h4", fourth(depth))
            dry = b.let("dry", _above(shore, h4))

            def pick(p, r):
                """p where the cell is under the threshold, else r."""
                return prim("vor", prim("vand", p, dry), prim("vandnot", r, dry))
            return _div(pick(_mul(_mul(root_2, depth), flow), flow), pick(prim("vsqrtf32", _add(h4, shore)), depth))

    end, x = b.let("end", n << 2), b.var("x", 0)                # bytes
    if isa.name != "avx2":
        with b.if_(n < 4, likely=False):
            with b.while_(x < end):
                cell = cells(lambda p: prim("vsplat32", prim("load32u", p)), x)
                b.store32(out + x, (prim("lane64_0", cell) & 0xFFFF_FFFF).cast(U32))
                b.set(x, x + 4)
            b.ret(0)
    last = b.let("last", end - isa.bytes)                       # where the last vector starts
    if name == VELOCITY:                                        # no root while no cell needs it
        depth = prim("load_u", h + x)
        some_dry = prim("any_nonzero", _above(shore, fourth(depth)))
        with b.while_(land(x <= last, Not(some_dry))):
            b.store_vec(out + x, _div(prim("load_u", q + x), depth))
            b.set(x, x + isa.bytes)
    with b.while_(x < end):
        with b.if_(x > last, likely=False):                     # cells left, fewer than a vector: back up
            b.set(x, last)
        b.store_vec(out + x, cells(lambda p: prim("load_u", p), x))
        b.set(x, x + isa.bytes)
    b.ret(0)
    return b.build()


def dispatcher(mod: Module, arch: str, name: str) -> None:
    """A public entry: once per process the AVX2 or SSE2 core (x86), NEON (aarch64)."""
    b = Builder(name, USIZE, public=True, doc=DOC[name], noinline=True)
    params = list(_params(b, name))
    if arch == "aarch64":
        b.ret(Call(f"{name}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name}_avx2"), (None, f"{name}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for name in (SLOPES, VELOCITY):
        for isa in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
            mod.functions.append(core(ISAS[isa], name))
        dispatcher(mod, arch, name)
