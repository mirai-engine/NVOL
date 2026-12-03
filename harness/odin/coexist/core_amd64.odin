#+build amd64
package coexist

import "core:simd/x86"

// core:simd/x86's users of llvm.x86.pclmulqdq and llvm.x86.sse42.pcmpistri128
@(enable_target_feature = "pclmul,sse4.2")
core_side :: proc "c" () -> i32 {
	a: x86.__m128i
	c := x86._mm_clmulepi64_si128(a, a, 0)
	return x86._mm_cmpistri(c, a, 0x10)
}
