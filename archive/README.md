# Archive

Implementations that NVOL no longer uses, or tried and rejected, kept as documentation. The
rule (CONTRIBUTING, "Implementations are archived, not deleted"): an implementation is never
deleted outright. It stays readable here, or in place but unreachable, and nothing uses it.

- Nothing in `nvol/`, `tests/` or `harness/` imports a file of this folder, and no build or test
  runs it.
- Each file starts with **ARCHIVED, not used**, what it did, how to run it again, and why it
  left, with the numbers and where they are recorded.
- An archived file may stop working as the generator changes. It is documentation, not
  maintained code; re-running it may need the commit it names.

| file | what | why it is here |
|---|---|---|
| [window_aware_pad.py](window_aware_pad.py) | loop-head pad that minimizes 32-byte windows and boundary jumps (two variants) | rejected 2026-11-22: geomean +0.99 % and +0.84 % (PENDING item 25) |
| [biquad8_forms.py](biquad8_forms.py), [biquad8_forms.c](biquad8_forms.c) | four schedules of a bank of eight biquad cascades, the one in the kernel among them, and the program that counts their cycles | the kernel took one (O10): the others wait on z1 through memory, take 5-26 % more from 4 stages on, or lose 15 % in GCC |
| [rfft_forms.py](rfft_forms.py), [rfft_forms.c](rfft_forms.c) | the split and the merge of a real FFT with the lanes or the bins in the inner loop, and the program that counts their cycles | the kernel took the lanes (O6): with the bins inside, 8 sequences on AVX2 take 1-8 % less and 32 take 19-92 % more |
| [transpose_called.py](transpose_called.py) | `nvol_transpose_f32` as a call to the entry with strides | it took 5-9 % longer at 8 columns on AVX2 and 6-16 % under 16 x 16 (O5): the kernel emits its blocks for each entry |

## Kept in place, unreachable

Some code stays where it is, because it is generated with its siblings and removing it would
only change their table indices:

| code | why nothing reaches it |
|---|---|
| `nvol_teddy_fat_avx2_1` (`nvol/kernels/teddy.py`) | Fat needs > 32 patterns, and a 1-byte mask with > 16 patterns is rejected at build time, as in aho-corasick (PENDING 1.2c) |

## Rejected before this rule

Earlier rejected changes were reverted before they were committed. Their code is not in the
tree; their description and numbers are in [PENDING](../docs/PENDING.md)'s Done list.
Examples: the cmp folded from its spill slot, the
`_fold_cmp_reloads` pass, the Rust aligned-pointer rewrite, and the byte-table popcount.
