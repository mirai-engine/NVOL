/* The only aarch64 code tests/test_asm.py and test_asm_fuzz.py need under QEMU: it loads the
 * libraries those tests build and calls their functions through the ABI trampoline
 * (tests/asm_abi_stub.py), on requests from a native Python (tests/a64_remote.py), so the
 * reference interpreter runs natively. Requests on stdin, answers on stdout, little-endian:
 *   'L' u32 n, path                          -> u32 library index
 *   'C' u32 library, u32 n, name, u32 regions, (u32 n, bytes)*, u32 args, (u32 kind, u32 a, u64 b)*
 *        kind 0: the value b; 1: region a + (i64)b; 2: a visitor that stops on call (i64)b
 *     -> u64 out[2], u64 base per region, u32 visits, (u64 at, u64 mask)*, the regions' bytes
 * Every error ends the process with a message on stderr (the test that asked fails). */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CTX ((void *)0x7E57C0DE0000)
enum { LIBS = 64, REGIONS = 16, ARGS = 12, VISITS = 1 << 16 };

typedef void (*abi_fn)(void *, const uint64_t *, uint64_t *);
typedef struct { int (*fn)(void *, const void *, uint64_t); void *ctx; } visitor;

static uint64_t visits[VISITS][2];
static uint32_t nvisits;

static void die(const char *what) { fprintf(stderr, "a64_runner: %s\n", what); exit(3); }
static void get(void *p, size_t n) { if (n && fread(p, 1, n, stdin) != n) die("short request"); }
static void put(const void *p, size_t n) { if (n && fwrite(p, 1, n, stdout) != n) die("cannot answer"); }
static uint32_t get32(void) { uint32_t v; get(&v, 4); return v; }

static int64_t stop_at;
static int visit(void *ctx, const void *at, uint64_t mask) {
    if (ctx != CTX) die("bad ctx: the kernel must pass the visitor's own");
    if (nvisits == VISITS) die("too many visitor calls");
    visits[nvisits][0] = (uint64_t)(uintptr_t)at;
    visits[nvisits][1] = mask;
    /* "stop" is any non-zero int: 0x100 has a zero low byte */
    return (int64_t)nvisits++ == stop_at ? 0x100 : 0;
}

static char *get_text(void) {
    uint32_t n = get32();
    char *s = malloc((size_t)n + 1);
    if (!s) die("no memory");
    get(s, n);
    s[n] = 0;
    return s;
}

int main(void) {
    static void *libs[LIBS];
    static abi_fn abi[LIBS];
    uint32_t nlibs = 0;
    int op;
    while ((op = getchar()) != EOF) {
        if (op == 'L') {
            char *path = get_text();
            if (nlibs == LIBS) die("too many libraries");
            if (!(libs[nlibs] = dlopen(path, RTLD_NOW | RTLD_LOCAL))) die(dlerror());
            if (!(abi[nlibs] = (abi_fn)(uintptr_t)dlsym(libs[nlibs], "abi_call"))) die("no abi_call");
            put(&nlibs, 4);
            nlibs++;
            free(path);
        } else if (op == 'C') {
            uint32_t lib = get32();
            if (lib >= nlibs) die("no such library");
            char *name = get_text();
            void *fn = dlsym(libs[lib], name);
            if (!fn) die("no such function");
            uint32_t nr = get32(), len[REGIONS];
            unsigned char *raw[REGIONS], *base[REGIONS];
            if (nr > REGIONS) die("too many regions");
            for (uint32_t k = 0; k < nr; k++) {
                len[k] = get32();
                if (!(raw[k] = calloc(1, (size_t)len[k] + 128))) die("no memory");
                base[k] = raw[k] + (-(uintptr_t)raw[k] & 63);
                get(base[k], len[k]);
            }
            uint32_t na = get32();
            uint64_t argv[ARGS] = {0}, out[2] = {0, 0};
            visitor v = {visit, CTX};
            if (na > ARGS) die("too many arguments");
            for (uint32_t k = 0; k < na; k++) {
                uint32_t kind = get32(), a = get32();
                uint64_t b;
                get(&b, 8);
                if (kind == 0) argv[k] = b;
                else if (kind == 1 && a < nr) argv[k] = (uint64_t)(uintptr_t)base[a] + b;
                else if (kind == 2) { stop_at = (int64_t)b; argv[k] = (uint64_t)(uintptr_t)&v; }
                else die("bad argument");
            }
            nvisits = 0;
            abi[lib](fn, argv, out);
            put(out, sizeof out);
            for (uint32_t k = 0; k < nr; k++) { uint64_t p = (uint64_t)(uintptr_t)base[k]; put(&p, 8); }
            put(&nvisits, 4);
            put(visits, (size_t)nvisits * 16);
            for (uint32_t k = 0; k < nr; k++) { put(base[k], len[k]); free(raw[k]); }
            free(name);
        } else die("bad request");
        if (fflush(stdout)) die("cannot answer");
    }
    return 0;
}
