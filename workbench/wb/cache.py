"""Optional private cache of analysed projects and exports, in a PRIVATE git repository.

The format follows xulfr/caduceus-om5 tools/ghidra/cache.py (Apache-2.0): one branch per generation,
    workbench/<firmware>/<compat-key>/g<NNNN>
holding a .tar.gz split into 95 MB parts (GitHub refuses files over 100 MB) and a manifest.json pushed LAST,
so a half-uploaded branch is never restored. The compat key hashes the schema, firmware, recipe and
toolchain; the manifest also records the stock and program SHA-256, which restore checks.

Where the cache is: $OMFW_PRIVATE_CACHE, else "remote" in <workspace>/cache.json. Neither is ever committed;
without one, the workbench simply analyses afresh. `save` refuses a remote that GitHub reports as public,
and asks for explicit confirmation when visibility cannot be checked.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request

from . import analyse, toolchain
from .common import GHIDRA_SCRIPTS, SCHEMA, State, WorkbenchError, log, now, read_json, sha256_file, write_json

PART_BYTES = 95 * 1024 * 1024
ENTRIES = ('projects', 'export', 'inventory.json', 'state.json')
NO_SNAPSHOT = 3


def remote(ws):
    configured = os.environ.get('OMFW_PRIVATE_CACHE') or (read_json(ws.root / 'cache.json', {}) or {}).get('remote')
    return configured or None


def configure(ws, url, confirmed_private=False):
    write_json(ws.root / 'cache.json', {'remote': url, 'confirmed_private': bool(confirmed_private),
                                        'configured_at': now()})


def visibility(url):
    """'private', 'public' or 'unknown', from GitHub's API (a private repo is 404 to the anonymous)."""
    match = re.match(r'https://github\.com/([^/]+)/([^/.]+)', url or '')
    if not match:
        return 'unknown'
    try:
        with urllib.request.urlopen('https://api.github.com/repos/%s/%s' % match.groups(), timeout=30) as reply:
            return 'private' if json.load(reply).get('private') else 'public'
    except urllib.error.HTTPError as exc:
        return 'private' if exc.code == 404 else 'unknown'
    except OSError:
        return 'unknown'


def require_private(ws, url):
    seen = visibility(url)
    if seen == 'public':
        raise WorkbenchError('refusing to upload firmware-derived material: %s is PUBLIC' % url)
    if seen == 'unknown' and not (read_json(ws.root / 'cache.json', {}) or {}).get('confirmed_private') \
            and os.environ.get('OMFW_CACHE_CONFIRMED_PRIVATE') != '1':
        raise WorkbenchError('cannot confirm that %s is private; check it yourself, then run `workbench.py cache '
                             'configure URL --confirmed-private` (or set OMFW_CACHE_CONFIRMED_PRIVATE=1)' % url)
    return seen


def compat(ws, slug):
    fields = {'schema': SCHEMA, 'firmware': slug, 'recipe': analyse.RECIPE, 'toolchain': toolchain.info(ws)}
    return fields, hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:12]


def git(*args, **kwargs):
    kwargs.setdefault('check', True)
    return subprocess.run(['git'] + [str(a) for a in args], env=dict(os.environ, GIT_TERMINAL_PROMPT='0'),
                          **kwargs)


def snapshots(url, slug=None):
    prefix = 'refs/heads/workbench/' + (slug + '/' if slug else '')
    result = git('ls-remote', url, prefix + '*', capture_output=True, text=True, check=False)
    if result.returncode:
        raise WorkbenchError('private cache unreachable (%s): %s' % (
            url, (result.stderr.strip().splitlines() or [''])[-1]))
    found = []
    for line in result.stdout.splitlines():
        sha, ref = line.split('\t')
        match = re.fullmatch(r'refs/heads/workbench/([^/]+)/([0-9a-f]{12})/g(\d{4})', ref)
        if match:
            found.append({'ref': ref, 'branch': ref[len('refs/heads/'):], 'commit': sha, 'firmware': match.group(1),
                          'compat_key': match.group(2), 'generation': int(match.group(3))})
    return sorted(found, key=lambda s: s['generation'], reverse=True)


class PartWriter(io.RawIOBase):
    def __init__(self, directory):
        self.directory, self.parts, self.handle, self.size = directory, [], None, 0
        self.total = hashlib.sha256()

    def writable(self):
        return True

    def write(self, data):
        view, written = memoryview(data), 0
        while written < len(view):
            if self.handle is None or self.size == PART_BYTES:
                self._next()
            chunk = view[written:written + PART_BYTES - self.size]
            self.handle.write(chunk)
            self.digest.update(chunk)
            self.total.update(chunk)
            self.size += len(chunk)
            written += len(chunk)
        return written

    def _next(self):
        self._finish()
        path = self.directory / ('part-%03d' % len(self.parts))
        self.handle, self.size, self.digest = open(path, 'wb'), 0, hashlib.sha256()
        self.parts.append({'file': path.name})

    def _finish(self):
        if self.handle:
            self.handle.close()
            self.parts[-1].update(bytes=self.size, sha256=self.digest.hexdigest())
            self.handle = None

    def close(self):
        self._finish()
        super().close()


class PartReader(io.RawIOBase):
    def __init__(self, paths):
        self.paths, self.handle = list(paths), None

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            if self.handle is None:
                if not self.paths:
                    return 0
                self.handle = open(self.paths.pop(0), 'rb')
            count = self.handle.readinto(buffer)
            if count:
                return count
            self.handle.close()
            self.handle = None


def _safe_extract(archive, destination):
    if hasattr(tarfile, 'data_filter'):
        archive.extractall(destination, filter='data')
        return
    for member in archive:
        name = Path(member.name)
        if name.is_absolute() or '..' in name.parts or not (member.isfile() or member.isdir()):
            raise WorkbenchError('unsafe archive member: ' + member.name)
        archive.extract(member, destination)


def save(ws, slug, keep=2):
    url = remote(ws)
    if not url:
        raise WorkbenchError('no private cache configured (OMFW_PRIVATE_CACHE or `workbench.py cache configure`)')
    seen = require_private(ws, url)
    state = State(ws, slug)
    if not state.done('analyse') or not state.done('export'):
        raise WorkbenchError('%s: analysis and export must be complete before saving' % slug)
    if state.get('analyse').get('shared_with'):
        raise WorkbenchError('%s reuses %s; save that target instead' % (slug, state.get('analyse')['shared_with']))
    directory = ws.analysis_dir(slug)
    if any((directory / 'projects').glob('*.lock*')):
        raise WorkbenchError('the project is open in another Ghidra process')
    fields, key = compat(ws, slug)
    existing = [s for s in snapshots(url, slug) if s['compat_key'] == key]
    generation = 1 + max([s['generation'] for s in existing] or [0])
    branch = 'workbench/%s/%s/g%04d' % (slug, key, generation)
    work = ws.private / 'cache-upload' / slug
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    started = time.time()
    writer = PartWriter(work)
    with tarfile.open(fileobj=writer, mode='w|gz', compresslevel=6) as archive:
        for name in ENTRIES:
            if (directory / name).exists():
                archive.add(directory / name, arcname=name,
                            filter=lambda info: None if '.lock' in Path(info.name).name else info)
    writer.close()
    inventory = read_json(directory / 'inventory.json')
    export = read_json(directory / 'export/meta.json')
    manifest = {'schema': 'om-workbench-snapshot/1', 'compat': fields, 'compat_key': key, 'generation': generation,
                'firmware': slug, 'stock_sha256': inventory['stock_sha256'],
                'program_sha256': export['program_sha256'], 'functions': export['functions'],
                'decompiled': export['decompiled'], 'analysis_key': state.get('inventory').get('analysis_key'),
                'parts': writer.parts, 'archive_sha256': writer.total.hexdigest(),
                'archive_bytes': sum(p['bytes'] for p in writer.parts), 'created_at': now(),
                'remote_visibility_at_save': seen}
    log('%s: packed %d parts, %.1f MB' % (slug, len(writer.parts), manifest['archive_bytes'] / 1e6))
    git('init', '-q', work)
    git('-C', work, 'checkout', '-q', '--orphan', 'snapshot')
    identity = ['-c', 'user.name=om workbench cache', '-c', 'user.email=cache@invalid']
    for part in writer.parts:  # one part per push keeps each request small
        git('-C', work, 'add', part['file'])
        git('-C', work, *identity, 'commit', '-q', '-m', '%s %s' % (branch, part['file']))
        _push(work, url, branch)
    write_json(work / 'manifest.json', manifest)
    git('-C', work, 'add', 'manifest.json')
    git('-C', work, *identity, 'commit', '-q', '-m', 'Complete ' + branch)
    _push(work, url, branch)
    shutil.rmtree(work)
    for old in existing[max(keep - 1, 0):]:
        result = git('push', '-q', url, '--delete', old['branch'], check=False, capture_output=True)
        log(('pruned ' if result.returncode == 0 else 'could not delete (prune it from a local clone): ')
            + old['branch'])
    state.record('cache', 'done', key, branch=branch, saved_at=now(), seconds=round(time.time() - started),
                 archive_bytes=manifest['archive_bytes'])
    return {'branch': branch, 'bytes': manifest['archive_bytes'], 'seconds': round(time.time() - started)}


def _push(work, url, branch):
    for attempt in range(4):
        result = git('-C', work, 'push', '-q', url, 'HEAD:refs/heads/' + branch, check=False,
                     capture_output=True, text=True)
        if result.returncode == 0:
            return
        if 'non-fast-forward' in result.stderr or 'rejected' in result.stderr:
            raise WorkbenchError('another session saved %s at the same time: %s' % (branch, result.stderr.strip()))
        time.sleep(2 ** (attempt + 1))
    raise WorkbenchError('push to the private cache failed: ' + result.stderr.strip()[-300:])


def restore(ws, target):
    """Restore the newest compatible snapshot for TARGET. Returns 0, or NO_SNAPSHOT."""
    url = remote(ws)
    if not url:
        return NO_SNAPSHOT
    slug = target['id']
    toolchain.ensure_ghidra(ws)
    fields, key = compat(ws, slug)
    candidates = [s for s in snapshots(url, slug) if s['compat_key'] == key]
    if not candidates:
        log('%s: no compatible snapshot in the private cache (compat %s)' % (slug, key))
        return NO_SNAPSHOT
    directory = ws.analysis_dir(slug)
    for snapshot in candidates:
        started = time.time()
        work = ws.private / 'cache-download' / slug
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        git('init', '-q', work)
        git('-C', work, 'fetch', '-q', '--depth', '1', url, snapshot['ref'])
        git('-C', work, '-c', 'advice.detachedHead=false', 'checkout', '-q', 'FETCH_HEAD')
        manifest = read_json(work / 'manifest.json')
        if not manifest:
            log('skipping incomplete snapshot ' + snapshot['branch'])
            continue
        if manifest.get('compat') != fields:
            log('skipping snapshot with a mismatched manifest: ' + snapshot['branch'])
            continue
        if target['expected_sha256'] and manifest['stock_sha256'] != target['expected_sha256']:
            raise WorkbenchError('%s was made from stock %s, not the recorded %s' % (
                snapshot['branch'], manifest['stock_sha256'], target['expected_sha256']))
        total = hashlib.sha256()
        for part in manifest['parts']:
            path = work / part['file']
            if sha256_file(path) != part['sha256'] or path.stat().st_size != part['bytes']:
                raise WorkbenchError('part %s of %s is corrupt' % (part['file'], snapshot['branch']))
            with open(path, 'rb') as handle:
                for block in iter(lambda: handle.read(1 << 20), b''):
                    total.update(block)
        if total.hexdigest() != manifest['archive_sha256']:
            raise WorkbenchError('archive checksum mismatch in ' + snapshot['branch'])
        staging = directory.with_name(directory.name + '.restoring')
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        reader = io.BufferedReader(PartReader(work / p['file'] for p in manifest['parts']), 1 << 20)
        with tarfile.open(fileobj=reader, mode='r|gz') as archive:
            _safe_extract(archive, staging)
        shutil.rmtree(work)
        meta = read_json(staging / 'export/meta.json') or {}
        if meta.get('program_sha256') != manifest['program_sha256'] or meta.get('functions') != manifest['functions']:
            raise WorkbenchError('restored export disagrees with its manifest: ' + snapshot['branch'])
        text, _ = analyse.ghidra(ws, staging / 'projects', slug, [
            '-process', 'main.bin', '-readOnly', '-noanalysis', '-scriptPath', GHIDRA_SCRIPTS,
            '-postScript', 'WbCheck.java'], staging / 'logs/restore-check.log')
        check = analyse.marker(text, 'WB_CHECK') or {}
        if check.get('program_sha256') != manifest['program_sha256'] or check.get('functions') != manifest['functions']:
            rejected = directory.with_name(directory.name + '.rejected-%d' % time.time())
            staging.rename(rejected)
            raise WorkbenchError('restored project does not match its manifest (%s); moved to %s' % (check, rejected))
        if directory.exists():
            shutil.move(str(directory), str(directory.with_name(directory.name + '.replaced-%d' % time.time())))
        staging.rename(directory)
        state = State(ws, slug)
        state.record('cache', 'restored', key, branch=snapshot['branch'], seconds=round(time.time() - started),
                     archive_bytes=manifest['archive_bytes'])
        log('%s: restored %s in %.0f s (%d functions)' % (slug, snapshot['branch'], time.time() - started,
                                                           manifest['functions']))
        return 0
    return NO_SNAPSHOT


def status(ws):
    url = remote(ws)
    if not url:
        return {'configured': False, 'note': 'no private cache: setup analyses afresh (the cache is optional)'}
    try:
        found = snapshots(url)
    except WorkbenchError as exc:
        return {'configured': True, 'error': str(exc)}
    return {'configured': True, 'snapshots': [{k: s[k] for k in ('firmware', 'branch', 'compat_key')} for s in found]}
