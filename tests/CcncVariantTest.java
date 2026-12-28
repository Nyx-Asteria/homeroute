package ev.homeroutes;

import java.util.Arrays;

public final class CcncVariantTest {
    private static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
    public static void main(String[] args) {
        byte[] cert={1,2,3}, other={1,2,4};
        String pin=CcncAccess.digest(cert), name=CcncAccess.PACKAGE;
        check(pin.length()==64, "SHA-256");
        check(CcncAccess.allowed(null,1000,""), "stock system UID");
        check(!CcncAccess.allowed(null,12345,""), "stock denies apps");
        check(!CcncAccess.allowed(null,1000,pin), "ccNC denies stock system UID");
        check(CcncAccess.matches(12345,new String[]{name},12345,cert,pin), "matching signer and package");
        check(!CcncAccess.matches(12345,new String[]{name},12345,other,pin), "wrong certificate");
        check(!CcncAccess.matches(12345,new String[]{name},12346,cert,pin), "wrong UID");
        check(!CcncAccess.matches(12345,new String[]{"attacker"},12345,cert,pin), "wrong package");
        check(!CcncAccess.matches(12345,new String[]{name,"other"},12345,cert,pin), "shared UID");
        check(!CcncAccess.matches(1000,new String[]{name},1000,cert,pin), "system UID denied");
        check(!CcncAccess.matches(12345,new String[]{name},12345,cert,"invalid"), "invalid pin");
        int[] out=new int[4];
        Viewport.fit(832,720,800,320,out);
        check(Arrays.equals(out,new int[]{215,0,369,320}),"wide widget fits full map");
        Viewport.fit(832,720,416,360,out);
        check(Arrays.equals(out,new int[]{0,0,416,360}),"matching ratio");
        Viewport.fit(832,720,250,500,out);
        check(Arrays.equals(out,new int[]{0,142,250,216}),"narrow widget fits full map");
        System.out.println("ccNC certificate identity and map viewport: 14 checks passed");
    }
}
