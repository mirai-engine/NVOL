"""aarch64 libraries called from a native Python: harness/asm/a64_runner.c under QEMU loads them
and makes the calls, so only the code under test is emulated and not the reference interpreter,
the oracles or the code generation (they took nearly all of the asm-a64 step; PENDING 54 d).

One runner per process of pytest. A call that kills it (a crash in the kernel) raises
AssertionError with its exit status and its message; the next call starts another runner."""
import atexit
import os
import shlex
import struct
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "harness" / "asm" / "a64_runner.c"
QEMU = shlex.split(os.environ.get("NVOL_A64_QEMU", "qemu-aarch64 -L /opt/sysroot-aarch64"))


class Runner:
    def __init__(self, cc):
        self.dir = tempfile.TemporaryDirectory(prefix="nvol-a64-")
        self.exe = Path(self.dir.name) / "runner"
        subprocess.run(cc + ["-fuse-ld=lld", "-O1", "-Wall", "-Wextra", "-Werror", "-std=c99",
                             "-D_GNU_SOURCE", "-o", str(self.exe), str(SOURCE)], check=True)
        self.proc, self.libs = None, {}
        atexit.register(self.close)

    def close(self):
        if self.proc:
            self.proc.stdin.close()
            self.proc.wait()
            self.proc = None
        self.dir.cleanup()

    def _ask(self, data: bytes):
        if not self.proc:
            self.err = open(Path(self.dir.name) / "stderr", "w+b")
            self.proc = subprocess.Popen(QEMU + [str(self.exe)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=self.err)
            self.libs = {}
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except BrokenPipeError:
            self._died()

    def _get(self, n: int) -> bytes:
        got = self.proc.stdout.read(n)
        if len(got) != n:
            self._died()
        return got

    def _died(self):
        proc, self.proc = self.proc, None
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        code = proc.wait()
        self.err.seek(0)
        raise AssertionError(f"the aarch64 call ended the runner: exit {code}, "
                             f"{self.err.read().decode(errors='replace').strip()!r}")

    def _lib(self, path: str) -> int:
        if not self.proc or path not in self.libs:
            p = path.encode()
            self._ask(b"L" + struct.pack("<I", len(p)) + p)
            index = struct.unpack("<I", self._get(4))[0]
            self.libs[path] = index
        return self.libs[path]

    def call(self, path: str, name: str, regions: list, args: list):
        """args: ("value", v), ("ptr", region, offset) or ("visit", stop). The two words of
        abi_call, the regions' addresses, the visitor calls [(address, mask)] and the regions'
        bytes after the call."""
        lib, n = self._lib(path), name.encode()
        m = [b"C", struct.pack("<II", lib, len(n)), n, struct.pack("<I", len(regions))]
        for r in regions:
            m += [struct.pack("<I", len(r)), r]
        m.append(struct.pack("<I", len(args)))
        for a in args:
            kind, k, v = (0, 0, a[1]) if a[0] == "value" else \
                (1, a[1], a[2]) if a[0] == "ptr" else (2, 0, a[1])
            m.append(struct.pack("<IIQ", kind, k, v & (1 << 64) - 1))
        self._ask(b"".join(m))
        out = struct.unpack("<2Q", self._get(16))
        bases = struct.unpack(f"<{len(regions)}Q", self._get(8 * len(regions)))
        visits = struct.unpack("<I", self._get(4))[0]
        seen = list(struct.iter_unpack("<2Q", self._get(16 * visits)))
        return out, bases, seen, [self._get(len(r)) for r in regions]


_runner = None


class RemoteLib:
    """What test_asm needs of a library: `call`, and the CPU check of its C stub."""

    def __init__(self, cc, path):
        global _runner
        _runner = _runner or Runner(cc)
        self.path = str(path)

    def call(self, name, regions, args):
        return _runner.call(self.path, name, regions, args)

    def prims_cpu_has(self, isa: bytes) -> int:
        return self.call("prims_cpu_has", [isa + b"\0"], [("ptr", 0, 0)])[0][0] & 0xFFFFFFFF
