package porter;

import java.io.File;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Keep the Store release's original DiPO hook fingerprints. Generate only
 * the newly added HomeRoute classes with Porter's own writer and assembler.
 */
public final class ReleaseDelta {
    public static void main(String[] args) throws Exception {
        if (args.length != 4) throw new IllegalArgumentException("baseline-delta stock-fp new-smali output-delta");
        File baseline = new File(args[0]);
        Fp.Delta old = Fp.read(baseline);
        String hook = "Lcom/daudio/app/dipo/telechips/CarPlayService;";
        String[] methods = {"onCreate()V", "onDestroy()V", "onSessionFinalized(I)V"};
        if (old.classes.isEmpty() || !old.classes.get(0).name.equals(hook))
            throw new IllegalStateException("Unexpected DiPO hook class");
        Fp.DCls stock = old.classes.get(0);
        if (stock.text != null || stock.steps.size() != methods.length)
            throw new IllegalStateException("Unexpected DiPO hook layout");
        for (int i = 0; i < methods.length; i++) {
            Fp.Step step = stock.steps.get(i);
            String expected = i == 0
                ? "invoke-static {p0}, Lev/homeroutes/Bridge;->boot(Landroid/content/Context;)V"
                : "invoke-static {}, Lev/homeroutes/Bridge;->ended()V";
            if (!step.kind.equals("M") || !step.key.equals(methods[i]) ||
                step.mod.repl.size() != 1 || step.mod.repl.get(0).size() != 1 ||
                !step.mod.repl.get(0).get(0).trim().equals(expected))
                throw new IllegalStateException("Unexpected hook: " + methods[i]);
        }
        for (int i = 1; i < old.classes.size(); i++) {
            Fp.DCls c = old.classes.get(i);
            if (c.text == null || !c.name.startsWith("Lev/homeroutes/"))
                throw new IllegalStateException("Unexpected stock mutation: " + c.name);
        }
        Map<String, Smali.Cls> reference = Smali.fromTexts(Main.unzipTree(new File(args[1])));
        if (!reference.containsKey(hook)) throw new IllegalStateException("DiPO stock fingerprint absent");
        Map<String, String> added = new LinkedHashMap<String, String>();
        for (Map.Entry<String, String> e : Main.readTree(new File(args[2])).entrySet()) {
            String path = e.getKey();
            if (!path.startsWith("ev/homeroutes/")) throw new IllegalStateException("Unexpected new class: " + path);
            if (path.startsWith("ev/homeroutes/HomeSurface")) continue;
            // No new direct references to OEM classes may be introduced by the release-only mode.
            if (e.getValue().contains("Lcom/daudio/") || e.getValue().contains("Lcom/android/launcher3/"))
                throw new IllegalStateException("Requires full firmware build to verify new OEM references");
            added.put(path, Smali.noNotes(e.getValue()));
        }
        for (String name : new String[] {"Bridge", "Video", "CcncAccess", "Viewport"})
            if (!added.containsKey("ev/homeroutes/" + name + ".smali"))
                throw new IllegalStateException("Missing compiled ccNC class: " + name);
        // Assemble all newly generated classes with the actual API-17 Porter assembler.
        Dex.assemble(added, 17);
        Map<String, Smali.Cls> classes = Smali.fromTexts(added);
        for (String descriptor : classes.keySet())
            if (reference.containsKey(descriptor)) throw new IllegalStateException("New class collides with stock: " + descriptor);
        if (!classes.get("Lev/homeroutes/Bridge;").methods().containsKey("boot(Landroid/content/Context;)V") ||
            !classes.get("Lev/homeroutes/Bridge;").methods().containsKey("ended()V"))
            throw new IllegalStateException("Bridge no longer implements stock hook entry points");
        String original = Py.readText(baseline);
        int firstNew = original.indexOf("\nN ");
        if (firstNew < 0 || !original.substring(0, firstNew).endsWith("\nE"))
            throw new IllegalStateException("Cannot isolate original hook records");
        String generated = Fp.delta(new LinkedHashMap<String, Smali.Cls>(), classes);
        String result = original.substring(0, firstNew + 1) + generated;
        for (String ref : new String[] {
            "R Lev/homeroutes/Bridge; boot(Landroid/content/Context;)V",
            "R Lev/homeroutes/Bridge; ended()V"})
            if (!result.contains("\n" + ref + "\n")) result += ref + "\n";
        File output = new File(args[3]);
        Py.writeText(output, result);
        Fp.Delta check = Fp.read(output);
        if (check.classes.size() != added.size() + 1 || !check.classes.get(0).name.equals(hook))
            throw new IllegalStateException("Regenerated Porter record count mismatch");
        System.out.println("Validated unchanged DiPO hooks and assembled " + added.size() + " new HomeRoute classes (API 17).");
    }
}
