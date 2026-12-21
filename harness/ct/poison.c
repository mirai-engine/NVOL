/* valgrind memcheck's client requests for the drivers of run-valgrind.sh (ctgrind's method):
 * a secret is marked undefined, so memcheck reports every branch and address computed from it
 * (a conditional move only makes its result undefined); a result is marked defined again
 * before the driver checks it.
 * Plain C so the Rust and Odin drivers link it too. */
#include <stddef.h>
#include <valgrind/memcheck.h>

void nvol_ct_secret(const void *p, size_t n) { (void)VALGRIND_MAKE_MEM_UNDEFINED(p, n); }
void nvol_ct_public(const void *p, size_t n) { (void)VALGRIND_MAKE_MEM_DEFINED(p, n); }
int nvol_ct_under_valgrind(void) { return RUNNING_ON_VALGRIND; }
