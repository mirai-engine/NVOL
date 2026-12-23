"""Rows of a 7-point operator on a grid split by colours: red-black Gauss-Seidel, the residual and
the operator, in f32 lanes, each cell equal bit for bit to the scalar loop's.

    nvol_gs7_relax_row_f32(q, o, r, t, w, stride_w, h, hm, s, n)
        q[c] = (r[c] + sum over the sides of w[side][c] o[neighbour]) / t[c]    where t[c] > 0
    nvol_gs7_residual_row_f32(out, q, o, r, e, w, stride_w, h, hm, s, n)
        out[c] = r[c] - e[c] q[c] - sum over the sides of w[side][c] (q[c] - o[neighbour])
    nvol_gs7_apply_row_f32(out, q, o, e, w, stride_w, h, hm, s, n)
        out[c] = e[c] q[c] + sum over the sides of w[side][c] (q[c] - o[neighbour])

They are mirai's vof_relax, vof_residual_at and vof_operate (plugins/physics/runtime/sim/
fluid_vof_multigrid.odin): the pressure of a volume of fluid, on every level of its multigrid.

Layout. The cell (i, j, k) of an n x m x n grid has the colour (i + j + k) mod 2 and lies in that
colour's array at (k m + j) h + floor(i / 2), h being half a row rounded up to 8. Its six
neighbours are of the other colour. For the row (j, k) of a colour, with s = (colour + j + k) mod 2,
they lie in the other colour's array, from the same offset c, at

    +x: c + s    -x: c + s - 1    +y: c + h    -y: c - h    +z: c + hm    -z: c - hm    (hm = h m)

so a vector of consecutive cells reads each side with one unaligned load and every lane does useful
work. The arrays of a row's arguments start at the row: q, r, t, e and out in its own colour, o in
the other one. w holds the six weights of a cell in arrays stride_w apart, in the order above.

The same bits as the scalar, which skips a side of weight 0 (a wall):

- one rounding per operation, the sides in order, no fusing (nvol/floats.py);
- a skipped side must leave the sum as it is, whatever its neighbour holds. x - (+0) = x for every
  x, -0 included, while x + (+0) turns -0 into +0. So each term is subtracted, masked to +0 where
  the weight is 0, and a sum takes the weight negated: x - (-w) q = x + w q, in every bit;
- the division is the instruction. t[c] is e[c] plus the weights that are not 0, added in the order
  of the sides, which the caller keeps from its setup.

Contract: n a multiple of 8, and it may be 0; the padding of a row holds w = 0, and t = 0 for the
relaxation (its q stays) or e = r = 0 for the other two (their out is 0); every neighbour above is
readable whatever its weight, so an array has hm + 1 cells before its first row and after its last;
q does not overlap o. Weights and data hold no NaN. Lengths and strides count cells (f32).

Paths: AVX2 (8 cells per vector), SSE2 (4) on x86_64; NEON (4) on aarch64. The relaxation was
measured against the list of cells with vgatherdps and against dense rows of both colours, which
lose on an i5-7400: harness/odin/gsbench keeps them (docs/benchmarks/
2026-12-23-phase-o-prototypes-i5-7400-windows.md)."""
from __future__ import annotations

from ..ir import MPTR, PTR, USIZE, Builder, Call, Function, Module, prim
from ..isa import ISAS

_COMMON = ("The row of one colour of a grid split by colours (nvol/kernels/gs7.py); a side of weight "
           "0 is skipped; bit for bit the scalar loop. n a multiple of 8; strides in cells. Returns 0.")
DOCS = {
    "relax": "Red-black Gauss-Seidel: q = (r + sum of w * o at the six sides) / t where t > 0. " + _COMMON,
    "residual": "out = r - e * q - sum of w * (q - o at the six sides). " + _COMMON,
    "apply": "out = e * q + sum of w * (q - o at the six sides). " + _COMMON,
}
ARRAYS = {"relax": ("q", "o", "r", "t", "w"), "residual": ("out", "q", "o", "r", "e", "w"),
          "apply": ("out", "q", "o", "e", "w")}
SIGN = 0x8000_0000


def name(op: str) -> str:
    return f"nvol_gs7_{op}_row_f32"


def _params(b, op) -> dict:
    ps = {a: b.param(a, MPTR if k == 0 else PTR) for k, a in enumerate(ARRAYS[op])}
    ps.update({a: b.param(a, USIZE) for a in ("stride_w", "h", "hm", "s", "n")})
    return ps


def core(op: str, isa) -> Function:
    b = Builder(f"{name(op)}_{isa.name}", USIZE, isa=isa.name, noinline=True,
                doc=f"{name(op)}: the {isa.name} lanes ({isa.bytes // 4} cells per vector)")
    p = _params(b, op)
    f = prim
    end = b.let("end", p["n"] << 2)                          # everything below is in bytes
    step = b.let("step", p["stride_w"] << 2)
    h, hm = b.let("hb", p["h"] << 2), b.let("hmb", p["hm"] << 2)
    west = b.let("west", p["o"] + (p["s"] << 2) - 4)         # -x; +x is the next cell
    sides = [west, west, b.let("up", p["o"] + h), b.let("down", p["o"] - h),
             b.let("front", p["o"] + hm), b.let("back", p["o"] - hm)]
    weights = [p["w"]]
    for k in range(1, 6):
        weights.append(b.let(f"w{k}", weights[-1] + step))
    zero = b.let("zero", f("vzero"))
    if op != "residual":
        sign = b.let("sign", f("vsplat32", SIGN))
    x = b.var("x", 0)
    with b.while_(x < end):
        if op != "relax":
            q = b.let("qc", f("load_u", p["q"] + x))
        if op == "relax":
            acc = b.var("acc", f("load_u", p["r"] + x))
        elif op == "residual":
            acc = b.var("acc", f("vsubf32", f("load_u", p["r"] + x), f("vmulf32", f("load_u", p["e"] + x), q)))
        else:
            acc = b.var("acc", f("vmulf32", f("load_u", p["e"] + x), q))
        for k in range(6):
            w = b.let("wc", f("load_u", weights[k] + x))
            v = f("load_u", (sides[k] + x) + 4 if k == 0 else sides[k] + x)
            if op != "relax":
                v = f("vsubf32", q, v)
            term = f("vmulf32", w if op == "residual" else f("vxor", w, sign), v)
            b.set(acc, f("vsubf32", acc, f("vandnot", term, f("vcmpeqf32", w, zero))))
        if op == "relax":
            t = b.let("tc", f("load_u", p["t"] + x))
            keep = b.let("keep", f("vcmpgtf32", t, zero))
            old = f("vandnot", f("load_u", p["q"] + x), keep)
            b.store_vec(p["q"] + x, f("vor", f("vand", f("vdivf32", acc, t), keep), old))
        else:
            b.store_vec(p["out"] + x, acc)
        b.set(x, x + isa.bytes)
    b.ret(0)
    return b.build()


def dispatcher(mod: Module, arch: str, op: str) -> None:
    """The public entry: once per process the AVX2 or SSE2 core (x86), NEON (aarch64)."""
    b = Builder(name(op), USIZE, public=True, doc=DOCS[op], noinline=True)
    params = list(_params(b, op).values())
    if arch == "aarch64":
        b.ret(Call(f"{name(op)}_neon", params, USIZE))
        mod.functions.append(b.build())
        return
    f = b.build()
    f.ifunc = [(prim("cpu_avx2"), f"{name(op)}_avx2"), (None, f"{name(op)}_sse2")]
    mod.functions.append(f)


def build(isas: list, mod: Module) -> None:
    arch = getattr(mod, "arch", "x86_64")
    for op in ARRAYS:
        for isa in (("sse2", "avx2") if arch == "x86_64" else ("neon",)):
            mod.functions.append(core(op, ISAS[isa]))
        dispatcher(mod, arch, op)
