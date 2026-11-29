// Dump every match of a Version Tracking session as JSON lines, for comparison with Function ID and string
// candidates. args: SESSION_PATH OUT.jsonl   (SESSION_PATH as in the project, e.g. /vt-ep7-em5iii)
// Output holds addresses, correlator names and scores only. The project it reads holds firmware: private.
// @category Workbench
import ghidra.app.script.GhidraScript;
import ghidra.feature.vt.api.main.*;
import ghidra.framework.model.DomainFile;
import java.io.*;
import java.nio.charset.StandardCharsets;

public class WbVtDump extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] a = getScriptArgs();
        DomainFile file = state.getProject().getProjectData().getFile(a[0]);
        if (file == null) throw new IllegalArgumentException("no session " + a[0]);
        VTSession session = (VTSession) file.getDomainObject(this, false, false, monitor);
        int count = 0;
        try (Writer w = new BufferedWriter(new OutputStreamWriter(new FileOutputStream(a[1]), StandardCharsets.UTF_8))) {
            for (VTMatchSet set : session.getMatchSets()) {
                String correlator = set.getProgramCorrelatorInfo().getName();
                for (VTMatch m : set.getMatches()) {
                    VTAssociation as = m.getAssociation();
                    if (as.getType() != VTAssociationType.FUNCTION) continue;
                    w.write("{\"correlator\":\"" + correlator + "\",\"source\":\"0x" + as.getSourceAddress()
                            + "\",\"dest\":\"0x" + as.getDestinationAddress() + "\",\"similarity\":"
                            + m.getSimilarityScore().getScore() + ",\"confidence\":" + m.getConfidenceScore().getScore()
                            + ",\"status\":\"" + as.getStatus() + "\"}\n");
                    count++;
                }
            }
        } finally {
            session.release(this);
        }
        println("WB_VT {\"matches\":" + count + "}");
    }
}
