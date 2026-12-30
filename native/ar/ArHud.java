package epp;

import android.util.Log;

import com.hkmc.cluster.NavigationCluster;

import java.util.Arrays;

/**
 * AR HUD translation for projected CarPlay and Android Auto turns, in each app it patches (DiPO, GPM).
 *
 * The car's AR HUD only animates the cluster's native Navigation.DisplayType values near a maneuver; projection
 * icon codes (64 and up) draw on the cluster and HUD turn list only. update() wraps NavigationCluster.updateTBTInfo:
 * within 457 m a supported projection icon becomes the native type with its direction, the junction roads
 * CarPlay supplied (sideStreet), the configured distance offset and the car's distance bar. Callers gate tbt().
 *
 * The frames follow the stock navigation's (docs/ar-hud-mapping.md section 13): its distance steps, a turn frame only
 * when something in it changed, no bar away from a turn, and the turn's angle in the sub-info frame. Android Auto has
 * no junction geometry and sends side streets 0.
 */
public final class ArHud {
    private static final float GUIDE_METERS = 457f;

    /** Native side-street sectors, after the 180-degree hole; bit = index + 1. */
    private static final int[] SECTOR_LOW = {12, 34, 57, 79, 102, 124, 147, 192, 214, 237, 259, 282, 304, 327};
    private static final int[] SECTOR_HIGH = {34, 57, 79, 102, 124, 147, 169, 214, 237, 259, 282, 304, 327, 349};
    private static final int[] SECTOR_CENTER = {22, 45, 67, 90, 112, 135, 157, 202, 225, 247, 270, 292, 315, 337};

    private static int maneuver, junction, exit;
    private static boolean exitPresent;
    private static int[] roads;

    /** The last native turn frame; turnOn is the cluster it went to, null while no native turn is shown. */
    private static NavigationCluster turnOn;
    private static int lType, lSide, lAngle, lCombi, lUnit, lBar;
    private static float lDistance;

    private ArHud() {}

    /**
     * The current iAP2 maneuver, from DiPO's e/v.eppRemember: junction type, the other roads' angles, exit angle.
     * The DiPO parser accumulates all item-10 angles for one maneuver update before this is called. This overload
     * treats a nonzero exit angle as present; the parser's explicit flag uses the four-argument form.
     */
    public static synchronized void remember(int junctionType, int[] roadAngles, int exitAngle) {
        remember(junctionType, roadAngles, exitAngle, exitAngle != 0);
    }

    /** Same, with hasExit distinguishing a real 0-degree exit from an absent item 11. Copies roadAngles. */
    public static synchronized void remember(int junctionType, int[] roadAngles, int exitAngle, boolean hasExit) {
        remember(0, junctionType, roadAngles, exitAngle, hasExit);
    }

    /** Same, with the iAP2 maneuver type, which lets turnAngle() draw the turn at the exit road's own angle. */
    public static synchronized void remember(int maneuverType, int junctionType, int[] roadAngles, int exitAngle,
            boolean hasExit) {
        maneuver = maneuverType;
        junction = junctionType;
        roads = roadAngles == null ? null : roadAngles.clone();
        exit = exitAngle;
        exitPresent = hasExit;
    }

    public static synchronized void update(NavigationCluster cluster, int type, int sideStreet, float direction,
            float distance, int distanceError, int combiSideStreet, int unit, int bar, int barError) {
        float meters = distanceError == 0 ? meters(distance, unit) : -1f;
        int kind = type >= 64 && meters >= 0f && meters <= GUIDE_METERS ? kind(type) : -1;
        if (kind < 0) {
            float shown = meters >= 0f ? Gate.adjustDistance(distance, unit) : distance;
            turnOn = null;
            if (meters >= 0f && (unit == 1 || unit == 2)) shown = tenths(shown);
            cluster.updateTBTInfo(type, sideStreet, direction, shown, distanceError, combiSideStreet, unit, bar,
                    bar == 0 ? -1 : barError);
            return;
        }
        int nativeType = kind >> 16;
        int angle = (kind >> 4) & 0x1ff;
        int turn = turnAngle();
        if (turn > 0 && (nativeType == 13 || nativeType == 25)) {
            nativeType = 13;
            angle = turn;
        }
        // Native MakeSideStreet is called only from SetCaseTurnPoint's TURN types (13/16) and SetCaseServiceArea
        // (13); exits, forks, U-turns and roundabouts never build a side-street mask. CarPlay only converts to 13.
        int side = nativeType == 13 ? sideStreets(angle) : 0;
        int outBar = barFor(distance == 0f ? 0f : Math.max(0f, meters + Gate.offsetMeters()));
        float shown = step(Gate.offsetDistance(distance, unit), unit);
        boolean sameTurn = cluster == turnOn && nativeType == lType && angle == lAngle && side == lSide;
        if (sameTurn && shown == lDistance && unit == lUnit && outBar == lBar && combiSideStreet == lCombi) return;
        if (!sameTurn)
            Log.i("EPP-TBT", "turn icon=0x" + Integer.toHexString(type) + " type=" + nativeType
                    + " angle=" + angle + " junction=" + junction + " roads=" + Arrays.toString(roads)
                    + " exit=" + exit + " exitPresent=" + exitPresent + " mask=0x" + Integer.toHexString(side));
        cluster.updateTBTInfo(nativeType, side, angle, shown, 0, combiSideStreet, unit, outBar, 0);
        turnOn = cluster;
        lType = nativeType;
        lSide = side;
        lAngle = angle;
        lDistance = shown;
        lCombi = combiSideStreet;
        lUnit = unit;
        lBar = outBar;
    }

    /** Wraps NavigationCluster.updateTBTSubInfo: the stock navigation sends a shown turn's angle as the compass. */
    public static synchronized void subInfo(NavigationCluster cluster, float distance, int distanceError, int unit,
            int hours, int minutes, int timeType, int timeFormat, float compass, int compassError, int estPoint) {
        boolean turn = cluster == turnOn;
        cluster.updateTBTSubInfo(distance, distanceError, unit, hours, minutes, timeType, timeFormat,
                turn ? lAngle : compass, turn ? 0 : compassError, estPoint);
    }

    /** Cluster distance units: 0 metres, 1 km, 2 miles, 3 feet, 4 yards. */
    private static float meters(float distance, int unit) {
        if (Float.isNaN(distance) || Float.isInfinite(distance) || distance < 0f) return -1f;
        float meters;
        switch (unit) {
            case 0: meters = distance; break;
            case 1: meters = distance * 1000f; break;
            case 2: meters = distance * 1609.344f; break;
            case 3: meters = distance * 0.3048f; break;
            case 4: meters = distance * 0.9144f; break;
            default: return -1f;
        }
        return Float.isInfinite(meters) ? -1f : meters;
    }

    /**
     * The stock navigation's display steps: nearest tenth of a mile or km; feet down to 50s, to 10s below 50.
     * Metres and yards go down to 10s, a guess: only a US car was captured.
     */
    private static float step(float distance, int unit) {
        if (unit == 1 || unit == 2) return tenths(distance);
        float step = unit == 3 && distance >= 50f ? 50f : 10f;
        return (float) Math.floor(distance / step) * step;
    }

    /** The cluster service cuts tenths off instead of rounding: 0.28 mi would go out as 0.2. */
    private static float tenths(float distance) {
        return Math.round(distance * 10f) / 10f;
    }

    private static int barFor(float meters) {
        int scale = (int) (meters * 10f / GUIDE_METERS);
        if (scale < 1) scale = 1;
        if (scale > 9) scale = 9;
        return scale * 10;
    }

    /**
     * The 45-degree arrow nearest the exit road for a plain or slight iAP2 turn (1/2 left/right, 20/21 at the end of the
     * road, 49/50 slight), or 0 to keep the icon's own: no exit angle, a roundabout, an angle on the other side of the
     * maneuver, or any other maneuver (keep 13/14 and 52/53 stay forks). A slight turn is always the 45-degree arrow.
     */
    private static int turnAngle() {
        if (junction != 0 || !exitPresent) return 0;
        boolean slight = maneuver == 49 || maneuver == 50;
        boolean left = maneuver == 1 || maneuver == 20 || maneuver == 49;
        if (!left && !slight && maneuver != 2 && maneuver != 21) return 0;
        int off = left ? -exit : exit;
        if (off <= 0 || off > 180) return 0;
        int arrow = slight || off < 68 ? 45 : off < 113 ? 90 : 135;
        return left ? 360 - arrow : arrow;
    }

    /** Encoded native type and angle, or -1 to keep the projection icon. */
    private static int kind(int icon) {
        int type, angle;
        switch (icon) {
            case 65: type = 13; angle = 0; break;
            case 66: case 144: type = 25; angle = 90; break; // lean/keep right: native FORK_2
            case 67: type = 13; angle = 90; break;
            case 68: type = 13; angle = 135; break;
            case 69: type = 13; angle = 225; break;
            case 70: type = 13; angle = 270; break;
            case 71: case 145: type = 25; angle = 270; break; // lean/keep left: native FORK_2
            case 72: type = 31; angle = 270; break;
            case 73: type = 31; angle = 90; break;
            case 81: type = 17; angle = 90; break;
            case 82: type = 18; angle = 270; break;
            case 173: type = 25; angle = 90; break;
            case 174: type = 25; angle = 270; break;
            default:
                int base = icon >= 192 && icon <= 203 ? icon - 96 : icon;
                switch (base) {
                    case 96: angle = 0; break;
                    case 97: angle = 45; break;
                    case 99: angle = 90; break;
                    case 100: angle = 135; break;
                    case 102: angle = 180; break;
                    case 104: angle = 225; break;
                    case 105: angle = 270; break;
                    case 107: angle = 315; break;
                    default: return -1;
                }
                type = icon >= 192 ? 33 : 32;
        }
        return (type << 16) | (angle << 4);
    }

    /**
     * Native normal side-street path: MakeNormalSideStreet builds [180, exit, otherRoads...], runs
     * CorrectMainAngle (slot collisions pushed ±22 degrees and the straight/slight exit normalization), then
     * SetSideStreetBit. CarPlay has no complex-link data, so the normal path is the closest match. Roundabouts
     * need native rotary exit records and stay 0 via the junction check.
     */
    private static int sideStreets(int arrowAngle) {
        if (junction != 0) return 0;
        int roadCount = roads == null ? 0 : Math.min(roads.length, 28);
        if (roadCount == 0 && !exitPresent) return 0;
        int count = 2 + roadCount;
        int[] angles = new int[count];
        angles[0] = 180;
        // a refined turn: the exit road is the one the arrow is drawn on
        angles[1] = turnAngle() > 0 ? arrowAngle : norm(exitPresent ? exit : arrowAngle);
        for (int i = 0; i < roadCount; i++) angles[2 + i] = norm(roads[i]);
        correctMainAngle(angles, count, Math.round(arrowAngle / 7.5f));
        return setSideStreetBit(angles, count);
    }

    /** Native CorrectMainAngle for RGIconID 0: exit normalization plus ±22 degree same-slot collision pushes. */
    private static void correctMainAngle(int[] angles, int count, int arrowCode) {
        int x = angles[1];
        int mainAdj = 0;
        if (arrowCode == 0) {
            if (x >= 11 && x <= 349) {
                angles[1] = 0;
                mainAdj = x > 179 ? x - 360 : x;
            }
        } else if (arrowCode == 6) {
            if (x <= 22 || x >= 339) angles[1] = 22;
        } else if (arrowCode == 42) {
            if (x <= 22 || x >= 339) angles[1] = 338;
        }
        int[] owner = new int[SECTOR_LOW.length];
        Arrays.fill(owner, -1);
        int[] offset = new int[count];
        int wrap = -1;
        int wrapSigned = 0;
        for (int i = 1; i < count; i++) {
            x = angles[i];
            if (x >= 169 && x < 192) continue; // native approach-road hole
            if (x < 12 || x > 348) {
                int cur = x > 348 ? x - 360 : x;
                if (wrap < 0) {
                    wrap = i;
                    wrapSigned = cur;
                } else if (mainAdj != 0) {
                    angles[i] = x + (mainAdj > 0 ? -22 : 22);
                } else if (cur > wrapSigned) {
                    angles[i] = x + 22;
                } else if (cur < wrapSigned) {
                    angles[i] = x - 22;
                }
                continue;
            }
            int k = sectorIndex(x);
            if (k < 0) continue;
            int center = SECTOR_CENTER[k];
            if (owner[k] < 0) {
                owner[k] = i;
                offset[i] = x - center;
            } else {
                int j = owner[k];
                int curOff = x - center;
                int storedOff = offset[j];
                if (Math.abs(curOff) < Math.abs(storedOff))
                    angles[j] = storedOff > 0 ? angles[j] + 22 : angles[j] - 22;
                else
                    angles[i] = curOff > 0 ? angles[i] + 22 : angles[i] - 22;
            }
        }
        for (int i = 0; i < count; i++) {
            if (angles[i] < 0) angles[i] += 360;
            else if (angles[i] > 360) angles[i] -= 360;
        }
    }

    /** Native SetSideStreetBit with exit index 1 and angles[0]=180. */
    private static int setSideStreetBit(int[] angles, int count) {
        if (count == 0) return 0;
        int mask = 0;
        int loSpecial = 348 - angles[0];
        int hiSpecial = angles[0] + 12;
        for (int i = 1; i < count; i++) {
            int x = angles[i];
            if (x < 12 || x > 348) {
                mask |= 1;
                continue;
            }
            if (x >= loSpecial && x <= hiSpecial) {
                if (i == 1) mask |= x <= 179 ? 0x80 : 0x100;
                continue;
            }
            int k = sectorIndex(x);
            if (k >= 0) mask |= 1 << (k + 1);
        }
        return mask & 0xffff;
    }

    /** 0..13 after the 180-degree hole; -1 for [169,192). */
    private static int sectorIndex(int angle) {
        for (int k = 0; k < SECTOR_LOW.length; k++)
            if (angle >= SECTOR_LOW[k] && angle < SECTOR_HIGH[k]) return k;
        return -1;
    }

    private static int norm(int angle) {
        int a = angle % 360;
        return a < 0 ? a + 360 : a;
    }
}
