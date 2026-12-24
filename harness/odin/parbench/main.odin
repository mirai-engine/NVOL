// Odin side of the parity benchmark (harness/parity): one operation of the NVOL Odin module,
// N times, with the same inputs as harness/asm/bench.c, for hardware counters.
//
//     parbench OP SIZE N PATH
//
// OP: memchr memrchr memchr2 memchr3 count count_parity first_non_ascii memmem memmem2
//     byteset byteset_not pair teddy; fft fft_q15 conv13 conv13_q15; gs7_relax gs7_residual gs7_apply cossin mollify27 mollify27_walls transpose transpose_back transpose_square biquad8_3 biquad8_4 biquad8_5 rfft_split rfft_merge shallow_slopes shallow_deep shallow_dry convert_to convert_from convert_max convert_to_16 convert_from_16 convert_max_16 fwht16; json utf8 digits copy_and_find (as in
//     bench.c)
// PATH: -1 autodetect, 0 SSE2/SSSE3, 1 AVX2 (the module's test hook, as in bench.c)
// Every call scans the whole buffer (nothing matches).
//     parbench arrays        where the transforms' arrays lie within a page, as bench.c's
package parbench

import "base:intrinsics"
import "core:fmt"
import "core:os"
import "core:strconv"
import "core:strings"
import nvol "nvol:odin"

buf: [(1 << 20) + 64]u8
spaces: [(1 << 20) + 64]u8
cls, ws: [nvol.BYTESET_CLASS_BYTES]u8
pair: [nvol.BYTESET_PAIR_BYTES]u8
// simdjson's operations (bench.c's REC, the same digits)
REC :: "{\"id\":12345678,\"name\":\"caf\xc3\xa9 \\\"q\\\"\",\"tags\":[\"a\",\"b\"],\"v\":[1.5,2.25,-3e8]}\n"
jbuf, dbuf: [(1 << 20) + 64]u8
jout: [4 * ((1 << 20) + 64)]u8
jstate: [nvol.JSON_STATE_BYTES]u8

// bench.c's block: the transforms' arrays at the same places of a page as there
WORK :: 1 << 19
OUT :: WORK + 3072
memory: [2 * WORK + 8192]u8

gs7_at :: proc(wi: [^]u8, n: int) -> [^]u8 { return wi[4 * (2 * n + 8):] }
mollify27_at :: proc(wi: [^]u8, n: int) -> [^]u8 { return wi[4 * (4 * (n + 2) + 1):] }

main :: proc() {
	block := ([^]u8)((uintptr(&memory[0]) + 4095) &~ 4095)
	wi, wo := block, block[OUT:]
	taps, reverse, walls := block[(7 << 16) + 1024:], block[(7 << 16) + 2048:], block[(3 << 16) + 1024:]
	coeffs, state := block[1024:], block[OUT + (1 << 16) + 3584:]
	mine, east, scales := block[(1 << 16) + 1024:], block[(2 << 16) + 2048:], block[(1 << 16) + 2048:]
	if len(os.args) == 2 && os.args[1] == "arrays" {
		all := [?][^]u8{wi, wo, taps, reverse, walls, coeffs, state, mine, east, scales,
			gs7_at(wi, 16), gs7_at(wi, 64), gs7_at(wi, 256), mollify27_at(wi, 16), mollify27_at(wi, 32), mollify27_at(wi, 256)}
		for p, i in all { fmt.printf("%d%s", uintptr(p) % 4096, i + 1 < len(all) ? " " : "\n") }
		return
	}
	if len(os.args) != 5 { os.exit(2) }
	op := os.args[1]
	size, ok1 := strconv.parse_int(os.args[2])
	n, ok2 := strconv.parse_int(os.args[3])
	path, ok3 := strconv.parse_int(os.args[4])
	if !(ok1 && ok2 && ok3) || size > 1 << 20 { os.exit(2) }
	nvol.nvol_test_set_avx2(path)
	for i in 0..<len(buf) { buf[i] = u8('a' + i % 8) }    // a..h
	for i in 0..<len(spaces) { spaces[i] = ' ' }
	rec := REC
	for i in 0..<len(jbuf) { jbuf[i] = rec[i % len(rec)] }
	for i in 0..<len(dbuf) { dbuf[i] = u8('0' + (i * 7 + i / 8) % 10) }
	nvol.nvol_byteset_init(raw_data(string("xyz0")), 4, &cls[0])
	nvol.nvol_byteset_init(raw_data(string(" \t\n\r")), 4, &ws[0])
	nvol.nvol_byteset_pair_init(raw_data(string("xy")), 2, raw_data(string("q")), 1, 0, 1, &pair[0])
	fin := nvol.memmem_finder(transmute([]u8)string("needle12"))
	fin2 := nvol.memmem_finder(transmute([]u8)string("zq"))           // ugrep's -c zq
	ted, ok := nvol.teddy_build({"foo", "bar", "quux", "zebra", "xylo", "jump", "wizard", "yoyo"})
	if !ok { os.exit(3) }
	h := buf[:size]
	p, e := raw_data(h), ([^]u8)(&buf[size])
	sp, se := ([^]u8)(&spaces[0]), ([^]u8)(&spaces[size])
	fft, conv := strings.has_prefix(op, "fft") || strings.has_prefix(op, "rfft"), strings.has_prefix(op, "conv13") || strings.has_prefix(op, "gs7") || strings.has_prefix(op, "mollify27") || strings.has_prefix(op, "transpose") || strings.has_prefix(op, "biquad8") || strings.has_prefix(op, "shallow") || strings.has_prefix(op, "convert") || op == "fwht16"
	if fft && !(size >= 2 && size <= 1024 && size & (size - 1) == 0) { os.exit(2) }
	if op == "cossin" && !(size <= 65536 && size % 4 == 0) { os.exit(2) }
	if conv && !(size >= 16 && size <= 256 && size % 16 == 0) { os.exit(2) }
	if strings.has_prefix(op, "fft") {
		for i in 0 ..< size {
			b, r := 1, size >> 1
			for r > 0 { if i & b != 0 { ([^]u32)(reverse)[i] |= u32(r) }; b <<= 1; r >>= 1 }
		}
	}
	if strings.has_prefix(op, "gs7") || strings.has_prefix(op, "shallow") { for i in 0..<WORK / 4 { ([^]u32)(wi)[i] = 0x3F80_0000 } }       // ones, as bench.c's
	if op == "mollify27_walls" { for i in 0..<256 { walls[i] = 1 } }
	at, z := gs7_at(wi, size), uint(size)
	sink := 0
	switch op {
	case "memchr":          for _ in 0..<n { i, _ := nvol.memchr('z', h); sink += i }
	case "memrchr":         for _ in 0..<n { i, _ := nvol.memrchr('z', h); sink += i }
	case "memchr2":         for _ in 0..<n { i, _ := nvol.memchr2('y', 'z', h); sink += i }
	case "memchr3":         for _ in 0..<n { i, _ := nvol.memchr3('x', 'y', 'z', h); sink += i }
	case "count":           for _ in 0..<n { sink += nvol.count('a', h) }
	case "count_parity":    for _ in 0..<n { sink += nvol.count_parity('a', h) }
	case "first_non_ascii": for _ in 0..<n { i, _ := nvol.first_non_ascii(h); sink += i }
	case "memmem":          for _ in 0..<n { i, _ := nvol.memmem_find(&fin, h); sink += i }
	case "memmem2":         for _ in 0..<n { i, _ := nvol.memmem_find(&fin2, h); sink += i }
	case "byteset":         for _ in 0..<n { sink += int(uintptr(nvol.nvol_find_byteset_raw(&cls[0], p, e))) }
	case "byteset_not":     for _ in 0..<n { sink += int(uintptr(nvol.nvol_find_not_byteset_raw(&ws[0], sp, se))) }
	case "pair":            for _ in 0..<n { sink += int(uintptr(nvol.nvol_find_byteset_pair_raw(&pair[0], p, e))) }
	case "teddy":           for _ in 0..<n { m, _ := nvol.teddy_find(&ted, h); sink += m.start }
	case "fft":             for _ in 0..<n { sink += int(nvol.nvol_fft_complex_batch(wi, uint(size), 16, reverse, wo, 0)) }
	case "fft_q15":         for _ in 0..<n { sink += int(nvol.nvol_fft_complex_batch_q15(wi, uint(size), 16, reverse, wo, 0)) }
	case "conv13":          for _ in 0..<n { sink += int(nvol.nvol_conv13_f32(wo, wi, taps, uint(size), uint(size))) }
	case "conv13_q15":      for _ in 0..<n { sink += int(nvol.nvol_conv13_q15(wo, wi, taps, uint(size), uint(size))) }
	case "cossin":          for _ in 0..<n { sink += int(nvol.nvol_cossin_turns(wo, wi, uint(size))) }
	case "gs7_relax":       for _ in 0..<n { sink += int(nvol.nvol_gs7_relax_row_f32(wo, at, at[1 << 16:], at[2 << 16:], at[4 << 16:], z, z, 2 * z, 1, z)) }
	case "gs7_residual":    for _ in 0..<n { sink += int(nvol.nvol_gs7_residual_row_f32(wo, at, at[3 << 16:], at[1 << 16:], at[2 << 16:], at[4 << 16:], z, z, 2 * z, 1, z)) }
	case "gs7_apply":       for _ in 0..<n { sink += int(nvol.nvol_gs7_apply_row_f32(wo, at, at[3 << 16:], at[2 << 16:], at[4 << 16:], z, z, 2 * z, 1, z)) }
	case "mollify27", "mollify27_walls":
		mid, near_wall := mollify27_at(wi, size), op == "mollify27" ? wi : walls
		for _ in 0..<n { sink += int(nvol.nvol_mollify27_row_f32(wo, mid, mid[1 << 17:], near_wall, z + 2, 3 * (z + 2), z)) }
	case "transpose":        for _ in 0..<n { sink += int(nvol.nvol_transpose_f32(wo, wi, z, 8)) }
	case "transpose_back":   for _ in 0..<n { sink += int(nvol.nvol_transpose_f32(wo, wi, 8, z)) }
	case "transpose_square": for _ in 0..<n { sink += int(nvol.nvol_transpose_f32(wo, wi, z, z)) }
	case "biquad8_3", "biquad8_4", "biquad8_5":
		for _ in 0..<n { sink += int(nvol.nvol_biquad8_f32(wo, coeffs, state, uint(op[8] - '0'), z)) }
	case "rfft_split":      for _ in 0..<n { sink += int(nvol.nvol_rfft_split_batch(wo, wo, wi, z, 16)) }
	case "rfft_merge":      for _ in 0..<n { sink += int(nvol.nvol_rfft_merge_batch(wo, wo, wi, z, 16)) }
	case "shallow_slopes", "shallow_deep", "shallow_dry":
		eps := u32(op == "shallow_dry" ? 0x4000_0000 : 0x3F00_0000)
		if op == "shallow_slopes" { for _ in 0..<n { sink += int(nvol.nvol_minmod_slopes_f32(wo, wi, mine, east, 0x3F80_0000, 0x3FA6_6666, z)) } }
		else { for _ in 0..<n { sink += int(nvol.nvol_shallow_velocity_f32(wo, wi, mine, eps, z)) } }
	case "convert_to":      for _ in 0..<n { sink += int(nvol.nvol_f32_to_q15(wo, wi, 0x3F80_0000, z)) }
	case "convert_from":    for _ in 0..<n { sink += int(nvol.nvol_q15_to_f32(wo, wi, 0x3F80_0000, z)) }
	case "convert_max":     for _ in 0..<n { sink += int(nvol.nvol_max_abs_f32(wo, wi, z)) }
	case "convert_to_16":   for _ in 0..<n { sink += int(nvol.nvol_f32_to_q15_batch(wo, wi, scales, z, 16)) }
	case "convert_from_16": for _ in 0..<n { sink += int(nvol.nvol_q15_to_f32_batch(wo, wi, scales, z, 16)) }
	case "convert_max_16":  for _ in 0..<n { sink += int(nvol.nvol_max_abs_f32_batch(wo, wi, z, 16)) }
	case "fwht16":          for _ in 0..<n { sink += int(nvol.nvol_fwht16_f32(wo, wi, z)) }
	case "json":
		for _ in 0..<n {
			jstate = {}
			sink += int(nvol.nvol_json_index_raw(&jstate[0], &jbuf[0], uint(size / 64), 0, &jout[0]))
		}
	case "utf8":            for _ in 0..<n { sink += int(nvol.nvol_utf8_valid(&jbuf[0], uint(size))) }
	case "digits":
		for _ in 0..<n { for j in 0..<size / 8 { sink += int(nvol.nvol_parse_eight_digits(&dbuf[8 * j])) } }
	case "copy_and_find":
		for _ in 0..<n { for j in 0..<size / 32 { sink += int(nvol.nvol_json_copy_and_find(&jbuf[32 * j], &jout[32 * j])) } }
	case:                   os.exit(2)
	}
	// the result is used, so no call is dropped
	intrinsics.volatile_store(&sink, sink)
	os.exit(sink == 12345 ? 1 : 0)
}
