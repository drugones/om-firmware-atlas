# 0010 — An optional firmware research workbench, outside the Atlas's own machinery

Status: accepted, 29 November 2026.

Agents researching firmware kept repeating the same expensive work: obtaining the update file, rebuilding a Ghidra project (15-40 minutes each), rediscovering functions that another body's project or a research note already describes. The persistent Ghidra cache in caduceus-om5 fixed this for one body (E148 1.1) with an import recipe that only E148 can use. Nothing connected the addresses in Atlas reference records and research repositories to functions, or one body's functions to another's.

`workbench/` is a separate, optional tool. `scripts/atlas.py`, CI and the website never call it, so the Atlas still needs no firmware, camera or upstream toolchain. The workbench reads the records as its inventory (firmware, runtime bases, research repositories, scoped addresses) and adds only labelled observations and inferences in `workbench/config/`. Findings come back as ordinary sources and reference records through the ingest workflow.

The publication boundary is structural. Firmware, Ghidra projects, exports, pseudocode and every index built from them live in a workspace outside all repositories, which the workbench enforces; the public research index and Gortex graph are separate files. An optional private cache in a private git repository, configured outside version control, restores analyses instead of repeating them. Saving refuses a remote GitHub reports as public. Tests fail if firmware-derived files or pseudocode are ever tracked here.

Ghidra's reference graph is the authority for binary relationships. Function ID hashes, shared strings, text mentions and Gortex's re-parsed or inferred edges are labelled candidates or leads. One generic recipe serves every body, so results are comparable; it is less precise than a body-specific recipe such as caduceus-om5's E148 native sections, which stays the reference for placement work there.
