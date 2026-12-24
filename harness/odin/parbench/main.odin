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
package parbench

import "base:intrinsics"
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

// the transforms: bench.c's zeros and bit reversal
work_in, work_out: [1 << 16]u64
taps: [13 * 13 / 2 + 1]u64
reverse: [1024]u32

main :: proc() {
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
	if fft {
		for i in 0 ..< size {
			b, r := 1, size >> 1
			for r > 0 { if i & b != 0 { reverse[i] |= u32(r) }; b <<= 1; r >>= 1 }
		}
	}
	wi, wo := ([^]u8)(&work_in[0]), ([^]u8)(&work_out[0])
	tp, rp := ([^]u8)(&taps[0]), ([^]u8)(&reverse[0])
	if strings.has_prefix(op, "gs7") || strings.has_prefix(op, "shallow") { for i in 0..<len(work_in) { work_in[i] = 0x3F80_0000_3F80_0000 } }       // ones, as bench.c's
	at, z := ([^]u8)(&wi[4 * (2 * size + 8)]), uint(size)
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
	case "fft":             for _ in 0..<n { sink += int(nvol.nvol_fft_complex_batch(wi, uint(size), 16, rp, wo, 0)) }
	case "fft_q15":         for _ in 0..<n { sink += int(nvol.nvol_fft_complex_batch_q15(wi, uint(size), 16, rp, wo, 0)) }
	case "conv13":          for _ in 0..<n { sink += int(nvol.nvol_conv13_f32(wo, wi, tp, uint(size), uint(size))) }
	case "conv13_q15":      for _ in 0..<n { sink += int(nvol.nvol_conv13_q15(wo, wi, tp, uint(size), uint(size))) }
	case "cossin":          for _ in 0..<n { sink += int(nvol.nvol_cossin_turns(wo, wi, uint(size))) }
	case "gs7_relax":       for _ in 0..<n { sink += int(nvol.nvol_gs7_relax_row_f32(wo, at, at[1 << 16:], at[2 << 16:], at[4 << 16:], z, z, 2 * z, 1, z)) }
	case "gs7_residual":    for _ in 0..<n { sink += int(nvol.nvol_gs7_residual_row_f32(wo, at, at[3 << 16:], at[1 << 16:], at[2 << 16:], at[4 << 16:], z, z, 2 * z, 1, z)) }
	case "gs7_apply":       for _ in 0..<n { sink += int(nvol.nvol_gs7_apply_row_f32(wo, at, at[3 << 16:], at[2 << 16:], at[4 << 16:], z, z, 2 * z, 1, z)) }
	case "mollify27", "mollify27_walls":
		mid := ([^]u8)(&wi[4 * (4 * (size + 2) + 1)])
		near_wall := op == "mollify27" ? wi : p
		for _ in 0..<n { sink += int(nvol.nvol_mollify27_row_f32(wo, mid, mid[1 << 17:], near_wall, z + 2, 3 * (z + 2), z)) }
	case "transpose":        for _ in 0..<n { sink += int(nvol.nvol_transpose_f32(wo, wi, z, 8)) }
	case "transpose_back":   for _ in 0..<n { sink += int(nvol.nvol_transpose_f32(wo, wi, 8, z)) }
	case "transpose_square": for _ in 0..<n { sink += int(nvol.nvol_transpose_f32(wo, wi, z, z)) }
	case "biquad8_3", "biquad8_4", "biquad8_5":
		x, coeffs := ([^]u8)((uintptr(wo) + 63) &~ 63), ([^]u8)((uintptr(wi) + 63) &~ 63)          // aligned, as bench.c's
		for _ in 0..<n { sink += int(nvol.nvol_biquad8_f32(x, coeffs[1024:], x[1 << 16 + 2560:], uint(op[8] - '0'), z)) }
	case "rfft_split", "rfft_merge":
		x, post := ([^]u8)((uintptr(wo) + 63) &~ 63), ([^]u8)((uintptr(wi) + 63) &~ 63)            // aligned, as bench.c's
		if op == "rfft_split" { for _ in 0..<n { sink += int(nvol.nvol_rfft_split_batch(x, x, post, z, 16)) } }
		else { for _ in 0..<n { sink += int(nvol.nvol_rfft_merge_batch(x, x, post, z, 16)) } }
	case "shallow_slopes", "shallow_deep", "shallow_dry":
		// aligned, and no two at one offset in a page, as bench.c's
		out, a := ([^]u8)((uintptr(wo) + 63) &~ 63)[3072:], ([^]u8)((uintptr(wi) + 63) &~ 63)
		b, c, eps := a[1 << 16 + 1024:], a[2 << 16 + 2048:], u32(op == "shallow_dry" ? 0x4000_0000 : 0x3F00_0000)
		if op == "shallow_slopes" { for _ in 0..<n { sink += int(nvol.nvol_minmod_slopes_f32(out, a, b, c, 0x3F80_0000, 0x3FA6_6666, z)) } }
		else { for _ in 0..<n { sink += int(nvol.nvol_shallow_velocity_f32(out, a, b, eps, z)) } }
	case "convert_to", "convert_from", "convert_max", "convert_to_16", "convert_from_16", "convert_max_16":
		// aligned, and no two at one offset in a page, as bench.c's
		out, src := ([^]u8)((uintptr(wo) + 63) &~ 63)[3072:], ([^]u8)((uintptr(wi) + 63) &~ 63)
		scales := src[1 << 16 + 2048:]
		switch op {
		case "convert_to":      for _ in 0..<n { sink += int(nvol.nvol_f32_to_q15(out, src, 0x3F80_0000, z)) }
		case "convert_from":    for _ in 0..<n { sink += int(nvol.nvol_q15_to_f32(out, src, 0x3F80_0000, z)) }
		case "convert_max":     for _ in 0..<n { sink += int(nvol.nvol_max_abs_f32(out, src, z)) }
		case "convert_to_16":   for _ in 0..<n { sink += int(nvol.nvol_f32_to_q15_batch(out, src, scales, z, 16)) }
		case "convert_from_16": for _ in 0..<n { sink += int(nvol.nvol_q15_to_f32_batch(out, src, scales, z, 16)) }
		case "convert_max_16":  for _ in 0..<n { sink += int(nvol.nvol_max_abs_f32_batch(out, src, z, 16)) }
		}
	case "fwht16":
		out, src := ([^]u8)((uintptr(wo) + 63) &~ 63)[3072:], ([^]u8)((uintptr(wi) + 63) &~ 63)          // aligned, as bench.c's
		for _ in 0..<n { sink += int(nvol.nvol_fwht16_f32(out, src, z)) }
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
