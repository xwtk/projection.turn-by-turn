/* LivePatch exec tool: the cluster's distance bar follows the turn.
 *
 *   lp-bar <in> <out>    0 written, 10 left as it is (patched already, or another firmware's code: the reason is
 *                        printed and the rest of the package still installs), 1 a file error
 *
 * The cluster draws the bar from byte 8 of the last sign frame, whoever sent it, not from the turn frame. In
 * automotive-service.odex's ClusterService$NaviCluster this replaces the two methods that send those frames:
 *   sendTBTTrapInfo  a sign sent without a bar gets the bar of the current turn
 *   sendTBTInfo      after the turn frame, the last sign goes out again if the turn's bar differs from the sign's
 *
 * Nothing else changes. The new code and copies of the class's method list and register maps go at the end of the file,
 * and the two offsets to those are pointed there. The odex keeps its header, dependencies and dex signature, so Android
 * loads it without another dexopt. The two methods get no register map: the collector then scans their frame
 * conservatively (Dalvik's kRegMapFormatNone).
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CLASS "Lcom/hkmc/micom/ClusterService$NaviCluster;"
#define ROOM 65536 /* the class's method list, its maps and the code; checked before use */

static uint8_t *f;          /* the odex */
static uint32_t len, dex, dexlen, end; /* its size, where the dex starts, the dex's size, where the next append goes */

static __attribute__((noreturn)) void no(const char *why) {
    printf("lp-bar: %s, left as it is\n", why);
    exit(10);
}
static __attribute__((noreturn)) void die(const char *why) {
    printf("lp-bar: %s\n", why);
    exit(1);
}

static void need(uint32_t at, uint32_t n) {
    if (at > len || n > len - at) no("the file is cut short or not the expected odex");
}
static uint32_t u4(uint32_t at) { uint32_t v; need(at, 4); memcpy(&v, f + at, 4); return v; }
static uint16_t u2(uint32_t at) { uint16_t v; need(at, 2); memcpy(&v, f + at, 2); return v; }
static uint32_t in_dex(uint32_t off) { if (off >= len - dex) no("an offset is outside the file"); return dex + off; }

static uint32_t uleb(uint32_t *at) {
    uint32_t v = 0;
    int s;
    for (s = 0; s < 35; s += 7) {
        need(*at, 1);
        v |= (uint32_t)(f[*at] & 127) << s;
        if (f[(*at)++] < 128) return v;
    }
    no("a bad number in the method list");
}

static void put(const void *p, uint32_t n) { memcpy(f + end, p, n); end += n; }
static void put_uleb(uint32_t v) {
    do { f[end++] = (uint8_t)((v & 127) | (v > 127 ? 128 : 0)); v >>= 7; } while (v);
}
static void align4(void) { while (end & 3) f[end++] = 0; }
static void set4(uint32_t at, uint32_t v) { need(at, 4); memcpy(f + at, &v, 4); }

static uint32_t adler32(uint32_t at, uint32_t to) {
    uint32_t a = 1, b = 0;
    for (; at < to; at++) { a = (a + f[at]) % 65521; b = (b + a) % 65521; }
    return b << 16 | a;
}

static int string_is(uint32_t idx, const char *s) {
    uint32_t at;
    if (idx >= u4(dex + 0x38)) no("a bad string index");
    at = in_dex(u4(in_dex(u4(dex + 0x3c)) + 4 * idx));
    uleb(&at);
    need(at, strlen(s) + 1);
    return !strcmp((char *)f + at, s);
}
static int type_is(uint32_t idx, const char *s) {
    if (idx >= u4(dex + 0x40)) no("a bad type index");
    return string_is(u4(in_dex(u4(dex + 0x44)) + 4 * idx), s);
}
static int method_is(uint32_t idx, const char *s) {
    if (idx >= u4(dex + 0x58)) no("a bad method index");
    return string_is(u4(in_dex(u4(dex + 0x5c)) + 8 * idx + 4), s);
}

/* The bytes of one register map (dalvik/vm/analysis/RegisterMap.cpp). */
static uint32_t map_size(uint32_t at) {
    uint32_t fmt, n, w, p;
    need(at, 4);
    fmt = f[at] & 0x7f;
    if (fmt == 1) return 1;
    w = f[at + 1];
    n = f[at + 2] | f[at + 3] << 8;
    if (fmt == 2) return 4 + (1 + w) * n;
    if (fmt == 3) return 4 + (2 + w) * n;
    if (fmt != 4) no("an unknown register map");
    p = at + 4;
    n = uleb(&p);
    return p - at + n;
}

/* Stock: iget-object-quick v0, v3, this$0; const/4 v1, #fn; iget-object-quick v2, v3, buffer;
 * invoke-static {v0, v1, v2} sendPacket; return-void. Fills in the two field offsets and the method. */
static void stock_send(uint32_t code, int fn, uint16_t *self, uint16_t *buf, uint16_t *send) {
    uint32_t i = code + 16;
    if (u2(code) != 4 || u2(code + 2) != 1 || u2(code + 4) != 3 || u2(code + 6) != 0 || u4(code + 12) != 9 ||
        u2(i) != 0x30f4 || u2(i + 4) != (fn << 12 | 0x112) || u2(i + 6) != 0x32f4 || u2(i + 10) != 0x3071 ||
        u2(i + 14) != 0x0210 || u2(i + 16) != 0x000e)
        no("the code that sends the frames is different on this firmware");
    *self = u2(i + 2);
    *buf = u2(i + 8);
    *send = u2(i + 12);
}

int main(int argc, char **argv) {
    FILE *h;
    long size;
    uint32_t i, k, n, at, opt, deps, def = 0, cls = 0, data, start, code[2] = {0, 0}, pos[2] = {0, 0}, cnt[4], pool = 0, maps, mapat;
    uint32_t newdata, newmaps, newcode[2];
    uint16_t self, self2, sign, turn, send, send2;

    if (argc != 3) die("usage: lp-bar <in> <out>");
    h = fopen(argv[1], "rb");
    if (!h || fseek(h, 0, SEEK_END) || (size = ftell(h)) < 0) die("cannot read the file");
    if (size < 0x100 || size > 64 << 20) no("not an odex");
    rewind(h);
    len = (uint32_t)size;
    f = calloc(1, len + ROOM);
    if (!f || fread(f, 1, len, h) != len) die("cannot read the file");
    fclose(h);

    if (memcmp(f, "dey\n036", 8)) no("not an odex");
    dex = u4(8);
    dexlen = u4(12);
    opt = u4(24);
    deps = u4(16);
    need(dex, 0x70);
    need(dex, dexlen);
    need(opt, u4(28));
    if (deps > opt || dexlen < 0x70 || memcmp(f + dex, "dex\n", 4) || (dex & 3)) no("not an odex");

    n = u4(dex + 0x60);
    for (i = 0; i < n && !def; i++) {
        at = in_dex(u4(dex + 0x64)) + 32 * i;
        if (type_is(u4(at), CLASS)) { def = at; cls = i; }
    }
    if (!def) no("no NaviCluster class on this firmware");
    data = u4(def + 24);
    if (data >= dexlen) no("already patched"); /* its method list is ours, past the stock dex */

    at = start = in_dex(data);
    for (i = 0; i < 4; i++) cnt[i] = uleb(&at);
    if (cnt[0] + cnt[1] > 4096 || cnt[2] + cnt[3] > 4096) no("a bad method list");
    for (i = 0; i < 2 * (cnt[0] + cnt[1]); i++) uleb(&at);
    for (i = k = 0; i < cnt[2] + cnt[3]; i++) {
        uint32_t o, hit;
        if (i == cnt[2]) k = 0;
        k += uleb(&at);
        uleb(&at);
        o = uleb(&at);
        hit = method_is(k, "sendTBTTrapInfo") ? 0 : method_is(k, "sendTBTInfo") ? 1 : 2;
        if (hit == 2) continue;
        if (code[hit] || !o) no("the methods that send the frames are not as expected");
        code[hit] = o;
        pos[hit] = i;
    }
    if (!code[0] || !code[1]) no("no method that sends the frames");
    stock_send(in_dex(code[0]), 1, &self, &sign, &send);
    stock_send(in_dex(code[1]), 4, &self2, &turn, &send2);
    if (self != self2 || send != send2 || sign == turn) no("the code that sends the frames is different on this firmware");

    for (i = opt; u4(i) != 0x41454e44; i += 8 + ((u4(i + 4) + 7) & ~7u)) { /* AEND */
        if (u4(i) == 0x524d4150) pool = i + 8;                            /* RMAP */
        need(i, 8);
        need(i + 8, u4(i + 4));
    }
    if (!pool || u4(pool) != n) no("no register maps");
    maps = pool + u4(pool + 4 + 4 * cls);
    if (u2(maps) != cnt[2] + cnt[3]) no("the register maps do not match the methods");
    for (mapat = maps + 4, i = 0; i < cnt[2] + cnt[3]; i++) mapat += map_size(mapat);
    need(maps, mapat - maps);
    if ((uint64_t)(at - start) + (mapat - maps) + 4 * (cnt[2] + cnt[3]) + 512 > ROOM) no("the class is too big");

    {
        /* v3 the sign frame, v4 the turn frame, v5 this. Turn byte 7's high half is the bar's level, 0..10; above: none. */
        const uint16_t trap[] = {
            0x53f4, sign,           /* 00 iget-object-quick v3, v5, sign */
            0x0013, 8,              /* 02 const/16 v0, 8 */
            0x0148, 0x0003,         /* 04 aget-byte v1, v3, v0 */
            0x0139, 25 - 6,         /* 06 if-nez v1, 25: the sender has a bar of its own */
            0x54f4, turn,           /* 08 iget-object-quick v4, v5, turn */
            0x7112,                 /* 10 const/4 v1, 7 */
            0x0148, 0x0104,         /* 11 aget-byte v1, v4, v1 */
            0x01e1, 0x0401,         /* 13 shr-int/lit8 v1, v1, 4 */
            0x01dd, 0x0f01,         /* 15 and-int/lit8 v1, v1, 15 */
            0x0213, 10,             /* 17 const/16 v2, 10 */
            0x2136, 25 - 19,        /* 19 if-gt v1, v2, 25: no turn */
            0x01da, 0x0a01,         /* 21 mul-int/lit8 v1, v1, 10 */
            0x014f, 0x0003,         /* 23 aput-byte v1, v3, v0 */
            0x50f4, self,           /* 25 iget-object-quick v0, v5, this$0 */
            0x1112,                 /* 27 const/4 v1, 1 */
            0x3071, send, 0x0310,   /* 28 invoke-static {v0, v1, v3} sendPacket */
            0x000e,                 /* 31 return-void */
        };
        const uint16_t info[] = {
            0x50f4, self,           /* 00 iget-object-quick v0, v5, this$0 */
            0x4112,                 /* 02 const/4 v1, 4 */
            0x54f4, turn,           /* 03 iget-object-quick v4, v5, turn */
            0x3071, send, 0x0410,   /* 05 invoke-static {v0, v1, v4} sendPacket */
            0x7112,                 /* 08 const/4 v1, 7 */
            0x0148, 0x0104,         /* 09 aget-byte v1, v4, v1 */
            0x01e1, 0x0401,         /* 11 shr-int/lit8 v1, v1, 4 */
            0x01dd, 0x0f01,         /* 13 and-int/lit8 v1, v1, 15 */
            0x53f4, sign,           /* 15 iget-object-quick v3, v5, sign */
            0x0013, 8,              /* 17 const/16 v0, 8 */
            0x0248, 0x0003,         /* 19 aget-byte v2, v3, v0 */
            0x0413, 10,             /* 21 const/16 v4, 10 */
            0x4137, 30 - 23,        /* 23 if-le v1, v4, 30 */
            0x0112,                 /* 25 const/4 v1, 0: no turn, so the bar goes, */
            0x0413, 90,             /* 26 const/16 v4, 90 */
            0x4236, 71 - 28,        /* 28 if-gt v2, v4, 71: unless it is above what a turn sets */
            0x01da, 0x0a01,         /* 30 mul-int/lit8 v1, v1, 10 */
            0x2132, 71 - 32,        /* 32 if-eq v1, v2, 71: the sign shows it already */
            0x1412,                 /* 34 const/4 v4, 1 */
            0x0248, 0x0403,         /* 35 aget-byte v2, v3, v4 */
            0x0413, 14,             /* 37 const/16 v4, 14 */
            0x0448, 0x0403,         /* 39 aget-byte v4, v3, v4 */
            0x42b6,                 /* 41 or-int/2addr v2, v4 */
            0x0238, 71 - 42,        /* 42 if-eqz v2, 71: no sign has been sent yet */
            0x3412,                 /* 44 const/4 v4, 3 */
            0x0248, 0x0403,         /* 45 aget-byte v2, v3, v4 */
            0x4412,                 /* 47 const/4 v4, 4 */
            0x0448, 0x0403,         /* 48 aget-byte v4, v3, v4 */
            0x42b6,                 /* 50 or-int/2addr v2, v4 */
            0x0413, 12,             /* 51 const/16 v4, 12 */
            0x0448, 0x0403,         /* 53 aget-byte v4, v3, v4 */
            0x42b6,                 /* 55 or-int/2addr v2, v4 */
            0x0413, 13,             /* 56 const/16 v4, 13 */
            0x0448, 0x0403,         /* 58 aget-byte v4, v3, v4 */
            0x42b6,                 /* 60 or-int/2addr v2, v4 */
            0x0239, 71 - 61,        /* 61 if-nez v2, 71: a road warning, not to be raised twice */
            0x014f, 0x0003,         /* 63 aput-byte v1, v3, v0 */
            0x50f4, self,           /* 65 iget-object-quick v0, v5, this$0 */
            0x1112,                 /* 67 const/4 v1, 1 */
            0x3071, send, 0x0310,   /* 68 invoke-static {v0, v1, v3} sendPacket */
            0x000e,                 /* 71 return-void */
        };
        const uint16_t *body[2] = {trap, info};
        const uint32_t units[2] = {sizeof(trap) / 2, sizeof(info) / 2};

        end = len;
        for (i = 0; i < 2; i++) {
            const uint16_t regs[4] = {6, 1, 3, 0};  /* registers, ins, outs, tries */
            const uint32_t head[2] = {0, units[i]}; /* no debug info, size */
            align4();
            newcode[i] = end - dex;
            put(regs, sizeof(regs));
            put(head, sizeof(head));
            put(body[i], 2 * units[i]);
        }
    }

    newdata = end - dex; /* the same list, with the two code offsets changed */
    at = start;
    for (i = 0; i < 4 + 2 * (cnt[0] + cnt[1]); i++) uleb(&at);
    put(f + start, at - start);
    for (i = 0; i < cnt[2] + cnt[3]; i++) {
        put_uleb(uleb(&at));
        put_uleb(uleb(&at));
        k = uleb(&at);
        put_uleb(i == pos[0] ? newcode[0] : i == pos[1] ? newcode[1] : k);
    }

    align4();
    newmaps = end - pool;
    put(f + maps, 4);
    for (at = maps + 4, i = 0; i < cnt[2] + cnt[3]; i++) {
        n = map_size(at);
        if (i == pos[0] || i == pos[1]) f[end++] = 1; /* kRegMapFormatNone */
        else put(f + at, n);
        at += n;
    }
    align4();

    set4(def + 24, newdata);
    set4(pool + 4 + 4 * cls, newmaps);
    set4(dex + 8, adler32(dex + 12, dex + dexlen)); /* neither is checked when the car loads the file; kept right */
    set4(36, adler32(deps, opt + u4(28)));

    h = fopen(argv[2], "wb");
    if (!h || fwrite(f, 1, end, h) != end || fclose(h)) {
        remove(argv[2]);
        die("cannot write the output (disk full?)");
    }
    printf("lp-bar: the distance bar follows the turn\n");
    return 0;
}
