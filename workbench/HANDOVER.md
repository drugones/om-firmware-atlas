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
- **Analyses**: see `python workbench/workbench.py status` in a workspace that has them, and the table in
  VALIDATION.md. The maintainer's private cache holds the saved snapshots (`workbench/<firmware>/…`
  branches); restore them with `workbench.py setup` once `OMFW_PRIVATE_CACHE` is set.

## How to continue in a new session

1. `pip install -r requirements.txt`; run the tests (`python -m unittest discover -s tests`).
2. For firmware work, set `OMFW_PRIVATE_CACHE` (maintainers) and run
   `python workbench/workbench.py setup --camera …`. Without a cache it regenerates.
3. Record measurements in VALIDATION.md and update this file before ending the session.

## Known limits and follow-ups

- `flat-main/1` maps the whole expanded main image; inter-section padding is mapped, overlays are not
  separated. A body-specific recipe (like caduceus-om5's E148 native sections) is more precise.
- Fresh analyses are not bit-for-bit reproducible across runs or platforms (see VALIDATION.md);
  snapshots make a shared view, not a deterministic one.
- E-PM2 (E101): the container stops parsing after the main component.
- E-M10 Mark IV: no Atlas firmware record yet, so it is not analysed (OM serves
  `OLY_E_140_1100_0000_0000.BIN`, SHA-256 `73b42ea5…12cd`, if someone adds a sourced record).
- Cloud sessions cannot delete branches: old cache generations stay until pruned from a local clone.
- Gortex indexes the Atlas's generated `views/` too; excluding them would need a `.gortex.yaml` in the
  checkout, which the workbench avoids writing.
