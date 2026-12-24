/* Linked into a simdjson built on NVOL: NVOL_PATH in the environment is given to NVOL's test
 * hook before main (2: SSE4.2 without AVX2, 0: SSSE3), so that a westmere run on a CPU with AVX2
 * takes NVOL's westmere-class kernels too. */
#include <stdlib.h>

void nvol_test_set_avx2(int v);

__attribute__((constructor)) static void nvol_path(void) {
    const char *p = getenv("NVOL_PATH");
    if (p && *p) nvol_test_set_avx2(atoi(p));
}
