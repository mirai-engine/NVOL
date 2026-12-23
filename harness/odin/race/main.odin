// Eight threads make the first call of two dispatched functions at the same time, the moment the
// package asks cpuid and stores each function it chose. Built with ThreadSanitizer, which reports a
// data race when a load or a store of those globals is not atomic. Run on Linux, with the test
// hook and without it:
//   sh harness/odin/race/run.sh
package race

import "core:fmt"
import "core:os"
import "core:sync"
import "core:thread"
import nvol "nvol:odin"

THREADS :: 8
start: sync.Barrier
hay: [4096]u8
found: [THREADS]int

main :: proc() {
	hay[4000] = 'x'
	sync.barrier_init(&start, THREADS)
	threads: [THREADS]^thread.Thread
	for &t, i in threads {
		t = thread.create_and_start_with_poly_data(i, proc(i: int) {
			sync.barrier_wait(&start)
			at, _ := nvol.memchr('x', hay[:])
			found[i] = at + nvol.count('x', hay[:])
		})
	}
	for t in threads { thread.join(t); thread.destroy(t) }
	for f in found { if f != 4001 { fmt.eprintln("FAIL", found); os.exit(1) } }
	fmt.println("first call from", THREADS, "threads: ok")
}
