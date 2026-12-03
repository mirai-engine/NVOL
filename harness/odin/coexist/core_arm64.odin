#+build arm64
package coexist

import "core:simd"
import "core:simd/arm"

// core:simd/arm's user of llvm.aarch64.neon.tbl1.v16i8
@(enable_target_feature = "neon")
core_side :: proc "c" () -> i32 {
	t: arm.uint8x16_t
	return i32(simd.extract(arm.vqtbl1q_u8(t, t), 0))
}
