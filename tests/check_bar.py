#!/usr/bin/env python3
"""Checks the distance bar patch (native/bar/bar.c) on real automotive-service.odex files.

  cc -O2 -Wall -Wextra -o lp-bar.host native/bar/bar.c
  python3 -I tests/check_bar.py ./lp-bar.host <automotive-service.odex>...

For each file: only two offsets and two checksums change inside it, every other method keeps its code and register map, a second
run leaves it alone, and the two new methods, run by a small interpreter from the patched file, send the right frames.
"""
import os
import struct
import subprocess
import sys
import tempfile
import zlib

CLS = 'Lcom/hkmc/micom/ClusterService$NaviCluster;'
u4 = lambda b, o: struct.unpack_from('<I', b, o)[0]
u2 = lambda b, o: struct.unpack_from('<H', b, o)[0]


def uleb(b, o):
    r = s = 0
    while True:
        x = b[o]
        o += 1
        r |= (x & 127) << s
        s += 7
        if x < 128:
            return r, o


class Odex:
    """The parts of an odex that Dalvik follows to a method: class def, method list, code, register maps."""

    def __init__(self, f):
        self.f = f
        self.dex = d = u4(f, 8)
        self.b = b = f[d:]
        tab = lambda at: u4(b, at)

        def string(i):
            _, o = uleb(b, u4(b, tab(0x3c) + 4 * i))
            return b[o:b.index(b'\0', o)].decode('utf8', 'replace')
        self.method = lambda i: string(u4(b, tab(0x5c) + 8 * i + 4))
        n = tab(0x60)
        self.ci = next(i for i in range(n) if string(u4(b, tab(0x44) + 4 * u4(b, tab(0x64) + 32 * i))) == CLS)
        self.defat = d + tab(0x64) + 32 * self.ci
        o = u4(f, self.defat + 24)
        c = []
        for _ in range(4):
            v, o = uleb(b, o)
            c.append(v)
        self.fields = []
        for _ in range(2 * (c[0] + c[1])):
            v, o = uleb(b, o)
            self.fields.append(v)
        self.methods = []
        for cnt in c[2:]:
            idx = 0
            for _ in range(cnt):
                v, o = uleb(b, o)
                idx += v
                flags, o = uleb(b, o)
                code, o = uleb(b, o)
                self.methods.append((idx, flags, code))
        o = u4(f, 24)
        while u4(f, o) != 0x524d4150:
            o += 8 + ((u4(f, o + 4) + 7) & ~7)
        self.pool = o + 8
        assert u4(f, self.pool) == n
        self.mapref = self.pool + 4 + 4 * self.ci
        o = self.pool + u4(f, self.mapref)
        assert o % 4 == 0 and u2(f, o) == len(self.methods)
        o += 4
        self.maps = []
        for _ in self.methods:
            fmt, w, cnt = f[o] & 127, f[o + 1], u2(f, o + 2)
            if fmt == 1:
                size = 1
            elif fmt in (2, 3):
                size = 4 + (fmt - 1 + w) * cnt
            else:
                assert fmt == 4, fmt
                dl, e = uleb(f, o + 4)
                size = e - o + dl
            self.maps.append(f[o:o + size])
            o += size

    def find(self, name):
        i, = [i for i, m in enumerate(self.methods) if self.method(m[0]) == name]
        return i


def run(ox, name, sign, turn):
    """Runs one of the two methods; returns the frames it sends as (function, bytes)."""
    b, code = ox.b, ox.methods[ox.find(name)][2]
    assert code % 4 == 0
    regs, ins, outs, tries = struct.unpack_from('<4H', b, code)
    size = u4(b, code + 12)
    c = struct.unpack_from('<%dH' % size, b, code + 16)
    this = {0x8: 'service', SIGN: sign, TURN: turn}
    v = [None] * regs
    v[regs - 1] = this
    sent, pc = [], 0
    s8 = lambda x: x - 256 if x > 127 else x
    s16 = lambda x: x - 65536 if x > 32767 else x
    for _ in range(200):
        assert 0 <= pc < size
        w = c[pc]
        op, aa, a, bb = w & 255, w >> 8, w >> 8 & 15, w >> 12
        if op == 0xf4:
            v[a] = v[bb][c[pc + 1]]
            pc += 2
        elif op == 0x12:
            v[a] = bb - 16 if bb > 7 else bb
            pc += 1
        elif op == 0x13:
            v[aa] = s16(c[pc + 1])
            pc += 2
        elif op == 0x48:
            i = v[c[pc + 1] >> 8]
            assert i >= 0
            v[aa] = s8(v[c[pc + 1] & 255][i])
            pc += 2
        elif op == 0x4f:
            v[c[pc + 1] & 255][v[c[pc + 1] >> 8]] = v[aa] & 255
            pc += 2
        elif op in (0xe1, 0xdd, 0xda):
            x, k = v[c[pc + 1] & 255], s8(c[pc + 1] >> 8)
            v[aa] = x >> k if op == 0xe1 else x & k if op == 0xdd else x * k
            pc += 2
        elif op == 0xb6:
            v[a] |= v[bb]
            pc += 1
        elif op in (0x38, 0x39):
            assert isinstance(v[aa], int)
            pc += s16(c[pc + 1]) if (v[aa] == 0) == (op == 0x38) else 2
        elif op in (0x32, 0x36, 0x37):
            x, y = v[a], v[bb]
            hit = x == y if op == 0x32 else x > y if op == 0x36 else x <= y
            pc += s16(c[pc + 1]) if hit else 2
        elif op == 0x71:
            assert bb == 3 <= outs and ox.method(c[pc + 1]) == SEND
            r = c[pc + 2]
            assert v[r & 15] == 'service' and r >> 12 == 0
            sent.append((v[r >> 4 & 15], bytes(v[r >> 8 & 15])))
            pc += 3
        elif op == 0x0e:
            return sent
        else:
            raise AssertionError('opcode %#x at %d' % (op, pc))
    raise AssertionError('does not end')


def behaviour(ox):
    def sgn(bar=0, **at):
        s = bytearray(16)
        s[9], s[14], s[8] = 50, 2, bar
        for k, x in at.items():
            s[int(k[1:])] = x
        return s

    def trn(level):
        t = bytearray(range(1, 9))
        t[7] = level << 4 | 5
        return t

    def check(name, s, t, bar, again=None):
        """bar: the sign frame's byte 8 afterwards; again: does the turn send the sign too."""
        was, turn = bytes(s), bytes(t)
        got = run(ox, name, s, t)
        sign = was[:8] + bytes([bar]) + was[9:]
        want = [(1, sign)] if again is None else [(4, turn)] + [(1, sign)] * again
        assert got == want and s == sign and t == turn, (name, was.hex(), turn.hex(), got)

    n = 0
    for level in range(16):
        up = level * 10 if level <= 10 else 0
        for bar in list(range(0, 101, 5)) + [255]:
            check('sendTBTTrapInfo', sgn(bar), trn(level), bar or up)
            signed = bar - 256 if bar > 127 else bar
            keep = level > 10 and signed > 90
            check('sendTBTInfo', sgn(bar), trn(level), bar if keep else up, not keep and signed != up)
            n += 2
    # A road warning in the frame, or no sign yet: the turn goes out alone.
    for at in ('_3', '_4', '_12', '_13'):
        for x in (1, 0x80, 0xff):
            check('sendTBTInfo', sgn(20, **{at: x}), trn(5), 20, False)
            n += 1
    check('sendTBTInfo', bytearray(16), trn(5), 0, False)
    # Either of the two bytes says that a sign was sent.
    check('sendTBTInfo', sgn(20, _14=0, _1=0x80), trn(5), 50, True)
    check('sendTBTInfo', sgn(20, _14=2, _1=0), trn(5), 50, True)
    # A drive: a sign without a bar, the turn nearing, the turn point, the end of the guidance.
    s, t, bars = sgn(), trn(15), []
    run(ox, 'sendTBTTrapInfo', s, t)
    for level in (9, 9, 8, 5, 1, 0, 9, 15):
        t[7] = level << 4
        bars.append([f[1][8] for f in run(ox, 'sendTBTInfo', s, t) if f[0] == 1])
        if level == 5:  # another app sends its sign
            s[8] = 0
            bars.append([f[1][8] for f in run(ox, 'sendTBTTrapInfo', s, t)])
    assert bars == [[90], [], [80], [50], [50], [10], [0], [90], [0]], bars
    return n + 3 + len(bars)


def main():
    global SIGN, TURN, SEND
    tool = os.path.abspath(sys.argv[1])
    for p in sys.argv[2:]:
        with tempfile.TemporaryDirectory() as tmp:
            out, two = os.path.join(tmp, 'out'), os.path.join(tmp, 'two')
            r = subprocess.run([tool, p, out], capture_output=True, text=True)
            assert r.returncode == 0, (p, r.stdout, r.stderr)
            r = subprocess.run([tool, out, two], capture_output=True, text=True)
            assert r.returncode == 10 and not os.path.exists(two), (p, r.returncode, r.stdout)
            old, new = open(p, 'rb').read(), open(out, 'rb').read()
        a, b = Odex(old), Odex(new)
        mine = [a.find('sendTBTTrapInfo'), a.find('sendTBTInfo')]
        # In the stock part only the two offsets and the two checksums change.
        blank = bytearray(new[:len(old)])
        assert u4(new, a.dex + 8) == zlib.adler32(new[a.dex + 12:a.dex + u4(new, 12)])
        assert u4(new, 36) == zlib.adler32(new[u4(new, 16):u4(new, 24) + u4(new, 28)])
        for at in (a.defat + 24, a.mapref, a.dex + 8, 36):
            blank[at:at + 4] = old[at:at + 4]
        assert blank == old and len(new) > len(old), p
        assert a.fields == b.fields and len(a.methods) == len(b.methods)
        for i, (x, y) in enumerate(zip(a.methods, b.methods)):
            if i in mine:
                assert x[:2] == y[:2] and y[2] + a.dex >= len(old) and b.maps[i] == b'\1'
            else:
                assert x == y and a.maps[i] == b.maps[i], (p, i)
        stock = [struct.unpack_from('<9H', a.b, a.methods[i][2] + 16) for i in mine]
        SIGN, TURN, SEND = stock[0][4], stock[1][4], a.method(stock[0][6])
        print('ok', p, '+%d bytes' % (len(new) - len(old)), behaviour(b), 'cases')


if __name__ == '__main__':
    main()
