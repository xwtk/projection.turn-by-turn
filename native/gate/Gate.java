package epp;

import java.io.BufferedReader;
import java.io.FileReader;

/**
 * Turn-by-Turn Navigation Projection's settings, in each app it patches (DiPO, GPM, Navi). Read once, the first
 * time the app's process asks: a change takes effect at the next head unit start (the EPP app says so).
 * /data/nemesis/epp/settings holds key=value lines: tbt=0 turns it off (a missing file or key means on), and
 * tbt_units=1|2 shows distances in kilometres or miles whatever the car's unit setting says (0 or missing: the car's).
 */
public final class Gate {
    private static final boolean TBT = !"0".equals(read("tbt"));
    private static final int UNITS = units(read("tbt_units"));

    private Gate() {}

    public static boolean tbt() {
        return TBT;
    }

    /** USMManager.getDistanceSpeedUnit()'s answer (0 km, 1 miles, anything else unknown), after the EPP app's choice */
    public static int units(int car) {
        return UNITS < 0 ? car : UNITS;
    }

    private static int units(String v) {
        return "1".equals(v) ? 0 : "2".equals(v) ? 1 : -1;
    }

    /** the key's value, or null without one */
    private static String read(String key) {
        BufferedReader r = null;
        try {
            r = new BufferedReader(new FileReader("/data/nemesis/epp/settings"));
            for (String l; (l = r.readLine()) != null;)
                if (l.startsWith(key + "="))
                    return l.substring(key.length() + 1).trim();
        } catch (Exception e) {
            // no file yet, or unreadable: the default
        } finally {
            if (r != null)
                try {
                    r.close();
                } catch (Exception e) {
                }
        }
        return null;
    }
}
