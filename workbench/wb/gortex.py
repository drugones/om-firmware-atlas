"""Gortex as a search and navigation layer, in two isolated instances.

Gortex keeps all its state (graph store, daemon socket, config) under $HOME/.gortex, so each scope runs
with its own HOME and the two graphs can never mix:

  public   <workspace>/public/gortex-home    the Atlas checkout and the research repositories
  private  <workspace>/private/gortex-home   per-firmware pseudocode exported by Ghidra (PRIVATE)

Gortex's edges over pseudocode are re-parsed from Ghidra's own output, so they add navigation and search,
never new binary evidence. Its inferred edges (similar_to, semantically_related, name-resolved calls across
files) are leads; Ghidra's reference graph (store.py) stays the authority. Telemetry stays off.
"""
import os
import shutil
import subprocess
import time

from . import repos, toolchain
from .common import ATLAS, WorkbenchError, log


def home(ws, scope):
    if scope not in ('public', 'private'):
        raise WorkbenchError('scope is public or private')
    return (ws.public if scope == 'public' else ws.private) / 'gortex-home'


def env(ws, scope):
    path = home(ws, scope)
    path.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ, HOME=str(path), GORTEX_TELEMETRY='off', DO_NOT_TRACK='1', NO_COLOR='1')
    for name in ('XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'GORTEX_DAEMON_SOCKET'):
        environment.pop(name, None)  # everything must resolve under this scope's HOME
    return environment


def root(ws, scope):
    """The directory holding every repository of a scope. Gortex sessions opened here span all of them;
    a session opened inside one repository sees only that repository."""
    path = ws.repos_dir() if scope == 'public' else private_sources(ws)
    path.mkdir(parents=True, exist_ok=True)
    return path


def gortex(ws, scope, *args, check=True, timeout=1800, **kwargs):
    binary = toolchain.ensure_gortex(ws)
    kwargs.setdefault('cwd', str(root(ws, scope)))
    result = subprocess.run([str(binary)] + [str(a) for a in args], env=env(ws, scope), capture_output=True,
                            text=True, timeout=timeout, **kwargs)
    if check and result.returncode:
        raise WorkbenchError('gortex %s failed: %s' % (' '.join(map(str, args)), (result.stderr or result.stdout)[-400:]))
    return result


def private_sources(ws):
    return ws.private / 'gortex-src'


def stage_firmware(ws, slug, export_dir):
    """Copy (hard-link when possible) one firmware's pseudocode shards into the private Gortex tree."""
    source = export_dir / 'decomp'
    target = private_sources(ws) / slug
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for shard in sorted(source.glob('*.c')):
        try:
            os.link(shard, target / shard.name)
        except OSError:
            shutil.copyfile(shard, target / shard.name)
    if not (target / '.git').exists():  # a local, remote-less repository: Gortex indexes git work trees
        subprocess.run(['git', 'init', '-q', str(target)], check=True)
    return target


def start(ws, scope):
    status = gortex(ws, scope, 'daemon', 'status', check=False, timeout=60)
    if status.returncode == 0 and 'pid' in status.stdout:
        return
    gortex(ws, scope, 'daemon', 'start', '--detach', timeout=120)
    for _ in range(60):
        if gortex(ws, scope, 'daemon', 'status', check=False, timeout=60).returncode == 0:
            return
        time.sleep(1)
    raise WorkbenchError('gortex %s daemon did not start' % scope)


def stop(ws, scope):
    gortex(ws, scope, 'daemon', 'stop', check=False, timeout=120)


def wait_ready(ws, scope, limit=1800):
    started = time.time()
    while time.time() - started < limit:
        text = gortex(ws, scope, 'daemon', 'status', check=False, timeout=120).stdout
        if 'state     ready' in text or 'state ready' in text.replace('  ', ' '):
            return time.time() - started
        time.sleep(3)
    raise WorkbenchError('gortex %s index not ready after %d s' % (scope, limit))


def track(ws, scope, path):
    start(ws, scope)
    gortex(ws, scope, 'track', path, timeout=3600)


def atlas_mirror(ws):
    """A clone of the Atlas's committed state beside the research repositories, so one Gortex session spans
    both. Its generated views/ duplicate the records and are excluded in Gortex's own config."""
    mirror = ws.repos_dir() / 'xulfr__om-firmware-atlas'
    if not (mirror / '.git').is_dir():
        subprocess.run(['git', 'clone', '-q', '--depth', '1', 'file://' + str(ATLAS), str(mirror)], check=True)
    else:  # a restored mirror is detached at a pinned commit: move it to the checkout's current commit
        subprocess.run(['git', '-C', str(mirror), 'fetch', '-q', '--depth', '1', 'file://' + str(ATLAS), 'HEAD'],
                       check=False, capture_output=True)
        subprocess.run(['git', '-C', str(mirror), '-c', 'advice.detachedHead=false', 'checkout', '-q', '--force',
                        'FETCH_HEAD'], check=False, capture_output=True)
    return mirror


def index_public(ws, names=()):
    started = time.time()
    tracked = []
    for entry in repos.entries(names):
        path = repos.local_path(ws, entry)
        if path == ATLAS:
            path = atlas_mirror(ws)
        if path.is_dir():
            track(ws, 'public', path)
            if path.name == 'xulfr__om-firmware-atlas':
                gortex(ws, 'public', 'config', 'exclude', 'add', 'views/', '--repo', path.name, check=False)
            tracked.append(entry['repo'])
    seconds = wait_ready(ws, 'public')
    return {'scope': 'public', 'repositories': tracked, 'seconds': round(time.time() - started + seconds)}


def index_private(ws, slugs):
    started = time.time()
    done = []
    for slug in slugs:
        export_dir = ws.analysis_dir(slug) / 'export'
        if not (export_dir / 'decomp').is_dir():
            log('%s: no pseudocode export; skipped for Gortex' % slug)
            continue
        track(ws, 'private', stage_firmware(ws, slug, export_dir))
        done.append(slug)
    wait_ready(ws, 'private')
    return {'scope': 'private', 'firmware': done, 'seconds': round(time.time() - started)}


def status(ws):
    result = {}
    for scope in ('public', 'private'):
        if not home(ws, scope).is_dir():
            result[scope] = 'not built'
            continue
        out = gortex(ws, scope, 'repos', '--json', check=False, timeout=120)
        result[scope] = out.stdout.strip()[:4000] if out.returncode == 0 else 'daemon not running'
    return result


def mcp_command(ws, scope):
    """The stdio MCP command an agent runs, with the isolated HOME applied. Run it with the scope's root
    as working directory so the session spans every repository of the scope."""
    return [str(toolchain.gortex(ws)), 'mcp'], env(ws, scope)
