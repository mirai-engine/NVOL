// The generated Odin's simdjson kernels as C symbols, so that simdjson and the stage 1 and
// stage 2 benches link them in place of the C (harness/simdjson-e2e/nvol-lib.sh).
package nvol_simdjson_odin

import nv "nvol:odin"

@(export, link_name = "nvol_json_index_raw")
json_index_raw :: proc "c" (state: [^]u8, blocks: [^]u8, nblocks: uint, idx: uint, out: [^]u8) -> uint {
	return nv.nvol_json_index_raw(state, blocks, nblocks, idx, out)
}

@(export, link_name = "nvol_utf8_valid")
utf8_valid :: proc "c" (p: [^]u8, len: uint) -> uint {
	return nv.nvol_utf8_valid(p, len)
}

@(export, link_name = "nvol_is_eight_digits")
is_eight_digits :: proc "c" (p: [^]u8) -> u32 {
	return nv.nvol_is_eight_digits(p)
}

@(export, link_name = "nvol_parse_eight_digits")
parse_eight_digits :: proc "c" (p: [^]u8) -> u32 {
	return nv.nvol_parse_eight_digits(p)
}

@(export, link_name = "nvol_json_copy_and_find")
json_copy_and_find :: proc "c" (src: [^]u8, dst: [^]u8) -> u64 {
	return nv.nvol_json_copy_and_find(src, dst)
}

@(export, link_name = "nvol_test_set_avx2")
test_set_avx2 :: proc "c" (v: i32) {
	nv.nvol_test_set_avx2(int(v))
}
