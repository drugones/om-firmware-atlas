// Seed a fresh import before auto-analysis: the image entry, and every runtime address the Atlas records for
// this firmware. Documented function entries become functions; other addresses (hook sites, tables, data)
// become labels only. Each gets a plate comment naming its Atlas record, so pseudocode and listings point
// back to the public research. args: SEEDS.json  ([{"address","name","record_id","function"}], plus "entry")
// @category Workbench
import com.google.gson.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.symbol.SourceType;
import java.nio.file.*;

public class WbSeed extends GhidraScript {
    @Override
    public void run() throws Exception {
        JsonObject doc = JsonParser.parseString(Files.readString(Path.of(getScriptArgs()[0]))).getAsJsonObject();
        int functions = 0, labels = 0, skipped = 0;
        Address entry = toAddr(doc.get("entry").getAsString());
        disassemble(entry);
        if (getFunctionAt(entry) == null) createFunction(entry, "image_entry");
        currentProgram.getSymbolTable().addExternalEntryPoint(entry);
        for (JsonElement e : doc.getAsJsonArray("seeds")) {
            JsonObject s = e.getAsJsonObject();
            Address a = toAddr(s.get("address").getAsString());
            if (!currentProgram.getMemory().contains(a)) { skipped++; continue; }
            String name = s.get("name").getAsString();
            if (s.get("function").getAsBoolean()) {
                disassemble(a);
                if (getFunctionAt(a) == null && createFunction(a, name) == null) { skipped++; continue; }
                getFunctionAt(a).setName(name, SourceType.IMPORTED);
                currentProgram.getSymbolTable().addExternalEntryPoint(a);
                functions++;
            } else {
                createLabel(a, name, false, SourceType.IMPORTED);
                labels++;
            }
            String old = currentProgram.getListing().getComment(CodeUnit.PLATE_COMMENT, a);
            String note = "Atlas: " + s.get("record_id").getAsString();
            if (old == null || !old.contains(note))
                currentProgram.getListing().setComment(a, CodeUnit.PLATE_COMMENT, old == null ? note : old + "\n" + note);
        }
        println("WB_SEED {\"functions\":" + functions + ",\"labels\":" + labels + ",\"skipped\":" + skipped + "}");
    }
}
