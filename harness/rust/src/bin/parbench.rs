//! Rust side of the parity benchmark (harness/parity): one operation of the NVOL Rust module,
//! N times, with the same inputs as harness/asm/bench.c, for hardware counters.
//!
//!     parbench OP SIZE N
//!
//! OP: memchr memrchr memchr2 memchr3 count count_parity first_non_ascii memmem memmem2
//!     byteset byteset_not pair teddy; fft fft_q15 conv13 conv13_q15; gs7_relax gs7_residual gs7_apply cossin
//!     mollify27 mollify27_walls transpose transpose_back transpose_square biquad8_3 biquad8_4 biquad8_5 rfft_split rfft_merge
//!     shallow_slopes shallow_deep shallow_dry
//!     convert_to convert_from convert_max convert_to_16 convert_from_16 convert_max_16 fwht16;
//!     json utf8 digits copy_and_find
//!     (as in bench.c)
//! The Rust module has no test hook, so this is the CPU's own path (AVX2 on x86_64).
//! Every call scans the whole buffer (nothing matches), as in bench.c.
use nvol_harness::nvol;
use std::hint::black_box;

fn main() {
    let a: Vec<String> = std::env::args().collect();
    if a.len() != 4 {
        eprintln!("usage: parbench OP SIZE N");
        std::process::exit(2);
    }
    let (op, size, n): (&str, usize, usize) = (&a[1], a[2].parse().unwrap(), a[3].parse().unwrap());
    if size > 1 << 20 {
        std::process::exit(2);
    }
    let buf: Vec<u8> = (0..(1usize << 20) + 64).map(|i| b'a' + (i % 8) as u8).collect();   // a..h
    let spaces = vec![b' '; (1 << 20) + 64];
    // simdjson's operations (bench.c's REC, the same digits)
    let rec: &[u8] = b"{\"id\":12345678,\"name\":\"caf\xc3\xa9 \\\"q\\\"\",\"tags\":[\"a\",\"b\"],\"v\":[1.5,2.25,-3e8]}\n";
    let jbuf: Vec<u8> = (0..(1usize << 20) + 64).map(|i| rec[i % rec.len()]).collect();
    let dbuf: Vec<u8> = (0..(1usize << 20) + 64).map(|i| b'0' + ((i * 7 + i / 8) % 10) as u8).collect();
    let mut jout = vec![0u8; 4 * ((1 << 20) + 64)];
    let mut jstate = [0u8; nvol::raw::NVOL_JSON_STATE_BYTES];
    let h = &buf[..size];
    let mut cls = [0u8; nvol::raw::NVOL_BYTESET_CLASS_BYTES];
    let mut ws = [0u8; nvol::raw::NVOL_BYTESET_CLASS_BYTES];
    let mut pair = [0u8; nvol::raw::NVOL_BYTESET_PAIR_BYTES];
    unsafe {
        nvol::raw::nvol_byteset_init(b"xyz0".as_ptr(), 4, cls.as_mut_ptr());
        nvol::raw::nvol_byteset_init(b" \t\n\r".as_ptr(), 4, ws.as_mut_ptr());
        nvol::raw::nvol_byteset_pair_init(b"xy".as_ptr(), 2, b"q".as_ptr(), 1, 0, 1, pair.as_mut_ptr());
    }
    let fin = nvol::memmem::Finder::new(b"needle12");
    let fin2 = nvol::memmem::Finder::new(b"zq");                // ugrep's -c zq
    let ted = nvol::packed::Searcher::new(["foo", "bar", "quux", "zebra", "xylo", "jump", "wizard", "yoyo"])
        .expect("teddy");
    // the transforms: bench.c's zeros and bit reversal
    let transform = op.starts_with("fft") || op.starts_with("conv13") || op.starts_with("gs7") || op.starts_with("mollify27")
        || op.starts_with("transpose") || op.starts_with("biquad8") || op.starts_with("rfft") || op.starts_with("shallow")
        || op.starts_with("convert") || op == "fwht16";
    let fft = op.starts_with("fft") || op.starts_with("rfft");
    if transform && !(if fft { size.is_power_of_two() && (2..=1024).contains(&size) }
                      else { size % 16 == 0 && (16..=256).contains(&size) }) {
        std::process::exit(2);
    }
    let (mut work_in, mut work_out) = (vec![if op.starts_with("gs7") || op.starts_with("shallow") { 0x3F80_0000_3F80_0000 } else { 0u64 }; 1 << 16], vec![0u64; 1 << 16]);
    let taps = [0u64; 13 * 13 / 2 + 1];
    let bits = size.trailing_zeros();
    let reverse: Vec<u32> = if fft { (0..size as u32).map(|i| i.reverse_bits() >> (32 - bits)).collect() } else { vec![] };
    let (wi, wo) = (work_in.as_mut_ptr() as *mut u8, work_out.as_mut_ptr() as *mut u8);
    let (tp, rp) = (taps.as_ptr() as *const u8, reverse.as_ptr() as *const u8);
    let mut sink = 0usize;
    let (p, e) = (h.as_ptr(), unsafe { h.as_ptr().add(size) });
    let (sp, se) = (spaces.as_ptr(), unsafe { spaces.as_ptr().add(size) });
    macro_rules! times {
        ($e:expr) => {
            for _ in 0..n {
                sink = sink.wrapping_add(black_box($e));
            }
        };
    }
    match op {
        "memchr" => times!(nvol::memchr(b'z', black_box(h)).unwrap_or(size)),
        "memrchr" => times!(nvol::memrchr(b'z', black_box(h)).unwrap_or(size)),
        "memchr2" => times!(nvol::memchr2(b'y', b'z', black_box(h)).unwrap_or(size)),
        "memchr3" => times!(nvol::memchr3(b'x', b'y', b'z', black_box(h)).unwrap_or(size)),
        "count" => times!(nvol::count(b'a', black_box(h))),
        "count_parity" => times!(nvol::count_parity(b'a', black_box(h))),
        "first_non_ascii" => times!(nvol::first_non_ascii(black_box(h)).unwrap_or(size)),
        "memmem" => times!(fin.find(black_box(h)).unwrap_or(size)),
        "memmem2" => times!(fin2.find(black_box(h)).unwrap_or(size)),
        "byteset" => times!(unsafe { nvol::raw::nvol_find_byteset_raw(cls.as_ptr(), black_box(p), e) } as usize),
        "byteset_not" => times!(unsafe { nvol::raw::nvol_find_not_byteset_raw(ws.as_ptr(), black_box(sp), se) } as usize),
        "pair" => times!(unsafe { nvol::raw::nvol_find_byteset_pair_raw(pair.as_ptr(), black_box(p), e) } as usize),
        "teddy" => times!(ted.find(black_box(h)).map_or(size, |m| m.start)),
        "fft" => times!(unsafe { nvol::raw::nvol_fft_complex_batch(black_box(wi), size, 16, rp, wo, 0) }),
        "fft_q15" => times!(unsafe { nvol::raw::nvol_fft_complex_batch_q15(black_box(wi), size, 16, rp, wo, 0) }),
        "conv13" => times!(unsafe { nvol::raw::nvol_conv13_f32(black_box(wo), wi, tp, size, size) }),
        "conv13_q15" => times!(unsafe { nvol::raw::nvol_conv13_q15(black_box(wo), wi, tp, size, size) }),
        "cossin" if size <= 65536 && size % 4 == 0 => times!(unsafe { nvol::raw::nvol_cossin_turns(black_box(wo), wi, size) }),
        "gs7_relax" => times!(unsafe { let a = black_box(wi).add(4 * (2 * size + 8));
            nvol::raw::nvol_gs7_relax_row_f32(wo, a, a.add(1 << 16), a.add(2 << 16), a.add(4 << 16), size, size, 2 * size, 1, size) }),
        "gs7_residual" => times!(unsafe { let a = black_box(wi).add(4 * (2 * size + 8));
            nvol::raw::nvol_gs7_residual_row_f32(wo, a, a.add(3 << 16), a.add(1 << 16), a.add(2 << 16), a.add(4 << 16), size, size, 2 * size, 1, size) }),
        "gs7_apply" => times!(unsafe { let a = black_box(wi).add(4 * (2 * size + 8));
            nvol::raw::nvol_gs7_apply_row_f32(wo, a, a.add(3 << 16), a.add(2 << 16), a.add(4 << 16), size, size, 2 * size, 1, size) }),
        "mollify27" | "mollify27_walls" => {
            let near_wall = if op == "mollify27" { wi as *const u8 } else { p };
            times!(unsafe { let a = black_box(wi).add(4 * (4 * (size + 2) + 1));
                nvol::raw::nvol_mollify27_row_f32(wo, a, a.add(1 << 17), near_wall, size + 2, 3 * (size + 2), size) })
        }
        "transpose" => times!(unsafe { nvol::raw::nvol_transpose_f32(wo, black_box(wi), size, 8) }),
        "transpose_back" => times!(unsafe { nvol::raw::nvol_transpose_f32(wo, black_box(wi), 8, size) }),
        "transpose_square" => times!(unsafe { nvol::raw::nvol_transpose_f32(wo, black_box(wi), size, size) }),
        "biquad8_3" | "biquad8_4" | "biquad8_5" => {
            let stages = (op.as_bytes()[8] - b'0') as usize;
            let (x, coeffs) = unsafe { (wo.add(wo.align_offset(64)), wi.add(wi.align_offset(64) + 1024)) };     // aligned, as bench.c's
            times!(unsafe { nvol::raw::nvol_biquad8_f32(black_box(x), coeffs, x.add((1 << 16) + 2560), stages, size) })
        }
        "rfft_split" | "rfft_merge" => {
            let (x, post) = unsafe { (wo.add(wo.align_offset(64)), wi.add(wi.align_offset(64)) as *const u8) };         // aligned, as bench.c's
            if op == "rfft_split" { times!(unsafe { nvol::raw::nvol_rfft_split_batch(black_box(x), x, post, size, 16) }) }
            else { times!(unsafe { nvol::raw::nvol_rfft_merge_batch(black_box(x), x, post, size, 16) }) }
        }
        "shallow_slopes" | "shallow_deep" | "shallow_dry" => {
            // aligned, and no two at one offset in a page, as bench.c's
            let (out, a) = unsafe { (wo.add(wo.align_offset(64) + 3072), wi.add(wi.align_offset(64)) as *const u8) };
            let (b, c) = unsafe { (a.add((1 << 16) + 1024), a.add((2 << 16) + 2048)) };
            let eps = if op == "shallow_dry" { 0x4000_0000 } else { 0x3F00_0000 };
            if op == "shallow_slopes" { times!(unsafe { nvol::raw::nvol_minmod_slopes_f32(black_box(out), a, b, c, 0x3F80_0000, 0x3FA6_6666, size) }) }
            else { times!(unsafe { nvol::raw::nvol_shallow_velocity_f32(black_box(out), a, b, eps, size) }) }
        }
        "convert_to" | "convert_from" | "convert_max" | "convert_to_16" | "convert_from_16" | "convert_max_16" => {
            // aligned, and no two at one offset in a page, as bench.c's
            let (out, src) = unsafe { (wo.add(wo.align_offset(64) + 3072), wi.add(wi.align_offset(64)) as *const u8) };
            let scales = unsafe { src.add((1 << 16) + 2048) };
            match op {
                "convert_to" => times!(unsafe { nvol::raw::nvol_f32_to_q15(black_box(out), src, 0x3F80_0000, size) }),
                "convert_from" => times!(unsafe { nvol::raw::nvol_q15_to_f32(black_box(out), src, 0x3F80_0000, size) }),
                "convert_max" => times!(unsafe { nvol::raw::nvol_max_abs_f32(black_box(out), src, size) }),
                "convert_to_16" => times!(unsafe { nvol::raw::nvol_f32_to_q15_batch(black_box(out), src, scales, size, 16) }),
                "convert_from_16" => times!(unsafe { nvol::raw::nvol_q15_to_f32_batch(black_box(out), src, scales, size, 16) }),
                _ => times!(unsafe { nvol::raw::nvol_max_abs_f32_batch(black_box(out), src, size, 16) }),
            }
        }
        "fwht16" => {
            let (out, src) = unsafe { (wo.add(wo.align_offset(64) + 3072), wi.add(wi.align_offset(64)) as *const u8) };         // aligned, as bench.c's
            times!(unsafe { nvol::raw::nvol_fwht16_f32(black_box(out), src, size) })
        }
        "json" => times!({
            jstate.fill(0);
            unsafe { nvol::raw::nvol_json_index_raw(jstate.as_mut_ptr(), black_box(jbuf.as_ptr()), size / 64, 0, jout.as_mut_ptr()) }
        }),
        "utf8" => times!(unsafe { nvol::raw::nvol_utf8_valid(black_box(jbuf.as_ptr()), size) }),
        "digits" => times!((0..size / 8).fold(0usize, |s, j| s.wrapping_add(
            unsafe { nvol::raw::nvol_parse_eight_digits(black_box(dbuf.as_ptr()).add(8 * j)) } as usize))),
        "copy_and_find" => times!((0..size / 32).fold(0usize, |s, j| s.wrapping_add(unsafe {
            nvol::raw::nvol_json_copy_and_find(black_box(jbuf.as_ptr()).add(32 * j), jout.as_mut_ptr().add(32 * j))
        } as usize))),
        _ => {
            eprintln!("unknown op {op}");
            std::process::exit(2);
        }
    }
    std::process::exit(if sink == 12345 { 1 } else { 0 });
}
