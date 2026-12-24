"""The assembly backend function by function: the whole module is assembled with NASM (every
function exported), linked into a shared library and each function called through ctypes on
random inputs, against the reference interpreter running the same IR (results, every byte the
function writes and every call of a visitor).

Both sides run the same IR, so a kernel's own preconditions (a class of the right kind, at least
one vector of input) do not matter here; cases the interpreter rejects (a read outside every
buffer) are skipped, and every function must still run a minimum number of valid cases. The
real buffers are 64-byte aligned like the interpreter's addresses, so both take the same
alignment paths (and write the same scratch bytes).

Every syntax (NASM, GNU as; MASM on Windows) is built from the same machine IR and checked on the same
cases: the interpreter runs once per case and each library is compared against it.

With NVOL_ARCH=aarch64 the same tests run the aarch64 module (A64, AAPCS64, GNU as syntax) under
QEMU (harness/asm/run-a64.sh): NVOL_A64_CC is the cross compiler that assembles and links, and
the primitives are the NEON ones. On another machine only the calls are emulated
(tests/a64_remote.py); the interpreter and the code generation run natively.

Three groups: the scalar functions (with the dispatchers, which resolve through the CPU checks
of a small C stub), the vector kernels (every ISA this CPU runs), and every vector primitive
alone (the functions tests/test_prims.py builds). Teddy runs on a patterns blob built here and
a state built by the interpreter's `nvol_teddy_init`, for each variant (slim/fat, mask 1-4)."""
import ctypes
import os
import platform
import random
import shlex
import shutil
import struct
import subprocess
import sys
import zlib

import pytest

import a64_remote
import asm_abi_stub
import gencache
import test_prims
from conftest import _cc
from nvol import ir
from nvol import oracle_crypto as oc
from nvol.asm import SYNTAX_EXT, asm_module
from nvol.asm.masm import find_ml64
from nvol.interp import UB, Interpreter, Memory
from nvol.isa import ISAS
from nvol.kernels import build_modules
from nvol.__main__ import digit_cases, json_cases, string_cases, utf8_cases
from nvol.kernels.byteset import CLASS_BYTES, PAIR_BYTES
from nvol.kernels.memmem import STATE_WORDS
from nvol.kernels.teddy import STATE_BYTES as TEDDY_STATE
from nvol.kernels.json import STATE_BYTES as JSON_STATE

ARCH = os.environ.get("NVOL_ARCH", "x86_64")
A64 = ARCH == "aarch64"
REMOTE = A64 and platform.machine().lower() not in ("aarch64", "arm64")
ABI = "aapcs64" if A64 else "win64" if sys.platform == "win32" else "sysv"
FMT = "win64" if ABI == "win64" else "elf64"
CASES = 300
A64_CC = shlex.split(os.environ.get("NVOL_A64_CC", "clang --target=aarch64-alpine-linux-musl"))

MOD = build_modules()[ARCH]
CPU_C = """#include <sys/auxv.h>
int prims_cpu_has(const char *isa) { (void)isa; return 1; }
int nvol_cpu_aes(void) {     /* the C glue's check (nvol/backends/c.py): HWCAP_AES, HWCAP_PMULL */
    unsigned long h = getauxval(AT_HWCAP);
    return (h & (1ul << 3)) && (h & (1ul << 4));
}
""" if A64 else test_prims.CPU_C + """
int nvol_cpu_avx2(void) { __builtin_cpu_init(); return __builtin_cpu_supports("avx2"); }
int nvol_cpu_ssse3(void) { __builtin_cpu_init(); return __builtin_cpu_supports("ssse3"); }
int nvol_cpu_sse42(void) { __builtin_cpu_init(); return __builtin_cpu_supports("sse4.2"); }
int nvol_cpu_aes(void) {
    __builtin_cpu_init();
    return __builtin_cpu_supports("aes") && __builtin_cpu_supports("pclmul") && __builtin_cpu_supports("ssse3");
}
int nvol_cpu_sse42_pclmul(void) {
    __builtin_cpu_init();
    return __builtin_cpu_supports("sse4.2") && __builtin_cpu_supports("pclmul");
}
int nvol_cpu_avx2_pclmul_bmi1(void) {
    __builtin_cpu_init();
    return __builtin_cpu_supports("avx2") && __builtin_cpu_supports("pclmul") && __builtin_cpu_supports("bmi");
}
"""
CTX = 0x7E57C0DE0000
VISITOR = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64)
CT = {ir.U8: ctypes.c_uint8, ir.U32: ctypes.c_uint32, ir.U64: ctypes.c_uint64,
      ir.USIZE: ctypes.c_size_t, ir.BOOL: ctypes.c_bool, ir.PTR: ctypes.c_void_p,
      ir.MPTR: ctypes.c_void_p}


# Functions test_asm does not generate cases for, on purpose; any other one it cannot
# generate is a failure (test_every_function_tested), not a silent drop (audit A9).
UNTESTED = set()


def _tested(f) -> bool:
    try:
        _gen(random.Random(0), f.name, 8)
        return True
    except KeyError:
        return False


def test_every_function_tested():
    missing = sorted(f.name for f in MOD.functions if not _tested(f) and f.name not in UNTESTED)
    assert not missing, missing


PRIMS = test_prims.neon_module() if A64 else test_prims._module()


# every syntax of this ABI: an assembler missing is a skip in `tools` (a failure under
# verify's NVOL_STRICT_SKIPS), not a syntax quietly left out (audit A26)
SYNTAXES = ["gas"] if A64 else ["nasm"] + (["masm"] if ABI == "win64" else []) + ["gas"]


class Libs(list):
    """[(syntax, library)]: the same functions assembled in every syntax this machine has."""

    def prims_cpu_has(self, isa):
        return self[0][1].prims_cpu_has(isa)


def _assemble(syntax, src, obj):
    if A64:
        subprocess.run(A64_CC + ["-c", "-o", str(obj), str(src)], check=True)
    elif syntax == "nasm":
        subprocess.run(["nasm", "-f", FMT, str(src), "-o", str(obj)], check=True)
    elif syntax == "gas":
        subprocess.run(["as", "--64", "-o", str(obj), str(src)], check=True)
    else:
        subprocess.run([find_ml64(), "-nologo", "-c", f"-Fo{obj}", str(src)], check=True,
                       stdout=subprocess.DEVNULL)


def _build(d, name, functions, cc, mod=None):
    sobj = d / "abi_stub.o"
    if A64:
        stub = d / "abi_stub.s"
        stub.write_text(asm_abi_stub.aapcs64(), encoding="utf-8")
        _assemble("gas", stub, sobj)
    else:
        stub = d / "abi_stub.asm"
        stub.write_text(asm_abi_stub.win64() if ABI == "win64" else asm_abi_stub.sysv(), encoding="utf-8")
        subprocess.run(["nasm", "-f", FMT, str(stub), "-o", str(sobj)], check=True)
    (d / "cpu.c").write_text(CPU_C, encoding="utf-8")
    libs = Libs()
    for syntax in SYNTAXES:
        src = d / f"{name}_{syntax}{SYNTAX_EXT[syntax]}"
        text = gencache.assembly(ABI, syntax, export_all=True) if functions is None else \
            asm_module(functions, ABI, mod, syntax)
        src.write_text(text, encoding="utf-8")
        obj = d / f"{name}_{syntax}.o"
        _assemble(syntax, src, obj)
        so = d / (f"{name}_{syntax}.dll" if sys.platform == "win32" else f"lib{name}_{syntax}.so")
        # (on Windows the dllexport in cpu.c turns off mingw's automatic export of the rest)
        exp = ["-Wl,--export-all-symbols"] if sys.platform == "win32" else []
        link = A64_CC + ["-fuse-ld=lld", "-fPIC"] if A64 else [cc]
        subprocess.run(link + ["-shared", *exp, "-o", str(so), str(obj), str(sobj), str(d / "cpu.c")], check=True)
        if REMOTE:
            libs.append((syntax, a64_remote.RemoteLib(A64_CC, so)))
            continue
        lib = ctypes.CDLL(str(so))
        lib.abi_call.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.abi_call.restype = None
        lib.prims_cpu_has.argtypes = [ctypes.c_char_p]
        libs.append((syntax, lib))
    return libs


@pytest.fixture(scope="module")
def tools():
    if A64:
        if not shutil.which(A64_CC[0]):
            pytest.skip("no aarch64 cross compiler")
        return A64_CC[0]
    if not shutil.which("nasm"):
        pytest.skip("no nasm")
    if "masm" in SYNTAXES and not find_ml64():
        pytest.skip("no masm (ml64)")
    if "gas" in SYNTAXES and not shutil.which("as"):
        pytest.skip("no GNU as")
    cc = _cc()
    if not cc:
        pytest.skip("no C compiler")
    return cc


@pytest.fixture(scope="module")
def lib(tools, tmp_path_factory):
    return _build(tmp_path_factory.mktemp("asm"), "k", None, tools)


@pytest.fixture(scope="module")
def primlib(tools, tmp_path_factory):
    return _build(tmp_path_factory.mktemp("asmprims"), "p", PRIMS.functions, tools)


def _skip_unless(lib, isa):
    if isa and isa != "sse2" and not lib.prims_cpu_has(isa.encode()):
        pytest.skip(f"this CPU has no {isa}")


class Case:
    """Regions of memory, the same on both sides: aligned real buffers for the assembly, the
    interpreter's Memory at fixed fake addresses."""

    def __init__(self):
        self.regions = []

    def region(self, data: bytes) -> int:
        self.regions.append(bytes(data))
        return len(self.regions) - 1


def _ptr(region, off):
    return ("ptr", region, off)


def _visit(stop):
    """A visitor argument: it records every call and stops on call number `stop` (or never)."""
    return ("visit", stop)


def _where(p, bases, lens):
    if not p:
        return None
    for k, b in enumerate(bases):
        if b - 64 <= p <= b + lens[k] + 64:
            return (k, p - b)
    return ("outside", p)


def _aligned(data: bytes):
    raw = ctypes.create_string_buffer(len(data) + 128)
    off = (-ctypes.addressof(raw)) % 64
    ctypes.memmove(ctypes.addressof(raw) + off, data, len(data))
    return raw, ctypes.addressof(raw) + off


def _run(libs, mod, name, case: Case, args):
    f = mod.fn(name)
    bases = [0x100000 * (k + 1) for k in range(len(case.regions))]
    mem = Memory(case.regions[0], bases[0])
    for k in range(1, len(case.regions)):
        mem.add(case.regions[k], bases[k])
    lens = [len(r) for r in case.regions]
    seen_i = []

    def ivisit(stop):
        def cb(at, mask):
            seen_i.append((_where(at, bases, lens), mask))
            return len(seen_i) - 1 == stop
        return cb

    iargs = [ivisit(a[1]) if isinstance(a, tuple) and a[0] == "visit" else
             bases[a[1]] + a[2] if isinstance(a, tuple) else a for a in args]
    want = Interpreter(mod, mem).call(name, iargs)
    for syntax, lib in libs:
        _check(syntax, lib, f, name, case, args, want, seen_i, mem, bases, lens)


def _widen(ty, v):
    """A narrow argument with garbage in its upper bits: the callee must ignore them."""
    if ty in (ir.U8, ir.BOOL):
        return v | 0xA5C3E1F0DEADBE00
    return v | 0xA5C3E1F000000000 if ty is ir.U32 else v


def _call_here(lib, f, case, args, lens):
    """The call in this process: abi_call's two words, the regions' addresses, the visitor's
    calls and the regions' bytes after it."""
    bufs = [_aligned(r) for r in case.regions]
    bases = [b[1] for b in bufs]
    seen_a, keep = [], []

    def avisit(stop):
        def cb(ctx, at, mask):
            # (the kernel must pass the visitor's own ctx)
            seen_a.append((_where(at, bases, lens), mask) if ctx == CTX else "bad ctx")
            # "stop" is any non-zero int: 0x100 has a zero low byte, a kernel that tested al
            # would keep going
            return 0x100 if len(seen_a) - 1 == stop else 0
        fn = VISITOR(cb)
        st = (ctypes.c_void_p * 2)(ctypes.cast(fn, ctypes.c_void_p), CTX)
        keep.extend([fn, st])
        return ctypes.addressof(st)

    vals = [avisit(a[1]) if isinstance(a, tuple) and a[0] == "visit" else
            bases[a[1]] + a[2] if isinstance(a, tuple) else _widen(p.ty, a)
            for p, a in zip(f.params, args)]
    argv = (ctypes.c_uint64 * 12)(*vals)          # up to 12 arguments (asm_abi_stub)
    out = (ctypes.c_uint64 * 2)()
    lib.abi_call(ctypes.cast(getattr(lib, f.name), ctypes.c_void_p), argv, out)
    return tuple(out), bases, seen_a, [ctypes.string_at(b, n) for b, n in zip(bases, lens)]


def _call_remote(lib, f, case, args, lens):
    """The same call in the aarch64 runner under QEMU."""
    out, bases, seen, after = lib.call(f.name, case.regions, [
        a if isinstance(a, tuple) else ("value", _widen(p.ty, a)) for p, a in zip(f.params, args)])
    return out, bases, [(_where(at, bases, lens), mask) for at, mask in seen], after


def _check(syntax, lib, f, name, case, args, want, seen_i, mem, bases, lens):
    # through the ABI trampoline: narrow arguments with garbage in their upper bits, every
    # callee-saved register checked after the call
    out, real, seen_a, after = (_call_remote if REMOTE else _call_here)(lib, f, case, args, lens)
    assert out[1] == 0, (syntax, name, "a callee-saved register came back changed")
    mask = {ir.U8: 0xFF, ir.BOOL: 0xFF, ir.U32: 0xFFFFFFFF}.get(f.ret, (1 << 64) - 1)
    got = None if f.ret is ir.VOID else out[0] & mask
    if f.ret in (ir.PTR, ir.MPTR):
        def where(p, bs):
            if not p:
                return None
            for k, b in enumerate(bs):
                if b <= p <= b + len(case.regions[k]):
                    return (k, p - b)
            return ("outside", p)
        want = where(want, bases)
        got = where(got, real)
    elif f.ret is ir.BOOL:
        want, got = bool(want), bool(got)
    assert got == want, (syntax, name, args, case.regions)
    assert seen_a == seen_i, (syntax, name, "visitor calls", args)
    for k, r in enumerate(case.regions):
        assert after[k] == mem.region(bases[k]), (syntax, name, "region", k, args)


def _bytes(rng, n, alphabet=None):
    if alphabet is None:
        return bytes(rng.randrange(256) for _ in range(n))
    return bytes(rng.choice(alphabet) for _ in range(n))


def _class(set_bytes: bytes) -> bytes:
    mem = Memory(set_bytes or b"\0", 0x1000)
    mem.add(bytes(CLASS_BYTES), 0x9000)
    Interpreter(MOD, mem).call("nvol_byteset_init", [0x1000, len(set_bytes), 0x9000])
    return mem.region(0x9000)


def _pair(s1, s2, i1, i2) -> bytes:
    mem = Memory(s1 or b"\0", 0x1000)
    mem.add(s2 or b"\0", 0x3000)
    mem.add(bytes(PAIR_BYTES), 0x9000)
    Interpreter(MOD, mem).call("nvol_byteset_pair_init", [0x1000, len(s1), 0x3000, len(s2), i1, i2, 0x9000])
    return mem.region(0x9000)


def _teddy_blob(pats) -> bytes:
    """u64 n | n x (u64 offset, u64 len) | pattern bytes (offsets from the blob start)."""
    head = 8 + 16 * len(pats)
    out, data = bytearray(len(pats).to_bytes(8, "little")), bytearray()
    for p in pats:
        out += (head + len(data)).to_bytes(8, "little") + len(p).to_bytes(8, "little")
        data += p
    return bytes(out + data)


def _teddy_state(blob: bytes, avx2: bool) -> bytes:
    mem = Memory(blob, 0x1000)
    mem.add(bytes(TEDDY_STATE), 0x9000)
    Interpreter(MOD, mem, cpu={"avx2": avx2, "ssse3": True}).call("nvol_teddy_init", [0x1000, 0x9000])
    return mem.region(0x9000)


def _finder(needle: bytes) -> bytes:
    mem = Memory(needle, 0x1000)
    mem.add(bytes(8 * STATE_WORDS), 0x9000)
    Interpreter(MOD, mem).call("nvol_memmem_init", [0x1000, 0x1000 + len(needle), 0x9000])
    return mem.region(0x9000)


def _hay(rng, c, alpha, maxlen):
    hay = _bytes(rng, rng.randrange(0, maxlen), alpha)
    h = c.region(hay)
    a = rng.randrange(len(hay) + 1)
    return hay, h, a, rng.randrange(a, len(hay) + 1)


def _gen(rng, name, maxlen):
    """(Case, args) for one random call of `name`."""
    c = Case()
    alpha = list(b"abcxyz\x00\x80\xff")
    if name.startswith(("nvol_memchr", "nvol_memrchr", "nvol_count")):
        k = 3 if name.startswith(("nvol_memchr3", "nvol_memrchr3")) else \
            2 if name.startswith(("nvol_memchr2", "nvol_memrchr2")) else 1
        _, h, a, b = _hay(rng, c, alpha, maxlen)
        return c, [rng.choice(alpha) for _ in range(k)] + [_ptr(h, a), _end(name, h, a, b)]
    if name.startswith("nvol_first_non_ascii"):
        hay = bytes(rng.randrange(128) if rng.random() < 0.97 else rng.randrange(128, 256)
                    for _ in range(rng.randrange(0, maxlen)))
        h = c.region(hay)
        a = rng.randrange(len(hay) + 1)
        return c, [_ptr(h, a), _end(name, h, a, rng.randrange(a, len(hay) + 1))]
    if name.startswith("nvol_is_equal"):
        x = _bytes(rng, rng.randrange(1, 40), alpha)
        y = bytearray(x)
        if rng.random() < 0.5:
            y[rng.randrange(len(y))] ^= 1 << rng.randrange(8)
        hx, hy = c.region(x), c.region(bytes(y))
        return c, [_ptr(hx, 0), _ptr(hy, 0), rng.randrange(len(x) + 1)]
    if name.startswith("nvol_memmem_suffix"):
        nd = _bytes(rng, rng.randrange(1, 24), list(b"abc"))
        h = c.region(nd)
        return c, [_ptr(h, 0), _ptr(h, len(nd))]
    if name == "nvol_memmem_init":
        nd = _bytes(rng, rng.randrange(0, 40), list(b"abc") + list(range(256)))
        n, o = c.region(nd), c.region(bytes(8 * STATE_WORDS))
        return c, [_ptr(n, 0), _ptr(n, len(nd)), _ptr(o, 0)]
    if name.startswith("nvol_memmem_"):
        names = [p.name for p in MOD.fn(name).params]
        if names[-4:] != ["nstart", "nend", "hstart", "hend"]:
            raise KeyError(name)
        small = name.startswith("nvol_memmem_pppre")
        nd = _bytes(rng, rng.randrange(2, 12) if small else rng.randrange(1, 90), list(b"abc"))   # (> 32: Two-Way)
        hay = bytearray(_bytes(rng, rng.randrange(0, maxlen), list(b"abcd")))
        if hay and rng.random() < 0.5:
            p = rng.randrange(len(hay) + 1)
            hay[p:p] = nd
        n, h = c.region(nd), c.region(bytes(hay))
        a = rng.randrange(len(hay) + 1)
        args = [_ptr(n, 0), _ptr(n, len(nd)), _ptr(h, a), _ptr(h, rng.randrange(a, len(hay) + 1))]
        if names[0] == "state":
            args.insert(0, _ptr(c.region(_finder(nd)), 0))
        return c, args
    if name == "nvol_byteset_init":
        s = _bytes(rng, rng.randrange(0, 24), alpha + list(range(1, 40)))
        h, o = c.region(s), c.region(bytes(CLASS_BYTES))
        return c, [_ptr(h, 0), len(s), _ptr(o, 0)]
    if name == "nvol_byteset_pair_init":
        s1 = _bytes(rng, rng.randrange(0, 12), alpha)
        s2 = _bytes(rng, rng.randrange(0, 12), alpha)
        h1, h2, o = c.region(s1), c.region(s2), c.region(bytes(PAIR_BYTES))
        return c, [_ptr(h1, 0), len(s1), _ptr(h2, 0), len(s2), rng.randrange(6), rng.randrange(6), _ptr(o, 0)]
    if name.startswith("nvol_find_byteset_pair"):
        s1 = _bytes(rng, rng.randrange(1, 8), alpha)
        s2 = _bytes(rng, rng.randrange(1, 8), alpha)
        st = c.region(_pair(s1, s2, rng.randrange(5), rng.randrange(5)))
        _, h, a, b = _hay(rng, c, alpha, maxlen)
        args = [_ptr(st, 0), _ptr(h, a), _ptr(h, b)]
        if "mask" in name:
            args.append(_ptr(c.region(bytes(16)), 0))
        if "visit" in name:
            args.append(_visit(rng.choice([-1, 0, 1, 2])))
        return c, args
    if name.startswith("nvol_teddy"):
        kernel = name[-1].isdigit()
        fat = "_fat" in name
        m = int(name[-1]) if kernel else rng.randint(1, 4)
        avx2 = "ssse3" not in name
        npat = rng.randint(33, 64) if fat else rng.randint(1, 16 if m == 1 else 32)
        abc = b"abcdefgh"
        pats = [bytes(rng.choice(abc) for _ in range(m))] + \
            [bytes(rng.choice(abc) for _ in range(rng.randint(m, m + 3))) for _ in range(npat - 1)]
        rng.shuffle(pats)
        blob = _teddy_blob(pats)
        bl = c.region(blob)
        if name == "nvol_teddy_init":
            return c, [_ptr(bl, 0), _ptr(c.region(bytes(TEDDY_STATE)), 0)]
        st = c.region(_teddy_state(blob, avx2))
        hay = bytearray(_bytes(rng, rng.randrange(0, maxlen), list(abc + b"z")))
        for _ in range(rng.randrange(3)):
            if hay:
                q = rng.choice(pats)
                at = rng.randrange(len(hay) + 1)
                hay[at:at] = q
        h = c.region(bytes(hay))
        a = rng.randrange(len(hay) + 1)
        b = rng.randrange(a, len(hay) + 1)
        if "verify64" in name:
            return c, [_ptr(st, 0), _ptr(bl, 0), _ptr(h, a), _ptr(h, 0), _ptr(h, len(hay)),
                       rng.randrange(1 << 64) & rng.choice([0xFF, 0xFFFF, (1 << 64) - 1])]
        return c, [_ptr(st, 0), _ptr(bl, 0), _ptr(h, a), _ptr(h, b)]
    if name.startswith("nvol_json_index"):
        data, _, state = next(json_cases(rng, 1))
        st = c.region(b"".join(w.to_bytes(8, "little") for w in state).ljust(JSON_STATE, b"\0"))
        h, o = c.region(data), c.region(bytes(4 * len(data)))
        return c, [_ptr(st, 0), _ptr(h, 0), len(data) // 64, rng.randrange(1 << 20), _ptr(o, 0)]
    if name.startswith("nvol_json_copy_and_find"):
        data = next(string_cases(rng, 1))
        at, to = rng.randrange(64), rng.randrange(64)
        return c, [_ptr(c.region(bytes(at) + data), at), _ptr(c.region(b"\xab" * (to + 48)), to)]
    if name.startswith(("nvol_parse_eight_digits", "nvol_is_eight_digits")):
        data = next(digit_cases(rng, 1))
        if name.startswith("nvol_parse"):       # its contract: eight digits
            data = bytes(0x30 + rng.randrange(10) for _ in range(8))
        at = rng.randrange(16)
        return c, [_ptr(c.region(bytes(at) + data), at)]
    if name.startswith("nvol_utf8_valid"):
        data = next(utf8_cases(rng, 1))
        return c, [_ptr(c.region(data), 0), len(data)]
    if name.startswith(("nvol_find_byteset", "nvol_find_not_byteset", "nvol_copy_until_byteset")):
        s = _bytes(rng, rng.randrange(0, 20), alpha + list(range(1, 32)))
        cls = c.region(_class(s))
        hay, h, a, b = _hay(rng, c, alpha + list(range(1, 32)), maxlen)
        args = [_ptr(cls, 0), _ptr(h, a), _ptr(h, b)]
        if "copy" in name:
            args.append(_ptr(c.region(bytes(len(hay))), 0))
        return c, args
    if name.startswith("nvol_blake3"):
        return _blake3(rng, c, name)
    if name.startswith("nvol_blake2"):
        return _blake2(rng, c, name)
    if name.startswith(("nvol_fft", "nvol_conv13")):
        return _ocean(rng, c, name)
    if name.startswith("nvol_cossin_turns"):
        from test_turns import _angles
        t = _angles(rng, 4 * rng.randrange(8))
        return c, [_ptr(c.region(bytes(8 * len(t))), 0), _ptr(c.region(struct.pack(f"<{len(t)}d", *t)), 0), len(t)]
    if name.startswith("nvol_mollify27"):
        from test_mollify27 import KINDS, WALLS, Row
        row = Row(rng, rng.randrange(20), rng.choice(WALLS), rng.choice(KINDS))
        return c, [_ptr(c.region(a), o) for a, o in zip(row.arrays(), row.offsets())] + row.lengths()
    if name.startswith("nvol_transpose"):
        from test_transpose import _bytes as packed, _words
        w, h = rng.choice([(rng.randrange(20), rng.randrange(20)), (rng.randrange(40), 8), (8, rng.randrange(40))])
        if "strided" in name:
            from test_transpose import Strided
            m = Strided(rng, w, h, rng.randrange(12), rng.randrange(12))
            return c, [_ptr(c.region(packed(m.out)), 0), m.stride_out, _ptr(c.region(packed(m.src)), 0), m.stride_src, w, h]
        return c, [_ptr(c.region(bytes(4 * w * h)), 0), _ptr(c.region(packed(_words(rng, w * h))), 0), w, h]
    if name.startswith("nvol_biquad8"):
        from test_biquad8 import KINDS, Bank
        from test_transpose import _bytes as packed
        bank = Bank(rng, rng.randrange(9), rng.randrange(12), rng.choice(KINDS[:3]))    # no NaN: its bits differ
        return c, [_ptr(c.region(packed(a)), 0) for a in bank.arrays()] + [bank.stages, bank.frames]
    if name.startswith("nvol_rfft"):
        from test_rfft import KINDS, NAMES, Batch
        from test_transpose import _bytes as packed
        base = next(n for n in NAMES if name.startswith(n))
        batch = Batch(rng, base, 1 << rng.randrange(6), 8 * rng.randrange(4), rng.choice(KINDS[:3]), rng.random() < 0.5)   # no NaN: its bits differ
        source, size = packed(batch.source()), 8 * batch.count * batch.out_rows
        both = c.region(source.ljust(size, b"\0")) if rng.random() < 0.5 else None
        out, src = (both, both) if both is not None else (c.region(bytes(size)), c.region(source))
        return c, [_ptr(out, 0), _ptr(src, 0), _ptr(c.region(packed(batch.post)), 0), batch.m, batch.count]
    if name.startswith(("nvol_minmod_slopes", "nvol_shallow_velocity")):
        from test_shallow import KINDS, NAMES, Row
        from test_transpose import _bytes as packed
        base = next(n for n in NAMES if name.startswith(n))
        row = Row(rng, base, rng.randrange(20), rng.choice(KINDS[base][:-1]))       # no NaN: its bits differ
        arrays = [bytes(4 * row.n)] + [packed(a) for a in row.arrays]
        return c, [_ptr(c.region(a), 0) for a in arrays] + row.scalars + [row.n]
    if name.startswith(("nvol_f32_to_q15", "nvol_q15_to_f32", "nvol_i32_to_f32", "nvol_max_abs")):
        from test_convert import BATCH, KINDS, NAMES, Case as Conversion
        base = next(n for n in sorted(NAMES, key=len, reverse=True) if name.startswith(n))
        size = {"shape": (rng.randrange(6), 16 * rng.randrange(3))} if base.endswith(BATCH) else {"n": rng.randrange(90)}
        case = Conversion(rng, base, rng.choice(KINDS[base.removesuffix(BATCH)][:3]), **size)           # no NaN on the way back: its bits differ
        return c, case.arguments(*(_ptr(c.region(a), 0) for a in [bytes(case.out_bytes())] + case.inputs()))
    if name.startswith("nvol_fwht16"):
        from test_fwht16 import KINDS, _row
        from test_transpose import _bytes as packed
        n = rng.randrange(6)
        row = packed(_row(rng, n, rng.choice(KINDS[:3])))                           # no NaN: its bits differ
        src = c.region(row)
        return c, [_ptr(src if rng.random() < 0.5 else c.region(bytes(len(row))), 0), _ptr(src, 0), n]
    if name.startswith("nvol_gs7"):
        from test_gs7 import Row
        op = name.split("_")[2]
        row = Row(rng, 8 * rng.randrange(4), op, rng.randrange(2), rng.random() < 0.3)
        words = [b"".join(x.to_bytes(4, "little") for x in a) for a in row.arrays(op).values()]
        return c, [_ptr(c.region(a), 4 * row.at) for a in words] + row.lengths()
    if name.startswith(CRYPTO):
        return _crypto(rng, c, name, maxlen)
    raise KeyError(name)


CRYPTO = ("nvol_chacha", "nvol_xchacha", "nvol_hchacha", "nvol_poly1305", "nvol_ct_eq", "nvol_wipe",
          "nvol_random_deterministic", "nvol_salsa", "nvol_xsalsa", "nvol_hsalsa", "nvol_secretbox",
          "nvol_aes", "nvol_gcm", "nvol_xts", "nvol_aegis")
_MODES = [r | lay for r in (8, 12, 20) for lay in (0x100, 0x200, 0x400, 0x800)]
_SALSA_MODES = [r | lay for r in (8, 12, 20) for lay in (0x200, 0x400)]


def _blake3_state(rng):
    """A BLAKE3 hasher as init and update leave it (the interpreter's): a random mode and
    up to 12 chunks already hashed, so that the buffer, the counters and the stack vary."""
    from nvol.kernels.blake3 import STATE
    ST, IN, K = 0x100000, 0x200000, 0x300000
    n = rng.choice([0, 1, 63, 64, 65, 1024, 1025, 3000, 12 * 1024 + 7])
    mem = Memory(bytes(STATE), ST)
    mem.add(_bytes(rng, max(n, 1), list(range(256))), IN)
    mem.add(_bytes(rng, 32, list(range(256))), K)
    it = Interpreter(MOD, mem, {})
    mode = rng.randrange(3)
    if mode == 0:
        it.call("nvol_blake3_init", [ST])
    elif mode == 1:
        it.call("nvol_blake3_init_keyed", [ST, K])
    else:
        it.call("nvol_blake3_init_derive_key", [ST, K, 20])
    it.call("nvol_blake3_update", [ST, IN, n])
    return mem.region(ST)


def _blake2(rng, c, name):
    """(Case, args) for BLAKE2b and BLAKE2s: a state as init and update leave it (the
    interpreter's), lengths in and out of range."""
    from nvol.kernels.blake2 import STATE
    f = MOD.fn(name)
    half = 64 if "2b" in name else 32
    ST, IN, K = 0x100000, 0x200000, 0x300000
    pre = rng.choice([0, 1, half, 2 * half, 2 * half + 3, 700])
    mem = Memory(bytes(STATE), ST)
    mem.add(_bytes(rng, max(pre, 1), list(range(256))), IN)
    mem.add(_bytes(rng, half, list(range(256))), K)
    it = Interpreter(MOD, mem, {})
    w = name[len("nvol_"):len("nvol_blake2b")]
    it.call(f"nvol_{w}_init", [ST, rng.randrange(1, half + 1), K, rng.randrange(half + 1)])
    it.call(f"nvol_{w}_update", [ST, IN, pre])
    n = rng.choice([0, 1, half - 1, 2 * half, 2 * half + 1, rng.randrange(1000)])
    args = []
    for p in f.params:
        k = p.name
        if k == "st":
            args.append(_ptr(c.region(mem.region(ST)), 0))
        elif k == "outlen":
            args.append(rng.choice([0, 1, half // 2, half, half + 1]))
        elif k == "keylen":
            args.append(rng.choice([0, 1, half, half + 1]))
        elif k in ("key", "salt", "personal"):
            args.append(_ptr(c.region(_bytes(rng, half + 1, list(range(256)))), 0))
        elif k == "inp":
            args.append(_ptr(c.region(_bytes(rng, n, list(range(256)))), 0))
        elif k == "len_":
            args.append(n)
        elif k == "out":
            args.append(_ptr(c.region(bytes(half)), 0))
        elif k == "block":
            args.append(_ptr(c.region(_bytes(rng, 2 * half, list(range(256)))), 0))
        elif k == "last":
            args.append(rng.randrange(2))
        else:
            raise KeyError(f"{name}: parameter {k}")
    return c, args


def _blake3(rng, c, name):
    """(Case, args) for the BLAKE3 family, by parameter name."""
    f = MOD.fn(name)
    nchunks = rng.choice([0, 1, 3, 4, 5, 8, 9])
    n = rng.choice([0, 1, 63, 64, 65, 1023, 1024, 1025, 2049, rng.randrange(0, 5000)])
    outlen = rng.choice([0, 1, 32, 64, 65, 131])
    args = []
    for p in f.params:
        k = p.name
        if k == "st":
            args.append(_ptr(c.region(_blake3_state(rng)), 0))
        elif k == "out":
            size = {"nvol_blake3_compress": 32, "nvol_blake3_compress_xof": 64}.get(name, outlen)
            size = 32 * nchunks if "many" in name or "parents" in name else size
            args.append(_ptr(c.region(_bytes(rng, size, list(range(256)))), 0))
        elif k == "inp":
            size = 1024 * nchunks if "many" in name else 64 * nchunks if "parents" in name else n
            args.append(_ptr(c.region(_bytes(rng, size, list(range(256)))), 0))
        elif k in ("cv", "key"):
            args.append(_ptr(c.region(_bytes(rng, 32, list(range(256)))), 0))
        elif k == "block":
            args.append(_ptr(c.region(_bytes(rng, 64, list(range(256)))), 0))
        elif k == "ctx":
            args.append(_ptr(c.region(_bytes(rng, 40, list(range(256)))), 0))
        elif k == "ctxlen":
            args.append(rng.randrange(41))
        elif k == "blen":
            args.append(rng.randrange(65))
        elif k == "flags":
            args.append(rng.randrange(128))
        elif k in ("counter", "total", "index"):
            args.append(rng.choice([0, 1, 7, rng.randrange(1 << 32), (1 << 32) - rng.randrange(1, 9),
                                    rng.randrange(1 << 64)]))
        elif k == "n":
            args.append(nchunks)
        elif k == "len_":
            args.append(n)
        elif k == "outlen":
            args.append(outlen)
        else:
            raise KeyError(f"{name}: parameter {k}")
    return c, args


def _ocean(rng, c, name):
    """(Case, args) for the batched FFTs and the 13 x 13 correlations (phase O), within their
    contracts: m a power of two, whole vectors of sequences or outputs, finite f32, Q15 twiddles
    in +-32767, taps that keep every sum in i32."""
    from nvol import oracle_fft as of
    q15 = "q15" in name
    lanes = 16 if q15 else 8
    i16 = lambda xs: b"".join((x & 0xFFFF).to_bytes(2, "little") for x in xs)
    u32 = lambda xs: b"".join(x.to_bytes(4, "little") for x in xs)
    f32 = lambda k: struct.pack(f"<{k}f", *[rng.choice([0.0, -0.0, 2.0 ** -140, rng.uniform(-1, 1), rng.uniform(-1, 1)
                                                        * 2.0 ** rng.randrange(-20, 20)]) for _ in range(k)])
    if "fft" in name:
        m, count = 1 << rng.randrange(6), lanes * rng.choice([1, 2])
        # Q15: the extremes too (-32768 is what the saturating negation is for)
        data = i16([rng.choice([-32768, 32767, 0, rng.randint(-23170, 23170), rng.randint(-23170, 23170)])
                    for _ in range(2 * m * count)]) if q15 else f32(2 * m * count)
        tw = i16(of.twiddles_q15(m)) if q15 else u32(of.twiddles(m))
        return c, [_ptr(c.region(data), 0), m, count, _ptr(c.region(u32(of.bit_reverse(m))), 0),
                   _ptr(c.region(tw or bytes(8)), 0), rng.randrange(2)]
    w, h = lanes * rng.choice([1, 2]), rng.randrange(1, 4)
    cells = (w + 12) * (h + 12)
    src = i16([rng.randint(-32768, 32767) for _ in range(cells)]) if q15 else f32(cells)
    taps = i16([rng.randint(-387, 387) for _ in range(169)]) if q15 else f32(169)
    return c, [_ptr(c.region(bytes(4 * w * h)), 0), _ptr(c.region(src), 0), _ptr(c.region(taps), 0), w, h]


def _poly_state(rng, key):
    """A Poly1305 state as nvol_poly1305_init leaves it, with h somewhere in its range."""
    t0, t1 = int.from_bytes(key[:8], "little"), int.from_bytes(key[8:16], "little")
    r = [t0 & 0xFFC0FFFFFFF, ((t0 >> 44) | (t1 << 20)) & 0xFFFFFC0FFFF, (t1 >> 24) & 0x00FFFFFFC0F]
    h = [rng.randrange(1 << 44), rng.randrange(1 << 44), rng.randrange(1 << 42)]
    if rng.random() < 0.3:
        h = [0, 0, 0]
    return b"".join(v.to_bytes(8, "little") for v in r + h) + key[16:32]


def _crypto(rng, c, name, maxlen):
    """(Case, args) for the crypto family, by parameter name: the length a buffer pairs with,
    keys and nonces of their size, a state, a tag (valid half the time for the opens)."""
    f = MOD.fn(name)
    names = [p.name for p in f.params]
    # lengths up to past the AVX2 thresholds (256 for Poly1305, 512 for ChaCha's 8 blocks)
    n = rng.choice([0, 1, 15, 16, 17, 63, 64, 65, 127, 128, 200, 255, 256, 257, 320, 511, 512, 513,
                    rng.randrange(0, 700)])
    n = min(n, max(maxlen, 8) * 64)
    if name.startswith("nvol_xts_"):        # the cores: a whole block at least (the API checks)
        n = max(n, 16)
    if name == "nvol_poly1305_finish":     # the last partial block
        n = rng.randrange(16)
    ad = _bytes(rng, rng.randrange(0, 40), list(range(256)))
    taglen = rng.choice([16, 32, 16, 32, 8]) if "aegis" in name else 0
    key = _bytes(rng, 32, list(range(256)))
    nonce = _bytes(rng, 24, list(range(256)))
    data = _bytes(rng, n, list(range(256)))
    args = []
    for p in f.params:
        k = p.name
        if k in ("len_", "mlen", "clen"):
            args.append(n)
        elif k == "adlen":
            args.append(len(ad))
        elif k in ("msg", "a") or (k in ("m", "c") and p.ty is ir.PTR):
            args.append(_ptr(c.region(data), 0))
        elif k == "b":          # ct_eq: equal half the time, else one bit off
            y = bytearray(data)
            if y and rng.random() < 0.5:
                y[rng.randrange(len(y))] ^= 1 << rng.randrange(8)
            args.append(_ptr(c.region(bytes(y)), 0))
        elif k in ("out", "m", "c", "p") and p.ty is ir.MPTR:
            size = 32 if name in ("nvol_hchacha20", "nvol_hsalsa20") else 16 if name.startswith("nvol_poly1305") and k == "out" else n
            args.append(_ptr(c.region(_bytes(rng, size, list(range(256)))), 0))
        elif k == "ad":
            args.append(_ptr(c.region(ad), 0))
        elif k == "key" and "xts" in name:   # key 1 || key 2: the reversed key as key 2 (AES-256)
            args.append(_ptr(c.region(key + key[::-1]), 0))
        elif k in ("key", "seed"):
            args.append(_ptr(c.region(key), 0))
        elif k == "nonce" and "aegis" in name:     # AEGIS-256 takes 32 bytes
            args.append(_ptr(c.region(nonce + nonce[:8]), 0))
        elif k == "taglen":
            args.append(taglen)
        elif k in ("nonce", "in16"):
            args.append(_ptr(c.region(nonce), 0))
        elif k == "tag":
            if p.ty is ir.MPTR:
                args.append(_ptr(c.region(bytes(32 if "aegis" in name else 16)), 0))
            elif "aegis" in name:
                tag = _bytes(rng, 32, list(range(256)))
                if taglen in (16, 32) and rng.random() < 0.5:
                    tag = _aegis_tag(name, key, nonce + nonce[:8], ad, data, taglen).ljust(32, b"\0")
                args.append(_ptr(c.region(tag), 0))
            else:
                tag = _bytes(rng, 16, list(range(256)))
                if name.startswith("nvol_secretbox") and rng.random() < 0.5:
                    tag = oc.secretbox_seal(key, nonce, data)[1]
                elif "gcm" in name and rng.random() < 0.5:
                    w, h, j0 = oc._gcm_setup(_gcm_key(name, key), nonce[:12], 16)
                    tag = oc._gcm_tag(w, h, j0, ad, data, 16)
                elif rng.random() < 0.5:
                    tag = _tag_of("xchacha" in name, key, nonce, ad, data)
                args.append(_ptr(c.region(tag), 0))
        elif k == "st" and "gcm" in name:
            st = _bytes(rng, 512, list(range(256))) if p.ty is ir.MPTR else _gcm_state(_gcm_key(name, key))
            args.append(_ptr(c.region(st), 0))
        elif k == "st" and "xts" in name:
            st = _bytes(rng, 768, list(range(256))) if p.ty is ir.MPTR else _xts_state(name, key)
            args.append(_ptr(c.region(st), 0))
        elif k == "tweak":
            args.append(_ptr(c.region(nonce[:16]), 0))
        elif k == "inp":
            args.append(_ptr(c.region(data), 0))
        elif k == "iv":
            args.append(_ptr(c.region(nonce[:12]), 0))
        elif k == "st":
            args.append(_ptr(c.region(_poly_state(rng, key)), 0))
        elif k == "counter":
            big = p.ty is ir.U64
            args.append(rng.choice([0, 1, 7, rng.randrange(1 << 32),
                                    (1 << (64 if big else 32)) - rng.randrange(1, 12)]))
        elif k == "mode":
            args.append(rng.choice(_SALSA_MODES if name.startswith("nvol_salsa") else _MODES))
        elif k == "rounds":
            args.append(14 if name.startswith(("nvol_gcm", "nvol_xts")) else rng.choice([10, 14, 14, 9]) if name.startswith("nvol_aes")
                        else rng.choice([8, 12, 20, 20, 20, 0, 7]))
        elif k == "rk":         # AES round keys: expanded from the key half the time
            if p.ty is ir.MPTR:
                args.append(_ptr(c.region(_bytes(rng, 240, list(range(256)))), 0))
            else:
                nk = rng.choice([4, 8])
                rk = b"".join(w.to_bytes(4, "big") for w in oc.key_expansion(key[:4 * nk]))
                rk = rk.ljust(240, b"\0") if rng.random() < 0.5 else _bytes(rng, 240, list(range(256)))
                args.append(_ptr(c.region(rk), 0))
        elif k == "ctr":        # the counter block, its low words near a carry a third of the time
            ctr = _bytes(rng, 16, list(range(256)))
            if rng.random() < 0.33:
                ctr = ctr[:rng.choice([4, 8, 12])].ljust(16, b"\xff")
            args.append(_ptr(c.region(ctr), 0))
        elif k in ("hi", "lo"):  # the CTR core's counter halves, near a carry a third of the time
            args.append(rng.choice([rng.randrange(1 << 64), (1 << 64) - rng.randrange(1, 12), 0]))
        elif k == "nk":
            args.append(rng.choice([4, 8]))
        elif k == "hibit":
            args.append(rng.choice([0, 1]))
        else:
            raise KeyError(f"{name}: parameter {k}")
    if not c.regions:           # nvol_aes_available: no buffer, but _run maps the first region
        c.region(bytes(16))
    return c, args


def _gcm_key(name, key):
    """The key a GCM function is given: AES-128 for nvol_aes128gcm_*, else AES-256 (the cores
    run with rounds 14)."""
    return key[:16] if "128" in name else key


def _gcm_state(key):
    """nvol_aes*gcm_init's state, from the oracle: the round keys, H^1..H^8 byte-reversed, and
    their Karatsuba halves (lo ^ hi, then hi ^ lo)."""
    w = oc.key_expansion(key)
    h = int.from_bytes(oc.cipher(bytes(16), w), "big")
    hp, t, kk = h, b"", b""
    for _ in range(8):
        r = hp.to_bytes(16, "big")[::-1]
        t += r
        kk += bytes(a ^ b for a, b in zip(r, r[8:] + r[:8]))
        hp = oc.gf128_mul(hp, h)
    return b"".join(x.to_bytes(4, "big") for x in w).ljust(240, b"\0") + t + kk + bytes(16)


def _xts_state(name, key):
    """nvol_aes*xts_init's state, from the oracle: key 1's encryption round keys, its
    decryption round keys (aesimc of the middle ones, reversed), key 2's. The cores run with
    rounds 14: XTS-AES-256, key 2 the reversed key."""
    from nvol.oracle_crypto import INV_MIX, _mix_columns
    k1, k2 = (key[:16], key[16:32]) if "128" in name else (key, key[::-1])
    rk = lambda k: [b"".join(w.to_bytes(4, "big") for w in oc.key_expansion(k)[4 * i:4 * i + 4])
                    for i in range(len(k) // 4 + 7)]
    e1, e2 = rk(k1), rk(k2)
    nr = len(e1) - 1
    d1 = [e1[nr]] + [bytes(_mix_columns(list(e1[nr - i]), INV_MIX)) for i in range(1, nr)] + [e1[0]]
    return (b"".join(e1).ljust(240, b"\0") + b"".join(d1).ljust(240, b"\0")
            + b"".join(e2).ljust(240, b"\0") + bytes(48))


def _aegis_tag(name, key, nonce, ad, ct, taglen):
    """The tag a ciphertext would carry (the oracle's open, without the comparison)."""
    cls = oc._Aegis128L if "128l" in name else oc._Aegis256
    st = cls(key[:cls.KEY], nonce[:cls.NONCE])
    r = cls.RATE
    for i in range(0, len(ad), r):
        st.absorb(oc._zero_pad(ad[i:i + r], r))
    whole = len(ct) - len(ct) % r
    msg = b"".join(st.dec(ct[i:i + r]) for i in range(0, whole, r))
    if whole < len(ct):
        msg += st.dec_partial(ct[whole:])
    return st.finalize(ad, len(msg), taglen)


def _tag_of(x, key, nonce, ad, ct):
    """The tag of ciphertext ct (the Poly1305 of ad and ct under block 0's key)."""
    if x:
        sub = oc.hchacha20(key, nonce[:16])
        otk = oc.chacha20_block(sub, 0, bytes(4) + nonce[16:24])[:32]
    else:
        otk = oc.chacha20_block(key, 0, nonce[:12])[:32]
    return oc._aead_mac(otk, ad, ct)


def _end(name, h, a, b):
    """The end of a range: a pointer, or a length for the public functions that take one."""
    return b - a if MOD.fn(name).params[-1].ty is ir.USIZE else _ptr(h, b)


SCALAR = [f.name for f in MOD.functions if not f.isa and _tested(f)]
VECTOR = [f.name for f in MOD.functions if f.isa and _tested(f)]


def _cases(lib, name, maxlen, cases=CASES):
    if name.startswith(CRYPTO) or name.startswith(("nvol_blake3", "nvol_blake2")):
        cases = 24          # up to 700 bytes each: slow under the interpreter
    rng = random.Random(zlib.crc32(name.encode()))
    ran = 0
    for _ in range(cases):
        case, args = _gen(rng, name, maxlen)
        try:
            _run(lib, MOD, name, case, args)
            ran += 1
        except UB:
            continue
    assert ran >= cases // 5, (name, ran)


# the interpreter answers the CPU checks with "yes"; these pick their kernel from them
NEEDS_AVX2 = {"nvol_teddy_init", "nvol_teddy_find_raw"}


@pytest.mark.parametrize("name", SCALAR)
def test_scalar_function(lib, name):
    if name in NEEDS_AVX2:
        _skip_unless(lib, "avx2")
    _cases(lib, name, 90)


@pytest.mark.parametrize("name", VECTOR)
def test_vector_kernel(lib, name):
    _skip_unless(lib, MOD.fn(name).isa)
    _cases(lib, name, 160, cases=100)     # the interpreter is slow on vector kernels


@pytest.mark.parametrize("name", [f.name for f in PRIMS.functions])
def test_primitive(primlib, name):
    """Each primitive alone, through the same builder functions as tests/test_prims.py."""
    f = PRIMS.fn(name)
    _skip_unless(primlib, f.isa)
    V = ISAS[f.isa].bytes
    prim = name.split("_", 2)[2]
    rng = random.Random(zlib.crc32(name.encode()))
    # the lane primitives: hundreds of immediates, one lowering each; fewer random operands
    for _ in range(12 if prim in test_prims.LANE_PRIMS else CASES):
        if prim == "skip_set16":
            src = test_prims._set16_operands(rng)
        elif prim in test_prims.INT16_VEC or prim == "vsplat16":    # i16 lanes: their contracts
            src = test_prims.i16_operands(rng, V)
        elif prim in test_prims.INT32:                                # between f32 and integers
            src = test_prims.i32_operands(rng, prim, V)
        elif prim in test_prims.FLOAT_PRIMS or prim == "muladd":     # f32 lanes: finite operands
            src = test_prims.float_operands(rng, prim, V)
        elif prim in test_prims.MASK_ONLY:
            src = test_prims._masks(rng, 64 if prim.startswith("bmask64") else 2 * V)
        else:
            src = test_prims._vectors(rng, 2 * V)
            if prim in test_prims.ZERO_CASE and rng.random() < 0.3:
                src = bytes(2 * V)
            if prim in test_prims.NONZERO and not any(src[:8]):
                src = bytes([1]) + src[1:]
        c = Case()
        s, o = c.region(src), c.region(bytes(V))
        _run(primlib, PRIMS, name, c, [_ptr(s, 0), _ptr(o, 0)])


def _inline_module():
    """A callee that assigns its parameter, inlined into a caller that reads the argument after
    the call: the inlined body must work on a copy (no kernel does this today)."""
    b = ir.Builder("t_bump", ir.U64)
    x = b.param("x", ir.U64)
    with b.while_(x < 1000):
        b.set(x, x + 7)
    b.ret(x)
    callee = b.build()
    b = ir.Builder("t_caller", ir.U64, public=True)
    y = b.param("y", ir.U64)
    p = b.param("p", ir.PTR)
    r = b.let("r", ir.Call("t_bump", [y], ir.U64))
    b.ret(r.wmul(3).wadd(y).wadd(ir.Load8(p).cast(ir.U64)))
    return ir.Module("t", [callee, b.build()])


def _stack_args_module():
    """A public function of 11 parameters (AAPCS64 and System V pass the last ones on the
    stack, Win64 from the 5th): u64, u32 and u8 ones and a pointer among them, each weighed
    differently so that a swapped or truncated slot changes the result."""
    tys = [ir.U64, ir.U32, ir.U8, ir.U64, ir.U32, ir.U64, ir.U8, ir.U64, ir.U32, ir.U8, ir.PTR]
    b = ir.Builder("t_stack_args", ir.U64, public=True)
    ps = [b.param(f"a{i}", t) for i, t in enumerate(tys)]
    acc = b.var("acc", ir.Const(0, ir.U64))
    for i, p in enumerate(ps[:-1]):
        b.set(acc, acc.wmul(31).wadd(p.cast(ir.U64)).wadd(i))
    b.ret(acc ^ ir.prim("load64", ps[-1]))
    mod = ir.Module("stackargs")
    mod.arch = ARCH
    mod.functions.append(b.build())
    return mod


def test_stack_arguments(tools, tmp_path_factory):
    """Parameters past the argument registers (the A64 lowering reads them from the caller's
    stack slots since AEGIS's 9-parameter functions)."""
    mod = _stack_args_module()
    lib = _build(tmp_path_factory.mktemp("asmstack"), "s", mod.functions, tools, mod)
    rng = random.Random(9)
    for _ in range(50):
        c = Case()
        h = c.region(rng.randbytes(8))
        args = [rng.randrange(1 << 64), rng.randrange(1 << 32), rng.randrange(256), rng.randrange(1 << 64),
                rng.randrange(1 << 32), rng.randrange(1 << 64), rng.randrange(256), rng.randrange(1 << 64),
                rng.randrange(1 << 32), rng.randrange(256), _ptr(h, 0)]
        _run(lib, mod, "t_stack_args", c, args)


def test_inline_assigned_param(tools, tmp_path_factory):
    mod = _inline_module()
    lib = _build(tmp_path_factory.mktemp("asminl"), "i", mod.functions, tools, mod)
    rng = random.Random(7)
    for _ in range(50):
        c = Case()
        h = c.region(bytes([rng.randrange(256)]))
        _run(lib, mod, "t_caller", c, [rng.randrange(2000), _ptr(h, 0)])


if REMOTE:          # (not a skip elsewhere: there is nothing to test without the runner)
    def test_runner_reports(tools, tmp_path):
        """The aarch64 runner (tests/a64_remote.py) reports what the in-process call would: a
        callee-saved register changed, a write to a region, a crash (and the next call works)."""
        src, stub, so = tmp_path / "r.s", tmp_path / "abi.s", tmp_path / "libr.so"
        src.write_text(".text\n" + "".join(f".globl {n}\n.type {n},%function\n{n}:\n{b}\n ret\n" for n, b in [
            ("r_ok", " add x0, x0, w1, uxtw"), ("r_clobber", " mov x19, #1"),
            ("r_store", " strb w1, [x0, #3]\n mov x0, #0"), ("r_crash", " mov x9, #0\n ldr x0, [x9]")]),
            encoding="utf-8")
        stub.write_text(asm_abi_stub.aapcs64(), encoding="utf-8")
        subprocess.run(A64_CC + ["-fuse-ld=lld", "-shared", "-o", str(so), str(src), str(stub)], check=True)
        lib = a64_remote.RemoteLib(A64_CC, so)
        assert lib.call("r_ok", [], [("value", 5), ("value", 0xA5 << 32 | 7)])[0] == (12, 0)
        assert lib.call("r_clobber", [], [])[0][1] != 0
        assert lib.call("r_store", [b"abcdef"], [("ptr", 0, 1), ("value", 0x58)])[3] == [b"abcdXf"]
        with pytest.raises(AssertionError, match="ended the runner: exit -11"):
            lib.call("r_crash", [], [])
        with pytest.raises(AssertionError, match="no such function"):
            lib.call("r_missing", [], [])
        assert lib.call("r_ok", [], [("value", 1), ("value", 1)])[0] == (2, 0)
