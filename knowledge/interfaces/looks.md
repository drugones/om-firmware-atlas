---
schema_version: 1
id: guide.interfaces.looks
title: Looks and interoperability
summary: Separate shared colour settings from card wrappers, sharing schemes and export targets.
load_when: [moving looks between bodies, adding an exporter, comparing look editors]
topics: [interfaces]
camera_ids: [camera.om3, camera.om5-ii, camera.ep7]
project_ids: [project.caduceus-om3, project.caduceus-om5, project.caduceus-ep7]
depends_on: []
source_refs: [source.om3.formats, source.om5.formats, source.om3.looklab, source.ep7.panel, source.ep7.look-v4, source.caduceus-discord.general]
last_reviewed: '2026-12-06'
---
# A common filename is not a common interface

OM-3 uses an OM3P card wrapper; OM-5 Mark II uses OM5F around a subset of related record fields. Their counts, naming layouts and validation differ. Use the [OM-3 format](../../views/sources/om3.formats.md) and [OM-5 format](../../views/sources/om5.formats.md) for exact details. Do not copy LOOKS.BIN across bodies based on its name.

Also distinguish card binaries from editable look/pack JSON and sharing codes. The [OM-3 LookLab](../../views/sources/om3.looklab.md) documents its own current schema and sharing interfaces. The E-P7 [panel direction](../../views/sources/ep7.panel.md) proposes a shared look model with camera-specific exporters. Its [new-field proposal](../../views/sources/ep7.look-v4.md) discusses additional settings and older consumers.

Record implemented producers/consumers, minimum mod release and fields that an export drops or clamps. A maintainer's consolidation direction is useful but is not proof that every other project has adopted it. Propose changes to an existing interface owner after checking current consumers and policy.

# Film-grain implementation notes (draft, Discord)

- **Caduceus OM-3 grain (`[observed]`, #general 19 Nov, androidfanman):** generates separate luma and two softer chroma noise planes (chroma at ~44% strength) into a 1536×1536 tile built by shifting and blending a 128-row strip (the AV1 film-grain synthesis approach), with clump sizes of 1, 2 or 3 px and strengths around 0.4×, 0.6×, 1×, 1.25× and 1.5×; stock art-filter grain hardware tiles it during JPEG encoding, with known tile-repetition and square-edge artefacts.
- **Stock OM-3 grain (`[inference]`, #general 17 Nov, fishku):** described as 1 px PRNG noise modulated by a brightness mask.

## See also (external background references)

- [Film-grain synthesis (Computer Graphics Forum PDF)](https://hal.science/hal-01520260/file/Film_grain_synthesis_computer_graphics_forum.pdf)
- [Grain experiment notes (Denis Patrut)](https://denispatrut3d.com/articles/2025-07-04-grain-experiment-en.html)
- [Blue noise vs white noise (Moments in Graphics)](https://momentsingraphics.de/BlueNoise.html)
- [Fujifilm film simulations and grain guide](https://www.imaging-resource.com/news/fujifilm-film-simulations-definitive-guide/)
- Film emulation references: [Filmulator comparison](https://filmulator.org/comparison/) · [SpektraFilm](https://spektrafilm.114c.de/)
