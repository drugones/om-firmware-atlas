"""The Atlas records as the workbench's inventory: firmware targets, research repositories and the scoped
addresses that link research to firmware. Nothing here duplicates a fact the records already hold; the
workbench's own config only adds what the records do not cover (acquisition observations, analysis
overrides), and says so."""
from pathlib import Path
import re

import yaml

from .common import ATLAS, CONFIG, WorkbenchError, read_json

NAME = re.compile(r'[^A-Za-z0-9_]')


def _records(kind):
    for path in sorted((ATLAS / 'records' / kind).rglob('*.yaml')):
        document = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        for record in document.get('records', []):
            record['_path'] = str(path.relative_to(ATLAS))
            yield record


def slug(record_id):
    return record_id.split('.', 1)[1]


def cameras():
    return {r['id']: r for r in _records('cameras')}


def references():
    return list(_records('reference'))


def overrides():
    return read_json(CONFIG / 'targets.json', {'targets': {}})['targets']


def observed():
    return read_json(CONFIG / 'acquisition-observed.json', {'firmware': {}})['firmware']


def targets():
    """One target per Atlas firmware record, with acquisition and analysis facts resolved."""
    cams, refs, extra, seen = cameras(), references(), overrides(), observed()
    result = {}
    for record in _records('firmware'):
        name = slug(record['id'])
        camera = cams.get(record['camera_id'], {})
        codes = camera.get('model_codes') or []
        code = codes[0] if codes else None
        build = record.get('internal_build')
        stock_file = 'OLY_E_%s_%s_0000_0000.BIN' % (code[1:], build) if code and build else None
        expected, expected_source = record.get('container_sha256'), 'atlas-record'
        if not expected and name in seen:
            expected, expected_source = seen[name]['sha256'], 'workbench-observation'
        if not expected:
            expected_source = 'none'
        base_ref = next((r for r in refs if record['id'] in (r.get('firmware_ids') or []) and
                         r.get('category') == 'layout' and re.search(r'main-(cpu-|code-)?base$', r['id'])), None)
        target = {
            'id': name, 'record_id': record['id'], 'record_path': record['_path'],
            'camera_id': record['camera_id'], 'camera': camera.get('title', record['camera_id']),
            'model_code': code, 'version': record.get('version'), 'build': build,
            'stock_file': stock_file, 'expected_sha256': expected, 'expected_source': expected_source,
            'runtime_base': base_ref['address']['value'] if base_ref else None,
            'runtime_base_source': base_ref['id'] if base_ref else None,
            'main_kind': 0x100,
        }
        target.update(extra.get(name, {}))
        result[name] = target
    return result


def uncatalogued_cameras():
    """Cameras the Atlas knows with no firmware record: reported as a coverage gap, never analysed silently."""
    with_firmware = {t['camera_id'] for t in targets().values()}
    return sorted(c for c in cameras() if c not in with_firmware)


def _norm(text):
    text = re.sub(r'[^a-z0-9]', '', text.lower().replace('camera.', '').replace('om system', ''))
    return re.sub(r'mark(i+v?|iv)$', r'\1', text.replace('olympus', ''))


def select(names=(), cameras_wanted=()):
    """Targets by firmware id (om5-ii-1100) or camera (om5-ii, camera.om5-ii, 'OM-5 Mark II')."""
    every = targets()
    if not names and not cameras_wanted:
        return list(every.values())
    chosen = []
    for name in names:
        if name not in every:
            raise WorkbenchError('unknown firmware %s; known: %s' % (name, ', '.join(sorted(every))))
        chosen.append(every[name])
    for wanted in cameras_wanted:
        key = _norm(wanted)
        hits = [t for t in every.values()
                if key in {_norm(slug(t['camera_id'])), _norm(t['camera']), _norm(t['model_code'] or '')}]
        if not hits:
            raise WorkbenchError('no Atlas firmware record for camera %r (cameras without one: %s)'
                                 % (wanted, ', '.join(uncatalogued_cameras()) or 'none'))
        chosen.extend(h for h in hits if h not in chosen)
    return chosen


def address_records(firmware_id):
    """Atlas reference records with a runtime address for this firmware: the public research that the
    workbench links to functions. Container-space addresses are left out (a different coordinate)."""
    full = 'firmware.' + firmware_id
    rows = []
    for record in references():
        address = record.get('address') or {}
        if full not in (record.get('firmware_ids') or []) or not address.get('value'):
            continue
        if not str(address.get('space', '')).startswith('runtime'):
            continue
        value = int(str(address['value']), 16)  # kept in its recorded space; aliases are not folded
        rows.append({'record_id': record['id'], 'title': record.get('title'), 'category': record.get('category'),
                     'space': address['space'], 'address': '0x%08x' % value, 'path': record['_path'],
                     'summary': record.get('summary'), 'note': record.get('note')})
    return rows


def seeds(firmware_id):
    """Function entries the Atlas documents for this firmware, as analysis seeds and labels."""
    names, result = set(), []
    for row in address_records(firmware_id):
        tail = NAME.sub('_', row['record_id'].rsplit('.', 1)[1])
        name = 'atlas_' + tail
        while name in names:
            name += '_'
        names.add(name)
        result.append({'address': row['address'], 'name': name, 'record_id': row['record_id'],
                       'function': row['category'] == 'function' and row['space'] == 'runtime-cached'})
    return result


def research_repositories():
    """Public repositories the Atlas cites: each project's URL and every source's upstream repo, with the
    revisions the Atlas reviewed. Revisions are what the Atlas read, not necessarily the latest."""
    repos = {}

    def add(full, **details):
        full = full.strip('/').removesuffix('.git')
        if full.count('/') != 1:
            return
        entry = repos.setdefault(full.lower(), {'repo': full, 'url': 'https://github.com/' + full,
                                                'projects': [], 'revisions': [], 'sources': []})
        for key in ('projects', 'revisions', 'sources'):
            value = details.get(key)
            if value and value not in entry[key]:
                entry[key].append(value)

    for record in _records('projects'):
        match = re.match(r'https://github\.com/([^/]+/[^/#?]+)', record.get('url') or '')
        if match:
            add(match.group(1), projects=record['id'])
    for record in _records('sources'):
        if record.get('upstream_repo') and record.get('publication', 'public') == 'public':
            add(record['upstream_repo'], revisions=record.get('revision'), sources=record['id'])
    return sorted(repos.values(), key=lambda r: r['repo'].lower())


def repo_path(entry):
    return Path(entry['repo'].replace('/', '__'))
