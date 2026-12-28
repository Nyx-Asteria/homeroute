package android.os;
/** Test-only held event loop. */
public final class HandlerThread extends Thread {
    public static int starts;
    private final Looper looper = new Looper();
    public HandlerThread(String name) { super(name); }
    @Override public synchronized void start() { starts++; }
    public Looper getLooper() { return looper; }
}
