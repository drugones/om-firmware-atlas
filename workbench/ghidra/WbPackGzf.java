// Pack the current (analysed) program as a Ghidra zip file, so it can be imported next to another body's
// program in a scratch Version Tracking project. args: OUT.gzf. The file contains firmware: keep it private.
// @category Workbench
import ghidra.app.script.GhidraScript;
import java.io.File;

public class WbPackGzf extends GhidraScript {
    @Override
    public void run() throws Exception {
        File out = new File(getScriptArgs()[0]);
        // The saved database, not the open copy: headless scripts may leave the open program marked changed.
        currentProgram.getDomainFile().packFile(out, monitor);
        println("WB_GZF {\"ok\":" + out.isFile() + ",\"bytes\":" + out.length() + "}");
    }
}
