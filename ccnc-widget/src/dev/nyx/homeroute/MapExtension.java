package dev.nyx.homeroute;

import android.os.Binder;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Parcel;
import android.os.RemoteException;
import android.util.Log;
import android.view.Surface;
import dev.ccnc.sdk.CcncExtension;

/** The ccNC provider only transports a Surface lease; the existing DiPO decoder owns all video. */
public final class MapExtension extends CcncExtension {
    private static final String MAP = "map", SERVICE = "homeroutes", TOKEN = "homeroutes.Surface";
    private final HandlerThread thread = new HandlerThread("HomeRoute-widget");
    private Handler worker;
    private Session active;
    private int generation;

    @Override public boolean onCreate() {
        thread.start();
        worker = new Handler(thread.getLooper());
        return super.onCreate();
    }

    @Override protected void onList(Catalog c) { c.liveWidget(MAP, "HomeRoute Map", 2, 2); }
    @Override protected Widget onWidget(String id) {
        return MAP.equals(id) ? new Widget().value("Waiting for Map").lines("Connect CarPlay", "").onTap() : null;
    }
    @Override protected boolean onTap(String id, String button) {
        if (!MAP.equals(id) || button != null || worker == null) return false;
        return worker.post(new Runnable() { @Override public void run() {
            Parcel data=Parcel.obtain(), reply=Parcel.obtain();
            try {
                IBinder receiver=lookup();
                data.writeInterfaceToken(TOKEN);
                if (receiver == null || !receiver.transact(3,data,reply,0) || reply.readInt()!=1)
                    Log.w("HomeRoute","CarPlay shortcut unavailable");
            } catch (RemoteException | ReflectiveOperationException | RuntimeException denied) {
                Log.w("HomeRoute","CarPlay shortcut unavailable",denied);
            } finally { reply.recycle(); data.recycle(); }
        } });
    }

    @Override protected synchronized boolean onSurfaceAttached(LiveSurface target) {
        if (!MAP.equals(target.id) || target.width < 1 || target.height < 1
                || target.width > 1920 || target.height > 1080 || worker == null) return false;
        // Own a separate parcelled Surface reference. SDK detach can release its reference
        // immediately while queued IPC cleans up ours and DiPO's copy.
        Parcel p = Parcel.obtain();
        Surface copy;
        try {
            target.surface.writeToParcel(p, 0);
            p.setDataPosition(0);
            copy = Surface.CREATOR.createFromParcel(p);
        } catch (RuntimeException invalid) { return false; }
        finally { p.recycle(); }
        if (copy == null || !copy.isValid()) {
            if (copy != null) copy.release();
            return false;
        }
        if (active != null) cancel(active);
        final Session session = new Session(target, copy);
        active = session;
        if (!worker.post(session)) {
            active = null; copy.release(); return false;
        }
        return true;
    }

    @Override protected synchronized void onSurfaceDetached(LiveSurface target) {
        if (active != null && active.target == target) cancel(active);
    }
    private void cancel(final Session s) {
        active = null;
        s.cancelled = true;
        worker.removeCallbacks(s);
        worker.post(new Runnable() { @Override public void run() { s.disconnect(); s.copy.release(); } });
    }
    private synchronized boolean current(Session s) { return active == s && !s.cancelled; }

    private static IBinder lookup() throws ReflectiveOperationException {
        return (IBinder) Class.forName("android.os.ServiceManager")
                .getMethod("checkService", String.class).invoke(null, SERVICE);
    }

    private final class Session implements Runnable {
        final LiveSurface target;
        final Surface copy;
        volatile boolean cancelled;
        Connection connection;
        int failures, replacements;
        Session(LiveSurface target, Surface copy) { this.target=target; this.copy=copy; }

        @Override public void run() {
            if (!current(this) || connection != null || !copy.isValid()) return;
            try {
                IBinder receiver = lookup();
                if (receiver != null) {
                    Connection next = new Connection(this, receiver, ++generation);
                    receiver.linkToDeath(next, 0);
                    connection = next;
                    Parcel data=Parcel.obtain(), reply=Parcel.obtain();
                    try {
                        data.writeInterfaceToken(TOKEN); data.writeInt(next.serial);
                        data.writeStrongBinder(next); data.writeInt(target.width); data.writeInt(target.height);
                        data.writeInt(1); copy.writeToParcel(data,0);
                        if (receiver.transact(1,data,reply,0) && reply.readInt() == 1) {
                            failures=0;
                            if (!current(this)) disconnect();
                            return;
                        }
                        Log.w("HomeRoute","Widget surface rejected; check matching package and signer");
                    } finally { reply.recycle(); data.recycle(); }
                }
            } catch (RemoteException | ReflectiveOperationException | RuntimeException unavailable) {
                Log.w("HomeRoute", "Widget receiver unavailable", unavailable);
            }
            disconnect();
            retry();
        }
        void retry() {
            if (current(this)) worker.postDelayed(this, Math.min(30000L, 1000L << Math.min(failures++,5)));
        }
        void disconnect() {
            target.ready(false);
            Connection old=connection;
            connection=null;
            if (old == null) return;
            Parcel data=Parcel.obtain();
            try {
                data.writeInterfaceToken(TOKEN); data.writeStrongBinder(old);
                old.receiver.transact(2,data,null,IBinder.FLAG_ONEWAY);
            } catch (RemoteException | RuntimeException ignored) { }
            finally {
                data.recycle();
                try { old.receiver.unlinkToDeath(old,0); } catch (RuntimeException ignored) { }
            }
        }
    }

    private final class Connection extends Binder implements IBinder.DeathRecipient {
        final Session session;
        final IBinder receiver;
        final int serial;
        Connection(Session session, IBinder receiver, int serial) { this.session=session; this.receiver=receiver; this.serial=serial; }
        @Override protected boolean onTransact(final int code, Parcel data, Parcel reply, int flags) {
            if (Binder.getCallingUid() != 1000 || (code != 1 && code != 2)) return false;
            data.enforceInterface(TOKEN);
            int generation=data.readInt();
            final boolean visible=data.readInt()!=0;
            if (generation != serial) return false;
            worker.post(new Runnable() { @Override public void run() {
                if (!current(session) || session.connection != Connection.this) return;
                if (code == 2) {
                    // ccNC owns the actual buffer queue; drop our stale lease, retry a
                    // bounded number of times, otherwise wait for a fresh host surface.
                    session.disconnect();
                    if (++session.replacements <= 3) session.retry();
                } else {
                    if (visible) session.replacements=0;
                    session.target.ready(visible);
                }
            } });
            return true;
        }
        @Override public void binderDied() {
            worker.post(new Runnable() { @Override public void run() {
                if (session.connection != Connection.this || !current(session)) return;
                session.disconnect(); session.retry();
            } });
        }
    }
}
