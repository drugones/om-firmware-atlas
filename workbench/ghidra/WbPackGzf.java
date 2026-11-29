// Pack the current (analysed) program as a Ghidra zip file, so it can be imported next to another body's
// program in a scratch Version Tracking project. args: OUT.gzf. The file contains firmware: keep it private.
// @category Workbench
import ghidra.app.script.GhidraScript;
import ghidra.app.util.exporter.GzfExporter;
import java.io.File;

public class WbPackGzf extends GhidraScript {
    @Override
    public void run() throws Exception {
        File out = new File(getScriptArgs()[0]);
        boolean ok = new GzfExporter().export(out, currentProgram, null, monitor);
        println("WB_GZF {\"ok\":" + ok + ",\"bytes\":" + out.length() + "}");
    }
}
