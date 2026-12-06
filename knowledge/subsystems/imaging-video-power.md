---
schema_version: 1
id: guide.subsystems.imaging-video-power
title: Image engine, video encoders and power behaviour
summary: TruePic DSP jobs, subject-detection hardware paths, H.264/H.265 encoder limits and camera power observations.
load_when: [working on Live ND or DSP jobs, investigating subject detection, analysing video modes or open gate, checking battery and power behaviour]
topics: [capture, platform]
camera_ids: []
project_ids: [project.em5-iii-notes, project.fenykl, project.caduceus-om3, project.caduceus-ep7]
depends_on: [guide.platform.identity]
source_refs: [source.em5n.image-engine-overview, source.em5n.image-engine, source.em5n.live-nd, source.em5n.subject-detection, source.em5n.open-gate, source.em5n.power-block, source.fenykl.dsp-explainer, source.caduceus-discord.other-firmware, source.caduceus-discord.general, source.caduceus-discord.dev-general, source.caduceus-discord.central-repo]
last_reviewed: '2026-12-06'
---
# Image engine (DSP) jobs and subject detection

The E-M5 III [image-engine overview](../../views/sources/em5n.image-engine-overview.md) and [technical notes](../../views/sources/em5n.image-engine.md) describe how MN103 tasks submit 320-bit horizontal-microcode jobs ([fenykl DSP explainer](../../views/sources/fenykl.dsp-explainer.md)) for raw development, resizing and multi-frame merges. On E-M5 III 1.7, [Live ND test builds](../../views/sources/em5n.live-nd.md) run the OM-5's merge and live-preview jobs (ND2–ND16, with ND32 and stepped/graduated ND feasible without new microcode; `#other-firmware` 17 & 20 Nov, nsud).

Subject detection varies by SoC generation ([subject-detection notes](../../views/sources/em5n.subject-detection.md)):
- **E-M1X:** a [second TruePic VIII chip](../../views/reference/em1x-2400.subject-accelerator.md) runs a DSP detection job and returns bounding boxes over serial (`#other-firmware` 24 Nov, nsud).
- **OM-1 / OM-1 II / OM-3:** CPU3 tasks drive a dedicated deep-learning accelerator with ~9 MB weight blobs ([OM-1 II](../../views/reference/om1-ii-1300.subject-accelerator.md), [OM-3](../../views/reference/om3-1100.subject-accelerator.md); `#other-firmware` 19 & 24 Nov, AnAnonymousApe, nsud).

## Draft imaging leads from Discord (unverified)

- **Live ND above ND16 on 1 GB bodies (`[inference]`, #general 3 Dec, nsud):** the DSP merge job accepts higher frame counts and sets exposure directly; only smooth motion blur would require a second merge pass.
- **Cross-body detection job (`[observed]`, #other-firmware 24 Nov, nsud):** the E-M1X DSP detection job runs on E-M5 III / OM-5 / OM-5 II test data interleaved with other jobs (AF hookup in progress upstream).
- **CPU-only FOMO detector on E-M10 Mark II (`[observed]`, #central-repo & #other-firmware 17 Nov, atx):** a small FOMO-style heatmap CNN quantised to power-of-two weights and compiled into MN103 add/subtract instructions ran bird detection on E-M10 Mark II.

# Video encoders and bandwidth (draft, Discord)

Unverified findings and estimates from `#general` (29 Nov) and `#other-firmware` (17 & 19 Nov) by `nsud` and `AnAnonymousApe` on OM-1, OM-1 Mark II and OM-3:

- **Codec levels (`[observed]`):** H.264 caps at Level 5.2 (~531 Mpx/s, matching C4K60), while H.265 supports higher levels and carries 10-bit modes.
- **Open gate (`[inference]`, see [open-gate notes](../../views/sources/em5n.open-gate.md)):** 3328×2496 fits the 4K60 pixel budget at 60p, while 3840×2880 requires H.265 Level 6 at 24/30p; hardware support above 2160 lines and thermal headroom remain unknown.
- **All-Intra and dual-encoder bandwidth (`[inference]`):** 4K All-Intra appears bounded by bitrate (FHD All-Intra already matches 4K60 Long-GOP bitrates) rather than compute. Encoders appear clocked near 800 MHz, and stock OM-1 II firmware already pairs two of its three encoders above 4096 px width ([pairing routine](../../views/reference/om1-ii-1300.video-encoder-pair.md)).
- **4K120 and log/flat profiles (`[inference]`):** for hypothetical 4K120 on OM-1 II, memory bandwidth (~18–30 GB/s required vs ~8–19 GB/s estimated usable) looks tighter than V90 SD card speed (~38–51 MB/s), and no 4K100/120 mode strings appear in firmware; flat 10-bit profiles and a log histogram-assist fix look reachable, with OM-1 II superflat profiles resembling OM-3 cinema profiles.

# Power and watchdog notes

- **Integrated power block (`[observed]`, [power-block notes](../../views/sources/em5n.power-block.md), #other-firmware 24 Nov, nsud):** E-M5 Mark III and OM-5 handle power on/off, wake, clocks and watchdog inside an always-on SoC block rather than a separate power IC.
- **Live-view picture-mode drain (`[observed]`, draft Discord #dev-general 23 Nov, Haswell):** stock E-P7 and OM-3 draw noticeably more power in non-standard HSL/curve picture modes during live view; eye-sensor wake behaviour affects battery life more than EVF brightness or refresh rate.

## See also (external background references)

- [FOMO (Faster Objects, More Objects) tiny heatmap detection overview](https://wiki.sipeed.com/ai/en/nn_models/fomo.html)
- [Observations about OM / Olympus power usage (mu-43 thread)](https://www.mu-43.com/threads/observations-about-om-olympus-power-usage.127235/)
