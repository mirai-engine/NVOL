# Cryptography API rules

The rules every cryptography kernel of phase C follows (`docs/PENDING.md`, C1), and how each
is checked. The algorithms come from their specifications through the oracle,
`nvol/oracle_crypto.py`; these rules are about what the generated code may do with secrets and
what the API promises.

## 1. Constant time

A function that handles a secret is a `ct` function: `Builder(..., ct=True, secret=(...))`
names its secret parameters. An integer parameter named there holds a secret; a pointer
parameter points to secret data.

- **Secret:** keys, key schedules, cipher and MAC states, plaintexts, and a tag the function
  computes before it is compared.
- **Public:** lengths, nonces, associated data, ciphertexts, and the tag a caller received.

No branch, loop condition, conditional move, memory address or table index may depend on a
secret, and a secret may reach another function only as a secret parameter of a `ct` function.
A secret may be computed with, stored and returned. The one secret-derived value meant to leave
is a verification's answer, and the caller branches on it.

Three checks, each with its own seeded secret branch as a red check:

| Layer | What it reads | Where it runs |
|---|---|---|
| IR (`nvol/ctcheck.py`) | the IR of every `ct` function, before any backend | `python -m nvol check`, the `check` step |
| Assembly (`nvol/asm/ctcheck.py`) | NVOL's own machine code, x86-64 (System V, Win64) and A64 | `python -m nvol check`, the `check` step |
| valgrind (`harness/ct/`) | what each compiler made of the generated C, C++, Rust and Odin, and NVOL's assembly, at run time | the `ct` step of `harness/verify.sh`, in WSL |

The IR and assembly checks are static. They do not track memory beyond the stack's spill
slots, so a pointer a `ct` function reads secrets through must itself be named secret.
valgrind sees the program the compiler actually produced, but only on the inputs it runs, and
it does not report a conditional move: memcheck makes the result undefined and reports only a
branch or an address that uses it later (checked with valgrind 3.25.1, audit A40). A conditional
move on a secret is therefore refused by the first two layers only.

valgrind runs on x86-64 only: it does not run under QEMU's user mode, so the A64 code has the
first two layers.

## 2. Verification

- **Comparing a tag:** an open never uses `memcmp`, an early exit or a comparison the
  language may turn into one. The (X)ChaCha20-Poly1305 opens fold the 16 bytes as two u64
  XORs ORed together, and turn the result into 0 or 1 without a branch. `nvol_ct_eq(a, b, len)`
  does the same for any length, for callers: it returns 1 when equal and 0 otherwise, and its
  time depends on `len` only.
- **No plaintext on a bad tag:** the output buffer of a failed open holds no plaintext byte
  when the open returns.
  - (X)ChaCha20-Poly1305 computes and checks the tag first, then decrypts into the output and
    masks every byte with the check's result (all ones or zero, through `barrier64`). Without
    a branch on the result, the plaintext is in the buffer while the open runs, and zeros are
    there when it returns.
  - Where decryption and authentication run in one pass (AEGIS), the open wipes the output with
    `nvol_wipe` before it reports the failure.
- **Results:** they follow libsodium's where one exists, except where noted.
  - An encrypt returns 0, or 1 when it refuses its input (section 4).
  - A decrypt returns 0 when the tag matched, and 1 when it did not or the input was refused.
  - A verify returns 1 when the tag is valid and 0 otherwise. libsodium's
    `crypto_aead_*_verify` does not exist, and its `crypto_onetimeauth_verify` returns 0 on
    success. NVOL's verify answers the question its name asks, like `nvol_ct_eq`.
- **Refused inputs:** an open refuses a tag length the algorithm does not define, as the
  oracle does (`ValueError` there, an error result in the kernels).

## 3. Wiping

`nvol_wipe(p, len)` zeroes `p[0..len)` with volatile stores, which no compiler may remove as
dead even when the buffer is freed right after.

- **The caller's buffers:** NVOL allocates nothing. Key schedules and states live in buffers
  the caller passes, as the byte-set classes do, and the caller wipes them with `nvol_wipe`
  when done. Each kernel's documentation names the buffers that hold secrets.
- **Not wiped:** copies a kernel leaves in registers or in its own stack frame.
  - NVOL's IR has no local arrays. A kernel's temporaries are registers, plus spill slots when
    registers run out, and nothing clears them on return.
  - libsodium clears its named local buffers with `sodium_memzero`; NVOL has no such buffers
    to clear.
  - Clearing the stack is the caller's choice, as libsodium's `sodium_stackzero` offers.

## 4. Nonces and limits

NVOL generates no nonces, keys or random numbers. The caller provides them.

- **Nonce reuse:** a nonce must never repeat under the same key. Each specification says what
  a repeat reveals.
- **Random nonces:**

  | Algorithm | Random nonces | Source |
  |---|---|---|
  | AES-GCM with a 96-bit IV | at most 2^32 encryptions per key | SP 800-38D, section 8.3 |
  | AEGIS-128L | up to 2^48 messages per key | draft-irtf-cfrg-aegis-aead-18, section 10.1 |
  | AEGIS-256 | no practical limit | draft-irtf-cfrg-aegis-aead-18, section 10.1 |
  | XChaCha20-Poly1305 | the 192-bit nonce is meant to be random | draft-irtf-cfrg-xchacha |
  | ChaCha20-Poly1305 | a counter is the safe choice for its 96-bit nonce | RFC 8439 |
- **Limits refused:** a kernel refuses an input that would break its algorithm's limits, as
  the oracle does. It returns 1 (a verify: 0) and writes nothing:
  - a ChaCha block counter that would wrap: past 2^32 blocks in RFC 8439's layout (also
    ChaCha20-Poly1305's 2^38 - 64 bytes), past 2^64 in the original and XChaCha20 layouts;
  - a ChaCha round count other than 8, 12 or 20;
  - a deterministic random output over 2^38 bytes;
  - more CTR blocks than its counter field holds;
  - an empty GCM IV;
  - an XTS data unit shorter than one block or longer than 2^20 blocks;
  - equal XTS key halves.
