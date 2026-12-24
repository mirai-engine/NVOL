//! Test + benchmark harness for the NVOL-generated Rust module.
#[path = "../../../generated/rust/nvol.rs"]
pub mod nvol;

/// Interleaved A/B timing shared by the benchmark binaries: every round times
/// both closures back to back, alternating which goes first, and keeps each
/// one's best seconds per call. Timing one side fully before the other biased
/// rows by up to ±10 % (PENDING 1.2d).
pub fn ab(fa: &mut dyn FnMut() -> usize, fb: &mut dyn FnMut() -> usize, bytes: usize, rounds: usize) -> (f64, f64) {
    use std::{hint::black_box, time::Instant};
    let iters = ((16 << 20) / bytes.max(1)).clamp(1, 1 << 19);
    let (mut a, mut b) = (f64::MAX, f64::MAX);
    let time = |f: &mut dyn FnMut() -> usize| {
        let t = Instant::now();
        for _ in 0..iters { black_box(f()); }
        t.elapsed().as_secs_f64() / iters as f64
    };
    for r in 0..rounds {
        if r % 2 == 0 {
            a = a.min(time(fa)); b = b.min(time(fb));
        } else {
            b = b.min(time(fb)); a = a.min(time(fa));
        }
    }
    (a, b)
}

#[cfg(test)]
mod tests {
    use super::nvol::{self, raw};

    /// Runs `f` once per x86 path this CPU can take, forced through the generated module's test
    /// hook (built with `--cfg nvol_testing`, as verify's rust step does): SSE2 alone, SSE2/SSSE3,
    /// SSE4.2 without AVX2, AVX2; then back to autodetect. On aarch64: without AES and PMULL
    /// (3), then autodetect (the AES families' two paths). Without the hook, once.
    /// The hook is global, so a lock keeps two tests from forcing paths at the same time (audit A24).
    fn paths(mut f: impl FnMut()) {
        #[cfg(all(nvol_testing, target_arch = "x86_64"))]
        {
            static LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
            let _g = LOCK.lock().unwrap_or_else(|e| e.into_inner());
            let mut hooks = vec![3];
            if std::is_x86_feature_detected!("ssse3") { hooks.push(0); }
            if std::is_x86_feature_detected!("sse4.2") { hooks.push(2); }
            if std::is_x86_feature_detected!("avx2") && std::is_x86_feature_detected!("pclmulqdq") { hooks.push(1); }
            for h in hooks {
                eprintln!("test hook: {h}");
                raw::nvol_test_set_avx2(h);
                f();
            }
            raw::nvol_test_set_avx2(-1);
        }
        #[cfg(all(nvol_testing, target_arch = "aarch64"))]
        {
            static LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
            let _g = LOCK.lock().unwrap_or_else(|e| e.into_inner());
            for h in [3, -1] {
                eprintln!("test hook: {h}");
                raw::nvol_test_set_avx2(h);
                f();
            }
            raw::nvol_test_set_avx2(-1);
        }
        #[cfg(not(all(nvol_testing, any(target_arch = "x86_64", target_arch = "aarch64"))))]
        f();
    }

    /// Teddy needs SSSE3 on x86 (NEON on aarch64): false while the hook forces SSE2 alone,
    /// where NVOL builds no searcher and aho-corasick (asking the real CPU) still does.
    fn teddy_cpu() -> bool {
        #[cfg(target_arch = "x86_64")]
        { raw::NVOL_TEST_HOOK.load(std::sync::atomic::Ordering::Relaxed) != 3 && std::is_x86_feature_detected!("ssse3") }
        #[cfg(not(target_arch = "x86_64"))]
        { true }
    }

    struct Rng(u64);
    impl Rng {
        fn next(&mut self) -> u64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            self.0
        }
        fn below(&mut self, n: usize) -> usize { (self.next() % n as u64) as usize }
    }

    fn ix(p: *const u8, base: *const u8) -> usize { if p.is_null() { usize::MAX } else { p as usize - base as usize } }
    fn naive_find(ns: &[u8], h: &[u8]) -> usize { h.iter().position(|b| ns.contains(b)).unwrap_or(usize::MAX) }
    fn naive_rfind(ns: &[u8], h: &[u8]) -> usize { h.iter().rposition(|b| ns.contains(b)).unwrap_or(usize::MAX) }
    fn naive_count(n: u8, h: &[u8]) -> usize { h.iter().filter(|&&b| b == n).count() }
    fn naive_ascii(h: &[u8]) -> usize { h.iter().position(|&b| b >= 0x80).unwrap_or(usize::MAX) }

    /// Every (ISA-specific) raw function and every dispatcher, on every
    /// length 0..300 at every alignment 0..63, with the match at the edges,
    /// middle, nowhere, plus poison just outside the window.
    #[test]
    fn positional_exhaustive() { paths(|| {
        #[cfg(target_arch = "x86_64")]
        let avx2 = std::is_x86_feature_detected!("avx2");
        let mut rng = Rng(0x9E3779B97F4A7C15);
        let mut buf = vec![b'a'; 300 + 128];
        for len in 0..300usize {
            for off in 0..64usize {
                let mut pos = vec![None, Some(0), Some(len / 2), Some(len.saturating_sub(1))];
                if len > 0 { pos.push(Some(rng.below(len))); }
                for &p in &pos {
                    if len == 0 && p.is_some() { continue; }
                    for hit in [b'z', 0x80u8] {
                        buf.iter_mut().for_each(|b| *b = b'a');
                        if off > 0 { buf[off - 1] = hit; }
                        buf[off + len] = hit;
                        if let Some(p) = p { buf[off + p] = hit; }
                        let h = &buf[off..off + len];
                        let ptr = h.as_ptr();
                        unsafe {
                            let n = [b'x', b'y', hit];
                            // dispatchers
                            assert_eq!(raw::nvol_memchr(hit, ptr, len), naive_find(&[hit], h));
                            assert_eq!(raw::nvol_memrchr(hit, ptr, len), naive_rfind(&[hit], h));
                            assert_eq!(raw::nvol_memchr2(n[1], hit, ptr, len), naive_find(&n[1..], h));
                            assert_eq!(raw::nvol_memrchr2(n[1], hit, ptr, len), naive_rfind(&n[1..], h));
                            assert_eq!(raw::nvol_memchr3(n[0], n[1], hit, ptr, len), naive_find(&n, h));
                            assert_eq!(raw::nvol_memrchr3(n[0], n[1], hit, ptr, len), naive_rfind(&n, h));
                            assert_eq!(raw::nvol_count(hit, ptr, len), naive_count(hit, h));
                            assert_eq!(raw::nvol_count_parity(hit, ptr, len), naive_count(hit, h));
                            assert_eq!(raw::nvol_first_non_ascii(ptr, len), naive_ascii(h));
                            // ISA-specific paths, forced
                            #[cfg(target_arch = "aarch64")]
                            if len >= 16 {
                                assert_eq!(ix(raw::nvol_memchr_neon(hit, ptr, ptr.add(len)), ptr), naive_find(&[hit], h));
                                assert_eq!(ix(raw::nvol_memrchr_neon(hit, ptr, ptr.add(len)), ptr), naive_rfind(&[hit], h));
                                assert_eq!(ix(raw::nvol_memchr2_neon(n[1], hit, ptr, ptr.add(len)), ptr), naive_find(&n[1..], h));
                                assert_eq!(ix(raw::nvol_memrchr2_neon(n[1], hit, ptr, ptr.add(len)), ptr), naive_rfind(&n[1..], h));
                                assert_eq!(ix(raw::nvol_memchr3_neon(n[0], n[1], hit, ptr, ptr.add(len)), ptr), naive_find(&n, h));
                                assert_eq!(ix(raw::nvol_memrchr3_neon(n[0], n[1], hit, ptr, ptr.add(len)), ptr), naive_rfind(&n, h));
                                assert_eq!(raw::nvol_count_sad_neon(hit, ptr, ptr.add(len)), naive_count(hit, h));
                                assert_eq!(raw::nvol_count_parity_neon(hit, ptr, ptr.add(len)), naive_count(hit, h));
                                assert_eq!(ix(raw::nvol_first_non_ascii_neon(ptr, ptr.add(len)), ptr), naive_ascii(h));
                            }
                            #[cfg(target_arch = "x86_64")]
                            if len >= 16 {
                                assert_eq!(ix(raw::nvol_memchr_sse2(hit, ptr, ptr.add(len)), ptr), naive_find(&[hit], h));
                                assert_eq!(ix(raw::nvol_memrchr_sse2(hit, ptr, ptr.add(len)), ptr), naive_rfind(&[hit], h));
                                assert_eq!(ix(raw::nvol_memchr3_sse2(n[0], n[1], hit, ptr, ptr.add(len)), ptr), naive_find(&n, h));
                                assert_eq!(ix(raw::nvol_memrchr2_sse2(n[1], hit, ptr, ptr.add(len)), ptr), naive_rfind(&n[1..], h));
                                assert_eq!(raw::nvol_count_sad_sse2(hit, ptr, ptr.add(len)), naive_count(hit, h));
                                assert_eq!(raw::nvol_count_parity_sse2(hit, ptr, ptr.add(len)), naive_count(hit, h));
                                assert_eq!(ix(raw::nvol_first_non_ascii_sse2(ptr, ptr.add(len)), ptr), naive_ascii(h));
                            }
                            #[cfg(target_arch = "x86_64")]
                            if len >= 32 && avx2 {
                                assert_eq!(ix(raw::nvol_memchr_avx2(hit, ptr, ptr.add(len)), ptr), naive_find(&[hit], h));
                                assert_eq!(ix(raw::nvol_memrchr3_avx2(n[0], n[1], hit, ptr, ptr.add(len)), ptr), naive_rfind(&n, h));
                                assert_eq!(ix(raw::nvol_memchr2_avx2(n[1], hit, ptr, ptr.add(len)), ptr), naive_find(&n[1..], h));
                                assert_eq!(raw::nvol_count_sad_avx2(hit, ptr, ptr.add(len)), naive_count(hit, h));
                                assert_eq!(ix(raw::nvol_first_non_ascii_avx2(ptr, ptr.add(len)), ptr), naive_ascii(h));
                            }
                        }
                    }
                }
            }
        }
    }) }

    #[test]
    fn count_saturation_boundaries() { paths(|| {
        // every byte matches: stresses the u8 lane accumulators (63-iteration fold)
        for len in [0usize, 1, 127, 128, 129, 8063, 8064, 8065, 16128, 16129, 100_000, 1 << 20] {
            let h = vec![b'\n'; len];
            assert_eq!(nvol::count(b'\n', &h), len, "len={len}");
            assert_eq!(nvol::count_parity(b'\n', &h), len);
            #[cfg(target_arch = "x86_64")]
            if len >= 16 { unsafe { assert_eq!(raw::nvol_count_sad_sse2(b'\n', h.as_ptr(), h.as_ptr().add(len)), len); } }
            #[cfg(target_arch = "aarch64")]
            if len >= 16 { unsafe { assert_eq!(raw::nvol_count_sad_neon(b'\n', h.as_ptr(), h.as_ptr().add(len)), len); } }
        }
    }) }

    #[test]
    fn random_vs_memchr_crate() { paths(|| {
        let mut rng = Rng(42);
        for _ in 0..3000 {
            let len = rng.below(5000);
            let alpha: &[u8] = [&b"ab\n"[..], &b"abcdefgh"[..], &[0u8, 0xff][..]][rng.below(3)];
            let h: Vec<u8> = (0..len).map(|_| alpha[rng.below(alpha.len())]).collect();
            let (a, b, c) = (alpha[rng.below(alpha.len())], b'q', alpha[rng.below(alpha.len())]);
            assert_eq!(nvol::memchr(a, &h), memchr::memchr(a, &h));
            assert_eq!(nvol::memrchr(a, &h), memchr::memrchr(a, &h));
            assert_eq!(nvol::memchr2(a, b, &h), memchr::memchr2(a, b, &h));
            assert_eq!(nvol::memrchr3(a, b, c, &h), memchr::memrchr3(a, b, c, &h));
            assert_eq!(nvol::count(a, &h), memchr::memchr_iter(a, &h).count());
        }
    }) }

    #[test]
    fn iterators_vs_memchr_crate() { paths(|| {
        let mut rng = Rng(77);
        for _ in 0..2000 {
            let len = rng.below(3000);
            let h: Vec<u8> = (0..len).map(|_| b"ab\nc"[rng.below(4)]).collect();
            assert!(nvol::memchr_iter(b'\n', &h).eq(memchr::memchr_iter(b'\n', &h)));
            assert!(nvol::memrchr_iter(b'\n', &h).eq(memchr::memrchr_iter(b'\n', &h)));
            assert!(nvol::memchr2_iter(b'\n', b'c', &h).eq(memchr::memchr2_iter(b'\n', b'c', &h)));
            assert!(nvol::memchr3_iter(b'\n', b'c', b'b', &h).rev().eq(memchr::memchr3_iter(b'\n', b'c', b'b', &h).rev()));
            assert_eq!(nvol::memchr_iter(b'\n', &h).count(), memchr::memchr_iter(b'\n', &h).count());
            // interleaved front/back
            let (mut a, mut b) = (nvol::memchr_iter(b'\n', &h), memchr::memchr_iter(b'\n', &h));
            for i in 0.. { let (x, y) = if i % 3 == 0 { (a.next_back(), b.next_back()) } else { (a.next(), b.next()) }; assert_eq!(x, y); if x.is_none() { break; } }
            // count after partial consumption
            let mut it = nvol::memchr_iter(b'\n', &h); it.next();
            let mut it2 = memchr::memchr_iter(b'\n', &h); it2.next();
            assert_eq!(it.count(), it2.count());
        }
    }) }

    #[test]
    fn memmem_vs_memchr_crate() { paths(|| {
        let mut rng = Rng(4242);
        let alphas: [&[u8]; 4] = [b"ab", b"abc", b"a", b"the quick brown fox"];
        for _ in 0..40000 {
            let alpha = alphas[rng.below(alphas.len())];
            let hl = [0usize, 1, 5, 15, 16, 17, 31, 33, 48, 64, 100, 200, 400, 3000][rng.below(14)];
            let h: Vec<u8> = (0..hl).map(|_| alpha[rng.below(alpha.len())]).collect();
            let nl = [0usize, 1, 2, 3, 4, 7, 8, 16, 31, 32, 33, 40, 64, 80][rng.below(14)];
            let n: Vec<u8> = match rng.below(3) {
                0 if hl >= nl => { let o = rng.below(hl - nl + 1); h[o..o + nl].to_vec() }
                1 => { let u: Vec<u8> = (0..1 + rng.below(3)).map(|_| alpha[rng.below(alpha.len())]).collect(); u.iter().cycle().take(nl).copied().collect() }
                _ => (0..nl).map(|_| alpha[rng.below(alpha.len())]).collect(),
            };
            let f = nvol::memmem::Finder::new(&n);
            assert_eq!(f.find(&h), memchr::memmem::find(&h, &n), "hay={:?} needle={:?}", std::str::from_utf8(&h), std::str::from_utf8(&n));
            let a: Vec<usize> = f.find_iter(&h).collect();
            let b: Vec<usize> = memchr::memmem::find_iter(&h, &n).collect();
            assert_eq!(a, b);
        }
    }) }

    #[test]
    fn teddy_vs_aho_corasick() { paths(|| {
        use aho_corasick::packed::{Config, MatchKind};
        let mut rng = Rng(9001);
        let alphas: [&[u8]; 4] = [b"ab", b"abcd", b"the quick brown fox", b"aA01"];
        let mut built = 0;
        for _ in 0..20000 {
            let alpha = alphas[rng.below(alphas.len())];
            let npat = [1usize, 2, 3, 5, 8, 9, 16, 17, 32, 33, 40, 64, 65][rng.below(13)];
            let (lo, hi) = [(1usize, 1usize), (1, 3), (2, 2), (2, 5), (3, 3), (3, 8), (4, 4), (4, 9)][rng.below(8)];
            let hl = [0usize, 5, 16, 17, 18, 19, 31, 32, 33, 34, 35, 48, 64, 100, 300, 2000][rng.below(16)];
            let h: Vec<u8> = (0..hl).map(|_| alpha[rng.below(alpha.len())]).collect();
            let pats: Vec<Vec<u8>> = (0..npat).map(|_| {
                let ln = lo + rng.below(hi - lo + 1);
                if hl >= ln && rng.below(3) == 0 { let o = rng.below(hl - ln + 1); h[o..o + ln].to_vec() }
                else { (0..ln).map(|_| alpha[rng.below(alpha.len())]).collect() }
            }).collect();
            let theirs = Config::new().match_kind(MatchKind::LeftmostFirst).builder().extend(&pats).build();
            let ours = nvol::packed::Searcher::new(&pats);
            assert_eq!(ours.is_some(), theirs.is_some() && teddy_cpu(), "buildable npat={npat} lens={lo}..{hi}");
            let (Some(a), Some(b)) = (ours, theirs) else { continue };
            built += 1;
            let start = if rng.below(4) == 0 { rng.below(hl + 1) } else { 0 };
            let end = if rng.below(4) == 0 { start + rng.below(hl - start + 1) } else { hl };
            let x = a.find_in(&h, start..end).map(|m| (m.pattern, m.start, m.end));
            let y = b.find_in(&h, aho_corasick::Span { start, end }).map(|m| (m.pattern().as_usize(), m.start(), m.end()));
            assert_eq!(x, y, "npat={npat} hay={:?} span={start}..{end}", String::from_utf8_lossy(&h));
            let xs: Vec<_> = a.find_iter(&h).map(|m| (m.pattern, m.start, m.end)).collect();
            let ys: Vec<_> = b.find_iter(&h).map(|m| (m.pattern().as_usize(), m.start(), m.end())).collect();
            assert_eq!(xs, ys);
        }
        assert!(built > 10000 || !teddy_cpu(), "only {built} searchers built");
    }) }

    /// Byte-set search (one set, and a pair of sets at two offsets) against a
    /// naive scan: random sets with high bytes and duplicates, every length up
    /// to 200 at several alignments. Runs natively and under QEMU (NEON).
    #[test]
    fn byteset_vs_naive() { paths(|| {
        let mut rng = Rng(0x5DEECE66D);
        let pool = [0x00u8, 0x0A, 0x41, 0x5A, 0x61, 0x7A, 0x7F, 0x80, 0x8F, 0x9A, 0xC3, 0xF0, 0xFF];
        let mut checked = 0usize;
        for round in 0..3000usize {
            let set = |rng: &mut Rng| -> Vec<u8> {
                if rng.below(5) == 0 {
                    // range set: [0, t] plus 0..4 bytes above it (4: too many, nibble lookup)
                    let t = [1usize, 5, 8, 31, 31, 64, 200, 255][rng.below(8)];
                    let mut v: Vec<u8> = (0..=t as u8).collect();
                    for _ in 0..rng.below(5) { if t < 255 { v.push((t + 1 + rng.below(255 - t)) as u8); } }
                    return v;
                }
                if rng.below(5) == 0 {
                    // 7-16 distinct bytes without 0: the pcmpistri member list (SSE4.2 entry)
                    let mut v: Vec<u8> = Vec::new();
                    let n = 7 + rng.below(10);
                    while v.len() < n { let b = 1 + rng.below(255) as u8; if !v.contains(&b) { v.push(b); } }
                    return v;
                }
                if rng.below(4) == 0 {
                    // unique-nibble set: at most one member per low nibble
                    let mut los: Vec<u8> = (0..16).collect();
                    for i in (1..16).rev() { let j = rng.below(i + 1); los.swap(i, j); }
                    let n = [1usize, 2, 4, 7, 16][rng.below(5)];
                    return los[..n].iter().map(|&lo| ((rng.below(16) as u8) << 4) | lo).collect();
                }
                let k = [1usize, 2, 3, 4, 5, 8, 16, 20][rng.below(8)];
                (0..k).map(|_| if rng.below(3) == 0 { rng.below(256) as u8 } else { pool[rng.below(pool.len())] }).collect()
            };
            let (s1, s2) = (set(&mut rng), set(&mut rng));
            let (i1, i2) = ([0usize, 1, 2, 5, 17, 33][rng.below(6)], [0usize, 1, 3, 7, 31, 40][rng.below(6)]);
            let len = rng.below(201);
            let off = rng.below(64);
            let filler: Vec<u8> = (0..=255u8).filter(|b| !s1.contains(b) && !s2.contains(b)).collect();
            let mut buf = vec![0u8; off + len + 64];
            for b in buf.iter_mut() { *b = if filler.is_empty() { b'x' } else { filler[rng.below(filler.len())] }; }
            for _ in 0..(round % 4) {
                if len > 0 { let at = off + rng.below(len); buf[at] = if rng.below(2) == 0 { s1[rng.below(s1.len())] } else { s2[rng.below(s2.len())] }; }
            }
            let hay = &buf[off..off + len];
            let w1 = hay.iter().position(|b| s1.contains(b));
            let w2 = (0..len.saturating_sub(i1.max(i2))).find(|&p| s1.contains(&hay[p + i1]) && s2.contains(&hay[p + i2]));
            // negated search over a haystack made mostly of members of set 1
            let mut nbuf: Vec<u8> = (0..off + len + 64).map(|_| s1[rng.below(s1.len())]).collect();
            for _ in 0..(round % 3) { if len > 0 { let at = off + rng.below(len); nbuf[at] = rng.below(256) as u8; } }
            let nhay = &nbuf[off..off + len];
            let wn = nhay.iter().position(|b| !s1.contains(b));
            let (mut cls, mut pst) = ([0u8; raw::NVOL_BYTESET_CLASS_BYTES], [0u8; raw::NVOL_BYTESET_PAIR_BYTES]);
            let (g1, g2, gn) = unsafe {
                raw::nvol_byteset_init(s1.as_ptr(), s1.len(), cls.as_mut_ptr());
                raw::nvol_byteset_pair_init(s1.as_ptr(), s1.len(), s2.as_ptr(), s2.len(), i1, i2, pst.as_mut_ptr());
                let (a, e) = (hay.as_ptr(), hay.as_ptr().add(len));
                let (na, ne) = (nhay.as_ptr(), nhay.as_ptr().add(len));
                (raw::nvol_find_byteset_raw(cls.as_ptr(), a, e), raw::nvol_find_byteset_pair_raw(pst.as_ptr(), a, e),
                 raw::nvol_find_not_byteset_raw(cls.as_ptr(), na, ne))
            };
            let ix = |p: *const u8| if p.is_null() { None } else { Some(p as usize - hay.as_ptr() as usize) };
            let nx = |p: *const u8| if p.is_null() { None } else { Some(p as usize - nhay.as_ptr() as usize) };
            assert_eq!((ix(g1), ix(g2), nx(gn)), (w1, w2, wn), "s1={s1:?} s2={s2:?} i=({i1},{i2}) len={len} off={off}");
            // pair_mask (ugrep's entry point): the first chunk with candidates, its lowest
            // candidate the pair answer (audit A24)
            let mut out = [0u64; 2];
            let mb = unsafe {
                raw::nvol_find_byteset_pair_mask_raw(pst.as_ptr(), hay.as_ptr(), hay.as_ptr().add(len),
                                                     out.as_mut_ptr() as *mut u8)
            };
            match w2 {
                None => assert!(mb.is_null(), "pair_mask found one: s1={s1:?} s2={s2:?} len={len}"),
                Some(w) => {
                    let bit = out[0].trailing_zeros() as usize;
                    let low = if cfg!(target_arch = "aarch64") { bit / 4 } else { bit };
                    assert!(!mb.is_null() && out[0] != 0, "pair_mask none: s1={s1:?} s2={s2:?} len={len}");
                    assert_eq!(ix(mb).unwrap() + low, w, "pair_mask s1={s1:?} s2={s2:?} len={len} off={off}");
                }
            }
            // every x86 entry this CPU can run, called directly (also the ones no hook value selects)
            #[cfg(target_arch = "x86_64")]
            unsafe {
                let (a, e) = (hay.as_ptr(), hay.as_ptr().add(len));
                let (na, ne) = (nhay.as_ptr(), nhay.as_ptr().add(len));
                let c = cls.as_ptr();
                let ctx = format!("s1={s1:?} len={len} off={off}");
                assert_eq!(ix(raw::nvol_find_byteset_entry_base(c, a, e)), w1, "find base {ctx}");
                assert_eq!(nx(raw::nvol_find_not_byteset_entry_base(c, na, ne)), wn, "not base {ctx}");
                if std::is_x86_feature_detected!("sse4.2") {
                    assert_eq!(nx(raw::nvol_find_not_byteset_entry_sse42(c, na, ne)), wn, "not sse4.2 {ctx}");
                }
                if std::is_x86_feature_detected!("avx2") {
                    assert_eq!(ix(raw::nvol_find_byteset_entry_avx2(c, a, e)), w1, "find avx2 {ctx}");
                    assert_eq!(nx(raw::nvol_find_not_byteset_entry_avx2(c, na, ne)), wn, "not avx2 {ctx}");
                }
            }
            // visitor: every chunk with candidates, in order, on the haystack and on a dense one
            // (bytes of both sets); once to the end, once stopping at a chunk
            let dlen = [40usize, 300, 1100, 5000][rng.below(4)];
            let both: Vec<u8> = s1.iter().chain(s2.iter()).copied().collect();
            let dense: Vec<u8> = (0..dlen).map(|_| if rng.below(5) == 0 { rng.below(256) as u8 } else { both[rng.below(both.len())] }).collect();
            let step = if cfg!(target_arch = "aarch64") { 4 } else { 1 };
            for h in [hay, &dense[..]] {
                let want: Vec<usize> = (0..h.len().saturating_sub(i1.max(i2)))
                    .filter(|&p| s1.contains(&h[p + i1]) && s2.contains(&h[p + i2])).collect();
                let (base, end) = (h.as_ptr(), unsafe { h.as_ptr().add(h.len()) });
                let mut chunks: Vec<(usize, u64)> = Vec::new();
                let r = unsafe {
                    raw::nvol_find_byteset_pair_visit_raw(pst.as_ptr(), base, end, &mut |at: *const u8, m: u64| {
                        chunks.push((at as usize - base as usize, m));
                        false
                    })
                };
                assert!(r.is_null() && chunks.iter().all(|c| c.1 != 0));
                let got: Vec<usize> = chunks.iter()
                    .flat_map(|&(o, m)| (0..64).filter(move |b| m >> b & 1 == 1).map(move |b| o + b / step)).collect();
                assert_eq!(got, want, "visit s1={s1:?} s2={s2:?} i=({i1},{i2}) len={}", h.len());
                if !chunks.is_empty() {
                    let stop = rng.below(chunks.len());
                    let mut seen = Vec::new();
                    let r = unsafe {
                        raw::nvol_find_byteset_pair_visit_raw(pst.as_ptr(), base, end, &mut |at: *const u8, m: u64| {
                            seen.push((at as usize - base as usize, m));
                            seen.len() == stop + 1
                        })
                    };
                    assert_eq!(seen[..], chunks[..stop + 1]);
                    assert_eq!(r as usize - base as usize, chunks[stop].0);
                }
            }
            // copy-until over the haystack: exact prefix, return at the first member (or end),
            // nothing written outside dst[0, len) (guard bytes on both sides)
            {
                let doff = rng.below(32);
                let mut dst = vec![0xABu8; doff + len + 64];
                let stop = hay.iter().position(|b| s1.contains(b)).unwrap_or(len);
                let r = unsafe {
                    raw::nvol_copy_until_byteset_raw(cls.as_ptr(), hay.as_ptr(), hay.as_ptr().add(len), dst.as_mut_ptr().add(doff))
                };
                assert_eq!(r as usize - hay.as_ptr() as usize, stop, "copy s1={s1:?} len={len}");
                assert_eq!(&dst[doff..doff + stop], &hay[..stop]);
                assert!(dst[..doff].iter().all(|&b| b == 0xAB) && dst[doff + len..].iter().all(|&b| b == 0xAB));
            }
            checked += 1;
        }
        assert_eq!(checked, 3000);
    }) }

    // ---- ChaCha: a plain reference from RFC 8439 (2.1-2.4) and the original layout
    const SIGMA: [u32; 4] = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574];
    fn word(b: &[u8], i: usize) -> u32 { u32::from_le_bytes(b[4 * i..4 * i + 4].try_into().unwrap()) }
    fn ref_rounds(s: &[u32; 16], rounds: usize) -> [u32; 16] {
        let mut x = *s;
        let qr = |x: &mut [u32; 16], a: usize, b: usize, c: usize, d: usize| {
            x[a] = x[a].wrapping_add(x[b]); x[d] = (x[d] ^ x[a]).rotate_left(16);
            x[c] = x[c].wrapping_add(x[d]); x[b] = (x[b] ^ x[c]).rotate_left(12);
            x[a] = x[a].wrapping_add(x[b]); x[d] = (x[d] ^ x[a]).rotate_left(8);
            x[c] = x[c].wrapping_add(x[d]); x[b] = (x[b] ^ x[c]).rotate_left(7);
        };
        for _ in 0..rounds / 2 {
            qr(&mut x, 0, 4, 8, 12); qr(&mut x, 1, 5, 9, 13); qr(&mut x, 2, 6, 10, 14); qr(&mut x, 3, 7, 11, 15);
            qr(&mut x, 0, 5, 10, 15); qr(&mut x, 1, 6, 11, 12); qr(&mut x, 2, 7, 8, 13); qr(&mut x, 3, 4, 9, 14);
        }
        x
    }
    /// msg XOR the stream of key words k and words 12-15 (w12 the counter, carried into w13 if `carry`)
    fn ref_xor(msg: &[u8], k: &[u32; 8], w: [u32; 4], carry: bool, rounds: usize) -> Vec<u8> {
        let (mut c12, mut c13) = (w[0], w[1]);
        let mut out = vec![0u8; msg.len()];
        for (blk, chunk) in msg.chunks(64).enumerate() {
            let mut s = [0u32; 16];
            s[..4].copy_from_slice(&SIGMA);
            s[4..12].copy_from_slice(k);
            s[12..].copy_from_slice(&[c12, c13, w[2], w[3]]);
            let x = ref_rounds(&s, rounds);
            for (j, &m) in chunk.iter().enumerate() {
                out[64 * blk + j] = m ^ (x[j / 4].wrapping_add(s[j / 4]) >> (8 * (j % 4))) as u8;
            }
            c12 = c12.wrapping_add(1);
            if c12 == 0 && carry { c13 = c13.wrapping_add(1); }
        }
        out
    }
    fn ref_hchacha(k: &[u32; 8], n: &[u8]) -> [u32; 8] {
        let mut s = [0u32; 16];
        s[..4].copy_from_slice(&SIGMA);
        s[4..12].copy_from_slice(k);
        for i in 0..4 { s[12 + i] = word(n, i); }
        let x = ref_rounds(&s, 20);
        [x[0], x[1], x[2], x[3], x[12], x[13], x[14], x[15]]
    }

    /// ChaCha20/12/8 in both layouts, XChaCha20, HChaCha20 and the deterministic stream against
    /// the reference above (on every x86 path, through paths()), and RFC 8439 A.1 #1.
    #[test]
    fn chacha() { paths(|| {
        let mut rng = Rng(0x2545F4914F6CDD1D);
        for n in [0usize, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031, 2049] {
            for r in [8u32, 12, 20] {
                let key: Vec<u8> = (0..32).map(|_| rng.next() as u8).collect();
                let nonce: Vec<u8> = (0..32).map(|_| rng.next() as u8).collect();
                let msg: Vec<u8> = (0..n).map(|_| rng.next() as u8).collect();
                let k: [u32; 8] = core::array::from_fn(|i| word(&key, i));
                let c32 = (rng.next() % 1000) as u32;
                let c64 = (1u64 << 32) - 1 - rng.next() % 9;          // crosses 2^32: the carry
                let mut got = vec![0u8; n + 1];
                unsafe { raw::nvol_chacha_ietf_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c32, r) };
                let w = [c32, word(&nonce, 0), word(&nonce, 1), word(&nonce, 2)];
                assert_eq!(got[..n], ref_xor(&msg, &k, w, false, r as usize)[..], "chacha_ietf_xor n={n} r={r}");
                unsafe { raw::nvol_chacha_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64, r) };
                let w = [c64 as u32, (c64 >> 32) as u32, word(&nonce, 0), word(&nonce, 1)];
                assert_eq!(got[..n], ref_xor(&msg, &k, w, true, r as usize)[..], "chacha_xor n={n} r={r}");
                // every x86 core the CPU runs, not only the one the dispatch picks
                #[cfg(target_arch = "x86_64")]
                {
                    type Core = unsafe fn(*mut u8, *const u8, usize, *const u8, *const u8, u64, u32) -> usize;
                    let cores: [(&str, Core, bool); 3] = [
                        ("sse2", raw::nvol_chacha_core_sse2, true),
                        ("ssse3", raw::nvol_chacha_core_ssse3, std::is_x86_feature_detected!("ssse3")),
                        ("avx2", raw::nvol_chacha_core_avx2, std::is_x86_feature_detected!("avx2"))];
                    for (name, core, ok) in cores {
                        if !ok { continue; }
                        unsafe { core(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64, r | 0x200) };
                        let w = [c64 as u32, (c64 >> 32) as u32, word(&nonce, 0), word(&nonce, 1)];
                        assert_eq!(got[..n], ref_xor(&msg, &k, w, true, r as usize)[..], "core_{name} n={n} r={r}");
                    }
                }
                if r != 20 { continue; }
                unsafe { raw::nvol_chacha20_ietf_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), 7) };
                let w = [7, word(&nonce, 0), word(&nonce, 1), word(&nonce, 2)];
                assert_eq!(got[..n], ref_xor(&msg, &k, w, false, 20)[..], "chacha20_ietf_xor n={n}");
                let sub = ref_hchacha(&k, &nonce[..16]);
                unsafe { raw::nvol_xchacha20_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64) };
                let w = [c64 as u32, (c64 >> 32) as u32, word(&nonce, 4), word(&nonce, 5)];
                assert_eq!(got[..n], ref_xor(&msg, &sub, w, true, 20)[..], "xchacha20_xor n={n}");
                let mut hs = [0u8; 32];
                unsafe { raw::nvol_hchacha20(hs.as_mut_ptr(), key.as_ptr(), nonce.as_ptr()) };
                assert_eq!(core::array::from_fn::<u32, 8, _>(|i| word(&hs, i)), sub, "hchacha20");
                let drg = b"LibsodiumDRG";
                unsafe { raw::nvol_random_deterministic(got.as_mut_ptr(), n, key.as_ptr()) };
                let w = [0, word(drg, 0), word(drg, 1), word(drg, 2)];
                assert_eq!(got[..n], ref_xor(&vec![0u8; n], &k, w, false, 20)[..], "random_deterministic n={n}");
            }
        }
        let (zk, zn, z) = ([0u8; 32], [0u8; 12], [0u8; 64]);
        let mut ks = [0u8; 64];
        unsafe { raw::nvol_chacha20_ietf_xor(ks.as_mut_ptr(), z.as_ptr(), 64, zk.as_ptr(), zn.as_ptr(), 0) };
        assert_eq!(ks[..8], [0x76, 0xb8, 0xe0, 0xad, 0xa0, 0xf1, 0x3d, 0x90], "RFC 8439 A.1 #1");
    }) }

    // ---- Salsa20: a plain reference from the Salsa20 specification (sections 3-10) and NaCl's
    // HSalsa20
    fn ref_salsa_rounds(s: &[u32; 16], rounds: usize) -> [u32; 16] {
        let mut x = *s;
        let qr = |x: &mut [u32; 16], a: usize, b: usize, c: usize, d: usize| {
            x[b] ^= x[a].wrapping_add(x[d]).rotate_left(7);
            x[c] ^= x[b].wrapping_add(x[a]).rotate_left(9);
            x[d] ^= x[c].wrapping_add(x[b]).rotate_left(13);
            x[a] ^= x[d].wrapping_add(x[c]).rotate_left(18);
        };
        for _ in 0..rounds / 2 {
            qr(&mut x, 0, 4, 8, 12); qr(&mut x, 5, 9, 13, 1); qr(&mut x, 10, 14, 2, 6); qr(&mut x, 15, 3, 7, 11);
            qr(&mut x, 0, 1, 2, 3); qr(&mut x, 5, 6, 7, 4); qr(&mut x, 10, 11, 8, 9); qr(&mut x, 15, 12, 13, 14);
        }
        x
    }
    fn ref_salsa_state(k: &[u32; 8], n: [u32; 4]) -> [u32; 16] {
        [SIGMA[0], k[0], k[1], k[2], k[3], SIGMA[1], n[0], n[1], n[2], n[3], SIGMA[2], k[4], k[5], k[6], k[7], SIGMA[3]]
    }
    /// msg XOR the Salsa20 stream of key k, nonce words (n0, n1) and the 64-bit counter c
    fn ref_salsa_xor(msg: &[u8], k: &[u32; 8], n0: u32, n1: u32, mut c: u64, rounds: usize) -> Vec<u8> {
        let mut out = vec![0u8; msg.len()];
        for (blk, chunk) in msg.chunks(64).enumerate() {
            let s = ref_salsa_state(k, [n0, n1, c as u32, (c >> 32) as u32]);
            let x = ref_salsa_rounds(&s, rounds);
            for (j, &m) in chunk.iter().enumerate() {
                out[64 * blk + j] = m ^ (x[j / 4].wrapping_add(s[j / 4]) >> (8 * (j % 4))) as u8;
            }
            c = c.wrapping_add(1);
        }
        out
    }
    fn ref_hsalsa(k: &[u32; 8], n: &[u8]) -> [u32; 8] {
        let x = ref_salsa_rounds(&ref_salsa_state(k, core::array::from_fn(|i| word(n, i))), 20);
        [x[0], x[5], x[10], x[15], x[6], x[7], x[8], x[9]]
    }

    /// Salsa20/20/12/8, XSalsa20 and HSalsa20 against the reference above (on every x86 path,
    /// through paths(), and each core directly).
    #[test]
    fn salsa() { paths(|| {
        let mut rng = Rng(0x9E3779B97F4A7C15);
        for n in [0usize, 1, 63, 64, 65, 255, 256, 257, 511, 512, 513, 1031, 2049] {
            for r in [8u32, 12, 20] {
                let key: Vec<u8> = (0..32).map(|_| rng.next() as u8).collect();
                let nonce: Vec<u8> = (0..24).map(|_| rng.next() as u8).collect();
                let msg: Vec<u8> = (0..n).map(|_| rng.next() as u8).collect();
                let k: [u32; 8] = core::array::from_fn(|i| word(&key, i));
                let c64 = (1u64 << 32) - 1 - rng.next() % 9;          // crosses 2^32: the carry
                let mut got = vec![0u8; n + 1];
                unsafe { raw::nvol_salsa_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64, r) };
                let want = ref_salsa_xor(&msg, &k, word(&nonce, 0), word(&nonce, 1), c64, r as usize);
                assert_eq!(got[..n], want[..], "salsa_xor n={n} r={r}");
                #[cfg(target_arch = "x86_64")]
                {
                    type Core = unsafe fn(*mut u8, *const u8, usize, *const u8, *const u8, u64, u32) -> usize;
                    let cores: [(&str, Core, bool); 2] = [
                        ("sse2", raw::nvol_salsa_core_sse2, true),
                        ("avx2", raw::nvol_salsa_core_avx2, std::is_x86_feature_detected!("avx2"))];
                    for (name, core, ok) in cores {
                        if !ok { continue; }
                        unsafe { core(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64, r | 0x200) };
                        assert_eq!(got[..n], want[..], "salsa core_{name} n={n} r={r}");
                    }
                }
                if r != 20 { continue; }
                unsafe { raw::nvol_salsa20_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64) };
                assert_eq!(got[..n], want[..], "salsa20_xor n={n}");
                let sub = ref_hsalsa(&k, &nonce[..16]);
                unsafe { raw::nvol_xsalsa20_xor(got.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr(), nonce.as_ptr(), c64) };
                assert_eq!(got[..n], ref_salsa_xor(&msg, &sub, word(&nonce, 4), word(&nonce, 5), c64, 20)[..], "xsalsa20_xor n={n}");
                let mut hs = [0u8; 32];
                unsafe { raw::nvol_hsalsa20(hs.as_mut_ptr(), key.as_ptr(), nonce.as_ptr()) };
                assert_eq!(core::array::from_fn::<u32, 8, _>(|i| word(&hs, i)), sub, "hsalsa20");
            }
        }
    }) }

    // ---- Poly1305: a plain reference in radix 2^26 (poly1305-donna-32's arithmetic) ----
    fn ref_poly1305(key: &[u8], msg: &[u8]) -> [u8; 16] {
        let m26 = 0x3ff_ffffu32;
        let r = [word(key, 0) & m26, (u32::from_le_bytes(key[3..7].try_into().unwrap()) >> 2) & 0x3ffff03,
                 (u32::from_le_bytes(key[6..10].try_into().unwrap()) >> 4) & 0x3ffc0ff,
                 (u32::from_le_bytes(key[9..13].try_into().unwrap()) >> 6) & 0x3f03fff,
                 (u32::from_le_bytes(key[12..16].try_into().unwrap()) >> 8) & 0x00fffff];
        let s: [u64; 5] = core::array::from_fn(|i| r[i] as u64 * 5);
        let r: [u64; 5] = core::array::from_fn(|i| r[i] as u64);
        let mut h = [0u64; 5];
        for chunk in msg.chunks(16) {
            let mut b = [0u8; 17];
            b[..chunk.len()].copy_from_slice(chunk);
            b[chunk.len()] = 1;
            let at = |i: usize| u32::from_le_bytes(b[i..i + 4].try_into().unwrap()) as u64;
            h[0] += at(0) & m26 as u64;
            h[1] += (at(3) >> 2) & m26 as u64;
            h[2] += (at(6) >> 4) & m26 as u64;
            h[3] += (at(9) >> 6) & m26 as u64;
            h[4] += (at(12) >> 8) | ((b[16] as u64) << 24);
            let d = [h[0] * r[0] + h[1] * s[4] + h[2] * s[3] + h[3] * s[2] + h[4] * s[1],
                     h[0] * r[1] + h[1] * r[0] + h[2] * s[4] + h[3] * s[3] + h[4] * s[2],
                     h[0] * r[2] + h[1] * r[1] + h[2] * r[0] + h[3] * s[4] + h[4] * s[3],
                     h[0] * r[3] + h[1] * r[2] + h[2] * r[1] + h[3] * r[0] + h[4] * s[4],
                     h[0] * r[4] + h[1] * r[3] + h[2] * r[2] + h[3] * r[1] + h[4] * r[0]];
            let mut c = 0u64;
            for i in 0..5 {
                let t = d[i] + c;
                h[i] = t & m26 as u64;
                c = t >> 26;
            }
            h[0] += c * 5;
            h[1] += h[0] >> 26;
            h[0] &= m26 as u64;
        }
        let mut c = 0u64;
        for _ in 0..2 {
            for i in 0..5 {
                h[i] += c;
                c = h[i] >> 26;
                h[i] &= m26 as u64;
            }
            h[0] += c * 5;
            c = 0;
        }
        // h mod p: h + 5 - 2^130 when that is not negative
        let mut g = [0u64; 5];
        let mut c = 5u64;
        for i in 0..5 {
            g[i] = h[i] + c;
            c = g[i] >> 26;
            g[i] &= m26 as u64;
        }
        if c != 0 { h = g; }
        let lo = (h[0] as u128) | (h[1] as u128) << 26 | (h[2] as u128) << 52 | (h[3] as u128) << 78 | (h[4] as u128) << 104;
        let sk = u128::from_le_bytes(key[16..32].try_into().unwrap());
        lo.wrapping_add(sk).to_le_bytes()
    }

    /// nvol_poly1305 and the incremental form (init, blocks in uneven pieces, finish) against the
    /// reference, with random and all-ones keys and messages, and RFC 8439 2.5.2.
    #[test]
    fn poly1305() { paths(|| {
        let mut rng = Rng(0x9E3779B97F4A7C15);
        for n in [0usize, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 256, 257, 1023, 1031] {
            for edge in [false, true] {
                let key: Vec<u8> = (0..32).map(|_| if edge { 0xff } else { rng.next() as u8 }).collect();
                let msg: Vec<u8> = (0..n).map(|_| if edge { 0xff } else { rng.next() as u8 }).collect();
                let want = ref_poly1305(&key, &msg);
                let mut tag = [0u8; 16];
                unsafe { raw::nvol_poly1305(tag.as_mut_ptr(), msg.as_ptr(), n, key.as_ptr()) };
                assert_eq!(tag, want, "poly1305 n={n} edge={edge}");
                let mut st = [0u8; 64];
                let whole = n - n % 16;
                let cut = (whole / 32) * 16;            // two pieces, the first a multiple of 16
                unsafe {
                    raw::nvol_poly1305_init(st.as_mut_ptr(), key.as_ptr());
                    raw::nvol_poly1305_blocks(st.as_mut_ptr(), msg.as_ptr(), cut, 1);
                    raw::nvol_poly1305_blocks(st.as_mut_ptr(), msg.as_ptr().add(cut), whole - cut, 1);
                    raw::nvol_poly1305_finish(tag.as_mut_ptr(), st.as_mut_ptr(), msg.as_ptr().add(whole), n % 16);
                }
                assert_eq!(tag, want, "poly1305 incremental n={n} edge={edge}");
            }
        }
        let key: Vec<u8> = (0..32).map(|i| [0x85, 0xd6, 0xbe, 0x78, 0x57, 0x55, 0x6d, 0x33, 0x7f, 0x44, 0x52, 0xfe,
            0x42, 0xd5, 0x06, 0xa8, 0x01, 0x03, 0x80, 0x8a, 0xfb, 0x0d, 0xb2, 0xfd, 0x4a, 0xbf, 0xf6, 0xaf, 0x41,
            0x49, 0xf5, 0x1b][i]).collect();
        let msg = b"Cryptographic Forum Research Group";
        let mut tag = [0u8; 16];
        unsafe { raw::nvol_poly1305(tag.as_mut_ptr(), msg.as_ptr(), msg.len(), key.as_ptr()) };
        assert_eq!(tag, [0xa8, 0x06, 0x1d, 0xc1, 0x30, 0x51, 0x36, 0xc6, 0xc2, 0x2b, 0x8b, 0xaf, 0x0c, 0x01, 0x27, 0xa9],
                   "RFC 8439 2.5.2");
    }) }

    // ---- XSalsa20-Poly1305 (NaCl's secretbox) from the Salsa20 and Poly1305 references above
    /// c = m XOR XSalsa20 from byte 32; tag = Poly1305 of c under the stream's first 32 bytes
    fn ref_secretbox(key: &[u8], nonce: &[u8], m: &[u8]) -> (Vec<u8>, [u8; 16]) {
        let k: [u32; 8] = core::array::from_fn(|i| word(key, i));
        let sub = ref_hsalsa(&k, &nonce[..16]);
        let mut pad = vec![0u8; 32];
        pad.extend_from_slice(m);
        // the stream of 32 zero bytes then m: its first 32 bytes are the Poly1305 key
        let s = ref_salsa_xor(&pad, &sub, word(nonce, 4), word(nonce, 5), 0, 20);
        (s[32..].to_vec(), ref_poly1305(&s[..32], &s[32..]))
    }

    /// seal, verify and open against the reference (on every x86 path, through paths()); a
    /// changed tag is refused with zeros.
    #[test]
    fn secretbox() { paths(|| {
        let mut rng = Rng(0x0123456789ABCDEF);
        for n in [0usize, 1, 31, 32, 33, 63, 64, 255, 256, 257, 300, 511, 1031, 2049] {
            let key: Vec<u8> = (0..32).map(|_| rng.next() as u8).collect();
            let nonce: Vec<u8> = (0..24).map(|_| rng.next() as u8).collect();
            let m: Vec<u8> = (0..n).map(|_| rng.next() as u8).collect();
            let (want, wtag) = ref_secretbox(&key, &nonce, &m);
            let (mut c, mut d, mut tag) = (vec![0u8; n + 1], vec![0xAAu8; n + 1], [0u8; 16]);
            unsafe { raw::nvol_secretbox_detached(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, nonce.as_ptr(), key.as_ptr()) };
            assert_eq!((&c[..n], tag), (&want[..], wtag), "secretbox_detached n={n}");
            assert_eq!(unsafe { raw::nvol_secretbox_verify(tag.as_ptr(), c.as_ptr(), n, nonce.as_ptr(), key.as_ptr()) }, 1);
            assert_eq!(unsafe { raw::nvol_secretbox_open_detached(d.as_mut_ptr(), c.as_ptr(), tag.as_ptr(), n, nonce.as_ptr(), key.as_ptr()) }, 0);
            assert_eq!(d[..n], m[..], "secretbox_open_detached n={n}");
            tag[3] ^= 0x10;
            assert_eq!(unsafe { raw::nvol_secretbox_verify(tag.as_ptr(), c.as_ptr(), n, nonce.as_ptr(), key.as_ptr()) }, 0);
            assert_eq!(unsafe { raw::nvol_secretbox_open_detached(d.as_mut_ptr(), c.as_ptr(), tag.as_ptr(), n, nonce.as_ptr(), key.as_ptr()) }, 1);
            assert!(d[..n].iter().all(|&b| b == 0), "secretbox open of a bad tag left plaintext n={n}");
        }
    }) }

    // ---- AES (FIPS 197, SP 800-38A): the known answers, and the 8-block step against single
    // blocks; without AES-NI (the hook's 3) through the constant-time fallback
    fn hx(s: &str) -> Vec<u8> { (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect() }

    #[test]
    fn aes() { paths(|| {
        for (key, want) in [("2b7e151628aed2a6abf7158809cf4f3c", "874d6191b620e3261bef6864990db6ce9806f66b7970fdff8617187bb9fffdff5ae4df3edbd5d35e5b4f09020db03eab1e031dda2fbe03d1792170a0f3009cee"), ("603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4", "601ec313775789a5b7a7f504bbf3d228f443e3ca4d62b59aca84e990cacaf5c52b0930daa23de94ce87017ba2d84988ddfc9c58db67aada613c2dd08457941a6")] {
            let (key, pt, want) = (hx(key), hx("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e5130c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710"), hx(want));
            let rounds = 6 + key.len() as u32 / 4;
            let mut rk = [0u8; 240];
            let e = unsafe { if key.len() == 16 { raw::nvol_aes128_expand(rk.as_mut_ptr(), key.as_ptr()) }
                             else { raw::nvol_aes256_expand(rk.as_mut_ptr(), key.as_ptr()) } };
            // SP 800-38A F.5.1 / F.5.5, then counters that cross 2^64 and wrap at 2^128
            for ctr in [hx("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff"), hx("fffffffffffffffffffffffffffffff5")] {
                let mut out = vec![0u8; 300];
                let r = unsafe { raw::nvol_aes_ctr_xor(out.as_mut_ptr(), pt.as_ptr(), 64, rk.as_ptr(), rounds, ctr.as_ptr()) };
                assert_eq!((e, r), (0, 0));
                if ctr[0] == 0xf0 { assert_eq!(&out[..64], &want[..], "aes-{} ctr", 32 * rounds - 192); }
                // the key stream of 300 zero bytes: block j is one block from the counter plus j
                let (zero, mut ks) = ([0u8; 300], [0u8; 300]);
                unsafe { raw::nvol_aes_ctr_xor(ks.as_mut_ptr(), zero.as_ptr(), 300, rk.as_ptr(), rounds, ctr.as_ptr()) };
                let c0 = u128::from_be_bytes(ctr[..].try_into().unwrap());
                for j in 0..19usize {
                    let cj = c0.wrapping_add(j as u128).to_be_bytes();
                    let mut one = [0u8; 16];
                    let len = 16.min(300 - 16 * j);
                    unsafe { raw::nvol_aes_ctr_xor(one.as_mut_ptr(), zero.as_ptr(), len, rk.as_ptr(), rounds, cj.as_ptr()) };
                    assert_eq!(&ks[16 * j..16 * j + len], &one[..len], "aes key stream block {j}");
                }
            }
        }
    }) }

    // ---- AES-GCM: the GCM paper's test cases 4 and 16, a 300-byte text across the 8-block GHASH
    // step (tag from the oracle), the round trip and a changed tag (refused, zeros); with
    // AES-NI and without it (the fallback)
    fn gcm_seal(bits: u32, st: &[u8], c: &mut [u8], tag: &mut [u8; 16], m: &[u8], ad: &[u8], iv: &[u8]) -> usize {
        unsafe {
            if bits == 128 { raw::nvol_aes128gcm_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), m.len(), ad.as_ptr(), ad.len(), iv.as_ptr(), st.as_ptr()) }
            else { raw::nvol_aes256gcm_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), m.len(), ad.as_ptr(), ad.len(), iv.as_ptr(), st.as_ptr()) }
        }
    }

    fn gcm_open(bits: u32, st: &[u8], m: &mut [u8], c: &[u8], tag: &[u8; 16], ad: &[u8], iv: &[u8]) -> usize {
        unsafe {
            if bits == 128 { raw::nvol_aes128gcm_decrypt(m.as_mut_ptr(), c.as_ptr(), c.len(), tag.as_ptr(), ad.as_ptr(), ad.len(), iv.as_ptr(), st.as_ptr()) }
            else { raw::nvol_aes256gcm_decrypt(m.as_mut_ptr(), c.as_ptr(), c.len(), tag.as_ptr(), ad.as_ptr(), ad.len(), iv.as_ptr(), st.as_ptr()) }
        }
    }

    #[test]
    fn aes_gcm() { paths(|| {
        let long_ad: Vec<u8> = (0..20u32).map(|i| (i * 5 + 1) as u8).collect();
        let long_m: Vec<u8> = (0..300u32).map(|i| (i * 7 + 3) as u8).collect();
        let long_iv: Vec<u8> = (0..12u8).collect();
        for (bits, key, want_c, want_t, long_t) in [(128u32, hx("feffe9928665731c6d6a8f9467308308"), "42831ec2217774244b7221b784d0d49ce3aa212f2c02a4e035c17e2329aca12e21d514b25466931c7d8f6a5aac84aa051ba30b396a0aac973d58e091", "5bc94fbc3221a5db94fae95ae7121a47", "25d0a1498e9e98324da6a3af7c96553a"),
                                                     (256, hx("feffe9928665731c6d6a8f9467308308feffe9928665731c6d6a8f9467308308"), "522dc1f099567d07f47f37a32a84427d643a8cdcbfe5c0c97598a2bd2555d1aa8cb08e48590dbb3da7b08b1056828838c5f61e6393ba7a0abcc9f662", "76fc6ece0f4e1768cddf8853bb2d551b", "e5d440fa9e82567672190651043bc24d")] {
            let mut st = vec![0u8; 512];
            let e = unsafe { if bits == 128 { raw::nvol_aes128gcm_init(st.as_mut_ptr(), key.as_ptr()) }
                             else { raw::nvol_aes256gcm_init(st.as_mut_ptr(), key.as_ptr()) } };
            let (m, ad, iv) = (hx("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39"), hx("feedfacedeadbeeffeedfacedeadbeefabaddad2"), hx("cafebabefacedbaddecaf888"));
            let (mut c, mut tag) = (vec![0u8; m.len()], [0u8; 16]);
            let r = gcm_seal(bits, &st, &mut c, &mut tag, &m, &ad, &iv);
            assert_eq!((e, r, &c[..], &tag[..]), (0, 0, &hx(want_c)[..], &hx(want_t)[..]), "aes-{bits}-gcm known answer");
            let mut d = vec![0x55u8; m.len()];
            assert_eq!(gcm_open(bits, &st, &mut d, &c, &tag, &ad, &iv), 0);
            assert_eq!(d, m, "aes-{bits}-gcm open");
            tag[5] ^= 4;
            assert_eq!(gcm_open(bits, &st, &mut d, &c, &tag, &ad, &iv), 1);
            assert!(d.iter().all(|&b| b == 0), "aes-{bits}-gcm open of a bad tag left plaintext");
            let lk: Vec<u8> = (0..32u8).collect();
            unsafe { if bits == 128 { raw::nvol_aes128gcm_init(st.as_mut_ptr(), lk.as_ptr()) }
                     else { raw::nvol_aes256gcm_init(st.as_mut_ptr(), lk.as_ptr()) } };
            let mut lc = vec![0u8; 300];
            let r = gcm_seal(bits, &st, &mut lc, &mut tag, &long_m, &long_ad, &long_iv);
            assert_eq!((r, &tag[..]), (0, &hx(long_t)[..]), "aes-{bits}-gcm 300 bytes");
        }
    }) }

    // ---- AES-XTS: CAVP's XTSGenAES128 and XTSGenAES256 count 1, and 150 bytes through the
    // 8-block step and ciphertext stealing (the oracle's), each back again in place; with
    // AES-NI and without it (the fallback)
    fn xts(bits: u32, dec: bool, out: &mut [u8], inp: &[u8], tw: &[u8], st: &[u8]) -> usize {
        unsafe {
            match (bits, dec) {
                (128, false) => raw::nvol_aes128xts_encrypt(out.as_mut_ptr(), inp.as_ptr(), inp.len(), tw.as_ptr(), st.as_ptr()),
                (128, true) => raw::nvol_aes128xts_decrypt(out.as_mut_ptr(), inp.as_ptr(), inp.len(), tw.as_ptr(), st.as_ptr()),
                (_, false) => raw::nvol_aes256xts_encrypt(out.as_mut_ptr(), inp.as_ptr(), inp.len(), tw.as_ptr(), st.as_ptr()),
                (_, true) => raw::nvol_aes256xts_decrypt(out.as_mut_ptr(), inp.as_ptr(), inp.len(), tw.as_ptr(), st.as_ptr()),
            }
        }
    }

    #[test]
    fn aes_xts() { paths(|| {
        let long_m: Vec<u8> = (0..150u32).map(|i| (i * 7 + 3) as u8).collect();
        let long_tw: Vec<u8> = (0..16u8).collect();
        for (bits, key, tw, m, want, long_c) in [(128u32, "a1b90cba3f06ac353b2c343876081762090923026e91771815f29dab01932f2f", "4faef7117cda59c66e4b92013e768ad5", "ebabce95b14d3c8d6fb350390790311c", "778ae8b43cb98d5a825081d5be471c63", "1fa42084d64e46b55663d4f32ac965d2ac5ffc8867e5077092b433dbf50962fa1830d46afd23b74b44650e4e2e6bf530f84fa0a0b0e07ffdbeb97de13175635ad80324f9ef76f0bcdbd68e33290b7f114604e3cc5048db58ce339d0e71a62e2dcc64a313d8b4bb54889e2b359fb720a9a2ccd5ba8e4199818137fa021d65dd40dbbe448a7963df8a76709ea556359509f11ec3c36da8"),
                                                (256, "1ea661c58d943a0e4801e42f4b0947149e7f9f8e3e68d0c7505210bd311a0e7cd6e13ffdf2418d8d1911c004cda58da3d619b7e2b9141e58318eea392cf41b08", "adf8d92627464ad2f0428e84a9f87564", "2eedea52cd8215e1acc647e810bbc3642e87287f8d2e57e36c0a24fbc12a202e", "cbaad0e2f6cea3f50b37f934d46a9b130b9d54f07e34f36af793e86f73c6d7db", "036007a212f8a9d20bce7cd1d9b74b3c28ccd8ea431de8f498296a8bb0fc49be8b20163522ac6774233e159dbed2acf8b9d863ee4db4a8f8fb7076d2e1af85455e9151591cdda43a68ab34dec1ca89b3ea3323907a61b427514c923c1f77a4b6bda838983a7f2cec34b591b29512c3fedf72da8297d9e2587eaebeeee7f570539ef3746a7169eb10793797dcc7c3e5452b6c436884f1")] {
            let mut st = vec![0u8; 768];
            let key = hx(key);
            let e = unsafe { if bits == 128 { raw::nvol_aes128xts_init(st.as_mut_ptr(), key.as_ptr()) }
                             else { raw::nvol_aes256xts_init(st.as_mut_ptr(), key.as_ptr()) } };
            let (tw, m) = (hx(tw), hx(m));
            let mut c = vec![0u8; m.len()];
            let r = xts(bits, false, &mut c, &m, &tw, &st);
            assert_eq!((e, r, &c[..]), (0, 0, &hx(want)[..]), "aes-{bits}-xts known answer");
            let mut d = vec![0u8; m.len()];
            assert_eq!((xts(bits, true, &mut d, &c, &tw, &st), &d[..]), (0, &m[..]), "aes-{bits}-xts decrypt");
            let lk: Vec<u8> = (0..bits / 4).map(|i| (i * 11 + 5) as u8).collect();
            unsafe { if bits == 128 { raw::nvol_aes128xts_init(st.as_mut_ptr(), lk.as_ptr()) }
                     else { raw::nvol_aes256xts_init(st.as_mut_ptr(), lk.as_ptr()) } };
            let mut lc = vec![0u8; 150];
            assert_eq!((xts(bits, false, &mut lc, &long_m, &long_tw, &st), &lc[..]), (0, &hx(long_c)[..]), "aes-{bits}-xts 150 bytes");
            let mut ld = vec![0u8; 150];
            assert_eq!((xts(bits, true, &mut ld, &lc, &long_tw, &st), &ld[..]), (0, &long_m[..]), "aes-{bits}-xts 150 bytes back");
        }
    }) }

    // ---- AEGIS-128L and AEGIS-256: the draft's A.2.6 and A.3.6 (both tag lengths), 150 bytes
    // with the oracle's 32-byte tag, the round trip and a changed tag (refused, zeros); with
    // AES-NI and without it (the fallback)
    #[test]
    fn aegis() { paths(|| {
        let (ad, m) = (hx("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20212223242526272829"), hx("101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f3031323334353637"));
        let long_ad: Vec<u8> = (0..20u32).map(|i| (i * 5 + 1) as u8).collect();
        let long_m: Vec<u8> = (0..150u32).map(|i| (i * 7 + 3) as u8).collect();
        for (wide, key, nonce, want, t16, t32, long_t, kl) in [
            (true, "10010000000000000000000000000000", "10000200000000000000000000000000", "b31052ad1cca4e291abcf2df3502e6bdb1bfd6db36798be3607b1f94d34478aa7ede7f7a990fec10", "7542a745733014f9474417b337399507", "b91e2947a33da8bee89b6794e647baf0fc835ff574aca3fc27c33be0db2aff98", "16eca0b7fe65eb99aae0aa40631815f9025c15628026c5d7121a28c1a858d294", 16usize),
            (false, "1001000000000000000000000000000000000000000000000000000000000000", "1000020000000000000000000000000000000000000000000000000000000000", "57754a7d09963e7c787583a2e7b859bb24fa1e04d49fd550b2511a358e3bca252a9b1b8b30cc4a67", "ab8a7d53fd0e98d727accca94925e128", "a3aca270c006094d71c20e6910b5161c0826df233d08919a566ec2c05990f734", "01accff052129313c2afffdd7e589a91b1b13e12e0043088dfa524bf7f29c5a0", 32)] {
            let (key, nonce) = (hx(key), hx(nonce));
            let seal = |c: &mut [u8], tag: &mut [u8], tl: u32, m: &[u8], ad: &[u8], n: &[u8], k: &[u8]| unsafe {
                if wide { raw::nvol_aegis128l_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), tl, m.as_ptr(), m.len(), ad.as_ptr(), ad.len(), n.as_ptr(), k.as_ptr()) }
                else { raw::nvol_aegis256_encrypt(c.as_mut_ptr(), tag.as_mut_ptr(), tl, m.as_ptr(), m.len(), ad.as_ptr(), ad.len(), n.as_ptr(), k.as_ptr()) }
            };
            let open = |d: &mut [u8], c: &[u8], tag: &[u8], ad: &[u8], n: &[u8], k: &[u8]| unsafe {
                if wide { raw::nvol_aegis128l_decrypt(d.as_mut_ptr(), c.as_ptr(), c.len(), tag.as_ptr(), tag.len() as u32, ad.as_ptr(), ad.len(), n.as_ptr(), k.as_ptr()) }
                else { raw::nvol_aegis256_decrypt(d.as_mut_ptr(), c.as_ptr(), c.len(), tag.as_ptr(), tag.len() as u32, ad.as_ptr(), ad.len(), n.as_ptr(), k.as_ptr()) }
            };
            for (tl, want_t) in [(16u32, t16), (32, t32)] {
                let (mut c, mut tag) = (vec![0u8; m.len()], vec![0u8; tl as usize]);
                let r = seal(&mut c, &mut tag, tl, &m, &ad, &nonce, &key);
                assert_eq!((r, &c[..], &tag[..]), (0, &hx(want)[..], &hx(want_t)[..]), "aegis wide={wide} tl={tl}");
                let mut d = vec![0x55u8; m.len()];
                assert_eq!((open(&mut d, &c, &tag, &ad, &nonce, &key), &d[..]), (0, &m[..]), "aegis open");
                tag[3] ^= 8;
                assert_eq!(open(&mut d, &c, &tag, &ad, &nonce, &key), 1, "aegis open bad");
                assert!(d.iter().all(|&b| b == 0), "aegis open of a bad tag left plaintext");
            }
            let lk: Vec<u8> = (0..kl as u32).map(|i| (i * 11 + 5) as u8).collect();
            let ln: Vec<u8> = (0..kl as u8).collect();
            let (mut lc, mut lt) = (vec![0u8; 150], vec![0u8; 32]);
            assert_eq!((seal(&mut lc, &mut lt, 32, &long_m, &long_ad, &ln, &lk), &lt[..]), (0, &hx(long_t)[..]), "aegis 150 bytes");
        }
    }) }

    // ---- BLAKE3: test_vectors.json's lengths 0, 1025 and 31744 in the three modes (the first 32
    // bytes), whole and fed 100 bytes at a time
    fn blake3(mode: u32, data: &[u8], step: usize) -> [u8; 32] {
        let mut st = vec![0u8; 2176];
        let (key, ctx) = (b"whats the Elvish word for friend", b"BLAKE3 2019-12-27 16:29:52 test vectors context");
        unsafe {
            match mode {
                0 => raw::nvol_blake3_init(st.as_mut_ptr()),
                1 => raw::nvol_blake3_init_keyed(st.as_mut_ptr(), key.as_ptr()),
                _ => raw::nvol_blake3_init_derive_key(st.as_mut_ptr(), ctx.as_ptr(), ctx.len()),
            };
            for piece in data.chunks(step.max(1)) { raw::nvol_blake3_update(st.as_mut_ptr(), piece.as_ptr(), piece.len()); }
            let mut out = [0u8; 32];
            raw::nvol_blake3_finalize(st.as_mut_ptr(), out.as_mut_ptr(), 32);
            out
        }
    }

    #[test]
    fn blake3_vectors() { paths(|| {
        for (n, h, k, d) in [(0usize, "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262", "92b2b75604ed3c761f9d6f62392c8a9227ad0ea3f09573e783f1498a4ed60d26", "2cc39783c223154fea8dfb7c1b1660f2ac2dcbd1c1de8277b0b0dd39b7e50d7d"),
            (1025usize, "d00278ae47eb27b34faecf67b4fe263f82d5412916c1ffd97c8cb7fb814b8444", "357dc55de0c7e382c900fd6e320acc04146be01db6a8ce7210b7189bd664ea69", "effaa245f065fbf82ac186839a249707c3bddf6d3fdda22d1b95a3c970379bcb"),
            (31744usize, "62b6960e1a44bcc1eb1a611a8d6235b6b4b78f32e7abc4fb4c6cdcce94895c47", "efa53b389ab67c593dba624d898d0f7353ab99e4ac9d42302ee64cbf9939a419", "39772aef80e0ebe60596361e45b061e8f417429d529171b6764468c22928e28e")] {
            let data: Vec<u8> = (0..n).map(|i| (i % 251) as u8).collect();
            for step in [n, 100] {
                assert_eq!(&blake3(0, &data, step)[..], &hx(h)[..], "blake3 n={n} step={step}");
                assert_eq!(&blake3(1, &data, step)[..], &hx(k)[..], "blake3 keyed n={n} step={step}");
                assert_eq!(&blake3(2, &data, step)[..], &hx(d)[..], "blake3 derive_key n={n} step={step}");
            }
        }
    }) }

    // ---- the batched FFT and the 13x13 correlation, f32 and Q15: a signature of every output
    // byte against the scalar oracles' (tests/test_signatures.py computes it)
    const SIGN_FFT: u64 = 0x55f905e927dd84d9;
    const SIGN_CONV: u64 = 0xdb55e2460d0ff2cf;
    const SIGN_FFT16: u64 = 0x921370068d33cf1f;
    const SIGN_CONV16: u64 = 0x5ebe6d400313fe87;
    const SIGN_TURNS: u64 = 0xb38ed0c56d3526e1;
    const SIGN_MOLLIFY27: u64 = 0xa5f5afa048da233f;
    const SIGN_TRANSPOSE: u64 = 0x55a89201ff74b3ba;
    const SIGN_BIQUAD8: u64 = 0xbdd786fa576c72d9;
    const SIGN_RFFT: u64 = 0xb8af13a2de6517cb;
    const SIGN_SHALLOW: u64 = 0x3861e20a68881e63;
    const SIGN_CONVERT: u64 = 0x76eb542c41ad46d3;
    const SIGN_FWHT16: u64 = 0xa7ab85136b8c19c5;
    const SIGN_GS7: u64 = 0xf47a578ac58544d2;

    struct Draw(u64);
    impl Draw {
        fn next(&mut self) -> u64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            self.0
        }
        fn f32(&mut self, n: usize) -> Vec<u32> { (0..n).map(|_| self.next() as u32 & 0x807F_FFFF | 0x3F00_0000).collect() }
        fn i16(&mut self, n: usize, most: i64) -> Vec<i16> {
            (0..n).map(|_| ((self.next() >> 16) % (2 * most as u64 + 1)) as i64 - most).map(|x| x as i16).collect()
        }
    }

    fn fnv(h: u64, p: *const u8, n: usize) -> u64 {
        unsafe { std::slice::from_raw_parts(p, n) }.iter().fold(h, |h, &b| (h ^ b as u64).wrapping_mul(0x100_0000_01B3))
    }

    type Fft = unsafe fn(*mut u8, usize, usize, *const u8, *const u8, u32) -> usize;
    fn fft_sign<T>(mut data: impl FnMut(usize) -> (Vec<T>, Vec<T>), kernel: Fft) -> u64 {
        let mut h = 0xCBF2_9CE4_8422_2325;
        for m in [16usize, 128] {
            for inverse in [0, 1] {
                let (mut batch, tw) = data(m);
                let rev: Vec<u32> = (0..m as u32).map(|i| i.reverse_bits() >> (32 - m.trailing_zeros())).collect();
                let r = unsafe { kernel(batch.as_mut_ptr() as *mut u8, m, 16, rev.as_ptr() as *const u8, tw.as_ptr() as *const u8, inverse) };
                assert_eq!(r, 0);
                h = fnv(h, batch.as_ptr() as *const u8, std::mem::size_of_val(&batch[..]));
            }
        }
        h
    }

    type Conv = unsafe fn(*mut u8, *const u8, *const u8, usize, usize) -> usize;
    fn conv_sign<T>(mut data: impl FnMut(usize) -> (Vec<T>, Vec<T>), kernel: Conv) -> u64 {
        let mut h = 0xCBF2_9CE4_8422_2325;
        for (w, rows) in [(16usize, 3usize), (32, 5)] {
            let (src, taps) = data((w + 12) * (rows + 12));
            let mut out = vec![0u32; w * rows];
            let r = unsafe { kernel(out.as_mut_ptr() as *mut u8, src.as_ptr() as *const u8, taps.as_ptr() as *const u8, w, rows) };
            assert_eq!(r, 0);
            h = fnv(h, out.as_ptr() as *const u8, 4 * out.len());
        }
        h
    }

    const SEED: u64 = 0x9E37_79B9_7F4A_7C15;

    #[test]
    fn fft() { paths(|| {
        let mut d = Draw(SEED);
        assert_eq!(fft_sign(|m| (d.f32(32 * m), d.f32(m)), raw::nvol_fft_complex_batch), SIGN_FFT);
    }) }

    #[test]
    fn conv() { paths(|| {
        let mut d = Draw(SEED);
        assert_eq!(conv_sign(|n| (d.f32(n), d.f32(169)), raw::nvol_conv13_f32), SIGN_CONV);
    }) }

    /// A row of 16 cells of the 7-point operator (tests/test_signatures.py _gs7).
    #[test]
    fn gs7() { paths(|| {
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        const AT: usize = 33;
        const SIZE: usize = 2 * AT + 16;
        for op in 0..3 {
            for s in [0usize, 1] {
                let (mut q, o, r, e) = (d.f32(SIZE), d.f32(SIZE), d.f32(SIZE), d.f32(SIZE));
                let w: Vec<u32> = d.f32(6 * SIZE).into_iter().map(|x| if x >> 20 & 3 == 0 { 0 } else { x }).collect();
                let mut out = vec![0u32; SIZE];
                let at = |v: &Vec<u32>| v[AT..].as_ptr() as *const u8;
                let rc = unsafe {
                    match op {
                        0 => raw::nvol_gs7_relax_row_f32(q[AT..].as_mut_ptr() as *mut u8, at(&o), at(&r), at(&e), at(&w), SIZE, 16, 32, s, 16),
                        1 => raw::nvol_gs7_residual_row_f32(out[AT..].as_mut_ptr() as *mut u8, at(&q), at(&o), at(&r), at(&e), at(&w), SIZE, 16, 32, s, 16),
                        _ => raw::nvol_gs7_apply_row_f32(out[AT..].as_mut_ptr() as *mut u8, at(&q), at(&o), at(&e), at(&w), SIZE, 16, 32, s, 16),
                    }
                };
                assert_eq!(rc, 0);
                h = fnv(h, if op == 0 { q.as_ptr() } else { out.as_ptr() } as *const u8, 4 * SIZE);
            }
        }
        assert_eq!(h, SIGN_GS7);
    }) }

    /// 64 angles in turns (tests/test_signatures.py _turns).
    #[test]
    fn turns() { paths(|| {
        let mut d = Draw(SEED);
        let t: Vec<f64> = (0..64).map(|_| (d.next() >> 11) as f64 / 9007199254740992.0).collect();
        let mut out = [0u32; 128];
        assert_eq!(unsafe { raw::nvol_cossin_turns(out.as_mut_ptr() as *mut u8, t.as_ptr() as *const u8, 64) }, 0);
        assert_eq!(fnv(0xCBF2_9CE4_8422_2325, out.as_ptr() as *const u8, 512), SIGN_TURNS);
    }) }

    /// Rows of 3, 5, 13 and 32 cells, without walls and with (tests/test_signatures.py _mollify27).
    #[test]
    fn mollify27() { paths(|| {
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        for n in [3usize, 5, 13, 32] {
            for walls in [false, true] {
                let (row, slab) = (n + 2, 3 * (n + 2));
                let field = d.f32(3 * slab);
                let solid: Vec<u32> = field.iter().map(|x| if walls && x >> 20 & 7 == 0 { !0 } else { 0 }).collect();
                let near_wall: Vec<u8> = (0..n)
                    .map(|i| (0..27).any(|s| solid[i + s % 3 + s / 3 % 3 * row + s / 9 * slab] != 0) as u8).collect();
                let mut out = vec![0u32; n];
                let at = |v: &Vec<u32>| v[slab + row + 1..].as_ptr() as *const u8;
                assert_eq!(unsafe {
                    raw::nvol_mollify27_row_f32(out.as_mut_ptr() as *mut u8, at(&field), at(&solid), near_wall.as_ptr(), row, slab, n)
                }, 0);
                h = fnv(h, out.as_ptr() as *const u8, 4 * n);
            }
        }
        assert_eq!(h, SIGN_MOLLIFY27);
    }) }

    /// Random words, NaNs among them, in seven shapes and seven with strides (tests/test_signatures.py _transpose).
    #[test]
    fn transpose() { paths(|| {
        let mut d = Draw(SEED);
        let mut sign = 0xCBF2_9CE4_8422_2325;
        for (w, h) in [(3usize, 5usize), (5, 4), (8, 8), (17, 9), (33, 20), (256, 8), (8, 256)] {
            let src: Vec<u32> = (0..w * h).map(|_| (d.next() >> 32) as u32).collect();
            let mut out = vec![0u32; w * h];
            assert_eq!(unsafe { raw::nvol_transpose_f32(out.as_mut_ptr() as *mut u8, src.as_ptr() as *const u8, w, h) }, 0);
            sign = fnv(sign, out.as_ptr() as *const u8, 4 * w * h);
        }
        for (w, h, stride_out, stride_src) in [(3usize, 5usize, 7usize, 4usize), (8, 8, 11, 13), (17, 9, 12, 20), (4, 8, 8, 256),
                                               (8, 4, 256, 8), (32, 8, 8, 256), (8, 32, 256, 8)] {
            let src: Vec<u32> = (0..(h - 1) * stride_src + w).map(|_| (d.next() >> 32) as u32).collect();
            let mut out = vec![0xEEEE_EEEEu32; (w - 1) * stride_out + h];
            assert_eq!(unsafe {
                raw::nvol_transpose_strided_f32(out.as_mut_ptr() as *mut u8, stride_out, src.as_ptr() as *const u8, stride_src, w, h)
            }, 0);
            sign = fnv(sign, out.as_ptr() as *const u8, 4 * out.len());
        }
        assert_eq!(sign, SIGN_TRANSPOSE);
    }) }

    /// Eight cascades of 1 to 11 stages over 1 to 33 rows: the samples and the state (tests/test_signatures.py _biquad8).
    #[test]
    fn biquad8() { paths(|| {
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        for (stages, frames) in [(1usize, 1usize), (2, 3), (3, 32), (4, 7), (5, 33), (6, 9), (11, 5)] {
            let (mut x, coeffs, mut state) = (d.f32(8 * frames), d.f32(40 * stages), d.f32(16 * stages));
            assert_eq!(unsafe {
                raw::nvol_biquad8_f32(x.as_mut_ptr() as *mut u8, coeffs.as_ptr() as *const u8, state.as_mut_ptr() as *mut u8, stages, frames)
            }, 0);
            h = fnv(h, x.as_ptr() as *const u8, 4 * x.len());
            h = fnv(h, state.as_ptr() as *const u8, 4 * state.len());
        }
        assert_eq!(h, SIGN_BIQUAD8);
    }) }

    /// The split and the merge of 1 to 128 points, into another array and in place (tests/test_signatures.py _rfft).
    #[test]
    fn rfft() { paths(|| {
        type Step = unsafe fn(*mut u8, *const u8, *const u8, usize, usize) -> usize;
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        for (m, count) in [(1usize, 8usize), (2, 16), (16, 24), (128, 8)] {
            for (kernel, rows, out_rows) in [(raw::nvol_rfft_split_batch as Step, m, m + 1), (raw::nvol_rfft_merge_batch, m + 1, m)] {
                let (mut x, post) = (d.f32(2 * rows * count), d.f32(2 * m));
                let mut out = vec![0u32; 2 * out_rows * count];
                let p = post.as_ptr() as *const u8;
                assert_eq!(unsafe { kernel(out.as_mut_ptr() as *mut u8, x.as_ptr() as *const u8, p, m, count) }, 0);
                x.resize(2 * (m + 1) * count, 0);
                let q = x.as_mut_ptr() as *mut u8;
                assert_eq!(unsafe { kernel(q, q, p, m, count) }, 0);
                assert_eq!(x[..out.len()], out[..]);
                h = fnv(h, out.as_ptr() as *const u8, 4 * out.len());
            }
        }
        assert_eq!(h, SIGN_RFFT);
    }) }

    /// The slopes and the velocities of rows of 3 to 32 cells of shallow water (tests/test_signatures.py _shallow).
    #[test]
    fn shallow() { paths(|| {
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        for n in [3usize, 5, 13, 32] {
            let mut out = vec![0u32; n];
            let o = out.as_mut_ptr() as *mut u8;
            let (west, mine, east) = (d.f32(n), d.f32(n), d.f32(n));
            assert_eq!(unsafe {
                raw::nvol_minmod_slopes_f32(o, west.as_ptr() as *const u8, mine.as_ptr() as *const u8, east.as_ptr() as *const u8,
                                            0x3C23_D70A, 0x3FA6_6666, n)
            }, 0);
            h = fnv(h, o, 4 * n);
            let (depth, flow) = (d.f32(n), d.f32(n));
            assert_eq!(unsafe { raw::nvol_shallow_velocity_f32(o, depth.as_ptr() as *const u8, flow.as_ptr() as *const u8, 0x3E80_0000, n) }, 0);
            h = fnv(h, o, 4 * n);
        }
        assert_eq!(h, SIGN_SHALLOW);
    }) }

    /// f32 to Q15 and back, their greatest magnitudes, and from i32: 3 to 40 values, then batches
    /// (tests/test_signatures.py _convert).
    #[test]
    fn convert() { paths(|| {
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        let mut rc = 0;
        for n in [3usize, 5, 13, 40] {
            let x = d.f32(n);
            let (mut top, mut q, mut back) = ([0u32], vec![0i16; n], vec![0u32; n]);
            let (src, t, i, o) = (x.as_ptr() as *const u8, top.as_mut_ptr() as *mut u8, q.as_mut_ptr() as *mut u8, back.as_mut_ptr() as *mut u8);
            rc |= unsafe { raw::nvol_max_abs_f32(t, src, n) | raw::nvol_f32_to_q15(i, src, 0x46B5_0400, n) };
            rc |= unsafe { raw::nvol_q15_to_f32(o, i, 0x3835_04F3, n) };
            h = fnv(fnv(fnv(h, t, 4), i, 2 * n), o, 4 * n);
            rc |= unsafe { raw::nvol_i32_to_f32(o, src, 0x2F80_0000, n) };
            h = fnv(h, o, 4 * n);
        }
        for (rows, count) in [(1usize, 16usize), (3, 16), (6, 32)] {
            let n = rows * count;
            let (x, down) = (d.f32(n), d.f32(count));
            let up: Vec<u32> = down.iter().map(|w| w + (15 << 23)).collect();
            let (mut top, mut q, mut back) = (vec![0u32; count], vec![0i16; n], vec![0u32; n]);
            let (src, t, i, o) = (x.as_ptr() as *const u8, top.as_mut_ptr() as *mut u8, q.as_mut_ptr() as *mut u8, back.as_mut_ptr() as *mut u8);
            rc |= unsafe { raw::nvol_max_abs_f32_batch(t, src, rows, count) };
            rc |= unsafe { raw::nvol_f32_to_q15_batch(i, src, up.as_ptr() as *const u8, rows, count) };
            rc |= unsafe { raw::nvol_q15_to_f32_batch(o, i, down.as_ptr() as *const u8, rows, count) };
            h = fnv(fnv(fnv(h, t, 4 * count), i, 2 * n), o, 4 * n);
        }
        assert_eq!(rc, 0);
        assert_eq!(h, SIGN_CONVERT);
    }) }

    /// The Walsh-Hadamard transforms of 1, 2 and 5 vectors of 16, into another array and in place
    /// (tests/test_signatures.py _fwht16).
    #[test]
    fn fwht16() { paths(|| {
        let mut d = Draw(SEED);
        let mut h = 0xCBF2_9CE4_8422_2325;
        for n in [1usize, 2, 5] {
            let mut x = d.f32(16 * n);
            let mut out = vec![0u32; 16 * n];
            let (o, p) = (out.as_mut_ptr() as *mut u8, x.as_mut_ptr() as *mut u8);
            assert_eq!(unsafe { raw::nvol_fwht16_f32(o, p, n) | raw::nvol_fwht16_f32(p, p, n) }, 0);
            assert_eq!(x, out);
            h = fnv(h, o, 64 * n);
        }
        assert_eq!(h, SIGN_FWHT16);
    }) }

    #[test]
    fn fixed() { paths(|| {
        let mut d = Draw(SEED);
        assert_eq!(fft_sign(|m| (d.i16(32 * m, 23170), d.i16(m, 32767)), raw::nvol_fft_complex_batch_q15), SIGN_FFT16);
        let mut d = Draw(SEED);
        assert_eq!(conv_sign(|n| (d.i16(n, 32767), d.i16(169, 387)), raw::nvol_conv13_q15), SIGN_CONV16);
    }) }

    // ---- simdjson's kernels, on tests/test_signatures.py's inputs: signatures from the oracles
    const SIGN_JSON: u64 = 0x602f6021b1455c0b;
    const SIGN_UTF8: u64 = 0x8789600618c6f66a;
    const SIGN_NUMBERS: u64 = 0x3357e2ebb0ab00c2;
    const SIGN_STRINGS: u64 = 0xc67e7d735ab0b7cf;
    const START: u64 = 0xCBF2_9CE4_8422_2325;
    const JSON_ALPHABET: &[u8; 32] = b"{}[]:,\"\\ \t\n\rabc019.-xyz\"\\\\\"true!";
    const UTF8_GOOD: [&[u8]; 4] = [b"a", b"\xc3\xa9", b"\xe2\x82\xac", b"\xf0\x9f\x98\x80"];
    const UTF8_BAD: [&[u8]; 5] = [b"\xc3", b"\x80", b"\xc0\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80"];

    fn pick(d: &mut Draw, n: u64) -> usize { ((d.next() >> 16) % n) as usize }

    #[test]
    fn json() { paths(|| {
        let (mut d, mut h) = (Draw(SEED), START);
        for _ in 0..8 {
            let data: Vec<u8> = (0..512).map(|_| JSON_ALPHABET[pick(&mut d, 32)]).collect();
            let mut state = [0u64; raw::NVOL_JSON_STATE_BYTES / 8];
            let mut at = 0;
            for blocks in [3usize, 5] {
                let mut out = vec![0u32; 64 * blocks];
                let n = unsafe { raw::nvol_json_index_raw(state.as_mut_ptr() as *mut u8, data.as_ptr().add(64 * at), blocks, 64 * at, out.as_mut_ptr() as *mut u8) };
                h = fnv(fnv(h, (n as u64).to_le_bytes().as_ptr(), 8), out.as_ptr() as *const u8, 4 * n);
                at += blocks;
            }
            h = fnv(h, &((state[3] != 0) as u8), 1);
        }
        assert_eq!(h, SIGN_JSON);
    }) }

    #[test]
    fn utf8() { paths(|| {
        let (mut d, mut h) = (Draw(SEED), START);
        for _ in 0..128 {
            let mut text = vec![];
            for _ in 0..pick(&mut d, 90) {
                let r = pick(&mut d, 64);
                text.extend_from_slice(if r == 0 { UTF8_BAD[pick(&mut d, 5)] } else { UTF8_GOOD[r % 4] });
            }
            h = fnv(h, &(unsafe { raw::nvol_utf8_valid(text.as_ptr(), text.len()) } as u8), 1);
        }
        assert_eq!(h, SIGN_UTF8);
    }) }

    #[test]
    fn numbers() { paths(|| {
        let (mut d, mut h) = (Draw(SEED), START);
        for _ in 0..256 {
            let mut digits: Vec<u8> = (0..8).map(|_| b'0' + pick(&mut d, 10) as u8).collect();
            let r = pick(&mut d, 32);
            if r < 8 { digits[r] = b"/:"[pick(&mut d, 2)]; }
            let ok = unsafe { raw::nvol_is_eight_digits(digits.as_ptr()) };
            h = fnv(h, &(ok as u8), 1);
            if ok == 1 { h = fnv(h, unsafe { raw::nvol_parse_eight_digits(digits.as_ptr()) }.to_le_bytes().as_ptr(), 4); }
        }
        assert_eq!(h, SIGN_NUMBERS);
    }) }

    #[test]
    fn strings() { paths(|| {
        let (mut d, mut h) = (Draw(SEED), START);
        for _ in 0..64 {
            let data: Vec<u8> = (0..32).map(|_| JSON_ALPHABET[pick(&mut d, 32)]).collect();
            let mut out = [0u8; 32];
            let mask = unsafe { raw::nvol_json_copy_and_find(data.as_ptr(), out.as_mut_ptr()) };
            h = fnv(fnv(h, mask.to_le_bytes().as_ptr(), 8), out.as_ptr(), 32);
        }
        assert_eq!(h, SIGN_STRINGS);
    }) }

    // ---- BLAKE2b and BLAKE2s: BLAKE2's KAT (the empty input unkeyed, 255 bytes under the
    // longest key), whole and fed 7 bytes at a time
    #[test]
    fn blake2_kat() {
        for (big, empty, keyed) in [(true, "786a02f742015903c6c6fd852552d272912f4740e15847618a86e217f71f5419d25e1031afee585313896444934eb04b903a685b1448b755d56f701afe9be2ce", "142709d62e28fcccd0af97fad0f8465b971e82201dc51070faa0372aa43e92484be1c1e73ba10906d5d1853db6a4106e0a7bf9800d373d6dee2d46d62ef2a461"), (false, "69217a3079908094e11121d042354a7c1f55b6482ca1a51e1b250dfd1ed0eef9", "3fb735061abc519dfe979e54c1ee5bfad0a9d858b3315bad34bde999efd724dd")] {
            let half = if big { 64usize } else { 32 };
            let data: Vec<u8> = (0..255u32).map(|i| i as u8).collect();
            let key: Vec<u8> = (0..half as u32).map(|i| i as u8).collect();
            for (input, k, want) in [(&data[..0], &key[..0], empty), (&data[..], &key[..], keyed)] {
                for step in [input.len().max(1), 7] {
                    let (mut st, mut out) = (vec![0u8; 256], vec![0u8; half]);
                    unsafe {
                        let r = if big { raw::nvol_blake2b_init(st.as_mut_ptr(), half, k.as_ptr(), k.len()) }
                                else { raw::nvol_blake2s_init(st.as_mut_ptr(), half, k.as_ptr(), k.len()) };
                        assert_eq!(r, 0);
                        for piece in input.chunks(step) {
                            if big { raw::nvol_blake2b_update(st.as_mut_ptr(), piece.as_ptr(), piece.len()); }
                            else { raw::nvol_blake2s_update(st.as_mut_ptr(), piece.as_ptr(), piece.len()); }
                        }
                        if big { raw::nvol_blake2b_final(st.as_mut_ptr(), out.as_mut_ptr()); }
                        else { raw::nvol_blake2s_final(st.as_mut_ptr(), out.as_mut_ptr()); }
                    }
                    assert_eq!(&out[..], &hx(want)[..], "blake2 big={big} n={} step={step}", input.len());
                }
            }
        }
    }

    // ---- ChaCha20-Poly1305 (RFC 8439 2.8) from the references above; XChaCha20 through HChaCha20
    fn ref_aead(key: &[u8], nonce: &[u8], ad: &[u8], m: &[u8], x: bool) -> (Vec<u8>, [u8; 16]) {
        let k0: [u32; 8] = core::array::from_fn(|i| word(key, i));
        let (k, w) = if x {
            (ref_hchacha(&k0, &nonce[..16]), [0, word(nonce, 4), word(nonce, 5)])
        } else {
            (k0, [word(nonce, 0), word(nonce, 1), word(nonce, 2)])
        };
        let otk = ref_xor(&[0u8; 32], &k, [0, w[0], w[1], w[2]], false, 20);
        let c = ref_xor(m, &k, [1, w[0], w[1], w[2]], false, 20);
        let mut mac = ad.to_vec();
        mac.resize(ad.len().div_ceil(16) * 16, 0);
        mac.extend_from_slice(&c);
        mac.resize(mac.len().div_ceil(16) * 16, 0);
        mac.extend_from_slice(&(ad.len() as u64).to_le_bytes());
        mac.extend_from_slice(&(c.len() as u64).to_le_bytes());
        (c, ref_poly1305(&otk, &mac))
    }

    /// encrypt, verify and decrypt of both AEADs against the reference; a changed tag is refused
    /// with the output zeroed.
    #[test]
    fn aead() { paths(|| {
        let mut rng = Rng(0x2545F4914F6CDD1D);
        for n in [0usize, 1, 15, 16, 17, 64, 255, 256, 257, 513, 1031] {
            for x in [false, true] {
                let key: Vec<u8> = (0..32).map(|_| rng.next() as u8).collect();
                let nonce: Vec<u8> = (0..24).map(|_| rng.next() as u8).collect();
                let ad: Vec<u8> = (0..(n % 19)).map(|_| rng.next() as u8).collect();
                let m: Vec<u8> = (0..n).map(|_| rng.next() as u8).collect();
                let (want_c, want_t) = ref_aead(&key, &nonce, &ad, &m, x);
                let (mut c, mut tag, mut back) = (vec![0u8; n + 1], [0u8; 16], vec![0xAAu8; n + 1]);
                unsafe {
                    let (enc, dec, ver) = if x {
                        (raw::nvol_xchacha20_poly1305_ietf_encrypt as unsafe fn(*mut u8, *mut u8, *const u8, usize, *const u8, usize, *const u8, *const u8) -> usize,
                         raw::nvol_xchacha20_poly1305_ietf_decrypt as unsafe fn(*mut u8, *const u8, usize, *const u8, *const u8, usize, *const u8, *const u8) -> u32,
                         raw::nvol_xchacha20_poly1305_ietf_verify as unsafe fn(*const u8, *const u8, usize, *const u8, usize, *const u8, *const u8) -> u32)
                    } else {
                        (raw::nvol_chacha20_poly1305_ietf_encrypt as unsafe fn(*mut u8, *mut u8, *const u8, usize, *const u8, usize, *const u8, *const u8) -> usize,
                         raw::nvol_chacha20_poly1305_ietf_decrypt as unsafe fn(*mut u8, *const u8, usize, *const u8, *const u8, usize, *const u8, *const u8) -> u32,
                         raw::nvol_chacha20_poly1305_ietf_verify as unsafe fn(*const u8, *const u8, usize, *const u8, usize, *const u8, *const u8) -> u32)
                    };
                    enc(c.as_mut_ptr(), tag.as_mut_ptr(), m.as_ptr(), n, ad.as_ptr(), ad.len(), nonce.as_ptr(), key.as_ptr());
                    assert_eq!((&c[..n], tag), (&want_c[..], want_t), "encrypt n={n} x={x}");
                    assert_eq!(ver(tag.as_ptr(), c.as_ptr(), n, ad.as_ptr(), ad.len(), nonce.as_ptr(), key.as_ptr()), 1);
                    assert_eq!(dec(back.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), ad.as_ptr(), ad.len(), nonce.as_ptr(), key.as_ptr()), 0);
                    assert_eq!(&back[..n], &m[..], "decrypt n={n} x={x}");
                    tag[7] ^= 0x10;
                    back.fill(0xAA);
                    assert_eq!(ver(tag.as_ptr(), c.as_ptr(), n, ad.as_ptr(), ad.len(), nonce.as_ptr(), key.as_ptr()), 0);
                    assert_eq!(dec(back.as_mut_ptr(), c.as_ptr(), n, tag.as_ptr(), ad.as_ptr(), ad.len(), nonce.as_ptr(), key.as_ptr()), 1);
                    assert!(back[..n].iter().all(|&b| b == 0), "forged n={n} x={x}: plaintext released");
                }
            }
        }
    }) }
}
