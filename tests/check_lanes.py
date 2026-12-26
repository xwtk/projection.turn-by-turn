#!/usr/bin/env python3
"""Execute the shipped CarPlay lane helpers against numeric iAP2 fixtures.

Like check_turn_map, this interprets the delta's instructions, not a second
implementation of its lane mapping. OEM transport and cluster rendering still
require a vehicle capture.
"""
from pathlib import Path
from check_turn_map import added_method

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / 'files/porter/delta/HKMC_DiPO.delta').read_text(encoding='utf-8')
U = 'Lcom/daudio/app/dipo/e/u;'
NAV = 'Ak:Lcom/hkmc/cluster/NavigationCluster;'
NOTE = 'noteLanes(Lcom/daudio/app/dipo/e/c;)V'
APPLY = 'applyLanes(Ljava/lang/Object;)V'


class Machine:
    def __init__(self):
        self.state = {'sNavi:' + U: {'mSess:Z': 1, NAV: object()},
                      'sLaneMap:Ljava/util/HashMap;': {}, 'sLaneOn:Z': 0,
                      'sLaneCur:I': 0, 'sLaneSent:[B': 0}
        self.frames, self.logs = [], []
        self.enabled = 1

    def invoke(self, target, args):
        owner, method = target.split('->')
        if owner == U:
            return self.run(method, *args)
        if owner == 'Lepp/Gate;':
            return self.enabled
        if owner == 'Ljava/lang/Integer;':
            return args[0]
        if owner == 'Ljava/util/Arrays;':
            return args[0] == args[1] if method.startswith('equals') else str(args[0])
        if owner == 'Landroid/util/Log;':
            self.logs.append(tuple(args))
            return 0
        if owner == 'Lcom/hkmc/cluster/NavigationCluster;':
            self.frames.append(args[1].copy())
            return 0
        obj, *rest = args
        if owner == 'Ljava/util/HashMap;':
            if method.startswith('get('): return obj.get(rest[0], 0)
            if method.startswith('put('): obj[rest[0]] = rest[1]; return 0
            if method.startswith('clear('): obj.clear(); return 0
            if method.startswith('size('): return len(obj)
        if method == 'getItemGroup()Lcom/tcc/iap2/Iap2NotiMsg$Iap2ObjGroup;': return obj['group']
        if method == 'getItemCnt()I': return len(obj)
        if method.startswith('getObjItem('): return obj[rest[0]]
        fields = {'getItemId()I': 'id', 'getItemParamType()I': 'type',
                  'getItemIntArray()[I': 'ints',
                  'getItemGroupArray()[Lcom/tcc/iap2/Iap2NotiMsg$Iap2ObjGroup;': 'groups'}
        if method in fields: return obj.get(fields[method], 0)
        raise AssertionError('unmodelled call: ' + target)

    def run(self, signature, *args):
        lines = added_method(TEXT, signature)
        assert lines, signature
        count = int(next(x.split()[-1] for x in lines if x.strip().startswith('.registers')))
        code = [x.strip() for x in lines if x.strip() and not x.strip().startswith(('.', '#'))]
        labels = {x: i for i, x in enumerate(code) if x.startswith(':')}
        regs = [0] * count
        def reg(name):
            return int(name[1:]) + (count - len(args) if name.startswith('p') else 0)
        def get(name): return regs[reg(name)]
        def put(name, value): regs[reg(name)] = value
        for i, value in enumerate(args): put('p' + str(i), value)
        pc, last = 0, 0
        for _ in range(20000):
            line = code[pc]; pc += 1
            if line.startswith(':'): continue
            op, _, rest = line.partition(' ')
            a = [x.strip() for x in rest.split(',')]
            if op.startswith('invoke-'):
                registers, target = rest.split('}, ')
                callargs = [get(x.strip()) for x in registers[1:].split(',') if x.strip()]
                last = self.invoke(target, callargs)
            elif op.startswith('move-result'): put(a[0], last)
            elif op.startswith('move'): put(a[0], get(a[1]))
            elif op == 'const-string': put(a[0], a[1].strip('"'))
            elif op.startswith('const'): put(a[0], int(a[1], 0))
            elif op.startswith('sget'): put(a[0], self.state[a[1].split('->')[1]])
            elif op.startswith('sput'): self.state[a[1].split('->')[1]] = get(a[0])
            elif op.startswith('iget'): put(a[0], get(a[1])[a[2].split('->')[1]])
            elif op == 'new-array': put(a[0], [0] * get(a[1]))
            elif op == 'array-length': put(a[0], len(get(a[1])))
            elif op.startswith('aget'): put(a[0], get(a[1])[get(a[2])])
            elif op.startswith('aput'):
                value = get(a[0])
                get(a[1])[get(a[2])] = (value + 128) % 256 - 128 if op == 'aput-byte' else value
            elif op == 'int-to-byte': put(a[0], (get(a[1]) + 128) % 256 - 128)
            elif op == 'neg-int': put(a[0], -get(a[1]))
            elif op.startswith('add-int/lit'): put(a[0], get(a[1]) + int(a[2], 0))
            elif op == 'add-int/2addr': put(a[0], get(a[0]) + get(a[1]))
            elif op == 'mul-int/lit8': put(a[0], get(a[1]) * int(a[2], 0))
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
            elif op == 'check-cast': pass
            elif op == 'return-void': return 0
            elif op.startswith('return'): return get(a[0])
            else: raise AssertionError('unmodelled instruction: ' + line)
        raise AssertionError('instruction limit: ' + signature)


def item(index, values): return {'id': index, 'type': 5, 'ints': values}
def lane(status, angles): return [item(1, [status]), item(2, angles)]
def message(index, lanes):
    return {'group': [item(1, [index]), {'id': 2, 'type': 13, 'groups': lanes}]}
def state(active, index): return {'bi:Z': active, 'bg:I': index}


def main():
    blank = [-15] + [0] * 80
    lanes = [lane(2, [-90, 180]), lane(0, [0]), lane(0, [0, 90])]
    expected = blank.copy()
    expected[1] = 3
    expected[3:6] = [2, 1, 1]
    expected[19:28] = [7, 5, 0, 1, 0, 0, 1, 3, 0]
    for receive_first in (False, True):
        m = Machine()
        operations = [(APPLY, message(4, lanes)), (NOTE, state(1, 4))]
        for method, value in operations if receive_first else operations[::-1]:
            m.run(method, value)
        assert m.frames[-1] == expected, 'lane geometry/highlight or ordering lost'
        logs = m.logs.copy()
        m.run(NOTE, state(1, 4))
        assert m.frames[-1] == expected and m.logs == logs, 'repeat must send without log spam'
        m.run(NOTE, state(1, 5))
        assert m.frames[-1] == blank, 'unknown index must clear previous junction'
        m.run(APPLY, message(5, [lane(1, [90])]))
        assert m.frames[-1][1] == 1 and m.frames[-1][19] == 3, 'late lanes must display'
        m.run(NOTE, state(0, 5))
        assert m.frames[-1] == blank, 'hide must clear lanes'
        m.run('clearLanes()V')
        m.run(NOTE, state(1, 4))
        assert m.frames[-1] == blank, 'new session must not reuse old lanes'
        assert not m.state['sLaneMap:Ljava/util/HashMap;']
    m = Machine()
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
    print('PASS: lane payloads, arrival order, clearing, session reset, gates, bounds and log deduplication')


if __name__ == '__main__':
    main()
