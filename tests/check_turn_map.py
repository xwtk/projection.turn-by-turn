#!/usr/bin/env python3
"""Check the CarPlay maneuver-to-arrow table in the shipped DiPO delta.

`files/porter/delta/HKMC_DiPO.delta` is the fingerprint pack's patch, and its
`aheadIcon(IIII)I` block is the table the HUD uses for the current maneuver.  The
stock table maps the iAP2 types below; the change-highway type (51) used to draw
the plain straight arrow, which is issue #135's on-ramp merge.

Run from the package root: python3 tests/check_turn_map.py
"""
import re
import sys
from pathlib import Path

DELTA = Path(__file__).resolve().parent.parent / "files/porter/delta/HKMC_DiPO.delta"

# iAP2 ManeuverType -> the icon the cluster/HUD must get.
VECTORS = {
    0x05: 0x41,  # FOLLOW_ROAD: plain straight
    0x09: 0x56,  # ON_RAMP: ramp arrow
    0x33: 0x56,  # CHANGE_HIGHWAY (a merge with no side): ramp arrow (issue #135)
    0x34: 0x47,  # CHANGE_HIGHWAY_LEFT: slight left
    0x35: 0x42,  # CHANGE_HIGHWAY_RIGHT: slight right
}


def fail(message):
    print("FAIL " + message)
    return 1


def simple_icons(lines):
    """label -> icon for labels whose body is `const/16 v0, N` then `return v0`."""
    out = {}
    for i, line in enumerate(lines):
        label = line.strip()
        if not label.startswith(":") or label.startswith(":.end"):
            continue
        for j in range(i + 1, min(i + 8, len(lines))):
            s = lines[j].strip()
            if not s or s.startswith("#"):
                continue
            m = re.fullmatch(r"const/(?:4|16) v0, (0x[0-9a-fA-F]+|\d+)", s)
            if not m:
                if s.startswith(":") or s.startswith(".end"):
                    break
                continue
            k = j + 1
            while k < len(lines) and not lines[k].strip():
                k += 1
            if k < len(lines) and lines[k].strip() == "return v0":
                out[label] = int(m.group(1), 0)
            break
    return out


def main():
    text = DELTA.read_text(encoding="utf-8")
    m = re.search(r"^A aheadIcon\(IIII\)I (\d+)\n", text, re.M)
    if not m:
        return fail("no aheadIcon added-method block in " + str(DELTA))
    count = int(m.group(1))
    body = text[m.end():].split("\n")[:count]
    if len(body) != count or body[-1].strip() != ".end method":
        return fail("aheadIcon block declares %d lines but does not end at .end method" % count)

    icons = simple_icons(body)
    try:
        start = next(i for i, l in enumerate(body) if l.strip() == ":ic_types")
        end = next(i for i in range(start + 1, len(body)) if body[i].strip() == ".end sparse-switch")
    except StopIteration:
        return fail("no ic_types sparse-switch")

    table = {}
    for line in body[start + 1:end]:
        sm = re.match(r"\s*(0x[0-9a-fA-F]+)\s*->\s*(:\w+)", line)
        if sm:
            table[int(sm.group(1), 0)] = sm.group(2)

    failed = 0
    for mtype, want in sorted(VECTORS.items()):
        label = table.get(mtype)
        if label is None:
            failed |= 1
            print("FAIL type %d (0x%02x): not in ic_types" % (mtype, mtype))
            continue
        got = icons.get(label)
        if got != want:
            failed |= 1
            print("FAIL type %d (0x%02x) -> %s = %s, want 0x%02x"
                  % (mtype, mtype, label, "?" if got is None else "0x%02x" % got, want))
        else:
            print("ok   type %d (0x%02x) -> %s = 0x%02x" % (mtype, mtype, label, got))
    return failed


if __name__ == "__main__":
    sys.exit(main())
