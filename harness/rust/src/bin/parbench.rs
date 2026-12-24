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
//!
//!     parbench arrays        where the transforms' arrays lie within a page, as bench.c's
use nvol_harness::nvol;
use std::hint::black_box;

/// bench.c's block: the transforms' arrays at the same places of a page as there.
const WORK: usize = 1 << 19;
const OUT: usize = WORK + 3072;
#[repr(C, align(4096))]
struct Block([u8; 2 * WORK + 4096]);
static mut BLOCK: Block = Block([0; 2 * WORK + 4096]);

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let block = &raw mut BLOCK as *mut u8;
    let at = |offset: usize| unsafe { block.add(offset) };
    let (wi, wo) = (at(0), at(OUT));
    let (taps, reverse, walls) = (at((7 << 16) + 1024), at((7 << 16) + 2048), at((3 << 16) + 1024));
    let (coeffs, state) = (at(1024), at(OUT + (1 << 16) + 3584));
    let (mine, east, scales) = (at((1 << 16) + 1024), at((2 << 16) + 2048), at((1 << 16) + 2048));
    let gs7_at = |n: usize| at(4 * (2 * n + 8));
    let mollify27_at = |n: usize| at(4 * (4 * (n + 2) + 1));
    if a.len() == 2 && a[1] == "arrays" {
        let all = [wi, wo, taps, reverse, walls, coeffs, state, mine, east, scales,
                   gs7_at(16), gs7_at(64), gs7_at(256), mollify27_at(16), mollify27_at(32), mollify27_at(256)];
        println!("{}", all.map(|p| (p as usize % 4096).to_string()).join(" "));
        return;
    }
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
    unsafe {
        if op.starts_with("gs7") || op.starts_with("shallow") {         // ones
            for i in 0..WORK / 4 { (wi as *mut u32).add(i).write(0x3F80_0000) }
        }
        if op.starts_with("fft") {
            for i in 0..size as u32 { (reverse as *mut u32).add(i as usize).write(i.reverse_bits() >> (32 - size.trailing_zeros())) }
        }
        if op == "mollify27_walls" { walls.write_bytes(1, 256) }
    }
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
        "fft" => times!(unsafe { nvol::raw::nvol_fft_complex_batch(black_box(wi), size, 16, reverse, wo, 0) }),
        "fft_q15" => times!(unsafe { nvol::raw::nvol_fft_complex_batch_q15(black_box(wi), size, 16, reverse, wo, 0) }),
        "conv13" => times!(unsafe { nvol::raw::nvol_conv13_f32(black_box(wo), wi, taps, size, size) }),
        "conv13_q15" => times!(unsafe { nvol::raw::nvol_conv13_q15(black_box(wo), wi, taps, size, size) }),
        "cossin" if size <= 65536 && size % 4 == 0 => times!(unsafe { nvol::raw::nvol_cossin_turns(black_box(wo), wi, size) }),
        "gs7_relax" => times!(unsafe { let a = black_box(gs7_at(size));
            nvol::raw::nvol_gs7_relax_row_f32(wo, a, a.add(1 << 16), a.add(2 << 16), a.add(4 << 16), size, size, 2 * size, 1, size) }),
        "gs7_residual" => times!(unsafe { let a = black_box(gs7_at(size));
            nvol::raw::nvol_gs7_residual_row_f32(wo, a, a.add(3 << 16), a.add(1 << 16), a.add(2 << 16), a.add(4 << 16), size, size, 2 * size, 1, size) }),
        "gs7_apply" => times!(unsafe { let a = black_box(gs7_at(size));
            nvol::raw::nvol_gs7_apply_row_f32(wo, a, a.add(3 << 16), a.add(2 << 16), a.add(4 << 16), size, size, 2 * size, 1, size) }),
        "mollify27" | "mollify27_walls" => {
            let near_wall = if op == "mollify27" { wi } else { walls };
            times!(unsafe { let a = black_box(mollify27_at(size));
                nvol::raw::nvol_mollify27_row_f32(wo, a, a.add(1 << 17), near_wall, size + 2, 3 * (size + 2), size) })
        }
        "transpose" => times!(unsafe { nvol::raw::nvol_transpose_f32(wo, black_box(wi), size, 8) }),
        "transpose_back" => times!(unsafe { nvol::raw::nvol_transpose_f32(wo, black_box(wi), 8, size) }),
        "transpose_square" => times!(unsafe { nvol::raw::nvol_transpose_f32(wo, black_box(wi), size, size) }),
        "biquad8_3" | "biquad8_4" | "biquad8_5" => {
            let stages = (op.as_bytes()[8] - b'0') as usize;
            times!(unsafe { nvol::raw::nvol_biquad8_f32(black_box(wo), coeffs, state, stages, size) })
        }
        "rfft_split" => times!(unsafe { nvol::raw::nvol_rfft_split_batch(black_box(wo), wo, wi, size, 16) }),
        "rfft_merge" => times!(unsafe { nvol::raw::nvol_rfft_merge_batch(black_box(wo), wo, wi, size, 16) }),
        "shallow_slopes" | "shallow_deep" | "shallow_dry" => {
            let eps = if op == "shallow_dry" { 0x4000_0000 } else { 0x3F00_0000 };
            if op == "shallow_slopes" { times!(unsafe { nvol::raw::nvol_minmod_slopes_f32(black_box(wo), wi, mine, east, 0x3F80_0000, 0x3FA6_6666, size) }) }
            else { times!(unsafe { nvol::raw::nvol_shallow_velocity_f32(black_box(wo), wi, mine, eps, size) }) }
        }
        "convert_to" => times!(unsafe { nvol::raw::nvol_f32_to_q15(black_box(wo), wi, 0x3F80_0000, size) }),
        "convert_from" => times!(unsafe { nvol::raw::nvol_q15_to_f32(black_box(wo), wi, 0x3F80_0000, size) }),
        "convert_max" => times!(unsafe { nvol::raw::nvol_max_abs_f32(black_box(wo), wi, size) }),
        "convert_to_16" => times!(unsafe { nvol::raw::nvol_f32_to_q15_batch(black_box(wo), wi, scales, size, 16) }),
        "convert_from_16" => times!(unsafe { nvol::raw::nvol_q15_to_f32_batch(black_box(wo), wi, scales, size, 16) }),
        "convert_max_16" => times!(unsafe { nvol::raw::nvol_max_abs_f32_batch(black_box(wo), wi, size, 16) }),
        "fwht16" => times!(unsafe { nvol::raw::nvol_fwht16_f32(black_box(wo), wi, size) }),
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
