---
schema_version: 1
id: guide.interfaces.debug-and-rigs
title: Debug interfaces, USB protocols and test rigs
summary: Stock SD debug triggers, Wi-Fi and USB diagnostic shells, firmware dump paths and automated hardware test rigs.
load_when: [enabling a debug shell, dumping stock firmware, building a camera test rig, investigating USB or Wi-Fi protocols]
topics: [interfaces, tooling]
camera_ids: []
project_ids: [project.oly-fw-analysis, project.fenykl, project.omkit]
depends_on: [guide.platform.identity]
source_refs: [source.fishcu.wifi-debug, source.fishcu.debug-files, source.usb.aleksejs-gist, source.fenykl.devmon, source.caduceus-discord.other-firmware, source.caduceus-discord.dev-general, source.caduceus-discord.general]
last_reviewed: '2026-12-06'
---
# Stock SD parameter files and Wi-Fi debug shell

The PEN-F [Wi-Fi debug protocol notes](../../views/sources/fishcu.wifi-debug.md) document a stock `PARAMDT/CP??????.CSV` loader (`0xF971`) that starts a diagnostic Wi-Fi network without a firmware patch (reported physically on E-M5 III 1.7 and traced statically on PEN-F 3101). Companion [debug file notes](../../views/sources/fishcu.debug-files.md) cover parameter `0xF981` diagnostic RAM capture and stock `sdk macro` card files that replay key events (`#other-firmware` 17 Nov, fishku).

# USB service protocol and debug console

The pinned [USB service protocol gist](../../views/sources/usb.aleksejs-gist.md) (`#dev-general` 21 Nov, aleksejs) documents the reverse-engineered `OlyGin.dll` / `OlyBar.dll` PTP-over-SCSI tunnel checked against an [OM-D E-M10 Mark IV](../../views/cameras/em10-iv.md): version queries, cardless USB firmware updates, an unadvertised interactive debug console (`0x902B` / `0x902A`), and dumping stock v1.0 firmware before updating to 1.1.

# Draft interface and test-rig leads from Discord (unverified)

- **OM-5 Mark II Wi-Fi telnet shell (`[observed]`, #other-firmware 18 Nov, CURLY3Y):** an `S*.csv` parameter file on the card opens a Wi-Fi AP with telnet on port 23; send a command (`help`) promptly to wake it — only one session is served per boot, and if the camera sleeps before connection the shell is lost until reboot.
- **OM-5 Mark II dump and damage commands (`[observed]`, #general 17 Nov & #other-firmware 18 Nov, CURLY3Y):** `flash/dump` copies 1 KiB blocks to a fixed RAM buffer, `res/dump` reads 512 B across 43 slots without null checks or wrap, and `damage` ([0x60174685](../../views/reference/om5-ii-1100.debug-damage-cmd.md)) prints damage counts; `MAIN` (~27 MiB) was dumped by following a RAM pointer from bootloader metadata to the bootloader block and firmware `MAIN`.
- **Background Wi-Fi and unattended rigs on E-M10 Mark II (`[observed]`, #other-firmware 17–20 Nov, atx):** because Wi-Fi runs on a separate core, [fenykl's dev monitor](../../views/sources/fenykl.devmon.md) keeps a TCP endpoint open during normal shooting for key injection, RAM reads, screenshots and SD access; an unattended rig pairs a baseline Wi-Fi build, `FENYKL.TST` uploads and a Raspberry Pi Pico relay switching a [3D-printed BLS-50 dummy battery](https://www.printables.com/model/1563878-olympus-bls-50-battery-dummy) for automatic crash recovery (watching for lab PSU instability and IBIS/lens motor back-current). Stock E-M10 Mark II firmware blocks normal shooting while USB is plugged in and draws no USB power.
- **USB test loop (`[observed]`, #dev-general 25 Nov, necrostaz):** on OM-5 Mark II with [OMKit](../../views/projects/omkit.md), a USB debug setup lets an agent push updated code, restart the camera and pull memory dumps, logs and test shots.
- **Untested SDIO-pin lead (`[inference, untested]`, #dev-general 21 Nov, aleksejs):** an unverified agent suggestion noted a possible debug log or shell on the E-M10 Mark IV SDIO pins; untested on hardware.
