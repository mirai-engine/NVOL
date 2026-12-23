/* What parity.sh needs of `perf stat`, without perf: the user-mode instructions and core cycles
 * of a command, from its exec to its exit, threads included.
 *
 *     count COMMAND [ARGS...]          prints "instructions cycles"; the command's stdout is dropped
 *
 * Linux; perf_event_open must allow a user to count its own processes (perf_event_paranoid <= 2). */
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/perf_event.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

static int counter(pid_t pid, uint64_t config) {
    struct perf_event_attr a;
    memset(&a, 0, sizeof a);
    a.type = PERF_TYPE_HARDWARE;
    a.size = sizeof a;
    a.config = config;
    a.disabled = 1;
    a.enable_on_exec = 1;
    a.inherit = 1;
    a.exclude_kernel = 1;
    a.exclude_hv = 1;
    a.read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
    return (int)syscall(SYS_perf_event_open, &a, pid, -1, -1, 0);
}

int main(int argc, char **argv) {
    int go[2], status;
    if (argc < 2) { fprintf(stderr, "usage: count COMMAND [ARGS...]\n"); return 2; }
    if (pipe2(go, O_CLOEXEC)) { perror("pipe"); return 2; }
    pid_t pid = fork();
    if (pid < 0) { perror("fork"); return 2; }
    if (pid == 0) {                     /* the exec waits until the counters are on it */
        char c;
        close(go[1]);
        if (read(go[0], &c, 1) != 1) _exit(127);
        int null = open("/dev/null", O_WRONLY);
        if (null >= 0) dup2(null, 1);
        execvp(argv[1], argv + 1);
        perror(argv[1]);
        _exit(127);
    }
    int ins = counter(pid, PERF_COUNT_HW_INSTRUCTIONS), cyc = counter(pid, PERF_COUNT_HW_CPU_CYCLES);
    if (ins < 0 || cyc < 0) { perror("perf_event_open"); return 2; }      /* closes `go`: the child ends */
    if (write(go[1], "x", 1) != 1) return 2;
    if (waitpid(pid, &status, 0) != pid) return 2;
    if (!WIFEXITED(status) || WEXITSTATUS(status) > 1) {      /* 1: bench.c's "the sum was 12345" */
        fprintf(stderr, "count: %s failed\n", argv[1]);
        return 2;
    }
    uint64_t i[3], c[3];
    if (read(ins, i, sizeof i) != sizeof i || read(cyc, c, sizeof c) != sizeof c) return 2;
    if (i[1] != i[2] || c[1] != c[2]) { fprintf(stderr, "count: the counters were multiplexed\n"); return 2; }
    printf("%llu %llu\n", (unsigned long long)i[0], (unsigned long long)c[0]);
    return 0;
}
