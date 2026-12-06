---
schema_version: 1
id: guide.subsystems.colour
title: Colour, profiles and persistence
summary: Find existing colour work and separate preview, saved output and settings persistence.
load_when: [investigating HSL or film looks, choosing a colour-research home]
topics: [colour, capture]
camera_ids: []
project_ids: [project.caduceus-ep7, project.caduceus-om3, project.caduceus-om5, project.oly-fw-analysis, project.em5-iii-notes]
depends_on: []
source_refs: [source.ep7.readme, source.om3.readme, source.om5.readme, source.fishcu.readme, source.db.release041, source.em5n.guide-settings, source.em5n.profiles, source.om5.v020-alpha1, source.em5n.guide-drawing, source.em5n.histogram, source.caduceus-discord.other-firmware, source.caduceus-discord.dev-general]
last_reviewed: '2026-12-06'
---
# Several layers of colour work

The reviewed projects cover HSL, profiles, tone, effects and storing looks. Their feature sets and implementation homes differ. Begin at the camera's project list rather than assuming that a feature in one Caduceus port exists in another.

Live preview, saved JPEG output, movie output and persistence across switching profiles or powering off are separate behaviours. A report that shows a UI control does not establish every downstream effect. Use a separate scoped observation when a test checks one of these paths.

For detailed mechanisms use the original project: [PEN-F research](../../views/projects/oly-fw-analysis.md), [E-P7](../../views/projects/caduceus-ep7.md), [OM-3](../../views/projects/caduceus-om3.md), or [OM-5 generations](../../views/projects/caduceus-om5.md). The [db firmware release](../../views/sources/db.release041.md) is a further research source, with release-level claims and caveats. The Atlas's initial feature entries are starting points, not an exhaustive matrix.

# Settings that survive power-off

On the E-M5 III 1.7, a [settings and menus guide](../../views/sources/em5n.guide-settings.md) follows one setting from its menu row to the saved settings image, and shows how native rows with saved values were added. Its per-camera table marks which steps were checked on other bodies; treat the rest as unchecked.

# Hidden profile modes on bodies without the dial

Some bodies without the PEN-F / E-P7 creative dial still carry the Color Profile and Monochrome Profile settings and processing. The Caduceus OM-5 II port restored the hidden slots on that body; [v0.2.0-alpha1](../../views/sources/om5.v020-alpha1.md) adds Black / White and split toning to its Color Profiles. On the E-M5 III 1.7, [test builds](../../views/sources/em5n.profiles.md) made both modes selectable and added an on-camera wheel editor using the E-M1 III's own wheel routines; the notes separate what was seen in live view, in photos and after power-off. A body's own wheel routines may be stubs even when the settings are complete, so check the drawing code, not only the settings. The E-M5 III [drawing guide](../../views/sources/em5n.guide-drawing.md) explains how those wheels are drawn: a vector GPU through an OpenVG library, separate from the GUI layers.

# Draft colour, curve and display-pipeline leads from Discord (unverified)

- **Live-view compute budget and LUTs (`[observed]`, #other-firmware 20 Nov, atx):** on E-M10 Mark II, custom picture modes are bounded by what can sustain ~30 fps live view; most stock modes are LUTs, Portrait mode includes face beautification, and the HUD blitter can also be repurposed for screen effects.
- **Curves and split toning (`[observed]`, #dev-general 16 & 22–23 Nov, androidfanman, nsud):**
  - On OM-3, Caduceus split toning bends the R/G/B gamma curves, and custom RGB curves plug into the same stage; black/white endpoints reach live view directly.
  - On E-M5 Mark III 1.7, photos used custom free curves while live view needed an approximation until a ROM tone table copied to RAM on value change was found ([tone-check reference](../../views/reference/em5-iii-1700.photo-develop-tone-check.md)).
- **Display-channel night view and live RGB histogram (`[observed]`, #dev-general 22–23 Nov, nsud):** on E-M5 Mark III, disabling non-red channels in the display controller gives a red night view for astrophotography, and live RGB histogram / clipping indicators ([histogram notes](../../views/sources/em5n.histogram.md)) can be fed pre-white-balance, pre-curve data; Colour/Mono Profile modes and their full wheel editor also run using stock drawing code ([profile notes](../../views/sources/em5n.profiles.md)).

## See also (external background references)

- Real-time downscaling and pixel-art papers: [Kopf et al. content-adaptive downscaling (PDF)](https://johanneskopf.de/publications/downscaling/paper/downscaling.pdf) · [Öztireli & Gross perceptual downscaling](https://cgl.ethz.ch/publications/papers/paperOzt15b.php) · [ACM TOG 2016 downscaling (PDF)](https://dl.acm.org/doi/pdf/10.1145/2980179.2980239) · [Structure-aware image downscaling](https://www.researchgate.net/publication/396966690_Structure_Aware_Image_Downscaling)
- [Gerstner et al., Pixelated Image Abstraction](https://pixl.cs.princeton.edu/pubs/Gerstner_2012_PIA/index.php)
- [Raw reconstruction from processed images (arXiv:1905.03277 PDF)](https://arxiv.org/pdf/1905.03277)

