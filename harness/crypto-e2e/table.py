#!/usr/bin/env python3
"""bench-langs.sh's output as one table: a row per operation and size, NVOL's builds side by side
in cycles per byte, each with its difference in speed against the best reference of that row
(positive: NVOL is faster). A cell is the best of the rounds.

    python3 harness/crypto-e2e/table.py OUTPUT..."""
import collections
import sys

REFS = ("libsodium", "ipsec-mb", "BLAKE3", "BLAKE2-sse", "BearSSL")


def main(paths):
    rows = collections.defaultdict(list)            # (op, lib, bytes) -> cycles per byte, a value a round
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                f = line.split()
                if not f or line.startswith("#") or f[0] == "op":
                    continue
                lib, size, _, cyc = f[-4:]          # an op's name may hold a space: "blake2b (context)"
                rows[f[0], lib, int(size)].append(float(cyc))
    if not rows:
        sys.exit("table.py: no rows")
    libs = list(dict.fromkeys(lib for _, lib, _ in rows if lib not in REFS))
    print(f"{'cycles per byte':20}{'bytes':>8} {'best reference':>18}" + "".join(f"{b:>15}" for b in libs))
    for op, size in dict.fromkeys((o, s) for o, _, s in rows):
        best = {lib: min(v) for (o, lib, s), v in rows.items() if (o, s) == (op, size)}
        ref = min(((v, lib) for lib, v in best.items() if lib in REFS), default=None)
        cells = [f"{best[b]:.3f}" + (f" {100 * (ref[0] / best[b] - 1):+.0f}%" if ref else "") if b in best else "-"
                 for b in libs]
        print(f"{op:20}{size:8} {f'{ref[0]:.3f} {ref[1]}' if ref else '-':>18}" + "".join(f"{c:>15}" for c in cells))
    spread = sorted((max(v) / min(v) - 1) * 100 for v in rows.values() if len(v) > 1)
    if spread:
        print(f"spread between rounds: median {spread[len(spread) // 2]:.1f} %, largest {spread[-1]:.1f} %")


if __name__ == "__main__":
    main(sys.argv[1:])
