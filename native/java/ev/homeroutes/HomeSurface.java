package ev.homeroutes;

import android.content.Intent;
import android.graphics.SurfaceTexture;
import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.RemoteException;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup.MarginLayoutParams;
import android.widget.FrameLayout;

/** A sibling of the stock map, below the stock fade and vehicle artwork. */
public final class HomeSurface implements View.OnAttachStateChangeListener,
        TextureView.SurfaceTextureListener, Runnable {
    static final String SERVICE = "homeroutes";
    static final String TOKEN = "homeroutes.Surface";
    static final int VISIBILITY = 1, REPLACE = 2;
    private final TextureView original;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private TextureView overlay;
    private IBinder receiver;
    private IBinder.DeathRecipient receiverDeath;
    private boolean attached, replacementPending;
    private int generation;
    private String status;

    private final Binder callback = new Binder() {
        @Override protected boolean onTransact(final int code, Parcel data, Parcel reply, int flags) {
            if (Binder.getCallingUid() != 1000 || (code != VISIBILITY && code != REPLACE)) return false;
            data.enforceInterface(TOKEN);
            final int serial = data.readInt();
            final boolean visible = data.readInt() != 0;
            ui.post(new Runnable() { public void run() {
                if (serial == generation && overlay != null && receiver != null) {
                    if (code == REPLACE) {
                        // Only one fresh TextureView until a frame is presented or Home reattaches.
                        if (!replacementPending) {
                            replacementPending = true;
                            removeOverlay();
                            retry();
                        }
                        return;
                    }
                    if (visible) replacementPending = false;
                    overlay.setAlpha(visible ? 1f : 0f);
                    status(visible ? "visible" : "hidden");
                }
            }});
            return true;
        }
    };

    private HomeSurface(TextureView view) {
        original = view;
        view.addOnAttachStateChangeListener(this);
    }

    public static void install(TextureView view) { new HomeSurface(view); }

    public static boolean openMaps(View stock) {
        if (stock == null || !(stock.getParent() instanceof FrameLayout)) return false;
        FrameLayout parent = (FrameLayout) stock.getParent();
        int index = parent.indexOfChild(stock);
        if (index < 0) return false;
        View sibling = parent.getChildAt(index + 1);
        if (sibling == null) return false;
        Object tag = sibling.getTag();
        if (!(tag instanceof HomeSurface)) return false;
        HomeSurface owner = (HomeSurface) tag;
        if (owner.original != stock || owner.overlay != sibling
                || !sibling.isShown() || !(sibling.getAlpha() > 0f)) return false;
        IBinder receiver = owner.receiver;
        if (receiver == null || !receiver.isBinderAlive()) return false;

        // The OEM shortcut keeps DiPO's camera, emergency and screen checks in charge.
        Intent intent = new Intent("com.hkmc.intent.action.DIPO_CUSTOM_SHORTCUT")
                .setPackage("com.daudio.app.dipo")
                .putExtra("CarPlayMode", 1);
        try {
            stock.getContext().sendBroadcast(intent);
            return true;
        } catch (SecurityException denied) {
            return false;
        }
    }

    @Override public void onViewAttachedToWindow(View view) {
        attached = true;
        ui.post(this);
    }

    @Override public void onViewDetachedFromWindow(View view) {
        attached = false;
        replacementPending = false;
        ui.removeCallbacks(this);
        removeOverlay();
    }

    private void removeOverlay() {
        disconnect();
        final TextureView old = overlay;
        overlay = null;
        if (old != null) {
            old.setSurfaceTextureListener(null);
            old.setAlpha(0f);
            ui.post(new Runnable() { public void run() {
                if (old.getParent() instanceof FrameLayout) ((FrameLayout) old.getParent()).removeView(old);
            }});
        }
    }

    @Override public void run() {
        if (!attached) return;
        ui.removeCallbacks(this);
        if (overlay == null && original.getParent() instanceof FrameLayout
                && original.getLayoutParams() instanceof FrameLayout.LayoutParams) {
            FrameLayout parent = (FrameLayout) original.getParent();
            FrameLayout.LayoutParams stock = (FrameLayout.LayoutParams) original.getLayoutParams();
            FrameLayout.LayoutParams params = new FrameLayout.LayoutParams((MarginLayoutParams) stock);
            params.gravity = stock.gravity;
            overlay = new TextureView(original.getContext());
            overlay.setTag(this);
            overlay.setAlpha(0f);
            overlay.setOpaque(true);
            overlay.setClickable(false);
            overlay.setFocusable(false);
            overlay.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            overlay.setSurfaceTextureListener(this);
            parent.addView(overlay, parent.indexOfChild(original) + 1, params);
        }
        if (receiver == null) {
            try {
                final IBinder found = (IBinder) Class.forName("android.os.ServiceManager")
                        .getMethod("getService", String.class).invoke(null, SERVICE);
                if (found != null) {
                    IBinder.DeathRecipient death = new IBinder.DeathRecipient() {
                        public void binderDied() {
                            ui.post(new Runnable() { public void run() {
                                if (receiver == found) reconnect();
                            }});
                        }
                    };
                    found.linkToDeath(death, 0);
                    receiverDeath = death;
                    receiver = found;
                    if (overlay != null && overlay.isAvailable())
                        sendSurface(overlay.getSurfaceTexture(), overlay.getWidth(), overlay.getHeight());
                }
            } catch (ReflectiveOperationException e) {
                android.util.Log.e("HomeRoutes", "Surface service lookup failed", e);
                return;
            } catch (RemoteException e) { receiver = null; }
        }
        if (receiver == null) retry();
    }

    private boolean current(SurfaceTexture texture) {
        return texture != null && overlay != null && overlay.getSurfaceTexture() == texture;
    }

    private void sendSurface(SurfaceTexture texture, int width, int height) {
        if (receiver == null || !current(texture) || !validSize(width,height)) return;
        overlay.setAlpha(0f);
        Parcel data = Parcel.obtain();
        Surface surface = new Surface(texture);
        try {
            data.writeInterfaceToken(TOKEN);
            data.writeInt(++generation);
            data.writeStrongBinder(callback);
            data.writeInt(width); data.writeInt(height);
            data.writeInt(1); surface.writeToParcel(data, 0);
            receiver.transact(1, data, null, IBinder.FLAG_ONEWAY);
            status("surface-sent");
        } catch (RemoteException e) { reconnect(); }
        finally { surface.release(); data.recycle(); }
    }

    private void status(String value) {
        if (value.equals(status)) return;
        status=value;
        try {
            Class.forName("android.os.SystemProperties").getMethod("set",String.class,String.class)
                    .invoke(null,"sys.ehr.home",value);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
            android.util.Log.e("HomeRoutes","Home status unavailable",e);
        }
    }

    private void disconnect() {
        ++generation;
        if (overlay != null) overlay.setAlpha(0f);
        status("disconnected");
        if (receiver != null) {
            Parcel data = Parcel.obtain();
            try {
                data.writeInterfaceToken(TOKEN); data.writeStrongBinder(callback);
                receiver.transact(2, data, null, IBinder.FLAG_ONEWAY);
            } catch (RemoteException ignored) { /* The stock map is already visible. */ }
            finally {
                data.recycle();
                receiver.unlinkToDeath(receiverDeath, 0);
                receiver = null;
                receiverDeath = null;
            }
        }
    }

    private void retry() {
        ui.removeCallbacks(this);
        ui.postDelayed(this, 1000);
    }
    private void reconnect() {
        disconnect();
        if (attached) retry();
    }
    private static boolean validSize(int width, int height) {
        return width >= 1 && width <= 1920 && height >= 1 && height <= 1080;
    }
    @Override public void onSurfaceTextureAvailable(SurfaceTexture s, int w, int h) { sendSurface(s,w,h); }
    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture s, int w, int h) { sendSurface(s,w,h); }
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture s) {
        if (current(s)) { disconnect(); if (attached) ui.post(this); }
        return true;
    }
    @Override public void onSurfaceTextureUpdated(SurfaceTexture s) {}
}
