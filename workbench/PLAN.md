# Research workbench: review and phased plan

Started 2026-11-28. Progress and the current state are in [HANDOVER.md](HANDOVER.md); measured results
are in [VALIDATION.md](VALIDATION.md).

## 1. Review of what existed

**Persistent Ghidra cache** (xulfr/caduceus-om5, branch `ccr-5ae27354-xhp8f5`, `tools/ghidra/cache.py`).
It restores a fully analysed E148 1.1 project from the private repository in about 20 s instead of a
17-minute analysis, checks every part and the restored project against a manifest, and keeps
discoveries in a public annotation journal. Its limits for this work:

- One target only. `headless.py` is E148-specific: it needs the E148 descriptor table, end selector and
  expanded-image hash (`om5ii_boot_audit.loader_regions`), so it cannot import any other body.
- It caches the Ghidra project, not research-ready exports. Every session still runs Ghidra queries one
  at a time (about 10 s each, JVM start-up dominated), and nothing searches pseudocode or strings.
- No cross-body notion: no function hashes, no link from research text to functions.
- The cache location is a hard-coded default in a public file. Harmless (it is private), but the
  workbench reads it from the environment or an untracked workspace file instead.
- Analysis is not deterministic: the Linux run found 49,468 functions, the Windows run 50,430, from the
  same pins. Snapshots fix a session's view; they do not make two fresh runs agree.

**Atlas.** Records are the authority: 10 firmware records (11 cameras; the E-M10 Mark IV has no
firmware record), 18 cited research repositories, and 216 reference records, 104 of them with a scoped
runtime address. Those addresses are the join key between public research and functions. Six records
give the main program's runtime base. The Atlas's own tooling deliberately needs no firmware or upstream
toolchain, so the workbench is optional and separate from `scripts/atlas.py`.

**Upstream tools worth reusing.** The MN103 module (nsud-dev/ghidra-mn103) already ships the generic
import sequence (`MN103AddRamBlock`, `MN103FixCallFrames`), switch recovery and batch decompilation.
Ghidra's Function ID service hashes functions without building a database. caduceus-om5's container and
olycompress decoders are Apache-2.0 and verified on E148.

**Gortex** (zzet/gortex v0.64.11, Apache-2.0). A single static binary that indexes code into an
SQLite-backed graph with tree-sitter parsers and serves 100+ MCP tools. All its state lives under
`$HOME/.gortex`, which makes two isolated instances (public and private) simple: give each its own HOME.
Telemetry is off by default. Tested here on Ghidra pseudocode; see VALIDATION.md.

## 2. Architecture decisions

1. **The Atlas stays the inventory.** Targets, seeds, research repositories and links come from records.
   The workbench's config adds only what the records lack, each value labelled as a workbench
   observation or inference (`config/acquisition-observed.json`, `config/targets.json`).
2. **Ghidra is the authority for binary relationships**; its exports go into an SQLite index with explicit
   provenance labels. Gortex is the search layer for the research repositories (code, docs sections,
   text) and optional over pseudocode; its inferred edges are leads (VALIDATION.md).
3. **One generic recipe for every body** (`flat-main/1`), so results are comparable across bodies. It maps
   the whole expanded main image, which is less precise than caduceus-om5's E148 native-section recipe:
   that project remains the reference for E148 placement work.
4. **Public and private never share a file.** The workspace (outside every repository) has `private/`
   and `public/` halves; two SQLite files and two Gortex homes. Queries join them in memory.
5. **The private cache is an optimisation.** Same branch format as caduceus-om5's cache, a separate
   `workbench/` namespace, configured outside git, refusing a remote GitHub reports as public.
6. **Deduplicate by content.** Components are hashed; an analysis is keyed by its expanded image, seeds
   and toolchain, so identical images are analysed once.

## 3. Phases

| Phase | Content | State |
|---|---|---|
| 0 | Review, plan, blocker check (firmware downloadable, toolchain, Gortex, private cache) | done |
| 1 | CLI, Atlas catalogue, workspace and privacy guards, tests | done |
| 2 | Acquisition, container inventory, generic import/analysis, export (functions, FID, calls, strings, pseudocode) for every Atlas firmware | done for the bodies listed in VALIDATION.md; the rest are queued or failed with a recorded reason |
| 3 | Private cache save/restore of analyses and exports | done; fresh-container restore verified |
| 4 | Gortex validation, public and private indexes, research-to-function links, MCP | done; Gortex kept optional (VALIDATION.md) |
| 5 | Incremental update, Atlas integration (AGENTS routing, decision 0010), validation report, PR | done |

Follow-ups are listed in [HANDOVER.md](HANDOVER.md).
