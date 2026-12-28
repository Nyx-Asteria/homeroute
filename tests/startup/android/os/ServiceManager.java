package android.os;
/** Models API19's swallowed publication failure; never publishes an Android service. */
public final class ServiceManager {
    public static IBinder service;
    public static boolean reject;
    public static int publications, lookups;
    public static Runnable duringAdd;
    public static void addService(String name, IBinder binder) {
        publications++;
        Runnable action=duringAdd; duringAdd=null;
        if (action != null) action.run();
        if (!reject) service=binder;
    }
    public static IBinder checkService(String name) { return service; }
    public static IBinder getService(String name) { lookups++; return service; }
}
