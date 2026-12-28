package dev.nyx.homeroute;

import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.Parcel;
import android.os.RemoteException;
import android.os.ServiceManager;
import android.view.Surface;
import dev.ccnc.sdk.CcncExtension.LiveSurface;
import java.lang.reflect.Field;

public final class WidgetTransportTest {
    private static final String TOKEN="homeroutes.Surface";
    static int checks;
    static void check(boolean ok,String why) { checks++; if (!ok) throw new AssertionError(why); }
    static class Receiver extends Binder {
        IBinder callback; IBinder.DeathRecipient death;
        Surface surface; int serial, width, height, attaches, detaches, taps;
        boolean deny;
        @Override public void linkToDeath(IBinder.DeathRecipient d,int flags) { death=d; }
        @Override public boolean unlinkToDeath(IBinder.DeathRecipient d,int flags) {
            if (death==d) death=null; return true;
        }
        @Override protected boolean onTransact(int code,Parcel data,Parcel reply,int flags) {
            data.enforceInterface(TOKEN);
            if (code==1) {
                if (deny) return false;
                serial=data.readInt(); callback=data.readStrongBinder();
                width=data.readInt(); height=data.readInt(); check(data.readInt()==1,"surface present");
                surface=Surface.CREATOR.createFromParcel(data); attaches++; reply.writeInt(1); return true;
            } else if (code==2) {
                if (data.readStrongBinder()==callback) {
                    detaches++; if (surface!=null && !surface.released) surface.release();
                }
                return true;
            } else if (code==3) { taps++; reply.writeInt(1); return true; }
            return false;
        }
        void emit(IBinder owner,int seq,boolean visible) throws RemoteException {
            Parcel p=Parcel.obtain();
            try {
                p.writeInterfaceToken(TOKEN);p.writeInt(seq);p.writeInt(visible?1:0);
                owner.transact(1,p,null,IBinder.FLAG_ONEWAY);
            } finally { p.recycle(); }
        }
    }
    public static void main(String[] args) throws Exception {
        MapExtension extension=new MapExtension(); check(extension.onCreate(),"provider created");
        Field f=MapExtension.class.getDeclaredField("worker");f.setAccessible(true);
        Handler worker=(Handler)f.get(extension);
        Surface original=new Surface();
        LiveSurface first=extension.new LiveSurface("map",original,800,320);
        check(extension.onSurfaceAttached(first),"accepts first lease"); worker.runAll();
        check(!first.ready,"fallback when service missing");
        Receiver one=new Receiver();ServiceManager.service=one;worker.runDelayed();
        check(one.attaches==1 && one.width==800 && one.height==320,"late service attaches negotiated target");
        check(one.surface!=original && one.surface.buffer==original.buffer,"parcel shares only buffer queue");
        IBinder old=one.callback;int oldSeq=one.serial;
        Binder.callingUid=12345;one.emit(old,oldSeq,true);Binder.callingUid=1000;worker.runAll();
        check(!first.ready,"untrusted callback ignored");
        one.emit(old,oldSeq+1,true);worker.runAll();check(!first.ready,"wrong generation ignored");
        one.emit(old,oldSeq,true);worker.runAll();check(first.ready,"first frame visible");
        LiveSurface second=extension.new LiveSurface("map",new Surface(),1000,400);
        extension.onSurfaceDetached(first);original.release();
        check(extension.onSurfaceAttached(second),"replacement accepted");worker.runAll();
        check(one.detaches==1 && one.attaches==2 && one.width==1000,"old detach before replacement");
        one.emit(old,oldSeq,true);worker.runAll();check(!second.ready,"stale callback cannot show replacement");
        one.emit(one.callback,one.serial,true);worker.runAll();check(second.ready,"new surface ready");
        one.emit(one.callback,one.serial,false);worker.runAll();check(!second.ready,"disconnect hides video");
        one.emit(one.callback,one.serial,true);worker.runAll();check(second.ready,"map resumes");
        IBinder.DeathRecipient death=one.death;ServiceManager.service=null;death.binderDied();worker.runAll();
        check(!second.ready,"process death falls back");
        Receiver two=new Receiver();ServiceManager.service=two;worker.runDelayed();
        check(two.attaches==1 && two.width==1000,"recovery reuses same lease");
        two.emit(two.callback,two.serial,true);worker.runAll();check(second.ready,"recovered visibility");
        check(extension.onTap("map",null),"tap scheduled");worker.runAll();check(two.taps==1,"fixed OEM shortcut forwarded");
        extension.onSurfaceDetached(second);second.surface.release();worker.runAll();
        check(two.detaches==1 && !second.ready,"clean final removal");
        LiveSurface cancelled=extension.new LiveSurface("map",new Surface(),800,320);
        check(extension.onSurfaceAttached(cancelled),"pending lease accepted");extension.onSurfaceDetached(cancelled);cancelled.surface.release();
        worker.runAll();check(two.attaches==1,"detached before queued attach cannot send");
        System.out.println("ccNC widget transport: "+checks+" checks passed");
    }
}
