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
    started = time.time()
    inventory = read_json(directory / 'inventory.json')
    export = read_json(directory / 'export/meta.json')
    manifest = {'schema': 'om-workbench-snapshot/1', 'compat': fields, 'compat_key': key, 'generation': generation,
                'firmware': slug, 'stock_sha256': inventory['stock_sha256'],
                'program_sha256': export['program_sha256'], 'functions': export['functions'],
                'decompiled': export['decompiled'], 'analysis_key': state.get('inventory').get('analysis_key'),
                'created_at': now(), 'remote_visibility_at_save': seen}
    manifest = _upload(ws, url, branch, [(name, directory / name) for name in ENTRIES], manifest)
    for old in existing[max(keep - 1, 0):]:
        result = git('push', '-q', url, '--delete', old['branch'], check=False, capture_output=True)
        log(('pruned ' if result.returncode == 0 else 'could not delete (prune it from a local clone): ')
            + old['branch'])
    state.record('cache', 'done', key, branch=branch, saved_at=now(), seconds=round(time.time() - started),
                 archive_bytes=manifest['archive_bytes'])
    return {'branch': branch, 'bytes': manifest['archive_bytes'], 'seconds': round(time.time() - started)}


def _upload(ws, url, branch, entries, manifest):
    """Pack ENTRIES ([(arcname, path)]) into 95 MB parts and push them, one part per push, to BRANCH; then
    MANIFEST (with the part list added) last, so a half-uploaded branch is never restored."""
    work = ws.private / 'cache-upload' / branch.replace('/', '__')
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    writer = PartWriter(work)

    def keep(info):  # regular files and folders only: no sockets, locks or links
        if '.lock' in Path(info.name).name or not (info.isfile() or info.isdir()):
            return None
        return info

    with tarfile.open(fileobj=writer, mode='w|gz', compresslevel=6) as archive:
        for arcname, path in entries:
            if Path(path).exists():
                archive.add(path, arcname=arcname, filter=keep)
    writer.close()
    manifest = dict(manifest, parts=writer.parts, archive_sha256=writer.total.hexdigest(),
                    archive_bytes=sum(p['bytes'] for p in writer.parts))
    log('%s: packed %d parts, %.1f MB' % (branch, len(writer.parts), manifest['archive_bytes'] / 1e6))
    git('init', '-q', work)
    git('-C', work, 'checkout', '-q', '--orphan', 'snapshot')
    identity = ['-c', 'user.name=om workbench cache', '-c', 'user.email=cache@invalid']
    for part in writer.parts:
        git('-C', work, 'add', part['file'])
        git('-C', work, *identity, 'commit', '-q', '-m', '%s %s' % (branch, part['file']))
        _push(work, url, branch)
        (work / part['file']).unlink()  # pushed: free the space now
    write_json(work / 'manifest.json', manifest)
    git('-C', work, 'add', 'manifest.json')
    git('-C', work, *identity, 'commit', '-q', '-m', 'Complete ' + branch)
    _push(work, url, branch)
    shutil.rmtree(work)
    return manifest


def _download(ws, url, snapshot):
    """Fetch one snapshot branch. Returns (work dir, manifest), manifest None when incomplete."""
    work = ws.private / 'cache-download' / snapshot['branch'].replace('/', '__')
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    git('init', '-q', work)
    git('-C', work, 'fetch', '-q', '--depth', '1', url, snapshot['ref'])
    git('-C', work, '-c', 'advice.detachedHead=false', 'checkout', '-q', 'FETCH_HEAD')
    manifest = read_json(work / 'manifest.json')
    if not manifest:
        log('skipping incomplete snapshot ' + snapshot['branch'])
    return work, manifest


def _extract(work, manifest, branch, staging):
    """Check every part and the whole archive, then unpack into STAGING (replaced)."""
    total = hashlib.sha256()
    for part in manifest['parts']:
        path = work / part['file']
        if sha256_file(path) != part['sha256'] or path.stat().st_size != part['bytes']:
            raise WorkbenchError('part %s of %s is corrupt' % (part['file'], branch))
        with open(path, 'rb') as handle:
            for block in iter(lambda: handle.read(1 << 20), b''):
                total.update(block)
    if total.hexdigest() != manifest['archive_sha256']:
        raise WorkbenchError('archive checksum mismatch in ' + branch)
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    reader = io.BufferedReader(PartReader(work / p['file'] for p in manifest['parts']), 1 << 20)
    with tarfile.open(fileobj=reader, mode='r|gz') as archive:
        _safe_extract(archive, staging)
    shutil.rmtree(work)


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
        work, manifest = _download(ws, url, snapshot)
        if not manifest:
            continue
        if manifest.get('compat') != fields:
            log('skipping snapshot with a mismatched manifest: ' + snapshot['branch'])
            continue
        if target['expected_sha256'] and manifest['stock_sha256'] != target['expected_sha256']:
            raise WorkbenchError('%s was made from stock %s, not the recorded %s' % (
                snapshot['branch'], manifest['stock_sha256'], target['expected_sha256']))
        staging = directory.with_name(directory.name + '.restoring')
        _extract(work, manifest, snapshot['branch'], staging)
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


# ---------------------------------------------------------------- bundles: indexes, not analyses
#
# research        the public research index (SQLite) and the public Gortex graph, with the revision of every
#                 repository they were built from. Restore re-clones those revisions (public, fast) and
#                 unpacks the indexes, so both describe exactly the files on disk.
# firmware-graph  the private Gortex graph of pseudocode for the firmware it lists. Restore needs those
#                 firmware's exports (restored or generated first) and re-stages them before unpacking.
#
# Gortex graphs record absolute paths, so they are reused only in a workspace at the same path (the
# default ~/.cache/om-firmware-workbench in every cloud session); elsewhere the indexes are rebuilt.

BUNDLES = ('research', 'firmware-graph')


def bundle_compat(kind):
    fields = {'schema': SCHEMA, 'bundle': kind, 'gortex': toolchain.PINS['gortex_version']}
    return fields, hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:12]


def save_bundle(ws, kind, keep=2):
    from . import gortex, repos
    if kind not in BUNDLES:
        raise WorkbenchError('bundle is one of ' + ', '.join(BUNDLES))
    url = remote(ws)
    if not url:
        raise WorkbenchError('no private cache configured')
    seen = require_private(ws, url)
    fields, key = bundle_compat(kind)
    existing = [s for s in snapshots(url, '_' + kind) if s['compat_key'] == key]
    branch = 'workbench/_%s/%s/g%04d' % (kind, key, 1 + max([s['generation'] for s in existing] or [0]))
    started = time.time()
    manifest = {'schema': 'om-workbench-bundle/1', 'bundle': kind, 'compat': fields, 'compat_key': key,
                'workspace_root': str(ws.root), 'created_at': now(), 'remote_visibility_at_save': seen}
    if kind == 'research':
        import sqlite3
        db = sqlite3.connect(str(ws.public_index()))
        manifest['repositories'] = dict(db.execute('SELECT repo, revision FROM repositories'))
        db.close()
        mirror = ws.repos_dir() / 'xulfr__om-firmware-atlas'
        if (mirror / '.git').is_dir():
            manifest['gortex_atlas_mirror'] = repos.head(mirror)
        gortex.stop(ws, 'public')  # a consistent store on disk
        entries = [('index/research.sqlite', ws.public_index()), ('gortex-home', gortex.home(ws, 'public'))]
    else:
        source = gortex.private_sources(ws)
        manifest['firmware'] = sorted(p.name for p in source.iterdir() if p.is_dir()) if source.is_dir() else []
        if not manifest['firmware']:
            raise WorkbenchError('no firmware in the private Gortex graph (workbench.py index --gortex first)')
        manifest['program_sha256'] = {fw: read_json(ws.analysis_dir(fw) / 'export/meta.json')['program_sha256']
                                      for fw in manifest['firmware']}
        gortex.stop(ws, 'private')
        entries = [('gortex-home', gortex.home(ws, 'private'))]
    manifest = _upload(ws, url, branch, entries, manifest)
    return {'branch': branch, 'bytes': manifest['archive_bytes'], 'seconds': round(time.time() - started)}


def bundle_requires(ws, kind):
    """Firmware the newest compatible bundle of KIND was built over ([] for research bundles)."""
    url = remote(ws)
    fields, key = bundle_compat(kind)
    for snapshot in [s for s in snapshots(url, '_' + kind) if s['compat_key'] == key] if url else []:
        work, manifest = _download(ws, url, snapshot)
        shutil.rmtree(work)
        if manifest:
            return manifest.get('firmware', [])
    return []


def restore_bundle(ws, kind):
    """Restore the newest compatible bundle. Returns a summary, or None when there is none."""
    from . import gortex, repos
    url = remote(ws)
    if not url:
        return None
    fields, key = bundle_compat(kind)
    for snapshot in [s for s in snapshots(url, '_' + kind) if s['compat_key'] == key]:
        started = time.time()
        if kind == 'firmware-graph':
            peek, manifest = _download(ws, url, snapshot)
            missing = [fw for fw in (manifest or {}).get('firmware', [])
                       if (read_json(ws.analysis_dir(fw) / 'export/meta.json') or {}).get('program_sha256')
                       != manifest['program_sha256'][fw]]
            if not manifest or missing:
                shutil.rmtree(peek)
                log('firmware graph %s needs these analyses first: %s' % (snapshot['branch'], ', '.join(missing)))
                return None
            work = peek
        else:
            work, manifest = _download(ws, url, snapshot)
            if not manifest:
                continue
        staging = ws.root / ('bundle-%s.restoring' % kind)
        _extract(work, manifest, snapshot['branch'], staging)
        same_place = manifest['workspace_root'] == str(ws.root)
        result = {'branch': snapshot['branch'], 'gortex': 'restored' if same_place else
                  'not reused: built for %s; rebuild with `index --gortex`' % manifest['workspace_root']}
        if kind == 'research':
            entries = {e['repo']: e for e in repos.entries()}
            for repo, revision in manifest['repositories'].items():
                if repo in entries and repos.local_path(ws, entries[repo]) != repos.ATLAS:
                    repos.checkout(ws, entries[repo], revision)
            if manifest.get('gortex_atlas_mirror'):
                repos.checkout_path(ws.repos_dir() / 'xulfr__om-firmware-atlas',
                                    'https://github.com/xulfr/om-firmware-atlas', manifest['gortex_atlas_mirror'])
            ws.public_index().parent.mkdir(parents=True, exist_ok=True)
            (staging / 'index/research.sqlite').replace(ws.public_index())
            scope = 'public'
        else:
            for fw in manifest['firmware']:
                gortex.stage_firmware(ws, fw, ws.analysis_dir(fw) / 'export')
            scope = 'private'
        if same_place:
            gortex.stop(ws, scope)
            target = gortex.home(ws, scope)
            if target.exists():
                shutil.rmtree(target)
            (staging / 'gortex-home').replace(target)
        shutil.rmtree(staging)
        result['seconds'] = round(time.time() - started)
        log('%s bundle restored from %s in %d s' % (kind, snapshot['branch'], result['seconds']))
        return result
    return None
