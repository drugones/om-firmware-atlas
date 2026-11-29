"""Inventory, import, analyse and export one firmware target (recipe ``flat-main/1``).

Recipe: decode the OE container; expand olycompress spans of the main component (kind 0x100); import that
image with Ghidra's BinaryLoader at the runtime base as one block (language MN103:LE:32:AM33-2); add the
module's default RAM block; seed the image entry and every Atlas-documented runtime address (functions
for documented entries, labels otherwise); run full auto-analysis with MN103FixCallFrames before and after;
then export functions, Function ID hashes, calls, strings and pseudocode read-only.

This is deliberately generic. It maps the whole expanded image, so inter-section padding and overlays are
not separated the way caduceus-om5's E148 native-section recipe separates them; treat function boundaries
in padding as suspect. Every step records its inputs' fingerprint, so a rerun skips finished work and an
interrupted step is redone from its start.
"""
import json
import os
import shutil
import subprocess
import time

from . import acquire as acquisition, catalog, container, toolchain
from .common import (GHIDRA_SCRIPTS, WORKBENCH, State, WorkbenchError, log, now, read_json, sha256_bytes,
                     write_json)

RECIPE = 'flat-main/1'
RECIPE_FILES = ('wb/analyse.py', 'wb/container.py', 'ghidra/WbSeed.java')
EXPORT_FILES = ('ghidra/WbExport.java',)


def _fingerprint(files, extra):
    digest = sha256_bytes(json.dumps(extra, sort_keys=True).encode())
    for relative in files:
        digest = sha256_bytes((digest + relative).encode() + (WORKBENCH / relative).read_bytes())
    return digest


def analysis_key(inventory, ws):
    """Identity of an analysis: the expanded main image, the recipe, the seeds and the toolchain. Two
    firmware targets with an identical main image and seeds share one analysis."""
    fields = {'recipe': RECIPE, 'image_sha256': inventory['main']['expanded_sha256'],
              'base': inventory['main']['runtime_base'], 'seeds': inventory['seeds_sha256'],
              'toolchain': toolchain.info(ws)}
    return sha256_bytes(json.dumps(fields, sort_keys=True).encode())[:16], fields


def headless_command(ws, project_dir, project, *args, maxmem=None):
    home = toolchain.ghidra_home(ws)
    maxmem = maxmem or os.environ.get('OMFW_GHIDRA_MAXMEM', '4G')
    return [str(home / 'support/launch.sh'), 'fg', 'jdk', 'Ghidra-Headless', maxmem,
            '-XX:ParallelGCThreads=2 -XX:CICompilerCount=2 -Djava.awt.headless=true',
            'ghidra.app.util.headless.AnalyzeHeadless', str(project_dir), project] + [str(a) for a in args]


def ghidra(ws, project_dir, project, args, logfile, maxmem=None):
    logfile.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with open(logfile, 'w', encoding='utf-8') as handle:
        result = subprocess.run(headless_command(ws, project_dir, project, *args, maxmem=maxmem),
                                env=dict(os.environ, JAVA_HOME=str(toolchain.java_home(ws))),
                                stdout=handle, stderr=subprocess.STDOUT)
    text = logfile.read_text(encoding='utf-8', errors='replace')
    if result.returncode or 'SCRIPT ERROR' in text or 'GhidraScriptLoadException' in text:
        raise WorkbenchError('Ghidra exited %d; see %s' % (result.returncode, logfile))
    return text, time.time() - started


def marker(text, name):
    for line in text.splitlines():
        at = line.find(name + ' {')
        if at >= 0:
            return json.JSONDecoder().raw_decode(line[at + len(name) + 1:])[0]
    return None


def inventory(ws, target, stock):
    data = open(stock['path'], 'rb').read()
    components, error = container.parse(data)
    mains = [c for c in components if c['kind'] == target['main_kind']]
    result = {'schema': 'om-workbench-inventory/1', 'firmware': target['id'], 'record': target['record_id'],
              'camera': target['camera_id'], 'stock_file': target['stock_file'], 'stock_sha256': stock['sha256'],
              'stock_bytes': stock['bytes'], 'verified_against': stock['verified_against'],
              'container_error': error,
              'components': [{k: v for k, v in c.items() if k != 'payload'} for c in components]}
    if not mains:
        result['main'] = None
        return result, None
    expanded, spans = container.expand(mains[0]['payload'])
    base, source = target.get('runtime_base'), target.get('runtime_base_source')
    if not base:
        guess, votes, runner_up = container.infer_base(expanded)
        base, source = '0x%08x' % guess, 'workbench-inferred now: %d votes, runner-up %d' % (votes, runner_up)
    score = container.string_pointer_score(expanded, int(base, 16))
    seeds = catalog.seeds(target['id'])
    result['main'] = {'component': mains[0]['index'], 'payload_sha256': mains[0]['sha256'],
                      'expanded_sha256': sha256_bytes(expanded), 'bytes': len(expanded), 'olycompress': spans,
                      'runtime_base': base, 'runtime_base_source': source, 'base_check': score}
    result['seeds'] = seeds
    result['seeds_sha256'] = sha256_bytes(json.dumps(seeds, sort_keys=True).encode())
    if score['score'] < 0.02:
        result['warnings'] = ['runtime base %s has a weak string-pointer score (%s): analysis may be wrong'
                              % (base, score['score'])]
    return result, expanded


def _shared_analysis(ws, key, slug):
    """Another target already analysed (or analysing) the identical image: reuse it."""
    registry = read_json(ws.private / 'analysis-keys.json', {})
    owner = registry.get(key)
    return owner if owner and owner != slug else None


def _register(ws, key, slug):
    path = ws.private / 'analysis-keys.json'
    registry = read_json(path, {})
    registry.setdefault(key, slug)
    write_json(path, registry)


def run_target(ws, target, stock_dirs=(), download=True, export=True, threads=None, force=False):
    slug = target['id']
    directory = ws.analysis_dir(slug)
    state = State(ws, slug)
    try:
        # 1. acquire
        stock = acquisition.acquire(ws, target, stock_dirs, download)
        state.record('acquire', 'done', stock['sha256'], **stock)

        # 2. inventory (cheap; always recomputed so a changed record or seed list is noticed)
        inv, image = inventory(ws, target, stock)
        write_json(directory / 'inventory.json', inv)
        if inv['main'] is None:
            state.record('inventory', 'unsupported', None, reason='no main component (kind %#x); container: %s'
                         % (target['main_kind'], inv['container_error']))
            return state.data
        toolchain.ensure_ghidra(ws)
        key, fields = analysis_key(inv, ws)
        state.record('inventory', 'done', key, analysis_key=key, components=len(inv['components']),
                     container_error=inv['container_error'], warnings=inv.get('warnings', []))

        shared = _shared_analysis(ws, key, slug)
        if shared:
            state.record('analyse', 'done', key, shared_with=shared,
                         note='identical main image, seeds and toolchain: analysis reused, not repeated')
            return state.data

        # 3. import + full analysis
        project_dir, project = directory / 'projects', slug
        recipe = _fingerprint(RECIPE_FILES, fields)
        if force or not state.done('analyse', key) or not (project_dir / (project + '.gpr')).is_file():
            if project_dir.exists():
                aside = directory / ('projects.incomplete-%d' % time.time())
                project_dir.rename(aside)
                shutil.rmtree(aside)  # a half-written project is never trusted
            project_dir.mkdir(parents=True)
            work = directory / 'input'
            work.mkdir(parents=True, exist_ok=True)
            image_path = work / 'main.bin'
            image_path.write_bytes(image)
            seeds_path = work / 'seeds.json'
            write_json(seeds_path, {'entry': inv['main']['runtime_base'], 'seeds': inv['seeds']})
            state.record('analyse', 'running', key, started=now())
            log('%s: import and full analysis (typically 15-40 minutes)' % slug)
            text, seconds = ghidra(ws, project_dir, project, [
                '-import', image_path, '-processor', toolchain.PINS['language'], '-loader', 'BinaryLoader',
                '-loader-baseAddr', inv['main']['runtime_base'], '-scriptPath', GHIDRA_SCRIPTS,
                '-preScript', 'MN103AddRamBlock.java', '-preScript', 'WbSeed.java', seeds_path,
                '-preScript', 'MN103FixCallFrames.java', '-postScript', 'MN103FixCallFrames.java',
                '-analysisTimeoutPerFile', '7200'], directory / 'logs/analyse.log')
            shutil.rmtree(work)  # the project holds the bytes; the input image is reproducible from stock
            if 'Analysis timed out' in text:
                state.record('analyse', 'incomplete', key, seconds=round(seconds), reason='analysis timeout')
                return state.data
            state.record('analyse', 'done', key, seconds=round(seconds), recipe=RECIPE, recipe_sha256=recipe,
                         seed_result=marker(text, 'WB_SEED'), toolchain=fields['toolchain'])
        _register(ws, key, slug)

        # 4. export
        if export:
            export_key = _fingerprint(EXPORT_FILES, {'analysis': key})
            if force or not state.done('export', export_key):
                out = directory / 'export'
                if out.exists():
                    shutil.rmtree(out)
                threads = threads or max(1, (os.cpu_count() or 2) - 1)
                state.record('export', 'running', export_key, started=now())
                text, seconds = ghidra(ws, project_dir, project, [
                    '-process', 'main.bin', '-readOnly', '-noanalysis', '-scriptPath', GHIDRA_SCRIPTS,
                    '-postScript', 'WbExport.java', out, '-threads', threads, '-firmware', slug],
                    directory / 'logs/export.log')
                meta = read_json(out / 'meta.json')
                state.record('export', 'done', export_key, seconds=round(seconds), **{
                    k: meta[k] for k in ('functions', 'instructions', 'calls', 'strings', 'fid_hashed',
                                         'decompiled', 'decompile_failed', 'program_sha256')})
    except WorkbenchError as exc:
        step = next((s for s, v in state.data['steps'].items() if v.get('status') == 'running'), 'acquire')
        state.record(step, 'failed', None, error=str(exc))
        log('%s: %s failed: %s' % (slug, step, exc))
    return state.data


def project_for(ws, slug):
    """(project dir, project name, program) holding SLUG's analysis, following shared analyses."""
    state = State(ws, slug)
    owner = state.get('analyse').get('shared_with') or slug
    return ws.analysis_dir(owner) / 'projects', owner, 'main.bin'
