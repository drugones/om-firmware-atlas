---
schema_version: 1
id: guide.platform.identity
title: Identify the exact input and address space
summary: Separate model/version labels, byte identity and component/runtime mappings.
load_when: [identifying firmware, decoding containers, interpreting addresses]
topics: [platform]
camera_ids: []
project_ids: [project.oly-fw-analysis, project.om-emu]
depends_on: []
source_refs: [source.fishcu.containers, source.fishcu.reproduce, source.emu.container, source.emu.cores, source.caduceus-discord.general, source.caduceus-discord.other-firmware]
last_reviewed: '2026-12-06'
---
# Identify the input before using an address

An advertised version is not always a unique file identity. The [PEN-F reproduction guide](../../views/sources/fishcu.reproduce.md) specifically identifies a 3101 build and full digest. Preserve an unknown hash as unknown; do not infer it from a filename.

The examined OE containers package independent components. A container address, decoded payload offset and runtime CPU address are different coordinates. The [container reference](../../views/sources/fishcu.containers.md) explains the shared wrapper and checksum; the [OM-Emu reference](../../views/sources/emu.container.md) covers its broader input handling and acquisition method. A parser's documented scope is not universal coverage.

An address record names the camera, firmware, component/region and address space. Cached/uncached aliases and overlays need explicit mappings. Shared MN103-family code does not describe every processor in a body: see the scoped [OM-1 core analysis](../../views/sources/emu.cores.md).

Vendor download links may expire and an API may only supply the latest file. Record the acquisition method and expected identity rather than preserving a signed URL as a durable download.

# Draft layout leads from Discord (unverified)

- **Address-space convention (`[observed]`, #other-firmware 19 Nov, AnAnonymousApe):** on OM-1 Mark II 1.3 ([main code base](../../views/reference/om1-ii-1300.main-code-base.md)), as on OM-3 1.1, runtime-cached main addresses equal decoded main offset + `0x60021020`, whereas `om-emu` maps decoded main at `0x50000000` (`om-emu` = runtime − `0x10021020`). Do not transfer that base blindly: [E-M10 Mark IV 1.1](../../views/reference/em10-iv-1100.main-code-base.md) runs from `0x60020020` and [E-PL3 1.6](../../views/reference/epl3-1600.main-code-base.md) from `0x6e601420`.
- **NAND and MAIN image layout (`[observed / inference]`, #general 17 Nov, CURLY3Y):** a dumped OM-5 Mark II `MAIN` image is about 27 MiB; NAND storage appears to behave as a single logical block with the settings region likely defined in software rather than separate flash partitions.
