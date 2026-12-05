# Firmware research workbench

For developers and agents studying OM / Olympus firmware. It is not part of the camera-owner website and
the Atlas itself never needs it. It turns the Atlas's firmware inventory into a working research
environment:

- the official update files, verified against the Atlas digests;
- a Ghidra project per firmware, analysed with one generic, pinned recipe;
- exports of every function: address, extent, name, Ghidra Function ID hashes, callers, callees, strings,
  data references and pseudocode;
- a private SQLite index over those exports, and a separate public index over the Atlas and every research
  repository it cites, with each firmware address those files mention;
- a Gortex graph of the Atlas and research repositories (code, docs sections and text, searchable across all
  of them), optionally a private Gortex graph of the pseudocode, and MCP servers for agents.

Restoring from a private cache and generating from scratch produce the same layout. The cache only saves
time.

## Set up

Needs Python 3.10+ with PyYAML (`pip install -r requirements.txt`), git, curl, tar, unzip, about 10 GB of
disk per three firmware, and 4 GB of RAM per parallel analysis. On Linux x86-64 the toolchain installs
itself (Ghidra 11.4.2, Temurin JDK 21, the MN103 module, Gortex, all pinned in
[config/toolchain.json](config/toolchain.json)). Elsewhere install Ghidra 11.4.2, a JDK 21 and Gortex
yourself, set `GHIDRA_HOME`, `JAVA_HOME` and `GORTEX`, then run `python workbench/workbench.py toolchain`:
it adds the pinned MN103 module to that Ghidra (git clone, copy into `Ghidra/Processors`, compile with
`support/sleigh`) and records it. `JAVA_HOME` must be the directory that holds `bin/java`; on macOS that
is the bundle's `Contents/Home` (`/usr/libexec/java_home -v 21` prints it for an installed JDK). A JDK unpacked
at `<workspace>/runtime/jdk-21.0.9+10` takes precedence over `JAVA_HOME`, and its macOS `Contents/Home` is
found automatically.

```sh
python workbench/workbench.py setup --camera "OM-5 Mark II" --camera OM-3
python workbench/workbench.py status
```

`setup` does this for each selected firmware, skipping any step that is already done:

1. If a private cache is configured and holds a compatible snapshot, restore it (seconds to a minute).
2. Otherwise find the update file (private stock folder, `--stock-dir`, `$OMFW_STOCK_DIR`, `~/Downloads`)
   or download it from OM's update server, which serves only each body's current release. The SHA-256
   must match the Atlas record, or the workbench's labelled observation where the record has none.
3. Decode the container, expand the main program, import it at its runtime base and run full analysis
   (15-40 minutes per firmware), then export (2-5 minutes).
4. Load the exports into the private index; clone or update the research repositories for those cameras
   and index them, including their Gortex graph (`--no-gortex` skips it). `--firmware-graph` also builds a
   private Gortex graph of the pseudocode. With a private cache, both graphs and the research index are
   restored from it first and then brought up to date.

Selection: `--camera` takes a camera name, Atlas id or model code (`"OM-5 Mark II"`, `om5-ii`, `E148`);
`--firmware` takes an Atlas firmware id (`om5-ii-1100`). Without either, everything the Atlas lists. Run
several analyses at once with `--jobs 2` or `3` if memory allows. Interrupted runs resume: rerun the same
command.

## Where things are

The workspace is `~/.cache/om-firmware-workbench` (override with `OMFW_WORKBENCH`). It must be outside
every git repository; the workbench refuses otherwise.

| Path | Content | Distribution |
|---|---|---|
| `private/stock/` | OM's update files | never |
| `private/analysis/<firmware>/projects/` | Ghidra project | never; private cache only |
| `private/analysis/<firmware>/export/` | functions, calls, strings, pseudocode, `meta.json` | never; private cache only |
| `private/analysis/<firmware>/inventory.json`, `state.json` | components, hashes, base, step state | private |
| `private/index/workbench.sqlite` | firmware-derived index | never |
| `private/gortex-home/` | Gortex graph of pseudocode | never |
| `public/repos/` | research repositories (shallow clones) | already public upstream |
| `public/index/research.sqlite` | public research index | only for licensed repositories |
| `public/gortex-home/` | Gortex graph of public research | as above |
| `runtime/` | public toolchain | public software |

## Ask questions

```sh
W="python workbench/workbench.py"
$W query function 0x60631f63 --fw em5-iii-1700    # Ghidra facts, Atlas records, research, cross-body candidates
$W query code atlas_fopen --fw em5-iii-1700       # pseudocode (names from Atlas records start with atlas_)
$W query equivalents atlas_malloc --fw om3-1100   # the same routine in other bodies (candidates)
$W query path 0x60518573 --to 0x60518381 --fw om3-1100    # shortest direct-call path
$W query research 0x60518615 --fw om3-1100        # public files mentioning addresses in this function
$W query patches 0x60518615 --fw om3-1100         # the same, limited to patch, hook and release files
$W query search '"LOOKS.BIN"' --scope research    # FTS5 over research | decomp | strings
```

An address argument means the function that contains it. Answers are JSON and label every relation:

| Label | Meaning | Treat as |
|---|---|---|
| `ghidra` | Ghidra's reference manager in the analysed project | evidence about the binary, incomplete (indirect calls, unreached code) |
| `atlas` | a reviewed Atlas record names this address for this firmware | sourced research |
| `fid-exact` | equal Ghidra Function ID full and specific hashes | strong candidate, verify |
| `fid-full` | same instruction shape, different constants | candidate, verify |
| `string-anchor` | both functions are the only users of the same rare string | candidate, verify |
| `text-mention` | an address string in a public file of a project for this camera | lead: check the file's firmware version |
| Gortex `calls`, `similar_to`, `semantically_related` | re-parsed or inferred from pseudocode | navigation only |

Empty results mean "not in the current analysis", never "absent from the firmware".

### When to go deeper than the index

The exports answer "where, who calls, what is similar, who wrote about it". Open Ghidra (or GNU
`objdump -m am33-2`) when a result will become a patch, a hook or a claim: exact instruction bytes and
operands, call-frame setup, indirect call targets, data-table extents, whether an address is padding, or
anything the pseudocode marks with `unaff_`, `extraout_` or a failed decompile. The project is at
`private/analysis/<firmware>/projects/` and opens read-only with
`analyzeHeadless <dir> <firmware> -process main.bin -readOnly -noanalysis`; caduceus-om5's
`tools/ghidra/query.py` scripts work on it unchanged.

### Searching the research repositories

Two indexes cover the same public files and answer different questions:

- **Gortex** (`om-research-graph` below): "where is this implemented" and "which document discusses this".
  `search_symbols` finds definitions in code across all repositories; with `corpus: "docs"` it ranks
  Markdown *sections* for a natural-language question ("Live ND boot loop" returns the Live ND and boot
  sections of three projects); `search_text` greps every file and reports the enclosing symbol.
- **The workbench FTS index** (`query search --scope research`, `query research`, `query patches`):
  every mention, every firmware address each file mentions, scoped to the projects of the camera whose
  firmware you are studying, and linked to the function that contains it.

## Agents and MCP

Any agent can use the CLI. For MCP clients, the workbench server and Gortex (one instance per scope):

```json
{"mcpServers": {
  "om-workbench": {"command": "python", "args": ["workbench/workbench.py", "mcp"]},
  "om-research-graph": {"command": "python", "args": ["workbench/workbench.py", "mcp", "--server", "gortex", "--scope", "public"]},
  "om-firmware-graph": {"command": "python", "args": ["workbench/workbench.py", "mcp", "--server", "gortex", "--scope", "private"]}
}}
```

Do not commit such a file into a public repository with private paths in it, and never expose the
private servers over a network.

## The private cache (optional)

```sh
$W cache configure https://github.com/OWNER/PRIVATE-REPO   # stored in the workspace, never in a repository
$W cache status
$W setup --camera OM-3 --save                              # generate if needed, then save
$W cache save --firmware om3-1100
$W cache save-bundle research                              # research index + research Gortex graph
$W cache save-bundle firmware-graph                        # the private pseudocode Gortex graph
```

`OMFW_PRIVATE_CACHE` overrides the configured remote. Saving checks GitHub's view of the repository and
refuses a public one; when visibility cannot be checked it needs `--confirmed-private`. Snapshots are
branches `workbench/<firmware>/<compat-key>/g<NNNN>` with a `.tar.gz` split into 95 MB parts and
`manifest.json` pushed last; restore checks every part, the stock and program SHA-256 and the function
count. The compat key covers the recipe and toolchain, so a recipe change makes old snapshots
incompatible rather than silently stale. In Claude Code cloud sessions the cache repository must be
attached to the session.

## Keeping up to date

```sh
$W update                         # new Atlas firmware records, new OM releases, changed research repositories
$W update --apply                 # re-sync and re-index only the repositories that changed
                                  # and list the firmware addresses they newly mention, with the
                                  # analysed function each falls in
$W update --apply --analyse-new   # also set up firmware records that are new to this workspace
$W status --remote                # coverage, failures, cache contents and upstream freshness
```

Automation: run `update` on a schedule only where the workspace is private. Never run firmware steps in
public CI: CI logs, caches and artefacts are public. The Atlas's own scheduled freshness job stays
firmware-free.

## Contributing findings

Findings go back to the Atlas through its normal routes ([AGENTS.md](../AGENTS.md)): publish the work
in your own project, then add a source and, for an address, a reference record scoped to camera,
firmware and address space. Reference records are what the workbench links to functions and uses as
analysis seeds, so a merged record improves every later analysis. Cite a Ghidra observation as
`method: static-analysis` and say which recipe and toolchain produced it. Never put pseudocode, firmware
bytes or decompiled listings in a record, issue or PR; addresses, names and your own explanation are fine.

## Files

- [workbench.py](workbench.py): CLI. [wb/](wb/): catalogue, acquisition, container decoding, analysis,
  indexes, queries, cache, Gortex, MCP.
- [ghidra/](ghidra/): `WbSeed.java` (seeds from Atlas records) and `WbExport.java` (one-pass export).
- [config/](config/): toolchain pins, labelled observations and analysis overrides.
- [PLAN.md](PLAN.md), [HANDOVER.md](HANDOVER.md), [VALIDATION.md](VALIDATION.md).
- Tests: `tests/test_workbench.py` in the Atlas suite (no firmware needed).
