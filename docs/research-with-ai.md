# Use the Atlas with your AI

Open your coding agent in your firmware project. Give it the Atlas repository link and your question. The repository includes instructions for finding relevant camera tests, earlier attempts and known pitfalls. If your agent works offline, give it a local copy instead.

## Start an investigation

```text
Use https://github.com/xulfr/om-firmware-atlas to help me investigate [question] on [camera and firmware].
```

For example, you might ask whether an OM-3 look exporter can write files for an OM-5 Mark II. Both projects use the filename `LOOKS.BIN`, but the cameras expect different formats. The Atlas links to both descriptions so you can check which fields your exporter needs to write. [Comparison and original sources](../knowledge/interfaces/looks.md).

## Share what you find

Keep the detailed work in your project. Give your agent a public source for your finding, including failed or partial results.

```text
Update https://github.com/xulfr/om-firmware-atlas with my findings from [commit, release or report URL].
```

The repository instructions guide the agent through preparing a pull request for review. You can also [submit a source or correction](https://github.com/xulfr/om-firmware-atlas/issues/new?template=source.yml) or [report a camera result](report.md).

## Analyse firmware yourself

Developers who need the firmware itself, such as functions, calls or the same routine on another camera, can set up the [research workbench](https://github.com/xulfr/om-firmware-atlas/blob/main/workbench/README.md). It analyses OM's own update files with Ghidra on your computer and links what it finds to the Atlas and to community research. The firmware and everything made from it stay on your computer.
