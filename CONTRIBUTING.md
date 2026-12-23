# Contributing to NVOL

Bug reports, fixes, kernels and measurements are welcome.

NVOL is low-level infrastructure. Its output is linked into search tools, parsers and engines
that trust it to read only their bytes and to return the exact answer, so one wrong mask or one
off-by-one in a tail loop is a memory-safety bug in every program that uses it. The rules below
follow from that.

## No vibecoding

Code that its author cannot explain line by line is not accepted, whoever or whatever wrote it.
Pull requests produced by autonomous agents, or by prompting a model until the tests pass, are
closed.

You may use an AI assistant only the way you would use a junior engineer:

- to implement a change you designed, whose every line you then review and can defend;
- to translate your own text from your native language into English;
- to open the issues and pull requests you wrote, under your name.

Nothing else. The design, the reasoning, the measurements and the review are yours, and you
answer for them in the review as their author.

## Evidence in every commit and pull request

Every commit and every pull request carries the evidence of what it claims, as snippets and
formulas: code, input, output and the arithmetic that connects them. A description in prose
alone is not enough.

- **A failure:** the smallest input that shows it, the expected and the actual result, and the
  condition that breaks. For example: `memchr(b'a', hay[0..15])` returns `NULL` with `hay[14] ==
  'a'`, because the tail loop runs while `p + 16 <= end` and never covers the last 15 bytes.
- **A fix:** the snippet of the change and the invariant it restores, as a formula. For example:
  every byte in `[start, end)` is read exactly once, and none outside it, so `reads == end -
  start`. Then the test that fails before the fix and passes after it.
- **An improvement:** the measurement before and after, with its unit, its method and its
  formula. For example: instructions per call `= (instr(N) - instr(0)) / N` with `perf stat`,
  `N = 10^6`, best of 15 runs on an idle machine, on the CPU named in the description; and the
  gap `Δ = (new - old) / old`. Show the instructions that changed: the disassembly or the
  generated code, before and after.

## Issues and pull requests

- Open an issue with what you ran, what happened and what you expected, with the evidence above:
  the command, the input, the output and the CPU and OS.
- A pull request goes to `main`. Keep it focused: one behaviour change per pull request, with
  the test that proves it.
- Before opening it, run:

  ```sh
  bash harness/verify.sh
  ```

  It runs the generator's checks, pytest over the generated C and assembly, the C++ header, the
  Rust and Odin harnesses, aarch64 under QEMU and System V under WSL. Say in the description that
  it passed, and on which platform. A step that cannot run on your machine counts as a failure;
  name it, and why.

## Rules for the generator

- `nvol/` is the product, and `generated/` is its output. Never edit `generated/` by hand:
  change the generator and regenerate. `tests/test_generated_sync.py` fails when they differ.
- A kernel is written once, in the IR. Every backend prints it; no backend gets a hand-written
  version of a kernel.
- A new primitive needs its semantics in `nvol/primitives.py`, its lowering for every language
  and for the assembly backend, and an isolated test against that semantics: a vector
  primitive gets its case in `tests/test_prims.py`. A scalar one (`load64`,
  `first_offset64`, ...) is drawn by `tests/test_asm_fuzz.py` for the assembly backend and is
  reached in each language through the kernels' differential tests, until `test_prims` covers
  the scalar primitives too (PENDING 2.3).
- A new kernel needs its oracle in `nvol/oracle.py` and passes `python -m nvol check` against the
  interpreter, which rejects undefined behaviour. A cipher's oracle goes in
  `nvol/oracle_crypto.py`, from its specification, and is checked against the interpreter by its
  own tests (`tests/test_chacha.py`, `test_poly1305.py`, `test_aead.py`): `nvol check` runs only
  the constant-time layers on the crypto functions.
- The generated code is equal to or better than the implementation it replaces, never worse,
  except for a limit of the target language. A row that is worse is a bug, or a documented
  deviation with its cause.
- Implementations are archived, not deleted. An implementation that is replaced, rejected
  after measuring, or no longer reached is never removed outright. It moves to
  [archive/](archive/README.md), where nothing imports, builds or tests it, or it stays in
  place unreachable and is listed there. Either way it stays readable, with what it did and
  why it left.
- Every SIMD algorithm keeps all of its implementations. NVOL is research and development as
  well as a product, so for each SIMD algorithm it carries every variant: each published
  technique, each ISA level, and each vendor's form. It does not keep only the variant that is
  fastest on the machines measured today. There are three reasons:
  - A published algorithm can turn out to be wrong, or to be improvable.
  - A CPU vendor can keep an instruction in the architecture while a later generation runs it
    badly: microcoded, emulated, or slowed down by a mitigation. One example is `pdep`/`pext` on
    AMD before Zen 3; another is `vpgather` after Intel's Gather Data Sampling microcode.
  - A variant that has not been measured, or that loses today, can win on hardware that has not
    been tested yet.

  Each variant is built, tested against the oracle, and reachable by name. The dispatcher only
  picks the default for each CPU. Losing a measurement makes a variant non-default; it does
  not archive the variant. Archiving is for code that is wrong or replaced, not for a correct
  variant that is slower here. The tree does not meet this rule yet; the gaps are item 52 of
  [docs/PENDING.md](docs/PENDING.md).
- No SIMD algorithm is delegated to a language's library. A kernel is NVOL's own, in the IR,
  for every language, even when that language's standard or official library has the same
  algorithm. A fix or a regression upstream changes nothing here. Upstream's state is never a
  reason to drop, skip or stop maintaining one of NVOL's kernels. This is
  [docs/DESIGN.md](docs/DESIGN.md) principle 6.
- Variants are named and credited as in [docs/NAMING.md](docs/NAMING.md):
  - The first iteration keeps the algorithm's name.
  - Every other variant is `Algorithm-EponymYear` (an ASCII eponym; `chacha20_andina2077` in
    code). Its identifier is permanent.
  - A header gives the author (real name in native spelling, or an alias), the DOI or URL
    (APA 7 with pages and section for a long text), the lineage and the status.
  - A slow or obsolete variant is deprecated (no longer dispatched), never deleted.
- Tests and benchmarks go by algorithm family. A change to one family (ChaCha20, AES-GCM,
  Teddy, ...) is checked by one verify of that whole family: every language and every syntax
  (C, C++, Rust, Odin, Python, NASM, MASM, GNU as, aarch64) and every step (the IR and asm
  checks, the native suites, QEMU, the constant-time layers), narrowed to that family. That
  verify closes the item. Its benchmark is likewise one run of the family in every language,
  side by side, on an idle machine. The reasons: the result answers one question, the run
  is short enough to repeat, and a comparison between languages is made under the same
  conditions. The two commands are `harness/verify.sh --family <name>` and
  `harness/bench-family.sh <name>`.
  - A change to shared code (the IR, a primitive, a backend, the assembler, the harness) can
    reach every family, so it runs the whole suite: once before the merge to `main`, not for
    each commit.
  - The verify's own target is about an hour for the whole suite (59 min on 2026-12-23).
  - The family verify is for work on one machine. `--changed` (the steps the changed files
    reach) stays as it is: it suits bulk work spread over several real machines, each running
    its share of the steps.
  - The unit is the machine, not the agent. NVOL works at the level of instructions, ports
    and caches, so its measurements are sensitive to noise: two agents on one machine
    disturb each other's counters and timings, and so does anything else running there. In
    a project whose results did not depend on the hardware's state, the unit would be the
    agent.
- Code adapted from another project gets its entry in
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) in the same change: the project, its
  license, the copyright holder as its repository states it, and where it lives here.

## Commits

One change per commit, in the imperative: what it does, then why it had to be done that way,
with the evidence described above. Tests and the documentation that states the new behaviour
travel with the code. Small follow-ups get their own commit.

## Documentation

The documents in `docs/` are part of the product, and they are held to the same rule as the
code: a claim is true only while something checks it.

- One claim per sentence. Numbers carry their unit and the way they were measured.
- State the present, not a wish. What the tree does not do yet belongs in
  [docs/PENDING.md](docs/PENDING.md).
- Say where the edge is: a feature that works for a subset says which subset.
- Name the proof: a paragraph that claims behaviour ends with the test or the script that shows
  it.
- When a change makes a sentence in `docs/` false, changing that sentence is part of the change.

## License

By contributing, you agree that your contribution is licensed under the terms of both
[MIT](LICENSE-MIT) and [Apache-2.0](LICENSE-APACHE), as the rest of NVOL.
