"""Executable specification of the float kernels (nvol/kernels/fft.py, conv.py, gs7.py, turns.py,
mollify27.py, transpose.py, biquad8.py, rfft.py, shallow.py, convert.py, fwht16.py):
the plain scalar loops they must equal bit for bit, in f32 with one rounding per operation.

The FFT is mirai's `fft_complex` (std/math/fft.odin) line for line: radix-4 butterflies on
bit-reversed data, a trailing radix-2 stage when log2(m) is odd, twiddles e^(-2*pi*i*k/m) given
by the caller. Values are f32 bit patterns (ints); every +, -, * and / is nvol.floats.f32_op, so
this is what a scalar f32 loop computes on any IEEE machine that neither fuses nor flushes.
Written independently of the IR, as nvol/oracle.py is."""
from __future__ import annotations

from .floats import f32_op

SIGN = 0x8000_0000


def _add(a, b):
    return f32_op("add", a, b)


def _sub(a, b):
    return f32_op("sub", a, b)


def _mul(a, b):
    return f32_op("mul", a, b)


def _neg_if(x, neg):
    """-1 * x (exact: the sign bit flipped) when neg, else 1 * x."""
    return x ^ SIGN if neg else x


def fft_complex(data: list, reverse: list, twiddle: list, inverse: bool) -> list:
    """mirai's fft_complex on one transform: data 2m f32 bits (re, im interleaved), reverse m
    indices, twiddle m/2 complex bits; inverse = sign +1. Returns the new data."""
    d = list(data)
    m = len(d) // 2
    for i in range(m):
        j = reverse[i]
        if j > i:
            d[2 * i], d[2 * j] = d[2 * j], d[2 * i]
            d[2 * i + 1], d[2 * j + 1] = d[2 * j + 1], d[2 * i + 1]
    w = twiddle
    # w1i = -sign*w: w forward (sign -1), -w inverse; vr = -sign*xi, vi = sign*xr
    flip = inverse
    l = 1
    while 4 * l <= m:
        size = 4 * l
        step1, step2 = m // (2 * l), m // size
        for k in range(l):
            w1r, w1i = w[2 * k * step1], _neg_if(w[2 * k * step1 + 1], flip)
            w2r, w2i = w[2 * k * step2], _neg_if(w[2 * k * step2 + 1], flip)
            for base in range(k, m, size):
                i0, i1, i2, i3 = 2 * base, 2 * (base + l), 2 * (base + 2 * l), 2 * (base + 3 * l)
                a0r, a0i = d[i0], d[i0 + 1]
                a1r, a1i = d[i1], d[i1 + 1]
                a2r, a2i = d[i2], d[i2 + 1]
                a3r, a3i = d[i3], d[i3 + 1]
                t1r, t1i = _sub(_mul(a1r, w1r), _mul(a1i, w1i)), _add(_mul(a1r, w1i), _mul(a1i, w1r))
                t3r, t3i = _sub(_mul(a3r, w1r), _mul(a3i, w1i)), _add(_mul(a3r, w1i), _mul(a3i, w1r))
                b0r, b0i = _add(a0r, t1r), _add(a0i, t1i)
                b1r, b1i = _sub(a0r, t1r), _sub(a0i, t1i)
                b2r, b2i = _add(a2r, t3r), _add(a2i, t3i)
                b3r, b3i = _sub(a2r, t3r), _sub(a2i, t3i)
                ur, ui = _sub(_mul(b2r, w2r), _mul(b2i, w2i)), _add(_mul(b2r, w2i), _mul(b2i, w2r))
                xr, xi = _sub(_mul(b3r, w2r), _mul(b3i, w2i)), _add(_mul(b3r, w2i), _mul(b3i, w2r))
                vr, vi = _neg_if(xi, flip), _neg_if(xr, not flip)
                d[i0], d[i0 + 1] = _add(b0r, ur), _add(b0i, ui)
                d[i2], d[i2 + 1] = _sub(b0r, ur), _sub(b0i, ui)
                d[i1], d[i1 + 1] = _add(b1r, vr), _add(b1i, vi)
                d[i3], d[i3 + 1] = _sub(b1r, vr), _sub(b1i, vi)
        l = size
    if 2 * l <= m:
        size = 2 * l
        step = m // size
        for k in range(l):
            wr, wi = w[2 * k * step], _neg_if(w[2 * k * step + 1], flip)
            for start in range(k, m, size):
                a, b = 2 * start, 2 * (start + l)
                br, bi = d[b], d[b + 1]
                tr, ti = _sub(_mul(br, wr), _mul(bi, wi)), _add(_mul(br, wi), _mul(bi, wr))
                ar, ai = d[a], d[a + 1]
                d[a], d[a + 1] = _add(ar, tr), _add(ai, ti)
                d[b], d[b + 1] = _sub(ar, tr), _sub(ai, ti)
    return d


def bit_reverse(m: int) -> list:
    bits = m.bit_length() - 1
    return [int(format(i, f"0{bits}b")[::-1], 2) if bits else 0 for i in range(m)]


def twiddles(m: int) -> list:
    """mirai's table: f32(cos), f32(sin) of -2*pi*k/m computed in f64, k < m/2 (as bits)."""
    import math
    from .floats import from_f32
    out = []
    for k in range(m // 2):
        a = -2 * math.pi * k / m
        out += [from_f32(math.cos(a)), from_f32(math.sin(a))]
    return out


def to_planar(transforms: list) -> list:
    """count transforms (each 2m f32 interleaved) -> the batch layout of
    nvol_fft_complex_batch: for each element e, the count real parts, then the count
    imaginary parts."""
    count, m = len(transforms), len(transforms[0]) // 2
    out = []
    for e in range(m):
        out += [t[2 * e] for t in transforms]
        out += [t[2 * e + 1] for t in transforms]
    return out


def from_planar(data: list, count: int) -> list:
    m = len(data) // (2 * count)
    return [[x for e in range(m) for x in (data[2 * e * count + t], data[(2 * e + 1) * count + t])]
            for t in range(count)]


def conv13(src: list, kernel: list, w: int, h: int) -> list:
    """2D 13x13 correlation as mirai's fluid_ripples Appendix computes it: src padded
    (w+12) x (h+12) f32 bits, kernel 169 f32 bits (row-major, dy outer); out[y][x] = the sum over
    dy then dx of src[y+dy][x+dx] * kernel[dy][dx], accumulated from +0 in that order."""
    pw = w + 12
    out = []
    for y in range(h):
        for x in range(w):
            acc = 0
            for dy in range(13):
                for dx in range(13):
                    acc = _add(acc, _mul(src[(y + dy) * pw + x + dx], kernel[13 * dy + dx]))
            out.append(acc)
    return out


# ---- fixed point (nvol/kernels/fft16.py, conv16.py): exact integers ----

def _s16(x):
    x &= 0xFFFF
    return x - 0x10000 if x & 0x8000 else x


def _sat(x):
    return max(-32768, min(32767, x))


def _mulhrs(a, b):
    return _s16((a * b + 0x4000) >> 15)


def _qmul(ar, ai, wr, wi):
    return (_sat(_mulhrs(ar, wr) - _mulhrs(ai, wi)), _sat(_mulhrs(ar, wi) + _mulhrs(ai, wr)))


def fft_q15(data: list, reverse: list, twiddle: list, inverse: bool) -> list:
    """nvol_fft_complex_batch_q15 on one transform: data 2m i16 (re, im interleaved, signed
    ints), twiddle m/2 complex i16 in [-32767, 32767]. The radix-4 butterfly of fft_complex on
    inputs shifted right by 2 (by 1 before the radix-2 stage), products pmulhrsw, sums saturated:
    the DFT / m."""
    d = list(data)
    m = len(d) // 2
    for i in range(m):
        j = reverse[i]
        if j > i:
            d[2 * i], d[2 * j] = d[2 * j], d[2 * i]
            d[2 * i + 1], d[2 * j + 1] = d[2 * j + 1], d[2 * i + 1]
    w = twiddle
    neg = lambda x: _sat(-x)
    wi_of = lambda x: _s16(-x) if inverse else x          # within +-32767: exact
    l = 1
    while 4 * l <= m:
        size = 4 * l
        step1, step2 = m // (2 * l), m // size
        for k in range(l):
            w1r, w1i = w[2 * k * step1], wi_of(w[2 * k * step1 + 1])
            w2r, w2i = w[2 * k * step2], wi_of(w[2 * k * step2 + 1])
            for base in range(k, m, size):
                ix = [2 * (base + q * l) for q in range(4)]
                a = [(d[i] >> 2, d[i + 1] >> 2) for i in ix]
                t1 = _qmul(*a[1], w1r, w1i)
                t3 = _qmul(*a[3], w1r, w1i)
                b0 = (_sat(a[0][0] + t1[0]), _sat(a[0][1] + t1[1]))
                b1 = (_sat(a[0][0] - t1[0]), _sat(a[0][1] - t1[1]))
                b2 = (_sat(a[2][0] + t3[0]), _sat(a[2][1] + t3[1]))
                b3 = (_sat(a[2][0] - t3[0]), _sat(a[2][1] - t3[1]))
                u = _qmul(*b2, w2r, w2i)
                x = _qmul(*b3, w2r, w2i)
                v = (neg(x[1]), x[0]) if inverse else (x[1], neg(x[0]))   # -sign*xi, sign*xr
                for q, (er, ei) in ((0, (b0[0] + u[0], b0[1] + u[1])), (2, (b0[0] - u[0], b0[1] - u[1])),
                                    (1, (b1[0] + v[0], b1[1] + v[1])), (3, (b1[0] - v[0], b1[1] - v[1]))):
                    d[ix[q]], d[ix[q] + 1] = _sat(er), _sat(ei)
        l = size
    if 2 * l <= m:
        size = 2 * l
        step = m // size
        for k in range(l):
            wr, wi = w[2 * k * step], wi_of(w[2 * k * step + 1])
            for start in range(k, m, size):
                a, b = 2 * start, 2 * (start + l)
                br, bi = d[b] >> 1, d[b + 1] >> 1
                tr, ti = _qmul(br, bi, wr, wi)
                ar, ai = d[a] >> 1, d[a + 1] >> 1
                d[a], d[a + 1] = _sat(ar + tr), _sat(ai + ti)
                d[b], d[b + 1] = _sat(ar - tr), _sat(ai - ti)
    return d


def twiddles_q15(m: int) -> list:
    """round(32767 cos), round(32767 sin) of -2*pi*k/m, k < m/2 (signed ints)."""
    import math
    out = []
    for k in range(m // 2):
        a = -2 * math.pi * k / m
        out += [round(32767 * math.cos(a)), round(32767 * math.sin(a))]
    return out


def conv13_q15(src: list, taps: list, w: int, h: int) -> list:
    """nvol_conv13_q15: out[y][x] = the exact sum of taps[dy][dx] * src[y+dy][x+dx] (i16 inputs,
    an i32 result; integers: no order to keep)."""
    pw = w + 12
    return [sum(taps[13 * dy + dx] * src[(y + dy) * pw + x + dx] for dy in range(13) for dx in range(13))
            for y in range(h) for x in range(w)]


# ---- the 7-point rows of a grid split by colours (nvol/kernels/gs7.py) ----

def _f32(x):
    from .floats import to_f32
    return to_f32(x)


def gs7_row(op: str, q: list, o: list, r: list, d: list, w: list, at: int, o_at: int,
            h: int, hm: int, s: int, n: int) -> list:
    """The n cells of a row of one colour as mirai's scalar loops leave them (f32 bits): q, r and d
    (t of the relaxation, e of the others) of the row's colour from index `at`, o of the other
    colour from o_at, w six arrays of weights (+x, -x, +y, -y, +z, -z) from `at`. op: "relax",
    "residual" or "apply". The loops skip a side whose weight is 0, and the relaxation keeps a cell
    whose t is not above 0."""
    sides = (s, s - 1, h, -h, hm, -hm)
    out = []
    for c in range(n):
        x, e = q[at + c], d[at + c]
        near = [(w[k][at + c], o[o_at + c + off]) for k, off in enumerate(sides)]
        if op == "relax":
            acc = r[at + c]
        elif op == "residual":
            acc = _sub(r[at + c], _mul(e, x))
        else:
            acc = _mul(e, x)
        for weight, v in near:
            if _f32(weight) == 0:
                continue
            if op == "relax":
                acc = _add(acc, _mul(weight, v))
            elif op == "residual":
                acc = _sub(acc, _mul(weight, _sub(x, v)))
            else:
                acc = _add(acc, _mul(weight, _sub(x, v)))
        if op == "relax":
            acc = f32_op("div", acc, e) if _f32(e) > 0 else x
        out.append(acc)
    return out


def cossin_turns(t: list) -> list:
    """nvol_cossin_turns: for each angle in turns (Python floats in [0, 1)), the f32 bits of its
    cosine and sine, as mirai's sincos_turns_det (std/math/deterministic.odin) computes them: Python's
    f64 rounds each operation once, as that loop does."""
    import math
    from .floats import from_f32
    out = []
    for x in t:
        whole = (4 * x + 2.0 ** 52) - 2.0 ** 52
        k = int(whole)
        r = (x - whole * 0.25) * (2 * math.pi)
        z = r * r
        s, c = 1 / 6227020800, 1 / 479001600
        for a, b in ((-1 / 39916800, -1 / 3628800), (1 / 362880, 1 / 40320), (-1 / 5040, -1 / 720),
                     (1 / 120, 1 / 24), (-1 / 6, -1 / 2), (1, 1)):
            s, c = s * z + a, c * z + b
        s *= r
        s, c = ((s, c), (c, -s), (-s, -c), (-c, s))[k % 4]
        out += [from_f32(c), from_f32(s)]
    return out


# ---- the 3 x 3 x 3 mollifier between walls (nvol/kernels/mollify27.py) ----

def mollify27_row(field: list, solid: list, at: int, stride_y: int, stride_z: int, n: int) -> list:
    """The n cells from index `at` as mirai's vof_mollify leaves them (f32 bits): field f32 bits and
    solid (not 0: a wall) of a padded grid. A wall is 0; a wall neighbour takes the first of
    (0, dj, dk), (di, dj, 0) and (0, dj, 0) that is not one, else the cell itself."""
    from .floats import from_f32

    def neighbour(c, di, dj, dk):
        for x, y, z in ((di, dj, dk), (0, dj, dk), (di, dj, 0), (0, dj, 0)):
            p = c + x + y * stride_y + z * stride_z
            if not solid[p]:
                return field[p]
        return field[c]
    out = []
    for c in range(at, at + n):
        total = 0
        if not solid[c]:
            for dk in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    for di in (-1, 0, 1):
                        weight = (2 - abs(di)) * (2 - abs(dj)) * (2 - abs(dk))
                        total = _add(total, _mul(from_f32(float(weight)), neighbour(c, di, dj, dk)))
            total = f32_op("div", total, from_f32(64.0))
        out.append(total)
    return out


# ---- the transposition (nvol/kernels/transpose.py) ----

def transpose(src: list, w: int, h: int) -> list:
    """h rows of w words -> w rows of h: column x of src, from top to bottom, is row x."""
    assert len(src) == w * h
    return [src[y * w + x] for x in range(w) for y in range(h)]


def transpose_strided(out: list, stride_out: int, src: list, stride_src: int, w: int, h: int) -> list:
    """out after the transposition of rows that start a stride apart: what no value falls on stays."""
    out = list(out)
    for x in range(w):
        for y in range(h):
            out[x * stride_out + y] = src[y * stride_src + x]
    return out


# ---- the bank of eight cascades of biquads (nvol/kernels/biquad8.py) ----

def biquad(samples: list, stages: list, state: list) -> tuple:
    """One cascade over its samples, mirai's eq_stages (audio/direct.odin) line for line: stages are
    (b0, b1, b2, a1, a2), state a (z1, z2) for each. Returns the new samples and the new state."""
    out, s = [], [list(z) for z in state]
    for x in samples:
        for (b0, b1, b2, a1, a2), z in zip(stages, s, strict=True):
            y = _add(_mul(b0, x), z[0])
            z[0] = _add(_sub(_mul(b1, x), _mul(a1, y)), z[1])
            z[1] = _sub(_mul(b2, x), _mul(a2, y))
            x = y
        out.append(x)
    return out, [tuple(z) for z in s]


def biquad8(x: list, coeffs: list, state: list, stages: int, frames: int) -> tuple:
    """The kernel's layout, rows of 8 words: a cascade for each column. Returns the new x and state."""
    x, state = list(x), list(state)
    for f in range(8):
        got, new = biquad(x[f:8 * frames:8], [tuple(coeffs[40 * k + f:40 * k + 40:8]) for k in range(stages)],
                          [tuple(state[16 * k + f:16 * k + 16:8]) for k in range(stages)])
        x[f:8 * frames:8] = got
        for k, z in enumerate(new):
            state[16 * k + f], state[16 * k + 8 + f] = z
    return x, state


# ---- the real FFT through a complex one of half its size (nvol/kernels/rfft.py) ----

HALF = 0x3F00_0000


def _neg(x):
    return x ^ SIGN


def post_twiddles(m: int) -> list:
    """mirai's table f.post: f32(cos), f32(sin) of -2 pi k / n computed in f64, n = 2 m, k < m (as bits)."""
    import math
    from .floats import from_f32
    out = []
    for k in range(m):
        a = -2 * math.pi * k / (2 * m)
        out += [from_f32(math.cos(a)), from_f32(math.sin(a))]
    return out


def rfft_split(z: list, post: list) -> list:
    """What mirai's fft_forward does after its complex transform, line for line: z of m interleaved complex
    values (f32 bits), post of as many. Returns the m + 1 bins, interleaved."""
    m = len(z) // 2
    s, p = [None] * (2 * m + 2), post
    zr, zi = z[0], z[1]
    s[0], s[1] = _add(zr, zi), 0
    s[2 * m], s[2 * m + 1] = _sub(zr, zi), 0
    for k in range(1, m):
        ar, ai = z[2 * k], z[2 * k + 1]
        br, bi = z[2 * (m - k)], _neg(z[2 * (m - k) + 1])
        er, ei = _mul(_add(ar, br), HALF), _mul(_add(ai, bi), HALF)
        or_, oi = _mul(_sub(ai, bi), HALF), _mul(_neg(_sub(ar, br)), HALF)
        pr, pi = p[2 * k], p[2 * k + 1]
        s[2 * k] = _sub(_add(er, _mul(pr, or_)), _mul(pi, oi))
        s[2 * k + 1] = _add(_add(ei, _mul(pr, oi)), _mul(pi, or_))
    return s


def rfft_merge(s: list, post: list) -> list:
    """What mirai's fft_inverse does before its complex transform, line for line: s of m + 1 interleaved
    bins. Returns the m complex values."""
    m = len(s) // 2 - 1
    z, p = [None] * (2 * m), post
    for k in range(m):
        ar, ai = s[2 * k], s[2 * k + 1]
        br, bi = s[2 * (m - k)], _neg(s[2 * (m - k) + 1])
        er, ei = _mul(_add(ar, br), HALF), _mul(_add(ai, bi), HALF)
        dr, di = _mul(_sub(ar, br), HALF), _mul(_sub(ai, bi), HALF)
        pr, pi = p[2 * k], _neg(p[2 * k + 1])
        or_, oi = _sub(_mul(dr, pr), _mul(di, pi)), _add(_mul(dr, pi), _mul(di, pr))
        z[2 * k] = _sub(er, oi)
        z[2 * k + 1] = _add(ei, or_)
    return z


def rfft_forward(signal: list) -> list:
    """mirai's fft_forward: n = 2 m samples (f32 bits), m a power of two -> the bins 0 to m, interleaved."""
    m = len(signal) // 2
    return rfft_split(fft_complex(signal, bit_reverse(m), twiddles(m), False), post_twiddles(m))


def rfft_inverse(spectrum: list) -> list:
    """mirai's fft_inverse: m + 1 interleaved bins -> n = 2 m samples, scaled by 1 / m."""
    from .floats import from_f32
    m = len(spectrum) // 2 - 1
    z = fft_complex(rfft_merge(spectrum, post_twiddles(m)), bit_reverse(m), twiddles(m), True)
    return [_mul(x, from_f32(1 / m)) for x in z]


# ---- the rows of a sheet of shallow water (nvol/kernels/shallow.py) ----

def minmod(a: int, b: int, c: int) -> int:
    """The end of mirai's shallow_minmod (fluid_shallow.odin), its theta already in a and c: Odin's min and max of
    three take two at a time, x if x < y else y and x if x > y else y."""
    x, y, z = _f32(a), _f32(b), _f32(c)
    if x > 0 and y > 0 and z > 0:
        least, at = (x, a) if x < y else (y, b)
        return at if least < z else c
    if x < 0 and y < 0 and z < 0:
        most, at = (x, a) if x > y else (y, b)
        return at if most > z else c
    return 0


def minmod_slopes(west: list, mine: list, east: list, dx: int, theta: int) -> list:
    """The slopes mirai's shallow_step takes of a row, sx[q] or sz[q] of each cell, line for line (f32 bits)."""
    out = []
    for w, m, e in zip(west, mine, east):
        back = f32_op("div", _sub(m, w), dx)
        middle = f32_op("div", _sub(e, w), _mul(0x4000_0000, dx))
        ahead = f32_op("div", _sub(e, m), dx)
        out.append(minmod(_mul(theta, back), middle, _mul(theta, ahead)))
    return out


def shallow_velocity(h: list, q: list, eps: int) -> list:
    """mirai's shallow_velocity of each depth and discharge, line for line (f32 bits)."""
    from .floats import f32_sqrt
    out = []
    for d, flow in zip(h, q):
        h4 = _mul(_mul(_mul(d, d), d), d)
        if _f32(h4) >= _f32(eps):
            out.append(f32_op("div", flow, d))
        else:
            out.append(f32_op("div", _mul(_mul(0x3FB5_04F3, d), flow), f32_sqrt(_add(h4, eps))))
    return out


# ---- between f32 and 16-bit fixed point (nvol/kernels/convert.py) ----

def round_f32(x: int) -> int:
    """Odin's math.round_f32, line for line: to the nearest whole number, halves away from zero (f32 bits)."""
    e = x >> 23 & 0xFF
    if e < 127:
        return x & 0x8000_0000 | (0x3F80_0000 if e == 126 else 0)
    if e < 127 + 23:
        e -= 127
        x = x + ((1 << 22) >> e) & 0xFFFF_FFFF
        x &= ~(0x007F_FFFF >> e)
    return x


def f32_to_q15(src: list, scale: int) -> list:
    """i16(math.round(x * scale)) of each f32, as mirai's fft_batch and conv13 convert (std/simd/simd.odin). Where the
    cast is undefined, what the kernel promises: the nearer end of i16, and 0 for a NaN."""
    out = []
    for x in src:
        v = _mul(x, scale)
        if v & 0x7FFF_FFFF > 0x7F80_0000:
            out.append(0)
        else:
            out.append(int(max(-32768.0, min(32767.0, _f32(round_f32(v))))))
    return out


def int_to_f32(src: list, scale: int) -> list:
    """f32(x) * scale of each i16 or i32: mirai's way back."""
    from .floats import from_f32
    return [_mul(from_f32(float(x)), scale) for x in src]


def max_abs(src: list) -> int:
    """top = max(top, abs(x)) from +0, a NaN passed over, as Odin's max does."""
    top = 0
    for x in src:
        if _f32(x & 0x7FFF_FFFF) > _f32(top):
            top = x & 0x7FFF_FFFF
    return top


# ---- the Walsh-Hadamard transform of 16 (nvol/kernels/fwht16.py) ----

def fwht16(values: list) -> list:
    """mirai's hadamard as it was first written (audio/reverb_network.odin): each stage a pass over the 16 values that
    tests which are the first of a pair, then a quarter of each (f32 bits)."""
    s = list(values)
    half = 1
    while half < 16:
        for i in range(16):
            if i & half:
                continue
            a, b = s[i], s[i + half]
            s[i], s[i + half] = _add(a, b), _sub(a, b)
        half *= 2
    return [_mul(x, 0x3E80_0000) for x in s]
