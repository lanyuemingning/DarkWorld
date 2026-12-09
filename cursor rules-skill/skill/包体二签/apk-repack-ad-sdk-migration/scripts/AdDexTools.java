import brut.androlib.src.SmaliBuilder;
import com.android.tools.smali.baksmali.Baksmali;
import com.android.tools.smali.baksmali.BaksmaliOptions;
import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.writer.builder.DexBuilder;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import java.nio.file.Files;
import java.nio.file.Path;

/** Standalone offline DEX operations; never creates or signs an APK. */
public final class AdDexTools {
    public static void main(String[] args) throws Exception {
        String mode = args[0];
        Path input = Path.of(args[1]);
        Path output = Path.of(args[2]);
        if (Files.exists(output)) throw new IllegalArgumentException("Output already exists");
        if (mode.equals("decode")) {
            var container = DexFileFactory.loadDexContainer(input.toFile(), new Opcodes(26, -1));
            var entry = container.getEntry(args[3]);
            if (entry == null && input.toString().endsWith(".dex") && container.getDexEntryNames().size() == 1) {
                entry = container.getEntry((String) container.getDexEntryNames().get(0));
            }
            if (entry == null) throw new IllegalArgumentException("Missing DEX entry");
            Files.createDirectories(output);
            var options = new BaksmaliOptions();
            options.localsDirective = true;
            options.sequentialLabels = true;
            options.debugInfo = true;
            Baksmali.disassembleDexFile((DexBackedDexFile) entry.getDexFile(), output.toFile(), 4, options);
        } else if (mode.equals("assemble")) {
            var assembler = new SmaliBuilder(input.toFile(), 26);
            var dex = new DexBuilder(new Opcodes(26, -1));
            int count = 0;
            try (var stream = Files.walk(input)) {
                for (Path file : stream.filter(p -> p.toString().endsWith(".smali")).sorted().toList()) {
                    assembler.buildFile(input.relativize(file).toString(), dex);
                    count++;
                }
            }
            var store = new FileDataStore(output.toFile());
            try { dex.writeTo(store); } finally { store.raf.close(); }
            System.out.println("Assembled classes: " + count);
        } else throw new IllegalArgumentException("Unknown mode");
    }
}
