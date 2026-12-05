"""Pinned public toolchain: Ghidra, Temurin JDK, the MN103 processor module and Gortex.

Installed under <workspace>/runtime (public software only, nothing firmware-derived). Linux x86-64 is
automatic; elsewhere point GHIDRA_HOME / JAVA_HOME / GORTEX at an equivalent installation and the MN103
module is added to it."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .common import WorkbenchError, config, log, run, sha256_file

PINS = config('toolchain.json')


def _download(url, path, expected):
    if path.is_file() and sha256_file(path) == expected:
        return
    log('downloading ' + url)
    run(['curl', '-fsSL', '--retry', '3', '-o', path, url])
    actual = sha256_file(path)
    if actual != expected:
        path.unlink()
        raise WorkbenchError('checksum mismatch for %s: %s' % (url, actual))


def ghidra_home(ws):
    return Path(os.environ.get('GHIDRA_HOME') or ws.runtime / PINS['ghidra_dir'])


def java_home(ws):
    local = ws.runtime / PINS['jdk_dir']
    if local.is_dir() or not os.environ.get('JAVA_HOME'):
        bundle = local / 'Contents' / 'Home'  # macOS Temurin archives wrap the JDK home in a bundle
        return bundle if (bundle / 'bin' / 'java').is_file() else local
    return Path(os.environ['JAVA_HOME'])


def headless(ws):
    return ghidra_home(ws) / 'support' / ('analyzeHeadless.bat' if sys.platform == 'win32' else 'analyzeHeadless')


def _marker(ws):
    return ghidra_home(ws) / 'om-workbench-toolchain.json'


def ghidra_present(ws):
    sla = ghidra_home(ws) / 'Ghidra/Processors/MN103/data/languages/mn103.sla'
    return headless(ws).is_file() and sla.is_file() and _marker(ws).is_file()


def info(ws):
    if not ghidra_present(ws):
        raise WorkbenchError('Ghidra toolchain missing; run: python workbench/workbench.py toolchain')
    marker = json.loads(_marker(ws).read_text(encoding='utf-8'))
    return {'ghidra_version': PINS['ghidra_version'], 'mn103_commit': marker['mn103_commit'],
            'language': PINS['language']}


def ensure_ghidra(ws):
    if ghidra_present(ws):
        return info(ws)
    # Reuse an existing install of the same pins (for example caduceus-om5's generated/runtime).
    home = ghidra_home(ws)
    legacy = home / 'om5-toolchain.json'
    if legacy.is_file() and json.loads(legacy.read_text())['mn103_commit'] == PINS['mn103_commit']:
        _marker(ws).write_text(legacy.read_text(), encoding='utf-8')
        return info(ws)
    ws.runtime.mkdir(parents=True, exist_ok=True)
    if sys.platform == 'linux':
        jdk = ws.runtime / PINS['jdk_url'].rsplit('/', 1)[1]
        archive = ws.runtime / PINS['ghidra_url'].rsplit('/', 1)[1]
        _download(PINS['jdk_url'], jdk, PINS['jdk_sha256'])
        _download(PINS['ghidra_url'], archive, PINS['ghidra_sha256'])
        if not (ws.runtime / PINS['jdk_dir']).is_dir():
            run(['tar', '-xf', jdk, '-C', ws.runtime])
        if not home.is_dir():
            run(['unzip', '-q', archive, '-d', ws.runtime])  # unzip keeps the support scripts executable
        marker = {'source': 'pinned', 'ghidra_sha256': PINS['ghidra_sha256'], 'jdk_sha256': PINS['jdk_sha256']}
    else:
        # Ghidra and the JDK are installed by hand here; the MN103 module is platform-independent.
        java = java_home(ws) / 'bin' / ('java.exe' if sys.platform == 'win32' else 'java')
        missing = [what for what, path in (('GHIDRA_HOME (support/analyzeHeadless)', headless(ws)),
                                           ('JAVA_HOME (bin/java)', java)) if not path.is_file()]
        if missing:
            raise WorkbenchError('no automatic install on %s; install Ghidra %s and JDK 21, then set %s '
                                 '(see workbench/README.md)' % (sys.platform, PINS['ghidra_version'],
                                                                ' and '.join(missing)))
        # info() reports the pinned version into exports and cache keys, so the install must match it
        found = _ghidra_version(home)
        if found != PINS['ghidra_version']:
            raise WorkbenchError('GHIDRA_HOME is Ghidra %s; the workbench needs %s' % (found, PINS['ghidra_version']))
        marker = {'source': 'manual'}  # the Ghidra and JDK archives were not verified by the workbench
    _install_mn103(ws, home)
    marker['mn103_commit'] = PINS['mn103_commit']
    _marker(ws).write_text(json.dumps(marker, indent=2) + '\n', encoding='utf-8')
    log('Ghidra toolchain ready in ' + str(home))
    return info(ws)


def _ghidra_version(home):
    props = home / 'Ghidra' / 'application.properties'
    lines = props.read_text(encoding='utf-8').splitlines() if props.is_file() else []
    return next((line.split('=', 1)[1].strip() for line in lines if line.startswith('application.version=')),
                'unknown')


def _install_mn103(ws, home):
    module = ws.runtime / 'ghidra-mn103'
    if not (module / '.git').is_dir():
        run(['git', 'clone', '-q', PINS['mn103_url'], module])
    run(['git', '-C', module, 'fetch', '-q', 'origin', PINS['mn103_commit']], check=False)
    run(['git', '-C', module, 'checkout', '-q', '--detach', PINS['mn103_commit']])
    # checkout keeps local edits, and the marker ensure_ghidra writes vouches for the pinned commit
    if run(['git', '-C', module, 'status', '--porcelain'], capture_output=True, text=True).stdout.strip():
        raise WorkbenchError('%s has local changes; discard them or delete it, then rerun' % module)
    processor = home / 'Ghidra/Processors/MN103'
    if processor.exists():
        shutil.rmtree(processor)
    shutil.copytree(module / 'MN103', processor)
    with open(ws.runtime / 'sleigh.log', 'w', encoding='utf-8') as handle:
        sleigh = home / 'support' / ('sleigh.bat' if sys.platform == 'win32' else 'sleigh')
        run([sleigh, processor / 'data/languages/mn103.slaspec'],
            env=dict(os.environ, JAVA_HOME=str(java_home(ws))), stdout=handle, stderr=subprocess.STDOUT)


def gortex(ws):
    configured = os.environ.get('GORTEX')
    if configured:
        return Path(configured)
    path = ws.runtime / 'gortex' / PINS['gortex_version'] / 'gortex'
    if path.is_file():
        return path
    on_path = shutil.which('gortex')
    return Path(on_path) if on_path else path


def ensure_gortex(ws):
    path = gortex(ws)
    if path.is_file():
        return path
    if sys.platform != 'linux':
        raise WorkbenchError('install Gortex %s yourself (docs/installation.md upstream) and set GORTEX' %
                             PINS['gortex_version'])
    path.parent.mkdir(parents=True, exist_ok=True)
    archive = path.parent / 'gortex.tar.gz'
    _download(PINS['gortex_url'], archive, PINS['gortex_sha256'])
    run(['tar', '-xzf', archive, '-C', path.parent, 'gortex'])
    log('Gortex %s installed in %s' % (PINS['gortex_version'], path.parent))
    return path
