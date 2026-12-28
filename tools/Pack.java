package porter;

import java.io.File;
import java.util.Map;
import java.util.LinkedHashMap;

/** Uses the installed Porter's own fingerprint/delta writer and porter as a build gate. */
public final class Pack {
    public static void main(String[] args) throws Exception {
        if (args.length != 5 && args.length != 6)
            throw new IllegalArgumentException("stock patched pack app apk [installed-tree]");
        Map<String,String> stock=Main.readTree(new File(args[0]));
        Map<String,String> patched=Main.readTree(new File(args[1]));
        for(Map.Entry<String,String> entry:stock.entrySet()) entry.setValue(Smali.noNotes(entry.getValue()));
        for(Map.Entry<String,String> entry:patched.entrySet()) entry.setValue(Smali.noNotes(entry.getValue()));
        File pack=new File(args[2]); String app=args[3];
        Fp.write(pack,app,stock,patched);
        StringBuilder resources=new StringBuilder();
        for(Map.Entry<String,String> entry:Arsc.resIds(new File(args[4])).entrySet())
            resources.append(entry.getKey()).append(' ').append(entry.getValue()).append('\n');
        Py.writeText(new File(pack,"ref/"+app+".res"),resources.toString());
        Map<String,Smali.Cls> reference=Smali.fromTexts(Fp.tree(Smali.fromTexts(stock)));
        Map<String,String> target=args.length == 6 ? Main.readTree(new File(args[5])) : stock;
        for(Map.Entry<String,String> entry:target.entrySet()) entry.setValue(Smali.noNotes(entry.getValue()));
        Fp.Delta delta=Fp.read(new File(pack,"delta/"+app+".delta"));
        Port.Result result=Fp.port(reference,delta,Smali.fromTexts(target),new LinkedHashMap<String,String>(),
            new Names(new LinkedHashMap<String,String>(),new LinkedHashMap<String,String>(),new LinkedHashMap<String,String>()));
        if(!result.conflicts.isEmpty()) throw new IllegalStateException(result.conflicts.toString());
        Map<String,String> assembled=new LinkedHashMap<String,String>(target); assembled.putAll(result.files);
        Dex.assemble(assembled,17);
        System.out.println(app+": "+(args.length == 6 ? "currently installed stack" : "stock firmware")
            +" fingerprint port and API-17 assembly passed");
    }
}
