# Pending features

Everything found while building NVOL that is still unresolved.
Each item states **what is missing**, **why it matters** and **how it was found**.
Priority in the tables: **P0** blocks parity with ripgrep, **P1** quality/portability,
**P2** improvements. The work order is the one in section 0.

Last review: 2026-12-23, at the close of phase 6. Before it: 2026-12-22, with PR 1
(phase O) audited ("Pending at a glance" below); 2026-12-20, during the audit's fixes, and
2026-11-26, after grepper's speed phase closed. Earlier reviews: 2026-11-25, while
grepper's speed phase ran; 2026-11-22, after phases 3-5
closed (item 25 stays open on hardware), and 2026-11-21, when item 15 closed and the
simdjson phase was added. Items 1-15 keep their numbers; the pending items continue from 16,
and the items grepper asks of NVOL are G1-G6.

## 0. Work list

Rule: the code NVOL generates must be equal to or better than the reference implementation,
never worse, except for a limit of the target language.

**Two references.**

- **External:** what NVOL replaces (memchr, aho-corasick, ugrep's SIMD, rapidjson,
  simdjson). Each backend must end up equal to or better than it.
- **Internal:** NVOL's own assembler (NASM, MASM and GNU as), once it is mature (item 18).
  - Until then it is a backend under review. Its bar is the best that GCC, Clang and MSVC
    generate with `-O2` from NVOL's C.
  - Once mature, each language (C, C++, Rust, Odin, and Python through the library it
    loads) is compared against it, kernel by kernel. None will match exactly. Each will
    land above it (an optimization of the compiler's own) or below it (a loss).
  - What matters is that each difference has its cause explained, seen in the asm or in the
    counters, and recorded in the parity log (item 20). The difference does not need to be zero.

**What it is for.** The assembler does not depend on any compiler. It therefore separates
generation problems from problems in each language's toolchain: the compiler, its
dependencies or the build. When a low-level problem affects a client, NVOL can fix it and
patch it on its own, without waiting for the maintainers of each language. What is found this
way goes to the toolchain log (item 21), with a reproducer and NVOL's fix or workaround.

Tools: MSVC 14.51 (`cl`, `ml64`), NASM 2.16 and GNU as 2.42 (MinGW) are installed. WSL
(Alpine) has `perf`, `valgrind` and QEMU. A WSL Arch Linux is used for ripgrep on Linux, the
parity tool and the frontend counters: glibc, rust, gcc 16, clang 23, LLVM 22 (to build Odin
from source), odin, NASM 3.02, autotools, and a `perf` that knows `idq.*` and `dsb2mite_*`
by name (Alpine's `perf` has only the raw codes; WSL's kernel counts them in both). WSL gets
6 GB of memory and 8 GB of swap, and returns idle memory to Windows (`.wslconfig`,
`autoMemoryReclaim=gradual`). Everything here fits in 4 GB except NASM's full test suite,
whose peak goes to swap.
Anything missing (Intel SDE, z3, ARM libc++, …) is downloaded. Windows gives no counters to a
user program, and WSL has no counters that need native Linux (item 25). Sourcetrail indexes C, C++, Rust and Odin; the assembler is worked on without an
indexer. NEON is measured under QEMU and documented as emulated: it serves to compare variants
with each other, not as hardware speed.

**How the work is done.** One item at a time, in this order. When an item starts, it is marked
*(in progress)*. When it is finished:

1. `bash harness/verify.sh` is green.
2. It is struck through here, added to "Done", and anything new that came up is recorded.
3. Commit and push to `main`, and a clean `git status`.

What is discovered midway is recorded as a new item in its phase. It is fixed on the spot only
if it blocks the current item. Performance measurements use counters in WSL on an idle
machine. A borderline row is repeated three times and the noise is recorded.

### Pending at a glance (regenerated 2026-12-23, at the close of phase 6)

Only what is open, in the maintainer's order. The detail of each line is in its section below.
Closed on 2026-12-23 and on `main`: phase C (cryptography), PR 1 (phase O's first kernels), the
faster verify (item 54), and phase 6 (items 33-38).

1. ~~**Phase 6's rest**~~ (37b, 38): **closed 2026-12-23**; simdjson runs on NVOL with the same
   results ([report](benchmarks/2026-12-23-simdjson-wsl.md)). What stayed over its bar is 55 (g3).
2. **Phases 7 and 8.** 39 (`PrefilterState` in u32), 40 (reverse `memmem`), 41 (`FinderBuilder`
   options, Teddy `LeftmostLongest`), 42 (Shift-Or), 43 (wasm32); 44 (a faster `count` in C,
   `memmem_init`), 45 (AVX-512, correctness only, under Intel SDE).
3. **Extra B:** the P-384 field, then Odin's `fe_sqrt` audited against it.
4. **Phase 9.** 46 (IR type checker, tests of the passes, aliasing, page boundaries, Rust's
   primitives), 47 (atomics in the C and Odin dispatch, Rust `no_std`), 48 (the glue inside the
   IR), 49 (zero-copy Python), 50 (CI), 51 (formal verification). The phase is regenerated when it
   starts.
5. **grepper**, `docs/DEBT.md` M2 and M3 (in its own repository). G6, its submodule moved to the
   current `main`, is no longer blocked.
6. **Phase O's kernels are written.** O8 and O9 have no client. Two proposals wait: one entry for the whole real FFT (O6), and one
   velocity for two discharges (O13).
7. **The rest of grepper;** of its asks here, G2 (UTF-16 to UTF-8) and G4 (PCRE2's features).
8. **Items 52 and 53:** every variant of each algorithm, and their names and headers.
9. **Objective: NVOL in place of other projects' SIMD** (not optional). The target projects are
    kept in the maintainer's notes, not in this repository, apart from the cryptography
    references phase C already uses (libsodium, intel-ipsec-mb, BLAKE3).
10. **Back to what is still under its reference**, after every objective: item 55 (cryptography,
    55 (g2): the asm of `conv13_q15` and of `gs7_relax`, and 55 (g3):
    the asm of simdjson's stage 1) and any
    other kernel left slower than its bar.
11. **Last: the academic citations.** When all the work ends, every SIMD algorithm in NVOL
    cites the papers it comes from (Two-Way, Teddy, simdjson's stage 1, Poly1305 radix 2^26,
    the vectorised ChaCha20, and the rest), in the docs next to each kernel.

Waiting for a decision of the maintainer: what the wrappers return when `first_non_ascii` finds
nothing (item 29).

Blocked by hardware or third parties: item 25 and 2.12 (native Linux, AMD, real ARM), 2.1b
(reporting to Odin).

### Done: phases 0-3 up to item 16

The detail is in "Done".

- **Phase 0, verification** (1-6): `verify.sh` in the repo, `generated/` in sync, SSE4.2
  actually executed, C++ and aarch64 compiled, harness without fixed sizes, cleanup.
- **Phase 1, documentation** (7-8): docs up to date and the report for the lead.
- **Phase 2** (9): rapidjson on par against SSE4.2.
- **Phase 3, the assembler** (10-15): x86-64 code generation with Win64 and System V (10);
  MASM (11); GNU as (12); the three syntaxes give the same machine code (13); review with a
  fuzzer, unwind and edge cases (14); optimization against GCC, Clang and MSVC (15); aarch64
  (NEON, AAPCS64) in GNU as, tested under QEMU (16).

  State when item 15 closed, over 120 rows (12 operations × 5 sizes × 2 paths), against the
  best of GCC and Clang:

  | size | instructions | cycles |
  |---|---|---|
  | 16 B | +5.1 % | +25.6 % |
  | 64 B | +1.9 % | +5.2 % |
  | 256 B | +0.9 % | +1.0 % |
  | 4 KiB | +0.2 % | +0.9 % |
  | 64 KiB | +0.0 % | +1.7 % |

  In instructions, 51 rows are worse (by more than 1 %), 47 on par and 22 below. When item 15
  started, all 120 were worse. Against MSVC, by wall clock, the asm is on par or better in most
  rows. The remaining gaps are items 17 and 25.

### Phase 3. The assembler up to maturity (closing)

16. ~~**aarch64 (NEON) in GNU as**, AAPCS64, tested under QEMU~~ (see Done).
17. ~~**What is left from items 15 and 16**~~ **(closed 2026-11-22).** Every row against the
    best of GCC and Clang (`harness/asm/counters.sh`, 120 rows) is now equal or better in
    instructions, or listed here with its measured cause:

    | row (asm against the best compiler) | instructions | cause | status |
    |---|---|---|---|
    | count_parity AVX2 16-256 B | +72…+115 % | the faithful port of memchr's `count_raw`; the compilers autovectorize its scalar head and tail, the asm does not autovectorize | justified (the public `nvol_count` is NVOL's own, 40 instructions at 16 B, against Clang's 34) |
    | memmem 16-256 B | +12…+20 % (16 B: 225 against 201) | the Rabin-Karp loop: one copy of the hash per position (`mov rax, r10`) that linear scan does not coalesce, because the hash is a variable live across the loop; the rest is loop control Clang merges | open: an in-place update for `h = f(h, …)` |
    | Teddy 64 B-64 KiB | +6…+8 % (cycles +0.4…+3 %) | per iteration: the last `vpand` that Clang folds into `vptest a, b`, and the loop bound reloaded from its slot. Folding the reload into the `cmp` is only safe where no other read of the scratch register depends on it, which excludes Teddy's latch (tried, see the cmp-from-slot note below) | open, small |
    | memrchr 16 B AVX2 | +10 % | the needle's extension at entry (it is compared byte by byte there) | small |

    Tried and not taken: `cmp r, [slot]` for a spilled operand, done in `rewrite`. The
    instructions fell on 16 rows and no row got worse, but the cycles stayed inside the
    noise and `.text` grew 0.4 %: the reload pass had forwarded those values in registers,
    and the compare then read memory just after a store.

    The history, by weight:
    - **Small sizes (16 B: +5 % instructions, +26 % cycles).** The entry cost of the dispatch
      functions: `push` of callee-saved registers before the early exits (shrink-wrapping),
      and parameters saved on the stack in memmem (+16 %).
      - ~~memmem reloads its first argument from the slot it just stored~~ (`mov [rsp], rdi`
        … `mov r13, [rsp]` in the next block): `reloads` now carries what a block knows into
        a label that only forward jumps reach (see Done). The store stays: the vector path
        reads the slot after its calls.
      - Shrink-wrapping does not close memmem's 16 B row. GCC moves its three early exits
        (needle longer than the haystack, empty, 1 byte) before the pushes, but the bench
        (an 8-byte needle over 16 B) gets past all three, and GCC pushes 6 registers there too.
        At 16 B the call takes the Rabin-Karp path (233 instructions, against 128 at 64 B):
        that is where the gap with GCC (~200) is.
    - **Teddy:** +6/+10 % instructions from 64 B to 64 KiB. (At 16 B, 3452 → 415
      instructions with the Rabin-Karp, item 27.) It was the
      slow path `nvol_teddy_slow` (see 1.2a, item 27).
    - ~~**NASM local labels in the ELF symbol table**~~ (`L.nvol_x.L36`, which perf charged
      samples to): jump targets are now offsets from the alias (see Done).
    - ~~**2-byte VEX**~~ **(tried and rejected, 2026-11-21):** commutative operations with
      the ymm8-15 operand in ModRM.rm need a 3-byte VEX, and swapping the operands makes
      them fit in 2. A pass after allocation swapped all 325 in the System V library (276
      `vpcmpeqb`, 39 `vpor`, 10 `vpand`, out of 3497 three-operand register instructions):
      `.text` 170624 → 170304 bytes (−0.19 %), with the same instructions and µops. Over the
      120 asm rows, 8 were better than −3 % and 11 worse than +3 %, including byteset AVX2
      4 KiB +14.2 % and 64 KiB +9.2 % (steady-state loops). By construction everything it
      changes is layout, so there is no code benefit to isolate, and 0.2 % of size does not
      pay for the draw. Not taken.
    - ~~**Win64:** xmm6 is saved in memchr ×4~~ **(justified, not changed, 2026-11-22).** The
      exit test is `(a|b)|(c|d)`, and the four compare vectors stay live for the code that
      finds the match, so the needle, the four vectors and the two ORs make 7 at peak, one
      more than Win64's volatile xmm0-5. The C backend's same kernel compiled for Win64:
      - MSVC 18 (`cl /O2`): saves xmm6 in the SSE2 and the AVX2 entry, like the asm;
      - MinGW GCC 13.2 (`-O2`): saves xmm6 and xmm7 in SSE2, xmm6 in AVX2.

      The chain `((a|b)|c)|d` needs 6 and no save, for one more OR of latency per iteration.
      It is untried: the OR tree is in the shared IR (the language backends would change
      too, as the memrchr dual loop did: Clang +22.5 %), and the save is 4 instructions
      outside the loop.
    - **Justified, not changed:** `count_parity` is the faithful port of memchr's `count_raw`.
      GCC and Clang autovectorize its scalar head and tail, and the asm does not autovectorize.
    - **aarch64 (item 16): +12.1 % static instructions against Clang -O2** over the 31 public
      functions ([report](benchmarks/2026-11-21-a64-static.md); only static, cycles wait for
      item 31). Seen in `nvol_memchr` (16 against 12 instructions):
      - ~~the save as `sub sp` + `stp` instead of a pre-indexed `stp x29, x30, [sp, #-32]!`~~:
        the first save and its load now take the `sub`/`add sp` in their writeback (see Done);
      - ~~a branch where Clang uses `cmp` + `csinv`~~: a select now (see Done);
      - ~~a copy not coalesced while its source is live (`mov x19, x1` … `mov x1, x19`)~~:
        `regalloc.copy_back` removes the copy back, on both targets (see Done);
      - ~~`and w0, w0, #255` that the callee repeats~~: a parameter only passed on is no
        longer extended (see Done).

      ~~The byteset family (+25…+53 %), memmem (+34 %) and Teddy (+36 %) need their loops
      compared by hand~~ **(compared, 2026-11-22).** The static gap is not in the hot
      loops:
      - **The loops are as short as Clang's or shorter.** byteset's single-byte form, per
        16 bytes: NVOL 10 instructions, Clang 12. Clang tests at the top and the bottom
        (two branches per iteration) and carries a counter for the tail mask; NVOL's loops
        are rotated (one branch).
      - **The table counts structure.** Each NVOL entry counts with what it tail-calls (the
        `_u`, `_k1`, `_k2`… variants, and memmem's `pp`, `pp2`, `pppre`, `tw` and `rk`).
        Clang inlines them into one body, where shared code is counted once. memmem's
        packed-pair loop also carries its candidate check inline (the word compare), which
        Clang's merged body shares.
      - **One loop gain found, deferred:** Clang's post-indexed load (`ldr q2, [x1], #16`)
        folds the pointer increment, one instruction per iteration. The found path then has
        to subtract 16, in cold code that is reached from inside the iteration. Without ARM
        hardware it is a static count only (2.12, item 31), so it waits for a machine where
        its cycles can be measured.
      - The Teddy dispatch was a real gap (a `blr` with a frame where Clang has `br`): fixed,
        see Done.
18. ~~**Maturity:** criterion and declaration~~ **(declared 2026-11-22).** The criterion,
    point by point:
    - **The three syntaxes give the same bytes** (13): `samebytes` for NASM, MASM and GNU as
      on Win64 and System V, and GNU as against Clang on aarch64, run by `verify.sh`.
    - **The review is closed** (14).
    - **No row is worse in instructions than the best compiler** without a cause (17): the
      four deviations are in item 17's table, each with its measured cause.
    - **Every cycle gap has a measurement** (25): the position effects are measured with
      controls and logged. The open ones (memrchr 16-64 KiB RS stalls, memchr 4-6 B, the
      SSE2 memmem rows that swing 676-807 on placement alone) are recorded with their
      counters in item 25 and go on in phase 5.
    - **aarch64 is tested** (16), under QEMU: correctness only, with no ARM hardware for
      cycles (2.12).

    From here the asm is NVOL's internal reference: each language is compared against it in
    phase 4, and README and DESIGN say so.

### Phase 4. The languages against the internal reference

19. ~~**Parity tool:**~~ (done 2026-11-22: `harness/parity/parity.sh`; see Done) per kernel and per backend (C with GCC, Clang and MSVC; C++; Rust;
    Odin), against the asm. It compares the instructions of the disassembled kernel, and the
    instructions and cycles per call with counters in WSL, with the same sizes as the
    benches. The output is a regenerable table: `harness/parity`, with a report in
    `docs/benchmarks`.
20. ~~**Parity log**~~ (started 2026-11-22: `docs/PARITY.md`, first table and causes P1-P8; P1 fixed in the
    generator, P4 goes on with item 25, P5-P7 are open rows read under item 22) (`docs/PARITY.md`): each row that does not match carries its cause, seen in
    the asm or in the counters, and whether it is accepted, fixed in the generator or reported.
    A row without an explained cause is treated as an open pending item.
21. ~~**Toolchain log**~~ (done 2026-11-22: `docs/TOOLCHAINS.md`, then T1-T14, now T1-T22; T9 does not reproduce on
    NASM 3.01/3.02, the sweep is there; T3 has a draft for the Odin issue, filing it is the
    maintainer's decision) (`docs/TOOLCHAINS.md`): each problem in a compiler, a dependency or a
    build that NVOL found, with the minimal reproducer, the version, NVOL's workaround and
    whether it was reported upstream. It starts with what has already been seen:
    - LLVM 20: the `or` of masks folded to `i1`, and LSR with two induction variables (Odin);
    - Odin: GEP without `inbounds`, `icmp sle` on pointers, no `@(align)` (2.1b);
    - GCC: the inlining budget and the callee-saved registers forced by an opaque call
      (rapidjson);
    - fortify: `memcpy` in musl and glibc;
    - MSVC: C4141;
    - NASM 2.16.01: a `near` jump without `strict` can come out short with `-Ox`, the
      default. Workaround: `strict near` (item 15);
    - NASM 2.16.01: it leaves long (`e9`, `0f 8x`) jumps whose short form fits when two
      jumps depend on each other. This shows at the entry of a rotated loop (`jmp` to the test
      and `jb` backwards), with displacements from 0x7c to 0x7f. There were 10 in the library,
      the same with `-Ox` and `-O9999`; MASM and GNU as shrink them. NASM does shrink a lone
      jump with the same displacement: a minimal reproducer of the pair is missing.
      Workaround: `encode.relax` decides the size and the printer writes `short`/`near`
      (item 13);
    - NASM: `align` in a data section pads with `0x90` (`nop`), not with zeros; `align N,
      db 0` is used (item 13);
    - NASM and ml64 do not choose the store form of a `vmovdqa`/`vmovdqu` from ymm8-15 to
      ymm0-7, which is the only one with a 2-byte VEX (4 bytes instead of 5); GNU as does. The
      printers write those bytes (`db`), because there is no syntax to request it (item 13);
    - GNU as 2.42 (COFF): it does not mark `.drectve` as `IMAGE_SCN_LNK_INFO` (it writes
      `0xc0300040`, writable data; the `i` attribute gives "unsupported section attribute"),
      so `link.exe` ignores its `-export:` entries and builds a DLL without exports. The same
      happens with gcc's `dllexport`; `ld` does read them. Workaround in
      `harness/asm/build_msvc.py`: it reads the section and passes the exports to `link.exe`
      in a `.def`. Confirmed by patching the flag to `0x100a00`, which is what NASM and ml64
      write: with that, `link.exe` exports them (item 12).
22. ~~**C and C++** against the asm, with GCC, Clang and MSVC, including the full suite with
    Clang (2.5) and with MSVC (2.4)~~ **(closed 2026-11-22).** The suites run in `verify.sh`
    (`c-clang`, `c-msvc`). Every C/C++ row of `docs/PARITY.md` has its cause: P1 and P5 fixed
    in the generator, P2-P3 and P6-P8 accepted with the reason, P4 (the same instructions, more
    cycles) goes on with item 25.
23. ~~**Rust** against the asm (`#[target_feature]`, `#[inline(always)]`, LTO)~~ **(closed 2026-11-22).**
    One deviation fixed (P1: `popcnt` in the AVX2 target, count_parity 4 KiB +112 % → −8 %); the rest
    explained in `docs/PARITY.md`: P2 (inlining, below the asm), P9 (LLVM's unrotated reverse loop),
    P11 (same instructions, more cycles: with item 25).
24. ~~**Odin** against the asm (LLVM without `inbounds`: 2.1b)~~ **(closed 2026-11-22).** No row
    above +10 % in instructions (130 rows; geomean cycles −11.2 % against the asm, P2). The
    deviations are explained in `docs/PARITY.md`: P9 (memrchr, LLVM's reverse loop, as in Clang and
    Rust), P10 (pair's SSE2 byte loop, as in GCC and Clang), P11 (placement, with item 25). The
    `inbounds` issue (2.1b, T3) is drafted in `docs/TOOLCHAINS.md`.

### Phase 5. Unmeasured or with doubtful measurement (may hide something worse)

25. **Cycles with the same instructions, on native Linux with frontend counters**
    **Where it stands: [the report of 2026-11-22](benchmarks/2026-11-22-cycle-gaps.md)** (the
    mechanisms established, the open gaps with what is ruled out and what would close each,
    and items 27-32). What follows are the raw notes it reads.
    (`idq.dsb_uops`, `idq.mite_uops`, `uops_issued`). On an idle machine these remain:
    - memrchr AVX2 at 4 KiB, +23 %: the loop takes 3.7 cycles per iteration against 3.3 for
      Clang;
    - byteset AVX2, +18 % (with 32 alignment it drops to +4 %, but that makes other rows
      worse);
    - ~~pair AVX2, +20 %, with 13 % fewer instructions~~: each block was loaded twice. Fixed
      (see Done): at 4 KiB the asm now gives 460 cycles, against 467 for GCC and 490 for Clang;
    - memmem SSE2, +22 %;
    - 14b: rapidjson, `pretty` of `citm_catalog` against SSE4.2. Rebuilt with the current
      header and measured in 3 rounds (`harness/rapidjson-e2e/counters.sh`, best of 7):
      cycles +0.0, +0.8 and +1.5 %, instructions +0.07, +0.02 and +0.01 %, mispredictions
      −15 % (6.2 k against 7.2 k per op). With the raw frontend events: DSB µops +3 %, MITE
      µops −6 %, switch penalty −11 %. The remaining difference is within this row's spread
      (±1 %). Without a cause that the counters can see, it stays open with that spread recorded.

    - **Position of a call site** (found with `copy_back`, item 17). `nvol_memchr` at 16 B
      (AVX2) costs 16.8-17.0 cycles when its 6-byte `call *ptr` starts at 0x69d-0x6a1, and
      18.5-19.6 cycles at 0x69c or at 0x6a2-0x6a8, with identical instructions. The scan
      (best of 11, single-byte NOPs after `push rbx`):

      | call at | 69c | 69d | 69e | 69f | 6a0 | 6a1 | 6a2 | 6a3-6a5 | 6a6-6a8 |
      |---|---|---|---|---|---|---|---|---|---|
      | cycles | 18.5 | 17.0 | 16.8 | 16.9 | 17.0 | 17.0 | 19.0 | 18.9-19.1 | 19.5-19.6 |

      `copy_back` drops one `mov` (3 bytes), which moves the call from 0x69f to 0x69c:
      memchr at 16 B AVX2 goes from 16.8 to 18.5 cycles (3 rounds), and memrchr at 64 B from
      19.9 to 21.6. A 3-byte NOP after `push rbx` puts the same code back at 0x69f, and it
      gives 16.8 again. The cost is therefore the position, not the code. It was accepted,
      with one instruction fewer per call. The mechanism is the µop cache (DSB): measured
      with frontend counters below.

    - **Accepted position losses.** The maintainer's rule (2026-11-21): an optimization
      whose worse row a control shows to be position only is accepted and logged. The table
      of those rows, with each control, and every accepted trade-off are in
      [TRADEOFFS](TRADEOFFS.md).

    - **Frontend counters (2026-11-21).** WSL's kernel does count `idq.dsb_uops`,
      `idq.mite_uops` and `dsb2mite_switches.penalty_cycles`; Alpine's `perf` just has no
      event table for them. Arch's does. A first scan over the position of memchr's call (13
      single-byte NOP pads, 4 events, so no multiplexing, best of 9) in the glibc binary,
      where the call lands at 0x3ddc-0x3de8:

      | pad | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
      |---|---|---|---|---|---|---|---|---|---|---|---|---|---|
      | cycles | 18.9 | 18.8 | 18.8 | 18.4 | 18.9 | 18.8 | 18.9 | 19.1 | 18.8 | 18.6 | 18.7 | 17.9 | 19.1 |
      | MITE µops | 9.0 | 0.3 | 0 | 1.2 | 0 | 2.3 | 1.5 | 1.0 | 0 | 0 | 0 | 0 | 0.7 |

      In this binary every pad is slow; the fastest, pad 11, gives 17.9. The legacy-decode
      µops (0-9 per call) do not follow the cycles here: pad 0 and pad 4 both give 18.9,
      with 9 and 0.

      The same scan in the musl binary (Alpine). Its `perf` takes the raw codes: `r0879`
      for `idq.dsb_uops`, `r0479` for `idq.mite_uops`, `r02ab` for the DSB-to-MITE switch
      penalty. The call lands at 0x3bcc-0x3bd8:

      | pad | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
      |---|---|---|---|---|---|---|---|---|---|---|---|---|---|
      | cycles | 18.3 | 16.8 | 16.9 | 16.9 | 16.9 | 17.1 | 18.9 | 19.0 | 19.1 | 19.3 | 19.6 | 19.1 | 19.3 |
      | MITE µops | 0.8 | 0 | 0.3 | 0.2 | 0 | 0.4 | 10.6 | 11.6 | 11.2 | 12.1 | 12.7 | 13.4 | 19.9 |
      | switch penalty | 2.95 | 0 | 1.25 | 0.5 | 0.1 | 0.3 | 2.4 | 2.3 | 2.2 | 2.2 | 2.8 | 2.5 | 1.1 |

      **Here the µop cache explains it.** The fast pads (1-5) decode everything from the DSB.
      From pad 6 up, 10-20 µops per call come from the legacy decoder (MITE) and cost
      2-2.5 cycles. Pad 0 has almost no MITE µops but pays about 3 cycles of switch penalty.
      This is copy_back's case: the call at 0x69c in the object, the slow 18.5.

      In the glibc binary every pad of the *call* is slow and MITE does not explain it. Moving
      the *callee* does (NOPs at the start of `nvol_memchr_entry_avx2`, Arch, best of 9):

      | pad | 0 | 2 | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 20 | 24 | 28 |
      |---|---|---|---|---|---|---|---|---|---|---|---|---|
      | cycles | 18.0 | 16.6 | 16.7 | 16.9 | 17.4 | 18.0 | 19.0 | 19.5 | 19.2 | 18.4 | 19.9 | 21.2 |
      | MITE µops | 0.8 | 0 | 0 | 0 | 0 | 0 | 0.9 | 0 | 20.0 | 24.0 | 28.4 | 31.9 |
      | switch penalty | 0.1 | 0.1 | 0 | 0 | 0 | 0 | 2.8 | 0 | 0.1 | 0 | 0.9 | 0 |

      (The NOPs run at the entry, so the DSB µops grow with the pad.) Pads 2-6 reach the
      musl binary's fast state (16.8), and from 16 bytes up the callee falls out of the DSB.
      So the µop cache explains the effect in both binaries; in glibc the window that decides
      is the callee's. The fix for the generator would be to place the hot
      dispatch code so that no 32-byte window overflows the DSB (on Skylake, at most 3 ways
      of 6 µops per window). That needs the µop counts per window that
      `encode.py` can give.

    - **A window-aware loop-head pad, tried and rejected (2026-11-22).** Each innermost loop
      (the align, its head label, up to the last back edge) got the pad in 0-31 bytes that
      minimizes (32-byte windows the loop touches, jumps in it that cross or end on a 32-byte
      boundary, a fused `cmp`/`test` counted with its jump). HEAD's pad was kept unless the
      key improved. The rule changed ~350 loops and grew `.text` by 1.2-2.4 %. Full matrix (13
      kernels × 4 sizes × 2 paths, best of 5, sysv NASM in WSL Arch, with an A/A copy of HEAD):

      | variant | geomean cycles | A/A | worst rows | best rows |
      |---|---|---|---|---|
      | smallest pad with the best key (may undo HEAD's 16-alignment) | **+0.99 %** | −0.32 % | count_parity 64/256 B AVX2 +43/+44 %, byteset_not 64 B +20 %, first_non_ascii 64 B +11-12 %, byteset 4 KiB AVX2 +12 % | memrchr 4 KiB AVX2 −18 %, count 64 B AVX2 −18 %, memmem 16 B SSE2 −12 % |
      | only padding added on top of HEAD's pad | **+0.84 %** | −0.37 % | count_parity 64/256 B AVX2 +42 %, byteset 4 KiB AVX2 +16 %, memchr 256 B SSE2 +10 %, first_non_ascii 64/256 B +11 % | count 64 B AVX2 −19 %, byteset 64/256 B AVX2 −14/−12 %, memchr 4 KiB AVX2 −12 % |

      It is the same lottery as the two rejected loop rules (2.3 of the
      [report](benchmarks/2026-11-22-cycle-gaps.md)): each variant wins about as many rows as it
      loses. The worst row is not even the frontend. count_parity 64 B AVX2 is 85 → 122 cycles per
      call, with the same µops issued (175), the same DSB and MITE µops, mispredictions ≈ 0, the
      same machine clears, store-forward blocks and 4K aliasing. What grows is
      `cycle_activity.stalls_mem_any`, 4.0 → 27.7 cycles per call. The kernel's constants are in
      `.rodata`, which did not move. A model that counts windows and boundary jumps cannot see
      that, so the loop rows stay accepted placement (item 25) until a model predicts the slow
      layout before it is measured.

    - **The loop rows are not the frontend.** `harness/asm/frontend.sh` (4 raw events per
      run, asm against GCC and Clang): in memrchr 4 KiB AVX2, byteset 4-64 KiB AVX2, pair
      4-64 KiB AVX2 and memmem 4-64 KiB SSE2, the three builds take every µop from the DSB
      (MITE ≈ 0). With the port events (`EV=cycles,r01a1,...`, `uops_dispatched_port`, and
      `r010e` for `uops_issued.any`), at 4 KiB:
      - **pair AVX2:** the asm sends twice the µops to the load ports (265 + 266 on ports 2
        and 3, against 137 + 138) and issues 2011 µops against 1769. The loop reads each
        block twice, `vpand ymm8, ymm6, [rsi + r8]` and `vmovdqu ymm9, [rsi + r8]`, and
        `NVOL_K3` twice per iteration from memory. Fixed by sharing foldable loads (see Done);
      - **memmem SSE2:** ports and issued µops are the same in the three builds (2428, 2434
        and 2415), and the cycles are not: asm 797-810, Clang 794-798, GCC 660-665. So the
        asm is on par with Clang, and GCC is the outlier. Not mispredictions (1.0 per call in
        all three), not BACLEARS, not the frontend. Both GCC and NVOL take two branches per
        16-byte iteration (`je` over the verification, then the latch). GCC issues both loads
        before the compares, and uses `tzcnt` where NVOL uses `bsf`. Neither explains it.
        The asm hand-edited with both loads first gives 812-823 cycles (unchanged). `tzcnt`
        in every `first_offset` has no measurable gain against a position control (below).
        What makes GCC faster is still open. Narrowed further (2026-11-21):
        - the same instructions (2916 against 2918 per call), the same branches (527: 256
          iterations × 2, so the bench finds no candidate) and the same mispredictions (1.0
          against 1.2), at 841 against 710 cycles: 3.3 cycles per 16-byte iteration against 2.8;
        - not placement alone: NOPs at the function's start (0-28 bytes) give 809-1070 cycles,
          never GCC's 685-710;
        - an idea to beat both: move the candidate loop (`while m != 0`, a loop nested in the
          scan) out of line as a cold region, so that each iteration takes one branch instead
          of two (`je` over the verification, then the latch). Tried in `Lower`'s `While`; it
          broke the allocation of a large function (a 5032-byte frame, refused: no stack
          probes). The new `jmp` back from the region adds blocks that `_regions`/`_split` handle
          badly. Reverted; it needs that fixed first;
      - **`tzcnt` for `bsf`, tried and rejected (2026-11-21).** `bsf` waits on its
        destination's old value, a false dependency that `tzcnt` (`rep bsf`) does not have.
        Emitted in all 627 `first_offset`s, it seemed to give memmem 4 KiB AVX2 −29 % and 256 B
        SSE2 −7 %. The control is the old code generated with a CS prefix (`0x2e`, ignored)
        before each `bsf`: the same length as `tzcnt`, so the same layout (the same function
        addresses), with `bsf`'s execution. Against it, 113 of 120 rows are within ±3 %, the
        other 7 within ±5 % and in functions whose hot path has no `tzcnt`. Every gain was the
        layout: memmem 4 KiB AVX2 559.5 before, 386.8 in the control, 396.6 with `tzcnt`.
      - **memmem 4 KiB AVX2 swings 30 % on position alone** (that control: 559.5 → 386.8
        cycles with every function after the first `bsf` shifted by a few bytes), and the
        committed layout is the slow one.
        - The cause: in the slow layout the packed-pair loop (`9a70-9a8b`) straddles a 32-
          and 64-byte boundary (`vpmovmskb` at line+63, `test; je` in the next line). It issues
          ~117 more µops per call (1418 against 1301, for the same 1258-1261 instructions),
          about one per iteration, with the same mispredictions (0.97 against 0.84), machine
          clears (≈1 per call in both) and MITE (≈0). In the fast layout the loop (`9b20-9b3b`)
          sits inside one 32-byte window.
        - **Tried and rejected: a layout rule.** Functions 32-aligned (so that offsets map to
          windows), plus a short loop (≤ 32 bytes) that would straddle a window moved 16 bytes
          further, still 16-aligned. A control with the functions 32-aligned and the rule off
          splits the two effects:
          - the 32 alignment alone: 13 rows better than −3 %, 33 worse than +3 %. memmem
            4 KiB AVX2 556.9 → 391.1, but `count_parity` 16 B SSE2 +29 % and `byteset_not`
            64 B AVX2 +19 %;
          - the rule on top of it: 17 better, 13 worse; memmem 391.1 → 403.4 (it is not
            what fixes memmem).

          (A first version, the least padding that fits rather than keeping 16-alignment,
          moved every loop head and made byteset AVX2 4 KiB +12.7 %.) Both are draws in the
          same position lottery, not a rule that holds. memmem's loop placement stays open.
        - **Adopted: functions 64-aligned, for stability (2026-11-22).** The aim is not a
          better draw but that a draw stays put: an edit to one function no longer moves any
          other. `encode.FUNC_ALIGN = 64`, in all three x86 printers (the sections 64-aligned
          too). Loop heads keep HEAD's rule, and padding counts from the function's start, so
          every function body is byte-identical to HEAD's; only the start addresses change.
          It grows `.text` 170624 → 176432 bytes (+3.4 %). Measured with 13 ops × 5 sizes ×
          2 paths, best of 5, against an identical copy of HEAD as the noise control:
          - **Before:** HEAD with 7 dead bytes after its first `ret` moved memmem SSE2
            64 KiB +33 % (12433 → 16584), 4 KiB +31 %, 256 B +20 %, count 4 KiB AVX2 +26 %,
            memchr 4 KiB AVX2 −22 %.
          - **After:** an edit absorbed by the padding moves nothing (no other function
            changes address). One that crosses a line shifts every later function by 64.
            That moves no row beyond the noise control, except memchr 4 KiB AVX2
            (108 → 135, with 108 → 116 in the control itself) and first_non_ascii 4 KiB AVX2
            (same spread in the control).
          - **The one-time redraw** against HEAD: geomean −1.09 % (noise −0.12 %), 19 rows
            better than −5 %, 11 worse than +5 %. Better: memchr2 16 B −17/−23 %,
            first_non_ascii 4 KiB SSE2 −17 %, memmem 4 KiB AVX2 −10 %, count_parity
            64-256 B AVX2 −29 %. The worse rows are in the position-loss log above.
          - **Rejected: every loop head 32-aligned as well.** A loop's window would depend
            only on its own function's code after it. But rotated loops are entered by
            falling through, so each entry runs up to 31 NOP bytes, and `.text` grows 8.2 %.
            Geomean −0.64 %, 16 rows worse than +5 %, against 11 for the 64-aligned functions
            alone.
      - **memrchr AVX2:** 5 rounds (best of 7 each): asm 129-147, GCC 123-134, Clang
        110-118. The asm is about +20 % against Clang with fewer instructions (465 against
        495), everything from the DSB. It is a fixed cost per call, not the loop. At 64 KiB the
        asm and Clang are even (2773-2908 against 2776-2887), and at 4 KiB about 28 cycles
        are left. Issuing the four loads off the old pointer before the `lea`, in Clang's
        order, changes nothing (149-150 against 147-153, 3 rounds), so the address chain is
        ruled out. **The cause is the loop exit's misprediction, and the shape decides it.**
        The asm and GCC mispredict once per call (1.0, taking the best run of 7), and Clang
        does not (0.0). Rewritten in Clang's shape (exit test at the top: `cmp; jb` out, the
        body, `test; je` back, `jmp` to the match), the asm also gives 0.01. Three variants
        (3 rounds, cycles):

        | memrchr AVX2 | 128 B | 256 B | 1 KiB | 4 KiB | 64 KiB |
        |---|---|---|---|---|---|
        | NVOL's shape | 16.7-17.1 | 20.1-21.4 | 36.4-39.0 | 146-152 | 2825-2828 |
        | Clang's, near jumps | 24.8 | 27.5-28.4 | 44.0 | 121-131 | 2808-2857 |
        | Clang's, short jumps, no repeated entry check | 20.0-20.4 | 23.2-23.4 | 37.2-38.1 | 125-129 | 2832-2916 |
        | Clang | 18.0-18.2 | 21.0-21.3 | 38.9-40.0 | 117-128 | 2480-2826 |

        No shape wins everywhere. Clang's removes the misprediction once the loop runs ~31
        times (4 KiB: −14 %), but costs ~3 cycles when it runs once or twice (128 B: +18 %).
        Clang itself also loses to NVOL there. Under the rule (a worse row rejects), the swap
        is not taken. Tried next (maintainer's go-ahead): both loops in the kernel IR, chosen by
        length (Clang's shape from 24 iterations of the unrolled loop, x86 only). Rejected:
        - the IR is shared, so the C gets both loops too, and **Clang compiles it worse:
          memrchr 4 KiB AVX2 +22.5 %** (123.7 → 151.5). GCC is within noise;
        - the asm gains where expected (4 KiB AVX2 −12.3 %, SSE2 −8…−9 % from 1.5 KiB, 64 KiB
          −1…−2 %). But on AVX2, 24 iterations (3 KiB) still loses (+8.5 %), and the gain
          starts at 32. SSE2 gains from 16. So the threshold is not one count of iterations;
        - rows with the same instruction count swing ±6…18 % either way (16 B and 64 B), which
          is layout. Rows near the threshold cannot be judged without a position control.
        Done as an asm-only loop attribute, `While.exit_first` (see Done), accepted with a
        recorded trade-off: −12…−18 % at 4 KiB AVX2, and about 3 % real cost at 256-512 B AVX2.
        SSE2 gains nothing from the shape. Measured since (2026-11-21):
        - **SSE2 has no gap up to 4 KiB:** 1 KiB asm 84.0, GCC 81.7, Clang 85.7; 4 KiB asm
          284.6, GCC 285.3, Clang 302.5. The gap is at 16-64 KiB, in both paths: 64 KiB SSE2
          asm 5607-5710 against GCC 4796-4925, and 16 KiB AVX2 504-525 against 445-468, with
          the same instructions (19512 against 19520 at 64 KiB);
        - not memory: the same L1 replacements (1029 per call = 64 KiB / 64), L2 demand reads
          (768 against 782) and L2 prefetches (1231 against 1125). The asm has 3× the
          RS-full stalls (`resource_stalls.rs`, r04a2: 1044 against 365 cycles per call in
          SSE2, 1096 against 823 in AVX2); store buffer and ROB are not full;
        - ruled out by hand-edited asm (3 rounds): the four loads in descending order (5572-
          5651, unchanged), and GCC's operand form (`movdqa xN, xV; pcmpeqb xN, [m]`, the
          load folded: 6062-6101 and 1364 RS-full stalls, worse). Still open.

    The JCC erratum, alignment (16, 32 or 64) and the order of the loads are already ruled
    out. The asm serves as the control: it is the same kernel without a compiler.
26. ~~1.4: "one memchr per line"~~: measured with counters (see Done).
27. ~~1.2a: Teddy over short haystacks~~ **(closed 2026-11-22, [report](benchmarks/2026-11-22-cycle-gaps.md#4-items-27-28-29-and-32)).** Measured with counters ([report](benchmarks/2026-11-21-rust-counters.md)):
    - ~~at 16 B, NVOL is 2× to 40× slower than aho-corasick~~: `nvol_teddy_slow` is now
      aho-corasick's Rabin-Karp (see Done). At 8-18 B it is on par in cycles (−20…+7 %), and
      it is equal or below in instructions in all 24 rows;
    - from 64 B up, NVOL is ahead or on par: +6.9…+27.2 % at 64 B (the −6…+27 % of
      `tedbench` was wall-clock noise), −5.0…+11.6 % from 256 B to 64 KiB. In instructions,
      NVOL is below aho in every row from 64 B up, so the Teddy gap in item 17 is the asm's
      and not the Rust's.
28. ~~1.6: memchr with 1-15 bytes~~ **(closed 2026-11-22: the SWAR kernel, below; [report](benchmarks/2026-11-22-cycle-gaps.md#4-items-27-28-29-and-32)).** Measured with counters ([report](benchmarks/2026-11-21-rust-counters.md)): NVOL has 4 fewer instructions
    per call (both scan byte by byte, 5 instructions per byte), but from 3 B up it takes 1-2.5
    more cycles: +4…+19 %, the same in 3 rounds.
    - **Cause: the JCC erratum, in LLVM's layout of this binary.** The byte loop is the same
      as the crate's (`cmp %dil,(%rax); je; inc; cmp; jne`). But in `nvol_memchr_entry_avx2`
      the loop exit `jmp` sits at 0x1c07d-0x1c082 and crosses a 32-byte boundary, so that
      window is not cached in the DSB: 2-5 MITE µops and 0.5-1.1 cycles of switch penalty per
      call, against 0 for the crate. There are no mispredictions. Built with `RUSTFLAGS="-C
      llvm-args=-x86-branches-within-32B-boundaries"`, MITE drops to 0, and NVOL comes out
      ahead at 3, 8, 12 and 15 B (11.0, 16.0, 20.1 and 23.1 cycles, against 11.5, 16.6, 20.6
      and 23.6).
    - Still open: 5 B gives 17.1 against 14.9 in both builds, with no MITE and no
      mispredictions. It is part of a curve that is not monotonic in the size (JCC-safe build,
      best of 7): NVOL 16.0 / 17.1 / 14.1 cycles at 4 / 5 / 6 B, against the crate's 12.5 / 14.9
      / 14.5, with fewer µops issued (45 / 48 / 51 against 48 / 51 / 54), no recovery cycles
      and no resource stalls. A byte loop that gets faster with one more byte is not its
      work; the bench's call or the layout. The counters available do not split it further.
    - The layout belongs to the user's build (a rustc flag), not to the generated code: it
      goes to the toolchain log (item 21). Port memchr's SWAR for the path without SIMD.
    - **Closed by the SWAR kernel (2026-11-22).** `find_scalar`, the dispatch's path under 16
      bytes and the path without SIMD, is now memchr's word-at-a-time search (`arch/all`)
      with the short sizes in loads instead of loops. It covers 1-3 bytes one by one (1-4 for
      three needles), 4-7 bytes in two overlapping u32 loads and 8-16 bytes in two overlapping
      u64 loads. Longer haystacks take one aligned u64 per iteration plus an overlapping last
      load. The forward search uses `(x - 0x01..) & !x & 0x80..`, whose lowest bit is exact;
      the reverse uses the exact form `!(((x & 0x7F..) + 0x7F..) | x | 0x7F..)`. The masks
      shared by the needles are applied once.
      - **asm** (`harness/asm/bench.c`, sysv NASM, best of 7, 1-16 B × 6 functions, with an A/A
        copy): geomean **−22.3 %** of cycles over the 64 rows. Every row from 6-7 B up drops,
        by −8…−65 % (memchr 15 B 30.8 → 17.6, memchr2 15 B 57.7 → 20.2, memchr3 15 B 61.5 →
        29.1, memrchr 15 B 26.5 → 17.8).
      - **Rust against the crate** (`smallcount`, no JCC flag): NVOL is ahead at 1-2 B and at
        every size from 4 B up. 4-6 B, the open curve above, is now 12.0 against 12.5 / 14.3 /
        14.6 (HEAD 13.6 / 17.1 / 16.2); 15 B is 14.1 against 23.6.
      - **Trade-offs recorded:**
        - memchr3 1 B, +1.5 cycles (11.3 → 12.9). With three needles the u64 check holds 10
          values, one more than the caller-saved registers, so the function pushes rbx/rbp, and
          the 1-byte path pays for it. Re-reading the word per needle (the lowering's CSE
          merges it back) and recomputing `len` from the pointers did not remove it.
        - memchr / memrchr 4-5 B, +0.5-0.8 cycles in the asm (15.0 → 15.5-15.8). The word path
          costs about the same as 4-5 byte iterations there, while in Rust the same threshold
          gives −13…−30 %.
      - **Placement, logged in item 25:** memchr2 16 B AVX2 (control) and Rust 3 B (same
        instructions).
      - **The short path's shape depends on the needle count, by measurement.** The kernel is
        inlined into each ISA entry, where the extra size test moved memchr2's byte loop across
        a 64-byte line (2 B: +16.5 %), so two needles use straight-line byte checks. For one
        needle the straight-line block overflows a µop-cache window instead (memchr 2 B: +52 %,
        1.5 cycles of DSB-to-MITE switch per call), so one and three needles keep the loop.
      - **Tests:** `test_swar_scalar_kernels` (interpreter) runs the six kernels at every length
        0-80 and alignment 0-7, with bytes that make SWAR's borrow mark a false byte. Red
        checks: the inexact mark in the reverse kernel fails 3 of the 6 tests, and dropping the
        forward tail load fails 3.
29. ~~1.5: `first_non_ascii` against `bstr`~~ **(closed 2026-11-22, [report](benchmarks/2026-11-22-cycle-gaps.md#4-items-27-28-29-and-32); the "none" semantics stay the maintainer's decision).** Measured with counters ([report](benchmarks/2026-11-21-rust-counters.md)): −20 % cycles at
    256 B, −43 % from 4 KiB, on par at 64 B, but **+2 cycles at 16 B** (11.0 against 9.0, 3
    rounds), to be closed.
    - **Cause: the call.** bstr compiles `first_non_ascii_byte` with static SSE2 and inlines it
      into the caller (the binary has no symbol for it). NVOL goes through its runtime
      dispatch: an indirect call through `nvol_first_non_ascii_raw::FN`, then `vzeroupper` in
      the AVX2 entry. The work is the same (one 16-byte load and `pmovmskb`). NVOL issues 37
      µops against 34, with no MITE and no mispredictions. A fix would be an inline SSE2 path
      in the wrappers for haystacks shorter than 32 B, before the dispatch. Done for Rust,
      accepted with a trade-off (see Done).
    - The semantics of "none": bstr's public `find_non_ascii_byte` returns `None` when every
      byte is ASCII, the same as NVOL. Only its internal `ascii::first_non_ascii_byte` returns
      `len`. The wrappers therefore already match the public API; the maintainer decides
      whether anything should change.
30. ~~1.10: ripgrep end to end on Linux~~ (see Done). ~~The whole-file Teddy residual~~
    (`Moriarty|Lestrade|Mycroft|Hudson`: +0.54…+0.65 % cycles over the process, 3 rounds, with
    2.8 % fewer instructions) is not in the SIMD. A `perf record` over 5 runs per build (a
    single run attributed the page faults differently in each binary) gives aho-corasick's
    `SlimAVX2<4>::find` 80.05 % of 923.6 M sampled cycles (≈ 739 M), against NVOL's
    `nvol_teddy_slim_avx2_4` at 89.95 % of 806.7 M (≈ 726 M): **NVOL's kernel takes ≈ 1.8 %
    fewer cycles**. The process-level difference is elsewhere in rg
    ([report](benchmarks/2026-11-21-ripgrep-linux.md)).
31. ~~1.7a and 2.1c under QEMU~~: `bench`, `membench` and `tedbench` ran emulated ([report](benchmarks/2026-11-21-a64-qemu.md)).
    What remains:
    - `Finder::find 3B frequent "the"` is −5.0…−7.8 % at every size, a match at the start:
      the call and the prefilter setup;
    - Odin on aarch64 needs an `odin` that targets `linux_arm64` in WSL;
    - real hardware (1.7a, 2.12).
32. **AU21.** ugrep `-c zq` (2-byte memmem) **(measured, residual recorded: [report](benchmarks/2026-11-22-cycle-gaps.md#4-items-27-28-29-and-32)).** Measured with counters
    (`harness/ugrep-e2e/counters.sh`, [report](benchmarks/2026-11-21-rust-counters.md)): the whole process gives +0.40, +0.80 and
    +0.68 % cycles in 3 rounds, with 0.2 % fewer instructions. The other queries are within
    ±0.65 %. The +2.8 % of the wall clock was mostly noise.
    - Per function (`perf record`, 5 runs of `-c zq` over 64 MiB): the process is dominated by
      the kernel's copy in `read()` (`rep_movs_alternative`, 34-37 %). The search itself is
      stock's `simd_advance_chars_avx2<2>`, 16.3 % of 42.7 M cycles (≈ 7.0 M), against
      NVOL's `nvol_memmem_find_entry_avx2`, 20.7 % of 39.4 M (≈ 8.2 M). That is about +17 % in
      the kernel for a 2-byte needle, diluted to +0.6 % over the process. ugrep's `chars<2>`
      compares both bytes at fixed offsets. NVOL's packed pair takes the rare-byte offsets
      from the Finder and verifies each candidate.
    - **The 2-byte kernel (see Done):** in NVOL's own asm the 2-byte path is now 14-21 %
      faster (SSE2), but it is asm-only. In C, GCC (which builds ugrep's header) already
      schedules the general loop well, and next to it Clang compiled both worse. So ugrep's
      own row is unchanged by it, and the ugrep residual stays open: GCC's C of the general
      kernel against ugrep's inline loop.

### Phase 6. simdjson (1.17)

Items 35 to 37 and what is done of 37b were joined with phase C on 2026-12-23. In the join:
`vmadd16` became phase O's `vmaddwd` (the same pmaddwd), `share_slots` is phase C's (by live
segments; the branch had its own), and `cpu_avx2_pclmul` became `cpu_avx2_pclmul_bmi1`. The
assembler's rematerialized constants also shorten 32 kernels of the other families, by up to 17
instructions, and lengthen three by at most two.

simdjson processes the input in 64-byte blocks, with guaranteed padding, and turns them into
64-bit masks ([inventory](SIMDJSON_SIMD_INVENTORY.md)). NVOL today searches for "the first
one": no simdjson routine can be replaced with what it generates. A new family is needed, from
block to mask. Each step ships in every backend (C, C++, Rust, Odin, Python and asm) with its
test against the interpreter.

**Analysis (2026-11-22, simdjson 5.2.0, the current release).** The inventory was checked
against the per-architecture layer the generic code calls (`include/simdjson/haswell/`:
`simd.h`, `bitmask.h`, `bitmanipulation.h`, `numberparsing_defs.h`,
`stringparsing_defs.h`) and against `src/generic/stage1` and `stage2`. Its section "What the
generic code needs from each architecture" lists every operation, with what NVOL has.
Two consequences for the design:

- **The block contract.** simdjson reads whole 64-byte blocks past the end of the document
  because it guarantees `SIMDJSON_PADDING`. NVOL's kernels read only their bytes. The block
  kernels therefore take a pointer to 64 readable bytes, a precondition like the vector
  kernels' `end - start >= V`, and the caller (simdjson's `buf_block_reader`) copies the
  last partial block into a padded buffer, as it already does.
- **State across blocks.** The string scanner carries `prev_in_string` and the escape scanner
  `next_is_escaped` from one block to the next. A block kernel reads and writes that state
  through an `MPTR`, the way `nvol_memmem_init` writes its `Finder`.

**One branch per kind of feature** (the maintainer's rule: phase 6 is developed on
`feat/<kind>` branches, merged to `main` with the maintainer's approval). In dependency order:

33. **`feat/ir-mask64`: the IR for 64-bit blocks and masks.** Everything else builds on it.
    *(Done on the branch, 2026-11-22; merged with 35, the first kernels that use it.)* One
    commit each, in every backend and in the asm, with its case in `test_prims` and
    `test_asm` (x86 and NEON under QEMU) and a seeded bug that fails it:
    - `vxor`, `vandnot` (`a & ~b`, as `bit_andnot`); on integers `xor` exists, and `andnot`
      is `a & (b ^ ~0)`;
    - `bmask64x2` (two AVX2 vectors) and `bmask64x4` (four SSE or NEON vectors): the `u64`
      mask of a 64-byte block, for 0x00/0xFF lanes;
    - `popcnt64`; the sign smear is `0 - (x >> 63)` and `blsr` is `x & (x - 1)`, both
      already expressible;
    - `Store32`, for the index list of 35; several masks per call go out through `Store64`
      over an `MPTR`, which exists;
    - `vsubs8`, the saturating `u8` subtraction behind `gt_bits` and `saturating_sub`.

    Not added, because the generic code does not call them (checked in `src/generic` and
    `include/simdjson/generic`, 5.2.0): `simd8<int8_t>` (signed compare, `max`, `min`), the
    saturating addition, `max_val`/`min_val` and `shl<N>`. `shr<4>` is NVOL's `vnib_hi`, and
    `prev<1..3>` is `shin1-3(input, prev_input)`, which on AVX2 crosses the 128-bit lanes
    with the same `vperm2i128` + `vpalignr` as simdjson's haswell `prev<N>`.
    The Rust and Odin lowerings of these primitives are compiled (rustc, odin check, x86_64
    and aarch64) but not run until a kernel uses them (2.3).
34. **`feat/clmul`: carry-less multiplication.** *(Done on the branch, 2026-11-23; merged with
    35, which calls it.)* One commit each, with its tests and a seeded bug that fails them:
    - the runtime check `cpu_avx2_pclmul`, the single dispatch condition of the AVX2 JSON
      kernels (the AVX2 targets of C, Rust and Odin gain `pclmul`);
    - the primitive `prefix_xor64`, in AVX2 functions only: `vpclmulqdq` against all ones, as
      simdjson's haswell `prefix_xor`;
    - `nvol.isa.prefix_xor`, which emits `prefix_xor64` where the ISA has it and otherwise
      the six let-bound shift/`xor` steps of simdjson's arm64 and fallback kernels.

    Not added: `pmull` on aarch64, because simdjson's arm64 `prefix_xor` uses the shift/`xor`
    steps too, and a PCLMUL path for the SSE ISAs, because every AVX2 CPU has PCLMULQDQ and
    the SSE functions only run on CPUs without AVX2. The Rust and Odin lowerings are compiled
    (rustc, odin check, x86_64 and aarch64) but not run until a kernel uses them (2.3).
35. **`feat/json-stage1`: the 64-byte block kernels**, which cover most of simdjson's SIMD
    work. *(Done on the branch, 2026-11-23: `nvol_json_index_raw` runs the whole loop, with
    the masks of AVX2 (with PCLMULQDQ and BMI1), SSSE3, NEON and a scalar fallback, the
    indexer unrolled as `bit_indexer::write`, each block written while the next is scanned, and
    two blocks per iteration as `step<128>`; an audit of the citm gap added the escape-scanner
    shortcut, the per-block mask order and IR branch hints. Against simdjson's own stage 1:
    −6.7 % cycles on citm_catalog, −16.4 % on twitter, with simdjson also validating UTF-8
    ([report](benchmarks/2026-11-23-json-stage1-wsl.md)); the like-for-like verdict comes
    after 36. Open: the C library's scalar path is not reached by `tests/test_json.py`, because
    the test hook cannot hide SSSE3 (`nvol check` and `test_asm` call it directly); the SSSE3,
    NEON, Rust, Odin and asm builds are not measured.)* They go out as one kernel that runs the whole stage 1 loop, with the scanners as
    inlined IR helpers; one public function per scanner and block was set aside because of
    its call per 64 bytes ([the stage 1 API](SIMDJSON_SIMD_INVENTORY.md#the-stage-1-api)):
    - `classify`: the masks of whitespace and of `{}[]:,`, one `pshufb` + `cmpeq` per class,
      with simdjson's `| 0x20` that merges `[` with `{` (NVOL's *unique-nibble* byteset already
      has the single-`pshufb` search, for "first byte");
    - the masks of `"` and `\`;
    - the escape scanner (which `"` are escaped: shifts, `and`/`or`/`andnot`, additions);
    - the string scanner: `prefix_xor` of the unescaped quotes, carried across blocks;
    - the structural indexer: the mask to a list of `u32` positions (`popcnt64`, then
      `tzcnt` and `blsr` unrolled, as `write_indexes` does).
36. **`feat/utf8-validation`: UTF-8 validation** (1.13), the Keiser–Lemire lookup *(done on the
    branch, 2026-11-23, but for the asm counters after the spill-slot change: `nvol_utf8_valid`
    (AVX2, SSSE3, NEON, scalar) and the same check inside `nvol_json_index_raw`, both checked
    against Python's strict decoder. Against simdjson 5.2.0 with both validating: stage 1
    citm_catalog −0.4 %, twitter −0.2 %, a multibyte-text MB +0.8 %; the validator −0.4 %,
    −9.5 %, −1.2 % against `validate_utf8`. On the way: the `vtail3` primitive, IR branch hints,
    and spill slots shared in NVOL's assembler (the integrated kernel asked for a 12 KB frame))*
    (`utf8_lookup4_algorithm`: `prev<1..3>`, three `lookup_16`, `shr<4>`, saturating
    subtraction, and `any_bits_set_anywhere`, which is `!is_zero`). simdjson needs it, and ugrep's `isutf8` too.
37. **Stage 2**, in two branches:
    - **`feat/json-numbers`:** `parse_eight_digits_unrolled` (`pmaddubsw`, `pmaddwd`,
      `packusdw` on 128 bits) *(done on the branch, 2026-11-24: `nvol_parse_eight_digits`
      (SSE4.1 sequence, SWAR) and `nvol_is_eight_digits`. Against simdjson 5.2.0, inlined
      into the same loop: the same cycles in its haswell and fallback targets, −3.3 % in
      westmere, where its 16-byte load splits a cache line once in eight numbers and NVOL's
      8-byte load never does;
      [benchmark](benchmarks/2026-11-24-json-numbers-wsl.md))*;
    - **`feat/json-stage2-strings`:** `copy_and_find` (copy 32 bytes and give the masks of `\`
      and `"`), a variant of `nvol_copy_until_byteset`, and the block's `is_ascii` *(done on the
      branch, 2026-11-24: `nvol_json_copy_and_find` (AVX2, SSE2, NEON), at parity with
      simdjson's haswell and westmere routines once `bmask64x4`'s C lowering took simdjson's
      casts; the block's `is_ascii` is only called by the UTF-8 checker, which is item 36's
      ASCII path, so it needs no kernel of its own;
      [benchmark](benchmarks/2026-11-24-json-strings-wsl.md))*.
37b. ~~**`feat/json-stage1-sse`: the rest of stage 1**~~ **(closed 2026-12-23)**, found while measuring 37. The SSE stage 1
    had never been compared with simdjson's westmere. Against it (best of 15, cycles per pass):
    twitter 807k against 610k (+32 %), citm_catalog 1705k against 1432k (+19 %), with 6x the
    branch misses on twitter. NVOL's SSE kernel targets SSSE3, simdjson's westmere SSE4.2 +
    PCLMULQDQ + POPCNT, and it shows:
    - the indexer's `tzcnt64` without BMI1 is `x ? ctz : 64`, a branch per slot (93 `je`, 84
      `jmp` in the kernel, against 4 and 12 in the AVX2 one); simdjson's `trailing_zeroes` is
      a bare `ctz`, whose value at 0 lands in a slot past the count;
    - `popcnt64` is a software count, and `prefix_xor` the six shift/`xor` steps.

    To do: a westmere-class kernel (SSE4.2, PCLMULQDQ, POPCNT) dispatched before the SSSE3
    one, an indexer without the branch, then the SSE rows measured against westmere. Also the
    other opens of 35: the scalar path of the C library is not reached by
    `tests/test_json.py`, and the NEON, Rust, Odin and asm builds of stage 1 are not measured.

    *In progress on `feat/json-stage1-sse`, merged 2026-12-23 and paused 2026-11-24 for grepper (the maintainer's
    call).* Done, one commit each:
    - `nvol_tzcnt64` is bsf + cmovz without BMI1: SSSE3 stage 1 −12 % on twitter, branch
      misses 6x down to simdjson's;
    - `nvol_json_index_sse42` (POPCNT), then with the `pclmul` feature and `cpu_sse42_pclmul`;
    - `ctz64_lax` for the indexer's slots. SSE4.2 stage 1 against westmere: −2.9 % on
      twitter, −2.0 % on citm_catalog;
    - the test hook's 3 forces the scalar paths (test_json reaches them);
    - simdjson's kernels in the parity benchmarks (C, C++, Rust, Odin, asm);
    - the x86 assembler: spilled constants rematerialized, then `blsr` in BMI1 functions.
      The asm json kernel against gcc went from −53 % (AVX2, 4 KB) to about −23 %.

    Rejected: one block per iteration on the SSE kernels, as simdjson's westmere
    (+3.8 % on twitter).

    Closed on 2026-12-23 ([report](benchmarks/2026-12-23-simdjson-wsl.md)):
    - **the asm:** `add` for a two-part `lea` where the flags are dead, the indexer's steps no longer
      taken for a rare arm, the `vperm2i128` of UTF-8's shifts shared, `andn`, `sar`, and lea + and for
      `x & (x - 1)`: 4 KiB from 5937 to 4419 cycles on AVX2 (GCC's C +4 %), 11559 to 8635 on SSE4.2.
      The +1.5 % that lea + and had shown with one block did not come back (194 cycles before and
      after);
    - **the other languages:** measured against simdjson built by the same compiler, not only
      against the asm, which hid that Clang's C was 13 to 20 % behind it (T23, T24, T25). C, Rust and
      Odin are now under simdjson's cycles (Rust on AVX2; its SSE path was not measured); PARITY P12-P18 has each deviation;
    - **NEON:** simdjson's reversed-bits indexer, and its arm64 implementation on NVOL under QEMU;
    - **the scalar path** and the Rust, Odin and asm builds, measured or tested as listed there.
38. ~~**`feat/simdjson-e2e`: integration and measurement.**~~ **(closed 2026-12-23: `harness/simdjson-e2e`,
    [report](benchmarks/2026-12-23-simdjson-wsl.md))**
    - a patch to simdjson, like the one for rapidjson: its generic code calls NVOL's kernels
      instead of its own;
    - the e2e with its tests, `jsonexamples` and the rapidjson corpus;
    - the end-to-end comparison against its haswell, westmere and fallback implementations,
      with counters (arm64 under QEMU, labelled emulated).

**Left out of phase 6**, with the reason:
- the minifier's `compress` (the `thintable_epi8` and `pshufb_combine_table` tables): it is
  not on the parser's path;
- `full_multiplication` (64×64→128 bits, for the floating-point numbers): scalar
  arithmetic, not SIMD;
- icelake (AVX-512): the i5-7400 does not have it; it goes with item 45, under Intel SDE.

### Extra after phase 6: two Odin bugs, audited by building the algorithm

The maintainer's other agent found two bugs in Odin's `core:crypto` (listed in
`LowLevel-Katas-n6/N6-portmaster/BUGS.md`). Each is audited after NVOL has its own
implementation of the same family, checked against an independent oracle, so that a report
upstream rests on evidence and the research stays in NVOL. Nothing goes upstream without the
maintainer's OK.

- **A. `feat/chacha20`: ChaCha20** (RFC 8439 and its test vectors as the oracle): scalar, SSE2,
  AVX2 and NEON, 4 or 8 blocks in parallel; rotations by 16 and 8 as byte shuffles, by 12 and 7
  as shift and or. Then Odin's AVX2 ChaCha20 against both.
- **B. `feat/p384-field`: P-384 field arithmetic**: multiprecision multiply, reduction, and the
  square root as x^((p+1)/4) (p ≡ 3 mod 4), with Python's integers as the oracle; likely new
  primitives (64×64→128 multiply, add with carry). Then Odin's P-384 square root against both.

### Phase C. SIMD cryptography (libsodium, intel-ipsec-mb, BLAKE3)

**Closed 2026-12-23** ([report](benchmarks/2026-12-23-crypto-i5-7400-wsl.md)): every "but for the
measurement" and "Open: the measurement" below is done there, and what stays under its reference
is item 55. ARM is still unmeasured (no hardware).

Added 2026-11-28 by the maintainer, after grepper's features. The maintainer and their lead need
encryption for connections in two parallel projects: ChaCha20-Poly1305 and AES-GCM above all.
Odin's AVX2 ChaCha20 bug (odin-lang/Odin#7780; extra A below) keeps one of them on a
`.Simd128` workaround until an independent SIMD implementation exists. The bar is the usual one:
each kernel equal to or better than the best of the three references on this machine (i5-7400:
AES-NI, PCLMULQDQ, AVX2; no VAES, VPCLMULQDQ, SHA-NI or AVX-512), in every backend at once.
One `feat/<kind>` branch per kind, merged with the maintainer's approval. This phase absorbs
extra A.

NVOL today has one byte-typed `VEC`; no u32 lane add, no u32/u64 shifts or rotates, no
`pshufd`/`vperm2i128` with an immediate, no `pmuludq`, no AES-NI or ARMv8 crypto, no general
`pclmulqdq` (the encoder knows it; only `prefix_xor64` uses it), no scalar 64x64->128 multiply,
add-with-carry, guaranteed rotate or bswap, and no notion of constant time. So the phase is
mostly new primitives, in the current style (each primitive names its lane width).

- **C0. References and inventory** (docs, on `main`). **Done 2026-11-29:**
  [the inventory](CRYPTO_SIMD_INVENTORY.md), the references built and measured by `harness/crypto-e2e/`.
  It found: phase C needs `vxor`/`vandnot` from the unmerged `feat/ir-mask64` (and `feat/clmul`
  for `pclmulqdq`); no reference has AES-XTS (C7 needs another bar); no reference has an AVX2
  Poly1305 that runs here; neither library stitches ChaCha20-Poly1305 on AVX2. **The
  maintainer's decision (2026-11-29):** the phase C branches start from `feat/clmul` (which holds
  `feat/ir-mask64`), with `main` merged in for these docs; they wait on its merge. The plan was: libsodium, intel-ipsec-mb and BLAKE3
  cloned at their latest release tags into `Research-LLOG/crypto-ref/`;
  `docs/CRYPTO_SIMD_INVENTORY.md` in the format of the simdjson one (every SIMD implementation,
  which is fastest here, operation | reference | NVOL | item); AVX-512 and VAES paths listed as
  beyond this hardware (item 45, SDE); licenses (ISC, BSD-3, CC0/Apache-2.0) for
  `THIRD_PARTY_NOTICES.md`.
- **C1. `feat/crypto-ct`. Done 2026-11-30** (on the branch, waiting for its merge):
  - the oracles, pure Python in `nvol/oracle_crypto.py` from the specifications: ChaCha20, Poly1305
    and the RFC 8439 AEAD, XChaCha20 (the draft), AES with CTR and GCM (FIPS 197, SP 800-38A/D),
    XTS-AES (IEEE 1619), AEGIS-128L and AEGIS-256 (draft 18), BLAKE3 (keyed, derive_key, XOF);
    each with its document's vectors in `tests/data/crypto/` (NIST CAVP for AES, GCM and XTS,
    BLAKE3's `test_vectors.json`) and C2SP Wycheproof (the AEADs, ChaCha20, XTS);
  - the differential against the references (`harness/crypto-e2e/oracle-diff.sh`, built in
    WSL): libsodium, intel-ipsec-mb (GCM 128/192/256 with any IV length) and BLAKE3, random
    lengths around every block edge, 9600/9600 equal at 300 cases; it alone catches an
    XChaCha20 subkey taken from the wrong nonce half, which every vector passes;
  - the rules, `docs/CRYPTO_API.md`: secrets and public values, tags compared with the new
    `nvol_ct_eq`, no plaintext from a failed open, key state in the caller's buffers wiped with
    `nvol_wipe`, no nonce generation (each specification's random-nonce limit);
  - constant time in three layers, each with a seeded early exit in `nvol_ct_eq` as its red
    check: the IR (`nvol/ctcheck.py`) and NVOL's machine code for System V, Win64 and AAPCS64
    (`nvol/asm/ctcheck.py`), both in `python -m nvol check`; valgrind memcheck on 11 x86-64
    builds of every language (`harness/ct/`, the verify step `ct`, WSL archlinux). aarch64 is
    not run under valgrind (no valgrind under QEMU's user mode); the second layer covers it.
- **C1b. The ChaCha family's oracles. Done 2026-11-30** (2ce2c3e, ac5c0d2, on `feat/crypto-ct`:
  the oracles with 1106 document vectors, and 15000/15000 equal against libsodium, BLAKE2's SSE
  code, RustCrypto's chacha20 and rand_chacha). Added 2026-11-30 by the
  maintainer: "ChaCha20 and its family, even for other uses"). The family, as read here: the
  same core at 8 and 12 rounds (ChaCha8 and ChaCha12, the random-number generators of Rust's
  `rand_chacha` and Go's `ChaCha8Rand`); its parent Salsa20 (20, 12 and 8 rounds), HSalsa20 and
  XSalsa20, with XSalsa20-Poly1305 (NaCl's `secretbox`); ChaCha20 as a deterministic random
  stream (libsodium's `randombytes_buf_deterministic`); and the hashes built on ChaCha's
  quarter round, BLAKE2b and BLAKE2s (keyed too; BLAKE3 is C9). Oracles in
  `nvol/oracle_crypto.py` from the specifications (Salsa20's, the NaCl paper for HSalsa20 and
  XSalsa20, RFC 7693 for BLAKE2), vectors (draft-strombergson-chacha-test-vectors for 8 and 12
  rounds, eSTREAM's for Salsa20, the NaCl paper's, BLAKE2's `blake2-kat.json`), and the
  differential against libsodium (Salsa20, XSalsa20, `secretbox`, BLAKE2b, the deterministic
  stream), RustCrypto's `chacha20` (8 and 12 rounds) and BLAKE2's reference (BLAKE2s).
- **C2. `feat/ir-lanes32`. Done 2026-11-30** (b2e8b75, from `feat/crypto-ct`): `nvol/lanes.py`
  generates every family for all of its immediates (shifts, rotations, byte shifts, `vshuf32`,
  `vperm128`, unpacks, `vadd32`, `vmuludq`, `vsplat32`, `vconst32x4/x8`; scalar rotations,
  `bswap32/64`, `mulhi64`) in every language and NVOL's assembly, tested in C, asm (three
  syntaxes, System V, NEON under QEMU) and the asm ct check, and run by hand in NEON C, Rust and
  Odin. Left out: `adc64` (C4 decides its form: the IR has no two-result primitive) and
  `vbswap128` (`vshuffle` with a constant). The plan was: `vadd32`, `vadd64`, `vrotl32` (any amount: 16, 12, 8, 7 for
  ChaCha, 7, 9, 13, 18 for Salsa20, 16, 12, 8, 7 right for BLAKE2s), `vrotr64` (32, 24, 16, 63
  for BLAKE2b), u64 and byte shifts, `vpshufd`, `vperm2i128`, 32/64-bit unpacks, `vsplat32`,
  `vconst32`, `vmuludq`, `vbswap128`; scalar `rotl32/rotr32/rotl64/rotr64`, `mul64x64_128`,
  `adc64`, `bswap32/64`.
- **C3. `feat/chacha20`** (extra A): ChaCha20 (IETF and original nonces), HChaCha20, XChaCha20,
  ChaCha8 and ChaCha12 (the rounds a parameter of the same kernels), the deterministic stream;
  scalar, SSSE3 4 blocks, AVX2 8 blocks, NEON; then Odin's simd128 and simd256 against NVOL and
  RFC 8439 under `-debug`, `-o:none` and `-o:speed` (#7780 is already reported upstream).
  **Done 2026-12-01** (correct and audited 2026-11-30; on `feat/chacha20`, from
  `feat/ir-lanes32`, merged to main): Clang, C++ (clang++) and Odin at the bar at every size;
  Rust at it to 1 KiB and 1-3% under at 16 KiB-1 MiB (its loop is Clang's, 134 instructions,
  4 stack operations: run-to-run spread); GCC, MSVC and the asm under it by their measured
  causes below (C3x).
  - c147718: the family in every language and NVOL's assembly (SSE2, SSSE3 and NEON 4 blocks,
    AVX2 8), constant time in the three layers, tested against the oracle on every backend and
    forced path; spill slots now shared in the register allocator.
  - a74a3ab, measured (MB/s, 64 B / 1 KiB / 16 KiB / 1 MiB): the C 409/2447/2668/2374 against
    libsodium 493/2258/2455/2457 and ipsec-mb 423/2347/2691/2694; NVOL's assembly
    310/1348/1396/1328.
  - c756574, the Odin audit (`docs/AUDIT_ODIN_CHACHA20.md`): Simd256 crashes on dev-2026-10 at
    `-debug` and `-o:none`, as #7780 says; on dev-2026-11 (`9a69916`) all three implementations
    agree with NVOL at every level, so the maintainer's `.Simd128` workaround can go.
  - bd11053, c09082c, c6910f4, every language: the Odin package asks cpuid/xgetbv itself (linked
    into C, Odin's startup never filled `core:sys/info` and every dispatcher took SSE2); ChaCha
    tested in the Odin (four hooks), Rust and C++ harnesses; `bench-langs.sh` (WSL: C gcc/clang,
    C++ g++/clang++, Rust, Odin, NASM, GNU as) and `bench-win.sh` (MASM, NASM, GNU as, gcc,
    MSVC).
  - 9cdf34b, 5e0219c, the asm's half speed was the allocator: spill by density (weight over
    live length) and drop vector slot reloads a register still holds. Rounds loops 100-296 ->
    16 stack operations (`tests/test_spills.py` bounds them); the asm went from ~1400 to ~2600
    MB/s at 16 KiB.
  - Measured 2026-12-01 (WSL, `REPEAT=3`, best of 3, machine mostly idle; the references one
    run each), ChaCha20 MB/s, 64 B / 1 KiB / 16 KiB / 1 MiB:
    libsodium 508/2384/2580/2532, ipsec-mb 434/2402/2872/2763;
    c-gcc 433/2595/2764/2763, c-clang 428/2525/2806/2811, cpp-g++ 442/2575/2763/2683,
    cpp-clang++ 421/2579/2721/2777, rust 430/2424/2577/2529, odin 437/2308/2547/2651,
    nasm 344/2496/2626/2638, gas 332/2495/2632/2718.
    Windows (`bench-win.sh`, CPU 15-24% busy): masm 326/2470/2616/2534, c-msvc
    375/2225/2556/2563.
  - b5908ca, a one-block row loop between the vector step and the scalar tail (64 B through the
    SIMD path, as libsodium's). fd00b2f, 1dee814, 1dd59dd: rotations by 16 and 8 as an asm
    (v)pshufb with the mask in memory in Rust and under Clang (LLVM's generic tuning made the
    16 a pshuflw + pshufhw pair on port 5; a mask in memory holds no register: AVX2 rounds loop
    160 -> 134 instructions, 4 stack operations). f770676, Odin: both rotations as a pshufb of
    a volatile-loaded mask (LLVM rewrote rot8(rot16(d) ^ a) into two shuffles: 28 vpshufb for
    16). 945d794: no counter guard on the 128-bit row loop.
  - Measured 2026-12-01 after them (WSL, best of 3, machine idle), ChaCha20 MB/s, 64 B / 1 KiB /
    16 KiB / 1 MiB: bar libsodium 506 at 64 B, ipsec-mb 2407/2855/2880 above;
    odin 523/2589/2870/2881, c-clang 519/2654/2869/2893, cpp-clang++ 518/2671/2844/2868,
    rust 520/2628/2792/2793 (2832/2838 in an earlier run), c-gcc 518/2518/2616/2707,
    nasm 489/2446/2719/2719, gas 473/2435/2698/2719. Windows (`bench-win.sh`, CPU 48% busy:
    noisy) masm 434/2272/2546/2487, nasm 437/2310/2581/2570, c-gcc 460/2288/2498/2497,
    c-msvc 466/2199/2407/2380.
  Left under the bar, with their causes (accepted for C3; C3x below):
  - GCC 3-8% at 16 KiB-1 MiB: its own spills in the AVX2 rounds loop (24 stack operations).
    The asm-pshufb masks that fixed Clang leave it unchanged (23, same speed); MSVC (no x64
    inline asm) likewise under.
  - NVOL's asm ~5% at 16 KiB-1 MiB and 5-7% at 64 B: see C3x.
  Found on the way: the Odin harness fails teddy and other families at `-o:none` (also at the
  parent commit, so not ChaCha's; ChaCha passes at every level and hook). Cause found by the
  2026-12-03 audit (A3): `nvol_bcast128` returned a V32 from a proc without AVX; fixed, and the
  `odin` step of verify runs the harness at `-o:none` too.
- **C3x. The asm allocator's spill choice** (found in C3, 2026-12-01; recorded, not started).
  The allocator reserves one vector scratch register here (`_need`), so 15 are free, but it
  spills the four c-row vectors of ChaCha's AVX2 rounds loop and loads and stores each in every
  quarter round: 16 stack operations per double round where Clang, with the same pressure
  (16 state vectors + two rotate temporaries), spills one value (4). HChaCha20's scalar rounds
  spill three state words the same way (12 operations per double round, each a load after a
  store on the dependency chain): XChaCha20 at 64 B is 222 MB/s in the asm against 270 in the
  C. Both are spill choice (which value, and splitting its range across the loop), in
  `nvol/asm/regalloc.py`, which every asm kernel shares: to do with `tests/test_spills.py`
  bounds tightened and the parity of every family rechecked. **Done 2026-12-21, but for the
  measurement:** the cause was the scratch registers held back, not the choice of value: the
  spill code needed two vector scratch registers (an instruction with two spilled sources) and
  two general ones (HChaCha20's output stores, after the loop), held back for the whole
  function, so the rounds loops had 14 vector and 11 general registers. Now (`nvol/asm/x86.py`
  `_memsrc`, `_rewrite`; `regalloc._need`): a spilled source of an operation that takes a
  memory operand (VEX and legacy SSE vector operations, `add`/`sub`/`xor`/`and`/`or`/`cmp`) is
  read from its slot where the instruction has a second spilled register of its class (the
  spill slots are 16-byte aligned for SSE); only the instructions inside loops size the
  reservation (one register a class at least); an instruction outside them that needs more
  borrows a register it does not name, saved to a slot of its own around it. Rounds loops
  (System V and Win64): ChaCha AVX2 16 -> 10 stack operations, SSE2/SSSE3 16 -> 12, Salsa20
  23 -> 17, HChaCha20 14 -> 10, HSalsa20 37 -> 26 (`tests/test_spills.py` bounds all five,
  the scalar two new). Red checks: the borrowing off fails the HChaCha20/HSalsa20 bounds; the
  memory operand off fails every vector bound. The A64 assembly keeps its own allocation (no BORROW).
- **C3b. `feat/salsa20`:** Salsa20 (20, 12 and 8 rounds), HSalsa20, XSalsa20; scalar, SSE2 and
  AVX2 (4 and 8 blocks), NEON; against libsodium's. **Done 2026-12-20, but for the measurement**
  (`nvol/kernels/salsa.py`): the cores of ChaCha's shape (one state word per vector, 4 blocks
  on SSE2 and NEON, 8 on AVX2, the transpose, the scalar loop for the tail and across a 2^32
  wrap of word 8); no SSSE3 core (the rotations by 7, 9, 13 and 18 are no byte moves). The
  public functions are libsodium's `_xor_ic` set: `nvol_salsa_xor` (rounds 8, 12, 20),
  `nvol_salsa20_xor`, `nvol_salsa2012_xor`, `nvol_salsa208_xor`, `nvol_xsalsa20_xor`,
  `nvol_hsalsa20`; a counter past 2^64 blocks is refused. Tested against the oracle, the
  specification's section 9 example and NaCl's HSalsa20, Salsa20 and XSalsa20 streams
  (`tests/test_salsa.py`), in test_asm, the Rust, Odin and C++ harnesses (each with its own
  reference) and the three constant-time layers. Open: the measurement against libsodium (on an
  idle i5-7400), and the rounds loop's 23 stack operations against ChaCha's 16 (C3x).
- **C4. `feat/poly1305`, then `feat/chacha20-poly1305`:** scalar radix 2^64, AVX2 radix 2^26
  4-way, NEON; the RFC 8439 AEAD, XChaCha20-Poly1305 and XSalsa20-Poly1305 (`secretbox`).
  **Done 2026-12-01** for Poly1305 and the two ChaCha AEADs (each branch merged to main when its
  verify passed); NEON Poly1305 and `secretbox` move to C4b.
  - 8173b31, Poly1305 scalar in radix 2^44 (donna-64's: `wmul`/`mulhi64`, no two-result
    primitive needed, so `adc64` stays out), one-shot and incremental API (`init`, `blocks`,
    `finish`; a 64-byte state); RFC 8439 2.5.2 and A.3, all-ones limbs, lengths around 256.
  - a616299, 1511a74, AVX2 4-way radix 2^26 from 256 bytes (r^1..r^4 from the scalar multiply,
    lanes holding blocks 0, 2, 1, 3). The carry runs at the head of each step: at its end, LLVM
    dropped the vmuludq masks across the loop phi and its selection, seeing one block, expanded
    every product to 64-bit multiplies.
  - a2ac572, `nvol_{x,}chacha20_poly1305_ietf_{encrypt,decrypt,verify}`: decrypt checks the tag
    first, then decrypts and masks the output with `barrier64(0 - ok)`, so a failed tag leaves
    zeros (clang, Rust and Odin had unswitched the masking loop on that 0/all-ones value: a
    secret branch valgrind found; `barrier64` is an identity the compilers cannot see through).
    Wycheproof's 96- and 192-bit nonce groups, RFC 8439 and the xchacha draft vectors; every
    harness and the three constant-time layers.
  - 72ce8d6, the AVX2 cores run ChaCha blocks 0 and 1 in one 256-bit row step (the one-time key
    and the first 64 bytes, ipsec-mb's way), only when `(n & 511) >= 64` (else 1 KiB fell from
    1373 to 1130 MB/s).
  - Measured 2026-12-01 (WSL, best of 3), MB/s at 64 B / 1 KiB / 16 KiB / 1 MiB:
    Poly1305: every language 1.5-2x the best reference from 1 KiB (odin 4158/6576/6618 against
    ~2648/3151/3311); 64 B is the scalar path, ~750 against ipsec-mb's 858.
    ChaCha20-Poly1305: odin 322/1415/1926/1984, c-clang 318/1412/1936/1981, nasm
    264/1252/1762/1819 against ipsec-mb 238/1239/1459/1479 and libsodium 176/1065/1410/1464.
    XChaCha20-Poly1305: odin 151/1064/1856/1946, nasm 116/906 against libsodium
    139/980/1414/1421.
  Left under the bar: Poly1305 alone at 64 B (the radix-2^44 scalar block; radix 2^64 as
  ipsec-mb's is the candidate), and the asm for XChaCha20-Poly1305 at 64 B and 1 KiB and GNU as
  at 1 KiB for ChaCha20-Poly1305 (1235 against 1239): HChaCha20's spills, C3x.
- **C4b. NEON Poly1305 and `secretbox`:** Poly1305 radix 2^26 2-way on NEON (as libsodium's has
  none, against OpenSSL's); XSalsa20-Poly1305 after C3b. **`secretbox` done 2026-12-20, but for
  the measurement** (`nvol/kernels/secretbox.py`): `nvol_secretbox_detached`,
  `nvol_secretbox_open_detached` (1 and zeros on a bad tag, where libsodium returns -1),
  `nvol_secretbox_verify`; block 0 of the XSalsa20 stream in registers (the Poly1305 key, then
  the first 32 bytes), the Salsa20 core from block 1, plain Poly1305 over the ciphertext (AVX2
  steps where the CPU has AVX2), the open's output masked as the ChaCha AEADs'. Tested against
  the oracle and NaCl's vector (`tests/test_secretbox.py`), test_asm, every harness and the
  three constant-time layers. Open: the measurement against libsodium. **NEON Poly1305 done
  2026-12-21** (`nvol/kernels/poly1305.py`): the AVX2 path made width-generic (`_absorb_vec`):
  on NEON two blocks a step in radix 2^26 (u64 lanes, vmuludq as xtn and umull), r^2 in both
  lanes and r^2, r^1 in the last step, from 128 bytes; the one-shot, the incremental blocks
  and the MAC of the two ChaCha AEADs and of `secretbox` use it on aarch64 (their key stream
  stays the scalar one there). Tested under the interpreter (lengths across 128, the audit A2
  message through the NEON core) and under QEMU; red check: the last step's lanes swapped (r
  for block 0, r^2 for block 1) fails test_poly1305 and test_secretbox on aarch64. Not
  measured (no ARM hardware).
- **C5. `feat/aes`:** AES-NI and ARMv8 AES primitives, `cpu_aes`, key schedules (128, 256),
  CTR with 8 blocks interleaved. Without hardware AES the API reports it unavailable, as
  libsodium's; a bitsliced fallback is a later item. **Done 2026-12-20 on x86-64, but for the
  measurement** (`nvol/aesni.py`, `nvol/kernels/aes.py`): the `aes` ISA (SSSE3, PCLMULQDQ and
  AES-NI, which `cpu_aes` checks together, as AES-GCM needs them), the primitives `aes_enc`,
  `aes_enclast`, `aes_subword` (SubWord through aeskeygenassist) and `vmake64x2`;
  `nvol_aes_available`, `nvol_aes128_expand`, `nvol_aes256_expand` (no table: no index depends
  on the key) and `nvol_aes_ctr_xor` (SP 800-38A, the counter one 128-bit big-endian integer;
  8 blocks a step, no stack traffic in the asm's loop). Without AES-NI each returns 2 and
  writes nothing (the test hook's 3 forces it). Tested against the oracle, FIPS 197's key
  expansions, SP 800-38A's CTR and CAVP's ECB known answers through CTR (`tests/test_aes.py`),
  test_prims, test_asm, the Rust, Odin and C++ harnesses and the three constant-time layers.
  Open: the measurement against ipsec-mb's AES-CTR (on an idle i5-7400). The bitsliced
  fallback is C5c.
- **C5c. The constant-time AES fallback.** **Done 2026-12-21** (`nvol/kernels/aes_ct.py`):
  without the CPU's AES (`cpu_aes` false: no AES-NI, PCLMULQDQ or SSSE3; no ARMv8 AES or PMULL)
  every AES, GCM, XTS and AEGIS function runs a bitsliced fallback instead of returning 2, in
  scalar u64 words on any CPU and backend. It follows BearSSL's `aes_ct64`: four blocks in
  eight words; interleave and ortho; Boyar and Peralta's 113-gate S-box; the inverse S-box
  through A^-1 around the same circuit; InvMixColumns as MixColumns cubed. GHASH is
  `ghash_ctmul64`. Each public function has one cipher site, inside a single loop, which keeps
  the IR small: GCM's ct core takes about 20 s to compile to asm, XTS decryption 36 s. The
  formats do not change: the same round keys; GCM's H at offset 496 of the state. Tested in the
  interpreter on both architectures against the oracle; through the native suites with the
  test hook's "no AES" (FIPS 197, SP 800-38A, CAVP, Wycheproof, IEEE 1619, the AEGIS draft);
  in the Rust, Odin and C++ harnesses; and in the three constant-time layers (the IR check, the
  asm check, and valgrind, whose hook 3 now runs the fallback). Not measured: it is the slow
  path, and ChaCha20-Poly1305 is the faster choice on such CPUs.
- **C5b. ARMv8 AES:** `aese`/`aesmc` lowerings of `aes_enc` (aese with a zero key, aesmc, then
  the XOR), the HWCAP_AES check (getauxval) for `cpu_aes`; until then aarch64 reported AES
  unavailable (every AES function returned 2; since C5c the fallback runs instead). Tested under QEMU, not measured. **Done
  2026-12-21** (`nvol/aesni.py`, the `neon_aes` ISA): every AES primitive and pclmul's four
  forms (pmull, pmull2, ext for a high lane) in C, Rust, Odin and NVOL's A64 assembly; cpu_aes
  is HWCAP_AES and HWCAP_PMULL on Linux, true on Apple, false elsewhere; the AES, GCM, XTS and
  AEGIS kernels build their cores for aarch64. The A64 assembly gained calls to the glue's CPU
  checks and outgoing stack arguments (AEGIS's 9-argument core). Tested under QEMU: the
  interpreter, the native suites (the hardware path and the hook's "no AES"), test_prims,
  test_asm, odin_prims, and the Rust, Odin and C++ harnesses. Not measured (no ARM hardware);
  the zero-key aese leaves one XOR a round that a schedule folding the next key into aese
  would save, recorded for when ARM hardware measures it.
- **C6. `feat/ghash`, then `feat/aes-gcm`:** a general `clmul(a, b, imm)` (`pclmulqdq`,
  `pmull`/`pmull2`), Karatsuba, aggregated reduction, the H-power table; AES-GCM 128/256 with a
  stitched CTR + GHASH loop. **Done 2026-12-20, but for the measurement** (`nvol/kernels/gcm.py`):
  `clmul_00/01/10/11` (pclmulqdq) on the `aes` ISA; `nvol_aes{128,256}gcm_init` (a 512-byte state:
  the round keys, H^1..H^8 byte-reflected and their Karatsuba halves), `_encrypt`, `_decrypt`
  (the tag checked first, the output masked through barrier64: zeros on a bad tag), `_verify`;
  96-bit IVs and 16-byte tags only, SP 800-38D's length limits refused. GHASH in Gueron and
  Kounavis's reflected form (three pclmulqdq a block, Karatsuba), eight blocks a step with one
  shift and reduction; the encryption is C5's CTR core from IV || 2. Not stitched: CTR, then
  GHASH over the ciphertext; the stitched loop waits for the measurement against ipsec-mb and
  libsodium (on an idle i5-7400). **Stitched 2026-12-21:** measured first (WSL, machine ~20 %
  busy, GCC; MB/s at 64 B / 1 KiB / 16 KiB / 1 MiB): AES-128-GCM ipsec-mb 1053/3968/4969/5002
  against NVOL's C 622/2590/2996/2955; AES-256-GCM ipsec-mb 958/3012/3623/3646, libsodium
  638/2348/2835/2819, NVOL 541/2163/2445/2424. Now one pass (see `nvol/kernels/gcm.py`): the
  rounds unrolled and stitched with GHASH (8 blocks a step, the block that carries the
  accumulator in the last slot), a vector counter (inc32 as vadd32 on the byte-reversed block),
  the tail's blocks and J0 in one AES pass and the lengths block folded into the tail's
  aggregated reduction. After: AES-128 963/3613/4413/4493 against ipsec-mb's 1046/3989/4956/
  4956; AES-256 908/2903/(16 KiB, 1 MiB: 3319-3504) against ipsec-mb's 903/2990/3590-3611
  (the busy machine moved the 1 MiB rows by up to 2x in one run; the 16 KiB rows held). Left
  under: AES-128 at 1 KiB-1 MiB by 8-10 % (port 0 carries the 80 aesenc of a step and part of
  the XORs; ipsec-mb's step is at the aesenc bound), and 64 B within noise of ipsec-mb. To be
  measured again on an idle machine. Tested against the oracle, CAVP's GCM vectors (96-bit IVs) and
  Wycheproof's 96-bit groups (`tests/test_gcm.py`), test_prims, test_asm, every harness and the
  three constant-time layers.
- **C7. `feat/aes-xts`:** encrypt and decrypt, tweak doubling, ciphertext stealing. **Done
  2026-12-20, but for the measurement** (`nvol/kernels/xts.py`): `aes_dec`, `aes_declast`,
  `aes_imc`; `nvol_aes{128,256}xts_init` (a 768-byte state: key 1's encryption and decryption
  round keys, key 2's), `_encrypt`, `_decrypt` (one data unit, 16 bytes to 2^24; in place
  allowed). The tweak doubled in two u64 with a mask (no branch on the secret tweak); eight
  blocks a step; stealing through the output buffer. The key halves' difference is the
  caller's to check. Tested against the oracle, every tail length, CAVP's XTSGen and
  Wycheproof's vectors (`tests/test_xts.py`), test_prims, test_asm, every harness and the
  three constant-time layers. Open: the measurement against ipsec-mb (an idle i5-7400); the
  tweak doubling in vectors (ipsec-mb's) if the measurement asks for it.
- **C8. `feat/aegis`:** AEGIS-128L and AEGIS-256. **Done 2026-12-20, but for the measurement**
  (`nvol/kernels/aegis.py`): `nvol_aegis128l_*` and `nvol_aegis256_*` encrypt and decrypt
  (draft -18, 16- or 32-byte tags; the state in registers, one aesenc a block; decryption
  masked through barrier64). Their nine parameters made the A64 lowering read stack arguments
  (AAPCS64 slots past x7). Tested against the oracle, the draft's vectors and Wycheproof's
  (`tests/test_aegis.py`), test_asm, every harness and the three constant-time layers. Open:
  the measurement against libsodium's AES-NI AEGIS (an idle i5-7400); the ARMv8 form with C5b.
- **C9. `feat/blake3`:** `compress` and `hash_many` (SSE4.1 4-way, AVX2 8-way, NEON, scalar),
  the chunk and tree glue, keyed, `derive_key` and XOF. **Done 2026-12-20, but for the
  measurement** (`nvol/kernels/blake3.py`): the compressions (the schedule folded into the
  unrolled rounds), `nvol_blake3_many` (SSE2 and SSSE3 4-way, since SSE4.1's blends are not
  needed by this layout; AVX2 8-way; NEON 4-way; an ifunc), the hasher (`init`, `init_keyed`,
  `init_derive_key`, `update`, `finalize` with any output length) with the reference's lazy
  merge. Tested against test_vectors.json and the oracle (`tests/test_blake3.py`), test_asm,
  every harness and the constant-time layers (the hasher itself is not marked: its control
  flow depends only on lengths). Open: the measurement against the BLAKE3 crate's C/asm (an
  idle i5-7400), and parent nodes through hash_many (the reference compresses whole subtrees
  wide; NVOL merges parents one at a time) if the measurement asks for it. **Parents wide,
  2026-12-21:** measured first (WSL, the machine ~20 % busy, GCC, MB/s at 64 B / 1 KiB /
  16 KiB / 1 MiB): the reference 517/947/3383/3482, NVOL's C 392/646/1040/2348. Three causes,
  three changes: the AVX2 hash_many sent what was left under 8 chunks to the scalar loop (now
  to SSSE3's 4-way); the parents ran one at a time (now 16-chunk groups whose parents go
  through the wide parent compression); the last chunk always stayed in the chunk state, 16
  sequential compressions (now a group that ends the input pushes its two children and
  finalize makes the root from them); and the buffer and output copies went byte by byte (now
  8 bytes at a time). After: 442/637/2756/2704 against 515/958/3405/3493. Left under, recorded:
  the single compression (1 KiB, 64 B: the reference's SSE4.1 rows against NVOL's scalar
  words) and hash_many itself (GCC keeps the message vectors on the stack: 283 stack
  references in the AVX2 core). Interleaving the four G functions step by step was measured
  slower (64 B 7.8 -> 14.7 cycles a byte, 1 MiB 1.16 -> 1.23) and left out.
- **C9b. `feat/blake2`:** BLAKE2b and BLAKE2s (keyed, any output length); SSE4.1 and AVX2
  (libsodium's BLAKE2b), SSE4.1 BLAKE2s (BLAKE2's reference), NEON, scalar. **Scalar done
  2026-12-20** (`nvol/kernels/blake2.py`): incremental, keyed, salt and personalization,
  tested against BLAKE2's KAT and the oracle (`tests/test_blake2.py`), test_asm, every
  harness and the constant-time layers. Open: the vector row forms (one 256-bit row a vector
  on AVX2, two 128-bit halves on SSE4.1 and NEON, the diagonal turn by vpermq or palignr, the
  message words gathered per round), which need a vpermq primitive and vmake64x2 outside the
  `aes` ISA; then the measurement against libsodium. **BLAKE2s rows done 2026-12-21** (`compress_vec`): one row a
  128-bit vector on SSE2, SSSE3 and NEON (the diagonals by pshufd, the message words gathered
  from scalars with vmake64x2, as BLAKE2's SSE2 code), dispatched by `nvol_blake2s_compress`
  (no scalar F left for BLAKE2s). New primitives: vmake64x2 on every 128-bit ISA, vmake64x4 and
  vperm64_XX (vpermq) on AVX2, each tested against the interpreter (test_prims). Measured (WSL,
  GCC, machine ~20 % busy, 1 MiB): BLAKE2s 6.37 -> 5.25 cycles a byte against BLAKE2's SSE4.1
  build's 4.91 (7 % under: its message schedule is blends of four loaded vectors). BLAKE2b's
  AVX2 rows are written but not built: 3.67 cycles a byte against the scalar words' 3.69 and
  libsodium's 3.03 (48 vmake64x4 a block cost what the rows save); the scalar F stays. Open:
  the message schedule by shuffles of loaded vectors (SSE4.1 blends, libsodium's AVX2 vpermq
  and vpblendd), for both.
- **C10. Close:** each language against the asm (`docs/PARITY.md`), GLOSSARY section 8, a
  benchmark report per family, and an integration note for the Odin and C APIs. **GLOSSARY
  section 8 and the integration note (`docs/CRYPTO_API.md` section 5) done 2026-12-20**, with
  CRYPTO_API's list of refused limits made to match the kernels (equal XTS key halves are the
  caller's to refuse). Open, together on an idle i5-7400: the measurements of every phase C
  family against libsodium, ipsec-mb and BLAKE3 (counters, best of 15), a report per family
  in `docs/benchmarks/`, and the parity rows (`harness/parity`).

Every kernel: each forced path, `test_asm` (three syntaxes and A64 under QEMU), the Rust and
Odin harnesses, differential tests against the three references built in WSL, the three
constant-time checks with a seeded secret branch as their red check, and counters in WSL (best
of 15) against the best reference.

### Phase O. Oceanography (mirai's water, 2026-12-02)

mirai's water asked for its transforms in SIMD with **the same bits on every path** (rollback
compares the hashes of machines): branch `feat/oceanography`. Benchmarks and evidence:
[2026-12-02-oceanography](benchmarks/2026-12-02-oceanography-i5-7400-windows.md).

| # | Item | State |
|---|---|---|
| O1 | f32 lanes of VEC: `vaddf32`, `vsubf32`, `vmulf32`, one rounding each, no fusing (`nvol/floats.py`); no F32 scalar type (a constant comes in as its u32 bits) | done |
| O2 | `nvol_fft_complex_batch`: many complex f32 FFTs at once, one lane each, mirai's `fft_complex` bit for bit (`kernels/fft.py`, `oracle_fft.py`) | done |
| O3 | `nvol_conv13_f32`: the ripples' 13 x 13 correlation, the scalar loop bit for bit (`kernels/conv.py`) | done |
| O4 | i16 lanes (`nvol/ints16.py`: saturating sums, pmulhrsw with SSE2's emulation, pmaddwd, arithmetic shifts) and the Q15 FFT and correlation (`kernels/fft16.py`, `conv16.py`): one result on every path, an approximation | done |
| O5 | `nvol_transpose_f32`: the transposition of an f32 matrix (`kernels/transpose.py`), interleaved complex rows to the batch layout and back; `nvol_transpose_strided_f32`, the same for rows a stride apart | done: interleaved sequences gain 1.50-1.77× on AVX2; 2.05-5.16× a scalar loop in blocks at its clients' shapes ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-the-kernel)); design and what it changed below |
| O6 | `nvol_rfft_split_batch` and `nvol_rfft_merge_batch`: what turns O2's complex FFTs of m into real ones of 2 m, and back (mirai's audio: the HRTF convolution), mirai's `fft_forward` and `fft_inverse` bit for bit (`kernels/rfft.py`) | done: with O5 and O2, eight transforms of 512 samples 4.77× as fast as mirai's loop on AVX2, 3.69× with the split left in scalar; the inverse 4.53× and 3.52×; one sequence at a time it loses ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o6-the-kernel)); design, what it changed and a proposal below |
| O7 | `nvol_cossin_turns`: the cosine and the sine of 2 pi t, f64 in, f32 out, the phases of a spectral sea (`kernels/turns.py`), the same bits on every path and as mirai's scalar `sincos_turns_det`. f64 sums, differences, products and the narrowing to f32 are primitives (`nvol/floats.py`) | done: 6.46× `core:math` ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o7-sines-and-cosines-of-the-spectrum)); design and what it changed below |
| O8 | `nvol_f32_to_q15`, `nvol_q15_to_f32`, `nvol_i32_to_f32` and `nvol_max_abs_f32`, the first two and the last also in batches with a scale a column (`kernels/convert.py`): what goes before and after the integer FFT and correlation (O4), mirai's loops bit for bit. The conversions between f32 and i32, the pack, the widening load and the greatest of two are primitives (`nvol/ints32.py`) | done, without a client: mirai no longer uses Q15. On AVX2 over mirai's loops, a batch of 128 transforms of 128: 13.8× to Q15, 9.7× back, 27× the greatest magnitudes, and the whole Q15 transform 6.5×; under 4 values they lose ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o8-the-kernels)); design and what it settled below |
| O9 | `nvol_fwht16_f32`: the fast Walsh-Hadamard transform of 16 values, the room reverb's feedback, for n vectors in a row (`kernels/fwht16.py`), mirai's `hadamard` bit for bit | done, without a client: mirai wrote its loop out in straight code, and alone the kernel loses to it (0.78× on AVX2, 0.84× on SSE2); in a copy of the network's loop 1.04× and 1.11× a sample; 4.4× from 16 vectors a call on ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o9-the-kernel)); design and what it settled below |
| O10 | `nvol_biquad8_f32`: a bank of eight cascades of biquads, one filter a lane (the reverb's 16 lines, the formants, the bands), mirai's `eq_stages` bit for bit (`kernels/biquad8.py`) | done: over 256 frames, `nvol_transpose_f32` there and back included, 6.45×, 13.65× and 11.78× mirai's loop at 3, 4 and 5 stages on AVX2 ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o10-the-kernel)); from lines 256 apart, 1.35-1.64× at one frame ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-with-strides)); design and what it changed below |
| O11 | `nvol_mollify27_row_f32`: a row of the 3 x 3 x 3 [1 2 1]/4 mollifier between walls, the smoothed fraction behind the VOF's surface tension (`kernels/mollify27.py`), mirai's `vof_mollify` bit for bit | done: 26× mirai's loop at 24 cells across and 29× at 32, 24× and 27× when the caller copies its field first ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o11-the-kernel)); design and what it changed below |
| O12 | Red-black Gauss-Seidel of a 7-point operator over a row of a grid split by colours, its residual and its operator (`kernels/gs7.py`): the VOF's pressure on every level of its multigrid, mirai's `vof_relax`, `vof_residual_at` and `vof_operate` bit for bit. f32 division and comparison are primitives (`nvol/floats.py`) | done: 2.92× mirai's loop at 32 x 64 x 32, 0.92× at 8 x 16 x 8 ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o12-the-kernel)); design and what it changed below |
| O13 | `nvol_minmod_slopes_f32` and `nvol_shallow_velocity_f32`: the slopes of a row of a shallow sheet limited by the generalized minmod, and its velocities where it may be nearly dry (`kernels/shallow.py`), mirai's `shallow_minmod` and `shallow_velocity` bit for bit. The f32 square root and the least of two are primitives (`nvol/floats.py`) | done: rows of 32 cells on AVX2, the slopes 7.95× mirai's loop, 3.34× the same loop as LLVM vectorizes it; the velocities 4.60× and 3.00× with no dry cell; under 4 cells both lose or tie ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o13-the-kernels)); design, what it changed and a proposal below |

#### O5-O7: the designs (2026-12-23, approved by the maintainer; all three written)

Prototypes in `harness/odin/obench`, times in the
[report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md).

**O5.** `nvol_transpose_f32(out, in, w, h)`: out[x h + y] = in[y w + x], out of place.

- Blocks of 8 x 8 on AVX2 (24 shuffles for 64 values), 4 x 4 on SSE2 and NEON. The rows and columns
  past the last block go one value at a time.
- It moves bits and computes nothing, so every path agrees. Interleaved complex sequences are the
  matrix of `count` rows by `2 m` columns, so one kernel gathers and, with w and h exchanged, scatters.
- No new primitive: `unpacklo32`, `unpackhi32`, their u64 forms and `vperm128` are in
  `nvol/lanes.py`.

What writing O5 changed, each time after a measurement (the
[report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-the-kernel) has the tables):

- **`in` is `src`.** `in` is a word of Odin, Rust and Python.
- **The tail.** The last block of each side backs up to end with it, and moves again values already moved; the design went
  one value at a time. On AVX2, 15 x 15 goes from 0.378 to 0.170 ns a value and 256 x 12 from 0.207 to
  0.149. One row too many loses: 256 x 9 goes from 0.143 to 0.203. For this `out` must be apart from
  `src`. Under 8 rows or columns AVX2 goes to the SSE2 code, and under 4 a value at a time.
- **Tiles of 16 columns.** Block after block along the whole width, the kernel lost to a scalar loop in blocks at 2000 x
  2000 (1.132 against 1.041 ns a value) and, on SSE2, at 2048 x 2048 (2.280 against 1.548): each row of blocks leaves
  half written the lines of `out` that the next one completes, and by then they have left the cache. It now goes 16
  columns at a time, top to bottom, where there is more than one row of blocks: 0.771 and 1.216. 32 columns win at 2000 x
  2000 (0.735) and lose at 256 x 256 and 512 x 512 (0.279 against 0.231, 0.391 against 0.314).
- **The halves are joined first.** The prototype exchanged them after the interleaves. Joined as they are loaded, the
  shuffles are the same 24, but LLVM folds 8 of them into `vinsertf128` from memory, which does not use the shuffle
  port: 256 x 8 goes from 0.112 to 0.077 ns a value in Odin.

**O5, that fold in NVOL's assembly and for GCC (proposed with O5, approved and done on 2026-12-24).** `vperm128_20` of two
`load_half_bcast` is a `vmovdqu xmm` and a `vinserti128` from memory: `_fold_halves` in `nvol/asm/x86.py`, for the three syntaxes, and the
same intrinsics in the C and C++ (`nvol/backends/c.py`, `e`).

- What it gave on AVX2 ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-the-halves-of-a-block-joined-from-memory)): 28-29 % fewer cycles at 8
  rows of 256 values and 19-25 % at 64, in the assembly and in GCC's C; up to 6 % at rows of 8; nothing past the L1. At 8 rows of 256 the
  assembly takes 3 % more cycles than Clang's code, and took 45 %.
- What it left: at 256 rows of 8 the assembly still takes 23-27 % more cycles than Clang's code and 13 % more
  instructions. A row of blocks is there a single block, and the assembly reads or writes the stack 14 times around it. How much
  of the gap that is was not measured.
- It applies where each load is read once, by the join, in the same block, with no store, call or write of its address in between
  (`_reader`). In C the two loads are operands of the join itself. `tests/test_asm_select.py` and the `fold_*` functions of `tests/test_prims.py`
  hold the cases where it must not.

**O5, rows that are not contiguous (proposed with O5, approved and done on 2026-12-24).**

```
nvol_transpose_strided_f32(out, stride_out, src, stride_src, w, h)
    out[x stride_out + y] = src[y stride_src + x]
```

- What it gave ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o5-with-strides)): O10 from lines 256 values apart gains from
  the first frame, 1.42×, 1.61×, 3.17× and 4.86× mirai's loop at 1, 2, 4 and 8 frames of 3 stages on AVX2. Moving all their
  columns gave 0.21×, 0.30×, 0.50× and 0.88×.
- **The proposal had `nvol_transpose_f32` call it.** That took 5-9 % longer at 8 columns on AVX2 and 6-16 % under 16 x 16, so the
  generator writes the blocks once and emits them for both. `nvol_transpose_f32` is the same instructions as before. The
  form that calls is in `archive/transpose_called.py`.
- **A stride less than the row.** In src it may be anything, 0 included: rows that overlap are only read more than once. In out
  it may not, where w > 1: a place on which several values fall keeps one of them, which one differs between paths, and
  nothing else is written. The proposal asked for stride_src >= w, which nothing needs.
- The stride of a single row is not used, whatever it is. An empty matrix forms no address.
- It does not gather eight lines at unrelated addresses, as when the lines of one stage count are not neighbours. The
  caller orders its lines by count, or O10 takes eight pointers.

**O6.** `nvol_rfft_split_batch(spectrum, z, post, m, count)` and its inverse: what turns the complex FFT
of m into the real FFT of 2 m, for `count` sequences in O2's batch layout.

- The real FFT of a caller is then O5, O2, this split and O5. The prototype left the split in scalar and
  gained 2.94×, so this kernel would only take what is left of it (221 of 2125 ns).
- The same bits as mirai's `fft_forward` and `fft_inverse`: their operations in their order.
- No new primitive.

What writing O6 settled (2026-12-24; the [report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o6-the-kernel) has the tables):

- **It was worth more than the 221 ns expected.** For eight signals of 512 samples on AVX2 the chain takes 3946 ns with O6 and
  5097 with the split in scalar, 23 % less. On SSE2 8 %.
- **The inverse is `nvol_rfft_merge_batch(z, spectrum, post, m, count)`,** a function and not a flag, for the array it
  writes is the other one.
- **Bins k and m - k go together.** They read the same two rows and share two sums: 28 operations for both. Since a - b and
  b - a are both +0 where a = b, the differences are not shared.
- **One array may be both,** since a pair of rows is read before it is written: z is then the first m rows of spectrum. It takes
  up to 9 % fewer cycles than two arrays.
- **The lanes are the inner loop.** The FFT has them outside. Here that would save about 1 % of the transform with eight
  sequences and cost 19-92 % of the step with 32 (`archive/rfft_forms.py`).
- **The limits are O2's:** m a power of two, count a multiple of 8. m = 0 and count = 0 do nothing. Bins 0 and m are the rows 0 and
  m, whole: the split writes +0 to their imaginary parts, and the merge reads those as mirai does. The split does not read
  post[0]. The table is the caller's, and the kernel leans on none of its symmetries.
- **The scaling by 1 / m stays with the caller,** after the inverse transform. Before it, results among the subnormals would
  have other bits.
- **Eight sequences at a time.** From 512 samples on, two whole chains of eight beat one of 16 by 11-22 % on AVX2.
- **It loses with few sequences.** One at a time, as mirai's mixer calls it today, the chain takes 1.6-2.0 times mirai's loop on
  AVX2 and 3.0-3.5 times on SSE2. Two tie or gain on AVX2 (1.01-1.25×).

**O6, open: one entry for the whole real FFT (a proposal, waits for the maintainer's approval).**

```
nvol_rfft_batch(spectra, signals, m, count, reverse, twiddle, post, work)       and its inverse
    spectra[t] = the bins 0 to m of signals[t], both contiguous and interleaved       any count
```

- What a caller writes today is four calls, the padding of the last batch to eight sequences and the batches of eight. The entry
  would do it, and could choose the scalar loop's equal for the counts at which eight lanes lose.
- What it would gain, estimated from the pieces of the client's chain (3948 ns): the first transposition can put its rows in
  bit-reversed order, which saves the 159 ns of the reversal; the split can go straight into the last transposition, eight rows at
  a time, which saves part of the 371 ns that this takes above its time with the rows in L1. So about 4 %, and 13 % at
  most; at 16 sequences the batches of eight add 11 %, which a caller can have now.
- What it would cost: a kernel that contains O2's stages, O5's blocks and this step, or calls them; the scaling inside the
  inverse; and scalar code for few sequences. An entry that only calls the three kernels is small, and
  gains nothing but the convenience.
- Recommendation: not before mirai batches its voices, since at one voice a call no form of it gains.

**O6, the splat of a loaded word in NVOL's assembly (proposed with O6, approved and done on 2026-12-24).** `vsplat32` of `load32u`
was a `mov`, a `vmovd` and a `vpbroadcastd` on AVX2, and is one `vpbroadcastd` from memory (`_fold_splats` in `nvol/asm/x86.py`).

- What it gave, in cycles ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#the-splat-of-a-loaded-word)): O4's correlation 21-22 % fewer, O2 2-6 %,
  O6 1-3 % (the trial had given 0-6 %), O3 1 %, ChaCha20-Poly1305 2-4 % at 64 bytes. BLAKE3 and XChaCha20-Poly1305 also change, and stay within 1.5 %. None
  is slower past the noise.
- It asks what the fold of O5 asks: the word read once, by the splat, in the same block, with no store, call or write of its address in between. So a
  word that is also read as a number keeps its register, and one of 16 bits is not taken for one of 32.
- **On SSE2** the same splat was a `mov`, a `movd` and a `pshufd`, and since 2026-12-24 the `movd` loads (`_mark_splats` and `_loaded_splats`). O4's correlation takes
  20 % fewer cycles there, O2 4-6 % up to 256 points, and rows of 1 to 3 cells in O11 and O13 3-7 %. Nothing is slower past the noise. The two instructions
  are joined after the registers are allocated: joined before, BLAKE3 on SSE2 took 0.2-0.6 % more
  ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#the-same-splat-on-sse2)).

**O7.** `nvol_cossin_turns(out, t, n)`: the cosine and the sine of 2 pi t, t in [0, 1) f64, each rounded to
f32, interleaved.

- r = t - round(4 t) / 4 is exact, so there is no reduction by pi. Taylor polynomials to r^13 and r^12,
  then a swap and two signs by the quadrant. The design went to r^17 and r^16; what the four terms add,
  4e-13 at most, is a hundred thousandth of a unit in the last place of the f32 result.
- Its bits are its own, the same on every path; they differ from a C library's in the last bit of a few
  results. A caller that keeps a scalar path takes the scalar form of the same polynomial.
- New primitives: f64 lanes (sum, difference, product, narrowing to f32). The design had a floor too:
  4 t + 2^52 rounds to a whole number by itself and leaves it in the low bits, so none is needed.

**Order:** the three are done.

#### O8: f32 to Q15 and back (designed and written on 2026-12-24)

The scalar code around mirai's two integer kernels sets it (`std/simd/simd.odin`, `fft_batch` and
`conv13`). Neither runs in mirai today, so O8 has no client. It is written because NVOL keeps every algorithm.

```
nvol_max_abs_f32(out, src, n)               nvol_max_abs_f32_batch(out, src, rows, count)
nvol_f32_to_q15(out, src, scale, n)         nvol_f32_to_q15_batch(out, src, scales, rows, count)
nvol_q15_to_f32(out, src, scale, n)         nvol_q15_to_f32_batch(out, src, scales, rows, count)
nvol_i32_to_f32(out, src, scale, n)
```

1. **Two shapes, because the client had two.** The FFT scales each sequence by its own exponent, so its batches (rows of `count`
   columns, the layout of `nvol_fft_complex_batch_q15`) take a scale a column. The correlation has one scale for the field, one
   for its 169 taps and one for its sums. One scale is not a batch of one column: the lanes go along the array.
2. **The greatest magnitude is in the kernel.** The scalar finds it first, over as many values as it then converts, and in the
   batch it walks each column with a stride. Left in scalar it would cost more than both conversions.
3. **From i32 too.** The sums of `nvol_conv13_q15` are i32, and the client's way back is the same loop.
4. **The lengths.** Any n for the arrays: 169 taps, and a field of (w + 12)(h + 12), are not multiples of a vector. The last vector
   backs up. The batches keep the FFT's rule, count a multiple of 16, and take any rows.
5. **The rounding is mirai's:** halves away from zero, by v + copysign(0.5 - 2^-25, v) with its fraction dropped. The CPU's own
   conversion takes halves to even. With 0.5 in place of 0.5 - 2^-25, 0.49999997 gives 1.
6. **What the scalar leaves undefined.** Past the ends of i16 the result is the end; a NaN gives 0. The conversion of x86 gives -2^31
   for both, and A64's saturates and gives 0, so x86 pays for it: one minimum, and one comparison with its AND. 0 is what mirai's
   cast gave on x86 (the low 16 bits of -2^31), and what the instruction of A64 gives. The greatest magnitude passes over a NaN: the rest of the sequence keeps its scale.
7. **New primitives** (`nvol/ints32.py`): the widening load `load16sx`, the pack `vpacks32`, the conversions `vcvti32f32` and
   `vcvtf32i32`, and `vmaxf32`, with maxps's answer for a NaN on every ISA. The minimum is O13's `vminf32`.
8. **Paths:** AVX2 (16 values a step), SSE2 and NEON (8). SSSE3 adds nothing to them.

What writing it settled (the [report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o8-the-kernels) has the tables; cycles a value of NVOL's assembly):

- **A NaN gives 0 at a price:** 11-25 % on AVX2 (0.508 against 0.409 over 1024 values) and 19-28 % on SSE2. Left to the instructions it
  is 32767 on x86, a full-scale click, and 0 on A64. The alternative that costs nothing on x86 is 32767 everywhere, and A64 would pay.
- **vmaxf32 is here after all.** O13 had no use for it. It has one answer for every operand, that of maxps, and takes two instructions on A64:
  fmax gives a NaN for a NaN, and fmaxnm does for a signalling one.
- **Eight greatest magnitudes at once.** The greater of two takes 4 cycles. A batch of 16 columns has two vectors a row on AVX2, so it goes
  four rows a step: 0.142 cycles against 0.284.
- **The names.** The kernels are the family `convert`, since `q15` already names tests of O4.
- **The client's loops were scalar.** Its arrays were slices inside a structure, so LLVM vectorized none of the batches. Over arrays in plain
  sight it does, and the kernels then gain 7.9-9.5× to Q15 and 1.6-3.2× back.
- **What it changes for a caller of O4.** With scalar conversions the Q15 transform took 0.9-1.4 times the scalar f32 one. With these it takes
  0.13-0.16 on AVX2: ahead of the f32 kernel at 128 x 128, level at 256 x 16, behind at 64 x 16.

#### O9-O13: the loops of mirai's fluid gallery (2026-12-21)

These were found by reading the CPU loops of mirai's fluid gallery work and choosing the ones that
fit NVOL's rule of the same bits on every path. Each one's share of its step was measured on
2026-12-21 ([report](benchmarks/2026-12-21-fluid-gallery-candidates-i5-7400-windows.md): the time,
share and noise of each, by the gallery's bench tests); the design of each kernel is the
maintainer's (no kernel is written before it). References are to mirai's sources as they stand in
that work (`audio/`, `plugins/physics/runtime/sim/`). The sizes are mirai's: `NETWORK_LINES = 16`,
`CHUNK_FRAMES = 256`, `BANDS = 3`, `EQ_STAGES = BANDS + 2`, `SHALLOW_CELLS = 32`, VOF grids up to
32 x 64 x 32.

**O9, FWHT of 16** (`audio/reverb_network.odin`, `hadamard`). The feedback delay network
mixes its 16 lines once per sample by s times the orthonormal Hadamard matrix of 16, as four
stages of sums and differences, then a quarter:

```odin
for half:=1;half<16;half*=2 {
    for i in 0..<16 {
        if i&half!=0 {continue}
        a,b:=s[i],s[i+half]
        s[i],s[i+half]=a+b,a-b
    }
}
for &x in s {x*=0.25}
```

- Same bits: sums and differences in a fixed order, and ×0.25 is exact (a power of two), so
  every path gives the scalar bits with no extra care.
- Form: one transform of 16 f32 values is 4 f32x4 (SSE2, NEON) or 2 f32x8 (AVX2). Stages 1 and
  2 work inside a register (shuffles); stages 4 and 8 go between registers. The stages are the
  butterflies of O2 without twiddles.
- A batch form (many transforms at once) does not apply: the network needs each sample's
  output before the next one.
- Measured ([report](benchmarks/2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)): 10 % of a
  chunk of 64 voices with the network, 50 ns a sample (53 ns alone); the Plate model runs none.

**O9, the design (2026-12-24).** mirai rewrote its loop in straight code and calls no kernel, so O9 has no client either. It is written
because NVOL keeps every algorithm.

```
nvol_fwht16_f32(out, src, n)        n vectors of 16 values in a row, each transformed; out is src or apart from it
```

1. **One entry, with a count.** The client would call it with n = 1, because each sample needs the result of the one before. A call for 16
   values costs about as much as their work, so a caller with several vectors gives them all at once.
2. **The same bits as `hadamard`:** its four stages in its order, then the quarter, which rounds only a subnormal. The matrix is
   Sylvester's, in its natural order, and is its own inverse.
3. **A stage inside a register** is one shuffle that brings each lane its partner, one XOR that negates the lanes of the differences,
   and one sum. b + a has the bits of a + b, and b + (-a) those of b - a. Two shuffles that feed a sum and a difference would
   take the only shuffle port of these CPUs twice.
4. **Paths:** AVX2 (2 vectors a transform), SSE2 and NEON (4).
5. **No new primitive.**

What writing it settled (the [report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o9-the-kernel) has the tables):

- **It does not beat the code mirai has.** One call on the result of the last takes 10.8 ns on AVX2 and 10.1 on SSE2, against 8.4 for the
  straight code. In a copy of the loop that would call it, it saves 2 and 6 ns of the 57 of a sample.
- **Eight vectors at once, a stage of all before the next.** One transform after another fills the CPU's queue with operations that wait:
  12.7 cycles each on AVX2, and 10.2 so ordered. A call of one vector takes the same either way.
- **SSE2 is 6 % faster than AVX2 with one vector.** The dispatcher does not look at n for that: with one vector and no wait for the last,
  AVX2 is 1.3 times as fast.

**O10, biquad bank** (`audio/direct.odin`, `eq_stages`). Each cascade of N = 3 to 5 stages, in
transposed direct form II, runs in place over a chunk:

```odin
y:=f[k].b0*x+s[k].z1
s[k].z1=f[k].b1*x-f[k].a1*y+s[k].z2
s[k].z2=f[k].b2*x-f[k].a2*y
x=y
```

- It is recursive in time but independent across filters. The reverb runs 16 of them (one per
  line, `net.counts[i]` stages each) over the same 256 samples; formants and bands do the same
  per voice.
- Form: one lane per filter, the samples in a structure of arrays.
- Same bits: one rounding per operation, no fusing (O1's `vmulf32`/`vaddf32`/`vsubf32`), in
  the scalar's order.
- To design: lanes with fewer stages than their neighbours. An identity stage (b0 = 1, the
  rest 0) gives x back except for the sign of a zero (-0 + 0 = +0), so either the stage counts
  are grouped, or the sign of zero is declared not to matter.
- Measured ([report](benchmarks/2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)): the
  network's 16 cascades 19 % of its chunk (24 µs), the EQ of 64 far or occluded voices 32-34 %
  (95-104 µs); a cascade of 3 stages 1.39 µs over 256 frames alone, one of 4 or 5 stages 3.37 µs.

**O11, VOF mollifier** (`fluid_vof_forces.odin`, `vof_mollify`). c~ of each non-solid cell is the
sum of its 27 neighbours, weighted (2-|di|)(2-|dj|)(2-|dk|), over 64. A solid neighbour takes the
first non-solid one of (di,dj,dk), (0,dj,dk), (di,dj,0), (0,dj,0), else the cell itself. The
order of the sum is dk, then dj, then di, each from -1 to 1.

- Same bits: the separable form ([1 2 1] three times) adds in another order and gives other
  bits. Lanes go along i, each lane keeping the 27-term order.
- The wall rule is a choice per neighbour. What replaces a wall depends on the cell that asks, so no
  padded field of mirrored values can resolve it first.
- It is part of the cost of the Capillary forces, +52 % per VOF step against None, as measured
  in mirai.
- Measured ([report](benchmarks/2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)): 14-17 % of
  a step with Capillary (none without), one call a substep, ~105 ns a cell.

**O12, red-black Gauss-Seidel** (`fluid_vof_multigrid.odin`, `vof_relax`, `vof_operate`,
`vof_residual_at`). For each listed cell c of one colour:

q_c = (r_c + Σ_side w_side q_neighbour) / (e_c + Σ_side w_side)

```odin
total,sum:=l.e[c],l.r[c]
for side in 0..<6 {
    weight:=l.w[c][side]
    if weight==0 {continue}
    total+=weight
    sum+=weight*l.q[c+stride[side]]
}
if total>0 {l.q[c]=sum/total}
```

- Cells of one colour do not depend on each other, so lanes go over consecutive listed cells,
  with a gather of the six neighbours (strides ±1, ±n, ±n·m).
- Same bits: skipping a zero weight is not the same as adding 0·q. That differs for the sign
  of a zero, and for an infinite or NaN q. So either the lanes mask the skipped sides, or the
  maintainer decides the difference does not matter. The division is IEEE, correctly rounded
  on every path.
- `vof_operate` (out = A v) and `vof_residual_at` are the same stencil without the division.
- To design: the gather (AVX2 has `vgatherdps`; SSE2 and NEON emulate it), or a dense layout of
  the level instead of the list. Both were prototyped, with a third that wins: the proposal below.
- Measured ([report](benchmarks/2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)): the
  largest of the five. Minimal's `vof_relax_pressure` (the same stencil over faces) takes 58-60 % of
  a step without forces, 32-34 % with Capillary, at 14 ns a cell; Complete's `vof_relax` 23 %,
  `vof_residual_at` 6.6 %, `vof_operate` 4.5 %; `vof_viscous` 17-22 % with Capillary.

**O12, the design (2026-12-23, approved by the maintainer and written the same day).** The prototypes are in
`harness/odin/gsbench`, their times in the
[report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md).

1. **Layout: the colours split.** The cell (i, j, k) of colour (i + j + k) mod 2 goes to its colour's
   array at (k m + j) h + floor(i / 2), h being half a row padded to 8. With
   s = (colour + j + k) mod 2, its neighbours are all in the other colour's array o:

   | side | +x | -x | +y | -y | +z | -z |
   |---|---|---|---|---|---|---|
   | index | c + s | c + s - 1 | c + h | c - h | c + h m | c - h m |

   So a vector of cells reads each side with one unaligned load. Times on AVX2 at 32 x 64 x 32,
   against the scalar: split colours 3.14×, dense
   rows 1.21×, the list with `vgatherdps` 0.99×.
2. **The unit is a row of one colour**, so the caller splits the work among threads by rows and one
   kernel serves every level:

   ```
   nvol_gs7_relax_row_f32(q, o, r, t, w, stride_w, h, hm, s, n)
       q[c] = (r[c] + sum over the sides of w[side][c] o[neighbour]) / t[c]    where t[c] > 0
   nvol_gs7_residual_row_f32(out, q, o, r, e, w, stride_w, h, hm, s, n)
       out[c] = r[c] - e[c] q[c] - sum over the sides of w[side][c] (q[c] - o[neighbour])
   nvol_gs7_apply_row_f32(out, q, o, e, w, stride_w, h, hm, s, n)
       out[c] = e[c] q[c] + sum over the sides of w[side][c] (q[c] - o[neighbour])
   ```

   `w` is six arrays `stride_w` apart, in the order +x, -x, +y, -y, +z, -z. `n` is a multiple of 8,
   which the caller rounds up to: the padding has t = 0, w = 0, and every path writes the same cells
   (a kernel that rounded up to its own vector would write more of them on AVX2 than on SSE2). `t` is e plus the weights, added in that order and kept
   from the setup.
3. **The same bits as the scalar loop.** One rounding an operation, no fusing, the sides in order. A
   skipped side (w = 0) must leave the sum as it is: x - (+0) = x for every x, so each term is
   subtracted, masked to +0, and a sum takes the weight negated, x - (-w) q = x + w q. It is one
   operation less than adding a -0, which the prototype did for 11 % more than multiplying by the zero.
4. **The division stays** (`divps`, IEEE). A reciprocal kept from the setup would give other bits.
5. **Paths:** 8 lanes on AVX2; 4 on SSE2 and NEON.
6. **New primitives:** f32 division and an f32 comparison (= 0, > 0). `vand` and `vandnot` select. The
   phase has only sums, differences and products of f32 today.
7. **What is kept.** The list with gathers and the dense rows lose here. They stay in
   `harness/odin/gsbench`, runnable, since a CPU with a faster gather could change the order.
8. **What the caller pays.** mirai's multigrid keeps its list of cells and an array of six weights a
   cell; it would move to the split layout whole. `Minimal`'s `vof_relax_pressure` updates faces, not
   cells, and `vof_viscous` relaxes faces by parity: neither fits these kernels, and each needs a
   prototype of its own.
9. **Reference for the header:** none. The loops are mirai's, and the split of the colours was arrived
   at here by measuring it against the other two layouts. If a publication with it is found, the header
   cites it (docs/NAMING.md, section 4).

**O10, the design (2026-12-23, approved by the maintainer; written on 2026-12-24).**

```
nvol_biquad8_f32(x, coeffs, state, stages, frames)
```

- `x` holds `frames` rows of 8 f32, one a filter; `coeffs`, for each stage, five rows of 8 (b0, b1, b2,
  a1, a2); `state`, two rows of 8 (z1, z2). AVX2 runs a row at a time, SSE2 and NEON two halves.
- The same bits: one rounding an operation, in the scalar's order: (b1 x - a1 y) + z2.
- All eight filters have the same number of stages. The caller groups its lines by their count, as
  mirai already chooses among 3, 4 and 5. An identity stage would change the sign of a zero.
- A caller whose lines are apart transposes with O5's kernel, `nvol_transpose_strided_f32`: `frames` x 8 in, 8 x `frames` back.
- No new primitive: sums, differences and products of f32.

What writing it settled, each by a measurement (the [report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o10-the-kernel) has the tables; cycles
a row of 8, AVX2, NVOL's assembly):

- **z1 in a register, z2 and the coefficients in memory.** z1 waits for four operations of the row before, 16 cycles, and
  that chain is the floor up to 3 stages. Through memory it is 22. z2 is wanted a row later, so its trip delays nothing.
- **The stages of an iteration work on different rows.** With the rows in order, 4 stages take 22.02 cycles a row and 5 take
  28.06; staggered, 19.63 and 23.34. The floor is 18 and 22.5. At 3 stages it is 18.22 against 17.12.
- **z2 in registers too was rejected.** At 4 stages it gains 3 % in Clang's C and nothing in the assembly (on SSE2 4 % and
  6 %), and loses 15 % in GCC's C, which keeps part of the state on the stack. The forms are in `archive/biquad8_forms.py`.
- **Passes of at most 5 stages,** the most a client has. Other counts go in several, none under 3 stages, since a pass of 1
  costs 15.95 cycles and one of 3 17.12. A pass of 6 would fit in 16 registers and take 27.64 cycles, where two of 3 take 34:
  left out, since nobody has 6 and the code of a pass grows with the square of its stages.
- **Under 4 rows, a row at a time,** with the state in memory: the stages have too few rows to spread over.
- **SSE2 does not always take two halves in turn.** Up to 3 stages both go in one iteration (30.90 cycles against 33.79 at
  3); from 4 on, one after the other (50.49 against 54.77 at 5). NEON always takes both, since its 32 registers hold
  them; that is a count of registers, not a measurement.
- **The order of the factors.** On AVX2 the coefficient is the second one, which NVOL's assembly then takes from memory: 30 % fewer
  instructions, and at 5 stages 5 % fewer cycles. On SSE2 it is the first one, which saves a copy.
- **Subnormals.** The kernel leaves MXCSR and FPCR alone, so its bits are the scalar loop's in either mode. In the default
  mode one filter that decays to silence makes the bank take 126 times longer, and the gain over the scalar loop is gone. The
  kernel's docstring tells the caller to set the flush; mirai's mixer already does.
- **NaN.** Which one results is not specified, as in every f32 kernel here (`nvol/floats.py`). It stays in its filter.
- **Where the arrays lie changes the time, not the bits.** `coeffs` and `state` at one offset within a page of 4 KiB cost
  6-13 % on AVX2, arrays off 32 bytes up to 17 %, both 35-39 %.

**O10, the arrays of the parity benchmark (proposed with O10, approved and done on 2026-12-24).** `parbench` in Rust and in Odin did not align its
work arrays, and `bench.c` did. In O10, whose `coeffs` and `state` then lay at one offset, that made them look 18-28 % slower than the assembly.

- The three programs now take every array at the same place of a block aligned to a page. `parity.sh` compares the places that each
  build prints before it measures anything.
- **It was the cause of the 19 % and 23 %** more cycles that O5's report had for Rust and Odin at 256 x 256, and of the 24 % of the FFT of 1024 points: their arrays lay 16 bytes past a multiple of 64.
  With them in place Rust and Odin take 6-7 % fewer cycles than the assembly at 256 x 256, and are level with it in the FFT
  ([report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#the-languages-with-their-arrays-at-the-same-places), with every family measured again).
- What it left: `transbench`, `fftbench`, `gsbench` and `obench`, which measure O5, O2-O4, O12 and O7 against mirai's loops, have arrays 8 bytes past a multiple of 16. With aligned ones
  O5 gains 2.98× over the best loop in blocks at 128 x 128, not 1.95×. Their published numbers stand for such arrays and were not measured again.

**O11, the design (2026-12-23, approved by the maintainer and written the same day).**

```
nvol_mollify27_row_f32(out, field, solid, near_wall, stride_y, stride_z, n)
```

- A row of `n` cells along i, any `n`. `field` and `solid` (u32 masks, all ones a wall) are padded with
  one cell of wall on every side; `near_wall` is a byte a cell, not 0 where one of its 27 neighbours is
  a wall. The walls do not move, so the caller makes `solid` and `near_wall` once.
- A vector with no wall near adds its 27 terms from straight neighbours. Any other takes, for each
  term, the first of (di,dj,dk), (0,dj,dk), (di,dj,0) and (0,dj,0) that is not a wall, else the cell
  itself, by selects.
- The same bits: the terms in the scalar's order (dk, dj, di from -1 to 1), then a product by 1/64,
  which rounds as the division by 64 does.
- Not taken: the separable form, [1 2 1] three times. It has 9 terms, but other bits.
- No new primitive.

What writing it changed:

- **38 selects a vector, not 108.** The design had four for each of the 27 terms. The choice among
  (di,dj,0), (0,dj,0) and the cell itself does not depend on dk, so it is made once for the nine
  (di, dj): 8 selects, and 30 more for the slabs k - 1 and k + 1.
- **The tail.** The design did not say what a row does past its last whole vector. mirai allows any
  number of cells from 8 to 32, so the last vector backs up to end with the row, and computes again
  cells already written. For that `out` must be apart from the inputs. A row under 8 goes to the SSE2
  code on AVX2, and one under 4 goes a cell at a time. Nothing is read outside cells -1 to n of the
  nine rows.
- **The vectors with no wall near have a loop of their own, and a select is y ^ ((x ^ y) & mask).** With
  both ways as the arms of one branch, GCC 16 loads the 27 neighbours before it and spills them. A row
  of 32 with a wall at each end, AVX2, in cycles of GCC's C: 458 with one branch, 357 with the loop,
  346 with the select too. In Clang's it goes from 308 to 322, and in NVOL's assembly from 337 to 333.
  (Before the next change, which adds 1 % to each.)
- **A sum equal to 0 is cleared.** The scalar starts at +0, so 27 terms of -0 give it +0. The first
  version added the +0 too, and MSVC removed the addition, under `/fp:strict` as well
  ([TOOLCHAINS](TOOLCHAINS.md), T26). The sum now starts at its first term, and a mask clears it where
  it equals 0.
- **Two names.** `f` is `field`: Odin's dispatcher has a local `f`, which hid the parameter and did not
  compile. `near` is `near_wall`: `near` is a macro of `windows.h`.

**O13, the design (2026-12-23, approved by the maintainer; written on 2026-12-24).**

```
nvol_minmod_slopes_f32(out, west, mine, east, dx, theta, n)
nvol_shallow_velocity_f32(out, h, q, eps, n)
```

- The caller mirrors the neighbours that are walls into `west` and `east` first, as it does today.
- New primitives: f32 min, max and square root (O12 brought the division and the comparison). min and
  max only meet operands of one sign, none of them 0; their result with a NaN or two zeros is not
  specified.
- The velocity gains little, so it goes last.

What writing it changed, each by a measurement (the [report](benchmarks/2026-12-23-phase-o-prototypes-i5-7400-windows.md#o13-the-kernels) has the
tables; cycles a cell of NVOL's assembly, rows of 32 cells):

- **Two divisions a slope, not three.** x -> theta (x / dx), each step rounded, never decreases, so the lesser of the two
  one-sided slopes is that of the lesser difference, bit for bit. 1.77 cycles on AVX2 against 2.15.
- **One sign for the three slopes.** Where the one-sided ones agree in sign the central one has it too, or is 0. Its sign comes
  off the three differences, one least serves both signs, and it goes back on. The design, which took both signs, takes
  3.57 cycles with a comparison and a select for each least and greatest; with minps and maxps it was not measured.
- **vminf32 is a new primitive, and there is no vmaxf32,** which nothing would use. The least by a comparison and a select, with what
  there was, gives the same bits and takes 2.29 cycles on AVX2 (+29 %) and 3.90 against 2.94 on SSE2 (+32 %).
- **vminf32's contract.** It says one thing more than the design: a NaN in the second operand gives a NaN. minps, fmin and
  the comparison Odin uses all do, and it saves the kernel a comparison. A NaN in the first alone, or two zeros of unlike
  sign, give either operand. The interpreter cannot refuse them, for a lane whose result is discarded may meet them. It gives one answer or the
  other (`min_other`), and the kernel's test runs with both.
- **One division a velocity.** Both forms are quotients, so the numerator and the denominator are chosen first: 1.47
  cycles against 2.01 on AVX2, a tie on SSE2 (2.31 and 2.33).
- **No root while the row is deep.** The row starts with the division alone and takes the whole formula from the first vector with a cell
  under the threshold to its end. A row with no dry cell takes 0.82 cycles. A row with a shore, at an unforeseen place, pays a branch mispredicted:
  2.35. A test in each vector is as good there and takes 3.08 against 2.08 with one cell in 7 dry, on SSE2 7.62 against 3.62. With a shore in more than
  about four rows of ten, the root in every vector would be faster.
- **A slope is never a NaN.** The scalar's comparisons fail with one, and it gives +0; so does the kernel, to the bit.
- **No division by 0 that the scalar does not make.** The design computed both branches, and q / h of a dry cell divides by 0,
  which sets the flag of the exception. Choosing before dividing leaves nothing to discard. The other flags may differ.
- **dx, theta and eps are the bits of an f32 in a u32,** since the IR has no f32 scalar (O1).
- **The tail** backs up, as O11's: `out` is apart from the inputs. A row under 8 goes to the SSE2 code, one under 4 a cell at a time.

**O13, open: the velocities of two discharges over one depth (a proposal, waits for the maintainer's approval).** mirai's step
asks for hu / h and hv / h of the same h, four times a cell. `nvol_shallow_velocity2_f32(u, v, h, hu, hv, eps, n)` would compute h^4, the
root and the choice of the denominator once. By the divider alone (vdivps 5 cycles a vector, vsqrtps 6) a pair would take 16 cycles where there is a
dry cell, against 22 for two calls, and the same 10 where there is none: an estimate, not a measurement. The velocity is 4 % of a step, so the advice is
to wait until mirai's step goes by rows.

**O13, shallow sheet** (`fluid_shallow.odin`, `shallow_minmod`, `shallow_velocity`, the
loops of `shallow_step`; Kurganov & Petrova 2007, eqs. 3.18 and 3.24):

```odin
// minmod(theta*back, middle, theta*ahead): the least in size when all three agree in sign, else 0
a,b,c:=SHALLOW_THETA*back,middle,SHALLOW_THETA*ahead
if a>0 && b>0 && c>0 {return min(a,b,c)}
if a<0 && b<0 && c<0 {return max(a,b,c)}
return 0
// velocity: q/h where h^4 >= eps, else sqrt(2) h q / sqrt(h^4 + eps)
```

- Lanes go along a row of 32 cells. Both branches are computed and blended by masks.
- Same bits: `sqrt` and `/` are correctly rounded on every path, and h·h·h·h keeps its order.
  min and max of signed zeros and NaN must follow Odin's `min`/`max`, not the instruction's
  operand order.
- It is the smallest gain of the five (a 32 x 32 grid). It goes last.
- Measured ([report](benchmarks/2026-12-21-fluid-gallery-candidates-i5-7400-windows.md)): the minmod
  34 % of a shallow step (47 % with its slopes), the velocity 4 %; but the step is 0.55 ms a tray,
  the least in absolute time.
- The step goes cell by cell today. These kernels need it by rows: the level, hu and hv of a row and of its neighbours, with the
  walls mirrored first. Nothing was measured inside mirai.

### Audit 2026-12-03 (A1-A45)

A reading audit of the whole project (no benchmark), in `docs/AUDIT_2026-12-03.md`: 45 items,
each checked against the code; the order of the fixes is its section 6, the state of each item
its section 7. **Closed 2026-12-20.**
- **Done (2026-12-03 to 12-10):** A1-A15, A17-A23, A25, A39, and the x86 part of A16 and A26.
  Each on its own `fix/` branch with a red check, merged to `main` (`4bd4555` to `5f2bb95`).
- **Done (2026-12-19 to 12-20):** A24 (`0c51367`), A16's rest (`fde64cc`) and A26's rest
  (`1b2f682`). On the way, `test_lane_lowerings[avx2]` crashed under GCC 16.2.1: a miscompile
  of `permute2x128(a, b, 0x32)` into an aligned load, recorded as T17 in `docs/TOOLCHAINS.md`
  and avoided in `nvol/lanes.py` (`7130c2c`). A28-A30 (`2d76393`): C's u8 `shl`, the signed
  `hsum64`, `last_offset64`'s contract. The rest of the latent items: A27 (`3ebcf8c`), A31-A33
  (`cfcdab4`), A34 (`17260dd`), A35-A36 (`7b7d388`), A37 (`74049fd`), A38 (`432d67a`). On the
  way, A27's check caught the asm fuzz generating unread call results (the calls had never
  run), and A31's first version made every first region read-only, which the ciphers and
  `wipe` write into.
- **Done (2026-12-20), the docs:** A40 (`97f6660`: valgrind carries undefinedness through a
  cmov and reports only a later branch or address), A42 (`03e0161`), A43 (`3a7ebc0`), A44
  (`519feff`: TOOLCHAINS T18-T22), A45 (`47ba825`).
- **Won't do:** A41 (the maintainer, 2026-12-10). The compared projects get no
  THIRD_PARTY_NOTICES entry: NVOL measures itself against them and owes them nothing. The
  final item below (academic citations) takes its place.

### The verify's length (2026-12-10)

**2026-12-21:** the full verify had grown to about 2 h 20 min. The cause was not the test count
but a quadratic clash check in the asm register allocator, which the constant-time AES
fallback's large functions exposed; fixed in `5e7e3df` (generation 27 min -> 487 s, `nvol check`
981 s -> 214 s, output byte-identical). The problem, how to tell whether a copy has it, and the
fix are in [DESIGN.md](DESIGN.md), "The register allocator's quadratic clash check".

The maintainer asked whether about one hour per verify is justified, given that a change is
meant to be checked one SIMD algorithm at a time. The last `--changed` run (`5f2bb95`, audit
A16-A26) took 3967 s:

| Step | s | Share |
|---|---|---|
| asm-a64 (QEMU) | 1377 | 35 % |
| pytest | 1025 | 26 % |
| c-clang | 519 | 13 % |
| c-msvc | 395 | 10 % |
| asm-sysv | 355 | 9 % |
| ct, check, the other seven | 296 | 7 % |

**Findings:**
- **For a cross-cutting change the hour is justified.** The audit fixes touched the IR, the
  backends, the harness and shared tests: every language, every forced path and both arches
  really are affected, and A1-A3 got through precisely because a part of that matrix was not
  run.
- **For a change confined to one kernel it is not.** `--changed` selects steps by file, not by
  algorithm: any file under `nvol/` or `tests/` selects almost every step, and every step runs
  its whole suite. A change to `nvol/kernels/poly1305.py` therefore runs memchr, memmem, Teddy
  and byteset again, in every language, under QEMU too.
- **The steps run one after another.** The Windows steps (pytest, c-msvc, c-clang) and the WSL
  ones (asm-sysv, asm-a64, ct) share no state.

**Proposals** (verify-1 to verify-4; **done 2026-12-20** in `harness/verify.sh`: the scope and
`--plan`/`--plan-files`, `PARALLEL=1`, `harness/logs/`, the full run as the gate; the selection
is tested by `tests/test_verify_plan.py`. `PARALLEL=1` on `check asm ct`: 188 s against 353 s
one after another):
- **verify-1. Scope by kernel.** A change only to `nvol/kernels/<k>.py`, `tests/test_<k>.py` or
  `generated/*` text belonging to `<k>` derives a pytest `-k` and a test list for asm-a64 and
  asm-sysv from a map kernel → tests (poly1305 → poly1305, aead, ct; memmem → memmem,
  differential; …). Anything shared (`ir.py`, `isa.py`, `backends/`, `asm/`, `interp.py`, the
  harness) keeps the full selection. Expected: 10-20 min per intermediate commit.
- **verify-2. Windows and WSL in parallel.** Two groups, the step logs kept apart, the overall
  line computed at the end. Expected: the hour becomes about 35 min, bounded by the WSL group;
  to be measured, since the i5-7400 has 4 cores and pytest already uses xdist.
- **verify-3. Keep the logs.** Each run's `/tmp/tmp.*` directory is lost; the step times and
  failures should go to `harness/logs/<date>-<commit>/`, untracked.
- **verify-4. The full run stays the gate** for closing an item and before a merge to `main`,
  as now. The scoped run is for intermediate commits only.

### Phase 7. What the external reference does and NVOL does not

Since item 10 each new kernel also ships in asm, and a new primitive needs its asm lowering
(x86-64 and, from item 16, aarch64) in addition to the lowering for each language.

39. 1.1e (a): `PrefilterState` saturated in `u32`, like memchr, so that it also matches beyond
    4 GiB.
40. 1.1b: reverse `memmem` (`FinderRev`, `rfind`; `bstr` exposes it). Only for parity with
    memchr: grepper's reverse suffix and inner strategies (its P2, done 2026-11-24) find the
    literal with the forward prefilter and run only the DFA backwards, so they did not need
    it, though grepper's list had said so.
41. 1.1d and 1.2b: `FinderBuilder` options (custom ranker, no prefilter) and Teddy
    `LeftmostLongest`.
42. 1.1c: Shift-Or as a standalone algorithm.
43. 1.7b: wasm32 simd128 (memchr has it).

### Phase 8. Better than the external reference (optional)

44. 1.9: `count` in C. Two accumulators in the kernel lower the asm and Clang, but make GCC
    worse: SSE2 from 264 to 307 cycles, so it was discarded. The asm reassociates the
    subtractions in the lowering. It remains to see whether the C can reassociate without
    losing with GCC. Also 1.11: `memmem_init` 2×.
45. 1.8: AVX-512 / AVX10. The i5-7400 does not have it: correctness is tested with Intel SDE;
    performance is not. It needs 64-bit masks, the same as phase 6 (33).

### Phase 9. Robustness and portability of the generator

46. 2.14 (IR type checker), 2.13 (tests of the passes), 2.16 (aliasing between writes and
    reads), 2.11 (interpreter near page boundaries), 2.3 (Rust lowering, of the scalar
    primitives and of those missing from `test_prims`).
47. 2.6 (atomics in the C dispatch, and the asm's ifunc pointers) and 2.7 (Rust `no_std`).
48. 2.2: iterator, Finder and Teddy glue inside the IR. With that, the glue also ships in asm
    and the C's `asm_kernels` mode shrinks to the CPU checks.
49. 2.10: zero-copy Python binding for read-only buffers.
50. 2.8: CI on GitHub Actions running `harness/verify.sh`, with NASM, and MSVC on Windows.
51. 2.9: formal verification of primitives (z3), and of their asm templates.

### PR 1, phase O (audited 2026-12-22)

[PR 1](https://github.com/mirai-engine/NVOL/pull/1), `feat/oceanography` at `eb89fec`, comes from
a parallel project (mirai's water). It was read whole; the kernels and their oracles raised no
objection. What it lacked, **all done 2026-12-23** when it was joined with phase C:

- ~~O-a~~: pytest failed at its tip. `test_every_function_tested` (audit A9) listed 13 functions
  with no asm case generator; `_ocean` in `tests/test_asm.py` makes them, within each contract.
- ~~O-b~~: the conflicts with phase C, by hand in five files; `generated/` made again.
- ~~O-c~~: `llvm.aarch64.neon.pmull64` declared with `core:simd/arm`'s int8x16_t and wrapped, as
  the other intrinsics. `harness/odin/coexist` passes with `-vet` on the four targets with the
  ARMv8 AES in. Before the join, a program importing NVOL and `core:crypto`'s AES did not build.
- ~~O-d~~: `fft`, `fft16`, `conv` and `conv16` in `harness/verify.sh`'s family tables.
- ~~O-e~~, found by the joined tree's verify: at `-o:none` (Odin's `-debug`) the package did not
  compile ("Cannot select: intrinsic %llvm.x86.aesni.aesdec"). The PR's wrappers carried no
  `enable_target_feature`, and at that level a `#force_inline` body is also compiled on its own.
  Each has its feature now. `tests/odin_prims.py` also learned the PR's primitives, with operands
  within their contracts (its cases held two vectors; `a * b + c` reads three).

- ~~O-f~~: Rust's and C++'s harnesses had no case for the FFT and the correlation, so in those two
  languages they were compiled and never run. Both compare a signature of their outputs with the
  scalar oracles' (`tests/test_signatures.py`), on every path.

Checked and dropped: the PR fences the whole C file with `#pragma GCC optimize
("fp-contract=off")`. With GCC 13.2 `-O2` on x86-64, all 254 functions of its package came out the
same with and without it.

### Every variant of each SIMD algorithm (a rule since 2026-12-21, not yet met)

52. The rule in [CONTRIBUTING.md](../CONTRIBUTING.md) ("Every SIMD algorithm keeps all of its
    implementations") is recorded but not yet applied. It was not scheduled when it was written
    down. It needs:
    (a) an inventory, per algorithm, of every published variant against what NVOL builds, from
    the `docs/*_SIMD_INVENTORY.md` files;
    (b) the variants that are written but not built, and the ones in `archive/` that were
    correct but slower, built again, tested and reachable by name. One example is BLAKE2b's
    AVX2 rows (phase C, C9b);
    (c) a way to select a variant by name in every language besides the dispatcher's default;
    (d) the variants that are missing, written.
53. The naming and attribution rule of [docs/NAMING.md](NAMING.md) (2026-12-21) is recorded but
    not yet applied. It needs:
    (a) a header for every existing kernel (author, reference, lineage, status), its
    first-iteration name kept;
    (b) `Algorithm-EponymYear` identifiers for the existing variants (for example the bitsliced
    AES fallback after BearSSL's `aes_ct64`), with their symbols renamed;
    (c) the header carried into the assembly output, which today prints no `doc`;
    (d) a check in `python -m nvol check` that every variant has a well-formed header and a
    unique identifier.
    It goes with item 52.

### The verify by algorithm family (a rule since 2026-12-21, closed 2026-12-23)

54. The rule in [CONTRIBUTING.md](../CONTRIBUTING.md) ("Tests and benchmarks go by algorithm
    family"):
    - ~~(a)~~ **done 2026-12-21** (`a705ca0`): `bash harness/verify.sh --family <name>`, with a
      family-to-kernels table; `python -m nvol check --kernels`;
    - ~~(b)~~ **done 2026-12-23**: the Rust, Odin, C++ and `ct` harnesses run the family's cases
      only (`NVOL_CASES`);
    - ~~(c)~~ **done 2026-12-23**: `bash harness/bench-family.sh <name>`, every language side by
      side;
    - ~~(d)~~ **done 2026-12-23** (`85f158a`), the whole suite on the VPS, one step after another:

      | Step | `a705ca0` | `85f158a` |
      |---|---|---|
      | `check` | 321 s | 81 s |
      | `pytest` | 1762 s | 774 s |
      | `c-clang` | 1719 s | 580 s |
      | `asm-sysv` | 1147 s | 359 s |
      | `asm-a64` | 6230 s | 1087 s |
      | `ct` | 483 s | 187 s |
      | all of them, with the other six | 12138 s | 3558 s |

      No test was dropped. The causes: the machine code of an ABI was computed again for each
      syntax, in each worker and by five test files (now once, `lower_library` and
      `tests/gencache.py`); the allocator walked every fixed range for each value (now bisected);
      the interpreter and the oracles ran under QEMU (now only the aarch64 code does); `check` and
      `ct` ran one job at a time. Left, if it grows again: the oracles that the emulated suites
      still compute under QEMU, most of `asm-a64`'s 1087 s;
    - ~~(d2)~~ **done 2026-12-23**: a log directory per run (its name ends in the process id);
    - (e) settled: `--changed` stays the mode for bulk work spread over several real machines
      (each one a share of the steps); `--family` is the mode for one machine.

### Cryptography under its reference (from phase C's measurement, 2026-12-23)

55. The bar is the best reference on the i5-7400. These rows are under it, each with its cause in
    [the report](benchmarks/2026-12-23-crypto-i5-7400-wsl.md#the-gaps-and-their-causes), in the
    order they would pay off:
    (a) BLAKE3's single compression in row vectors (-31 % at 1 KiB, -8 % at 64 B), as BLAKE2s's
    rows, with the message schedule by shuffles of loaded vectors;
    (b) BLAKE2b's rows with the same kind of schedule (-13 to -27 %; C9b), and BLAKE2s's under
    GCC (-7 %);
    (c) a VEX form of the `aes` ISA, taken by its own CPU check: AEGIS-128L in Rust, Odin and
    the asm (-13 to -35 %), and in any C built without `-march=native`;
    (d) Poly1305 on one short message (-23 to -41 % at 64 B): a scalar path in radix 2^64, which
    needs an add-with-carry primitive that stays constant time in every backend;
    (e) the AES fallback's round keys turned into bit planes once per call (-28 %);
    (f) BLAKE3's AVX2 `hash_many` with fewer stack references (-11 to -23 %);
    (g) AES-128-GCM's stitched step (-8 to -12 %);
    (g2) not cryptography, found by `bench-family.sh` on 2026-12-23: NVOL's own assembly of
    `conv13_q15` took 40 % more cycles than every compiled language (AVX2, at every size; 27 %
    on SSE2), with 18 % more instructions; since 2026-12-24, with the splat of a loaded word (O6 above),
    6-10 % more on AVX2 with 0-5 % more instructions, and level on SSE2. Found with the arrays in place (O10 above):
    the asm of `gs7_relax` takes 17-18 % more than Clang's C at 64 and 256 cells on AVX2, with 1-2 % more instructions. Rust's and Odin's f32 FFT of 1024 points, 24 %
    over the asm, was where their arrays lay: closed;
    (g3) not cryptography: the asm of simdjson's stage 1 on citm_catalog.json, +4.7 % on SSE4.2 (three
    state words spilled per block) and +3.3 % on AVX2 (mispredictions) over simdjson's by GCC; and
    two PARITY rows without a cause, P13 and P16;
    (h) causes not found yet: AEGIS-256 (-4 %), Odin's AES-CTR from 16 KiB (-4 to -7 %), and the
    asm's other rows.

### Aside

**Settled:** 1.2c (the unreachable Fat Teddy with a 1-byte mask stays in place, unused, by the
maintainer's decision).

**Blocked by hardware or by third parties:** 2.12 (AMD, real ARM, native glibc, and native
Linux for the frontend counters of item 25), 2.1b (reporting to Odin: the repo owner's
decision). 3.2 is done (`harness/c/compile_commands.py`).

**Closed, no action:** 1.7d (documented differences in which NVOL is equal to or more exact
than the reference); 1.1e (b) and (c) (documented limits: needles of up to 4 GiB, state read
as little-endian). The detail of both is in Done.

### Order of the work

The order in force is the one of "Pending at a glance", set by the maintainer on 2026-12-21. Two
rules of the earlier orders (2026-11-24 and 2026-11-28) still hold:

- phase 6 closes without forcing it: anything found pending inside the phase is resolved first,
  and it closes only with no debts;
- phase 9 is regenerated when it starts, and will likely gain items.

### Where it stands (2026-12-23)

- **Phase C** is closed and on `main` (2026-12-23).
- **Phase 6** is closed (2026-12-23).
- **This file on `main` against the branches.** At a merge, the newest glance is kept, and the
  sections only a branch has (phase O's, on PR 1) are added.
- **grepper** is paused at its `docs/DEBT.md` M2; its features F1-F11, G1 and M1 are done.

### What grepper asks of NVOL (2026-11-26)

grepper's rule: every SIMD step it needs is an NVOL kernel, written and tested here first
(grepper `docs/PARITY.md`, "Pending"). Its open items that need NVOL:

| # | For grepper's | Kernel | State |
|---|---|---|---|
| ~~G1~~ | P1: literal sets Teddy refuses (more than 64, or too short for it) | none | **closed 2026-11-25, no kernel:** as regex-automata, grepper searches them with aho-corasick's leftmost-first automata (a DFA up to 500 patterns, the contiguous NFA past that), scalar, with the prefilter off as upstream has it (grepper `ce6613b`, `197c67e`) |
| G2 | F2: `-E` | UTF-16 (LE, BE) to UTF-8 transcoding, after a BOM sniff | new |
| G3 | F2 and `--json`'s text check | UTF-8 validation | done (36), on `main` since the merge of 2026-12-23 |
| G4 | F6: PCRE2's features on grepper's own engine (decision D1: nothing external) | whatever SIMD steps the ported features need (look-around, backreferences) | unknown until the features are ported; each one asked here when it appears |
| ~~G5~~ | P0: whole-file scans of a mapped file pay its page faults | none | **closed 2026-11-25, no kernel:** grepper already scans a mapped file as fast as rg or faster; `PrefetchVirtualMemory` cost +12 % on Windows and `posix_madvise` changed nothing on Linux (grepper's PARITY, P0) |
| G6 | all of the above | the submodule moved from `0b25227` to the `main` that holds the merged phase 6 | unblocked 2026-12-23, not done |

### After the work list: NVOL in place of other projects' SIMD

An objective of the project, not an option. The maintainer's intention, recorded 2026-11-23
and confirmed 2026-12-10: once phases 6-9 and the extras are done, NVOL replaces the
hand-written SIMD of a set of target projects, with the same process as simdjson. For each
project:
- first an analysis of where its SIMD lives and which kernels and primitives it needs;
- then one `feat/<kind>` branch per kind of feature;
- then the project's own tests, plus counters against its original code.

The target projects are listed in the maintainer's notes, outside this repository; the order
is decided when the work starts. The one group named here is cryptography, whose references
phase C already uses: [libsodium](https://github.com/jedisct1/libsodium),
[intel-ipsec-mb](https://github.com/intel/intel-ipsec-mb),
[BLAKE3](https://github.com/BLAKE3-team/BLAKE3). The extras A and B (ChaCha20, P-384 field
arithmetic) are the first step of that group.

## 1. Parity with ripgrep's SIMD

| # | P | Pending | Detail |
|---|---|---|---|
| 1.1b | P2 | **Reverse `memmem` (`FinderRev`, `rfind`)** | It is not on ripgrep's path (`regex-automata` only uses `Finder::find`), but `bstr` exposes it (`rfind`, `FinderReverse`). Reverse Two-Way + reverse Rabin-Karp; memchr does not use SIMD in reverse. |
| 1.1c | P2 | **Shift-Or (`arch/all/shiftor.rs`)** | The selector in memchr 2.8.3's `memmem/searcher.rs` does not use it, so it is not needed for parity. Only if it is to be offered as a standalone algorithm. |
| 1.1d | P2 | **`FinderBuilder` with a custom *ranker* and `PrefilterConfig::None`** | memchr allows changing the rarity table and disabling the Two-Way prefilter. NVOL always uses the default table and the prefilter enabled, which is what `regex-automata` does (`Finder::new`). |
| 1.1e | P2 | **Documented edge differences in `memmem`** | (a) `PrefilterState` uses `usize` instead of a saturated `u32`: it only differs with more than 4 GiB skipped in one call (item 39). (b) and (c) are closed with no action (see Done). |
| ~~1.2a~~ | — | ~~**Teddy `find_iter` over ~64 B haystacks**~~ (closed 2026-11-22, item 27) | |
| 1.2b | P2 | **Teddy `MatchKind::LeftmostLongest`** | Only LeftmostFirst exists, which is what `regex-automata` uses. LeftmostLongest changes the order of the patterns (by length) at construction. |
| 1.2c | P2 | ~~**Fat Teddy with a 1-byte mask: unreachable**~~ **(left in place by decision, 2026-11-22)** | Fat requires > 32 patterns, and mask 1 with > 16 patterns is rejected, the same as in aho-corasick: `nvol_teddy_fat_avx2_1` is generated but never chosen. The maintainer's decision: it stays in the tree, unused, listed in [archive/](../archive/README.md) as code kept in place (implementations are archived, not deleted: CONTRIBUTING). Removing it was measured first: `.text` 189808 → 185392 bytes (−4416), Teddy and memmem rows within noise. Allowing mask 1 with Fat for 17-64 one-byte patterns is not taken: build would return a searcher where aho-corasick returns none, which breaks a stated parity point. |
| ~~1.5~~ | — | ~~**`first_non_ascii` without a benchmark against `bstr`**~~ (measured and closed 2026-11-22, item 29) | Left: what each language's wrapper returns when there is no non-ASCII byte, the maintainer's decision. |
| ~~1.6~~ | — | ~~**Byte-by-byte fallback below 16 bytes**~~ (closed 2026-11-22 with the SWAR kernel, item 28) | |
| 1.7a | P1 | **NEON: performance unmeasured on real hardware** | Result parity is tested on aarch64 under QEMU (`harness/run-aarch64.sh`), but QEMU cannot measure speed. `bench`, `membench` and `tedbench` still need to run on an ARM64 machine (Apple M*, Graviton, Raspberry Pi 5, Windows on ARM). |
| 1.7b | P2 | **wasm32 simd128** | memchr and aho-corasick do not use it on native ripgrep's path; it does exist in memchr (`arch/wasm32`). Add it as an ISA if grepper is wanted in WASM. |
| 1.8 | P2 | **AVX-512 / AVX10** | memchr does not use it; it would be "better than ripgrep". It requires 64-bit masks (today `MASK` is u32). |
| 1.9 | P2 | **An even faster `count`** | Tested (item 15): two accumulators in the kernel lower the asm (140 → 131 cycles at 4 KiB AVX2) and Clang (136 → 123), but make GCC worse (SSE2: 264 → 307 cycles), so it was discarded. The asm reassociates the subtractions in pairs in the lowering, like GCC. It remains to see how to give the C the same without losing with GCC (item 44). |
| ~~1.13~~ | — | ~~**ugrep: UTF-8 validation**~~ (the kernel is `nvol_utf8_valid`, item 36, on `main` since 2026-12-23) | AVX-512BW stays out until there is hardware (1.8). |
| ~~1.17~~ | — | ~~**simdjson (phase 6, items 33-38)**~~ (closed 2026-12-23) | simdjson 5.2.0 runs on NVOL with the same results: `harness/simdjson-e2e`. |
| 1.11 | P2 | **`memmem_init` can be 2× faster** | Inlined by LTO, building a 40 B Finder took 114 ns in one binary and 301 ns in another; now it is `noinline` and takes ~230 ns (memchr: ~240-255 ns). See what LLVM did in the 114 ns case (did it vectorize the rarity scan or the byteset?) and bring it into the IR. |

## 2. Generator (IR, interpreter, backends)

| # | P | Pending | Detail |
|---|---|---|---|
| 2.1b | P2 | **Odin compares pointers as signed and without `inbounds`** | Odin emits `icmp sle ptr` for `a <= b` with multi-pointers (and `jle` in the asm), and all its pointer arithmetic (`p[n:]`, `&p[n]`, `intrinsics.ptr_offset`) as `getelementptr` without `inbounds`, which is what confused LLVM 20's LSR (see Done, memchr_iter). It also does not allow aligning functions (`@(align)`) or passing LLVM options such as `-x86-branches-within-32B-boundaries`. It should be reported upstream. It has no effect on x86-64/aarch64 in user space (addresses < 2^63), but it must be kept in mind if the code runs in kernel space. |
| 2.1c | P2 | **Odin on aarch64: performance unmeasured on real hardware** | Result parity tested under QEMU (`harness/odin/run-aarch64.sh`). |
| 2.16 | P2 | **`Store64` without alias analysis** | The IR allows writing through `MPTR` and reading through `PTR`; nothing stops a kernel from reading what it just wrote through another pointer. Today only `nvol_memmem_init` writes, and into its own buffer. If this is generalized, document or check that the write and read regions do not overlap (the interpreter could mark them). |
| 2.14 | P1 | **Type comparison when lowering `bool` in C** | In C, `bool` is printed as `int`; comparisons such as `small == 0` work, but there is no type check in the IR that prevents mixing `bool` with integers. Add an IR *type checker* before printing. |
| 2.13 | P2 | **Dead `let` elimination is a pass without its own tests** | `ir.prune_unused_lets` was added when moving to the raw signature (there was an unused `len`). It is only tested indirectly; add unit tests for the IR passes. |
| 2.2 | P1 | **Glue outside the IR** | The iterator, Finder and Teddy glue is handwritten per language (`iters.py`, `finder.py`, `packed.py`, and the API part of `odin.py`), tested by the harnesses but not by the interpreter. With mutable structs in the IR it could be generated and verified once. |
| 2.3 | P1 | **Primitive lowering: Rust and the scalar ones are missing** | `tests/test_prims.py` already tests each vector primitive × {SSSE3, AVX2} in **C** against `PrimDef.ref` (300 random vectors each). The same is missing for the **Rust** backend and for the scalar primitives (`first_offset`, `popcnt`, `load16u/32u/64`). |
| ~~2.4~~ | — | ~~**MSVC path half tested**~~ (closed 2026-11-22: the native C suite runs with `cl /W4 /WX`, step `c-msvc`) | The C prelude has branches for MSVC (`_BitScanForward`, `__cpuidex`, `_xgetbv`). Tested: the C++ header compiles with `cl /std:c++20 /W4 /WX` in two linked units and runs (item 6; it used to give C4141, repeated `inline`); the C in `asm_kernels` mode compiles with `cl /W4 /WX`, links with the NASM object through `link.exe` and passes the smoke test (the `asm` step of `verify.sh`, item 10). The full C (the kernels with MSVC intrinsics) under the pytest suite is missing (item 21). |
| ~~2.5~~ | — | ~~**C suite not run with Clang**~~ (closed 2026-11-22: the whole suite runs with Clang, step `c-clang`) | The generated C already compiles with Clang 21 (AArch64, and x86 linked from Odin), but `pytest` only runs with GCC 13.2. The compiler in `tests/` still needs to be parameterized and the suite run with Clang. |
| 2.6 | P1 | **CPU cache and ifunc pointers without atomics in C** | `nvol_cpu_avx2_cache` and the `*_ptr` variables are plain variables written from several threads (a benign race on x86, but UB under C11). Use `_Atomic`/`stdatomic.h` in C11 or `InterlockedExchangePointer` in MSVC; keep the C99 version as an option. Rust already uses `AtomicPtr`. ~~The Odin package has the same plain globals (`nvol_cpu_bits`, the `*_ptr` procedures), to be made `intrinsics.atomic_*` loads and stores.~~ Done 2026-12-23: relaxed atomics, and the test hook only with `-define:NVOL_TESTING=true` (`harness/odin/race`). C and the asm glue are open. |
| 2.7 | P1 | **Rust requires `std`** | `is_x86_feature_detected!` comes from `std`. For `no_std`, detection must use `core::arch::x86_64::__cpuid` (as memchr does) behind a cfg. |
| 2.8 | P1 | **No CI** | GitHub Actions is missing: `python -m nvol check`, `pytest`, the harness's `cargo test`, the C++ smoke test, and checking that `generated/` is up to date with the generator (empty diff). |
| 2.9 | P2 | **Formal verification of primitives** | Design plan: prove lowering ↔ `ref` equivalence with bitvectors/SMT (z3) for the pure primitives. |
| 2.10 | P2 | **Python binding copies read-only buffers** | A read-only `memoryview` that is not `bytes` is copied once (`_buf`). Avoidable with `ctypes.pythonapi.PyObject_GetBuffer`. |
| 2.11 | P2 | **The interpreter does not test alignments > 64 or high addresses** | It uses bases `0x10000 + [0,64)`. Add cases near page boundaries (4 KiB) to document that reads never cross outside `[start, end)`. |
| 2.12 | P2 | **More sizes/CPUs in benchmarks** | Only the i5-7400, on Windows and on Linux (WSL2 Alpine, musl; the ugrep and rapidjson e2e and the counters run there; WSL2 Arch, glibc, for ripgrep and the frontend counters). AMD (Zen) and real ARM are missing, and glibc's own `memchr` has not been compared yet. |

## 3. Tools

| # | P | Pending | Detail |
|---|---|---|---|
| 3.2 | P2 | ~~**Index of the generated C**~~ **(done 2026-11-22)** | `python harness/c/compile_commands.py` writes `compile_commands.json` at the repo root (ignored by git) for the four C translation units of `generated/` (the portable C and the glue of NASM, MASM and GNU as), with the suite's flags. The paths are absolute: a relative `directory` is not resolved against the database's folder (clang-check: "Compile command not found"), so it cannot be committed as generated output. Checked with `clang-check -p` from another directory: both units parse with no diagnostics. |

## 4. Assembly backends

| # | P | Pending | Detail |
|---|---|---|---|
| 4.1 | P1 | **NASM, MASM and GNU as** | Requested to validate the lowest level without a compiler in between. A common code generator (instruction selection from the IR, register allocation, System V and Win64 conventions, dispatch) and three printers: NASM (done, item 10), MASM (`ml64`) and GNU as in AT&T syntax (done, items 11-13); then aarch64 in GNU as under QEMU (done, item 16). The same differential tests as the C; performance equal to or better than the best compiler (items 11-18). |
| 4.2 | P1 | **The assembler as the internal reference** | Once mature (item 18), each language is compared against it, kernel by kernel, and every difference is explained in the parity log (items 19-24). It serves to find problems in the languages, their compilers and their toolchains, and to be able to fix and patch them without depending on their maintainers (toolchain log, item 21). |

Design of 4.1. Done: x86-64 in NASM (item 10), MASM (11) and GNU as (12), and aarch64 in GNU
as (16); see Done. What remains is maturity (items 17-18):

1. **Machine IR.** Each IR function is lowered to a linear list of x86-64 instructions over
   virtual registers (64-bit integers and vectors), with labels and conditional jumps on the
   flags. Expressions are walked as a tree. Selection folds the usual patterns:
   `[base + index + displacement]`, `lea` for pointer arithmetic, `test` instead of
   `cmp 0`, immediate constants. Each primitive has its sequence per ISA:
   - `splat`: `vpbroadcastb` in AVX2; `imul 0x01010101` + `movd` + `pshufd` in SSE; a
     constant comes from `.rodata`, as in GCC.
   - `first_offset` and `last_offset`: `bsf` and `bsr`, valid because the mask is never zero,
     and not `tzcnt`/`lzcnt`, which require BMI.
   - `popcnt`: the instruction in the SSE4.2 and AVX2 functions (every CPU with those ISAs has
     it); the SWAR sequence in the others.
2. **Register allocation.** Linear scan over live intervals, which extend over the whole loop
   when a value crosses the back edge. There are 15 integer registers and 16 vector
   registers. What lives across a call goes to a callee-saved register or to the stack.
3. **Conventions.** System V (Linux, WSL) and Win64. Win64 preserves `rdi`, `rsi` and
   `xmm6-15`, and each save goes into the prologue only if the register is used.
4. **Calls.** The ifunc pointers (the resolver calls the `nvol_cpu_*` functions of the C glue,
   which does `cpuid` + `xgetbv` and stores the cache), the function tables and the indirect
   calls of the *visitor*.
5. **Three printers** over the same list: NASM (Intel), MASM (`ml64`: `PROC`/`ENDP`,
   `xmmword ptr`) and GNU as (AT&T: reversed operand order, suffixes, `%`).
6. **Tests.** Each output is assembled and linked as a DLL (Win64) or `.so` (System V in WSL),
   and runs the same differential suite as the C through `ctypes`. Performance is measured
   against GCC's C with the same benches.
7. **aarch64** in GNU as, tested under QEMU (emulated: correctness, not speed).

## Done (for reference)

- **The C suite with Clang and with MSVC (item 22, 2.5 and 2.4).** `tests/conftest.py`
  takes the C compiler from `NVOL_CC`. With `clang`, every C build of the suite uses it (it
  takes gcc's flags). With `cl`, only the native library of the `native` fixture does: it is
  built by `cl /O2 /W4 /WX` in vcvars64's environment (`harness/asm/build_msvc.build_dll`,
  factored out of the asm step's build). Two new `verify.sh` steps:
  - `c-clang`: the whole suite with Clang (`harness/c/run-clang.sh`, in WSL Alpine, clang
    22.1.3): 538 passed;
  - `c-msvc`: the native C suite with MSVC, Visual Studio 18, on Windows: 76 passed. The DLL
    carries MSVC's Rich header, so it is cl's and not gcc's.

  Red check: one constant of the SWAR bit count changed (0x55555555 → 0x55555554, in both
  compilers' branches) fails both steps.

- **Parity: the bit count in the C and Rust kernels (item 20, P1).** The first parity run
  (`harness/parity`, item 19) put gcc count_parity 4 KiB SSE2 at 2298 cycles against the asm's
  793, and rust count_parity 4 KiB AVX2 at +112 %. Two causes. `target("avx2")` and
  `target_feature(enable = "avx2")` do not enable POPCNT, so the AVX2 kernels counted bits in
  software. And on SSE2, GCC's `__builtin_popcount` is a call to libgcc's `__popcountdi2`.
  Now the AVX2 and SSE4.2 targets add `popcnt` (every such CPU has it; the dispatch and the
  asm already assume it). The C counts with the SWAR idiom, which gcc 16 and clang 23 turn
  into `popcnt` in a popcnt-target function (and in what is inlined there) and keep inline
  elsewhere; checked in a two-function test. After: gcc count_parity 4 KiB SSE2 1102
  (+39 %, the SWAR count, P8), rust count_parity 4 KiB AVX2 −8 %, gcc count 16 B AVX2 +6 %.
  A byte table, as the asm does it, was tried first. It was better for Clang on SSE2, but it
  stays a table when the SSE2 kernel is inlined into the AVX2 entry (gcc count 16 B AVX2
  +55 % cycles).

- **The parity tool (item 19).** `harness/parity/parity.sh`: seven builds (asm, gcc, clang,
  g++, clang++, Rust with LTO, Odin `-o:speed`) over `bench.c`'s operations, sizes and inputs,
  per call with `perf stat`, in WSL Arch (gcc 16, clang 23.1.5, odin dev-2026-10). Rust and
  Odin have twins of `bench.c` (`harness/rust/src/bin/parbench.rs`,
  `harness/odin/parbench`). C++ compiles `bench.c` itself over `nvol::raw`
  (`harness/parity/bench_cpp.cpp`). The table is in `docs/PARITY.md`.

- **`lea` for `(x << k) + y` (item 17).** The Rabin-Karp hash step `(h << 1).wadd(b)` was
  `shl r9d, 1; add r9d, ebx`, where Clang writes `lea edx, [r11 + rdx*2]`. x86 instruction
  selection now emits one `lea d, [y + x*2^k]` for `add`/`wadd` of a `shl` by 1-3, in u32 and
  u64. A 32-bit `lea` keeps the low 32 bits and zeroes the rest, the same as the wrapping
  pair. 20 sites (memmem's `rk`, `rk_oneshot` and `init`, the entries, Teddy). encode now
  sizes a 32-bit `lea` without REX.W: `test_lengths_match_gnu_as` caught it, and with jump
  targets as offsets the wrong length had broken the System V run. Counters, best of 5,
  HEAD / new / HEAD again:

  | row | instructions | cycles |
  |---|---|---|
  | teddy 16 B AVX2 | 412.98 → 393.99 | 98.21 / 94.11 / 98.19 |
  | teddy 16 B SSSE3 | 412.98 → 393.97 | 97.90 / 94.24 / 98.19 |
  | memmem 16 B AVX2 | 232.98 → 225.03 | 60.02 / 60.03 / 60.37 |
  | memmem 16 B SSE2 | 230.96 → 222.95 | 68.15 / 67.76 / 67.93 |

  memmem 64 B-4 KiB SSE2 got worse (+7 to +13 %) on paths that never run the hash. With
  HEAD and new both regenerated with every loop head 32-aligned they are level or better,
  so it is placement (logged). The control also shows that memmem 4 KiB SSE2 swings
  676-807 cycles on placement alone.

- **Rare regions out of line, after allocation (item 17).** Inside a loop, an arm that loops
  or returns itself (a search kernel's candidate check) was laid out in place, so the
  common path jumped over it to the latch every iteration. `regalloc.layout_rare` now moves
  each `jcc L; region; L:` out of line after the allocation: the jcc inverted to `R`, and
  `R: region; jmp L` after the function's ret. The loop runs its common path straight into
  the latch. Only the order changes. Done in the lowering, before allocation, the jump back
  had split the allocator's regions (the memmem attempt above); after it, it is plain
  layout. x86 91 regions moved, aarch64 96. `.text` 176688 → 177136. 104 rows, best of 5,
  HEAD / new / HEAD again: geomean −0.71 % (noise −0.04 %), 13 rows better than −5 %:

  | row | cycles HEAD / new / HEAD again |
  |---|---|
  | memmem 4 KiB SSE2 | 810.20 / **670.15** / 817.90 (GCC 672.5; but see the correction below) |
  | pair 16 B / 64 B / 256 B / 4 KiB SSE2 | −10 % / −12 % / −10 % / −12.5 % |
  | byteset 4 KiB AVX2 | 317.68 / 287.65 / 323.51 |
  | memchr3 4 KiB AVX2 | 288.51 / 246.09 / 287.79 |
  | first_non_ascii 64 B AVX2 | 16.81 / 13.99 / 16.85 |

  Three rows worse than +5 %, checked with the control (HEAD and new regenerated with every
  loop head 32-aligned): count 64 B AVX2 is noise (15.16 / 15.14, control 11.75 / 11.51);
  first_non_ascii 16 B AVX2 is placement (control 15.99 / 15.98; logged); memmem 4 KiB AVX2
  is **a trade-off**, 378-393 → 423-428 in both layouts. In this bench the AVX2 packed-pair
  loop finds a candidate often, so the region is not rare there, and out of line it costs
  two taken jumps per candidate. Accepted against the SSE2 row's −17 % and the rest.
  Teddy does not move (a predicted taken jump costs little in its loop).
  **Correction (the next commit's control):** memmem 4 KiB SSE2 alone swings between 676
  and 807 cycles on placement (same code, loop heads 16- or 32-aligned). So its −17 % here
  is not shown to be the layout change; that row stays with item 25's position effects.

- **Return tails copied into the jumps to them (item 17).** Every exit of a kernel jumped to
  one shared return (`jmp L1` … `L1: vzeroupper; ret`), where GCC and Clang return in
  place. `regalloc.dup_returns` (after the frame and the cold layout, both targets) replaces
  each `jmp L` to a short return tail (at most 4 instructions ending in `ret`, no label or
  jump among them) by a copy of the tail. It drops the tail when nothing reaches it any more.
  The CFI and the Win64 unwinder already handle an epilogue followed by more code. Returns:
  x86 214 → 1164, aarch64 123 → 558. `.text` 177072 → 176688 bytes (the jumps were as
  long as the copies, and the dead tails go). Over 104 rows (13 operations × 16 B-4 KiB ×
  2 paths, best of 5, HEAD / new / HEAD again): geomean −1.56 % (noise −0.25 %), 17 rows
  better than −5 %, 6 worse than +5 %. The control regenerates HEAD and new with every loop
  head 32-aligned, the same rule for both:
  - **placement:** memchr 16 B SSE2, count 64 B SSE2, first_non_ascii 4 KiB (equal or
    better in the control), logged in the position-loss table ([TRADEOFFS](TRADEOFFS.md)); memrchr 4 KiB AVX2 moves by
    ±8 between runs;
  - **trade-off:** memrchr 64 B AVX2, +1.5-2 cycles in both layouts with the same µops
    (56.1). In HEAD's layout the copied `vzeroupper; ret` brings 4 µops through legacy decode
    (MITE); with aligned loops that goes, but the cycles do not come back. No cause found
    with the counters WSL gives. Accepted: one row against a net gain.

- **count: no SAD setup below one block (item 17).** `count_sad` cleared its 64-bit
  accumulator and ended with its horizontal sum (`vmovq` / `vpextrq` / two adds) on every
  call, even when no 4×V block fits (below 64 B in SSE2, 128 B in AVX2), where the block loop
  never runs. Clang drops that by value range; the asm cannot. Now `len < LOOP` goes straight
  to the vector loop and the overlapping tail and returns. The block path is HEAD's, with
  one compare in front. In the IR, so every backend gets it (GCC 64 B AVX2: 66 → 56
  instructions). Counters, best of 7 to 9, HEAD / new / HEAD again:

  | count | instructions | cycles |
  |---|---|---|
  | 16 B AVX2 | 47.99 → 39.94 | 12.16 / 10.72 / 12.21 |
  | 16 B SSE2 | 53.96 → 44.01 | 12.82 / 10.80 / 12.15 |
  | 32 B SSE2 | 67.93 → 58.03 | 17.50 / 14.54 / 16.86 |
  | 64 B AVX2 | 55.97 → 47.01 | 13.40 / 16.82 / 13.74 |
  | 128 B AVX2 | 68.91 → 71.00 | 16.95 / 17.83 / 17.17 |

  The 64 B AVX2 row is slower with 9 instructions fewer, and its µops all come from the DSB
  in both versions (MITE ≈ 0). The position control (the same code with every loop head
  32-aligned) gives 11.02, so it is placement inside the function: logged in the
  position-loss table ([TRADEOFFS](TRADEOFFS.md)). From 128 B on, the block path is +2 instructions (the compare), and
  the cycles stay inside HEAD's own spread (15.8-17.4 at 128 B between identical copies).
  An earlier form (the block, its accumulator and its sum under `if len >= LOOP`) gave
  the same small-size gains, but repeated the test at the loop's entry.

- **A tail call through a function table (item 17).** Teddy's dispatch,
  `return CallTable(...)`, was a call: `blr x9` on aarch64 and `call r8` on x86, with a
  frame kept only for that call (`stp x29, x30` / `sub rsp, 8`) and a return trip back
  through `nvol_teddy_find_raw`. `tail_call` now takes a `CallTable` too. The epilogue runs,
  then `br` / `jmp` to the target, kept in a register that is never callee-saved: on
  aarch64 the first argument register the call leaves free (`br x4`, Clang's code); on x86
  `rax`, computed into it directly (`movsxd rax, ...; add rax, r9; jmp rax`). The function is
  frameless now on all three ABIs, so Win64 has no epilogue for its unwinder to recognize.
  Counters, best of 7, HEAD / new / HEAD again:

  | teddy | instructions | cycles |
  |---|---|---|
  | 16 B AVX2 | 415.09 → 412.95 | 99.02 / 97.94 / 99.14 |
  | 64 B AVX2 | 141.00 → 138.06 | 37.12 / 35.99 / 37.05 |
  | 64 B SSSE3 | 233.00 → 230.04 | 57.00 / 55.86 / 56.90 |
  | 256 B AVX2 | 302.63 → 299.79 | 95.80 / 94.31 / 97.20 |

  −3 instructions and about −1.1 cycles per call on every row.

- **A select instead of a branch for `return c ? x : y` (item 17).** The public index
  wrappers end in `if p == NULL: return NONE; return p - start`. Lower now recognizes an `If`
  whose only statement returns, followed by a `Return`, outside loops, with cheap values
  (constants, variables, a +/- or pointer difference of two) and a plain comparison. It
  computes both values and asks the target for a select:
  - aarch64: `csel`, or `csinv d, y, xzr, cc` when x is all ones: `sub x9, x0, x19;
    cmp x0, #0; csinv x0, x9, xzr, ne`, Clang's code exactly;
  - x86: `cmovCC`. When x is a non-zero constant, GCC's order: y aside, the compare, then the
    constant straight into the result (a `mov`, which keeps the flags), then `cmovne` from y.
    `nvol_memchr` is now GCC's code exactly.

  7 wrappers on each target (memchr family, `first_non_ascii`). aarch64 static count,
  together with the extension change before it: every wrapper 11 instructions against
  Clang's 12; total 8029 → 8008 (+12.5 % → +12.2 % against Clang). x86 counters (best of 7,
  HEAD / new / HEAD again): one more instruction per call (both values computed), and about
  one cycle less on most rows, e.g. memchr 16 B AVX2 17.01 / 15.77 / 17.07, memchr 0 B
  10.77 / 9.90 / 10.91, first_non_ascii 16 B SSE2 17.56 / 16.05 / 17.47.
  **Trade-off:** memchr2 and memchr3 64 B AVX2 are about one cycle worse (15.4-16.0 → 16.2-16.8,
  17.6-17.8 → 18.8-19.2, three rounds). The control moves the wrapper 0, 16, 32 and 48 bytes
  into its line, and the rows do not change (16.4-16.9, 18.6-19.3). So it is the code: the
  `cmov` puts the select's latency on the result, which a predicted branch hides. Accepted:
  the iterators call the raw functions, which have no select, so only a single call pays it.

- **A narrow parameter that is only passed on is not zero-extended (item 17).** Every value
  lives zero-extended, so a function extends its u8/bool/u32 parameters at entry (the ABI
  leaves the upper bits undefined). The public wrappers (`nvol_memchr` …) only hand their
  needles to the raw function, whose own entry extends them again: `and w0, w0, #255` on
  aarch64, `movzx edi, dil` on x86, twice per call. `Lower.forwarded_only` now skips the
  extension when every read of the parameter is an argument of a called (not inlined)
  function, at a parameter of the same type. Removed: 14 in the System V library and the
  matching ones in Win64 and aarch64. The ABI test (garbage in the upper bits through the
  trampoline) catches a seeded `forwarded_only = True`: 9 failures. Counters (best of 7,
  WSL; HEAD, then a second copy of HEAD as the noise control):

  | row | instructions | cycles (HEAD / new / HEAD again) |
  |---|---|---|
  | memchr 16 B AVX2 | 47.98 → 46.99 | 17.03 / 17.48 / 16.46 |
  | memchr2 16 B AVX2 | 56.08 → 54.00 | 16.54 / 15.80 / 15.95 |
  | memchr3 16 B AVX2 | 62.97 → 59.95 | 19.14 / 18.97 / 18.19 |
  | memchr3 64 B AVX2 | 78.04 → 74.91 | 19.03 / 17.93 / 18.12 |

  One instruction per needle and call; the cycles stay inside the noise control's spread on
  every row (24 rows: memchr, memrchr, memchr2/3, count, first_non_ascii at 16 and 64 B).

- **aarch64: the frame in the first save's writeback (item 17).** `a64.frame` opened with
  `sub sp, sp, #N` + `stp x29, x30, [sp]` and closed with `ldp` + `add sp`. Now, when the
  first save sits at `[sp]` and N fits (the pair form reaches -512..504, the single `str`
  -256..255), the save is pre-indexed and its load post-indexed, as Clang does:
  `stp x29, x30, [sp, #-32]!` … `ldp x29, x30, [sp], #32`. The CFI steps are unchanged. A
  pre/post-indexed access stays `str`/`ldr` (the unscaled `stur` has no writeback; GNU as
  refused it). 22 of the 23 frames fold. Static count against Clang -O2 (`a64_static.py`, same
  Clang output): 8051 → 8029 (+12.8 % → +12.5 %); every wrapper −2 (`nvol_memchr` 15 → 13,
  Clang 12; `nvol_first_non_ascii` 14 → 12, equal to Clang), memmem −5, Teddy −3.

- **NASM's ELF output without local-label symbols (item 17).** NASM writes every label into
  the ELF symbol table, and has no option to keep one out (`equ` and `..@` labels are written
  too). A `.L36` after `L.nvol_x:` became the local symbol `L.nvol_x.L36`, and so did the
  `.cfi_end` end labels: 6134 local symbols. perf charged a function's samples to them:
  memmem 4 KiB AVX2 showed 59 % in `L.nvol_memmem_find_entry_avx2.L105` and 20 % in `.L108`.
  Now, in ELF only, the printer writes a jump target as the function's alias plus its offset
  (`jae strict short L.nvol_memchr_sse2 + 227`), from encode's own lengths. The label stays
  as a comment. The function's `size` and the FDE's range are numbers from `code_size`.
  NASM resolves the expression in its own section, so the object is the same: `.text`,
  `.eh_frame`, `.rodata` and `.data` byte-identical, 540 relocations before and after, and
  6134 → 275 local symbols (the `L.name` aliases, the CIE, the tables). perf now gives
  82.8 % to `nvol_memmem_find_entry_avx2`. COFF (Win64) is unchanged.

- **`first_non_ascii` inline for 16-31 bytes in Rust (item 29), accepted with a trade-off.**
  The Rust wrapper (`nvol/backends/rust.py`) checks 16-31 bytes on x86_64 with inline SSE2
  (the baseline): the first and the last 16 bytes, `movemask` each. That skips the dispatch's
  indirect call and the AVX2 entry's `vzeroupper`, which bstr's inlined static SSE2 does not
  pay. Other sizes and architectures go through the dispatch as before. Cycles (`nacount`,
  best of 7, 3 rounds):

  | size | 8 B | 16 B | 20-31 B | 32 B | 64 B | 256 B | 4 KiB |
  |---|---|---|---|---|---|---|---|
  | before | 17.0-17.4 | 11.0 | 12.0 | 12.0-12.2 | 12.7-13.1 | 18.0-19.1 | 123 |
  | after | 16.7-16.9 | **4.0** | **4.0** | 14.0-14.1 | 14.0 | 21.9-22.4 | 100 |
  | bstr | 19.0 | 9.0 | 19.8-32.9 | 10.0 | 12.6 | 22.9-23.0 | — |

  **The trade-off:** 16-31 B −65 %, against 32 B +17 % (40 → 48 instructions, so at least
  partly code) and 64-256 B +8…+20 %. At 64 B the instructions are unchanged, so that row is
  position (Rust's LTO lays out the whole binary anew). 4 KiB moves the other way (−19 %)
  with the same code. Two other forms were measured and are worse: the short path as a
  `#[cold]` function (no gain: 11 cycles at 16-31 B) and as an `#[inline(never)]` function
  (9 cycles, but +25…+33 % from 32 B). The maintainer accepted the inline one.

- **A 2-byte memmem in the asm (item 32).** With a 2-byte needle, the packed pair's two
  offsets are 0 and 1, so every candidate is a match. `nvol_memmem_pp2_<isa>` (`packed_pair(...,
  exact2=True)`) returns the first candidate with no verification. A return inside the scan
  is lowered as a cold exit, so each 16- or 32-byte chunk takes one branch instead of two
  (`je` over the verification loop, then the latch), as ugrep's `chars<2>` does. The entry
  routes `nlen == 2` to it.
  - **Asm-only:** `Function.asm_only` and `If.asm_only` (`nvol/ir.py`), dropped by
    `ir.for_languages` in the C, C++, Rust, Odin and Python backends, so their generated code
    does not change. In C, GCC already gets the general loop close (memmem2 4 KiB SSE2 664),
    and inlined next to it Clang compiled both worse (the 8-byte needle +5…+19 %, 1240 → 1368
    instructions). Called out of line, GCC paid the call at 64 B (+13…+16 %). The interpreter
    runs the asm-only `if`, so `nvol check` tests `pp2` against the oracle.
  - `bench.c` gains `memmem2` (needle "zq", ugrep's `-c zq`).
  - Cycles (asm, 3 rounds). memmem with the 8-byte needle, whose kernel did not change, is the
    position control in the same binary:

    | asm | memmem2 before → after | memmem 8 B before → after |
    |---|---|---|
    | 256 B SSE2 | 73.9-74.4 → 63.5-63.9 (−14 %) | 73.9-74.0 → 73.0-73.5 |
    | 4 KiB SSE2 | 811.7-820.1 → 641.2-647.4 (−21 %) | 811.8-816.9 → 812.6-819.3 |
    | 64 KiB SSE2 | 12385-12479 → 10054-10147 (−18 %) | 12382-12520 → 12353-12474 |
    | 4 KiB AVX2 | 558.4-562.9 → 395.3-404.8 | 560.9-562.3 → 429.9-437.0 |
    | 64 KiB AVX2 | 8154-8383 → 6812-6828 | 8214-8526 → 7122-7251 |

    In SSE2 the gain is all code. In AVX2 the new layout also helps the 8-byte needle (−22 %),
    so about 8 % of memmem2's −28 % is code. No row is worse. The asm now beats GCC's C on the
    2-byte needle (4 KiB SSE2 641-647 against 664).
  - Red check: returning one byte too far gives 12/480 oracle mismatches per architecture and
    12 failed asm tests.

- **memrchr's long loop, exit-first (item 25), accepted with a trade-off.** At 4 KiB AVX2 the
  asm was ~28 cycles behind Clang. The cause is a misprediction at the exit of the unrolled
  reverse loop (~31 iterations): NVOL's rotated shape (`test; jne` to the match, `cmp; jae`
  back) mispredicts it once per call, and Clang's (`cmp; jb` out at the top, `test; je` back)
  does not.
  - `While.exit_first` (`nvol/ir.py`) is a guard that only NVOL's lowering honors. The C,
    Rust and Odin backends and the interpreter ignore it, and their generated code does not
    change. When the guard holds and the body ends in an `if c: ... return`, `Lower` first
    runs a copy in Clang's shape: the exit test at the top, the body, the back edge on `not
    c`, and the match as the fallthrough. Then the rotated loop finishes. The copy is a cold
    region (after the ret, its branch inverted), so a short call falls through.
  - The reverse memchr kernels set the guard on x86 at 32 iterations for AVX2 (4 KiB) and 16
    for SSE2 (1 KiB).
  - Cycles (asm, 3 rounds): memrchr 4 KiB AVX2 148-157 → 125-136 (−12…−18 %; Clang
    117-128). 8 KiB −1…+5 %, 64 KiB −1…+2 %. SSE2 unchanged (±3 %).
  - **The trade-off:** 256 B AVX2 20.0-21.0 → 23.7-24.9 and 512 B 25.6-25.9 → 29.2-29.5.
    Two controls split it: a 10-byte NOP at the guard's place (pure shift) gives +0.9…+1.6
    cycles, and the guard's two instructions +0.4…+0.9 more (≈ 3 %, the real cost of the
    length check). The rest is the copy's own shift of what follows it. Below 128 B the
    check is never reached. The maintainer accepted it: ~15 % on long reverse searches for
    ~3 % on 256-512 B ones.

- **Teddy over short haystacks: the Rabin-Karp (item 27, former 1.2a).** Below Teddy's minimum
  length, `nvol_teddy_slow` tried every pattern at every position. It is now aho-corasick
  1.1.5's packed Rabin-Karp (`packed/rabinkarp.rs`):
  - `nvol_teddy_init` hashes each pattern's first `minlen` bytes (h = 2h + byte, wrapping),
    and sets its bit in one of 64 buckets (`OFF_RK`, one u64 mask each). It also stores the
    hash (`OFF_RKH`). `STATE_BYTES` goes from 1424 to 2448;
  - the search rolls the hash, scans its bucket from the lowest pattern id (insertion order,
    so leftmost-first), and compares the stored hash before the bytes, as aho-corasick does.

  Red check: comparing against `h + 1` gives 38/544 mismatches on x86 and 27/224 on aarch64
  in `nvol check`. Counters (Rust, `tedcount`, cycles per call, before → after, aho):

  | case | 8 B | 16 B | 18 B |
  |---|---|---|---|
  | 1 (8 × 3) | 217 → 47 (59) | 520 → 89 (111) | 27 → 26 (30) |
  | 4 (32 × 5) | 687 → 39 (39) | 2068 → 78 (77) | 2414 → 88 (88) |
  | 5 (40 × 3) | 1113 → 54 (67) | 2613 → 100 (123) | 50 → 50 (69) |
  | 6 (64 × 6) | 935 → 47 (44) | 3351 → 84 (81) | 3953 → 101 (109) |

  The asm (`bench teddy`, both paths) goes from 307 to 55 cycles at 8 B and from 767 to
  100 at 16 B. Instructions are equal or below aho in all 24 rows.

- **One load per vector in the asm (item 25, pair AVX2).** The port counters showed the
  pair loop putting twice the µops on the load ports. Two causes, one defect:
  - `Lower.gen` left foldable vector loads out of its per-statement CSE, on the idea that
    repeating them is free. But each folded operand is still a load µop: `vpcmpeqb ymm1,
    ymm15, [r14 + r12]` against three needles is three loads. Now they are shared, and a load
    with one use still folds (`_fold_loads`);
  - `_member` (`nvol/kernels/byteset.py`) used the loaded chunk in two statements (the low
    and high nibble lookups), so every backend saw two loads. It now binds the chunk with
    a `let` (the C, C++, Rust and Odin get one `loadu` instead of two).

  Static count on x86 System V: 41844 → 42021 instructions, and 8150 → 7610 with a memory
  operand. Only the pair AVX2 functions change. Counters (asm, best of 5): pair AVX2 at 64 B
  −3.9 %, 256 B −8.1 %, 4 KiB −16.4 % (550 → 460 cycles; GCC 467, Clang 490), 64 KiB −3.4 %.
  Path 0 of `pair` in `bench` is the scalar kernel and does not change. GCC and Clang give the same
  instructions in byteset, byteset_not and pair, and cycles within ±2 %. Every other asm row
  is unchanged code at unchanged addresses. Its swings, for example memchr 4 KiB AVX2 at
  +8.5, −1.1 and −9.6 % in three repeats, are that row's noise.

- **ripgrep end to end on Linux (item 30, former 1.10).** It runs in WSL Arch (glibc), with
  the builds on the Linux filesystem (`setup.sh` and `bench.py` take `W`), and
  `harness/ripgrep-e2e/counters.sh` adds `perf stat` and the share of the kernels per query
  ([report](benchmarks/2026-11-21-ripgrep-linux.md)).
  - Outputs: identical on all 14 queries.
  - Cycles: NVOL is equal or better on every query except the whole-file Teddy search
    (+0.6 %, item 30). `-n` is −21.7 %, the memmem queries −2.0…−3.3 % with 16-38 % fewer
    instructions.
  - On Linux, the SIMD kernels take 38-95 % of rg's cycles over a cached file. On Windows,
    per-process noise had hidden that share.

- **"One memchr per line" (item 26, former 1.4), measured with counters.** `linecount`
  (`harness/rust/pcounters.sh`) runs grep-searcher's LineStep over 1 MiB with lines of 8 to
  1000 bytes. NVOL is ahead at every length: −8.8…−11.1 % cycles from 8 to 40 B, −2.1…−4.8 %
  from 64 to 1000 B, and −3.2…−9.6 % instructions. The one positive row (1000 B, +4.6 %) gave
  −3.2 and −4.0 % in two more rounds ([report](benchmarks/2026-11-21-rust-counters.md)). With counters, pinning the CPU is not needed.

- **Reloads across labels in the asm (item 17).** `regalloc.reloads` knew which register held
  a spill slot only inside one block. Now a label that only forward jumps (and the
  fallthrough) reach starts with what all its predecessors agree on. A label behind a
  backward jump, or named by anything other than a jump's target, still starts empty.
  - In memmem's AVX2 and SSE2 entries, `mov r13, [rsp]` becomes `mov r13, rdi`. The address
    of the next loads no longer waits on a store forwarded from the entry. Nothing else
    changes on x86, and nothing at all on A64.
  - Cycles (i5-7400, best of 15, 3 rounds):

    | row | before | after |
    |---|---|---|
    | memmem 256 B AVX2 | 52.3 | 49.0 |
    | memmem 16 B SSE2 | 66.2 | 60.7 |
    | memmem 64 B SSE2 | 38.6 | 36.9 |
    | memmem 16 and 64 B AVX2 | 58.2 and 34.3 | 58.3 and 34.0 |
    | memmem 256 B SSE2 | 71.5 | 72.4 |

    In the control (the new code at the old addresses), the 256 B SSE2 row gives 70.8 and
    the 16 B SSE2 row gives 66.0. The 16 B gain and the 256 B loss are therefore both
    position; the AVX2 256 B and SSE2 64 B gains are the code. Accepted under the
    position-loss rule (item 25).

- **The copy back in the asm (item 17).** After `mov a, b`, a later `mov b, a` in the same
  block, with neither register written in between, is removed (`regalloc.copy_back`, on x86
  and A64). The allocator leaves it when a value lives in a callee-saved register across a
  call and is also an argument of that call: `mov rbx, rsi; lea rdx, [rbx + rdx]; mov rsi,
  rbx; call`.
  - 19 copies are removed on x86 System V and 7 on A64.
  - Every memchr-family and `first_non_ascii` wrapper saves one instruction per call (16 B
    and 64 B, both paths: 49 → 48, 56 → 55, …). memmem is unchanged.
  - In cycles, two AVX2 rows get worse only because of where the call lands (item 25, with
    the table and the NOP control). The change was accepted with that cause measured.

- **aarch64 in NVOL's own assembly (item 16).** The IR is lowered to A64 and NEON, with the
  AAPCS64 calling convention, in GNU as syntax: `generated/gas/nvol_aarch64_aapcs64.s` and
  the C glue in `generated/gas/nvol.c`.

  **One lowering, two targets.**
  - `lower.py` keeps the shared machinery; `x86.py` and `a64.py` select the instructions.
  - `regalloc.py` takes the scratch registers, spill code, peephole and frame from the
    target.
  - The x86 output stayed byte-identical through the split.

  **The A64 rules.**
  - Every instruction is 4 bytes. A branch out of range (b.cond, cbz ±1 MiB; tbz ±32 KiB) is
    an error, not silently widened.
  - x29/x30 are saved only when the function calls. x19-x28 and d8-d15 are saved when used.
    A call clobbers every vector, because only the low 64 bits of v8-v15 survive it.
  - The NEON `movemask` is `shrn #4` and `0x8888…`, the same as in the C.
  - There is no resolver: each public function with a single target is one `b`.

  **Tests, in the `asm-a64` step (`harness/asm/run-a64.sh`).**
  - `samebytes aapcs64`: GNU as (binutils 2.45.1) and Clang 22 give the same bytes (15 047
    instructions), the same function tables and constants, the same unwind rules, and the
    sizes that `a64.code_size` predicts (0 mismatches).
  - The committed library is built and smoke-tested.
  - Under QEMU, the aarch64 Python of the sysroot runs:
    - `test_asm`: 150 tests, every function and NEON primitive against the interpreter,
      through an AAPCS64 trampoline that checks x19-x28 and d8-d15;
    - the native suites (differential, byteset, memmem, Teddy) over the C and over the
      assembly (the `gas-a64` backend): 56 tests.

  **Tested red.** Each mutation fails the step:
  - `cmeq` → `cmhi` (`test_scalar_function[nvol_memchr_raw]`);
  - x19 left unsaved ("a callee-saved register came back changed", in
    `nvol_memmem_find_raw`);
  - a `code_size` 4 bytes off (122 mismatches in `samebytes`).

  **Found along the way:**
  - Threading a jump rebuilt it with its label only, so `cbz x9, .L2` lost its register. x86
    never saw it: its conditional jumps take only a label.
  - The native suites had never run on aarch64:
    - the byteset visitor test decoded the mask as x86's bit i, not as aarch64's bit 4i+3,
      which is the contract in `nvol.h`;
    - the Teddy test asserted x86's rule (mask 1 with more than 16 patterns is rejected),
      while aho-corasick's NEON branch never rejects.

    These were bugs in the tests, not in the generated code.
  - In asm mode, the C prelude's memory helpers have no caller, and Clang with `-Werror`
    rejects an unused `static inline` of a `.c`. GCC does not, which is why x86 never showed
    it. They are now `NVOL_UNUSED`.
  - GNU as and Clang encode the same `.cfi_*` directives with different CIE factors, so
    `.eh_frame` is compared by its rules.

- **Measurements on an idle machine (item 15).** The full counters in WSL (best of 15)
  and the table against MSVC on Windows are in the
  [report](benchmarks/2026-11-20-asm-counters-wsl.md), third part.
  - memchr AVX2 at 4 KiB ended up on par in cycles: the earlier +15 % was noise.
  - Aligning loop heads (16, 32 or 64) does not win in every row.
  - The asm reassociates the subtractions on an accumulator in pairs, like GCC: count AVX2 at
    4 KiB drops from 140 to 135 cycles.

- **Intervals with holes in the asm allocator (item 15).** Each vreg occupies its register
  only in the segments where it is live. There is one segment per block, running from the
  start of the block (if it enters live) or the first access to the end (if it leaves live)
  or the last access. Two values whose segments interleave share a register. On spilling, the
  new value is compared with what conflicts with it in each register, and the cheapest is
  evicted, by static frequency weight.

  This is what the dispatchers with inlined kernels needed: the parameters crossed, in linear
  order, code that the hot path skips. No row gets worse.

  | | before | after |
  |---|---|---|
  | memmem 64 B AVX2 | +35 % | +19.6 % |
  | memmem 64 B SSE2 | +19 % | +10.7 % |
  | median 16 B | +8.5 % | +5.1 % |
  | median 64 B | +4.6 % | +1.9 % |
  | median 256 B | +2.2 % | +0.9 % |

- **Tail inlining and liveness-based fixed ranges in the asm (item 15).**
  - **Tail inlining:** in `return g(...)` with `g` inlined, the `return`s of `g` are those of
    the caller (to `rax`, a tail call or the result of the outer inlining). That way no
    result register stays live across the whole body.
  - **Fixed ranges:** a fixed range inside a block (`mov rax, x; jmp .Lret` at each return)
    conflicts only with a value live there. The registers that the code names inside the
    interval go to the end of the preference order.

  Instruction medians against the best C: 16 B from +11.5 to +8.5 %, 64 B from +5.9 to
  +4.6 %, 256 B from +3.0 to +2.2 %. 58 rows improve; byteset AVX2 at 16 B gains one
  instruction (one more callee-saved register and a shifted alignment NOP).

- **Cross-statement CSE and spill cleanup in the asm (item 15).**
  - **CSE:** the value of an immutable GPR-class `let` is reused in what that block
    dominates. The key carries the version of each variable (each assignment changes it) and,
    in a load, the memory epoch (each store or call changes it). A loop changes in advance
    what its body assigns or writes.
  - **Reloads:** if a register still holds the value of a slot within the block, the load of
    that slot reads the register.
  - **Dead stores:** a store to a slot that the same block writes again before reading it is
    removed.

  Instruction medians against the best C: 16 B from +13.2 to +11.5 %, 64 B from +8.9 to
  +5.9 %, 256 B from +4.6 to +3.0 %. memmem at 64 B AVX2 drops from +44 to +36 %.

- **Spill weights by static frequency in the asm (item 15).** The lowering marks as rare a
  branch of an `if` without `else` inside a loop when that branch loops or returns (the
  candidate verification of a search kernel; this is the Ball and Larus heuristic). Each read
  or write weighs 8 per loop and is divided by 64 for each rare branch or cold region. On
  spilling, the cheapest interval is chosen, instead of the one that ends last. Teddy drops
  7-10 % in instructions (AVX2 at 4 KiB: from +20 to +8 % against the best C) and memmem
  1-2 %.

- **Live range splitting in the asm allocator (item 15).** A spilled value that a
  single-entry region only reads (a whole loop, or the longest prefix of a branch or of the
  code after its single definition) gets a copy on entry. The copy competes for a register
  only in that region, and only if the previous scan left one free over the whole segment;
  if it is spilled anyway, the split is undone. Also:
  - wrapping arithmetic on u8/u32 is done in 32-bit registers, without truncating: the
    Rabin-Karp hash drops from 7 to 3 instructions per byte;
  - `h = f(h, ...)` is computed in the register of `h`;
  - a `mov` between two spilled values uses a single scratch, and the reload that follows the
    store to the same slot is removed.

  memmem at 16 B goes from +67 to +25 % instructions against the best C, and Teddy and memmem
  drop between 1 and 3 %.

- **The asm against GCC, Clang and MSVC, second part (item 15).** The detail of the changes and
  the tables is in the [report](benchmarks/2026-11-20-asm-counters-wsl.md):
  - inverted loops with flag fusion;
  - tail calls, and direct calls through the dispatcher's pointer;
  - spills without scratch in `mov`s, and an exact scratch reservation;
  - common subexpressions per statement;
  - `bt`, and jumps on booleans without materializing them;
  - `sub r, -128`.

  New measurements: `harness/asm/wtime.py` measures against MSVC by wall clock on Windows.
  NVOL's full C compiles with `cl /O2 /W4`, and `bench.c` compiles with MSVC. A spill weight
  by loop depth was tried and discarded, because without frequencies it made memmem worse.

- **The asm against GCC and Clang, first part (item 15).**
  - **Measurement:** `harness/asm/bench.c` + `counters.sh` measure each operation by size and
    path with `perf stat` in WSL, over the asm, the C compiled by GCC and the C compiled by
    Clang ([report](benchmarks/2026-11-20-asm-counters-wsl.md)).
  - **At the start:** the asm was worse than the best C in all 120 rows, from +4 to +125 % in
    instructions.
  - **Fixed:** the six optimizations in the report, plus symbols with size in ELF.
  - **Found along the way:**
    - moving loop exits before register allocation stretched the intervals (copies, spills
      and a 4 KiB frame). Now they are moved afterwards.
    - the first version broke Two-Way: `_into` renamed the result of an inline that a cold
      block still wrote. The fuzzer now generates that pattern (a helper with an early
      `return` assigned inside a loop) and detects it; `test_asm` tests memmem with needles of
      up to 89 bytes.
    - ml64 limits the length of a line, so large constants go in rows of 16.
    - GNU as and ml64 shrank jumps that NVOL left long because of alignment. Now the three
      syntaxes write the decided size: `{disp8}`/`{disp32}`, `SHORT`/`NEAR PTR`, and in NASM
      `strict short`/`strict near`, because without `strict` its optimizer still shrinks a
      `near` (this happened only in ELF).
    - Load folding put two memory operands in one instruction when an operation compared two
      loads (the test functions of the primitives). Now it does not fold into an instruction
      that already has one.
    - `samebytes` misread `objdump -s` with addresses of more than 4 digits and lost the
      function table in ELF. Now the table is read by its symbol.

- **Review of the asm backend (item 14).** In three deliveries.
  - **New tests:**
    - `tests/test_asm_fuzz.py`: random IR programs against the interpreter. There are 48 by
      default; a batch of 600 also passed.
    - `tests/test_asm_encode.py`: about 1300 instructions at the edges of the encoding.
    - Teddy directly in `test_asm`, with its 17 functions.
    - The visitor requests a stop with `0x100`.
    - `tests/test_asm_unwind.py`: a C++ exception thrown from a visitor crosses the kernel and
      is caught, with each syntax, on Win64 and on System V.
  - **Bugs found:**
    - **There was no unwind.** `.pdata`/`.xdata` (Win64) and `.eh_frame` (System V) were
      missing, and that exception terminated the process. Now the three syntaxes give the same
      tables byte for byte: NVOL writes NASM's, and ml64's and GNU as's come from their
      directives.
    - `asm_module` did not emit the module's tables; the fuzzer found it.
    - A `disp8` or an `imm8` with the range off by one was not detected.
    - In NASM, `$` inside a `dd` with several values is the start of the line.
  - **Code review** of `nvol/asm/` (an independent reading, without running anything). It
    found no miscompilation in allocation, the frame, the encoder or the printers for what the
    IR can produce today.
    - **Evaluation order:** in the variable shift, in nested `PtrAdd` and in `CallTable` it
      differed from the interpreter. This only shows with side effects inside an expression,
      which the IR does not have except `Visit`. It was corrected anyway and now matches the
      interpreter.
    - **Cases that do not occur today become explicit errors at generation time:** vectors as
      a parameter or return value of an out-of-line function, an AVX2 kernel inlined into a
      function without VEX, more than 3 spilled registers of one class in one instruction, and
      a frame of 4 KiB or more, which on Win64 would need stack probing (`__chkstk`).
    - **Commented:** the identical `vmovdqa` that the peephole removes in VEX (it would zero
      the upper half, and nothing reads it) and the `jmp` of a single-target dispatcher, which
      is now an explicit `near`.
    - **Reviewed and correct:** intervals and liveness across loops, fixed ranges, spills and
      scratch registers, frame alignment, REX of the byte registers, the VEX store form, the
      termination of `relax`, and the order and scaling of the unwind codes.

- **One reference, not three (item 13).** The three syntaxes give the same machine code:
  - **Comparator:** `nvol/asm/samebytes.py` assembles the library in each syntax and compares
    the disassembly function by function. It masks the bytes that a relocation covers (NASM
    resolves against the section or within it; ml64 and GNU as against the symbol) and drops
    the trailing padding. The function tables and the read-only data are compared as bytes.
  - **Result:**
    - NASM and GNU as give the same bytes in the 43 354 instructions of Win64 and the 42 703
      of System V.
    - MASM gives the same instructions and lengths; in 7 413 it changes the register-to-register
      direction (`8b`/`3b`/`2b`/`33`/`23`/`0b`/`03` instead of
      `89`/`39`/`29`/`31`/`21`/`09`/`01`). It is the only difference the test allows.
  - **Found and fixed:**
    - NASM 2.16.01 left long 10 jumps whose short form fit.
    - It padded `.rdata` with `nop`.
    - NASM and ml64 did not choose the 2-byte VEX form of a `vmovdqa ymm6, ymm9`, and were
      missing that byte.
  - **How it was fixed:** `nvol/asm/encode.py` computes the length of each of the 121 forms
    the backend emits and relaxes the jumps (all short; those that do not reach grow). The
    NASM and MASM printers write the size (`short`/`near`, `SHORT`) and the bytes of the store
    form. GNU as relaxes on its own and serves as the control.
  - **Tests:** the lengths match GNU as's in both ABIs, jumps included (0 mismatches).
    `tests/test_asm_syntaxes.py` runs in the pytest step and in `asm-sysv`.
  - **Tested red:**
    - NASM without the jump sizes;
    - NASM with the `nop` padding;
    - NASM without the store form;
    - the 0F38 map taken as a 2-byte VEX: NASM rejects an out-of-range short jump.

    A `disp8` with the range off by one is not detected, because the library has no such
    case. It goes to item 14.
  - The three toolchain findings go to the list in item 20.

- **GNU as, AT&T (item 12).** `nvol/asm/gas.py` prints the same MIR in AT&T for COFF (Win64,
  MinGW's `as` 2.42) and ELF (System V, Alpine's `as` 2.45.1), in `generated/gas/` (`.s`).
  - **Syntax:**
    - operands go in the reverse of Intel order, also in the three-operand VEX forms and with
      an immediate;
    - `%`, `$`, `disp(base,index,scale)` and `sym+disp(%rip)`;
    - a size suffix only where no register fixes it;
    - `movzbl`/`movzwl`/`movslq`, `movabsq` for 64-bit immediates, and `*` in indirect jumps
      and calls.
  - **Labels:** `.L` labels belong to the file and not to the function, so they carry the name
    of their function.
  - **Symbols in ELF:** `.type`, `.hidden`, `.size`, the local alias `L.name` and `@PLT` for
    the CPU checks. In COFF, `.def`.
  - **Verification:**
    - The object's disassembly matches NASM's instruction by instruction. Only the bytes of
      the function table, which objdump decodes as code, and the padding differ.
    - `test_asm` runs the three syntaxes in each case: 257 tests in 5:22 on Win64.
    - The 65 `native` tests pass over `gas` on Win64 and on System V.
    - The `asm` and `asm-sysv` steps build and test `generated/gas/`.
  - **Tested red:** the memory displacement with the sign inverted only in the GNU as printer
    (`native` crashes and 9 of `test_asm` fail).
  - **Toolchain problem found:** COFF GNU as cannot mark `.drectve` as `LNK_INFO`, and
    `link.exe` ignores its exports. It goes on the list in item 20, with the workaround in
    `build_msvc.py`.

- **MASM (item 11).** `nvol/asm/masm.py` prints the same MIR as NASM in `ml64` syntax
  (Win64), in `generated/masm/` (`python -m nvol gen --lang masm`; `nvol.c` and `nvol.h` are
  the same as NASM's).
  - **Syntax:** `PROC PUBLIC`/`ENDP`, labels local to the `PROC` (`L_<name>`), memory operands
    with `byte ptr` … `ymmword ptr`, RIP-relative symbols without `default rel`, and
    `OPTION CASEMAP:NONE`. The constants go in a `_NVOLK` segment aligned to 64, with an alias
    to `.rdata`, and the function tables go in `_TEXT`.
  - **`ml64` is found** through `$ML64`, the PATH or vswhere: `nvol.asm.masm.find_ml64`.
  - **Exports:** they are written by hand into `.drectve` with `-export:`. MASM's `PROC EXPORT`
    writes `/EXPORT:`, which `link.exe` reads but MinGW's `ld` ignores; with it, the library
    linked by gcc came out without exports.
  - **Tests:**
    - `test_asm` runs the interpreter once per case and compares each syntax against it (the
      257 tests, without doubling the cost).
    - The `masm` backend of `native` runs the library's 65 tests over the forced paths.
    - The `asm` step of `verify.sh` assembles the committed library with `ml64`, links it with
      gcc and with MSVC, and runs the smoke test on it (`harness/asm/assemble.py` chooses the
      assembler).
  - **Tested red:** MASM's `.asm` with `pcmpgtb`, and the negative displacements with the sign
    inverted only in the MASM printer (`native` crashes and 4 of `test_asm` fail).
  - **Found in passing:** `vbroadcasti128` reads 128 bits even though it writes a `ymm`, and
    now the lowering says so. NASM inferred it; `ml64` does not. Also, the Win64 unwind is
    missing in both syntaxes, recorded in item 14.
  - **The bytes differ from NASM's** (for item 13): MASM encodes register-register
    `mov`/`cmp`/`xor` with the `8b`/`3b`/`33 /r` form and NASM with `89`/`39`/`31 /r` (same
    semantics), and the relocations go against the symbol instead of the section.

- **x86-64 assembly backend, NASM (item 10).** `nvol/asm/` lowers the IR to instructions with
  no compiler in between: `lower.py` (IR → MIR over virtual registers), `regalloc.py` (linear
  scan, spills, frame), `abi.py` (Win64 and System V), `nasm.py` (printer). Output:
  `generated/nasm/nvol_x86_64_win64.asm` and `nvol_x86_64_sysv.asm`, plus `nvol.c` in
  `asm_kernels` mode (glue, CPU checks, test hook) and the same `nvol.h`. In four steps:
  1. **Scalar.** Values zero-extended to 64 bits (the `Cast`s are free; only
     `wadd`/`wsub`/`wmul`/`shl` on u8/u32 truncate), rotated `While`, conditions fused into
     compare-and-branch, arguments on the stack.
  2. **Vectors.** The 45 primitives in SSE2, SSSE3, SSE4.2 and AVX2: two operands in SSE,
     three in VEX; `vzeroupper` on leaving an AVX2 function; xmm6-15 saved on Win64 with
     `vmovdqu`.
  3. **Calls.**
     - Inlining with the C rule. An AVX2 function encodes the SSE kernels it inlines in
       128-bit VEX.
     - Calls through the ABI: what they clobber are fixed ranges of the linear scan; in a VEX
       function they are all the vectors, because Win64 only preserves the low 128 bits.
     - `CallTable` through a table of 32-bit offsets in `.text`.
     - Dispatch: a pointer in `.data`, `jmp [rel ptr]` and a resolver that calls
       `nvol_cpu_*`.
     - ELF with local aliases and PLT for external symbols; Win64 with exports through
       `.drectve`.
  4. **System V and the `verify.sh` steps.** `python -m nvol gen` writes `generated/nasm/`
     (the sync test covers it). The `asm` step builds the committed library with gcc and with
     MSVC (`cl /W4 /WX` + `link.exe`) and tests it (`harness/asm/smoke.py`). The `asm-sysv`
     step does the same in WSL with `nasm -f elf64` and runs the whole asm pytest
     (`harness/asm/run-sysv.sh`).

  Tests:
  - **`tests/test_asm.py`**: 211 functions (the Teddy ones need a built pattern and run in
    `test_teddy`), the 45 primitives and an inlining case of its own. Each one against the
    interpreter, through an asm trampoline that puts garbage in the high bits of the narrow
    arguments and checks all callee-saved registers. The visitors are ctypes functions; they
    check their `ctx` and record each chunk.
  - **The `native` fixture** runs over `c` and over `asm`: differential, byteset, memmem and
    Teddy, over the forced paths.

  Everything passes on Win64 and on System V. Tested red:
  - `pcmpeqb` → `pcmpgtb`;
  - not saving xmm6-15;
  - not extending the u8 values;
  - calls without clobbers;
  - `CallTable` with scale 8;
  - the visitor's `ctx` at +0;
  - a parameter assigned without copying when inlining;
  - the committed `.asm` files broken, on Win64 and on System V.

  Bugs found along the way: a `Let` of an existing vector created an integer register, and a
  third scratch was missing for a `[base + index]` store with all three spilled. Cost: the
  pytest step went from 95 to 373-479 s (depending on the run), and `asm-sysv` adds 6-7 min.
  What was seen against GCC stays in item 13.
- **Debts before phase 3.** Row 1.16c of the table was still open with "+1-3 %": closed by
  item 9 (rapidjson equal to or better than SSE2 and SSE4.2 in every row). The README said the
  same; corrected. In the report for the lead, the four rapidjson suggestions from item 8
  described the earlier state: withdrawn and proposed again with the current state. The numbers
  of the open items were cross-checked with the reports: 1.4 said "−4…+10 %" and the reports
  give −2.3…+10.4 % (17th) and +3.4…+6.1 % (18th); 1.2a cites a −6 % that is not in any report
  (recorded). 1.10 and AU21 match.

- **rapidjson on par with SSE4.2 (item 9, closing).** The last gap was `parse_len` on minified
  JSON (+0.5 % instructions), even though the whitespace skip does not run there. With
  rapidjson's loop inside the patch the difference was 0.00 %. The cause was the call to
  `find_checked` / `find_terminated` that remained in the skip for the last bytes. It almost
  never runs, but it forces GCC to keep the parser state in callee-saved registers in every
  function that inlines the skip. In the SSE4.2 build the skip no longer calls (kernel and a
  one-byte-at-a-time tail; terminated at `'\0'`, page by page). Three rounds on an idle
  machine: every row on par or better; `pretty` of `citm` stays at +0.6-0.8 % cycles with the
  same instructions (item 14b).

- **rapidjson: two-byte runs without a call (item 9 and former 9b).** In arrays indented by one,
  each element is preceded by `"\n "`, and the patch called the kernel for each one:
  `text_lines` `parse_len` +1.1 % cycles against SSE2 (it had been left as noise) and `parse`
  +1.0-1.6 % against SSE4.2. By also looking at the third byte before calling, everything
  against SSE2 is equal or better, and `text_lines` `parse` against SSE4.2 falls within the
  noise. Tried and discarded: the SSE2 kernel with four inline comparisons in the base build
  (it uses up the inlining budget again: `parse_len` +2.6-3.7 % instructions).

- **rapidjson `write` and `pretty` on par with SSE4.2 (item 9, part).** On an idle machine,
  `write` of `citm` gave +3-4 % cycles. The cause was in rapidjson's per-character loop: the
  patch's long path repeated `is.Tell() < length`, GCC merged it with the short path's
  `return` and materialized the bool (`setb` + `test`, 2 instructions per character of each
  short string). Written as `p < end` and with `stop != end` at the end, the loop is the
  original's. `write` and `pretty` of `citm` stay at +0.1 % instructions with cycles within
  the noise; `twitter` and `text_lines` improve 1-3 more points. Tried and discarded: the
  inline SSE2 copy kernel.

- **rapidjson `parse_len` on par with SSE4.2 (item 9, part).** The whitespace skip with a known
  length executed ~7 more instructions per run than rapidjson's loop: the length checked twice
  in different forms, the `sets.ready` check, the member list loaded from memory and the
  extension of the `pcmpistri` index inside the loop. The generator exports
  `NVOL_BYTESET_SET16` and `SET16_OK`, the kernel compares the index as `u32` and extends it on
  return, and the patch uses a constant list checked at startup. It is now the same machine
  code as the original. `parse_len` +0.3 % instructions (before +3.1 % on `citm`, +1.6 % on
  `twitter`); `pretty` of `citm` from +2.1 % to +0.9 %. e2e: rapidjson (5 builds, 2067
  results, prestatic) and ugrep (2/2).

- **Repo docs up to date (item 7, AU15-AU19).** README, DESIGN, the Odin xbench, rapidjson,
  audit and ugrep reports, the ugrep and simdjson inventories and this file described states
  already superseded (closed regressions, `trip`, four builds, IR without `pcmpistri` or
  vector writes, old sizes). Historical material is marked as such instead of being deleted.
  No code changes.

- **Closed with no action (former 1.7d and 1.1e b/c).** Documented differences in which NVOL is
  equal to or more exact than the reference. NEON (former 1.7d): (a) memchr: on NEON,
  `all_zeros_except_least_significant(n)` clears `n + 2` bits instead of `4n`. It is correct,
  but it re-verifies candidates already discarded in the packed pair tail. NVOL uses the exact
  mask. (b) aho-corasick 1.1.5 on aarch64 only *records* the pattern limits by mask length (the
  `return None` is missing), so NEON Teddy accepts up to 64 patterns with any mask. NVOL
  replicates that for parity. (c) The NEON movemask (`vshrn` + `& 0x8888…`) is only exact over
  0x00/0xFF lanes; `first_non_ascii` normalizes with `msb_lanes` first. memmem (former 1.1e):
  (b) The critical factorization packs position and period into a `u64` (32+32 bits): needles
  of up to 4 GiB. (c) The Finder state is read as little-endian `u64` (`load64` = native
  memcpy). On big-endian the glue and the kernel still agree, but the interpreter models LE.

- **Code cleanup (item 6, AU9-AU14).** The heaviest part is the C++ header. The kernels,
  entries and wrappers are `inline` with external linkage, but the prelude helpers (loads, CPU
  checks, `NVOL_INLINE`) were `static`: a different definition in each unit (an ODR violation,
  with no compiler warning). In C++ they are now `inline`, and the kernels with an ISA
  attribute use `NVOL_INLINE` instead of `NVOL_FORCE_INLINE inline`, which MSVC rejected with
  `/WX` (C4141). Tested with two units that include the header and link together: GCC
  `-O0`/`-O2` and MSVC `/W4 /WX`. `--isa` now fails with `--arch all` (before, it was ignored
  silently) and with ISAs that do not belong to the architecture. The audit was wrong about
  one thing: `hshin1-3` and `lane64_2/3` are used. e2e: ripgrep (memchr 143, aho-corasick 164,
  ripgrep 1199 with the usual 2 Windows symlink failures), rapidjson and ugrep with the new
  header.

- **Byteset constants exported the same in all backends (item 5, AU4 + AU7 + AU8).** The
  memchr patch for ripgrep had a fixed `[u64; 8]`, and the ugrep and rapidjson patches assumed
  `CHAIN_MAX = 6` and `RANGE == 3` without checking. Now C/C++ (`NVOL_BYTESET_*`), Rust
  (`raw::NVOL_BYTESET_*`), Odin and Python (`BYTESET_*`) export the same list, Python exposes
  `ByteSet.find` / `find_not`, and the patches use `STATE_WORDS` and `static_assert` on
  `NVOL_BYTESET_CHAIN_MAX` and `NVOL_BYTESET_RANGE_EXTRA_MAX`. e2e: ripgrep (memchr 143,
  aho-corasick 164, ripgrep 1199 with the usual 2 Windows symlink failures), ugrep (2/2
  suites, stock and nvol), rapidjson (all 5 builds identical to base in 2067 results,
  prestatic ok).

- **C++ and aarch64 compiled and tested (item 4, AU5 + AU6; former 1.7c).** No test compiled
  the C++ header or the aarch64 C/C++. Now `verify.sh` runs `smoke.cpp` natively and, for
  aarch64, compiles the C and the C++17 raw layer with Clang `-Werror` and runs `smoke.cpp`
  (C++20) under QEMU, with an Alpine sysroot (musl + libstdc++) instead of the ARM libc++ that
  1.7c planned. Tested red: a warning in the NEON code stops the step, and a broken NEON result
  stops it at the first assertion of `smoke.cpp`. `test_interp` interprets both architectures.

- **The SSE4.2 path actually tested (item 3, AU1).** No test reached the `pcmpistri` kernel:
  the pytest sets were unique-nibble or 1-2 bytes, Rust only ran the entry the dispatch chooses
  (AVX2 on this machine) and Odin had no byteset tests. Now it is exercised by pytest (8-17
  byte sets, random negated search, `skip_set16` in `test_prims`), Rust (each x86 entry the CPU
  can run, called directly) and Odin (byteset in the AVX2, base and SSE4.2 rounds). In passing:
  with masked negative polarity (0x30) the result only changes if the text has a 0, so the
  tests insert zeros on purpose.

- **`generated/` verified against the generator (item 2, AU2).** pytest tests what it
  regenerates in a temporary directory; cargo, Odin and the e2e patches compile what is
  committed. Now `tests/test_generated_sync.py` fails, with the diff, if any file in
  `generated/` differs from what the generator writes or is left over.

- **Verification in the repo (item 1, AU3).** `harness/verify.sh` replaces the script that
  lived outside the repo, which filtered the output with `grep` and so reported "OK" with the
  Rust byteset tests failing. Now each step is judged by the exit code of its own command, a
  missing tool makes the run fail (unless explicitly `SKIP`ped) and QEMU is taken from the PATH
  or from WSL.

- **SSE4.2 ISA and `pcmpistri` (part of 1.16c).** ISA `sse42` (implies SSSE3) with the
  primitive `skip_set16` (`pcmpistri`, negative polarity) in the interpreter and in C, C++,
  Rust and Odin. The byteset class grew to 112 bytes with the member list (1-16, without 0),
  and `nvol_find_not_byteset_sse42` walks it. The x86 entry without AVX2 uses it when the CPU
  has SSE4.2, and dispatch with several conditions (AVX2, SSE4.2, base) works the same in the
  four backends: before, C, Rust and Odin only looked at the first. The test hook accepts
  0/1/2 (base, AVX2, SSE4.2), and pytest and the Odin tests run the three paths. Rust and Odin
  export the sizes (Rust `NVOL_BYTESET_CLASS_BYTES`/`PAIR_BYTES`, Odin `BYTESET_CLASS_BYTES`/
  `BYTESET_PAIR_BYTES`; the harnesses had 96 and 224 hardcoded, the sizes at the time).
  rapidjson compiled with `-msse4.2` (build `nvol42`) uses the inline kernel in both
  whitespace skips.

- **rapidjson with known length on par with SSE2 (former 1.16a).** With callgrind
  (instructions per line) the difference was not in the kernel. (1) The opaque call made GCC
  reread the stream and check the parse error after each whitespace skip; the searches are now
  `pure`. (2) `nvol.hpp` in the parser's unit exhausted GCC's `inline-unit-growth` (a unit of
  12070 against 8790 estimated instructions), and `Malloc`, `Consume` and `Stack::Push` ended
  up out of line. The kernels moved to their own unit (`nvol_impl.cpp`,
  `RAPIDJSON_NVOL_IMPLEMENTATION`), like `simdjson.cpp`. (3) The dispatch is chosen once, with
  a pointer that starts at a simple loop for the case before initialization. Against SSE2,
  with counters: `parse_len` −1.1…+0.5 %, `parse` −0.8…−17.8 %, `insitu` −2.5…−23.2 %,
  writing −0.3…−21 %. In the generator, the k chains and the 16-byte ranges are emitted as
  SSE2 (inlinable in base code; the x86 entry without AVX2 uses them). 1.16c against SSE4.2
  remains.

- **Odin `memchr_iter` on par (former 2.1a, closing).** Measured with counters
  (`harness/odin/xcount` + `xcounters.sh`: the twin of `xbench` compiled for `linux_amd64`,
  `perf stat` in WSL). The gap was the setup of each call to the AVX2 kernel: with `trip`,
  LLVM computed the counter and also rebased `cur` on `start` (~5 uops per call, one call every
  ~80 bytes). The root cause: Odin emits GEPs without `inbounds`, and SCEV tied the aligned
  pointer to `start`. Now the Odin backend builds `p + (V - (addr(p) & (V-1)))` as
  `(addr(p) | (V-1)) + 1` (and `p - (addr(p) & m)` as `addr(p) &~ m`), the pointer-comparison
  loop keeps a single induction variable, and `trip` was removed from the IR. Per call at
  4 KiB: 2651 → 2388 instructions (NVOL-Rust 2528). Odin executes the same as or fewer than
  NVOL-Rust in memchr, memchr3, count, memmem, Teddy and byteset. What remains in cycles is
  code placement (at 4 KiB, the same Rust code varies 113-146 cycles depending on where it
  lands) and, in `count` at 4 KiB, a predictor effect that changes sign with size. On Windows,
  by wall clock, `memchr_iter` with 64 KiB varies from −2 % to −12 % depending on the build
  (`-microarch:skylake` alone moves it) with kernels identical to Rust's: placement, not code.
  Bug found in passing: the `foreign _` blocks of intrinsics lacked
  `default_calling_convention = "none"`, and the generated Odin did not compile for
  `linux_amd64`; now the Odin tests also pass there. Detail in
  `docs/benchmarks/2026-11-18-odin-counters-wsl.md`.
  Second bug of the same kind (2026-12-02, found integrating the AEAD in the Portmaster
  port): `llvm.x86.pclmulqdq`, `llvm.x86.sse42.pcmpistri128` and
  `llvm.aarch64.neon.tbl1.v16i8` were declared with other types than `core:simd/x86` and
  `core:simd/arm`, and Odin refuses a program that declares one foreign procedure twice with
  different types: any program that also linked core's AES-GCM did not build. They are now
  declared with core's exact types (`nvol_*_raw`), behind `#force_inline` wrappers with the
  old names. `harness/odin/coexist` (the `odin` step of `harness/verify.sh`, `odin check
  -vet` on windows_amd64, linux_amd64, linux_arm64 and darwin_arm64) builds the package with
  core:crypto and core:simd; before the fix it fails with the three redeclaration errors. The
  generated Odin also passes `-vet` now: the movemasks are `u32(...)`, not `transmute(u32)`
  of an `i32` (35 vet errors before).

- **Teddy: the −2 % rows were noise (former 1.12).** Measured with counters
  (`harness/rust/tedcounters.sh`: `tedcount` compiled for `x86_64-unknown-linux-musl` and
  `perf stat` in WSL). With cached haystacks (4 and 64 KiB), where cycles are deterministic,
  NVOL ties or wins in the 8 cases (−0.5 … +10.5 %) and executes 3-15 % fewer instructions.
  From 256 KiB to 4 MiB the sign changes between runs: cases 0 and 4 run exactly the same loop
  (`slim_avx2_4`) and give −1.2 % to +2.4 %. The loop is aho-corasick's instruction for
  instruction (8 `pshufb`, 3 `perm2i128` + `palignr`, the same table reloaded from the stack
  and the same `vpbroadcastb`). The only difference is the loop bound read from the stack, an
  L1 load that does not show when cached. Tried and discarded: `verify64` without inlining
  frees registers, but each block with candidates reloads 10 `ymm` (−10 to −13 % in Slim
  m=2/Fat m=3).
- **ugrep on par in `[HW]ello`, `-i` and `-cw the` (former 1.14, 1.15).** They were +9 %,
  +5.5 % and +2 %. Counters in a separate build showed that the cost was not in the restarts
  but in the ~400 000 blocks with candidates that `predict_match` rejects: the kernel returned
  for each one and the re-entry paid for the `switch` and the `vpbroadcastb`s. New kernels with
  a *visitor* (`nvol_find_byteset_pair_visit*`, a `Visit` node and a `VISIT` type in the IR, in
  the interpreter and in the C/C++, Rust and Odin backends): the kernel hands each block to the
  caller and continues, and GCC fuses `predict_match` with its loop. An isolated loop
  (`restartbench.cpp`) gives +1 % against ugrep's; end to end, +1.6-1.8 % paired, within the
  noise (control −3 %). Also, the C prelude uses `__builtin_memcpy`: musl's *fortify headers*
  left overlap checks in each `load64` (1379 → 805 lines of assembly in ugrep's function;
  `-cw the` −2.3 %). A candidate cache on resume (no effect) and batched kernels (worse) were
  tried and discarded.

- **Byte sets: negated search and unique-nibble sets.** `nvol_find_not_byteset_raw` (the first
  byte outside the set) and, for sets whose members have distinct low nibbles (JSON
  whitespace, the digits), membership with a single `pshufb` + `cmpeq` instead of the nibble
  search or the `cmpeq` chains. The class grows to 80 bytes and the pair state to 192 (sizes
  at that time; today 112 and 256) (the headers publish them in `NVOL_BYTESET_*`; ugrep uses
  them and did not change). Verified by the interpreter (x86_64 and aarch64), C, Rust (native
  and QEMU) and Odin. In rapidjson it measured the same as the complement with nibble search,
  so the patch keeps the complement (1.16). From the same audit: the rapidjson patch could
  hang if parsing ran from another static initializer before the classes were built (empty
  class: the search for `'\0'` did not terminate). Building them on first use cost 3-11 %
  because of the *guard*; now they are built at startup, and the rare paths fall to a simple
  out-of-line loop (`prestatic.cpp` tests it).

- **Byte sets (former 1.13 a-b) and ugrep over full NVOL.** `nvol/kernels/byteset.py`: the
  first byte of a set, and a pair of sets at two distances, with exact membership by nibbles
  (Muła's method); sets of 1-3 bytes through the `memchr` family, of 4-6 with chains of k
  `cmpeq`; a `_mask` variant with all the candidates of the block and its extension. Verified
  by the interpreter (x86_64 and aarch64), C, Rust (native and QEMU) and Odin. Against ugrep's
  technique (`cmpeq` chains specialized per N): equal or better from N = 2 to 16, up to
  +190 %. ugrep now also routes `pinN_one`/`pinN_pma` through NVOL, using `nvol.hpp`: same
  suite, identical output, large sets −35 %, literals −14…−26 %. Changes to the generator in
  passing: kernels with an ISA target carry `always_inline` in C/C++ (with plain `inline` GCC
  left them out of line); `nvol.hpp` separates the `raw` layer (C++17) from the wrappers
  (C++20); the headers publish the state sizes (`NVOL_BYTESET_*`), whose absence made a
  benchmark overflow an array and measure wrong.

- **ugrep over NVOL, direct phase.** `harness/ugrep-e2e`: a patch to ugrep 7.8.5 connects
  `memchr` (44 sites), `nlcount`, the literal search and `pin{2,3}_one` to NVOL's C library;
  it is compiled in WSL (Linux) alongside the original version. ugrep's suite passes the same
  in both; 14 queries give identical output; literals are 10-27 % faster in total time and the
  controls stay within ±2 % ([report](benchmarks/2026-11-18-ugrep-e2e-wsl.md)). In passing it
  half answered PENDING 1.10: on Linux, with ugrep, the SIMD does weigh in total time.

- **Audit "where NVOL is worse" (former 1.2d).** `bench` and `membench` now measure
  interleaved (`nvol_harness::ab`, order alternated per round). They used to measure each side
  separately, and the bias invented or hid gaps (`memrchr` with 16 B: −25.6 % was noise;
  `Finder::new` of 40 B: −0.6 % hid −9 %). Real gaps found and closed, each one seen in the
  asm:
  - **Rust and C++ safe wrappers** converted `NULL → usize::MAX → None`; LLVM compiled it as
    an sbb/or/cmp/cmov chain after each call (`memchr` with 16 B: −7.7 % → on par; the rest of
    the short rows, +6 % to +22 %). Now they go from the pointer to the `Option` in one step.
  - **`memmem` with 2 B needles** (−4 % to −9 % with the haystack outside L1): `is_equal`,
    inlined in the packed pair loop, used two pointers and a remainder. On Win64 that exhausted
    the 15 registers, and the loop bound was read from the stack every 32 bytes. In indexed
    form the loop is the same as memchr's (9 instructions, all in registers): on par or better
    at all sizes, and `find_iter` with frequent matches went from −10…−28 % to +1…+60 %.
  - **`Finder::new` of 40 B** (−9 %): `nvol_memmem_init` is `noinline` (see 1.11).
  Tried and discarded: `noinline` in the memmem kernels (−8…−17 % with 64 B), a loop with a
  counter, out-of-line verification (−16…−50 % with frequent candidates), a base pointer plus
  distance, and `cold_path()`.

- **ripgrep end to end over NVOL.** `harness/ripgrep-e2e`: patches to memchr 2.8.3 (`*_raw`,
  `count_raw`, `memmem::Finder` and `memmem::find`) and to aho-corasick 1.1.5
  (`packed::Searcher`, Teddy) so that they call `generated/rust/nvol.rs`. ripgrep `178cc02` is
  compiled with `--config patch.crates-io`, without touching the clone. Results:
  - The memchr (142) and aho-corasick (163) suites pass, plus a new test in each crate that
    checks that the default path uses NVOL.
  - ripgrep's full suite gives the same as the original: 1199 pass and the same 2 Windows
    symlink tests fail.
  - The 14 queries over two 256 MiB corpora give byte-for-byte identical output.
  - Performance stays the same within the noise (see 1.10).

  In passing, the Rust Teddy glue used an unqualified `vec!` and did not compile in `no_std`
  crates; now it uses `std::vec!`. Detail in
  `docs/benchmarks/2026-11-18-ripgrep-e2e-i5-7400-windows.md`.

- **Odin on par in memchr (former 2.1a, first part).** Measured in a single process
  (`harness/odin/xbench` + the `harness/rust-ffi` staticlib): across different processes the
  same code varies ±7 %, more than the measured gap. Two real LLVM 20 problems, fixed:
  (1) the `or` of masks was folded into the `i1` domain and cost a `vpsllw $7` per iteration,
  solved with the `mask_or` primitive (contract: 0x00/0xFF lanes), which Odin lowers as
  `simd_max`; (2) LSR kept two induction variables, solved first with a `trip` hint in `While`
  (replaced later: see the following memchr_iter entry). Main loop: 14 → 11 uops, the same as
  Rust. Result: memchr, memchr3, count and Teddy on par with NVOL-Rust; memmem +8 %. In
  passing, a contract gap was closed: `any_nonzero` was lowered on x86 as `movemask != 0`,
  which only looks at the high bit; now it requires 0x00/0xFF lanes and is tested per
  primitive.

- **Odin backend (former 2.1).** `generated/odin/nvol.odin` (package `nvol`) with x86_64
  (SSE2/SSSE3/AVX2 and runtime dispatch via `core:sys/info`) and aarch64 (NEON) under
  `when ODIN_ARCH`. The vectors are `#simd[N]u8`. Most primitives use Odin's portable
  intrinsics (`simd_lanes_eq`, `simd_shuffle` with constant indices for
  `alignr`/`permute`/`unpack`, `simd_shr`…), and those without an equivalent are declared as
  LLVM intrinsics in `foreign _`, the same as `core:simd/x86` (pmovmskb, psadbw, pshufb,
  ptestz, tbl1, uaddlp); Odin's core does not ship most of the AVX2 ones. Idiomatic API with
  `(index, ok)`, `Memchr_Iter`, `Memmem_Finder`, `Teddy` with an allocator. Tests
  (`harness/odin/tests`): exhaustive positional, iterators, memmem (20 000) and Teddy (12 000)
  against naive references, on x86 over the AVX2 **and** SSE2/SSSE3 paths (test hook) and on
  **aarch64 under QEMU** (a `linux_arm64` object linked with Rust's musl via `rust-lld`):
  everything passes. Performance (`harness/odin/bench` + `xbench`): count 3.5× and memmem
  +31 % over the references, Teddy on par; see 2.1a. Generator bugs found: a variable name
  (`max`) shadowed an Odin builtin; the builtins are now reserved.

- **NEON / aarch64 (former 1.7).** All operations (memchr/memrchr 1-3, count SAD and parity,
  first_non_ascii, iterators, memmem with packed pair and Two-Way, Teddy SlimNeon 1-4) are
  also generated for aarch64, in the same `nvol.c`/`nvol.hpp`/`nvol.rs` under
  `#if __aarch64__` / `cfg(target_arch)`. The NEON mask is memchr's (u64, 4 bits per lane,
  positions with `tz >> 2`). The reference semantics models the exact `vshrn`, including that
  on odd lanes it reads bit 3, and that is how the interpreter detected that `first_non_ascii`
  needed to normalize the bytes. New portable primitives: `any_nonzero` (`vpmaxq`, memchr's
  `movemask_will_have_non_zero`), `vnib_hi` (like aho-corasick NEON), `msb_lanes`.
  Verification: the interpreter on both architectures; C compiled for AArch64 with Clang 21
  without warnings; the Rust harness compiled for `aarch64-unknown-linux-musl` and **executed
  under QEMU**: 6/6 tests, including memchr/memmem against the `memchr` crate and Teddy against
  `aho-corasick` (which also use NEON on aarch64).

- **Teddy (former 1.2), with parity.** `aho_corasick::packed::Searcher` with LeftmostFirst, the
  `regex-automata` (ripgrep) path. Construction is the same as aho-corasick's: `None` with no
  patterns, with an empty pattern, with > 64, with mask 1 and > 16, or without SSSE3; Slim128
  (SSSE3), Slim256 (AVX2, falls back to 128 bits below 32 + m - 1 bytes) and Fat256
  (AVX2, > 32 patterns, 16 buckets) × masks of 1-4 bytes = 12 kernels from the same template.
  New primitives, each with an individual test against its semantics (`tests/test_prims.py`):
  `vshuffle` (pshufb), `shin1-3` (alignr; in AVX2 with `permute2x128`), `hshin1-3`, `vshr4`,
  `is_zero`, `lane64_0-3`, `load_half_bcast`, `swap_halves`, `unpacklo8/hi8`,
  `first_offset64`, `cpu_ssse3`; a new SSSE3 ISA. Tests: interpreter 6924 cases (11 of 12
  variants exercised; the 12th is unreachable, 1.2c), C via Python over the SSSE3 and AVX2
  paths, Rust 20 000 cases against `aho_corasick::packed::Searcher` (`find_in` and
  `find_iter`). Performance (`tedbench`, interleaved): throughput −2.9 %…+7.8 %, 64 B
  −3 %…+27 %, construction 7-23× faster; focused A/B 0…+6.7 %. Three causes of gaps found and
  fixed along the way: (1) the AVX2 entry inlined the 12 variants (5490 lines of asm, a
  prologue with 8 GPR + 10 xmm per call) → `noinline` kernels; (2) two levels of dispatch → a
  function table in the IR (`CallTable`) with the index chosen at construction, one indirect
  call like aho-corasick's `dyn SearcherT`; (3) the verification used memchr's `is_equal` (2-
  and 1-byte tails) instead of aho-corasick's (an overlapping last 4-byte read) →
  `nvol_is_equal_ac`.
- **Generator bugs found with Teddy.** Variable renaming could generate a name already in use
  (`r` → `r1` when `r1` already existed); now it never repeats. A variable could be named like
  a reserved word (`switch` in C); now the reserved words of C, C++, Rust, Python and Odin are
  avoided. Public functions with an ISA did not receive the `target` attribute in C.

- **One-shot `memmem` with a 64 B haystack (former 1.1a): from −5 % to +50 %.** The cause was
  building the Finder: 8 independent calls to `init_field(k)`, with the rare byte pair and the
  Rabin-Karp hash each computed twice. Writes were added to the IR (the `MPTR` type, the
  `Store64` statement, `VOID` functions; former 2.15), and `nvol_memmem_init(needle, nend,
  out)` fills the 8 words in one pass. `Finder::new` of 8 B: 21 ns against memchr's 33 ns
  (+57 %); of 40 B (with Two-Way): on par. One-shot of 64 B: 31.8 ns against 47.6 ns.

- **`memmem` (former 1.1), with parity or better.** The ripgrep path (`regex-automata` →
  `memmem::Finder::find`): a selector identical to `memmem/searcher.rs` (empty → 0; 1 byte →
  memchr; 2-32 → SSE2/AVX2 packed pair with Rabin-Karp if the haystack is shorter than the
  pair needs; > 32 → Rabin-Karp if the haystack < 16, otherwise Two-Way with the packed pair
  prefilter and `PrefilterState`), the rarity table copied as is, and the Rabin-Karp shortcut
  for one-shot `find` < 64 B. Finder state = 8 `u64` words that the kernel only reads. Each
  one is computed by `nvol_memmem_init_field` (a pure IR function), so the per-language glue
  is trivial. Tests: interpreter 3000 cases with every branch exercised; C via Python (random,
  alignments 0..63, tails, pathological cases); Rust 40 000 cases against
  `memchr::memmem::find` and `find_iter`. Performance (`membench`): packed pair +13…+63 %,
  Two-Way −1…+4 %, pathological cases on par, `find_iter` +8…+43 %; the only row below: 1.1a.

- **The ~10 % gap when iterating positions (former 1.3), closed.** The cause, seen in the asm:
  the kernels and the caller's loop were almost identical instruction for instruction, but each
  match had ~6 extra instructions in the dependency chain (the caller computed `len = hi - lo`,
  the kernel rebuilt `end`, returned an index `at - start`, and the iterator added `lo + r`
  again). Now the kernels use the `memchr::find_raw` signature: `(start, end) -> *const u8`
  (NULL = nothing), the iterators call `*_raw`, and the `(ptr, len) -> index` API is a thin
  wrapper. Result (`itbench`): forward −1.5 %…+1 % on average (before −3 %, peaks of −11 %),
  backward +8 %…+11 % (before −3.5 %, peaks of −10 %).

- memchr/memrchr with 1-3 needles, `count` (SAD 2-4× faster), `count_parity`, `first_non_ascii`.
- ifunc-style dispatch (cached pointer) in C, C++ and Rust: it closed almost the whole gap of
  the "one memchr per line" pattern.
- `memchr_iter`, `memrchr_iter`, 2 and 3 needles: double-ended, `size_hint`, specialized
  `count()` (Rust); an iterator struct in C, a class with range-for in C++, generators in
  Python.
