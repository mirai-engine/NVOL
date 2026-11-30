// The ct functions of the generated Rust under valgrind (driver.c's cases): built by
// run-valgrind.sh with rustc, the generated module included by path, poison.c linked.
#[path = "nvol.rs"]
mod nvol;
use nvol::raw::{nvol_ct_eq, nvol_wipe};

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
    if failures != 0 { std::process::exit(1); }
    println!("ct functions under valgrind: ok");
}
