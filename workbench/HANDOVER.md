# Workbench handover

Read this first when continuing the workbench. Plan and decisions: [PLAN.md](PLAN.md). Results:
[VALIDATION.md](VALIDATION.md). User guide: [README.md](README.md).

## State

- **Code** (Atlas branch `ccr-13176a59-tj7gwx`): CLI, catalogue, acquisition, container decoding, generic
  analysis (`flat-main/1`), one-pass export, private and public SQLite indexes, queries with provenance
  labels, private cache, Gortex wrapper (isolated public/private homes), MCP server, update detection,
  validation harness, fresh-container script. `atlas.py check` and all tests pass.
- **Atlas integration**: `firmware` job in `agents/jobs.yaml`, workflow `agents/workflows/firmware.md`,
  routing case, decision 0010, a pointer in `docs/research-with-ai.md`.
- **Analyses**: all ten Atlas firmware records analysed, exported, indexed and cached (table in
  VALIDATION.md); `python workbench/workbench.py status` in a workspace that has them. The maintainer's private cache holds the saved snapshots (`workbench/<firmware>/…`
  branches); restore them with `workbench.py setup` once `OMFW_PRIVATE_CACHE` is set.

## What the private cache holds

Configured per workspace (`workbench.py cache configure URL`, or `OMFW_PRIVATE_CACHE`), never in a
repository. `workbench.py cache status` lists it. As of 2026-11-29:

- Ghidra analyses with exports, one branch each (`workbench/<firmware>/<compat>/g0001`), for all ten
  Atlas firmware records: OM-3 1.1, OM-5 Mark II 1.1, OM-5 1.2, E-M5 III 1.7, E-M1 III 1.6, E-P7 1.1,
  PEN-F 3.1, E-M10 1.4, E-M10 II 1.4 and E-PM2 1.6.
- `workbench/_research/…`: the research index, the research Gortex graph and the revision of every
  repository (re-cloned on restore).
- `workbench/_firmware-graph/…`: the private Gortex graph of pseudocode for E-M5 III, OM-3, OM-5 and
  OM-5 Mark II.
- Unchanged: caduceus-om5's own E148 native-section snapshot (`snapshots/E148-1100/…`).

## How to continue in a new session

1. `pip install -r requirements.txt`; run the tests (`python -m unittest discover -s tests`).
2. For firmware work, maintainers configure the cache, then set up only what the task needs:
   `python workbench/workbench.py cache configure https://github.com/OWNER/PRIVATE-CACHE` and
   `python workbench/workbench.py setup --camera "OM-5 Mark II" --camera OM-3 --firmware-graph`.
   This restores analyses, indexes and both Gortex graphs in a few minutes. Without a cache it
   regenerates (15-40 minutes per firmware).
3. Record measurements in VALIDATION.md and update this file before ending the session.

## Known limits and follow-ups

- `flat-main/1` maps the whole expanded main image; inter-section padding is mapped, overlays are not
  separated. A body-specific recipe (like caduceus-om5's E148 native sections) is more precise.
- Same pins on Linux reproduced an analysis exactly (E-PM2, fresh container vs host); caduceus-om5 saw
  Windows and Linux differ for E148. Compare `meta.json` counts when mixing analyses from elsewhere.
- E-PM2 (E101): the container stops parsing after the main component.
- E-M10 Mark IV: no Atlas firmware record yet, so it is not analysed (OM serves
  `OLY_E_140_1100_0000_0000.BIN`, SHA-256 `73b42ea5…12cd`, if someone adds a sourced record).
- Cloud sessions cannot delete branches: old cache generations stay until pruned from a local clone.
- Gortex indexes the Atlas's generated `views/` too; excluding them would need a `.gortex.yaml` in the
  checkout, which the workbench avoids writing.
