#!/usr/bin/env python3
"""OM firmware research workbench: reproducible Ghidra analysis, exports and indexes for Atlas firmware.

    python workbench/workbench.py targets                       what the Atlas covers and what is set up here
    python workbench/workbench.py setup --camera "OM-5 Mark II" --camera OM-3
                                                                 restore from the private cache if authorised,
                                                                 otherwise acquire, analyse and export afresh;
                                                                 then build indexes
    python workbench/workbench.py status [--json]               coverage, freshness and failures
    python workbench/workbench.py query ...                     search functions, strings, calls, research links
    python workbench/workbench.py update                        detect new firmware / changed research repos

Run `python workbench/workbench.py COMMAND --help` for each command. Private material (firmware, Ghidra
projects, pseudocode, firmware-derived indexes) lives only in the workspace (default
~/.cache/om-firmware-workbench, or $OMFW_WORKBENCH), outside every git repository. See workbench/README.md.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from wb import commands  # noqa: E402
from wb.common import WorkbenchError, Workspace, log  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--workspace', help='workspace root (default $OMFW_WORKBENCH or ~/.cache/om-firmware-workbench)')
    sub = parser.add_subparsers(dest='command', required=True)
    commands.register(sub)
    args = parser.parse_args(argv)
    try:
        ws = Workspace(args.workspace).check_location()
        result = args.func(ws, args)
    except WorkbenchError as exc:
        log('ERROR: ' + str(exc))
        return 1
    if isinstance(result, int):
        return result
    if result is not None:
        print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
