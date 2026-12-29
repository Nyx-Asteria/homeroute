package android.view;

import android.os.Parcel;
import android.os.Parcelable;

/** Models separate parcelled references to one buffer queue (not actual graphics). */
public final class Surface implements Parcelable {
    public final Object buffer;
    public boolean released;
    public Surface() { this(new Object()); }
    private Surface(Object buffer) { this.buffer=buffer; }
    public boolean isValid() { return !released; }
    public void release() { if (released) throw new AssertionError("double release"); released=true; }
    public int describeContents() { return 0; }
    public void writeToParcel(Parcel p,int flags) {
        if (released) throw new AssertionError("use after release");
        p.writeValue(buffer);
    }
    public static final Parcelable.Creator<Surface> CREATOR=new Parcelable.Creator<Surface>() {
        public Surface createFromParcel(Parcel p) { return new Surface(p.readValue(null)); }
        public Surface[] newArray(int count) { return new Surface[count]; }
    };
}
