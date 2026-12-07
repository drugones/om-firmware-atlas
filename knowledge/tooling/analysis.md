---
schema_version: 1
id: guide.tooling.analysis
title: Analysis tool profiles
summary: Distinguish GNU tools, a specific Ghidra/REA setup and optional IDA configurations.
load_when: [setting up disassembly, choosing decompiler or MCP access]
topics: [tooling]
camera_ids: []
project_ids: [project.caduceus-ep7, project.oly-fw-analysis, project.ghidra-mn103, project.em5-iii-notes]
depends_on: [guide.platform.identity]
source_refs: [source.ep7.rea, source.fishcu.reproduce, source.fishcu.ida, source.gmn103.readme, source.tooling.ghidra-rare, source.tooling.panasonic-dev-tools, source.caduceus-discord.central-repo, source.caduceus-discord.dev-general, source.caduceus-discord.other-firmware]
last_reviewed: '2026-12-06'
---
# Pick a documented profile

GNU MN103 binutils underpin assembly/disassembly in the reviewed projects. Begin with the target project's pinned toolchain and exact input. The [reproduction guide](../../views/sources/fishcu.reproduce.md) distinguishes input-free checks from firmware-dependent native probes.

For agent-accessible decompilation, the E-P7 [REA setup](../../views/sources/ep7.rea.md) documents Ghidra, an MN103 module, local fixes, project seeding and an MCP wrapper. This is a specific environment, not a generic promise that installing REA enables MN103. Its decompiler has ABI and coverage limitations, and its displayed assembly has a documented operand-syntax weakness. Check exact instructions with the stated independent disassembler.

The [IDA profile](../../views/sources/fishcu.ida.md) documents a tested historical combination. The REA guide describes different availability/requirements. Keep those configurations attributed rather than declaring a universal IDA requirement. Installation steps and tool/module revisions remain in the pinned upstream profile.

# MN103 disassembler modules and compiler ABI references

Two SLEIGH modules cover the MN103 family: [ghidra-mn103](../../views/projects/ghidra-mn103.md) (generated from GNU binutils tables with `ptrregs` calling-convention support, section splitting and peripheral register scripts) and the alternative [Ghidra-Rare fork](../../views/sources/tooling.ghidra-rare.md) (`mn10300` / `am33` / `AM33-2` with `setlb` loop-context tracking and `UDF20–35` forms).

The archived [Panasonic MN103 development tools (1998–2002)](../../views/sources/tooling.panasonic-dev-tools.md) are not used for building patches, but document Panasonic's original calling convention and register-preservation rules where stock firmware differs from `mn10300-elf` GCC (`#central-repo` 17 Nov, nsud).

# Draft ISA, toolchain and workflow notes from Discord (unverified)

- **Single-cycle custom multiply (`[observed]`, #central-repo 17 Nov, atx):** on E-M10 Mark II, MN103 implements a single-cycle multiply under user-defined opcodes; GNU `as` assembles `udf00` and related mnemonics directly, though GCC does not emit them automatically.
- **Injected C build flow (`[observed]`, #central-repo 17 Nov, CURLY3Y):** upstream `mn10300-elf` GCC/binutils compiles standalone C hooks, with project-specific Python scripts handling packaging, relocation and binary injection.
- **RTOS specification (`#dev-general` / `#central-repo` 16–17 Nov, kylawl):** stock task, semaphore, event-flag and mailbox primitives follow the uITRON 4.03 specification (English PDF available on the Internet Archive).
- **Large-scale E-M5 III decompilation benchmark (`[observed]`, #central-repo 17 Nov & #dev-general 19 Nov, nsud):** across ~90,000 functions in a private patched-GCC setup, roughly 30% (~28,000) recompiled byte-identical, ~60% (~50,000–55,000) functionally equivalent and ~10% (~5,000) remained open.
- **Agent workflow note (`#other-firmware` 17 Nov):** contributors working with coding assistants that refuse binary-patching steps report splitting compile, analysis and patch-generation stages or requesting per-step confirmation.

## See also

- [Historical origin of Olympus firmware modding (2018 mu-43 thread)](https://www.mu-43.com/threads/modified-firmware-looking-for-users.99804/)
