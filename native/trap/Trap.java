package epp;

import com.hkmc.cluster.NavigationCluster;
import com.hkmc.cluster.NavigationCluster.NaviTbtTrapInfo;

/**
 * Overlays the active AR bar onto native navigation's trap frame as it arrives.
 *
 * The trap frame also carries the speed limit and advanced-junction warning data. Replaying a cached trap frame
 * while the AR bar changes would send stale copies of those fields, so this wrapper only alters the frame native
 * navigation is currently sending and never caches or replays one.
 */
public final class Trap {
    private Trap() {}

    /** Wraps HKMC_Navi_ExSL e/a.d([I)V -> NavigationCluster.updateTBTTrapInfoNew(NaviTbtTrapInfo). */
    public static void update(NavigationCluster c, NaviTbtTrapInfo trap) {
        int bar = Gate.barOverride();
        if (bar < 0 || trap == null) {
            c.updateTBTTrapInfoNew(trap);
            return;
        }
        int orig = trap.barGraphLevel;
        trap.barGraphLevel = bar;
        try {
            c.updateTBTTrapInfoNew(trap);
        } finally {
            trap.barGraphLevel = orig;
        }
    }

    /** Wraps HKMC_Navi_ExSL message/a.i([B)V -> NavigationCluster.updateTBTTrapInfo(17 ints). */
    public static void legacy(NavigationCluster c, int a1, int a2, int a3, int a4, int a5, int a6, int a7,
            int a8, int a9, int a10, int a11, int a12, int a13, int a14, int a15, int a16, int a17) {
        int bar = Gate.barOverride();
        int out12 = bar >= 0 ? bar : a12;
        c.updateTBTTrapInfo(a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, out12, a13, a14, a15, a16, a17);
    }
}
