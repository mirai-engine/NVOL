// simdjson end to end, the same program built against the stock library and against the patched
// one (setup.sh):
//
//   e2e dump IMPL FILE...            one line per file: the error, or a hash of the document
//                                    written back by the DOM and by On-Demand, and of parse_many
//   e2e fuzz IMPL SEED N FILE...     the same over N cases per file: made documents (half of the
//                                    cases, valid), and mutations of them and of the file (bytes
//                                    changed, removed, repeated, the end cut, not UTF-8)
//   e2e count IMPL N MODE FILE       N passes, for hardware counters. MODE: dom (parse to the
//                                    tape), ondemand (every value read once), validate (UTF-8)
//
// IMPL: haswell, westmere, arm64 or fallback. check.sh compares the lines of the two builds.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "simdjson.h"

using namespace simdjson;

static uint64_t hash(uint64_t h, const void *p, size_t n) {
    const uint8_t *b = static_cast<const uint8_t *>(p);
    for (size_t i = 0; i < n; i++) h = (h ^ b[i]) * 1099511628211ull;
    return h;
}
static uint64_t hash(uint64_t h, uint64_t v) { return hash(h, &v, sizeof v); }

static bool walk(ondemand::value v, uint64_t &h);
static bool scalar(ondemand::value v, ondemand::json_type t, uint64_t &h) {
    switch (t) {
    case ondemand::json_type::number: {
        ondemand::number n;
        if (v.get_number().get(n)) return false;
        double d = n.as_double();
        h = hash(h, &d, sizeof d);
        return true;
    }
    case ondemand::json_type::string: {
        std::string_view s;
        if (v.get_string().get(s)) return false;
        h = hash(h, s.data(), s.size());
        return true;
    }
    case ondemand::json_type::boolean: {
        bool b;
        if (v.get_bool().get(b)) return false;
        h = hash(h, b);
        return true;
    }
    default: {
        bool b;
        if (v.is_null().get(b)) return false;
        h = hash(h, 2 + b);
        return true;
    }
    }
}
static bool walk(ondemand::value v, uint64_t &h) {
    ondemand::json_type t;
    if (v.type().get(t)) return false;
    if (t == ondemand::json_type::object) {
        ondemand::object o;
        if (v.get_object().get(o)) return false;
        for (auto field : o) {
            std::string_view k;
            if (field.unescaped_key().get(k)) return false;
            h = hash(h, k.data(), k.size());
            ondemand::value x;
            if (field.value().get(x) || !walk(x, h)) return false;
        }
        return true;
    }
    if (t == ondemand::json_type::array) {
        ondemand::array a;
        if (v.get_array().get(a)) return false;
        for (auto e : a) {
            ondemand::value x;
            if (e.get(x) || !walk(x, h)) return false;
        }
        return true;
    }
    return scalar(v, t, h);
}

static uint64_t run_dom(dom::parser &p, const padded_string &s, bool write) {
    dom::element e;
    error_code err = p.parse(s).get(e);
    if (err) return 1000 + err;
    if (!write) return 1;
    std::string out = simdjson::minify(e);
    return hash(14695981039346656037ull, out.data(), out.size());
}
static uint64_t run_ondemand(ondemand::parser &p, const padded_string &s) {
    ondemand::document d;
    error_code err = p.iterate(s).get(d);
    if (err) return 1000 + err;
    ondemand::value v;
    uint64_t h = 14695981039346656037ull;
    if ((err = d.get_value().get(v))) return 2000 + err;     // (a scalar document)
    return walk(v, h) ? h : 3000;
}
// the streaming modes of stage 1: a small batch leaves documents cut between batches
static uint64_t run_many(dom::parser &p, const padded_string &s, size_t batch) {
    dom::document_stream docs;
    error_code err = p.parse_many(s, batch).get(docs);
    if (err) return 1000 + err;
    uint64_t h = 14695981039346656037ull, n = 0;
    for (auto d : docs) {
        dom::element e;
        err = d.get(e);
        h = hash(h, err);
        if (!err) { std::string out = simdjson::minify(e); h = hash(h, out.data(), out.size()); }
        if (++n > 2000) break;
    }
    return hash(h, docs.truncated_bytes());
}
static uint64_t all(dom::parser &p, ondemand::parser &q, const std::string &doc) {
    padded_string s(doc);
    uint64_t h = hash(0, run_dom(p, s, true));
    h = hash(h, run_ondemand(q, s));
    h = hash(h, validate_utf8(doc.data(), doc.size()));
    h = hash(h, run_many(p, s, 1000000));
    // two copies with a batch the size of one and a bit
    padded_string twice(doc + "\n" + doc);
    return hash(h, run_many(p, twice, doc.size() + doc.size() / 3 + 64));
}

static std::string read(const char *path) {
    std::FILE *f = std::fopen(path, "rb");
    if (!f) { std::perror(path); std::exit(2); }
    std::string s;
    char b[65536];
    for (size_t n; (n = std::fread(b, 1, sizeof b, f)) > 0;) s.append(b, n);
    std::fclose(f);
    return s;
}

static uint64_t rng;
static uint64_t rnd(uint64_t n) {
    rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
    return rng % n;
}
static std::string mutate(const std::string &doc, size_t limit) {
    static const char MARKS[] = "\"\\{}[]:, \n\t\r0123456789.-eEtfn\x01\x1f";
    size_t len = 1 + rnd(doc.size() < limit ? doc.size() : limit);
    size_t at = rnd(doc.size() - len + 1);
    std::string s = rnd(3) ? doc.substr(at, len) : doc.substr(0, len);
    for (uint64_t k = rnd(4); k > 0 && !s.empty(); k--) {
        size_t i = rnd(s.size());
        switch (rnd(6)) {
        case 0: s[i] = MARKS[rnd(sizeof MARKS - 1)]; break;
        case 1: s[i] = char(rnd(256)); break;
        case 2: s.erase(i, 1 + rnd(70)); break;
        case 3: s.insert(i, s.substr(i, 1 + rnd(130))); break;
        case 4: s.insert(i, 1 + rnd(130), '\\'); break;
        default: s.insert(i, 1 + rnd(200), ' '); break;
        }
    }
    return s;
}

// a random valid document: escapes, runs of backslashes, 2 to 4 byte UTF-8, numbers of every
// shape (long digit runs too), nesting, and white space that moves it all across the 64-byte blocks
static void make(std::string &s, int depth) {
    static const char *const PIECES[] = {"a", "key", "\\\"", "\\\\", "\\n", "\\u00e9", "\\ud83d\\ude00", "\xc3\xa9",
        "\xe2\x82\xac", "\xf0\x9f\x98\x80", "{[:,]}", "        ", "0123456789012345", "/", "\\/", "\x7f"};
    static const char *const NUMS[] = {"0", "-1", "12345678", "1234567890123456", "18446744073709551615",
        "0.1", "3.14159265358979323846", "-2.5e-8", "1e22", "123456789.87654321", "1.7976931348623157e308", "4.9e-324"};
    if (!rnd(3)) s.append(rnd(4) ? rnd(9) : rnd(140), rnd(4) ? ' ' : '\n');
    uint64_t k = rnd(depth > 0 ? 8 : 5);
    if (k < 2) {
        s += '"';
        for (uint64_t i = rnd(6) ? rnd(7) : rnd(90); i > 0; i--) s += PIECES[rnd(sizeof PIECES / sizeof *PIECES)];
        s += '"';
    } else if (k == 2) s += NUMS[rnd(sizeof NUMS / sizeof *NUMS)];
    else if (k == 3) s += std::to_string(int64_t(rnd(~0ull)) >> rnd(63));
    else if (k == 4) s += rnd(3) == 0 ? "null" : rnd(2) ? "true" : "false";
    else {
        bool object = k == 5 || k == 6;
        s += object ? '{' : '[';
        for (uint64_t i = rnd(9); i > 0; i--) {
            if (object) { s += '"'; s += PIECES[rnd(6)]; s += rnd(2) ? "\": " : "\":"; }
            make(s, depth - 1);
            if (i > 1) s += rnd(3) ? "," : " ,  ";
        }
        s += object ? '}' : ']';
    }
}

int main(int argc, char **argv) {
    if (argc < 4) { std::fputs("usage: see the head of e2e.cpp\n", stderr); return 2; }
    const auto *impl = get_available_implementations()[argv[2]];
    if (!impl || !impl->supported_by_runtime_system()) { std::fprintf(stderr, "no %s here\n", argv[2]); return 2; }
    get_active_implementation() = impl;
    dom::parser p;
    ondemand::parser q;
    if (!std::strcmp(argv[1], "dump")) {
        for (int i = 3; i < argc; i++) {
            const char *name = std::strrchr(argv[i], '/');
            std::string doc = read(argv[i]);
            padded_string s(doc);
            std::printf("%s dom %016llx all %016llx\n", name ? name + 1 : argv[i],
                        (unsigned long long)run_dom(p, s, true), (unsigned long long)all(p, q, doc));
        }
        return 0;
    }
    if (!std::strcmp(argv[1], "fuzz") && argc >= 6) {
        uint64_t seed = std::strtoull(argv[3], nullptr, 10), n = std::strtoull(argv[4], nullptr, 10);
        size_t ok = 0, bad = 0;
        for (int i = 5; i < argc; i++) {
            const char *name = std::strrchr(argv[i], '/');
            std::string doc = read(argv[i]);
            if (doc.empty()) continue;
            uint64_t h = 0;
            for (uint64_t k = 0; k < n; k++) {
                rng = (seed * 1000003 + k) * 0x9E3779B97F4A7C15ull | 1;
                std::string m;                  // a piece of the file, or a made document, whole or not
                if (rnd(4) == 0) m = mutate(doc, 4096);
                else { make(m, 5); if (rnd(3) == 0) m = mutate(m, m.size()); }
                if (rnd(8) == 0) {              // whole blocks, the last byte opening a code point
                    m.resize((m.size() / 64 + 1) * 64, ' ');
                    m.back() = "\xc3\xe2\xf0"[rnd(3)];
                }
                h = hash(h, all(p, q, m));
                dom::element e;
                (p.parse(padded_string(m)).get(e) ? bad : ok)++;
                // a line per block of cases: a difference is narrowed down without a rerun
                if (k % 500 == 499 || k + 1 == n)
                    std::printf("%s %llu %016llx\n", name ? name + 1 : argv[i], (unsigned long long)k + 1, (unsigned long long)h);
            }
        }
        std::fprintf(stderr, "%zu valid, %zu with an error\n", ok, bad);
        return 0;
    }
    if (!std::strcmp(argv[1], "count") && argc == 6) {
        size_t n = std::strtoull(argv[3], nullptr, 10);
        padded_string s(read(argv[5]));
        uint64_t sink = run_dom(p, s, false);           // the first pass allocates
        if (!std::strcmp(argv[4], "dom")) for (size_t i = 0; i < n; i++) sink += run_dom(p, s, false);
        else if (!std::strcmp(argv[4], "ondemand")) for (size_t i = 0; i < n; i++) sink += run_ondemand(q, s);
        else if (!std::strcmp(argv[4], "validate")) for (size_t i = 0; i < n; i++) sink += validate_utf8(s.data(), s.size());
        else return 2;
        return sink == 42;
    }
    return 2;
}
