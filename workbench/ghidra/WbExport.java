// Export an analysed program for the research workbench: functions, Function ID hashes, calls, strings,
// data references and (optionally) decompiled C, in one read-only pass.
//   args: OUT_DIR [-threads N] [-timeout S] [-decompile all|none] [-shard N] [-firmware ID]
// Writes OUT_DIR/{meta.json, functions.jsonl, calls.jsonl, strings.jsonl, decomp/NNNN.c, decomp-failures.jsonl}.
// Everything written here is derived from proprietary firmware: OUT_DIR must be private.
// Relationships come from Ghidra's reference manager: they are Ghidra's analysis, which is incomplete
// (indirect calls and code that auto-analysis never reached are missing), not proof of absence.
// @category Workbench
import ghidra.app.decompiler.*;
import ghidra.app.script.GhidraScript;
import ghidra.feature.fid.hash.FidHashQuad;
import ghidra.feature.fid.service.FidService;
import ghidra.program.model.address.*;
import ghidra.program.model.data.StringDataInstance;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import ghidra.util.task.TaskMonitor;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

public class WbExport extends GhidraScript {

    static String hex(Address a) { return a == null ? null : "0x" + a.toString(); }

    static String q(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (c < 0x20 || c > 0x7e) b.append(String.format("\\u%04x", (int) c));
                    else b.append(c);
            }
        }
        return b.append('"').toString();
    }

    static String arr(Collection<String> items) {
        StringBuilder b = new StringBuilder("[");
        boolean first = true;
        for (String s : items) { if (!first) b.append(','); b.append(q(s)); first = false; }
        return b.append(']').toString();
    }

    static Writer open(File f) throws IOException {
        return new BufferedWriter(new OutputStreamWriter(new FileOutputStream(f), StandardCharsets.UTF_8), 1 << 16);
    }

    @Override
    public void run() throws Exception {
        String[] a = getScriptArgs();
        if (a.length < 1) throw new IllegalArgumentException("WbExport.java OUT_DIR [options]");
        File out = new File(a[0]);
        int threads = Math.max(1, Runtime.getRuntime().availableProcessors() - 1), timeout = 30, shard = 250;
        boolean decompile = true;
        String firmware = "";
        for (int i = 1; i < a.length; i++) {
            if (a[i].equals("-threads")) threads = Integer.parseInt(a[++i]);
            else if (a[i].equals("-timeout")) timeout = Integer.parseInt(a[++i]);
            else if (a[i].equals("-shard")) shard = Integer.parseInt(a[++i]);
            else if (a[i].equals("-decompile")) decompile = a[++i].equals("all");
            else if (a[i].equals("-firmware")) firmware = a[++i];
            else throw new IllegalArgumentException("unknown option " + a[i]);
        }
        out.mkdirs();
        long started = System.currentTimeMillis();
        Listing listing = currentProgram.getListing();
        ReferenceManager refs = currentProgram.getReferenceManager();
        FunctionManager fm = currentProgram.getFunctionManager();
        FidService fid = new FidService();

        // Strings first, so functions can list the strings they reference.
        Map<Address, String> strings = new HashMap<>();
        Map<Address, Set<String>> stringUsers = new HashMap<>();
        for (Data d : listing.getDefinedData(true)) {
            if (monitor.isCancelled()) break;
            if (!StringDataInstance.isString(d)) continue;
            Object v = d.getValue();
            if (v == null) continue;
            String s = v.toString();
            if (s.length() < 3) continue;
            strings.put(d.getAddress(), s.length() > 400 ? s.substring(0, 400) : s);
        }

        List<Function> functions = new ArrayList<>();
        for (Function f : fm.getFunctions(true)) functions.add(f);
        Map<Function, Integer> shardOf = new HashMap<>();
        for (int i = 0; i < functions.size(); i++) shardOf.put(functions.get(i), i / shard);

        long calls = 0, fidHashed = 0;
        try (Writer fw = open(new File(out, "functions.jsonl")); Writer cw = open(new File(out, "calls.jsonl"))) {
            for (Function f : functions) {
                if (monitor.isCancelled()) break;
                Address entry = f.getEntryPoint();
                TreeSet<String> callees = new TreeSet<>(), callers = new TreeSet<>(), strs = new TreeSet<>(),
                        data = new TreeSet<>();
                int indirect = 0;
                for (Address src : refs.getReferenceSourceIterator(f.getBody(), true)) {
                    for (Reference r : refs.getReferencesFrom(src)) {
                        RefType t = r.getReferenceType();
                        Address to = r.getToAddress();
                        if (t.isCall()) {
                            Function callee = fm.getFunctionAt(to);
                            String target = callee != null ? hex(callee.getEntryPoint()) : hex(to);
                            callees.add(target);
                            cw.write("{\"from\":" + q(hex(entry)) + ",\"site\":" + q(hex(src)) + ",\"to\":" + q(target)
                                     + ",\"kind\":" + q(t.getName()) + ",\"resolved\":" + (callee != null) + "}\n");
                            calls++;
                        } else if (t.isData()) {
                            if (strings.containsKey(to)) {
                                strs.add(hex(to));
                                stringUsers.computeIfAbsent(to, k -> new TreeSet<>()).add(hex(entry));
                            } else if (data.size() < 64) data.add(hex(to));
                        }
                    }
                    Instruction ins = listing.getInstructionAt(src);
                    if (ins != null && ins.getFlowType().isCall() && ins.getFlowType().isComputed()) indirect++;
                }
                for (Reference r : refs.getReferencesTo(entry)) {
                    if (!r.getReferenceType().isCall()) continue;
                    Function caller = fm.getFunctionContaining(r.getFromAddress());
                    callers.add(caller != null ? hex(caller.getEntryPoint()) : hex(r.getFromAddress()));
                }
                String full = null, specific = null;
                int units = 0;
                try {
                    FidHashQuad h = fid.hashFunction(f);
                    if (h != null) {
                        full = String.format("%016x", h.getFullHash());
                        specific = String.format("%016x", h.getSpecificHash());
                        units = h.getCodeUnitSize();
                        fidHashed++;
                    }
                } catch (Exception e) { /* too small or undecodable: no hash */ }
                fw.write("{\"addr\":" + q(hex(entry)) + ",\"name\":" + q(f.getName())
                         + ",\"name_source\":" + q(f.getSymbol().getSource().toString())
                         + ",\"size\":" + f.getBody().getNumAddresses()
                         + ",\"end\":" + q(hex(f.getBody().getMaxAddress()))
                         + ",\"ranges\":" + f.getBody().getNumAddressRanges()
                         + ",\"thunk\":" + f.isThunk()
                         + ",\"fid_full\":" + q(full) + ",\"fid_specific\":" + q(specific) + ",\"fid_units\":" + units
                         + ",\"callees\":" + arr(callees) + ",\"callers\":" + arr(callers)
                         + ",\"indirect_calls\":" + indirect
                         + ",\"strings\":" + arr(strs) + ",\"data_refs\":" + arr(data)
                         + ",\"shard\":" + (decompile ? shardOf.get(f) : -1) + "}\n");
            }
        }
        try (Writer sw = open(new File(out, "strings.jsonl"))) {
            for (Map.Entry<Address, String> e : new TreeMap<>(strings).entrySet()) {
                Set<String> users = stringUsers.getOrDefault(e.getKey(), Collections.emptySet());
                sw.write("{\"addr\":" + q(hex(e.getKey())) + ",\"value\":" + q(e.getValue()) + ",\"functions\":" + arr(users) + "}\n");
            }
        }
        long exportMs = System.currentTimeMillis() - started;

        int ok = 0, failed = 0;
        long decompMs = 0;
        if (decompile) {
            long t0 = System.currentTimeMillis();
            File dir = new File(out, "decomp");
            dir.mkdirs();
            final int to = timeout;
            final String fwid = firmware;
            int shards = (functions.size() + shard - 1) / shard;
            ExecutorService pool = Executors.newFixedThreadPool(threads);
            ThreadLocal<DecompInterface> local = ThreadLocal.withInitial(() -> {
                DecompInterface d = new DecompInterface();
                DecompileOptions o = new DecompileOptions();
                d.setOptions(o);
                d.toggleCCode(true);
                d.toggleSyntaxTree(false);
                d.openProgram(currentProgram);
                return d;
            });
            List<Future<int[]>> jobs = new ArrayList<>();
            List<String> failures = Collections.synchronizedList(new ArrayList<>());
            for (int s = 0; s < shards; s++) {
                final int index = s;
                final List<Function> part = functions.subList(s * shard, Math.min(functions.size(), (s + 1) * shard));
                jobs.add(pool.submit(() -> {
                    int good = 0, bad = 0;
                    DecompInterface d = local.get();
                    File file = new File(dir, String.format("%04d.c", index));
                    File tmp = new File(dir, String.format("%04d.c.tmp", index));
                    try (Writer w = open(tmp)) {
                        w.write("/* Ghidra pseudocode, firmware " + fwid + ", shard " + index
                                + ". Inferred by the decompiler: not source code and not verified. PRIVATE. */\n\n");
                        for (Function f : part) {
                            DecompileResults r = d.decompileFunction(f, to, TaskMonitor.DUMMY);
                            w.write("/* @function " + hex(f.getEntryPoint()) + " " + f.getName() + " */\n");
                            if (r != null && r.decompileCompleted() && r.getDecompiledFunction() != null) {
                                w.write(r.getDecompiledFunction().getC());
                                w.write("\n");
                                good++;
                            } else {
                                String why = r == null ? "no result" : r.getErrorMessage();
                                w.write("/* decompile failed: " + (why == null ? "" : why.replace("*/", "* /").trim()) + " */\n\n");
                                failures.add("{\"addr\":" + q(hex(f.getEntryPoint())) + ",\"error\":" + q(why) + "}");
                                bad++;
                            }
                        }
                    }
                    tmp.renameTo(file);
                    return new int[] {good, bad};
                }));
            }
            for (Future<int[]> j : jobs) { int[] r = j.get(); ok += r[0]; failed += r[1]; }
            pool.shutdown();
            try (Writer ff = open(new File(out, "decomp-failures.jsonl"))) {
                for (String s : failures) ff.write(s + "\n");
            }
            decompMs = System.currentTimeMillis() - t0;
        }

        long instructions = listing.getNumInstructions();
        try (Writer mw = open(new File(out, "meta.json"))) {
            mw.write("{\"schema\":\"om-workbench-export/1\",\"firmware\":" + q(firmware)
                     + ",\"program\":" + q(currentProgram.getName())
                     + ",\"program_sha256\":" + q(currentProgram.getExecutableSHA256())
                     + ",\"language\":" + q(currentProgram.getLanguageID().toString())
                     + ",\"image_base\":" + q(hex(currentProgram.getImageBase()))
                     + ",\"ghidra_version\":" + q(ghidra.framework.Application.getApplicationVersion())
                     + ",\"functions\":" + functions.size() + ",\"instructions\":" + instructions
                     + ",\"calls\":" + calls + ",\"strings\":" + strings.size() + ",\"fid_hashed\":" + fidHashed
                     + ",\"decompiled\":" + ok + ",\"decompile_failed\":" + failed
                     + ",\"decompile_timeout_s\":" + timeout + ",\"threads\":" + threads
                     + ",\"export_ms\":" + exportMs + ",\"decompile_ms\":" + decompMs + "}\n");
        }
        println("WB_EXPORT {\"functions\":" + functions.size() + ",\"decompiled\":" + ok + ",\"failed\":" + failed
                + ",\"export_ms\":" + exportMs + ",\"decompile_ms\":" + decompMs + "}");
    }
}
