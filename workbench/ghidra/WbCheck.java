// Print the identity of the saved program, for checking a restored project against its manifest.
// @category Workbench
import ghidra.app.script.GhidraScript;

public class WbCheck extends GhidraScript {
    @Override
    public void run() throws Exception {
        println("WB_CHECK {\"program_sha256\":\"" + currentProgram.getExecutableSHA256() + "\",\"functions\":"
                + currentProgram.getFunctionManager().getFunctionCount() + ",\"language\":\""
                + currentProgram.getLanguageID() + "\"}");
    }
}
