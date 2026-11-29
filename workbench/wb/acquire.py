"""Obtain the official update file for a target and prove its identity.

Order: an existing verified file in the private stock folder; a local copy (--stock-dir, $OMFW_STOCK_DIR,
~/Downloads); OM's own update server, which serves only each body's current release. The request is the one
OM Workspace sends (adapted from caduceus-om5 patch.py, after cakelesscoder/caduceus-ep7; Apache-2.0).
Files are OM's: they stay in the private workspace and are never shared or committed."""
import os
from pathlib import Path
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET

from .common import WorkbenchError, log, sha256_file

SERVER = 'https://fw01.om-digitalsolutions.net/ww_inform/fcache.do'


def offered(model_code):
    """(file name, url) of the update OM's server currently offers for a model code."""
    stamp = time.strftime('%Y%m%d%H%M%S', time.gmtime())
    request = ("<?xml version='1.0' encoding='utf-8'?><firmware_demand><revision>0001</revision>"
               "<mac_address>00-00-00-00-00-00</mac_address><time>" + stamp + "</time><language>ENU</language>"
               "<application>FWUT</application><type>0000</type><version>00005000</version><os>WIN</os>"
               "<country_code>0001</country_code><hardwares><firmup_mode>0</firmup_mode><hardware_info>"
               "<hard_code>OLY" + model_code + "000000000</hard_code><firmware_version>00001000</firmware_version>"
               "<serial_no>000000000</serial_no></hardware_info></hardwares></firmware_demand>")
    headers = {'User-Agent': 'Olympus', 'Content-Type': 'text/xml; Charset=UTF-8'}
    with urllib.request.urlopen(urllib.request.Request(SERVER, request.encode(), headers), timeout=60) as reply:
        info = ET.fromstring(reply.read()).find('.//firmware_info')
    if info is None:
        return None, None
    return info.findtext('file_name'), info.findtext('url')


def _verify(target, path):
    actual = sha256_file(path)
    expected = target['expected_sha256']
    if expected and actual != expected:
        raise WorkbenchError('%s is not %s as recorded (%s says %s, file is %s)' % (
            path, target['stock_file'], target['expected_source'], expected, actual))
    return {'path': str(path), 'sha256': actual, 'bytes': path.stat().st_size,
            'verified_against': target['expected_source'] if expected else 'unverified: no recorded digest'}


def acquire(ws, target, stock_dirs=(), download=True):
    if not target['stock_file']:
        raise WorkbenchError('%s: the Atlas record has no model code or build to name the file' % target['id'])
    folder = ws.stock_dir()
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / target['stock_file']
    if destination.is_file():
        return dict(_verify(target, destination), method='private-stock')
    searched = [Path(d).expanduser() for d in stock_dirs]
    if os.environ.get('OMFW_STOCK_DIR'):
        searched.append(Path(os.environ['OMFW_STOCK_DIR']))
    searched.append(Path.home() / 'Downloads')
    for directory in searched:
        candidate = directory / target['stock_file']
        if candidate.is_file():
            result = _verify(target, candidate)
            shutil.copyfile(candidate, destination)
            return dict(result, path=str(destination), method='local-copy:' + str(directory))
    if not download:
        raise WorkbenchError('%s not found locally (searched %s)' % (target['stock_file'],
                                                                     ', '.join(map(str, searched))))
    name, url = offered(target['model_code'])
    if name != target['stock_file']:
        raise WorkbenchError('OM now offers %r for %s, not %s: obtain that file another way and pass --stock-dir'
                             % (name, target['model_code'], target['stock_file']))
    log('downloading %s from %s' % (name, url.split('/')[2]))
    partial = destination.with_name(destination.name + '.part')
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Olympus'}), timeout=600) as r, \
            open(partial, 'wb') as handle:
        shutil.copyfileobj(r, handle, 1 << 20)
    try:
        result = _verify(target, partial)
    except WorkbenchError:
        partial.unlink()
        raise
    partial.replace(destination)
    return dict(result, path=str(destination), method='om-update-server')


def offers(targets):
    """What OM's server offers now, per target: detects a new release the Atlas does not record yet."""
    rows = []
    for target in targets:
        try:
            name, _ = offered(target['model_code'])
            rows.append({'firmware': target['id'], 'atlas_file': target['stock_file'], 'offered_file': name,
                         'new_release': bool(name and name != target['stock_file'])})
        except OSError as exc:
            rows.append({'firmware': target['id'], 'error': str(exc)})
    return rows
