package ev.homeroutes;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Binder;
import java.security.MessageDigest;

/** Keep the factory mode system-only. A ccNC build pins one authored companion APK. */
final class CcncAccess {
    static final String PACKAGE = "dev.nyx.homeroute";
    // tools/build.py replaces this in its private staging directory, never in source control.
    static final String SIGNER_SHA256 = "";
    static boolean widgetMode() { return !SIGNER_SHA256.isEmpty(); }
    static boolean allowed(Context context, int uid) { return allowed(context, uid, SIGNER_SHA256); }

    static boolean allowed(Context context, int uid, String pin) {
        if (pin.isEmpty()) return uid == 1000;
        if (context == null || uid < 10000 || !pin.matches("[0-9a-f]{64}")) return false;
        long identity = Binder.clearCallingIdentity();
        try {
            PackageManager pm = context.getPackageManager();
            // No shared UID, package-name-only trust, system UID shortcut or arbitrary signature.
            String[] packages = pm.getPackagesForUid(uid);
            if (packages == null || packages.length != 1 || !PACKAGE.equals(packages[0])) return false;
            PackageInfo info = pm.getPackageInfo(PACKAGE, PackageManager.GET_SIGNATURES);
            return info.applicationInfo != null && info.signatures != null && info.signatures.length == 1
                    && matches(uid, packages, info.applicationInfo.uid, info.signatures[0].toByteArray(), pin);
        } catch (PackageManager.NameNotFoundException | RuntimeException denied) {
            return false;
        } finally {
            Binder.restoreCallingIdentity(identity);
        }
    }

    static boolean matches(int uid, String[] packages, int installedUid, byte[] certificate, String pin) {
        return uid >= 10000 && installedUid == uid && packages != null && packages.length == 1
                && PACKAGE.equals(packages[0]) && certificate != null && pin.matches("[0-9a-f]{64}")
                && pin.equals(digest(certificate));
    }

    static String digest(byte[] certificate) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(certificate);
            StringBuilder result = new StringBuilder(64);
            for (byte b : hash) {
                result.append(Character.forDigit((b >>> 4) & 15, 16));
                result.append(Character.forDigit(b & 15, 16));
            }
            return result.toString();
        } catch (java.security.NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }
}
