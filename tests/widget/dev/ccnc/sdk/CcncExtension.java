package dev.ccnc.sdk;

import android.view.Surface;

/** Test boundary for the actual ccNC SDK: no Android ContentProvider runtime on the host. */
public abstract class CcncExtension {
    public class LiveSurface {
        public final String id;
        public final Surface surface;
        public final int width,height;
        public boolean ready;
        public LiveSurface(String id, Surface surface,int width,int height) {
            this.id=id; this.surface=surface; this.width=width; this.height=height;
        }
        public void ready(boolean visible) { ready=visible; }
    }
    public static class Catalog { public Catalog liveWidget(String id,String name,int min,int preferred) { return this; } }
    public static class Widget {
        public Widget value(String value) { return this; }
        public Widget lines(String a,String b) { return this; }
        public Widget onTap() { return this; }
    }
    public boolean onCreate() { return true; }
    protected abstract void onList(Catalog c);
    protected abstract Widget onWidget(String id);
    protected abstract boolean onTap(String id,String button);
    protected abstract boolean onSurfaceAttached(LiveSurface target);
    protected abstract void onSurfaceDetached(LiveSurface target);
}
