"""The generated sources the test fixtures build, kept on disk: every pytest process (xdist
workers, the steps of harness/verify.sh, the emulated Python of harness/asm/run-a64.sh) needs the
same ones, and the assembly takes about a minute per ABI (ten times that under QEMU).

An entry's directory is named by a hash of every source file of nvol/ (`source_key`), so any
change to the IR, a kernel or a backend misses. Two things never read it, on purpose:
tests/test_generated_sync.py and `python -m nvol gen`.

    python tests/gencache.py aapcs64        # fill it for one ABI (or `langs`) before the tests"""
import contextlib
import hashlib
import os
import pickle
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
ROOT = Path(os.environ.get("NVOL_GENCACHE", HERE / ".gencache"))
KEEP = 4                # source versions kept


def source_key(package: Path = HERE / "nvol") -> str:
    h = hashlib.sha256()
    for p in sorted(package.rglob("*.py"), key=lambda p: p.relative_to(package).as_posix()):
        data = p.read_bytes()
        h.update(f"{p.relative_to(package).as_posix()}\0{len(data)}\0".encode())
        h.update(data)
    return h.hexdigest()[:32]


@contextlib.contextmanager
def _locked(path: Path):
    """An OS lock, released by the system if its process dies."""
    with open(path, "a+b") as fh:
        if sys.platform == "win32":
            import msvcrt
            while True:
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.2)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield


def _entry(name: str, make, root: Path = None, key: str = None) -> Path:
    """The directory of the entry `name`; make() -> {file name: text or bytes} runs only on a
    miss, in one process at a time (the others wait for it; one of another system may make it
    too, and the first to finish stays)."""
    root, key = root or ROOT, key or source_key()
    entry = root / key / name
    if not entry.is_dir():
        (root / key).mkdir(parents=True, exist_ok=True)
        with _locked(root / key / f"{name}.lock"):
            if not entry.is_dir():
                tmp = Path(tempfile.mkdtemp(prefix=f"{name}.", dir=root / key))
                try:
                    for file, text in make().items():
                        (tmp / file).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
                    try:
                        os.replace(tmp, entry)  # complete or absent
                    except OSError:             # verify's PARALLEL=1: a process of the other system
                        if not entry.is_dir():  # (Windows, WSL), whose locks this one does not see,
                            raise               # made the same entry first
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                _prune(root, key)
    return entry


def cached(name: str, make, root: Path = None, key: str = None) -> dict:
    """{file name: text} of an entry, made on a miss."""
    entry = _entry(name, make, root, key)
    return {p.name: p.read_bytes().decode("utf-8") for p in entry.iterdir()}


def _prune(root: Path, key: str):
    old = sorted((d for d in root.iterdir() if d.is_dir() and d.name != key),
                 key=lambda d: d.stat().st_mtime, reverse=True)
    for d in old[KEEP - 1:]:
        shutil.rmtree(d, ignore_errors=True)


def _shared(lib: tuple) -> tuple:
    """The same library with one object for each equal operand and operand list, which the pickle
    then keeps as one: a loaded library was 400 MB, and the VPS's 2.5 GB did not hold the pytest
    workers that load two. The tests only read it."""
    ops, lists = {}, {}

    def shared(xs):
        xs = [ops.setdefault((type(x), repr(x)), x) for x in xs]
        return lists.setdefault(tuple(map(id, xs)), xs)
    funcs, consts, ptrs = lib
    for _, code, _ in funcs:
        for ins in code:
            ins.args, ins.defs, ins.uses, ins.clobbers = map(
                shared, (ins.args, ins.defs, ins.uses, ins.clobbers))
    return funcs, consts, ptrs


def lowered(abi: str) -> tuple:
    """nvol.asm.lower_library's result for the unmodified module of this ABI."""
    def make():
        from nvol.asm import lower_library
        from nvol.kernels import build_modules
        mod = build_modules()["aarch64" if abi == "aapcs64" else "x86_64"]
        return {"code": pickle.dumps(_shared(lower_library(mod, abi)), pickle.HIGHEST_PROTOCOL)}
    return pickle.loads((_entry(f"{abi}-code", make) / "code").read_bytes())


def machine_code(abi: str) -> dict:
    """{function: its machine code}, dispatchers and resolvers included."""
    return {name: code for name, code, _ in lowered(abi)[0]}


def _abi_files(abi: str) -> dict:
    """Every assembly file of an ABI, public symbols only and all of them, and the C glue."""
    from nvol.asm import SYNTAX_ABIS, SYNTAX_EXT, library
    from nvol.backends import c as c_backend
    from nvol.kernels import build_modules
    mods = build_modules()
    arch = "aarch64" if abi == "aapcs64" else "x86_64"
    code = lowered(abi)
    out = {f"{syntax}{'-all' if every else ''}{SYNTAX_EXT[syntax]}":
           library(mods[arch], abi, syntax, export_all=every, lowered=code)
           for syntax, abis in SYNTAX_ABIS.items() if abi in abis for every in (False, True)}
    # x86_64's glue keeps the aarch64 kernels in C too: the same call the fixtures made
    out.update(c_backend.generate(mods, "c", asm_kernels={"aarch64"} if abi == "aapcs64" else True))
    return out


def assembly(abi: str, syntax: str, export_all: bool = False) -> str:
    """nvol.asm.library's text for the unmodified module of this ABI."""
    from nvol.asm import SYNTAX_EXT
    name = f"{syntax}{'-all' if export_all else ''}{SYNTAX_EXT[syntax]}"
    return cached(abi, lambda: _abi_files(abi))[name]


def glue(abi: str) -> dict:
    """The C that goes with this ABI's assembly (nvol.c in `asm_kernels` mode, nvol.h)."""
    return {n: t for n, t in cached(abi, lambda: _abi_files(abi)).items() if n.endswith((".c", ".h"))}


def _lang_files() -> dict:
    from nvol.__main__ import generate
    from nvol.kernels import build_modules
    with tempfile.TemporaryDirectory() as d:
        generate(build_modules(), ["c", "cpp", "rust", "python"], d)
        return {f"{p.parent.name}+{p.name}": p.read_bytes().decode("utf-8")
                for p in Path(d).glob("*/*") if p.is_file()}


def languages(out: Path):
    """`python -m nvol gen` of C, C++, Rust and Python, written under `out`."""
    for name, text in cached("langs", _lang_files).items():
        lang, file = name.split("+", 1)
        (out / lang).mkdir(exist_ok=True)
        (out / lang / file).write_bytes(text.encode("utf-8"))


if __name__ == "__main__":
    for what in sys.argv[1:]:
        t = time.time()
        cached("langs", _lang_files) if what == "langs" else cached(what, lambda: _abi_files(what))
        print(f"gencache: {what} ready ({time.time() - t:.0f} s)")
