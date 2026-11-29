# Workbench validation

Measured 2026-11-28/29 in a Linux cloud container (4 cores, 15 GB RAM), Ghidra 11.4.2, MN103 module
`01fc392`, Gortex v0.64.11. Tokens are ceil(UTF-8 bytes / 4) of an answer, the Atlas's convention, not
measured model usage. Results hold addresses, names and metrics only.

## Acquisition and identity

All 11 bodies the Atlas lists answered OM's update server with the release the Atlas records. Every
downloaded file matched its Atlas SHA-256 where the record has one (E139, E137, E120, E101, E122,
E148). Four records have none; their observed digests are in `config/acquisition-observed.json`, labelled
as observations. The E-M10 Mark IV (E140) has a camera record but no firmware record, so it is reported
as a gap and not analysed.

Container decoding matched caduceus-om5's decoder byte for byte on E148 (expanded image
`7ae7d4c6…1c61`, the program SHA-256 of the existing cached project). The E-PM2 (E101) container
stops parsing at `0x2940000`: its main component decodes, the rest is reported as unsupported.

Runtime bases: six come from Atlas records. A string-pointer score (the share of in-image pointers that
land on string starts) is 0.05-0.12 at the right base and at most 0.015 at wrong ones; a
pointer-minus-string-offset histogram recovers the recorded bases exactly (E148 `0x60021020`, E101
`0x7e421020`) and gives `0x7d991020` for the E-M10 (E113), which matches none of the others. Inferred
bases are labelled in `config/targets.json`. After analysis, the inferred E-M10 base scored 0.179 against the full image (732 of 4,090
pointers land on string starts), the highest of any body, and gave 43,281 functions.

## Coverage: every Atlas firmware record

All ten firmware records were acquired, verified, analysed with `flat-main/1`, exported, indexed and saved
to the private cache in one night, three analyses at a time on 4 cores (so times include contention).
"Atlas addresses in functions" counts runtime addresses from Atlas reference records that fall inside an
analysed function; the rest are tables, data, free space, or code that auto-analysis did not turn into a
function (for example the OM-3 half-press hook at `0x60415216`, reported as `unmapped`). Base "config"
means `config/targets.json` (inference or caduceus-om5), "record" an Atlas reference record.

| Firmware | Base (source) | Functions | Decompile failures | Atlas addresses in functions | Analysis s | Export s | Cache MB |
|---|---|---|---|---|---|---|---|
| em1-iii-1600 | `0x60021020` (config) | 51174 | 35 | 0 / 0 | 1245 | 317 | 115 |
| em10-1400 | `0x7d991020` (config) | 43281 | 1 | 0 / 0 | 887 | 289 | 83 |
| em10-ii-1400 | `0x60021020` (record) | 42475 | 0 | 1 / 8 | 959 | 190 | 83 |
| em5-iii-1700 | `0x60021020` (record) | 47250 | 4 | 27 / 37 | 751 | 341 | 105 |
| ep7-1100 | `0x60020020` (record) | 49820 | 93 | 7 / 13 | 936 | 1276 | 111 |
| epm2-1600 (container partly parsed) | `0x7e421020` (record) | 43410 | 1 | 1 / 1 | 666 | 217 | 73 |
| om3-1100 | `0x60021020` (config) | 53957 | 1 | 12 / 21 | 1080 | 379 | 128 |
| om5-1200 | `0x60021020` (record) | 50150 | 0 | 1 / 4 | 1074 | 340 | 116 |
| om5-ii-1100 | `0x60021020` (config) | 50621 | 1 | 5 / 12 | 1442 | 318 | 116 |
| pen-f-3101 | `0x60021020` (record) | 43281 | 1 | 5 / 8 | 887 | 201 | 87 |

PEN-F and E-M10 having equal function counts and analysis times is a coincidence: instructions (2,593,446
against 2,579,866), calls, strings, bases and program SHA-256 all differ. E-P7's long export comes from one
shard of very large functions (93 decompile timeouts at 30 s). Total cache: about 1.0 GB of analyses
plus the two index bundles (326 MB research, 310 MB firmware graph).

## Gortex

**Pseudocode (E148, 5,000 functions, 20 shards).** Indexed in about 5 s: 5,020 nodes, 30,640 edges. Its
call edges against Ghidra's direct calls between the same functions: 11,590 Ghidra pairs, 11,571 Gortex
pairs, 11,537 common, **recall 0.995, precision 0.997**. The few differences are tail calls the decompiler
prints as calls and calls it removes as dead code. This agreement is expected: the pseudocode names
Ghidra's own call targets, so Gortex re-derives Ghidra's graph and adds no binary evidence. It also adds
inferred `similar_to` (124) and `semantically_related` (44) edges, which are leads only.

**Full firmware (E-M5 III, 47,250 functions).** 56 s to index, 455 MB store (47,433 nodes, 335,811 edges),
against 4 s and about 100 MB for the same firmware in SQLite. Direct callers of the Atlas-documented `fopen`
(`0x60631f63`): Gortex 28, Ghidra 28, all common. `get_callers` returns a three-hop neighbourhood (84 edges,
47 KB); the workbench's whole `query function` answer, with research mentions and cross-body candidates, is
4.8 KB.

**Public research (18 repositories).** 356 s, 1.3 GB store, against 35 s and 302 MB for the SQLite FTS
index of the same files. Scoping matters: a Gortex session opened inside one repository sees only that
repository, so the workbench runs Gortex from the directory that contains all of them (a first comparison
run from the Atlas checkout searched only the Atlas, and is discarded). Correctly scoped:

| Term | Gortex `search_symbols` | SQLite FTS (files, repositories) |
|---|---|---|
| `scheap_phyalloc` | 8 symbols in 2 repos, 4 KB | 12 files in 4 repos |
| `color_builder` | 1 symbol (fishcu) | 136 files in 6 repos |
| `fopen` | 19 symbols in 5 repos, 9 name matches, 9.7 KB | 254 files in 13 repos |
| `malloc` | 16 symbols in 4 repos, 6 name matches | 357 files in 13 repos |

That table compares Gortex's *symbol* search only. Gortex indexes more than code symbols, and its other
two search modes change the picture:

| Term | Gortex `search_text` (files, repos) | SQLite FTS (files, repos) |
|---|---|---|
| `scheap_phyalloc` | 13 files, 5 repos (1.0 s) | 12 files, 4 repos |
| `color_builder` | 137 files, 7 repos, 30 hits with enclosing symbol (1.0 s) | 136 files, 6 repos |
| `0x60518615` | 182 files, 5 repos (6.8 s) | 182 files, 5 repos |
| `LOOKS.BIN`, `Live ND` | truncated by its response budget (164 and 144 rows) | 543 and 150 files |

`search_text` reaches the same files as FTS and, for code, names the enclosing function. `search_symbols`
with `corpus: "docs"` ranks Markdown *sections* across repositories for a natural-language question,
which the FTS index (ranking whole files) does not: "Live ND boot loop" returns the Live ND sections of
olympus-firmware-notes, tadejs/caduceus-om5 and caduceus-ep7 and the notes' boot-and-sections page;
"focus stacking lens check" returns the feature, patch and technical pages for it.

**Decision (revised after this test).** For the research repositories, Gortex is the default search
layer: `setup` builds its graph (`--no-gortex` skips it) and the private cache keeps it as the `research`
bundle. The FTS index stays for what Gortex does not do: every firmware address mentioned in every
file, scoped to the camera's projects and linked to the containing function (`query research`,
`query patches`). For pseudocode, Gortex re-derives Ghidra's graph exactly and adds nothing Ghidra's
exports lack, so the firmware graph is opt-in (`--firmware-graph`) for agents that prefer its tools;
the cache keeps it as the `firmware-graph` bundle. Gortex's inferred edges are never treated as evidence.

## Restore and initialisation

| Path | What ran | Time |
|---|---|---|
| Existing workflow, E148 (caduceus-om5 `cache.py restore`) | restore of one project | 22 s |
| Workbench save, E-M5 III | 2 parts, 104.9 MB (project 372 MB + exports 86 MB unpacked) | 36 s |
| Workbench save, OM-3 | 127.6 MB | 38 s |
| Restore into a new workspace on the same host, E-M5 III | toolchain install (about 55 s), verified restore 19 s, index 3 s | 79 s total |
| **Fresh container** (`validation/fresh-container.sh restore em5-iii-1700`): stock `python:3.12` image, public clone of the Atlas branch, nothing mounted from the host but the proxy CA | clone + dependencies 9 s; setup 103 s (toolchain, restore 31 s, clone and index the camera's research repositories); first query under 1 s | **about 2 minutes** |
| Fresh analysis instead (no cache), same body | analysis 751 s + export 341 s, here with three analyses competing for 4 cores | about 18 minutes |

| **Fresh container, the next session's setup**: `setup --camera om5-ii --camera om3 --firmware-graph` | OM-5 Mark II and OM-3 restored (14-15 s each), plus E-M5 III and OM-5 which the firmware graph covers (13-14 s each); research bundle 53 s; firmware graph 26 s; toolchain and Gortex installs | **setup 225-263 s**; first workbench query under 1 s; first Gortex query 160 s (the daemon warms the restored 1.4 GB research graph on first use) |

| **Fresh container without any cache** (`fresh-container.sh generate epm2-1600`): download from OM, verify, analyse, export | 790 s, no other analyses running; first query 1 s |

**Reproducibility.** The no-cache container run of E-PM2 produced the same program SHA-256 (`1b7c4bb1…468d`),
43,410 functions, 2,310,409 instructions and 179,535 calls as the analysis on the host earlier in the
night: with the same pins on Linux, a fresh analysis reproduces the cached one. (caduceus-om5 recorded
50,430 functions on Windows against 49,468 on Linux for E148 with its own recipe, so platform or JVM
differences can still change discovery; compare `meta.json` counts when mixing sources.)

An earlier run of that scenario took 805 s: setup re-indexed both Gortex graphs it had just restored
(548 s). It now leaves them to the daemon, which reconciles newer files itself.

The restored container's export matched the saved one exactly: program SHA-256 `4097f577…f4be`, 47,250
functions, 3,138,891 instructions, 234,582 calls. A restore checks every part's and the archive's SHA-256,
then reopens the project read-only and compares its program SHA-256 and function count with the manifest.

## Research tasks: workbench against the existing workflow

The existing workflow is caduceus-om5's: a headless Ghidra JVM per query against a saved project
(`find_refs.py`), and `grep -rn` over local clones for research. Same container, load average about 6
(analyses running), so absolute times are pessimistic for both.

| Task | Existing workflow | Workbench |
|---|---|---|
| OM-3 colour builder `0x60518381`: references | 23.5 s, refs only (83 tokens) | 0.7 s: callers, callees, strings, Atlas, 17 research mentions, 2 cross-body candidates (1,573 tokens) |
| E-P7 `malloc` `0x60022782`: references | 17.0 s (715 tokens) | 1.1 s: 390 callers, 25 research mentions, 4 candidates (2,619 tokens) |
| E-M5 III image entry: references | 17.4 s (69 tokens) | 2.0 s (2,356 tokens) |
| Research mentioning the OM-3 builder | grep 1.95 s, 82 lines, 3,448 tokens, not camera-scoped | 0.28 s, 17 camera-scoped mentions, 1,458 tokens |
| Research mentioning E-P7 `malloc` | grep 1.4 s, 534 lines, **152,123 tokens** (matches inside large JSON lines) | 0.45 s, 44 mentions, 3,648 tokens |
| Research mentioning the E-M5 III base address | grep 1.4 s, 545 lines, **2,132,033 tokens** | 0.32 s, 162 mentions, 13,212 tokens |

Repeated lines collapse: the OM-3 call site `0x60518615` appears in 279 places (every release's
`patch.json`), returned as 47 distinct mentions, the live `firmware/build.py` hook first.

## Cross-body discovery

Ground truth from public sources only: functions the Atlas records on two bodies, and routine names shared
by public linker scripts of different bodies (`validation/run.py crossbody`). A pair counts as found when
the known address is among the candidates for the other body, and as top when it ranks first.

| Pairs | Result |
|---|---|
| E-P7 ↔ OM-3, Atlas records (`malloc`, `free`, section loader), both directions | **6/6 top**, 11-34 ms each |
| OM-5 Mark II ↔ OM-3, names shared by caduceus-om5/OMKit and caduceus-om3 linker scripts, both directions | 8/12 top (`color_builder`, `get_tid`, `malloc`, `trig`); 4 no candidate (`fwrite`, `str_lang`) |
| **All pairs where both addresses are function entries** | **14/18 top (78%), 0 wrong, 4 without a candidate** |

Sixteen further linker names (`MS_A..C`, `stock_get`, `stock_default`, `str_back`, `pm_back`, `trig_resume`)
are data, tables or mid-function sites in at least one analysis, so they are not function-to-function
pairs. When the workbench gave a candidate, it was right.

Evidence was always `fid-full` (same instruction shape, different embedded constants, as expected when
addresses differ between bodies) and/or a shared error string (`scheap_phyalloc: Size Over :`,
`UserSub_FlashReadErr:`). No pair matched `fid-exact`: across bodies the specific hash, which includes
constants, is not the useful signal.

Ghidra Function ID was used through its hashing service directly (`FidService.hashFunction`) on every
function of every body, stored in SQLite and compared across all bodies at once. Building FID databases
(`.fidb`) would add nothing here: they match against *named* library functions, while most firmware
functions are unnamed and the comparison wanted is body to body.

## Generic recipe against a body-specific one

Same firmware (E148 1.1, program SHA-256 `7ae7d4c6…1c61` in both), two recipes: caduceus-om5's native
sections (8 seeds, ten loaded sections mapped) and the workbench's `flat-main/1` (whole image mapped, Atlas
seeds). The generic analysis contains **49,435 of the native project's 49,468 function entries (99.93%)**
and finds 1,186 more, largely in areas the native recipe deliberately leaves unmapped (padding and space
outside loaded sections), where a function may be an artefact. Analysis took 1,442 s, export 318 s, with
other analyses running.

## Ghidra Version Tracking

`validation/run.py vt A B` packs two analysed bodies into a scratch private project and runs Ghidra's
`AutoVersionTrackingScript` headless (`WbPackGzf.java`, `WbVtDump.java`). Packing and importing each
program takes about a minute. With the default correlator set, E-M5 III → OM-3 (47,250 and 53,957
functions) had not finished after 18 minutes and the JVM (6 GB heap) was killed for lack of memory,
with three analyses running alongside. Version Tracking is built for two versions of one program; across
bodies, with tens of thousands of unnamed functions, its duplicate-function and reference correlators are
the expensive part. The workbench's Function ID hash comparison answers the same first question (which
functions have the same shape in another body) for all pairs of bodies at once, in milliseconds per
function, from the exports. Use Version Tracking deliberately, on two firmware versions of one body or on
a narrowed function set, when you need its implied matches and markup transfer.
