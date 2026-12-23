"""tests/gencache.py: a hit is the stored text, any change to the sources is a miss, and
processes that need the same entry at once compute it once."""
import subprocess
import sys

import gencache


def test_key_follows_every_source(tmp_path):
    (tmp_path / "kernels").mkdir()
    a, b = tmp_path / "ir.py", tmp_path / "kernels" / "aes.py"
    a.write_bytes(b"x = 1\n")
    b.write_bytes(b"y = 2\n")
    keys = [gencache.source_key(tmp_path)]
    assert gencache.source_key(tmp_path) == keys[0]
    b.write_bytes(b"y = 3\n")                       # one byte of one kernel
    keys.append(gencache.source_key(tmp_path))
    (tmp_path / "new.py").write_bytes(b"")          # a new, empty file
    keys.append(gencache.source_key(tmp_path))
    a.rename(tmp_path / "ir2.py")                   # the same bytes under another name
    keys.append(gencache.source_key(tmp_path))
    assert len(set(keys)) == 4


def test_miss_then_hit(tmp_path):
    calls = []

    def make():
        calls.append(1)
        return {"a.s": "é\r\n\n", "b.c": ""}
    for _ in range(2):
        assert gencache.cached("e", make, tmp_path, "k1") == {"a.s": "é\r\n\n", "b.c": ""}
    assert len(calls) == 1
    gencache.cached("e", make, tmp_path, "k2")
    assert len(calls) == 2


def test_failed_make_leaves_no_entry(tmp_path):
    def bad():
        raise RuntimeError("half way")
    try:
        gencache.cached("e", bad, tmp_path, "k")
        raise AssertionError("the error was swallowed")
    except RuntimeError:
        pass
    assert gencache.cached("e", lambda: {"f": "ok"}, tmp_path, "k") == {"f": "ok"}


def test_old_versions_pruned(tmp_path):
    for k in range(gencache.KEEP + 3):
        gencache.cached("e", lambda: {"f": ""}, tmp_path, f"k{k}")
    left = sorted(d.name for d in tmp_path.iterdir())
    assert len(left) == gencache.KEEP and f"k{gencache.KEEP + 2}" in left


def test_concurrent_processes_compute_once(tmp_path):
    prog = ("import sys, time, pathlib; sys.path.insert(0, sys.argv[1]); import gencache\n"
            "root = pathlib.Path(sys.argv[2])\n"
            "def make():\n"
            "    open(root / 'calls', 'a').write('x'); time.sleep(0.5); return {'f': 'v'}\n"
            "assert gencache.cached('e', make, root / 'c', 'k') == {'f': 'v'}\n")
    here = str(gencache.HERE / "tests")
    ps = [subprocess.Popen([sys.executable, "-c", prog, here, str(tmp_path)]) for _ in range(4)]
    assert [p.wait() for p in ps] == [0] * 4
    assert (tmp_path / "calls").read_text() == "x"


def test_an_entry_made_meanwhile_by_another_system_stays(tmp_path):
    """Windows' and WSL's processes share the directory and not their locks: the entry can appear
    while this process makes it. os.replace onto it fails (ENOTEMPTY on Linux, EACCES on Windows);
    the first one, equal by its key, is the entry."""
    def make():
        first = tmp_path / "key" / "langs"
        first.mkdir(parents=True)
        (first / "a").write_bytes(b"first")
        return {"a": "second"}
    assert gencache.cached("langs", make, tmp_path, "key") == {"a": "first"}
    assert [p.name for p in (tmp_path / "key").iterdir() if p.is_dir()] == ["langs"]      # no leftovers
