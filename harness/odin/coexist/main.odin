// The generated Odin package in one program with core:simd and core:crypto, as an
// application links it (the Portmaster port: AES-GCM pulls in llvm.x86.pclmulqdq through
// core:simd/x86). Odin refuses a program that declares one foreign procedure twice with
// different types, so `odin check` of this package fails when an NVOL intrinsic declaration
// drifts from core's. Checked with -vet, as such applications build, for every target the
// generated package has a `when` branch for (core_side: core_amd64.odin, core_arm64.odin):
//   odin check harness/odin/coexist -collection:nvol=generated -vet -target:windows_amd64
//   (and linux_amd64, linux_arm64, darwin_arm64; harness/verify.sh's odin step runs all four)
package coexist

import "core:crypto/aes"
import "core:crypto/chacha20poly1305"
import nvol "nvol:odin"

main :: proc() {
	key: [32]u8
	nonce: [12]u8
	tag: [16]u8
	m: [64]u8
	c: [64]u8
	nvol.nvol_chacha20_poly1305_ietf_encrypt(&c[0], &tag[0], &m[0], len(m), nil, 0, &nonce[0], &key[0])

	gcm: aes.Context_GCM
	aes.init_gcm(&gcm, key[:])
	aes.seal_gcm(&gcm, c[:], tag[:], nonce[:], nil, m[:])

	chapo: chacha20poly1305.Context
	chacha20poly1305.init(&chapo, key[:])
	chacha20poly1305.seal(&chapo, c[:], tag[:], nonce[:], nil, m[:])

	_ = core_side()
}
