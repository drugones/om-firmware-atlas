"""Shared paths, logging, hashing and step state for the research workbench.

The workspace lives OUTSIDE every git checkout by default (``~/.cache/om-firmware-workbench``, or
``$OMFW_WORKBENCH``). It has two halves that are never mixed:

    private/   firmware, Ghidra projects, exports, decompiled C and every index built from them
    public/    clones of public research repositories and indexes built only from public material
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
WORKBENCH = HERE.parent
ATLAS = WORKBENCH.parent
CONFIG = WORKBENCH / 'config'
GHIDRA_SCRIPTS = WORKBENCH / 'ghidra'
SCHEMA = 'om-workbench/1'


class WorkbenchError(Exception):
    pass


def log(message):
    print('workbench: ' + message, file=sys.stderr, flush=True)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)  # atomic: an interrupted run never leaves half a state file


def run(command, **kwargs):
    kwargs.setdefault('check', True)
    return subprocess.run([str(c) for c in command], **kwargs)


def config(name):
    return json.loads((CONFIG / name).read_text(encoding='utf-8'))


def git_toplevel(path):
    """The git work tree containing PATH, or None."""
    probe = Path(path)
    while not probe.exists():
        probe = probe.parent
    result = subprocess.run(['git', '-C', str(probe), 'rev-parse', '--show-toplevel'], capture_output=True,
                            text=True)
    return Path(result.stdout.strip()) if result.returncode == 0 else None


class Workspace:
    def __init__(self, root=None):
        root = root or os.environ.get('OMFW_WORKBENCH') or Path.home() / '.cache/om-firmware-workbench'
        self.root = Path(root).expanduser().resolve()
        self.private = self.root / 'private'
        self.public = self.root / 'public'
        self.runtime = self.root / 'runtime'

    def check_location(self):
        """Refuse a workspace inside a git work tree: private artefacts must never be one `git add` away."""
        top = git_toplevel(self.root)
        if top is not None and os.environ.get('OMFW_ALLOW_IN_GIT') != '1':
            raise WorkbenchError('workspace %s is inside the git work tree %s; private firmware material must stay '
                                 'outside every repository (set OMFW_WORKBENCH elsewhere)' % (self.root, top))
        return self

    def stock_dir(self):
        return self.private / 'stock'

    def analysis_dir(self, slug):
        return self.private / 'analysis' / slug

    def state_path(self, slug):
        return self.analysis_dir(slug) / 'state.json'

    def private_index(self):
        return self.private / 'index' / 'workbench.sqlite'

    def public_index(self):
        return self.public / 'index' / 'research.sqlite'

    def repos_dir(self):
        return self.public / 'repos'


class State:
    """Per-firmware step record. Each step stores when it finished and its inputs' fingerprint, so a rerun
    skips finished work and an interrupted step is simply run again."""

    def __init__(self, workspace, slug):
        self.path = workspace.state_path(slug)
        self.data = read_json(self.path, {'schema': SCHEMA, 'firmware': slug, 'steps': {}})

    def done(self, step, fingerprint=None):
        entry = self.data['steps'].get(step)
        return bool(entry and entry.get('status') == 'done' and
                    (fingerprint is None or entry.get('fingerprint') == fingerprint))

    def record(self, step, status, fingerprint=None, **details):
        self.data['steps'][step] = dict(details, status=status, fingerprint=fingerprint, at=now())
        write_json(self.path, self.data)

    def get(self, step):
        return self.data['steps'].get(step, {})
