"""SQLite indexes. Two separate files, never joined on disk:

  private/index/workbench.sqlite   firmware-derived: functions, Function ID hashes, Ghidra calls, strings,
                                   pseudocode (FTS5) and links from Atlas records to functions. PRIVATE.
  public/index/research.sqlite     public research text only (Atlas, research repositories): FTS5 over files
                                   plus every firmware address each file mentions. Distributable when the
                                   upstream licences allow.

Queries that need both open the two files side by side and join in memory, so no combined file exists.
Relationship provenance is explicit: `ghidra` (Ghidra's reference manager), `atlas` (a reviewed Atlas
record), `text-mention` (an address string in a public file: a lead, not evidence), `fid` (equal Ghidra
Function ID hashes: a candidate equivalence, not proof).
"""
import json
import os
import re
import sqlite3

from . import catalog
from .common import WorkbenchError, read_json

PRIVATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS firmware(id TEXT PRIMARY KEY, camera TEXT, stock_sha256 TEXT, program_sha256 TEXT,
  runtime_base TEXT, functions INT, decompiled INT, analysis_key TEXT, export_meta TEXT);
CREATE TABLE IF NOT EXISTS functions(fw TEXT, addr INT, end INT, name TEXT, name_source TEXT, size INT,
  fid_full TEXT, fid_specific TEXT, fid_units INT, indirect_calls INT, callers INT, callees INT,
  strings TEXT, shard INT, PRIMARY KEY(fw, addr));
CREATE INDEX IF NOT EXISTS functions_name ON functions(name);
CREATE INDEX IF NOT EXISTS functions_fid ON functions(fid_full, fid_specific);
CREATE TABLE IF NOT EXISTS calls(fw TEXT, caller INT, site INT, callee INT, kind TEXT, resolved INT);
CREATE INDEX IF NOT EXISTS calls_caller ON calls(fw, caller);
CREATE INDEX IF NOT EXISTS calls_callee ON calls(fw, callee);
CREATE TABLE IF NOT EXISTS strings(fw TEXT, addr INT, value TEXT, functions TEXT, PRIMARY KEY(fw, addr));
CREATE VIRTUAL TABLE IF NOT EXISTS strings_fts USING fts5(fw UNINDEXED, addr UNINDEXED, value);
CREATE VIRTUAL TABLE IF NOT EXISTS decomp USING fts5(fw UNINDEXED, addr UNINDEXED, name, code,
  tokenize="unicode61 tokenchars '_'");
CREATE TABLE IF NOT EXISTS atlas_links(fw TEXT, addr INT, function INT, record_id TEXT, category TEXT, title TEXT,
  path TEXT, relation TEXT);
"""

PUBLIC_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY, repo TEXT, revision TEXT, path TEXT, kind TEXT,
  bytes INT);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(repo UNINDEXED, path UNINDEXED, body,
  tokenize="unicode61 tokenchars '_'");
CREATE TABLE IF NOT EXISTS mentions(repo TEXT, revision TEXT, path TEXT, line INT, address INT, context TEXT,
  cameras TEXT);
CREATE INDEX IF NOT EXISTS mentions_address ON mentions(address);
CREATE TABLE IF NOT EXISTS repositories(repo TEXT PRIMARY KEY, revision TEXT, indexed_at TEXT, files INT,
  licence TEXT);
"""


def connect(path, schema):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path))
    db.executescript(schema)
    return db


def _int(text):
    return int(text, 16) if text else None


def load_firmware(ws, slug, export_dir, inventory, state):
    """(Re)load one firmware's export into the private index. Idempotent."""
    meta = read_json(export_dir / 'meta.json')
    if not meta:
        raise WorkbenchError('%s: no export to index' % slug)
    db = connect(ws.private_index(), PRIVATE_SCHEMA)
    with db:
        for table in ('functions', 'calls', 'strings', 'atlas_links'):
            db.execute('DELETE FROM %s WHERE fw=?' % table, (slug,))
        db.execute('DELETE FROM strings_fts WHERE fw=?', (slug,))
        db.execute('DELETE FROM decomp WHERE fw=?', (slug,))
        rows = []
        with open(export_dir / 'functions.jsonl', encoding='utf-8') as handle:
            for line in handle:
                r = json.loads(line)
                rows.append((slug, _int(r['addr']), _int(r.get('end')), r['name'], r['name_source'], r['size'],
                             r['fid_full'], r['fid_specific'], r['fid_units'], r['indirect_calls'],
                             len(r['callers']), len(r['callees']), json.dumps(r['strings']), r['shard']))
        db.executemany('INSERT INTO functions VALUES (%s)' % ','.join('?' * 14), rows)

        def calls():
            with open(export_dir / 'calls.jsonl', encoding='utf-8') as handle:
                for line in handle:
                    r = json.loads(line)
                    yield slug, _int(r['from']), _int(r['site']), _int(r['to']), r['kind'], int(r['resolved'])
        db.executemany('INSERT INTO calls VALUES (?,?,?,?,?,?)', calls())
        with open(export_dir / 'strings.jsonl', encoding='utf-8') as handle:
            for line in handle:
                r = json.loads(line)
                db.execute('INSERT INTO strings VALUES (?,?,?,?)', (slug, _int(r['addr']), r['value'],
                                                                     json.dumps(r['functions'])))
                db.execute('INSERT INTO strings_fts VALUES (?,?,?)', (slug, r['addr'], r['value']))
        decomp = export_dir / 'decomp'
        if decomp.is_dir():
            for shard in sorted(decomp.glob('*.c')):
                for addr, name, code in split_shard(shard.read_text(encoding='utf-8', errors='replace')):
                    db.execute('INSERT INTO decomp VALUES (?,?,?,?)', (slug, addr, name, code))
        link_atlas(db, slug)
        db.execute('INSERT OR REPLACE INTO firmware VALUES (?,?,?,?,?,?,?,?,?)', (
            slug, inventory['camera'], inventory['stock_sha256'], meta['program_sha256'],
            inventory['main']['runtime_base'], meta['functions'], meta['decompiled'],
            state['steps']['inventory'].get('analysis_key'), json.dumps(meta)))
    db.close()
    return meta


FUNCTION_HEADER = re.compile(r'^/\* @function (0x[0-9a-f]+) (\S+) \*/$', re.M)


def split_shard(text):
    marks = list(FUNCTION_HEADER.finditer(text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        yield m.group(1), m.group(2), text[m.end():end].strip()


def containing(db, slug, address):
    """Entry of the function whose body range holds ADDRESS (Ghidra's inferred extent), or None."""
    row = db.execute('SELECT addr, end FROM functions WHERE fw=? AND addr<=? ORDER BY addr DESC LIMIT 1',
                     (slug, address)).fetchone()
    if row and row[1] is not None and address <= row[1]:
        return row[0]
    return None


def link_atlas(db, slug):
    for row in catalog.address_records(slug):
        address = int(row['address'], 16)
        function = containing(db, slug, address)
        relation = ('entry' if function == address else 'inside' if function is not None else 'unmapped')
        db.execute('INSERT INTO atlas_links VALUES (?,?,?,?,?,?,?,?)', (
            slug, address, function, row['record_id'], row['category'], row['title'], row['path'], relation))


def private_db(ws):
    path = ws.private_index()
    if not path.is_file():
        raise WorkbenchError('no private index yet: run `workbench.py setup` (or restore it from the cache)')
    return sqlite3.connect(str(path))


def public_db(ws, create=False):
    path = ws.public_index()
    if not path.is_file() and not create:
        raise WorkbenchError('no public research index yet: run `workbench.py index-research`')
    return connect(path, PUBLIC_SCHEMA)


def size_report(ws):
    report = {}
    for label, path in (('private_index', ws.private_index()), ('public_index', ws.public_index())):
        if path.is_file():
            report[label] = os.path.getsize(path)
    return report
