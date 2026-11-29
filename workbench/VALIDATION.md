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
bases are labelled in `config/targets.json`.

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

Gortex returns definitions as structured symbols, a compact answer to "where is this implemented". FTS
returns every mention, the right answer to "who has written about this", and catches names that live in
comments, tables, linker scripts and prose, which this corpus is mostly made of. Queries take 0.1-3.5 s
(Gortex) and 0.1-0.9 s (FTS).

**Decision.** Gortex stays optional (`--gortex`): for definitions and code navigation in the research
repositories' own tooling (Python, C, assembly, JavaScript), and for agents that prefer its MCP tools. The default research path is Ghidra's
exports in SQLite plus the public FTS index, served by the workbench's own MCP server. Gortex's graphs are
never treated as evidence.
