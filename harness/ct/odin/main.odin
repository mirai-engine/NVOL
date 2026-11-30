// The ct functions of the generated Odin under valgrind (driver.c's cases), built by
// run-valgrind.sh with the generated package as the nvol collection and poison.c linked.
package ct

import "core:fmt"
import "core:os"
import nvol "nvol:odin"

foreign import poison "libpoison.a"
foreign poison {
	nvol_ct_secret :: proc "c" (p: rawptr, n: uint) ---
	nvol_ct_public :: proc "c" (p: rawptr, n: uint) ---
	nvol_ct_under_valgrind :: proc "c" () -> i32 ---
}

rs: u64 = 0x9E3779B97F4A7C15
rnd :: proc() -> u8 { rs ~= rs << 13; rs ~= rs >> 7; rs ~= rs << 17; return u8(rs) }

eq :: proc(a, b: []u8) -> u32 {
	n := uint(len(a))
	nvol_ct_secret(raw_data(a), n)
	nvol_ct_secret(raw_data(b), n)
	r := nvol.nvol_ct_eq(raw_data(a), raw_data(b), n)
	nvol_ct_public(&r, size_of(r))
	nvol_ct_public(raw_data(a), n)
	nvol_ct_public(raw_data(b), n)
	return r
}

main :: proc() {
	if nvol_ct_under_valgrind() == 0 {
		fmt.eprintln("not under valgrind: the check would prove nothing")
		os.exit(2)
	}
	failures := 0
	a, b: [1100]u8
	w: [1200]u8
	for n in ([]int{0, 1, 2, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 1024}) {
		for i in 0 ..< n { a[i] = rnd(); b[i] = a[i] }
		if eq(a[:n], b[:n]) != 1 { failures += 1; fmt.eprintln("FAIL ct_eq equal n=", n) }
		if n > 0 {
			for at in ([]int{0, n / 2, n - 1}) {
				bit := u8(1) << (rnd() & 7)
				b[at] ~= bit
				if eq(a[:n], b[:n]) != 0 { failures += 1; fmt.eprintln("FAIL ct_eq differ n=", n, "at=", at) }
				b[at] ~= bit
			}
		}
		for off in 0 ..< 3 {
			for i in 0 ..< len(w) { w[i] = rnd() | 1 }
			nvol_ct_secret(&w[8 + off], uint(n))
			nvol.nvol_wipe(raw_data(w[8 + off:]), uint(n))
			bad := 0
			for x, i in w {
				inside := i >= 8 + off && i < 8 + off + n
				if inside ? x != 0 : x == 0 { bad += 1 }
			}
			if bad != 0 { failures += 1; fmt.eprintln("FAIL wipe n=", n, "off=", off, ":", bad, "bytes wrong") }
		}
	}
	if failures != 0 { os.exit(1) }
	fmt.println("ct functions under valgrind: ok")
}
