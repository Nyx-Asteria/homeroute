package ev.homeroutes;

import android.content.Context;
import android.content.Intent;
import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.RemoteException;
import android.util.Log;
import android.view.Surface;
import java.nio.ByteBuffer;

/** Lives in DiPO. Authorizes a stock launcher or a certificate-pinned ccNC companion, never both. */
public final class Bridge {
    private static Video video;
    private static volatile Context callerContext;
    private static IBinder owner;
    private static int serial;
    private static boolean showing;
    private static Surface surface;
    private static long session;
    private static boolean sessionOpen;
    private static int stopping;
    private static boolean loaded, rendererInitialized;
    private static final IBinder.DeathRecipient death = new IBinder.DeathRecipient() {
        public void binderDied() { synchronized (Bridge.class) {
            if (owner != null && !owner.isBinderAlive()) {
                owner=null; surface=null; showing=false; if (video != null) video.target(null,0,0);
                widgetStatus("disconnected");
            }
        }}
    };

    private static final Binder service = new Binder() {
        @Override protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) throws RemoteException {
            if ((code != 1 && code != 2 && (code != 3 || !CcncAccess.widgetMode())) || !CcncAccess.allowed(callerContext, Binder.getCallingUid())) return false;
            data.enforceInterface(HomeSurface.TOKEN);
            if (code == 3) {
                if (!CcncAccess.widgetMode() || callerContext == null) return false;
                // Fixed OEM shortcut only, using DiPO's identity rather than escalating arbitrary app intents.
                long identity=Binder.clearCallingIdentity();
                try {
                    callerContext.sendBroadcast(new Intent("com.hkmc.intent.action.DIPO_CUSTOM_SHORTCUT")
                            .setPackage("com.daudio.app.dipo").putExtra("CarPlayMode",1));
                    if (reply != null) reply.writeInt(1);
                    return true;
                } catch (SecurityException denied) { return false; }
                finally { Binder.restoreCallingIdentity(identity); }
            }
            synchronized (Bridge.class) {
                if (code == 2) {
                    if (owner != null && data.readStrongBinder() == owner) {
                        notifyVisible(false);
                        if (owner != null) owner.unlinkToDeath(death,0);
                        owner=null; surface=null; showing=false; video.target(null,0,0);
                        widgetStatus("disconnected");
                    }
                    if (reply != null) reply.writeInt(1);
                    return true;
                }
                int nextSerial=data.readInt(); IBinder next=data.readStrongBinder();
                int width=data.readInt(), height=data.readInt();
                Surface surface=data.readInt() != 0 ? Surface.CREATOR.createFromParcel(data) : null;
                if (next == null || surface == null || width < 1 || height < 1 || width > 1920 || height > 1080) {
                    if (surface != null) surface.release();
                    return false;
                }
                final boolean newOwner=next != owner;
                if (newOwner) {
                    try { next.linkToDeath(death,0); }
                    catch (RemoteException e) { surface.release(); throw e; }
                }
                notifyVisible(false);
                if (newOwner) {
                    if (owner != null) owner.unlinkToDeath(death,0);
                } else if (owner != next) {
                    surface.release();
                    return false;
                }
                owner=next; serial=nextSerial; showing=false; Bridge.surface=surface;
                video.target(surface,width,height);
                widgetStatus("surface-sent");
                // The companion uses a synchronous acknowledgement; the stock launcher remains one-way.
                if (reply != null) reply.writeInt(1);
            }
            return true;
        }
    };

    public static synchronized void boot(Context context) {
        callerContext=context;
        if (loaded) return;
        boolean first = video == null;
        if (first) {
            String stage="Native receiver load";
            try {
                status("sys.ehr.java","");
                System.load("/data/nemesis/apps/homeroute/files/libhomeroutes.so");
                stage="Receiver bindings";
                if (!initialize()) throw new IllegalStateException("Receiver bindings unavailable");
                stage="Software decoder load";
                System.load("/data/nemesis/apps/homeroute/files/libhomeroutes_codec.so");
                stage="Renderer construction";
                video=new Video(context);
            } catch (LinkageError | RuntimeException e) {
                startupFailure(stage,e);
                return;
            }
        }
        publishSurfaceService(first);
    }

    private static synchronized void publishSurfaceService(boolean retryIfMissing) {
        if (loaded) return;
        try {
            Class<?> manager=Class.forName("android.os.ServiceManager");
            manager.getMethod("addService",String.class,IBinder.class).invoke(null,HomeSurface.SERVICE,service);
            // API19 addService logs RemoteException without propagating it.
            if (manager.getMethod("checkService",String.class).invoke(null,HomeSurface.SERVICE) != service) {
                // DiPO calls boot only on service creation; retry transient missing publication once.
                if (retryIfMissing) new Handler(Looper.getMainLooper()).postDelayed(new Runnable() {
                    public void run() { publishSurfaceService(false); }
                },1000);
                throw new IllegalStateException("Home surface service was not published");
            }
            loaded=true;
            if (rendererInitialized) enableReceiver();
            Log.i("HomeRoutes","Home surface service published");
        } catch (ReflectiveOperationException | LinkageError | RuntimeException e) {
            startupFailure("Surface service registration",e);
        }
    }

    public static void ended() {
        boolean stopNative;
        synchronized (Bridge.class) {
            stopping++;
            sessionOpen=false;
            notifyVisible(false);
            if (video != null) video.stop(session);
            stopNative=loaded;
        }
        // The worker calls back into Bridge while shutdown joins it.
        try { if (stopNative) shutdown(); }
        finally { synchronized (Bridge.class) { stopping--; } }
    }

    private static synchronized long started() {
        if (stopping != 0) return 0;
        notifyVisible(false);
        sessionOpen=true;
        return ++session;
    }

    static synchronized boolean active(long token) { return sessionOpen && token == session; }
    static synchronized long currentSession() { return session; }
    static synchronized boolean presentable(Surface target, long token) {
        return target != null && target == surface && sessionOpen && token == session;
    }
    static synchronized void visible(Surface target, long token, boolean value) {
        if (target != surface || token != session || (value && !sessionOpen)) return;
        notifyVisible(value);
    }
    static synchronized void requestReplacement(Surface failed) {
        if (owner != null && failed == surface) notifyHome(HomeSurface.REPLACE, false);
    }
    private static void notifyVisible(boolean value) {
        if (owner != null && showing != value) notifyHome(HomeSurface.VISIBILITY, value);
    }
    private static void notifyHome(int code, boolean value) {
        Parcel data=Parcel.obtain();
        try {
            data.writeInterfaceToken(HomeSurface.TOKEN); data.writeInt(serial); data.writeInt(value ? 1 : 0);
            owner.transact(code,data,null,IBinder.FLAG_ONEWAY); showing=value;
            widgetStatus(value ? "visible" : "hidden");
        } catch (RemoteException e) {
            owner.unlinkToDeath(death,0);
            owner=null; surface=null; showing=false;
            if (video != null) video.target(null,0,0);
            widgetStatus("disconnected");
        }
        finally { data.recycle(); }
    }
    private static void widgetStatus(String value) {
        if (CcncAccess.widgetMode()) status("sys.ehr.home",value);
    }

    static void failure(String where, Throwable error) { Log.e("HomeRoutes",where+" failed",error); }
    static void startupFailure(String where, Throwable error) {
        failure(where,error);
        status("sys.ehr.java",where+" failed");
    }
    static void status(String key, String value) {
        // Boot logcat can be lost before wireless ADB returns; leave native failure detail intact.
        try {
            Class.forName("android.os.SystemProperties").getMethod("set",String.class,String.class)
                    .invoke(null,key,value);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
            Log.e("HomeRoutes","Java status unavailable",e);
        }
    }
    static synchronized void rendererReady() {
        rendererInitialized=true;
        if (loaded) enableReceiver();
    }
    private static void enableReceiver() {
        status("sys.ehr.java","");
        ready();
    }
    private static int frame(ByteBuffer header, ByteBuffer data, int nalLength, int width, int height, boolean first, long token) {
        Video current;
        synchronized (Bridge.class) {
            if (!active(token)) return -1;
            current=video;
        }
        return current == null ? -1 : current.frame(header,data,nalLength,width,height,first,token);
    }
    static synchronized void stopped(long token) {
        if (!active(token)) return;
        sessionOpen=false;
        notifyVisible(false);
        if (video != null) video.stop(token);
    }
    private static native boolean initialize();
    private static native void ready();
    private static native void shutdown();
}
