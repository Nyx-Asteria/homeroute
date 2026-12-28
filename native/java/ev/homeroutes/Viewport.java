package ev.homeroutes;

/** Fit the full map, preserving aspect ratio. Do not crop maneuver/route details. */
final class Viewport {
    static void fit(int sourceW, int sourceH, int targetW, int targetH, int[] out) {
        int w = targetW, h = targetH;
        if (sourceW > 0 && sourceH > 0 && targetW > 0 && targetH > 0) {
            if ((long)targetW * sourceH > (long)targetH * sourceW)
                w = Math.max(1, (int)((long)targetH * sourceW / sourceH));
            else
                h = Math.max(1, (int)((long)targetW * sourceH / sourceW));
        }
        out[0] = (targetW - w)/2; out[1] = (targetH - h)/2;
        out[2] = w; out[3] = h;
    }
}
