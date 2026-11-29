"""Research queries over the private index (Ghidra-derived) and the public research index.

Every answer labels where each relation comes from:
  ghidra        Ghidra's reference manager in the analysed project (authoritative for the binary, incomplete)
  atlas         a reviewed Atlas record that names this address for this firmware
  fid-exact     equal Ghidra Function ID full + specific hashes in another firmware (strong candidate)
  fid-full      equal full hash only: same instruction shape, different constants (candidate)
  string-anchor the other function references the same rare strings (candidate)
  text-mention  an address string in a public research file whose project covers this camera (a lead only)
Candidates and leads are not verified equivalence or evidence: confirm in Ghidra before relying on them.
"""
import collections
import json
import re

from . import catalog, store
from .common import WorkbenchError

PATCH_PATH = re.compile(r'(patch|hook|edit|release|mods?[/_.]|asm|\.s$|\.S$|build)', re.I)


def _addr(value):
    return '0x%08x' % value if value is not None else None


def resolve(db, fw, what):
    """A function entry from an address (containing function) or a name."""
    if re.fullmatch(r'(0x)?[0-9a-fA-F]{6,8}', what):
        address = int(what, 16)
        entry = store.containing(db, fw, address)
        if entry is None:
            row = db.execute('SELECT addr FROM functions WHERE fw=? AND addr=?', (fw, address)).fetchone()
            entry = row[0] if row else None
        if entry is None:
            raise WorkbenchError('%s: no function contains %s in the current analysis (not proof that none does)'
                                 % (fw, what))
        return entry
    rows = db.execute('SELECT addr FROM functions WHERE fw=? AND name=?', (fw, what)).fetchall()
    if len(rows) != 1:
        raise WorkbenchError('%s: %d functions named %s' % (fw, len(rows), what))
    return rows[0][0]


def _names(db, fw, addresses):
    if not addresses:
        return {}
    marks = ','.join('?' * len(addresses))
    return dict(db.execute('SELECT addr, name FROM functions WHERE fw=? AND addr IN (%s)' % marks,
                           [fw] + list(addresses)).fetchall())


def function(ws, fw, what, limit=25):
    db = store.private_db(ws)
    entry = resolve(db, fw, what)
    row = db.execute('SELECT name, name_source, size, end, fid_full, fid_specific, fid_units, indirect_calls, '
                     'strings FROM functions WHERE fw=? AND addr=?', (fw, entry)).fetchone()
    callees = [r[0] for r in db.execute('SELECT DISTINCT callee FROM calls WHERE fw=? AND caller=?', (fw, entry))]
    callers = [r[0] for r in db.execute('SELECT DISTINCT caller FROM calls WHERE fw=? AND callee=?', (fw, entry))]
    names = _names(db, fw, set(callees[:limit] + callers[:limit]))
    string_addrs = [int(s, 16) for s in json.loads(row[8])][:limit]
    strings = [r[0] for r in db.execute(
        'SELECT value FROM strings WHERE fw=? AND addr IN (%s)' % ','.join('?' * len(string_addrs)),
        [fw] + string_addrs)] if string_addrs else []
    result = {
        'firmware': fw, 'function': _addr(entry), 'name': row[0], 'name_source': row[1], 'size': row[2],
        'end': _addr(row[3]), 'fid': {'full': row[4], 'specific': row[5], 'units': row[6]},
        'provenance': 'ghidra',
        'callers': {'count': len(callers), 'items': [{'addr': _addr(a), 'name': names.get(a)} for a in callers[:limit]]},
        'callees': {'count': len(callees), 'items': [{'addr': _addr(a), 'name': names.get(a)} for a in callees[:limit]]},
        'indirect_calls': row[7], 'strings': strings,
        'atlas': [dict(zip(('address', 'record_id', 'category', 'title', 'path', 'relation'), r)) for r in db.execute(
            'SELECT printf("0x%08x", addr), record_id, category, title, path, relation FROM atlas_links '
            'WHERE fw=? AND function=?', (fw, entry))],
    }
    result['research'] = research(ws, fw, entry, row[3], db=db)['mentions'][:limit]
    result['equivalents'] = equivalents(ws, fw, entry, db=db)['candidates'][:limit]
    if row[7]:
        result['note'] = 'has %d indirect calls: callees through pointers are missing from the call list' % row[7]
    db.close()
    return result


def pseudocode(ws, fw, what):
    db = store.private_db(ws)
    entry = resolve(db, fw, what)
    row = db.execute('SELECT name, code FROM decomp WHERE fw=? AND addr=?', (fw, _addr(entry))).fetchone()
    db.close()
    if not row:
        raise WorkbenchError('no pseudocode for %s %s' % (fw, _addr(entry)))
    return {'firmware': fw, 'function': _addr(entry), 'name': row[0], 'provenance': 'ghidra-decompiler (inferred)',
            'code': row[1]}


def equivalents(ws, fw, entry, db=None, others=None):
    """Candidate equivalents of one function in other analysed firmware."""
    own = db is None
    db = db or store.private_db(ws)
    entry = entry if isinstance(entry, int) else resolve(db, fw, entry)
    row = db.execute('SELECT fid_full, fid_specific, fid_units, strings, name FROM functions WHERE fw=? AND addr=?',
                     (fw, entry)).fetchone()
    found = collections.OrderedDict()
    if row[0] and row[2] >= 8:  # tiny functions collide everywhere; FID itself ignores them
        for other, addr, specific, name in db.execute(
                'SELECT fw, addr, fid_specific, name FROM functions WHERE fid_full=? AND fw!=?', (row[0], fw)):
            if others and other not in others:
                continue
            kind = 'fid-exact' if specific == row[1] else 'fid-full'
            found.setdefault((other, addr), {'firmware': other, 'addr': _addr(addr), 'name': name, 'evidence': []})[
                'evidence'].append(kind)
    values = [r[0] for r in db.execute(
        'SELECT value FROM strings WHERE fw=? AND addr IN (%s)' % ','.join('?' * len(json.loads(row[3]))),
        [fw] + [int(s, 16) for s in json.loads(row[3])])] if json.loads(row[3]) else []
    for value in values:
        if len(value) < 8:
            continue
        users = db.execute('SELECT fw, functions FROM strings WHERE value=? AND fw!=?', (value, fw)).fetchall()
        for other, functions in users:
            funcs = json.loads(functions)
            if others and other not in others or len(funcs) != 1:
                continue  # only strings used by exactly one function there are anchors
            addr = int(funcs[0], 16)
            item = found.setdefault((other, addr), {'firmware': other, 'addr': funcs[0], 'name': None, 'evidence': []})
            item['evidence'].append('string-anchor: ' + value[:60])
    candidates = sorted(found.values(), key=lambda c: (-('fid-exact' in c['evidence']), -len(c['evidence'])))
    for c in candidates:
        if c['name'] is None:
            c['name'] = (db.execute('SELECT name FROM functions WHERE fw=? AND addr=?',
                                    (c['firmware'], int(c['addr'], 16))).fetchone() or [None])[0]
    if own:
        db.close()
    per_fw = collections.Counter(c['firmware'] for c in candidates)
    return {'firmware': fw, 'function': _addr(entry), 'candidates': candidates,
            'ambiguous_in': sorted(f for f, n in per_fw.items() if n > 1),
            'note': 'candidates, not verified equivalence; FID needs >= 8 code units'}


def callpath(ws, fw, source, target, depth=6):
    """Shortest direct-call path from SOURCE to TARGET in Ghidra's call graph (breadth-first)."""
    db = store.private_db(ws)
    start, goal = resolve(db, fw, source), resolve(db, fw, target)
    graph = collections.defaultdict(set)
    for caller, callee in db.execute('SELECT caller, callee FROM calls WHERE fw=?', (fw,)):
        graph[caller].add(callee)
    previous, frontier = {start: None}, [start]
    for _ in range(depth):
        following = []
        for node in frontier:
            for nxt in graph[node]:
                if nxt not in previous:
                    previous[nxt] = node
                    following.append(nxt)
        if goal in previous:
            break
        frontier = following
    if goal not in previous:
        db.close()
        return {'firmware': fw, 'path': None, 'note': 'no direct-call path within %d calls (indirect calls are not in '
                'the graph)' % depth}
    path, node = [], goal
    while node is not None:
        path.append(node)
        node = previous[node]
    names = _names(db, fw, set(path))
    db.close()
    return {'firmware': fw, 'provenance': 'ghidra', 'path': [{'addr': _addr(a), 'name': names.get(a)} for a in reversed(path)]}


def _camera_matches(fw, cameras):
    camera = catalog.targets()[fw]['camera_id']
    return not cameras or camera in cameras.split(',')


def research(ws, fw, entry, end=None, db=None, patches_only=False):
    """Public research that mentions an address inside this function, for this firmware's camera."""
    own = db is None
    db = db or store.private_db(ws)
    if end is None:
        row = db.execute('SELECT end FROM functions WHERE fw=? AND addr=?', (fw, entry)).fetchone()
        end = row[0] if row else entry
    try:
        public = store.public_db(ws)
    except WorkbenchError:
        return {'mentions': [], 'note': 'public research index not built'}
    camera = catalog.targets()[fw]['camera_id']
    rows = public.execute('SELECT repo, revision, path, line, address, context, cameras FROM mentions '
                          'WHERE address BETWEEN ? AND ? ORDER BY repo, path, line', (entry, end or entry)).fetchall()
    mentions = []
    for repo, revision, path, line, address, context, cameras in rows:
        scoped = camera in (cameras or '').split(',')
        if not scoped and repo != 'xulfr/om-firmware-atlas':
            continue  # an address in another camera's project is a different coordinate system
        if patches_only and not PATCH_PATH.search(path):
            continue
        mentions.append({'repo': repo, 'revision': revision[:12] if revision else None, 'path': path, 'line': line,
                         'address': _addr(address), 'context': context,
                         'relation': 'text-mention', 'camera_scoped': scoped})
    public.close()
    if own:
        db.close()
    # One row per distinct (repo, line text): the same patch line in every release's patch.json, or two
    # addresses on one line, collapse into one mention that lists where else it appears.
    collapsed = collections.OrderedDict()
    for m in mentions:
        key = (m['repo'], m['context'])
        if key in collapsed:
            first = collapsed[key]
            if m['path'] != first['path'] or m['line'] != first['line']:
                first.setdefault('also_in', [])
                if len(first['also_in']) < 5:
                    first['also_in'].append('%s:%d' % (m['path'], m['line']))
                first['copies'] = first.get('copies', 1) + 1
            continue
        collapsed[key] = m
    return {'firmware': fw, 'function': _addr(entry), 'mentions': list(collapsed.values()),
            'raw_mentions': len(mentions),
            'note': 'text mentions are leads: confirm the firmware version in the file before relying on them'}


def _fts(text):
    """Plain words pass through (FTS5 syntax allowed); anything else is searched as one phrase."""
    if re.fullmatch(r'[\w\s*]+|.*\b(AND|OR|NOT|NEAR)\b.*', text):
        return text
    return '"%s"' % text.replace('"', '""')


def search(ws, text, scope='decomp', fw=None, limit=20):
    text = _fts(text)
    if scope == 'research':
        db = store.public_db(ws)
        rows = db.execute('SELECT repo, path, snippet(documents_fts, 2, "[", "]", "...", 12) FROM documents_fts '
                          'WHERE documents_fts MATCH ? LIMIT ?', (text, limit)).fetchall()
        db.close()
        return {'scope': scope, 'hits': [{'repo': r, 'path': p, 'snippet': s} for r, p, s in rows]}
    db = store.private_db(ws)
    if scope == 'strings':
        rows = db.execute('SELECT fw, addr, value FROM strings_fts WHERE strings_fts MATCH ?' +
                          (' AND fw=?' if fw else '') + ' LIMIT ?', (text, fw, limit) if fw else (text, limit)).fetchall()
        hits = []
        for f, addr, value in rows:
            users = db.execute('SELECT functions FROM strings WHERE fw=? AND addr=?', (f, int(addr, 16))).fetchone()
            hits.append({'firmware': f, 'addr': addr, 'value': value, 'functions': json.loads(users[0])[:10] if users else []})
        db.close()
        return {'scope': scope, 'hits': hits}
    rows = db.execute('SELECT fw, addr, name, snippet(decomp, 3, "[", "]", "...", 16) FROM decomp WHERE decomp MATCH ?'
                      + (' AND fw=?' if fw else '') + ' LIMIT ?', (text, fw, limit) if fw else (text, limit)).fetchall()
    db.close()
    return {'scope': scope, 'provenance': 'ghidra-decompiler (inferred)',
            'hits': [{'firmware': f, 'addr': a, 'name': n, 'snippet': s} for f, a, n, s in rows]}


def coverage(ws):
    try:
        db = store.private_db(ws)
    except WorkbenchError:
        return {}
    rows = db.execute('SELECT id, functions, decompiled, program_sha256, runtime_base FROM firmware').fetchall()
    links = dict(db.execute('SELECT fw, count(*) FROM atlas_links GROUP BY fw').fetchall())
    mapped = dict(db.execute("SELECT fw, count(*) FROM atlas_links WHERE relation!='unmapped' GROUP BY fw").fetchall())
    db.close()
    return {r[0]: {'functions': r[1], 'decompiled': r[2], 'program_sha256': r[3], 'runtime_base': r[4],
                   'atlas_addresses': links.get(r[0], 0), 'atlas_addresses_in_functions': mapped.get(r[0], 0)}
            for r in rows}
