package android.os;
/** Test-only checked IPC failure; production compiles against the Android SDK. */
public class RemoteException extends Exception {
    public RemoteException(String message) { super(message); }
}
