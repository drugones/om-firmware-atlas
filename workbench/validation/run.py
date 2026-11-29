#!/usr/bin/env python3
"""Measure the workbench on representative research tasks against the existing workflow.

    python workbench/validation/run.py crossbody          cross-body function discovery against public ground truth
    python workbench/validation/run.py tasks              timing and answer size: workbench vs headless Ghidra + grep
    python workbench/validation/run.py determinism A.json B.json   compare two exports' meta and function sets

Ground truth comes only from public sources: functions the Atlas records on more than one body, and
routine names shared between public linker scripts of different bodies (caduceus-om5 / OMKit for E148,
caduceus-om3 for E147). The printed report holds addresses, names and metrics only, never pseudocode.
Tokens are estimated as ceil(UTF-8 bytes / 4), the Atlas's convention, not measured model usage.
"""
import collections
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wb import catalog, query, store, toolchain  # noqa: E402
from wb.analyse import headless_command, project_for  # noqa: E402
from wb.common import GHIDRA_SCRIPTS, Workspace  # noqa: E402

SYMBOL = re.compile(r'^\s*([A-Za-z_]\w*)\s*=\s*0x(6[0-9a-fA-F]{7})', re.M)
LINKER = {  # public files naming firmware routines, per Atlas firmware
    'om5-ii-1100': [('xulfr/caduceus-om5', 'firmware/om5ii/layout.ld'),
                    ('necrostaz/omkit', 'src/platform/om5m2/fw1100/fw.ld')],
    'om3-1100': [('androidfanman/caduceus-om3', 'firmware/src/editor.ld')],
}


def tokens(value):
    return math.ceil(len(json.dumps(value).encode()) / 4) if not isinstance(value, str) else math.ceil(len(value.encode()) / 4)


def ground_truth(ws):
    """[(name, fwA, addrA, fwB, addrB, source)] pairs believed to be the same routine."""
    pairs, by_title = [], collections.defaultdict(dict)
    for fw in catalog.targets():
        for row in catalog.address_records(fw):
            if row['category'] == 'function':
                by_title[row['title'].lower()][fw] = int(row['address'], 16)
    for title, places in by_title.items():
        items = sorted(places.items())
        for i, (a, x) in enumerate(items):
            for b, y in items[i + 1:]:
                pairs.append((title, a, x, b, y, 'atlas-records'))
    names = {}
    for fw, files in LINKER.items():
        merged = {}
        for repo, path in files:
            full = ws.repos_dir() / repo.replace('/', '__') / path
            if full.is_file():
                for name, value in SYMBOL.findall(full.read_text(errors='replace')):
                    merged.setdefault(name.removeprefix('f_'), int(value, 16))
        names[fw] = merged
    if len(names) == 2:
        (a, left), (b, right) = sorted(names.items())
        for name in sorted(set(left) & set(right)):
            pairs.append((name, a, left[name], b, right[name], 'public-linker-scripts'))
    return pairs


def crossbody(ws):
    db = store.private_db(ws)
    analysed = {r[0] for r in db.execute('SELECT id FROM firmware')}
    rows, summary = [], collections.Counter()
    for name, a, x, b, y, source in ground_truth(ws):
        if a not in analysed or b not in analysed:
            summary['skipped (not analysed)'] += 1
            continue
        for src, addr, dst, want in ((a, x, b, y), (b, y, a, x)):
            entry = db.execute('SELECT addr FROM functions WHERE fw=? AND addr=?', (src, addr)).fetchone()
            target = db.execute('SELECT addr FROM functions WHERE fw=? AND addr=?', (dst, want)).fetchone()
            if not entry or not target:
                summary['not a function entry in the analysis'] += 1
                rows.append({'name': name, 'from': src, 'to': dst, 'result': 'not a function entry',
                             'source': source})
                continue
            started = time.time()
            found = query.equivalents(ws, src, addr, db=db, others={dst})
            seconds = time.time() - started
            ranked = [int(c['addr'], 16) for c in found['candidates']]
            hit = want in ranked
            rank = ranked.index(want) + 1 if hit else None
            evidence = next((c['evidence'] for c in found['candidates'] if int(c['addr'], 16) == want), [])
            outcome = 'top' if rank == 1 else 'found' if hit else 'none' if not ranked else 'wrong'
            summary[outcome] += 1
            rows.append({'name': name, 'from': src, 'to': dst, 'result': outcome, 'rank': rank,
                         'candidates': len(ranked), 'evidence': evidence, 'source': source,
                         'ms': round(seconds * 1000, 1)})
    db.close()
    return {'pairs': rows, 'summary': dict(summary)}


def ghidra_query(ws, fw, script, *args):
    """The existing workflow's cost: one headless JVM per query against the saved project."""
    project_dir, project, program = project_for(ws, fw)
    started = time.time()
    caduceus = Path(os.environ.get('CADUCEUS_OM5', '/home/user/caduceus-om5')) / 'tools/ghidra'
    result = subprocess.run(headless_command(ws, project_dir, project, '-process', program, '-readOnly',
                                             '-noanalysis', '-scriptPath', '%s;%s' % (caduceus, GHIDRA_SCRIPTS),
                                             '-postScript', script, *args),
                            env=dict(os.environ, JAVA_HOME=str(toolchain.java_home(ws))),
                            capture_output=True, text=True)
    out = next((line for line in result.stdout.splitlines() if 'OM5_' in line), '')
    return time.time() - started, out


def grep_repos(ws, address):
    started = time.time()
    result = subprocess.run(['grep', '-rniI', '--exclude-dir=.git', address, str(ws.repos_dir())],
                            capture_output=True, text=True)
    return time.time() - started, result.stdout


def tasks(ws, fw, address, name):
    report = {'firmware': fw, 'function': address}
    t, value = time.time(), query.function(ws, fw, address)
    report['workbench_function'] = {'seconds': round(time.time() - t, 3), 'tokens': tokens(value),
                                    'callers': value['callers']['count'], 'research': len(value['research']),
                                    'equivalents': len(value['equivalents'])}
    seconds, out = ghidra_query(ws, fw, 'find_refs.py', address)
    report['ghidra_headless_refs'] = {'seconds': round(seconds, 1), 'tokens': tokens(out), 'answered': bool(out)}
    seconds, out = grep_repos(ws, address[2:])
    report['grep_research'] = {'seconds': round(seconds, 2), 'tokens': tokens(out),
                               'lines': out.count('\n'), 'camera_scoped': False}
    t, value = time.time(), query.research(ws, fw, int(address, 16))
    report['workbench_research'] = {'seconds': round(time.time() - t, 3), 'tokens': tokens(value),
                                    'mentions': len(value['mentions'])}
    return report


def version_tracking(ws, source, dest):
    """Run Ghidra's Auto Version Tracking between two analysed bodies in a scratch private project, then compare
    its function matches with the workbench's Function ID / string candidates."""
    import shutil
    from wb.analyse import ghidra
    work = ws.private / 'vt' / ('%s__%s' % (source, dest))
    if work.exists():
        shutil.rmtree(work)
    (work / 'project').mkdir(parents=True)
    timings = {}
    for fw in (source, dest):
        project_dir, project, program = project_for(ws, fw)
        _, seconds = ghidra(ws, project_dir, project, ['-process', program, '-readOnly', '-noanalysis', '-scriptPath',
                            GHIDRA_SCRIPTS, '-postScript', 'WbPackGzf.java', work / (fw + '.gzf')], work / (fw + '-pack.log'))
        timings['pack_' + fw] = round(seconds)
        _, seconds = ghidra(ws, work / 'project', 'vt', ['-import', work / (fw + '.gzf'), '-noanalysis'],
                            work / (fw + '-import.log'))
        timings['import_' + fw] = round(seconds)
    vt_scripts = toolchain.ghidra_home(ws) / 'Ghidra/Features/VersionTracking/ghidra_scripts'
    _, seconds = ghidra(ws, work / 'project', 'vt', [
        '-process', dest + '.gzf', '-noanalysis', '-scriptPath', '%s;%s' % (vt_scripts, GHIDRA_SCRIPTS),
        '-postScript', 'AutoVersionTrackingScript.java', '/', 'session', '/' + source + '.gzf',
        '-postScript', 'WbVtDump.java', '/session', work / 'matches.jsonl'], work / 'autovt.log', maxmem='6G')
    timings['auto_vt'] = round(seconds)
    matches = [json.loads(line) for line in open(work / 'matches.jsonl')]
    accepted = {(int(m['source'], 16), int(m['dest'], 16)) for m in matches if m['status'] == 'ACCEPTED'}
    db = store.private_db(ws)
    fid = set()
    for addr, full, specific in db.execute('SELECT addr, fid_full, fid_specific FROM functions WHERE fw=? AND '
                                           'fid_units>=8 AND fid_full IS NOT NULL', (source,)):
        rows = db.execute('SELECT addr FROM functions WHERE fw=? AND fid_full=? AND fid_specific=?',
                          (dest, full, specific)).fetchall()
        mine = db.execute('SELECT count(*) FROM functions WHERE fw=? AND fid_full=? AND fid_specific=?',
                          (source, full, specific)).fetchone()[0]
        if len(rows) == 1 and mine == 1:
            fid.add((addr, rows[0][0]))
    sizes = dict(db.execute('SELECT fw, count(*) FROM functions WHERE fw IN (?,?) GROUP BY fw', (source, dest)))
    db.close()
    for path in work.glob('*.gzf'):
        path.unlink()  # firmware copies; the scratch project stays private until removed
    by_correlator = collections.Counter(m['correlator'] for m in matches)
    return {'source': source, 'dest': dest, 'functions': sizes, 'timings_s': timings,
            'vt_matches': len(matches), 'vt_accepted': len(accepted), 'by_correlator': dict(by_correlator),
            'fid_exact_unique_pairs': len(fid), 'agree': len(fid & accepted),
            'fid_only': len(fid - accepted), 'vt_only': len(accepted - fid),
            'disagree_same_source': len({s for s, d in fid} & {s for s, d in accepted - fid})}


def determinism(a, b):
    left, right = (json.loads(Path(p).read_text()) for p in (a, b))
    keys = ('program_sha256', 'functions', 'instructions', 'calls', 'strings', 'fid_hashed')
    return {k: {'a': left.get(k), 'b': right.get(k), 'same': left.get(k) == right.get(k)} for k in keys}


def main():
    ws = Workspace().check_location()
    what = sys.argv[1] if len(sys.argv) > 1 else 'crossbody'
    if what == 'crossbody':
        result = crossbody(ws)
    elif what == 'tasks':
        result = [tasks(ws, *row) for row in (
            ('om5-ii-1100', '0x60023818', 'malloc'), ('om3-1100', '0x60518381', 'colour builder'),
            ('ep7-1100', '0x60022782', 'malloc'), ('em5-iii-1700', '0x60021020', 'image entry'))
            if (ws.analysis_dir(row[0]) / 'export').is_dir()]
    elif what == 'vt':
        result = version_tracking(ws, sys.argv[2], sys.argv[3])
    elif what == 'determinism':
        result = determinism(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)
    print(json.dumps(result, indent=1))


if __name__ == '__main__':
    main()
