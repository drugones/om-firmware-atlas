# Research firmware with the workbench

Use this when a task needs the firmware itself: functions, calls, strings, cross-body comparison, or where an address from a project sits. Owner-facing questions do not need it. Full guide: [workbench/README.md](../../workbench/README.md).

1. Identify camera and firmware from the camera route first. The workbench covers Atlas firmware records only; a camera without one (see `workbench.py status`) is a gap to report, not to guess.
2. Set up only what the task needs: `python workbench/workbench.py setup --camera "OM-5 Mark II"`. It restores from a private cache when one is configured and otherwise analyses afresh (15-40 minutes per firmware). Rerun the same command after an interruption.
3. Query before opening Ghidra: `query function`, `equivalents`, `path`, `research`, `patches`, `search`. Read the provenance label on each relation. `ghidra` is evidence about the binary; `atlas` is sourced research; `fid-*` and `string-anchor` are candidates; `text-mention` and Gortex edges are leads.
4. Go to Ghidra or `objdump -m am33-2` before any claim, patch or hook: exact instructions, call frames, indirect targets, table extents, padding. An empty result is incomplete coverage, never absence.
5. Keep private material private: firmware, projects, exports, pseudocode and firmware-derived indexes stay in the workspace and the owner's private cache. Never paste pseudocode or firmware bytes into records, issues, PRs, logs or public CI.
6. Return findings through the [ingest workflow](ingest-source.md) as sources and scoped reference records (camera, firmware, address space, method `static-analysis`, recipe and toolchain named). A merged record becomes an analysis seed and a function link for everyone.
7. After new functions or a re-analysis that others should reuse, run `workbench.py cache save` if you are authorised for a private cache.
