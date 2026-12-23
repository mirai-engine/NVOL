# Naming and attribution of algorithm variants

NVOL is research and development as well as a library. Every SIMD algorithm keeps all of its
variants ([CONTRIBUTING.md](../CONTRIBUTING.md)), so variants need names that last. Each name
also has to credit the people who did the work. This document fixes how a variant is named, how
its author and sources are recorded, and what happens to it over its life. The rules are
written once and apply to every kernel. They follow the habits of academic citation:

- a stable identifier;
- an author-year label;
- a reference that can be followed;
- a record that is never erased.

## 1. The first iteration keeps the algorithm's name

An algorithm's first implementation in NVOL is named after the algorithm alone: `chacha20`,
`poly1305`, `aes_gcm`. It is the form that its specification defines. It gets no suffix, in its
file and in its functions. Its header (section 4) still names the algorithm's authors and cites
its specification.

## 2. Every other variant: `Algorithm-EponymYear`

A variant is any other implementation of the same algorithm with the same results: another
technique, ISA, data layout, schedule or vendor form. It takes a permanent identifier:

```
<Algorithm>-<Eponym><Year>          e.g.  ChaCha20-Andina2077, ChaCha20-Firulais2077
```

- **Algorithm:** the algorithm's usual written name (`ChaCha20`, `AES-GCM`, `BLAKE3`).
- **Eponym:** one word, capitalised, in ASCII letters only, so that it is valid in every
  language and file system. Diacritics are dropped (Alemán → Aleman, Müller → Muller,
  Šimić → Simic). Other scripts are romanised by their usual standard (ISO 9 for Cyrillic,
  Hepburn for Japanese, Pinyin without tones for Chinese). It is one of:
  - the author's surname: the default, as in an author-year citation;
  - an honorific of the author's choice: a nickname, the name of someone dear to the author
    (a person, or a pet or companion animal), a place, or a philosophical reference.

  An honorific never replaces the attribution. The header records who did the work.
- **Year:** the year the variant was first published (a paper, a book, a release). When it was
  never published elsewhere, the year of its first commit in NVOL.
- **Collisions:** two variants with the same algorithm, eponym and year get a lowercase letter,
  as reference lists do: `ChaCha20-Aleman2077a`, `ChaCha20-Aleman2077b`.

**In code.** The identifier is written in lower case with underscores wherever a language
cannot hold `-`, which is every language NVOL emits. It is used for the variant's kernel file,
its functions and its exported symbols:

```
ChaCha20-Andina2077  ->  chacha20_andina2077  (nvol_chacha20_andina2077_xor, ...)
```

The display form with the hyphen is used in the documentation, the parity log and the
benchmark reports.

**Permanence.** Once an identifier is in `main` it is never renamed, reused or given to another
variant, the way a DOI is never reassigned. A correction to a variant keeps its identifier and
is recorded in its header; a new technique is a new variant.

## 3. Status: default, non-default, deprecated, never deleted

Each variant has one status, recorded in its header and in the inventory of its algorithm:

- **default:** the dispatcher picks it on some CPU;
- **non-default:** built, tested and reachable by name, but no dispatcher picks it on the
  machines measured;
- **deprecated:** found slow or obsolete. It falls out of use: no dispatcher picks it, and its
  header says why and since when.

Even a deprecated variant is not deleted. It stays built, tested against the oracle and
reachable by name: hardware changes, published results are revisited, and a deprecated variant
can become the right one again. Code that is wrong (a bug) is fixed. Code that is superseded
within one variant moves to [archive/](../archive/README.md) under the archive rule.

## 4. The header

Every variant, the first iteration included, opens with a header. It goes in the kernel's
module docstring and in the `doc` of its public functions, which the C, C++, Rust and Odin
backends print above each function. The fields, in this order:

```
ChaCha20-Andina2077 (variant of ChaCha20)
Author:     J. Pérez / jperez            real name as written in the author's language, and/or
                                         an alias where the author asks for privacy
Eponym:     Andina: the Andes, the author's home region   (only for an honorific)
Reference:  https://doi.org/10.xxxx/xxxxx                   DOI first; else a stable URL
            Pérez, J. (2077). Title of the book (pp. 1998-2026, sec. 4.2). Publisher.
                                         APA 7, with pages and section, for a book or long text
Derived from: ChaCha20 (Bernstein 2008; RFC 8439)           the parent algorithm or variant
Status:     non-default since 2077-05-01 (docs/benchmarks/...)
Changes:    2077-06-02 fixed the tail for n % 64 == 63 (commit abc1234)
```

- **Author.** The real name keeps its native spelling and its diacritics: the ASCII rule is
  for identifiers only. An alias alone is enough when the author asks for privacy. NVOL never
  asks for more personal data than the author chooses to give.
- **Reference.** A DOI when there is one. Otherwise a stable URL: a specification, an RFC, a
  repository at a tag or commit. For a book or other long text, an APA 7 reference with the
  pages and the section where the algorithm is. Unpublished work cites the NVOL commit and the
  document that describes it. The DOI is added when the work is published.
- **Derived from** gives the lineage, so a chain of variants can be followed back to the
  specification.

Code adapted from another project also gets its entry in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). Attribution in the header does not replace
the license notice, and the notice does not replace the attribution.

## 5. Where it stands

The rule is recorded on 2026-12-21. It is not yet applied to the existing kernels, which
predate it. The work is [docs/PENDING.md](PENDING.md) item 53:

- headers for every kernel;
- identifiers for the existing variants;
- the header carried into the assembly output, which today prints no `doc`;
- a check that every variant has a header.
