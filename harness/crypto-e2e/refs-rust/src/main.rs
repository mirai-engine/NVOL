//! The Rust references as a line filter, for oracle_diff.py (the same protocol as refs.c: each
//! stdin line an operation and its hex arguments, "-" for empty; each stdout line the result
//! in hex, "-" when empty):
//!
//!   chacha_ietf ROUNDS KEY NONCE12 CTR32 MSG   RustCrypto chacha20's ChaCha8, ChaCha12,
//!                                              ChaCha20 (RFC 8439's layout), seeked to block
//!                                              CTR32, applied to MSG
//!   chacha_rng ROUNDS KEY STREAM8 CTR64 LEN    rand_chacha's ChaCha8Rng, ChaCha12Rng,
//!                                              ChaCha20Rng seeded with KEY, set_stream(STREAM8
//!                                              as a little-endian u64), set_word_pos(16 CTR64):
//!                                              LEN bytes of output (the original layout's key
//!                                              stream, the stream id as the nonce)
//!
//! ROUNDS, CTR32, CTR64 and LEN are little-endian hex like refs.c's counters.
use std::io::{self, BufRead, Write};

use chacha20::cipher::{KeyIvInit, StreamCipher, StreamCipherSeek};
use chacha20::{ChaCha12, ChaCha20, ChaCha8};
use rand_chacha::{ChaCha12Rng, ChaCha20Rng, ChaCha8Rng};
use rand_core::{RngCore, SeedableRng};

fn unhex(t: &str) -> Vec<u8> {
    if t == "-" {
        return Vec::new();
    }
    assert!(t.len() % 2 == 0, "odd hex length");
    (0..t.len() / 2).map(|i| u8::from_str_radix(&t[2 * i..2 * i + 2], 16).expect("bad hex")).collect()
}

fn le(b: &[u8]) -> u64 {
    b.iter().rev().fold(0u64, |v, &x| v << 8 | x as u64)
}

fn hex(b: &[u8]) -> String {
    if b.is_empty() {
        return "-".to_string();
    }
    b.iter().map(|x| format!("{:02x}", x)).collect()
}

fn ietf<C: KeyIvInit + StreamCipher + StreamCipherSeek>(key: &[u8], nonce: &[u8], ctr: u64, msg: &mut [u8]) {
    let mut c = C::new_from_slices(key, nonce).expect("key or nonce length");
    c.seek(ctr * 64);
    c.apply_keystream(msg);
}

fn rng<R: SeedableRng<Seed = [u8; 32]> + RngCore>(key: &[u8], set: impl Fn(&mut R), n: usize) -> Vec<u8> {
    let mut r = R::from_seed(key.try_into().expect("32-byte key"));
    set(&mut r);
    let mut out = vec![0u8; n];
    r.fill_bytes(&mut out);
    out
}

fn main() {
    let stdin = io::stdin();
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line.expect("stdin");
        let tok: Vec<&str> = line.split(' ').collect();
        let a: Vec<Vec<u8>> = tok[1..].iter().map(|t| unhex(t)).collect();
        let rounds = le(&a[0]);
        let res = match tok[0] {
            "chacha_ietf" => {
                assert_eq!(a.len(), 5, "chacha_ietf: 5 arguments");
                let (key, nonce, ctr) = (&a[1], &a[2], le(&a[3]));
                let mut m = a[4].clone();
                match rounds {
                    8 => ietf::<ChaCha8>(key, nonce, ctr, &mut m),
                    12 => ietf::<ChaCha12>(key, nonce, ctr, &mut m),
                    20 => ietf::<ChaCha20>(key, nonce, ctr, &mut m),
                    _ => panic!("rounds"),
                }
                m
            }
            "chacha_rng" => {
                assert_eq!(a.len(), 5, "chacha_rng: 5 arguments");
                let (key, stream, pos, n) = (&a[1], le(&a[2]), (le(&a[3]) as u128) * 16, le(&a[4]) as usize);
                match rounds {
                    8 => rng::<ChaCha8Rng>(key, |r| { r.set_stream(stream); r.set_word_pos(pos) }, n),
                    12 => rng::<ChaCha12Rng>(key, |r| { r.set_stream(stream); r.set_word_pos(pos) }, n),
                    20 => rng::<ChaCha20Rng>(key, |r| { r.set_stream(stream); r.set_word_pos(pos) }, n),
                    _ => panic!("rounds"),
                }
            }
            op => panic!("unknown operation {}", op),
        };
        writeln!(out, "{}", hex(&res)).expect("stdout");
    }
}
