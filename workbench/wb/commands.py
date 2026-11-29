"""Command-line commands. Each returns a JSON-able result or an exit code."""
from concurrent.futures import ThreadPoolExecutor
import os
import sqlite3
import time

from . import acquire, analyse, cache, catalog, gortex, query, repos, store, toolchain
from .common import State, WorkbenchError, log, now, read_json, write_json


def _selection(args):
    return catalog.select(getattr(args, 'firmware', None) or (), getattr(args, 'camera', None) or ())


def _add_selection(parser):
    parser.add_argument('--camera', action='append', help='camera name, Atlas id or model code (repeatable)')
    parser.add_argument('--firmware', action='append', help='Atlas firmware id, e.g. om5-ii-1100 (repeatable)')


def _complete(ws, slug):
    state = State(ws, slug)
    return (state.done('export') or state.get('cache').get('status') == 'restored') and \
        (ws.analysis_dir(slug) / 'export/meta.json').is_file()


def _related_repos(targets):
    cameras = {t['camera_id'] for t in targets}
    chosen = []
    for entry in catalog.research_repositories():
        project_cameras = {c for p in entry['projects'] for c in repos._project_cameras(p)}
        if entry['repo'].lower() == 'xulfr/om-firmware-atlas' or project_cameras & cameras or not project_cameras:
            chosen.append(entry['repo'])
    return chosen


# ---------------------------------------------------------------- setup and analysis

def cmd_setup(ws, args):
    """Restore or generate everything for the selection, then build the indexes."""
    started = time.time()
    targets = _selection(args)
    toolchain.ensure_ghidra(ws)
    report = {'started_at': now(), 'firmware': {}, 'private_cache': cache.remote(ws) is not None}
    pending = []
    for target in targets:
        slug = target['id']
        if _complete(ws, slug) and not args.force:
            report['firmware'][slug] = 'already present'
            continue
        if not args.no_cache and cache.remote(ws):
            try:
                if cache.restore(ws, target) == 0:
                    report['firmware'][slug] = 'restored from private cache'
                    continue
            except WorkbenchError as exc:
                log('%s: cache restore failed (%s); analysing afresh' % (slug, exc))
        pending.append(target)

    def one(target):
        return analyse.run_target(ws, target, args.stock_dir or (), not args.no_download, True, args.threads, args.force)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for result in pool.map(one, pending):
            steps = result['steps']
            failed = {s: v.get('error') or v.get('reason') for s, v in steps.items()
                      if v.get('status') not in ('done', 'restored')}
            report['firmware'][result['firmware']] = 'generated' if not failed else {'incomplete': failed}
    if not args.no_cache and cache.remote(ws):
        if not args.no_research and not ws.public_index().is_file():
            report['research_bundle'] = _try(lambda: cache.restore_bundle(ws, 'research'))
        if args.firmware_graph and not gortex.private_sources(ws).is_dir():
            # The graph covers a fixed set of firmware; restore any of those analyses not selected here,
            # so the whole graph is usable (a few tens of seconds each from the same cache).
            every = catalog.targets()
            for fw in _try(lambda: cache.bundle_requires(ws, 'firmware-graph')) or []:
                if fw in every and not _complete(ws, fw):
                    report['firmware'][fw] = 'restored for the firmware graph' if _try(
                        lambda: cache.restore(ws, every[fw])) == 0 else 'not restored'
            report['firmware_graph_bundle'] = _try(lambda: cache.restore_bundle(ws, 'firmware-graph'))
    if args.save and cache.remote(ws):
        for target in pending:
            if _complete(ws, target['id']):
                report.setdefault('saved', {})[target['id']] = cache.save(ws, target['id'])
    report['index'] = cmd_index(ws, _Args(firmware=[t['id'] for t in targets], camera=None, repo=None,
                                          no_research=args.no_research, no_gortex=args.no_gortex,
                                          firmware_graph=args.firmware_graph,
                                          restored_graphs={scope for scope, key in (('public', 'research_bundle'),
                                                           ('private', 'firmware_graph_bundle'))
                                                           if (report.get(key) or {}).get('gortex') == 'restored'}))
    report['seconds'] = round(time.time() - started)
    write_json(ws.root / 'last-setup.json', report)
    return report


def _try(action):
    try:
        return action()
    except (WorkbenchError, OSError) as exc:
        log('optional step skipped: %s' % exc)
        return {'error': str(exc)}


class _Args:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def cmd_analyse(ws, args):
    targets = _selection(args)
    toolchain.ensure_ghidra(ws)

    def one(target):
        return analyse.run_target(ws, target, args.stock_dir or (), not args.no_download, not args.no_export,
                                  args.threads, args.force)

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(one, targets))
    return {r['firmware']: {s: v.get('status') for s, v in r['steps'].items()} for r in results}


def cmd_index(ws, args):
    """Load exports into the private index; sync and index public research; optionally Gortex."""
    targets = _selection(args)
    result = {'private': {}, 'public': {}}
    for target in targets:
        slug = target['id']
        if not _complete(ws, slug):
            result['private'][slug] = 'no export'
            continue
        directory = ws.analysis_dir(slug)
        state = State(ws, slug)
        export_meta = read_json(directory / 'export/meta.json')
        fingerprint = '%s:%s' % (export_meta['program_sha256'], export_meta['functions'])
        if state.done('index', fingerprint) and ws.private_index().is_file():
            result['private'][slug] = 'up to date'
            continue
        started = time.time()
        meta = store.load_firmware(ws, slug, directory / 'export', read_json(directory / 'inventory.json'), state.data)
        state.record('index', 'done', fingerprint, seconds=round(time.time() - started))
        result['private'][slug] = {'functions': meta['functions'], 'seconds': round(time.time() - started)}
    if not args.no_research:
        names = args.repo or _related_repos(targets)
        for entry in repos.entries(names):
            row = repos.sync(ws, entry)
            if row['status'] != 'unavailable':
                row['files'] = repos.index(ws, entry)
            result['public'][entry['repo']] = {k: row.get(k) for k in ('status', 'revision', 'files', 'error')}
    restored = getattr(args, 'restored_graphs', set())
    # A graph restored in this run is complete for its pinned revisions; the daemon reconciles newer files
    # itself when it starts, so re-tracking here would only repeat minutes of work.
    if not args.no_research and not args.no_gortex and 'public' not in restored:
        result['gortex_research'] = _try(lambda: gortex.index_public(ws, args.repo or _related_repos(targets)))
    if args.firmware_graph and 'private' not in restored:
        result['gortex_firmware'] = _try(lambda: gortex.index_private(
            ws, [t['id'] for t in targets if _complete(ws, t['id'])]))
    return result


# ---------------------------------------------------------------- status and maintenance

def cmd_status(ws, args):
    targets = catalog.targets()
    rows = {}
    for slug, target in sorted(targets.items()):
        steps = State(ws, slug).data['steps']
        row = {step: {k: v for k, v in value.items() if k in ('status', 'at', 'seconds', 'error', 'reason',
                                                                'functions', 'decompiled', 'shared_with', 'branch')}
               for step, value in steps.items()}
        inventory = read_json(ws.analysis_dir(slug) / 'inventory.json') or {}
        if inventory.get('container_error'):
            row['container_note'] = inventory['container_error']
        if inventory.get('warnings'):
            row['warnings'] = inventory['warnings']
        rows[slug] = row or 'not set up'
    result = {'workspace': str(ws.root), 'firmware': rows, 'coverage': query.coverage(ws),
              'cameras_without_firmware_record': catalog.uncatalogued_cameras(),
              'sizes': store.size_report(ws), 'last_setup': (read_json(ws.root / 'last-setup.json') or {}).get('started_at')}
    if args.remote:
        result['private_cache'] = cache.status(ws)
        result['research'] = repos.freshness(ws)
    return result


def cmd_update(ws, args):
    """Detect new firmware, new OM releases and changed research; with --apply, process only what changed."""
    targets = list(catalog.targets().values())
    report = {'checked_at': now()}
    report['firmware_not_set_up'] = [t['id'] for t in targets if not _complete(ws, t['id'])]
    stale = []
    for target in targets:
        state = State(ws, target['id'])
        if state.done('analyse') and state.get('analyse').get('recipe') not in (None, analyse.RECIPE):
            stale.append(target['id'])
    report['analysis_recipe_changed'] = stale
    if not args.offline:
        report['om_server'] = [r for r in acquire.offers(targets) if r.get('new_release') or r.get('error')]
        report['research'] = [r for r in repos.freshness(ws) if r.get('changed_upstream') or r.get('error')
                              or not r.get('indexed_revision')]
    if args.apply:
        changed = [r['repo'] for r in report.get('research', []) if not r.get('error')]
        applied = {}
        if changed:
            for entry in repos.entries(changed):
                before = _mention_set(ws, entry['repo'])
                row = repos.sync(ws, entry)
                applied[entry['repo']] = dict(status=row['status'], files=repos.index(ws, entry)
                                              if row['status'] != 'unavailable' else 0)
                applied[entry['repo']]['new_addresses'] = _new_mentions(ws, entry, before)
        report['applied_research'] = applied
        if args.analyse_new and report['firmware_not_set_up']:
            report['applied_firmware'] = cmd_setup(ws, _Args(
                firmware=report['firmware_not_set_up'], camera=None, force=False, no_cache=False,
                stock_dir=args.stock_dir, no_download=False, threads=None, jobs=1, save=args.save,
                no_research=True, no_gortex=True, firmware_graph=False))
    return report


def _mention_set(ws, repo):
    db = store.public_db(ws, create=True)
    rows = {(a, c) for a, c in db.execute('SELECT address, context FROM mentions WHERE repo=?', (repo,))}
    db.close()
    return rows


def _new_mentions(ws, entry, before, limit=50):
    """Address mentions the update added, each mapped to the containing function in every analysed firmware
    of the repository's cameras: what an upstream change means for the firmware already studied."""
    added = sorted(_mention_set(ws, entry['repo']) - before)
    cameras = {c for p in entry['projects'] for c in repos._project_cameras(p)}
    slugs = [t['id'] for t in catalog.targets().values() if t['camera_id'] in cameras and _complete(ws, t['id'])]
    result = []
    try:
        db = store.private_db(ws) if slugs else None
    except WorkbenchError:
        db = None
    for address, context in added[:limit]:
        row = {'address': '0x%08x' % address, 'context': context[:160]}
        if db:
            row['functions'] = {s: '0x%08x' % f for s in slugs
                                if (f := store.containing(db, s, address)) is not None}
        result.append(row)
    if db:
        db.close()
    return {'count': len(added), 'items': result}


# ---------------------------------------------------------------- queries

def cmd_query(ws, args):
    kind = args.kind
    if kind == 'function':
        return query.function(ws, args.fw, args.what)
    if kind == 'code':
        return query.pseudocode(ws, args.fw, args.what)
    if kind == 'equivalents':
        return query.equivalents(ws, args.fw, args.what)
    if kind == 'path':
        return query.callpath(ws, args.fw, args.what, args.to, args.depth)
    if kind == 'research':
        db = store.private_db(ws)
        entry = query.resolve(db, args.fw, args.what)
        db.close()
        return query.research(ws, args.fw, entry, patches_only=False)
    if kind == 'patches':
        db = store.private_db(ws)
        entry = query.resolve(db, args.fw, args.what)
        db.close()
        return query.research(ws, args.fw, entry, patches_only=True)
    if kind == 'search':
        try:
            return query.search(ws, args.what, args.scope, args.fw)
        except sqlite3.OperationalError as exc:
            raise WorkbenchError('search syntax: %s (quote phrases, e.g. \'"LOOKS.BIN"\')' % exc)
    raise WorkbenchError('unknown query ' + kind)


# ---------------------------------------------------------------- cache, gortex, mcp

def cmd_cache(ws, args):
    if args.action == 'status':
        return cache.status(ws)
    if args.action == 'configure':
        if not args.url:
            raise WorkbenchError('cache configure URL')
        seen = cache.visibility(args.url)
        if seen == 'public':
            raise WorkbenchError('%s is public: a private cache must be private' % args.url)
        cache.configure(ws, args.url, args.confirmed_private or seen == 'private')
        return {'remote': 'configured in %s (not in any repository)' % (ws.root / 'cache.json'), 'visibility': seen}
    targets = _selection(args)
    if args.action == 'save':
        return {t['id']: cache.save(ws, t['id']) for t in targets if _complete(ws, t['id'])}
    if args.action == 'restore':
        return {t['id']: 'restored' if cache.restore(ws, t) == 0 else 'no compatible snapshot' for t in targets}
    if args.action == 'save-bundle':
        return cache.save_bundle(ws, args.url)
    if args.action == 'restore-bundle':
        return cache.restore_bundle(ws, args.url) or 'no compatible bundle'
    raise WorkbenchError('unknown cache action')


def cmd_gortex(ws, args):
    if args.action == 'status':
        return gortex.status(ws)
    if args.action == 'stop':
        for scope in ('public', 'private'):
            gortex.stop(ws, scope)
        return 0
    if args.action == 'start':
        gortex.start(ws, args.scope)
        return 0
    if args.action == 'run':  # pass-through, e.g. `gortex run --scope private -- call search_text --arg query=x`
        if not args.rest or args.rest[0] != 'daemon':
            gortex.start(ws, args.scope)  # a restored graph has no daemon yet
            gortex.wait_ready(ws, args.scope)
        result = gortex.gortex(ws, args.scope, *args.rest, check=False)
        print(result.stdout, end='')
        return result.returncode
    raise WorkbenchError('unknown gortex action')


def cmd_mcp(ws, args):
    if args.server == 'gortex':
        command, environment = gortex.mcp_command(ws, args.scope)
        os.chdir(gortex.root(ws, args.scope))  # a session above the repositories spans all of them
        os.execve(command[0], command, environment)
    from . import mcp
    return mcp.serve(ws)


def register(sub):
    p = sub.add_parser('targets', help='Atlas firmware targets and their local state')
    p.set_defaults(func=lambda ws, a: cmd_status(ws, _Args(remote=False))['firmware'])

    p = sub.add_parser('setup', help='restore from the private cache, else generate; then index (resumable)')
    _add_selection(p)
    p.add_argument('--stock-dir', action='append', help='folder holding official update files')
    p.add_argument('--no-download', action='store_true', help="never contact OM's update server")
    p.add_argument('--no-cache', action='store_true', help='ignore a configured private cache')
    p.add_argument('--save', action='store_true', help='save newly generated analyses to the private cache')
    p.add_argument('--no-research', action='store_true', help='skip cloning and indexing research repositories')
    p.add_argument('--no-gortex', action='store_true', help='skip the Gortex graph of the research repositories')
    p.add_argument('--firmware-graph', action='store_true',
                   help='also build a (private) Gortex graph of the pseudocode')
    p.add_argument('--force', action='store_true')
    p.add_argument('--jobs', type=int, default=1, help='targets analysed in parallel (each JVM takes ~4 GB)')
    p.add_argument('--threads', type=int, help='decompiler threads per export')
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser('analyse', help='acquire, inventory, analyse and export only')
    _add_selection(p)
    p.add_argument('--stock-dir', action='append')
    p.add_argument('--no-download', action='store_true')
    p.add_argument('--no-export', action='store_true')
    p.add_argument('--force', action='store_true')
    p.add_argument('--jobs', type=int, default=1)
    p.add_argument('--threads', type=int)
    p.set_defaults(func=cmd_analyse)

    p = sub.add_parser('index', help='(re)build indexes from existing exports and research repositories')
    _add_selection(p)
    p.add_argument('--repo', action='append', help='research repository (owner/name), repeatable')
    p.add_argument('--no-research', action='store_true')
    p.add_argument('--no-gortex', action='store_true', help='skip the Gortex graph of the research repositories')
    p.add_argument('--firmware-graph', action='store_true', help='also build the Gortex graph of the pseudocode')
    p.set_defaults(func=cmd_index)

    p = sub.add_parser('status', help='coverage, freshness and failures')
    p.add_argument('--remote', action='store_true', help='also check the private cache and upstream repositories')
    p.set_defaults(func=cmd_status)

    p = sub.add_parser('update', help='detect new or changed firmware and research')
    p.add_argument('--offline', action='store_true', help='local checks only')
    p.add_argument('--apply', action='store_true', help='re-sync and re-index changed research repositories')
    p.add_argument('--analyse-new', action='store_true', help='with --apply, also set up new firmware records')
    p.add_argument('--save', action='store_true')
    p.add_argument('--stock-dir', action='append')
    p.set_defaults(func=cmd_update)

    p = sub.add_parser('query', help='function | code | equivalents | path | research | patches | search')
    p.add_argument('kind', choices=('function', 'code', 'equivalents', 'path', 'research', 'patches', 'search'))
    p.add_argument('what', help='address, function name, or search text')
    p.add_argument('--fw', help='firmware id, e.g. om5-ii-1100')
    p.add_argument('--to', help='path: target function')
    p.add_argument('--depth', type=int, default=6)
    p.add_argument('--scope', choices=('decomp', 'strings', 'research'), default='decomp')
    p.set_defaults(func=cmd_query)

    p = sub.add_parser('cache', help='status | configure URL | save | restore | save-bundle KIND | restore-bundle KIND')
    p.add_argument('action', choices=('status', 'configure', 'save', 'restore', 'save-bundle', 'restore-bundle'))
    p.add_argument('url', nargs='?', help='configure: the remote URL; *-bundle: research or firmware-graph')
    p.add_argument('--confirmed-private', action='store_true')
    _add_selection(p)
    p.set_defaults(func=cmd_cache)

    p = sub.add_parser('gortex', help='status | start | stop | run -- ARGS')
    p.add_argument('action', choices=('status', 'start', 'stop', 'run'))
    p.add_argument('--scope', choices=('public', 'private'), default='public')
    p.add_argument('rest', nargs='*')
    p.set_defaults(func=cmd_gortex)

    p = sub.add_parser('mcp', help='stdio MCP server: the workbench (default) or a scoped Gortex')
    p.add_argument('--server', choices=('workbench', 'gortex'), default='workbench')
    p.add_argument('--scope', choices=('public', 'private'), default='public')
    p.set_defaults(func=cmd_mcp)

    p = sub.add_parser('toolchain', help='install the pinned Ghidra, JDK and MN103 module (and Gortex)')
    p.add_argument('--gortex', action='store_true')
    p.set_defaults(func=lambda ws, a: dict(toolchain.ensure_ghidra(ws), **(
        {'gortex': str(toolchain.ensure_gortex(ws))} if a.gortex else {})))
