#!/usr/bin/env python3
"""Execute shipped lane instructions, optionally including LOCAL vendor callers.

CI (no firmware needed): python3 tests/check_lanes.py
Required local integration after composing the candidate with host Porter:
    python3 tests/check_lanes.py --ported <composed-smali-root>
Regression control: run the same --ported command against the previous candidate
output. Its real c -> a -> sendHudBlank path ends blank instead of populated.
Do not commit the composed smali, vendor fixtures or generated binaries.

The local mode executes u.c dispatch, the c parser/getters, u.a rendering,
nS/clearRoute/sendHud/sendHudBlank/clearHudExtras, session cleanup and repush.
It does not substitute their ordering or skip sendTrip; external cluster/ArHud
calls are recorded, logging and Java containers are modeled, and semaphores run
single-threaded. Fixtures select maneuver type 11 (HUD blank), no distance and
no remaining time, not every renderer branch. Lane data
may precede the first route in a live session without submitting a lane frame.
After route/reset cleanup, packets are rejected until an active update reopens
the cache. This is not a Dalvik verifier, native receiver, phone-data
or vehicle integration test.
Unknown instructions/calls fail closed; --ported never falls back to the delta.
"""
import argparse
import ast
import re
import struct
from pathlib import Path
from check_turn_map import added_method

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / 'files/porter/delta/HKMC_DiPO.delta').read_text(encoding='utf-8')
U = 'Lcom/daudio/app/dipo/e/u;'
C = 'Lcom/daudio/app/dipo/e/c;'
V = 'Lcom/daudio/app/dipo/e/v;'
NAV = 'Ak:Lcom/hkmc/cluster/NavigationCluster;'
ROUTES = 'Al:Ljava/util/LinkedHashMap;'
TURNS = 'Am:Ljava/util/LinkedHashMap;'
CACHE = 'sLaneMap:Ljava/util/HashMap;'
NOTE = 'noteLanes(Lcom/daudio/app/dipo/e/c;)V'
APPLY = 'applyLanes(Ljava/lang/Object;)V'
DISPATCH = 'c(Ljava/lang/Object;)V'
BLANK = [-15] + [0] * 80


class Machine:
    def __init__(self, ported=None, *, active_route=False):
        self.ported = ported
        self.methods = {}
        self.navi = {'__class__': U, 'mSess:Z': int(active_route), 'mNavOn:Z': int(active_route),
                     'mHudType:I': 0x46, NAV: object(), ROUTES: {}, TURNS: {},
                     'E:Lcom/daudio/app/dipo/i/e;': object(),
                     'Ai:Ljava/util/concurrent/Semaphore;': object(),
                     'Aj:Ljava/util/concurrent/Semaphore;': object()}
        self.state = {'sNavi:' + U: self.navi, CACHE: {}, 'sLaneOn:Z': 0,
                      'sLaneCur:I': 0, 'sLaneSent:[B': 0, 'sLaneClosed:Z': 0,
                      'LOG_TAG:Ljava/lang/String;': 'DiPO'}
        source = TEXT if ported is None else (ported / (U[1:-1] + '.smali')).read_text(encoding='utf-8')
        initial = re.search(r'^\.field private static sLaneCur:I(?: = (-?0x[\da-f]+))?$', source, re.M)
        assert initial, 'missing composed lane-index field'
        self.state['sLaneCur:I'] = int(initial[1], 0) if initial[1] else 0
        self.frames, self.logs, self.events = [], [], []
        self.enabled, self.native = 1, 0
        self.service = object()

    def method(self, owner, signature):
        key = (owner, signature)
        if key not in self.methods:
            if self.ported is None:
                assert owner == U, 'local firmware required for ' + owner
                lines = added_method(TEXT, signature)
                assert lines, 'missing/count-invalid added method: ' + signature
                self.methods[key] = lines
            else:
                path = self.ported / (owner[1:-1] + '.smali')
                text = path.read_text(encoding='utf-8')
                for match in re.finditer(r'^\.method[^\n]*\n.*?^\.end method', text, re.M | re.S):
                    lines = match.group().splitlines()
                    self.methods[(owner, lines[0].split()[-1])] = lines
                assert key in self.methods, 'missing composed method: ' + owner + '->' + signature
        return self.methods[key]

    def invoke(self, target, args):
        owner, method = target.split('->')
        if owner in (U, C, V):
            if self.ported is None and owner == C and method == 'a(' + C + ')I':
                return args[0]['aR:I']
            return self.run(method, *args, owner=owner)
        if owner == 'Lepp/Gate;' and method == 'tbt()Z':
            return self.enabled
        if owner == 'Lcom/daudio/app/dipo/service/DipoService;':
            if method.startswith('bC('): return self.service
            if method == 'eE()Z': return self.native
        if owner == 'Ljava/lang/Integer;':
            if method.startswith('toHexString('): return format(args[0], 'x')
            if method.startswith(('valueOf(', 'intValue(')): return args[0]
        if owner == 'Ljava/util/Arrays;':
            if method.startswith('equals'): return args[0] == args[1]
            if method.startswith('toString'): return str(args[0])
            if method.startswith('copyOf'): return args[0][:args[1]]
        if owner == 'Landroid/util/Log;':
            self.logs.append(tuple(args))
            return 0
        if owner == 'Lcom/daudio/app/dipo/a/a;' and method in (
                'i(Ljava/lang/String;Ljava/lang/String;)V',
                'e(Ljava/lang/String;Ljava/lang/String;)V'):
            return 0  # OEM diagnostic logging, not EPP-LANE diagnostics.
        if owner == 'Lcom/hkmc/cluster/NavigationCluster;' and method in (
                'updateLaneInfo([B)V', 'updateTPTurnListNew([B)V',
                'updateTBTSubInfo2C(IIIIIIIII)V', 'responseNaviAliveStatus(Z)V',
                'updateOperationStatus(I)V',
                'updateTPCrossroadName(Lcom/hkmc/cluster/NavigationCluster$CrossroadName;)V',
                'updateTPFlexibleDestinationName(Lcom/hkmc/cluster/NavigationCluster$DestinationName;)V'):
            if method == 'updateLaneInfo([B)V':
                self.frames.append(args[1].copy())
            self.events.append((method, args[1:]))
            return 0
        if owner == 'Lepp/ArHud;' and method in (
                'remember(I[IIZ)V',
                'update(Lcom/hkmc/cluster/NavigationCluster;IIFFIIIII)V',
                'subInfo(Lcom/hkmc/cluster/NavigationCluster;FIIIIIIFII)V'):
            self.events.append((method, args))
            return 0
        if owner == 'Ljava/util/concurrent/Semaphore;' and method in ('acquire()V', 'release()V'):
            return 0
        if method == '<init>()V' and (owner == 'Ljava/lang/Object;' or owner.startswith('Lcom/hkmc/cluster/NavigationCluster$')):
            return 0
        obj, *rest = args
        if owner in ('Ljava/util/HashMap;', 'Ljava/util/LinkedHashMap;'):
            if method == '<init>()V': return 0
            if method.startswith('get('): return obj.get(rest[0], 0)
            if method.startswith('put('): obj[rest[0]] = rest[1]; return 0
            if method.startswith('clear('): obj.clear(); return 0
            if method.startswith('size('): return len(obj)
            if method.startswith('keySet('): return list(obj)
        if owner == 'Ljava/util/Set;' and method.startswith('iterator('):
            return {'items': obj, 'index': 0}
        if owner == 'Ljava/util/Iterator;':
            if method.startswith('hasNext('): return obj['index'] < len(obj['items'])
            if method.startswith('next('):
                value = obj['items'][obj['index']]
                obj['index'] += 1
                return value
        if owner == 'Ljava/lang/StringBuilder;':
            if method == '<init>()V': obj['text'] = ''; return 0
            if method.startswith('append('): obj['text'] += str(rest[0]); return obj
            if method.startswith('toString('): return obj['text']
        if owner == 'Ljava/lang/String;' and method == 'length()I': return len(obj)
        if method == 'getItemGroup()Lcom/tcc/iap2/Iap2NotiMsg$Iap2ObjGroup;': return obj['group']
        if method == 'getItemCnt()I': return len(obj)
        if method == 'getItemObjCount()I': return len(obj.get('ints', obj.get('groups', [])))
        if method.startswith('getObjItem('): return obj[rest[0]]
        fields = {'getItemId()I': 'id', 'getItemParamType()I': 'type',
                  'getItemIntArray()[I': 'ints',
                  'getItemGroupArray()[Lcom/tcc/iap2/Iap2NotiMsg$Iap2ObjGroup;': 'groups'}
        if method in fields: return obj.get(fields[method], 0)
        raise AssertionError('unmodelled call: ' + target)

    def run(self, signature, *args, owner=U):
        lines = self.method(owner, signature)
        self.events.append(('enter', owner + '->' + signature))
        params = re.findall(r'\[*L[^;]+;|\[*[ZBCSIFJD]', signature.split('(', 1)[1].split(')')[0])
        words = sum(2 if p in ('J', 'D') else 1 for p in params)
        words += 'static' not in lines[0].split()
        assert len(args) == words, 'argument word count: ' + signature
        directive = next(x.strip().split() for x in lines if x.strip().startswith(('.registers', '.locals')))
        count = int(directive[1]) + (words if directive[0] == '.locals' else 0)
        code, tables = [], {}
        table, base = None, 0
        for raw in lines:
            line = raw.strip().split(' #', 1)[0]
            if line.startswith(('.packed-switch', '.sparse-switch')):
                table = {}
                tables[code[-1]] = table
                base = int(line.split()[1], 0) if line.startswith('.packed-switch') else 0
            elif line.startswith(('.end packed-switch', '.end sparse-switch')):
                table = None
            elif table is not None:
                if ' -> ' in line:
                    value, label = line.split(' -> ')
                    table[int(value, 0)] = label
                elif line.startswith(':'):
                    table[base] = line
                    base += 1
            elif line and not line.startswith(('.', '#')):
                code.append(line)
        labels = {x: i for i, x in enumerate(code) if x.startswith(':')}
        regs = [0] * count

        def reg(name):
            index = int(name[1:]) + (count - words if name.startswith('p') else 0)
            assert 0 <= index < count, 'register out of bounds: ' + signature + ' ' + name
            return index

        def get(name): return regs[reg(name)]
        def put(name, value): regs[reg(name)] = value
        def number(value): return int(value.rstrip('Ll'), 0)
        def floating(value):
            return value if isinstance(value, float) else struct.unpack('!f', struct.pack('!I', value & 0xffffffff))[0]
        for i, value in enumerate(args): put('p' + str(i), value)
        pc, last = 0, 0
        for _ in range(20000):
            line = code[pc]; pc += 1
            if line.startswith(':'): continue
            op, _, rest = line.partition(' ')
            a = [x.strip() for x in rest.split(',')]
            if op.startswith('invoke-'):
                registers, target = rest.split('}, ')
                registers = registers[1:]
                if ' .. ' in registers:
                    first, end = registers.split(' .. ')
                    callargs = regs[reg(first):reg(end) + 1]
                else:
                    callargs = [get(x.strip()) for x in registers.split(',') if x.strip()]
                last = self.invoke(target, callargs)
            elif op.startswith('move-result'): put(a[0], last)
            elif op.startswith('move'): put(a[0], get(a[1]))
            elif op.startswith('const-string'): put(a[0], ast.literal_eval(rest.split(',', 1)[1].strip()))
            elif op.startswith('const'): put(a[0], number(a[1]))
            elif op.startswith('sget'): put(a[0], self.state.get(a[1].split('->')[1], 0))
            elif op.startswith('sput'): self.state[a[1].split('->')[1]] = get(a[0])
            elif op.startswith('iget'): put(a[0], get(a[1]).get(a[2].split('->')[1], 0))
            elif op.startswith('iput'): get(a[1])[a[2].split('->')[1]] = get(a[0])
            elif op == 'new-instance':
                put(a[0], {} if a[1] in ('Ljava/util/HashMap;', 'Ljava/util/LinkedHashMap;') else {'__class__': a[1]})
            elif op == 'instance-of': put(a[0], isinstance(get(a[1]), dict) and get(a[1]).get('__class__') == a[2])
            elif op == 'new-array': put(a[0], [0] * get(a[1]))
            elif op == 'array-length': put(a[0], len(get(a[1])))
            elif op.startswith(('aget', 'aput')):
                array, index = get(a[1]), get(a[2])
                assert 0 <= index < len(array), 'array out of bounds: ' + line
                if op.startswith('aget'): put(a[0], array[index])
                else:
                    value = get(a[0])
                    array[index] = (value + 128) % 256 - 128 if op == 'aput-byte' else value
            elif op == 'int-to-byte': put(a[0], (get(a[1]) + 128) % 256 - 128)
            elif op == 'neg-int': put(a[0], -get(a[1]))
            elif op.startswith('add-int/lit'): put(a[0], get(a[1]) + number(a[2]))
            elif op == 'add-int/2addr': put(a[0], get(a[0]) + get(a[1]))
            elif op.startswith('mul-int/lit'): put(a[0], get(a[1]) * number(a[2]))
            elif op == 'cmp-long':
                x, y = get(a[1]), get(a[2])
                put(a[0], (x > y) - (x < y))
            elif op in ('cmpg-float', 'cmpl-float'):
                x, y = floating(get(a[1])), floating(get(a[2]))
                put(a[0], (x > y) - (x < y))
            elif op in ('packed-switch', 'sparse-switch'):
                target = tables[a[1]].get(get(a[0]))
                if target is not None: pc = labels[target]
            elif op.startswith('goto'): pc = labels[a[0]]
            elif op.startswith('if-'):
                kind = op[3:]; x = get(a[0]); y = 0 if kind.endswith('z') else get(a[1])
                kind = kind.removesuffix('z')
                if kind == 'eq': take = x == y
                elif kind == 'ne': take = x != y
                elif kind == 'lt': take = x < y
                elif kind == 'le': take = x <= y
                elif kind == 'gt': take = x > y
                elif kind == 'ge': take = x >= y
                else: raise AssertionError(op)
                if take: pc = labels[a[-1]]
            elif op in ('check-cast', 'monitor-enter', 'monitor-exit', 'nop'): pass
            elif op == 'return-void': return 0
            elif op.startswith('return'): return get(a[0])
            else: raise AssertionError('unmodelled instruction in ' + signature + ': ' + line)
        raise AssertionError('instruction limit: ' + signature)


def item(index, values, kind=5): return {'id': index, 'type': kind, 'ints': values}
def lane(status, angles): return [item(1, [status]), item(2, angles)]
def message(index, lanes):
    return {'group': [item(1, [index]), {'id': 2, 'type': 13, 'groups': lanes}]}
def state(active, index, route=1):
    return {'__class__': C, 'aR:I': route, 'bi:Z': active, 'bg:I': index}


def tx(m): return [value for tag, value in m.logs if tag == 'EPP-LANE-tx']
def rx(m): return [ast.literal_eval(value) for tag, value in m.logs if tag == 'EPP-LANE-rx']
def states(m): return [ast.literal_eval(value) for tag, value in m.logs if tag == 'EPP-LANE-state']


def payload_checks(ported=None):
    for enabled in (0, 1):
        m = Machine(ported)
        m.enabled = enabled
        m.run('clearLanes()V')
        m.run('clearLanes()V')
        assert not m.logs and not m.frames, 'virgin cleanup must not report a lane transition'
    blank = BLANK
    lanes = [lane(2, [-90, 180]), lane(0, [0]), lane(0, [0, 90])]
    expected = blank.copy()
    expected[1] = 3
    expected[3:6] = [2, 1, 1]
    expected[19:28] = [7, 5, 0, 1, 0, 0, 1, 3, 0]
    for receive_first in (False, True):
        m = Machine(ported, active_route=True)
        operations = [(APPLY, message(4, lanes)), (NOTE, state(1, 4))]
        for method, value in operations if receive_first else operations[::-1]:
            m.run(method, value)
        assert m.frames[-1] == expected, 'lane geometry/highlight or ordering lost'
        assert rx(m) == [[4, 3]], 'RX must report index and lane count'
        assert states(m) == [[1, 4, int(receive_first)]], 'state must report cached frames, not lanes'
        logs = m.logs.copy()
        m.run(NOTE, state(1, 4))
        assert m.frames[-1] == expected and m.logs == logs, 'repeat must send without log spam'
        m.run(NOTE, state(1, 5))
        assert m.frames[-1] == blank, 'unknown index must clear previous junction'
        assert states(m)[-1] == [1, 5, 1], 'active state cache count'
        m.run(APPLY, message(5, [lane(1, [90])]))
        assert m.frames[-1][1] == 1 and m.frames[-1][19] == 3, 'late lanes must display'
        assert rx(m) == [[4, 3], [5, 1]], 'late RX index/count'
        m.run(NOTE, state(0, 5))
        assert m.frames[-1] == blank, 'hide must clear lanes'
        assert states(m)[-1] == [0, 5, 2], 'hide must report two cached frames, not lane count'
        logs = m.logs.copy()
        m.run(NOTE, state(0, 5))
        assert m.logs == logs, 'repeated hide must not spam'
        before = len(states(m))
        m.run('clearLanes()V')
        assert states(m)[before:] == [[0, -1, 0]], 'reset transition must log once'
        logs = m.logs.copy()
        m.run('clearLanes()V')
        m.run(APPLY, message(4, lanes))
        assert m.logs == logs and not m.state[CACHE], 'repeated reset/late packet must stay silent'
        m.run(NOTE, state(1, 4))
        assert m.frames[-1] == blank, 'new session must not reuse old lanes'
        assert not m.state[CACHE]
    m = Machine(ported, active_route=True)
    m.enabled = 0
    m.run(APPLY, message(0, lanes))
    assert not m.frames and not m.logs, 'disabled feature must stay silent'
    m.enabled = 1
    m.run(APPLY, 0)
    m.run(NOTE, 0)
    assert not m.frames, 'null input must not alter cluster'
    m.run(NOTE, state(1, 0))
    m.run(APPLY, message(0, []))
    assert m.frames[-1] == blank, 'empty lane group must clear'
    m.run(APPLY, message(0, [lane(1, [0, 45, 90, 180])] * 9))
    assert m.frames[-1][1] == 8 and m.frames[-1][19:22] == [1, 2, 3], 'wire bounds'

    # Every actual lane write, including HUD cleanup, participates in TX dedup.
    populated = m.frames[-1].copy()
    before = len(tx(m))
    m.run('clearHudExtras()V', m.navi)
    assert m.frames[-1] == blank and len(tx(m)) == before + 1, 'HUD blank missing from TX diagnostics'
    m.run('clearHudExtras()V', m.navi)
    assert len(tx(m)) == before + 1, 'repeated HUD blank must not spam'
    m.run('flushLanes()V')
    assert m.frames[-1] == populated and len(tx(m)) == before + 2, 'repopulation missing from TX diagnostics'
    m.run('flushLanes()V')
    assert len(tx(m)) == before + 2, 'repeated populated frame must not spam'

    # Missing lane-data index must not be mistaken for current index zero.
    m = Machine(ported, active_route=True)
    m.run(NOTE, state(1, 0))
    m.run(APPLY, {'group': [{'id': 2, 'type': 13, 'groups': lanes}]})
    assert m.frames[-1] == blank, 'missing data index accidentally matched current index'

    for guard in ('disabled', 'session', 'inactive', 'native'):
        m = Machine(ported, active_route=True)
        m.run(NOTE, state(1, 4))
        m.run(APPLY, message(4, lanes))
        start = len(m.frames)
        if guard == 'disabled': m.enabled = 0
        elif guard == 'session': m.navi['mSess:Z'] = 0
        elif guard == 'inactive': m.navi['mNavOn:Z'] = 0
        else: m.native = 1
        m.run(NOTE, state(1, 4))
        m.run(APPLY, message(4, lanes))
        m.run('flushLanes()V')
        assert not any(frame[1] for frame in m.frames[start:]), guard + ' repopulated lanes'
        if guard == 'native':
            m.run('clearHudExtras()V', m.navi)
            assert len(m.frames) == start, 'HUD cleanup overwrote native-owned lanes'
        else:
            assert not m.state[CACHE], guard + ': late packet entered cache'
            m.enabled = 1
            m.navi['mSess:Z'] = m.navi['mNavOn:Z'] = 1
            m.run(NOTE, state(1, 4))
            assert m.frames[-1] == blank, guard + ': resume reused stale data'
    m = Machine(ported, active_route=True)
    m.run(NOTE, state(1, 4))
    m.run(APPLY, message(4, lanes))
    m.run(NOTE, state(1, 4, route=0))
    assert not m.state['sLaneOn:Z'] and not m.state[CACHE], 'route getter must override stale bi'
    m.navi['mNavOn:Z'] = 0  # The real route0 caller performs nS; helpers do not own routes.
    start = len(m.frames)
    m.run(APPLY, message(4, lanes))
    assert not any(frame[1] for frame in m.frames[start:]), 'late packet resurrected ended route'
    m.navi['mNavOn:Z'] = 1
    m.run(NOTE, state(1, 4))
    assert m.frames[-1] == blank, 'new route reused late ended-route data'
    # Helper-only mode supplies session state; --ported exercises actual sessOn.
    m = Machine(ported)
    assert not m.navi['mSess:Z'] and not m.navi['mNavOn:Z']
    if ported is None:
        m.navi['mSess:Z'] = 1
    else:
        m.run('sessOn()V', m.navi)
    assert m.navi['mSess:Z'] and not m.navi['mNavOn:Z'], 'session start must not acquire route ownership'
    m.run(APPLY, message(4, lanes))
    assert m.state[CACHE][4] == expected, 'first-route packet was not buffered'
    assert not m.frames and not states(m), 'pre-route packet submitted a frame/state'
    assert rx(m) == [[4, 3]], 'pre-route RX index/count'
    m.run('clearLanes()V')
    assert m.state['sLaneClosed:Z'] and not m.state[CACHE], 'live-session reset must close buffer'
    assert states(m)[-1] == [0, -1, 0], 'cached-only reset must log'
    logs = m.logs.copy()
    m.run('clearLanes()V')
    m.run(APPLY, message(4, lanes))
    assert m.logs == logs and not m.state[CACHE], 'closed buffer accepted late packet or spammed reset'
    m.navi['mSess:Z'] = 0
    m.run('clearLanes()V')
    assert not m.state['sLaneClosed:Z'], 'ended session must reopen first-route buffering'
    if ported is None:
        m.navi['mSess:Z'] = 1
    else:
        m.run('sessOn()V', m.navi)
    start = len(m.frames)
    m.run(APPLY, message(4, lanes))
    assert m.state[CACHE][4] == expected and len(m.frames) == start, 'next session failed to buffer silently'
    m.state['sNavi:' + U] = 0
    m.run('clearLanes()V')
    assert not m.state['sLaneClosed:Z'] and not m.state[CACHE], 'missing navigation owner must reset open'
    print('PASS: numeric payloads, arrival order, guards, bounds, buffering, RX/state/TX diagnostics')


def route_message(explicit=True, route=1, index=4, shown=1):
    # Numeric receiver types/IDs; no vendor source fixture is embedded.
    group = [item(1, [route], 8), item(13, [0]), item(16, [index])]
    if shown is not None: group.append(item(18, [shown], 9))
    if explicit: group.insert(0, item(0, [1]))
    return {'group': group}


def caller_checks(ported):
    lanes = [lane(1, [90])]
    expected = BLANK.copy()
    expected[1], expected[3], expected[19] = 1, 2, 3

    def maneuver_data(m):
        maneuver = {'__class__': V}
        # Type 0 maps to display 0 and returns before sendHud; type 11 maps to 2.
        m.invoke(V + '-><init>(IILjava/lang/Object;)V',
                 [maneuver, 1, 0, {'group': [item(3, [11], 8)]}])
        assert maneuver['DM:I'] == 11, 'maneuver fixture did not parse type 11'
        m.navi[TURNS][1] = {0: maneuver}

    def setup(explicit=True, *, active_route=True):
        m = Machine(ported, active_route=active_route)
        maneuver_data(m)
        if not explicit:
            route = {'__class__': C}
            m.invoke(C + '-><init>(ILjava/lang/Object;)V', [route, 1, route_message()])
            m.navi[ROUTES][1] = route
        return m

    def update(m, explicit, **values):
        start = len(m.events)
        m.run(DISPATCH, m.navi, route_message(explicit, **values))
        calls = [value for tag, value in m.events[start:] if tag == 'enter']
        assert C + '->a(ILjava/lang/Object;)V' in calls, 'dispatcher skipped route parser'
        assert U + '->a(Ljava/lang/Integer;Ljava/lang/Object;)V' in calls, 'dispatcher skipped renderer'
        route = m.navi[ROUTES][1]
        assert route['aR:I'] == values.get('route', 1), 'route state fixture did not parse'
        assert route['bd:[I'] == [0], 'fixture must select the cached maneuver'
        assert route['bg:I'] == values.get('index', 4), 'lane index fixture did not parse'
        if values.get('shown', 1) is not None:
            assert route['bi:Z'] == values.get('shown', 1), 'lane visibility fixture did not parse'

    def populated(m, context):
        assert m.frames and m.frames[-1] == expected, context + ': final frame must be populated'

    # Run the regression first: the old early noteLanes hook ends in HUD blank.
    for explicit in (True, False):
        for receive_first in (True, False):
            m = setup(explicit)
            if receive_first: m.run(APPLY, message(4, lanes))
            update(m, explicit)
            if not receive_first: m.run(APPLY, message(4, lanes))
            assert BLANK in m.frames, 'fixture did not exercise actual renderer HUD clearing'
            assert m.navi['mHudType:I'] == -1, 'fixture did not reach sendHudBlank'
            calls = [value for tag, value in m.events if tag == 'enter']
            for signature in ('sendTrip(Lcom/daudio/app/dipo/e/c;)V',
                              'sendHud(ILjava/lang/Integer;Lcom/daudio/app/dipo/e/c;)V',
                              'sendHudBlank()V', 'clearHudExtras()V'):
                assert U + '->' + signature in calls, 'fixture skipped ' + signature
            populated(m, 'explicit=' + str(explicit) + ' receive-first=' + str(receive_first))
            # A second renderer clear must produce blank then populated, both logged.
            m.navi['mHudType:I'] = 0x46
            start, logs = len(m.frames), len(tx(m))
            update(m, explicit)
            assert m.frames[start:] == [BLANK, expected], 'render order must finish with lanes'
            assert tx(m)[logs:] == [str(BLANK), str(expected)], 'renderer clear/populate diagnostics'
            logs = tx(m)
            update(m, explicit)
            populated(m, 'repeat')
            assert tx(m) == logs, 'identical final frame spammed TX log'
            update(m, explicit, index=5)
            assert m.frames[-1] == BLANK, 'unknown current index retained old lane geometry'
            m.run(APPLY, message(5, lanes))
            populated(m, 'late data')
            update(m, explicit, index=5, shown=0)
            assert m.frames[-1] == BLANK, 'hide update retained lanes'
            update(m, explicit)
            populated(m, 'show cached lanes')
            m.navi['mHudType:I'] = 0x46
            start = len(m.frames)
            m.run('repush(I)V', m.navi, 0)
            assert m.frames[start:] == [BLANK, expected], 'repush left lanes blank after rendering'

            # Omit shown: the real parser deliberately leaves bi=true at route0.
            before = len(states(m))
            start = len(m.events)
            update(m, explicit, route=0, shown=None)
            assert ('enter', U + '->nS()V') in m.events[start:], 'route0 skipped ownership release'
            assert ('enter', U + '->clearRoute()V') in m.events[start:], 'route0 skipped HUD cleanup'
            assert m.navi[ROUTES][1]['bi:Z'] == 1, 'route0 fixture must retain stale bi'
            assert not m.navi['mNavOn:Z'] and not m.state['sLaneOn:Z'] and not m.state[CACHE], 'route0 did not reset active/cache'
            assert m.frames[-1] == BLANK, 'route0 failed to blank final frame'
            assert states(m)[before:] == [[0, -1, 0]], 'route0 reset must log once'
            logs = m.logs.copy()
            update(m, explicit, route=0, shown=None)
            start = len(m.frames)
            m.run(APPLY, message(4, lanes))
            assert m.logs == logs, 'repeated route0/late packet spammed diagnostics'
            assert not m.state[CACHE], 'late route0 packet entered cache'
            assert not any(frame[1] for frame in m.frames[start:]), 'late route0 packet repopulated'
            update(m, explicit)
            assert m.frames[-1] == BLANK and not m.state[CACHE], 'new route reused stale/late cache'
            m.run(APPLY, message(4, lanes))
            populated(m, 'new route fresh data')

    # Keep these after the old ordering regression so its negative control
    # fails on the final populated frame, not a newly added lifecycle assertion.
    for explicit in (True, False):
        for receive_first in (True, False):
            m = setup(explicit, active_route=False)
            assert not m.navi['mSess:Z'] and not m.navi['mNavOn:Z'], 'fresh fixture already owns navigation'
            m.run('sessOn()V', m.navi)
            assert m.navi['mSess:Z'] and not m.navi['mNavOn:Z'], 'session start acquired navigation'
            if receive_first:
                m.run(APPLY, message(4, lanes))
                assert m.state[CACHE][4] == expected, 'pre-route packet was dropped'
                assert not m.frames and not states(m), 'pre-route packet submitted lane frame/state'
            start = len(m.events)
            update(m, explicit)
            assert ('enter', U + '->nR()V') in m.events[start:], 'fresh route skipped actual ownership acquisition'
            assert m.navi['mNavOn:Z'], 'nR did not acquire navigation ownership'
            if not receive_first:
                assert m.frames[-1] == BLANK, 'route without packet must finish blank'
                m.run(APPLY, message(4, lanes))
            populated(m, 'fresh explicit=' + str(explicit) + ' receive-first=' + str(receive_first))
            assert rx(m) == [[4, 1]], 'fresh route RX index/count'
            assert states(m) == [[1, 4, int(receive_first)]], 'fresh route active state diagnostics'

    for ending in ('sessEnd()V', 'disconnected()V', 'nT()V', 'nZ()V'):
        for empty_routes in (False, True):
            m = setup()
            update(m, True)
            m.run(APPLY, message(4, lanes))
            if empty_routes: m.navi[ROUTES].clear()
            populated(m, ending + ': populated before cleanup')
            assert m.state['sLaneOn:Z'] and m.state[CACHE], ending + ': cleanup fixture was already empty'
            before = len(states(m))
            m.run(ending, m.navi)
            assert not m.state['sLaneOn:Z'] and not m.state[CACHE], ending + ': cleanup depends on route-map entries'
            assert states(m)[before:] == [[0, -1, 0]], ending + ': reset must log once'
            assert m.frames[-1] == BLANK, ending + ': cleanup final frame was not blank'
            logs = m.logs.copy()
            start = len(m.frames)
            m.run(ending, m.navi)
            m.run(APPLY, message(4, lanes))
            assert m.logs == logs, ending + ': repeated reset/late packet spammed diagnostics'
            assert not m.state[CACHE] and m.frames[-1] == BLANK, ending + ': late packet survived reset'
            assert not any(frame[1] for frame in m.frames[start:]), ending + ': late packet repopulated'
            if ending in ('nT()V', 'nZ()V'):
                assert m.navi['mSess:Z'] and m.state['sLaneClosed:Z'], ending + ': live-session reset did not close buffer'
                maneuver_data(m)
                update(m, True)
                assert not m.state['sLaneClosed:Z'], ending + ': active update did not reopen buffer'
                assert m.frames[-1] == BLANK and not m.state[CACHE], ending + ': active update reused late data'
                assert states(m)[-1] == [1, 4, 0], ending + ': reopen state diagnostics'
                m.run(APPLY, message(4, lanes))
                populated(m, ending + ': fresh data after active update')
                assert rx(m) == [[4, 1], [4, 1]], ending + ': rejected packet emitted RX'
            if ending in ('sessEnd()V', 'disconnected()V'):
                if ending == 'sessEnd()V':
                    assert not m.navi['mSess:Z'], 'sessEnd did not end session'
                start = len(m.frames)
                m.run(APPLY, message(4, lanes))
                assert not m.state[CACHE], ending + ': late packet entered cache'
                assert not any(frame[1] for frame in m.frames[start:]), ending + ': late packet repopulated'
                if ending == 'sessEnd()V':
                    update(m, True)
                    assert not any(frame[1] for frame in m.frames[start:]), 'session-ended dispatcher repopulated'
                    assert not m.state['sLaneClosed:Z'], 'ended session left buffer closed'
                    m.run('sessOn()V', m.navi)
                    start = len(m.frames)
                    m.run(APPLY, message(4, lanes))
                    assert m.state[CACHE][4] == expected and len(m.frames) == start, 'restarted session did not buffer before route'
                maneuver_data(m)  # Disconnect also discards the maneuver map.
                m.navi['mHudType:I'] = 0x46
                start = len(m.events)
                update(m, True)
                assert ('enter', U + '->sendHudBlank()V') in m.events[start:], ending + ': resume skipped renderer cleanup'
                assert m.frames[-1] == (expected if ending == 'sessEnd()V' else BLANK), ending + ': resumed final frame'
                m.run(APPLY, message(4, lanes))
                populated(m, ending + ': fresh session data')

    # Even when a skips nS because ownership is already false, post-render state
    # handling must clear stale data rather than relying on nS having run.
    for explicit in (True, False):
        m = setup(explicit)
        update(m, explicit)
        m.run(APPLY, message(4, lanes))
        m.navi['mNavOn:Z'] = 0
        start = len(m.events)
        update(m, explicit, route=0, shown=None)
        assert ('enter', U + '->nS()V') not in m.events[start:], 'inactive route0 must skip nS'
        assert m.navi[ROUTES][1]['bi:Z'] == 1, 'inactive route0 fixture lost stale bi'
        assert not m.state['sLaneOn:Z'] and not m.state[CACHE], 'inactive route0 retained cache'
        m.run(APPLY, message(4, lanes))
        assert not m.state[CACHE] and m.frames[-1] == BLANK, 'inactive route0 accepted late data'

    for guard in ('disabled', 'session', 'native'):
        m = setup()
        update(m, True)
        m.run(APPLY, message(4, lanes))
        start = len(m.frames)
        if guard == 'disabled': m.enabled = 0
        elif guard == 'session': m.navi['mSess:Z'] = 0
        else: m.native = 1
        update(m, True)
        update(m, False)
        if guard != 'native':
            assert not m.state['sLaneOn:Z'] and not m.state[CACHE], guard + ': dispatcher retained cache'
        m.run(APPLY, message(4, lanes))
        assert not any(frame[1] for frame in m.frames[start:]), guard + ': caller repopulated'
        if guard == 'native':
            # Real nS's native-owned early return must still discard lane state.
            calls = len(m.events)
            update(m, False, route=0, shown=None)
            assert ('enter', U + '->nS()V') in m.events[calls:], 'native route0 skipped nS'
            assert ('enter', U + '->clearRoute()V') not in m.events[calls:], 'native nS did not take ownership guard'
            assert not m.state['sLaneOn:Z'] and not m.state[CACHE], 'native route0 retained cache before late packet'
            m.run(APPLY, message(4, lanes))
            m.run('clearHudExtras()V', m.navi)
            m.run('flushLanes()V')
            assert len(m.frames) == start, 'native handover wrote projection lane frames'
            assert not m.state['sLaneOn:Z'] and not m.state[CACHE], 'native handover retained projection cache'
            m.native = 0
            update(m, True)
            assert m.frames[-1] == BLANK, 'projection reclaim reused native-era stale cache'
    print('PASS: LOCAL composed dispatcher/renderer, route0, session, native ownership and repush final frames')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ported', type=Path, help='LOCAL host Porter composed smali root; never falls back to helper-only tests')
    options = parser.parse_args()
    if options.ported is not None:
        # Fail on the real ordering regression before reporting helper successes.
        caller_checks(options.ported)
    payload_checks(options.ported)


if __name__ == '__main__':
    main()
