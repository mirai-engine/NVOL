// The ct functions of the generated Rust under valgrind (driver.c's cases): built by
// run-valgrind.sh with rustc, the generated module included by path, poison.c linked.
#[path = "nvol.rs"]
mod nvol;
use nvol::raw::*;

extern "C" {
    fn nvol_ct_secret(p: *const u8, n: usize);
    fn nvol_ct_public(p: *const u8, n: usize);
    fn nvol_ct_under_valgrind() -> i32;
}

static mut RS: u64 = 0x9E3779B97F4A7C15;
fn rnd() -> u8 {
    unsafe {
        RS ^= RS << 13; RS ^= RS >> 7; RS ^= RS << 17;
        RS as u8
    }
}

fn eq(a: &[u8], b: &[u8]) -> u32 {
    unsafe {
        nvol_ct_secret(a.as_ptr(), a.len());
        nvol_ct_secret(b.as_ptr(), b.len());
        let r = nvol_ct_eq(a.as_ptr(), b.as_ptr(), a.len());
        nvol_ct_public(&r as *const u32 as *const u8, 4);
        nvol_ct_public(a.as_ptr(), a.len());
        nvol_ct_public(b.as_ptr(), b.len());
        r
    }
}

/// NVOL_CASES (harness/verify.sh --family): only these families, or all when it is empty.
fn want(name: &str) -> bool {
    let v = std::env::var("NVOL_CASES").unwrap_or_default();
    v.is_empty() || v.split(' ').any(|c| c == name)
}

fn main() {
    if unsafe { nvol_ct_under_valgrind() } == 0 {
        eprintln!("not under valgrind: the check would prove nothing");
        std::process::exit(2);
    }
    let mut failures = 0;
    for &n in &[0usize, 1, 2, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 1024] {
        let a: Vec<u8> = (0..n).map(|_| rnd()).collect();
        let mut b = a.clone();
        if eq(&a, &b) != 1 { failures += 1; eprintln!("FAIL ct_eq equal n={n}"); }
        if n > 0 {
            for at in [0, n / 2, n - 1] {
                let bit = 1u8 << (rnd() & 7);
                b[at] ^= bit;
                if eq(&a, &b) != 0 { failures += 1; eprintln!("FAIL ct_eq differ n={n} at={at}"); }
                b[at] ^= bit;
            }
        }
        for off in 0..3 {
            let mut w: Vec<u8> = (0..1200).map(|_| rnd() | 1).collect();
            unsafe {
                nvol_ct_secret(w.as_ptr().add(8 + off), n);
                nvol_wipe(w.as_mut_ptr().add(8 + off), n);
            }
            let bad = w.iter().enumerate()
                .filter(|&(i, &x)| if i >= 8 + off && i < 8 + off + n { x != 0 } else { x == 0 })
                .count();
            if bad != 0 { failures += 1; eprintln!("FAIL wipe n={n} off={off}: {bad} bytes wrong"); }
        }
    }
    // every x86 path, SSE2 (3), SSSE3 (0), AVX2 (1), through the test hook (run-valgrind.sh
    // builds with --cfg nvol_testing): valgrind's CPU has AVX2 (audit A14)
    for &hook in &[3i32, 0, 1] {
    #[cfg(target_arch = "x86_64")]
    nvol_test_set_avx2(hook);
    // ChaCha: driver.c's cases (round trips with the key and the message secret, the
    // deterministic stream against the IETF stream of zeros, RFC 8439 A.1 #1)
    for &n in &[0usize, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031] {
        if !want("chacha") { break; }
        let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
        let nonce: Vec<u8> = (0..24).map(|_| rnd()).collect();
        let m: Vec<u8> = (0..n).map(|_| rnd()).collect();
        let (mut c, mut d) = (vec![0u8; n + 1], vec![0u8; n + 1]);
        unsafe {
            nvol_ct_secret(key.as_ptr(), 32);
            nvol_ct_secret(m.as_ptr(), n);
            for f in 0..7 {
                for pass in 0..2 {
                    let (src, dst) = if pass == 0 { (m.as_ptr(), c.as_mut_ptr()) } else { (c.as_ptr(), d.as_mut_ptr()) };
                    let (k, nn) = (key.as_ptr(), nonce.as_ptr());
                    match f {
                        0 => { nvol_chacha_ietf_xor(dst, src, n, k, nn, 9, 8); }
                        1 => { nvol_chacha_xor(dst, src, n, k, nn, 0xFFFF_FFFE, 12); }
                        2 => { nvol_chacha20_ietf_xor(dst, src, n, k, nn, 1); }
                        3 => { nvol_chacha20_xor(dst, src, n, k, nn, 0xFFFF_FFFE); }
                        4 => { nvol_xchacha20_xor(dst, src, n, k, nn, 0xFFFF_FFFE); }
                        5 => { nvol_chacha_xor(dst, src, n, k, nn, 0, 20); }
                        _ => { nvol_chacha_ietf_xor(dst, src, n, k, nn, 0, 12); }
                    }
                }
                nvol_ct_public(d.as_ptr(), n);
                nvol_ct_public(m.as_ptr(), n);
                if d[..n] != m[..] { failures += 1; eprintln!("FAIL chacha function {f} n={n}"); }
                nvol_ct_secret(m.as_ptr(), n);
            }
            let mut sub = [0u8; 32];
            nvol_hchacha20(sub.as_mut_ptr(), key.as_ptr(), nonce.as_ptr());
            let z = vec![0u8; n + 1];
            nvol_random_deterministic(d.as_mut_ptr(), n, key.as_ptr());
            nvol_chacha20_ietf_xor(c.as_mut_ptr(), z.as_ptr(), n, key.as_ptr(), b"LibsodiumDRG".as_ptr(), 0);
            nvol_ct_public(c.as_ptr(), n);
            nvol_ct_public(d.as_ptr(), n);
            if c[..n] != d[..n] { failures += 1; eprintln!("FAIL random_deterministic n={n}"); }
            nvol_ct_public(key.as_ptr(), 32);
            nvol_ct_public(m.as_ptr(), n);
        }
    }
    let (key, nonce, z) = ([0u8; 32], [0u8; 12], [0u8; 64]);
    let mut c = [0u8; 64];
    unsafe {
        nvol_ct_secret(key.as_ptr(), 32);
        nvol_chacha20_ietf_xor(c.as_mut_ptr(), z.as_ptr(), 64, key.as_ptr(), nonce.as_ptr(), 0);
        nvol_ct_public(c.as_ptr(), 64);
    }
    if c[..8] != [0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90] { failures += 1; eprintln!("FAIL chacha20 RFC 8439 A.1 #1"); }
    // Salsa20: driver.c's cases (round trips with the key and the message secret, XSalsa20
    // against Salsa20 under HSalsa20's subkey)
    for &n in &[0usize, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031] {
        if !want("salsa") { break; }
        let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
        let nonce: Vec<u8> = (0..24).map(|_| rnd()).collect();
        let m: Vec<u8> = (0..n).map(|_| rnd()).collect();
        let (mut c, mut d) = (vec![0u8; n + 1], vec![0u8; n + 1]);
        unsafe {
            nvol_ct_secret(key.as_ptr(), 32);
            nvol_ct_secret(m.as_ptr(), n);
            for f in 0..6 {
                for pass in 0..2 {
                    let (src, dst) = if pass == 0 { (m.as_ptr(), c.as_mut_ptr()) } else { (c.as_ptr(), d.as_mut_ptr()) };
                    let (k, nn) = (key.as_ptr(), nonce.as_ptr());
                    match f {
                        0 => { nvol_salsa_xor(dst, src, n, k, nn, 0xFFFF_FFFE, 8); }
                        1 => { nvol_salsa_xor(dst, src, n, k, nn, 9, 12); }
                        2 => { nvol_salsa20_xor(dst, src, n, k, nn, 0xFFFF_FFFE); }
                        3 => { nvol_salsa2012_xor(dst, src, n, k, nn, 0); }
                        4 => { nvol_salsa208_xor(dst, src, n, k, nn, 1); }
                        _ => { nvol_xsalsa20_xor(dst, src, n, k, nn, 0xFFFF_FFFE); }
                    }
                }
                nvol_ct_public(d.as_ptr(), n);
                nvol_ct_public(m.as_ptr(), n);
                if d[..n] != m[..] { failures += 1; eprintln!("FAIL salsa function {f} n={n}"); }
                nvol_ct_secret(m.as_ptr(), n);
            }
            let mut sub = [0u8; 32];
            let z = vec![0u8; n + 1];
            nvol_hsalsa20(sub.as_mut_ptr(), key.as_ptr(), nonce.as_ptr());
            nvol_salsa20_xor(c.as_mut_ptr(), z.as_ptr(), n, sub.as_ptr(), nonce[16..].as_ptr(), 0);
            nvol_xsalsa20_xor(d.as_mut_ptr(), z.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), 0);
            nvol_ct_public(c.as_ptr(), n);
            nvol_ct_public(d.as_ptr(), n);
            if c[..n] != d[..n] { failures += 1; eprintln!("FAIL xsalsa20 n={n}"); }
            nvol_ct_public(key.as_ptr(), 32);
            nvol_ct_public(sub.as_ptr(), 32);
            nvol_ct_public(m.as_ptr(), n);
        }
    }
    // XSalsa20-Poly1305: driver.c's cases (seal, verify and open back; a changed tag refused
    // with zeros)
    for &n in &[0usize, 1, 31, 32, 33, 255, 300, 1031] {
        if !want("secretbox") { break; }
        let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
        let nonce: Vec<u8> = (0..24).map(|_| rnd()).collect();
        let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
        let (mut c, mut d, mut tag) = (vec![0u8; n + 1], vec![0u8; n + 1], [0u8; 16]);
        unsafe {
            nvol_ct_secret(key.as_ptr(), 32);
            nvol_ct_secret(m.as_ptr(), n);
            nvol_secretbox_detached(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, nonce.as_ptr(), key.as_ptr());
            nvol_ct_public(c.as_ptr(), n);
            nvol_ct_public(tag.as_ptr(), 16);
            for bad in 0..2 {
                if bad == 1 { tag[9] ^= 1; }
                let v = nvol_secretbox_verify(tag.as_ptr(), c.as_ptr(), n, nonce.as_ptr(), key.as_ptr());
                let r = nvol_secretbox_open_detached(d.as_mut_ptr(), c.as_ptr(), tag.as_ptr(), n, nonce.as_ptr(), key.as_ptr());
                nvol_ct_public(&v as *const u32 as *const u8, 4);
                nvol_ct_public(&r as *const u32 as *const u8, 4);
                nvol_ct_public(d.as_ptr(), n);
                nvol_ct_public(m.as_ptr(), n);
                let ok = if bad == 1 { v == 0 && r == 1 && d[..n].iter().all(|&b| b == 0) }
                         else { v == 1 && r == 0 && d[..n] == m[..n] };
                if !ok { failures += 1; eprintln!("FAIL secretbox n={n} bad={bad}: v={v} r={r}"); }
                nvol_ct_secret(m.as_ptr(), n);
            }
            nvol_ct_public(key.as_ptr(), 32);
            nvol_ct_public(m.as_ptr(), n);
        }
    }
    // AES: driver.c's cases (each key expanded, CTR there and back; the fallback without AES-NI)
    let avail = unsafe { nvol_aes_available() };
    for &bits in &[128u32, 256] {
        if !want("aes") { break; }
        for &n in &[0usize, 1, 15, 16, 17, 127, 128, 129, 300, 1031] {
            let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
            let ctr: Vec<u8> = (0..16).map(|_| rnd()).collect();
            let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
            let (mut rk, mut c, mut d) = ([0u8; 240], vec![0u8; n + 1], vec![0u8; n + 1]);
            let rounds = if bits == 128 { 10 } else { 14 };
            unsafe {
                nvol_ct_secret(key.as_ptr(), 32);
                nvol_ct_secret(m.as_ptr(), n);
                let e = if bits == 128 { nvol_aes128_expand(rk.as_mut_ptr(), key.as_ptr()) }
                        else { nvol_aes256_expand(rk.as_mut_ptr(), key.as_ptr()) };
                let r1 = nvol_aes_ctr_xor(c.as_mut_ptr(), m.as_ptr(), n, rk.as_ptr(), rounds, ctr.as_ptr());
                let r2 = nvol_aes_ctr_xor(d.as_mut_ptr(), c.as_ptr(), n, rk.as_ptr(), rounds, ctr.as_ptr());
                nvol_ct_public(d.as_ptr(), n);
                nvol_ct_public(m.as_ptr(), n);
                let ok = (e, r1, r2) == (0, 0, 0) && d[..n] == m[..n];
                if !ok { failures += 1; eprintln!("FAIL aes-{bits} n={n} avail={avail}: {e} {r1} {r2}"); }
                nvol_ct_public(key.as_ptr(), 32);
                nvol_ct_public(rk.as_ptr(), 240);
                nvol_ct_public(c.as_ptr(), n);
            }
        }
    }
    // AES-GCM: driver.c's cases (seal, verify and open back; a changed tag refused with zeros;
    // the fallback without AES-NI)
    for &bits in &[128u32, 256] {
        if !want("gcm") { break; }
        for &n in &[0usize, 1, 15, 16, 17, 127, 128, 129, 300, 1031] {
            let a = n % 40;
            let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
            let iv: Vec<u8> = (0..12).map(|_| rnd()).collect();
            let ad: Vec<u8> = (0..a + 1).map(|_| rnd()).collect();
            let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
            let (mut st, mut c, mut d, mut tag) = (vec![0u8; 512], vec![0u8; n + 1], vec![0u8; n + 1], [0u8; 16]);
            unsafe {
                nvol_ct_secret(key.as_ptr(), 32);
                nvol_ct_secret(m.as_ptr(), n);
                let e = if bits == 128 { nvol_aes128gcm_init(st.as_mut_ptr(), key.as_ptr()) } else { nvol_aes256gcm_init(st.as_mut_ptr(), key.as_ptr()) };
                let r = if bits == 128 { nvol_aes128gcm_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, ad.as_ptr(), a, iv.as_ptr(), st.as_ptr()) }
                        else { nvol_aes256gcm_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, ad.as_ptr(), a, iv.as_ptr(), st.as_ptr()) };
                nvol_ct_public(c.as_ptr(), n);
                nvol_ct_public(tag.as_ptr(), 16);
                for bad in 0..2 {
                    if bad == 1 { tag[9] ^= 1; }
                    let v = if bits == 128 { nvol_aes128gcm_verify(tag.as_ptr(), c.as_ptr(), n, ad.as_ptr(), a, iv.as_ptr(), st.as_ptr()) }
                            else { nvol_aes256gcm_verify(tag.as_ptr(), c.as_ptr(), n, ad.as_ptr(), a, iv.as_ptr(), st.as_ptr()) };
                    let o = if bits == 128 { nvol_aes128gcm_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), ad.as_ptr(), a, iv.as_ptr(), st.as_ptr()) }
                            else { nvol_aes256gcm_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), ad.as_ptr(), a, iv.as_ptr(), st.as_ptr()) };
                    nvol_ct_public(&v as *const u32 as *const u8, 4);
                    nvol_ct_public(&o as *const usize as *const u8, std::mem::size_of::<usize>());
                    nvol_ct_public(d.as_ptr(), n);
                    nvol_ct_public(m.as_ptr(), n);
                    let ok = if bad == 1 { (e, r, v, o) == (0, 0, 0, 1) && d[..n].iter().all(|&b| b == 0) }
                             else { (e, r, v, o) == (0, 0, 1, 0) && d[..n] == m[..n] };
                    if !ok { failures += 1; eprintln!("FAIL aes-{bits}-gcm n={n} bad={bad}: {e} {r} {v} {o}"); }
                    nvol_ct_secret(m.as_ptr(), n);
                }
                nvol_ct_public(key.as_ptr(), 32);
                nvol_ct_public(st.as_ptr(), 512);
                nvol_ct_public(m.as_ptr(), n);
            }
        }
    }
    // AES-XTS: driver.c's cases (each length encrypted and decrypted back; the fallback without AES-NI)
    for &bits in &[128u32, 256] {
        if !want("xts") { break; }
        for &n in &[16usize, 17, 31, 32, 127, 128, 129, 150, 300, 1031] {
            let key: Vec<u8> = (0..64).map(|_| rnd()).collect();
            let tw: Vec<u8> = (0..16).map(|_| rnd()).collect();
            let m: Vec<u8> = (0..n).map(|_| rnd()).collect();
            let (mut st, mut c, mut d) = (vec![0u8; 768], vec![0u8; n], vec![0u8; n]);
            unsafe {
                nvol_ct_secret(key.as_ptr(), 64);
                nvol_ct_secret(m.as_ptr(), n);
                let (e, r1, r2) = if bits == 128 {
                    (nvol_aes128xts_init(st.as_mut_ptr(), key.as_ptr()),
                     nvol_aes128xts_encrypt(c.as_mut_ptr(), m.as_ptr(), n, tw.as_ptr(), st.as_ptr()),
                     nvol_aes128xts_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tw.as_ptr(), st.as_ptr()))
                } else {
                    (nvol_aes256xts_init(st.as_mut_ptr(), key.as_ptr()),
                     nvol_aes256xts_encrypt(c.as_mut_ptr(), m.as_ptr(), n, tw.as_ptr(), st.as_ptr()),
                     nvol_aes256xts_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tw.as_ptr(), st.as_ptr()))
                };
                nvol_ct_public(d.as_ptr(), n);
                nvol_ct_public(m.as_ptr(), n);
                let ok = (e, r1, r2) == (0, 0, 0) && d == m;
                if !ok { failures += 1; eprintln!("FAIL aes-{bits}-xts n={n} avail={avail}: {e} {r1} {r2}"); }
                nvol_ct_public(key.as_ptr(), 64);
                nvol_ct_public(st.as_ptr(), 768);
                nvol_ct_public(c.as_ptr(), n);
            }
        }
    }
    // AEGIS: driver.c's cases (seal and open back; a changed tag refused with zeros; the
    // fallback without AES-NI)
    for wide in 0..2 {
        if !want("aegis") { break; }
        for (li, &n) in [0usize, 1, 15, 16, 17, 31, 32, 33, 300, 1031].iter().enumerate() {
            let a = n % 40;
            let tl: u32 = if li & 1 == 1 { 32 } else { 16 };
            let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
            let nonce: Vec<u8> = (0..32).map(|_| rnd()).collect();
            let ad: Vec<u8> = (0..a + 1).map(|_| rnd()).collect();
            let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
            let (mut c, mut d, mut tag) = (vec![0u8; n + 1], vec![0u8; n + 1], [0u8; 32]);
            unsafe {
                nvol_ct_secret(key.as_ptr(), 32);
                nvol_ct_secret(m.as_ptr(), n);
                let r = if wide == 1 { nvol_aegis128l_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), tl, m.as_ptr(), n, ad.as_ptr(), a, nonce.as_ptr(), key.as_ptr()) }
                        else { nvol_aegis256_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), tl, m.as_ptr(), n, ad.as_ptr(), a, nonce.as_ptr(), key.as_ptr()) };
                nvol_ct_public(c.as_ptr(), n);
                nvol_ct_public(tag.as_ptr(), 32);
                for bad in 0..2 {
                    if bad == 1 { tag[5] ^= 1; }
                    let o = if wide == 1 { nvol_aegis128l_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), tl, ad.as_ptr(), a, nonce.as_ptr(), key.as_ptr()) }
                            else { nvol_aegis256_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), tl, ad.as_ptr(), a, nonce.as_ptr(), key.as_ptr()) };
                    nvol_ct_public(&o as *const usize as *const u8, std::mem::size_of::<usize>());
                    nvol_ct_public(d.as_ptr(), n);
                    nvol_ct_public(m.as_ptr(), n);
                    let ok = if bad == 1 { (r, o) == (0, 1) && d[..n].iter().all(|&b| b == 0) }
                             else { (r, o) == (0, 0) && d[..n] == m[..n] };
                    if !ok { failures += 1; eprintln!("FAIL aegis wide={wide} n={n} bad={bad}: {r} {o}"); }
                    nvol_ct_secret(m.as_ptr(), n);
                }
                nvol_ct_public(key.as_ptr(), 32);
                nvol_ct_public(m.as_ptr(), n);
            }
        }
    }
    // BLAKE3: driver.c's cases (keyed_hash of secret data, whole against fed 100 bytes at a time)
    for &n in &[0usize, 1, 64, 65, 1024, 1025, 4097, 9 * 1024 + 5] {
        if !want("blake3") { break; }
        let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
        let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
        let (mut st, mut a, mut b) = (vec![0u8; 2176], [0u8; 64], [0u8; 64]);
        unsafe {
            nvol_ct_secret(key.as_ptr(), 32);
            nvol_ct_secret(m.as_ptr(), n);
            nvol_blake3_init_keyed(st.as_mut_ptr(), key.as_ptr());
            nvol_blake3_update(st.as_mut_ptr(), m.as_ptr(), n);
            nvol_blake3_finalize(st.as_mut_ptr(), a.as_mut_ptr(), 64);
            nvol_blake3_init_keyed(st.as_mut_ptr(), key.as_ptr());
            let mut at = 0;
            while at < n { let k = (n - at).min(100); nvol_blake3_update(st.as_mut_ptr(), m.as_ptr().add(at), k); at += k; }
            nvol_blake3_finalize(st.as_mut_ptr(), b.as_mut_ptr(), 64);
            nvol_ct_public(a.as_ptr(), 64);
            nvol_ct_public(b.as_ptr(), 64);
            if a != b { failures += 1; eprintln!("FAIL blake3 n={n}: whole and split differ"); }
            nvol_ct_public(key.as_ptr(), 32);
            nvol_ct_public(m.as_ptr(), n);
            nvol_ct_public(st.as_ptr(), 2176);
        }
    }
    // BLAKE2b and BLAKE2s: driver.c's cases (keyed hashing of secret data, whole against fed 7
    // bytes at a time)
    for big in [true, false] {
        if !want("blake2") { break; }
        let half = if big { 64usize } else { 32 };
        for &n in &[0usize, 1, 63, 64, 65, 128, 129, 1000] {
            let key: Vec<u8> = (0..half).map(|_| rnd()).collect();
            let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
            let mut outs = [[0u8; 64]; 2];
            unsafe {
                nvol_ct_secret(key.as_ptr(), half);
                nvol_ct_secret(m.as_ptr(), n);
                for (split, o) in outs.iter_mut().enumerate() {
                    let mut st = [0u8; 256];
                    if big { nvol_blake2b_init(st.as_mut_ptr(), half, key.as_ptr(), half); } else { nvol_blake2s_init(st.as_mut_ptr(), half, key.as_ptr(), half); }
                    let step = if split == 1 { 7 } else { n.max(1) };
                    let mut at = 0;
                    while at < n {
                        let k = (n - at).min(step);
                        if big { nvol_blake2b_update(st.as_mut_ptr(), m.as_ptr().add(at), k); } else { nvol_blake2s_update(st.as_mut_ptr(), m.as_ptr().add(at), k); }
                        at += k;
                    }
                    if big { nvol_blake2b_final(st.as_mut_ptr(), o.as_mut_ptr()); } else { nvol_blake2s_final(st.as_mut_ptr(), o.as_mut_ptr()); }
                    nvol_ct_public(o.as_ptr(), 64);
                    nvol_ct_public(st.as_ptr(), 256);
                }
                if outs[0][..half] != outs[1][..half] { failures += 1; eprintln!("FAIL blake2 big={big} n={n}: whole and split differ"); }
                nvol_ct_public(key.as_ptr(), half);
                nvol_ct_public(m.as_ptr(), n);
            }
        }
    }
    // Poly1305: driver.c's cases (the one-shot tag equals the incremental one, key and message
    // secret)
    for &n in &[0usize, 1, 15, 16, 17, 33, 64, 255, 1031] {
        if !want("poly1305") { break; }
        let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
        let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
        let (whole, mut t1, mut t2, mut st) = (n - n % 16, [0u8; 16], [0u8; 16], [0u8; 64]);
        let cut = whole / 32 * 16;
        unsafe {
            nvol_ct_secret(key.as_ptr(), 32);
            nvol_ct_secret(m.as_ptr(), n);
            nvol_poly1305(t1.as_mut_ptr(), m.as_ptr(), n, key.as_ptr());
            nvol_poly1305_init(st.as_mut_ptr(), key.as_ptr());
            nvol_poly1305_blocks(st.as_mut_ptr(), m.as_ptr(), cut, 1);
            nvol_poly1305_blocks(st.as_mut_ptr(), m.as_ptr().add(cut), whole - cut, 1);
            nvol_poly1305_finish(t2.as_mut_ptr(), st.as_mut_ptr(), m.as_ptr().add(whole), n % 16);
            nvol_ct_public(t1.as_ptr(), 16);
            nvol_ct_public(t2.as_ptr(), 16);
            nvol_ct_public(key.as_ptr(), 32);
            nvol_ct_public(m.as_ptr(), n);
        }
        if t1 != t2 { failures += 1; eprintln!("FAIL poly1305 n={n}: one-shot and incremental differ"); }
    }
    // ChaCha20-Poly1305 and XChaCha20-Poly1305: driver.c's cases (a round trip; a changed tag
    // refused with the output zeroed, on the same branch-free path)
    for &n in &[0usize, 1, 17, 64, 255, 300, 1031] {
        if !want("aead") { break; }
        for x in [false, true] {
            let key: Vec<u8> = (0..32).map(|_| rnd()).collect();
            let nonce: Vec<u8> = (0..24).map(|_| rnd()).collect();
            let ad: Vec<u8> = (0..n % 19 + 1).map(|_| rnd()).collect();
            let m: Vec<u8> = (0..n + 1).map(|_| rnd()).collect();
            let (mut c, mut d, mut tag) = (vec![0u8; n + 1], vec![0u8; n + 1], [0u8; 16]);
            let na = n % 19;
            unsafe {
                nvol_ct_secret(key.as_ptr(), 32);
                nvol_ct_secret(m.as_ptr(), n);
                if x { nvol_xchacha20_poly1305_ietf_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, ad.as_ptr(), na, nonce.as_ptr(), key.as_ptr()); }
                else { nvol_chacha20_poly1305_ietf_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, ad.as_ptr(), na, nonce.as_ptr(), key.as_ptr()); }
                nvol_ct_public(c.as_ptr(), n);
                nvol_ct_public(tag.as_ptr(), 16);
                for bad in [false, true] {
                    if bad { tag[5] ^= 1; }
                    let v = if x { nvol_xchacha20_poly1305_ietf_verify(tag.as_ptr(), c.as_ptr(), n, ad.as_ptr(), na, nonce.as_ptr(), key.as_ptr()) }
                            else { nvol_chacha20_poly1305_ietf_verify(tag.as_ptr(), c.as_ptr(), n, ad.as_ptr(), na, nonce.as_ptr(), key.as_ptr()) };
                    let r = if x { nvol_xchacha20_poly1305_ietf_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), ad.as_ptr(), na, nonce.as_ptr(), key.as_ptr()) }
                            else { nvol_chacha20_poly1305_ietf_decrypt(d.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), ad.as_ptr(), na, nonce.as_ptr(), key.as_ptr()) };
                    nvol_ct_public(&v as *const u32 as *const u8, 4);
                    nvol_ct_public(&r as *const u32 as *const u8, 4);
                    nvol_ct_public(d.as_ptr(), n);
                    nvol_ct_public(m.as_ptr(), n);
                    let good = if bad { v == 0 && r == 1 && d[..n].iter().all(|&b| b == 0) } else { v == 1 && r == 0 && d[..n] == m[..n] };
                    if !good { failures += 1; eprintln!("FAIL aead x={x} n={n} bad={bad}: v={v} r={r}"); }
                    nvol_ct_secret(m.as_ptr(), n);
                }
                nvol_ct_public(key.as_ptr(), 32);
                nvol_ct_public(m.as_ptr(), n);
            }
        }
    }
    }
    #[cfg(target_arch = "x86_64")]
    nvol_test_set_avx2(-1);
    if failures != 0 { std::process::exit(1); }
    println!("ct functions under valgrind: ok");
}
