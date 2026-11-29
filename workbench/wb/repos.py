"""Public research repositories the Atlas cites: clone, detect updates and index their text.

Repositories are cloned shallow at their default branch into public/repos and treated as DATA: nothing in
them is executed, built or installed (Atlas AGENTS.md). Git LFS objects are not fetched. The Atlas-reviewed
revisions are kept alongside, so an agent can tell "what the Atlas read" from "what upstream says now".
"""
import os
from pathlib import Path
import re
import subprocess

from . import catalog
from .common import ATLAS, WorkbenchError, now
from . import store

TEXT = {'.md', '.txt', '.rst', '.py', '.c', '.h', '.s', '.S', '.asm', '.inc', '.js', '.mjs', '.ts', '.json',
        '.yaml', '.yml', '.toml', '.csv', '.java', '.sh', '.ld', '.lds', '.html', '.ipynb', '.go', '.rs',
        '.sleigh', '.slaspec', '.sinc', '.cspec', '.pspec', '.ldefs', '.ini', '.cfg', ''}
MAX_BYTES = 2 * 1024 * 1024
ADDRESS = re.compile(r'(?<![0-9A-Za-z_])0x([4-9a-bA-B][0-9a-fA-F]{7})(?![0-9A-Za-z_])')


def _git(*args, check=True, **kwargs):
    env = dict(os.environ, GIT_LFS_SKIP_SMUDGE='1', GIT_TERMINAL_PROMPT='0')
    return subprocess.run(['git'] + [str(a) for a in args], check=check, capture_output=True, text=True,
                          env=env, **kwargs)


def entries(names=()):
    every = catalog.research_repositories()
    if not names:
        return every
    wanted = {n.lower() for n in names}
    chosen = [e for e in every if e['repo'].lower() in wanted or e['repo'].split('/')[1].lower() in wanted]
    if len(chosen) != len(wanted):
        raise WorkbenchError('unknown research repository in %s; known: %s' % (
            ', '.join(names), ', '.join(e['repo'] for e in every)))
    return chosen


def local_path(ws, entry):
    if entry['repo'].lower() == 'xulfr/om-firmware-atlas':
        return ATLAS  # the Atlas indexes itself from this checkout
    return ws.repos_dir() / catalog.repo_path(entry)


def remote_head(entry):
    result = _git('ls-remote', entry['url'], 'HEAD', check=False, timeout=120)
    if result.returncode:
        return None, (result.stderr.strip().splitlines() or ['unreachable'])[-1]
    return result.stdout.split()[0] if result.stdout else None, None


def head(path):
    result = _git('-C', path, 'rev-parse', 'HEAD', check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def sync(ws, entry):
    """Clone or fast-forward one repository. Returns its status row."""
    path = local_path(ws, entry)
    row = {'repo': entry['repo'], 'path': str(path), 'atlas_revisions': entry['revisions']}
    if path == ATLAS:
        row.update(revision=head(path), status='local-checkout')
        return row
    before = head(path)
    try:
        if before is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            _git('clone', '-q', '--depth', '1', '--no-tags', entry['url'], path, timeout=900)
        else:
            _git('-C', path, 'fetch', '-q', '--depth', '1', 'origin', 'HEAD', timeout=900)
            _git('-C', path, 'reset', '-q', '--hard', 'FETCH_HEAD')
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        row.update(status='unavailable', error=str(getattr(exc, 'stderr', exc)).strip()[-300:], revision=before)
        return row
    after = head(path)
    row.update(revision=after, previous=before, status='cloned' if before is None else
               ('updated' if after != before else 'unchanged'))
    row['atlas_reviewed_head'] = after in entry['revisions']
    return row


def checkout_path(path, url, revision):
    """Make PATH a shallow clone of URL at exactly REVISION (fetched by commit id)."""
    path = Path(path)
    if not (path / '.git').is_dir():
        path.mkdir(parents=True, exist_ok=True)
        _git('init', '-q', path)
        _git('-C', path, 'remote', 'add', 'origin', url)
    if head(path) != revision:
        _git('-C', path, 'fetch', '-q', '--depth', '1', 'origin', revision, timeout=900)
        _git('-C', path, '-c', 'advice.detachedHead=false', 'checkout', '-q', '--force', 'FETCH_HEAD')
    return head(path)


def checkout(ws, entry, revision):
    return checkout_path(local_path(ws, entry), entry['url'], revision)


def licence(path):
    for name in ('LICENSE', 'LICENSE.md', 'LICENSE.txt', 'COPYING', 'LICENCE'):
        candidate = Path(path) / name
        if candidate.is_file():
            first = next((line.strip() for line in candidate.read_text(errors='replace').splitlines()
                          if line.strip()), '')
            return '%s: %s' % (name, first[:80])
    return None


def _files(path):
    if (Path(path) / '.git').exists():
        listed = _git('-C', path, 'ls-files', '-z', check=False).stdout.split('\0')
    else:
        listed = [str(p.relative_to(path)) for p in Path(path).rglob('*') if p.is_file()]
    for relative in listed:
        if not relative:
            continue
        full = Path(path) / relative
        if full.suffix not in TEXT or not full.is_file() or full.stat().st_size > MAX_BYTES:
            continue
        yield relative, full


def index(ws, entry):
    """Rebuild this repository's rows in the public index. Firmware-free by construction: only files from a
    public repository go in."""
    path = local_path(ws, entry)
    revision = head(path)
    cameras = sorted({c for p in entry['projects'] for c in _project_cameras(p)})
    db = store.public_db(ws, create=True)
    count = 0
    with db:
        db.execute('DELETE FROM documents_fts WHERE repo=?', (entry['repo'],))
        db.execute('DELETE FROM documents WHERE repo=?', (entry['repo'],))
        db.execute('DELETE FROM mentions WHERE repo=?', (entry['repo'],))
        for relative, full in _files(path):
            if path == ATLAS and relative.startswith(('views/', 'site/', '.build/')):
                continue  # generated copies of records
            data = full.read_bytes()
            if b'\0' in data[:4096]:
                continue
            text = data.decode('utf-8', errors='replace')
            db.execute('INSERT INTO documents(repo, revision, path, kind, bytes) VALUES (?,?,?,?,?)',
                       (entry['repo'], revision, relative, full.suffix.lstrip('.') or 'text', len(data)))
            db.execute('INSERT INTO documents_fts VALUES (?,?,?)', (entry['repo'], relative, text))
            for number, line in enumerate(text.splitlines(), 1):
                for match in ADDRESS.finditer(line):
                    db.execute('INSERT INTO mentions VALUES (?,?,?,?,?,?,?)', (
                        entry['repo'], revision, relative, number, int(match.group(1), 16), line.strip()[:240],
                        ','.join(cameras)))
            count += 1
        db.execute('INSERT OR REPLACE INTO repositories VALUES (?,?,?,?,?)',
                   (entry['repo'], revision, now(), count, licence(path)))
    db.close()
    return count


def _project_cameras(project_id):
    for record in catalog._records('projects'):
        if record['id'] == project_id:
            return record.get('camera_ids') or []
    return []


def freshness(ws, names=(), remote=True):
    """Per repository: Atlas-reviewed revisions, the indexed revision and (optionally) upstream HEAD."""
    db = store.public_db(ws, create=True)
    indexed = {r[0]: r for r in db.execute('SELECT repo, revision, indexed_at, files FROM repositories')}
    db.close()
    rows = []
    for entry in entries(names):
        row = {'repo': entry['repo'], 'atlas_revisions': entry['revisions'][-3:],
               'indexed_revision': indexed.get(entry['repo'], (None, None))[1],
               'indexed_at': indexed.get(entry['repo'], (None, None, None))[2]}
        if remote and local_path(ws, entry) != ATLAS:
            upstream, error = remote_head(entry)
            row['upstream_head'] = upstream
            if error:
                row['error'] = error
            row['changed_upstream'] = bool(upstream and upstream != row['indexed_revision'])
            row['atlas_has_seen_upstream_head'] = upstream in entry['revisions'] if upstream else None
        rows.append(row)
    return rows
