# The fluid gallery's candidates O9-O13 — i5-7400 (AVX2), Windows 10

What each loop of mirai's fluid gallery that phase O lists as a candidate (O9-O13 of
[PENDING](../PENDING.md#o9-o13-the-loops-of-mirais-fluid-gallery-2026-12-21)) takes of its step,
to choose which kernel is worth designing. Nothing here is a kernel: it is mirai's scalar code,
measured where it runs.

**Code:** `5hif7y/mirai-fluids`, branch `fluids/gallery`, at `12a96f0af` with three bench tests
(`4eee6f91c`, merged as `b3a6c001a`; the merge brought no change to the measured loops). Odin
dev-2026-12, `--release` (`-o:speed`) with `-debug`, one thread:

```sh
mirai test plugins/physics/runtime/sim bench_candidates_vof bench_candidates_shallow \
    --no-gpu --release -debug -define:PHYSICS_BENCH=true
mirai test engine/audio bench_candidates --no-gpu --release -debug -define:AUDIO_BENCHMARK=true
mirai test audio benchmark_candidates_alone --no-gpu --release -define:AUDIO_BENCHMARK=true
```

`mirai test` renames the PDB from its staging name, which the executable still names, so DbgHelp
finds no symbols. The runs here copied `bin/tests/<suite>.pdb` back to that name
(`.<suite>-build-<pid>.pdb`) and ran `bin/tests/<suite>.exe -tests:<name>`.

**Machine:** not idle. Another engine editor (another session's) was open, and other sessions
were building at times. Every row was run in 3 rounds; the tables give the median, and the
noise is the range of the three.

## How a share is measured

- **Sampled in its step.** The thread that steps is sampled every 0.5 ms by mirai's own sampler
  (`platform/sampler.odin`). A sample is of a candidate when the instruction that ran is in the
  source lines of its procedure, or in those of a procedure inlined into it. The inlined frames
  come from DbgHelp's inline traces (`SymQueryInlineTrace`, `SymGetLineFromInlineContextW`),
  because the line table of a function gives inlined code the line of its outermost call. A
  share is a candidate's samples over the loop's samples, rescaled to the time the step took of
  that loop (99-100 %).
- **Alone.** Each candidate is called again on the state the last step left and timed, best
  of 0.3 s of calls. The thread is sampled meanwhile as a check of the attribution: 90-100 % of
  those samples land in the candidate (`vof_residual_at`: 90-94 %, the rest is the loop around
  it).
- **In place (audio).** The reverb network's 16 cascades and the EQ of each voice whose EQ is
  on, timed on their real filters after a second of the scenario, on copies of their states.

Two traps, both found on the way:

- **The stack cannot pick the samples of a step.** `eq_run`, `vof_relax_pressure` and other
  procedures end the unwinding at their own frame. A test for "inside the step" by the stack
  dropped all their samples, so `eq_stages` showed 0 % and `vof_through` 43 % of a Minimal step.
  Every sample now counts, and only the measured loop is sampled.
- **SymFromAddr misnames the anonymous procedures.** `vof_relax`'s sweep is named
  `__extendhfsf2`. The lines are right, and the attribution goes by lines.

## The table

| | candidate | where (scenario) | its step | share of the step | noise | time a call (alone) | in its step |
|---|---|---|---|---|---|---|---|
| O9 | `hadamard` (inlined) | room reverb, Network, 64 voices | chunk 114 µs | **10.1 %** | 10.1-10.3 | 53 ns (52.6-53.7) | 12.8 µs a chunk, 50 ns a sample |
| O10 | `eq_stages`, the network's 16 cascades of 3 | the same | chunk 114 µs | **19.4 %** | 19.1-20.3 | 1.39 µs a cascade of 256 | 24.2 µs a chunk (22.4 in place) |
| O10 | `eq_stages`, 64 voices' EQ, 3 stages | 64 voices 20× far (air), Steam_Audio | chunk 305 µs | **34.1 %** | 33.4-34.2 | 1.39 µs | 104 µs (89.7 in place) |
| O10 | | the same, Deep | chunk 309 µs | **33.2 %** | 32.9-33.9 | | 104 µs (89.9 in place) |
| O10 | | 64 voices occluded, Steam_Audio | chunk 299 µs | **31.9 %** | 31.6-33.3 | | 94.6 µs (90.3 in place) |
| O10 | | the same, Deep | chunk 299 µs | **32.4 %** | 32.1-32.5 | | 94.8 µs (90.5 in place) |
| O11 | `vof_mollify` | VOF Minimal, Capillary, 24 cells | 188 ms | **16.1 %** | 16.1-16.1 | 1.88 ms (1.78-1.88) every slab, 105 ns a cell | 1.99 ms a substep |
| O11 | | Minimal, Capillary, 32 | 445 ms | **16.5 %** | 16.4-16.7 | 4.22 ms (4.19-4.40), 103 ns a cell | 4.57 ms |
| O11 | | Complete, Capillary, 24 | 201 ms | **14.5 %** | 14.5-14.7 | 1.86 ms, 104 ns a cell | 1.98 ms |
| O11 | | Complete, Capillary, 32 | 493 ms | **13.8 %** | 13.5-13.8 | 4.42 ms, 108 ns a cell | 4.51 ms |
| O12 | `vof_relax_pressure` | VOF Minimal, no forces, 24 cells | 94.0 ms | **57.6 %** | 57.5-57.6 | 53.6 µs a colour (3699 cells), 14.5 ns a cell | 3.56 ms a substep (30 passes × 2 colours) |
| O12 | | Minimal, no forces, 32 | 242 ms | **59.9 %** | 59.8-60.0 | 132 µs (9497 cells), 13.9 ns a cell | 9.06 ms |
| O12 | | Minimal, Capillary, 24 | 188 ms | **31.9 %** | 31.8-32.0 | 57.5 µs, 14.3 ns a cell | 3.92 ms |
| O12 | | Minimal, Capillary, 32 | 445 ms | **33.7 %** | 33.1-33.8 | 132 µs, 14.1 ns a cell | 9.39 ms |
| O12 | `vof_relax` | VOF Complete, no forces, 24 cells | 117 ms | **22.7 %** | 22.4-22.9 | 45.2 µs a sweep of the finest level (8036 cells), 5.6 ns a cell | 1.85 ms a substep |
| O12 | | Complete, no forces, 32 | 281 ms | **22.8 %** | 22.6-22.9 | 121 µs (19614 cells), 6.2 ns a cell | 4.26 ms |
| O12 | | Complete, Capillary, 24 | 201 ms | **13.2 %** | 13.1-13.6 | 47.1 µs, 5.8 ns a cell | 1.78 ms |
| O12 | | Complete, Capillary, 32 | 493 ms | **15.6 %** | 15.5-16.1 | 121 µs, 6.2 ns a cell | 5.05 ms |
| O12 | `vof_operate` | Complete, no forces, 24 / 32 | | **4.5 / 4.6 %** | 4.2-4.6 | 42.2 / 113 µs a level, 5.3 / 5.8 ns a cell | 0.36 / 0.86 ms |
| O12 | | Complete, Capillary, 24 / 32 | | **2.8 / 3.0 %** | 2.7-3.2 | 43.8 / 112 µs | 0.38 / 0.97 ms |
| O12 | `vof_residual_at` (inlined) | Complete, no forces, 24 / 32 | | **6.6 / 6.5 %** | 6.5-6.7 | 5.3 / 5.9 ns a cell | 0.54 / 1.23 ms |
| O12 | | Complete, Capillary, 24 / 32 | | **4.0 / 4.4 %** | 3.8-4.5 | 5.5 / 5.9 ns a cell | 0.54 / 1.43 ms |
| O12 | `vof_viscous` (its relaxation) | Minimal, Capillary, 24 / 32 | | **22.0 / 21.0 %** | 21.0-22.1 | 285 / 648 µs a parity | 2.71 / 5.84 ms (8 parities) |
| O12 | | Complete, Capillary, 24 / 32 | | **19.2 / 17.5 %** | 17.4-19.3 | 278 / 663 µs | 2.61 / 5.74 ms |
| O13 | `shallow_step`, all of it | 8 trays of 32² (812 wet cells), shaken | 4.35 ms (544 µs a tray) | **99.9 %** | 99.9-99.9 | 550 µs a tray | 6.2 substeps a tray |
| O13 | `shallow_minmod` (inlined) | the same | | **34.1 %** | 33.6-34.1 | | 6.2 ns a call (6 a wet cell a substep) |
| O13 | `shallow_velocity` (inlined) | the same | | **4.3 %** | 4.2-4.6 | | 0.6 ns a call (8 a wet cell a substep) |

Notes on the rows:

- **O9.** The transform is 50 ns a sample in its step, and 53 ns alone, for 16 values (4 stages
  of 8 butterflies and a scaling): the scalar loop with its `continue` is not unrolled into
  straight code. The Plate model runs none of O9 or O10.
- **O10.** A cascade of 3 stages over 256 frames takes 1.39 µs alone, one of 4 or 5 takes
  3.37 µs (2.4×, not the 4/3 or 5/3 the stages predict; not explained here). The network and the
  voices of these scenarios run 3 stages, Deep included. In place times the cascades one after
  another from a warm cache, 5-14 % under the sampled time. Near voices in sight need no EQ
  (`benchmark_mixing_ten_milliseconds`' Speakers_Near runs none), which is why the far and the
  occluded ones are measured.
- **O11.** It runs only with the Capillary forces, once a substep over every slab, ~100 ns a
  cell for its 27 weighted neighbours with the wall rule.
- **O12.** In Minimal the pressure's relaxation (`vof_relax_pressure`, the 7-point form over
  faces, not over a level) is the largest row of the table. Its 30 passes a substep (the limit,
  `VOF_ITERATIONS`) times two colours of 54 µs give 3.2 ms, against 3.56 ms sampled. In Complete
  the multigrid's `vof_relax` is the largest of the three stencils, `vof_residual_at` comes next
  and `vof_operate` last. `vof_viscous`, the implicit viscosity, is its own Gauss-Seidel (by
  face parity, not over a list) at ~20 % with the Capillary forces.
- **O13.** The minmod's lines (three compares and a min/max) take a third of the step. The lines
  that call it, its six slopes with their divisions, take another 12.9 %
  (`fluid_shallow.odin:253-254`). The step itself is 0.55 ms a tray, the cheapest of the five
  candidates in absolute time.

What the candidates leave out of their steps (by function, round 2):

- **VOF Minimal, no forces, 24 cells.** `vof_through` (the donor-acceptor flux) 18.4 %,
  `vof_predict` (advection) 8.9 %, `vof_kinds` 4.0 %.
- **VOF Complete, no forces, 24 cells.** `vof_through` 15.1 %, `vof_step`'s own lines (the
  lists, the multigrid's setup inlined) 16.9 %, `vof_predict` 6.9 %.
- **The audio chunk.** `voice_mix_chunk` and `segments_mix`, the voices' resampling and panning,
  take 45-60 % of every scenario.

## Reading

By share of its step, largest first:

1. **O12, Minimal's `vof_relax_pressure`:** 58-60 % of a step without forces, 32-34 % with
   Capillary.
2. **O13, the minmod:** 34 % of a shallow step, 47 % with its slopes.
3. **O10, the biquad cascades:** 32-34 % of a chunk of 64 voices with their EQ on, and 19 % of
   a chunk with the network.
4. **O12, Complete's three stencils:** `vof_relax` 23 %, all three 34 % without forces;
   `vof_viscous` 17-22 % with Capillary.
5. **O11, `vof_mollify`:** 14-17 %, with Capillary only.
6. **O9, `hadamard`:** 10 % of a chunk with the network.

In absolute time the VOF rows are 0.4-9.4 ms a substep (12-13 substeps a step), the audio rows
12-104 µs of a chunk of 5.3 ms, and the shallow sheet's minmod about 0.19 ms a tray a step.
Which kernel to design is the maintainer's choice.
