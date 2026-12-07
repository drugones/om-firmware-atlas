"""Workbench checks that need no firmware, Ghidra or network: inventory, decoding, privacy guards, MCP."""
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'workbench'))
from wb import cache, catalog, container, mcp, repos, store, toolchain  # noqa: E402
from wb.common import Workspace, WorkbenchError  # noqa: E402


def oe_component(payload, kind=0x100, address=0x40780000):
    """Encode one OE component the way the decoder expects (test-only inverse)."""
    header = bytearray(32)
    header[:4] = b'OE\x48\x01'
    struct.pack_into('<IIHxxH', header, 8, address, len(payload), 1, kind)
    inverse = tuple(container.PERM.index(i) for i in range(16))
    flipped = bytes(b ^ 0xFF for b in payload)
    stored = bytearray(len(payload))
    for i, src in enumerate(inverse):
        stored[i::16] = flipped[src::16]
    trailer = bytearray(header[:28] + bytes(4))
    total = sum(v[0] for v in struct.iter_unpack('<I', bytes(header) + payload + bytes(trailer)))
    struct.pack_into('<I', trailer, 28, -total & 0xFFFFFFFF)
    return bytes(header) + bytes(stored) + bytes(trailer)


class CatalogueTests(unittest.TestCase):
    def test_every_firmware_record_becomes_a_target(self):
        targets = catalog.targets()
        self.assertGreaterEqual(len(targets), 10)
        for target in targets.values():
            self.assertRegex(target['stock_file'], r'^OLY_E_\d{3}_\d{4}_0000_0000\.BIN$')
            self.assertTrue(target['runtime_base'], target['id'] + ' has no runtime base')

    def test_observations_never_override_an_atlas_digest(self):
        observed = json.loads((ROOT / 'workbench/config/acquisition-observed.json').read_text())['firmware']
        for name, row in observed.items():
            record = catalog.targets()[name]
            self.assertEqual(record['expected_source'], 'workbench-observation', name)
            self.assertRegex(row['sha256'], r'^[0-9a-f]{64}$')

    def test_overrides_name_real_targets(self):
        overrides = json.loads((ROOT / 'workbench/config/targets.json').read_text())['targets']
        known = {catalog.slug(r['id']) for r in catalog._records('firmware')}
        self.assertLessEqual(set(overrides), known)

    def test_camera_selection_accepts_names_ids_and_codes(self):
        for wanted in ('OM-5 Mark II', 'om5-ii', 'camera.om5-ii', 'E148'):
            self.assertEqual([t['id'] for t in catalog.select(cameras_wanted=[wanted])], ['om5-ii-1100'])
        self.assertEqual([t['id'] for t in catalog.select(cameras_wanted=['E140'])], ['em10-iv-1100'])
        with self.assertRaises(WorkbenchError):
            catalog.select(cameras_wanted=['E-M1 Mark II'])  # no firmware record: reported, not guessed

    def test_seeds_only_make_functions_of_documented_entries(self):
        for seed in catalog.seeds('em5-iii-1700'):
            self.assertRegex(seed['name'], r'^atlas_\w+$')
        self.assertTrue(any(s['function'] for s in catalog.seeds('em5-iii-1700')))

    def test_research_repositories_include_cited_upstreams(self):
        names = {r['repo'].lower() for r in catalog.research_repositories()}
        self.assertIn('xulfr/caduceus-om5', names)
        self.assertIn('nsud-dev/olympus-firmware-notes', names)


class ContainerTests(unittest.TestCase):
    def test_component_round_trip_and_checksum(self):
        payload = bytes(range(256)) * 4
        components, error = container.parse(oe_component(payload))
        self.assertIsNone(error)
        self.assertEqual(components[0]['payload'], payload)
        self.assertEqual(components[0]['kind'], 0x100)

    def test_unparseable_tail_is_reported_not_hidden(self):
        data = oe_component(bytes(64)) + b'XX' + bytes(62)
        components, error = container.parse(data)
        self.assertEqual(len(components), 1)
        self.assertIn('no OE component', error)

    def test_corrupt_checksum_is_reported(self):
        data = bytearray(oe_component(bytes(64)))
        data[40] ^= 1
        self.assertIn('checksum', container.parse(bytes(data))[1])

    def test_olycompress_expands_in_place(self):
        raw = b'ABCDABCDABCDABCD' * 8
        block = bytes([0x4f]) + b'ABCD' + struct.pack('<H', 4) + bytes([raw.__len__() - 8 - 15]) + bytes([0x00])
        stored = container.OLYCOMPRESS + struct.pack('<II', len(block), len(raw)) + bytes(8) + block
        stored += bytes(len(raw) - len(stored)) if len(stored) < len(raw) else b''
        expanded, spans = container.expand(stored)
        self.assertEqual(expanded[:len(raw)], raw)
        self.assertEqual(spans[0]['raw'], len(raw))

    def test_base_inference_finds_the_load_address(self):
        base = 0x60021020
        image = bytearray(0x4000)
        for i in range(40):
            at = 0x2000 + i * 32
            image[at:at + 12] = b'string %04d\0' % i
            struct.pack_into('<I', image, i * 4, base + at)
        found, votes, _ = container.infer_base(bytes(image))
        self.assertEqual(found, base)
        self.assertGreater(container.string_pointer_score(bytes(image), base)['score'], 0.5)


class PrivacyTests(unittest.TestCase):
    """Private material must be impossible to add by accident: no workspace in a repo, nothing tracked."""

    def test_workspace_inside_a_git_tree_is_refused(self):
        with mock.patch.dict(os.environ, {'OMFW_ALLOW_IN_GIT': ''}):
            with self.assertRaises(WorkbenchError):
                Workspace(ROOT / '.workbench').check_location()

    def test_default_workspace_is_outside_this_repository(self):
        with mock.patch.dict(os.environ, {'OMFW_WORKBENCH': ''}):
            self.assertFalse(str(Workspace().root).startswith(str(ROOT)))

    def test_no_firmware_derived_files_are_tracked(self):
        tracked = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z'], capture_output=True, text=True)
        if tracked.returncode:
            self.skipTest('not a git checkout')
        forbidden = re.compile(r'(\.BIN|\.bin|\.gpr|\.rep/|\.sqlite|\.idx|/decomp/\d{4}\.c|functions\.jsonl|'
                               r'calls\.jsonl|strings\.jsonl)$|\.rep/', re.I)
        marker = re.compile(rb'^/\* @function 0x[0-9a-f]{8} \S+ \*/$', re.M)
        for name in filter(None, tracked.stdout.split('\0')):
            self.assertIsNone(forbidden.search(name), 'firmware-derived file tracked: ' + name)
            path = ROOT / name
            if path.is_file() and path.stat().st_size < 4 << 20:
                self.assertIsNone(marker.search(path.read_bytes()), 'pseudocode in tracked file: ' + name)

    def test_cache_refuses_a_public_remote(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cache, 'visibility', return_value='public'):
            with self.assertRaises(WorkbenchError):
                cache.require_private(Workspace(folder), 'https://github.com/example/public')

    def test_cache_needs_confirmation_when_visibility_is_unknown(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cache, 'visibility', return_value='unknown'), \
                mock.patch.dict(os.environ, {'OMFW_CACHE_CONFIRMED_PRIVATE': ''}):
            ws = Workspace(folder)
            with self.assertRaises(WorkbenchError):
                cache.require_private(ws, 'https://example.invalid/cache.git')
            cache.configure(ws, 'https://example.invalid/cache.git', confirmed_private=True)
            self.assertEqual(cache.require_private(ws, 'https://example.invalid/cache.git'), 'unknown')

    def test_cache_location_is_never_in_tracked_config(self):
        for path in (ROOT / 'workbench/config').glob('*.json'):
            self.assertNotIn('caduceus-ghidra-cache', path.read_text(), path.name)


class IndexTests(unittest.TestCase):
    def test_pseudocode_shards_split_per_function(self):
        text = ('/* header */\n\n/* @function 0x60021020 image_entry */\nvoid f(void) { }\n\n'
                '/* @function 0x60021040 FUN_60021040 */\nint g(void) { return 1; }\n')
        rows = list(store.split_shard(text))
        self.assertEqual([r[0] for r in rows], ['0x60021020', '0x60021040'])
        self.assertIn('return 1', rows[1][2])

    def test_address_mentions(self):
        line = 'hook at 0x6041521b; not 0x123, not 600210200, and `0x60023818`'
        self.assertEqual([m.group(1) for m in repos.ADDRESS.finditer(line)], ['6041521b', '60023818'])


class ResearchLinkTests(unittest.TestCase):
    """Mentions are scoped to the camera's projects and repeated lines collapse, using synthetic indexes."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.ws = Workspace(self.folder.name)
        db = store.connect(self.ws.private_index(), store.PRIVATE_SCHEMA)
        db.execute("INSERT INTO functions(fw, addr, end, name) VALUES ('om3-1100', ?, ?, 'f')",
                   (0x60518573, 0x60518700))
        db.commit()
        db.close()
        public = store.public_db(self.ws, create=True)
        rows = [('androidfanman/caduceus-om3', 'releases/v%d/patch.json' % v, 216, 0x60518615, '"addr": "0x60518615"',
                 'camera.om3') for v in range(5)]
        rows.append(('androidfanman/caduceus-om3', 'firmware/build.py', 34, 0x60518615, "HOOKS = {0x60518615}",
                     'camera.om3'))
        rows.append(('cakelesscoder/caduceus-ep7', 'notes.md', 1, 0x60518615, 'same number, other camera',
                     'camera.ep7'))
        public.executemany("INSERT INTO mentions VALUES (?,'r',?,?,?,?,?)", rows)
        public.commit()
        public.close()

    def tearDown(self):
        self.folder.cleanup()

    def test_mentions_are_camera_scoped_and_collapsed(self):
        from wb import query
        result = query.research(self.ws, 'om3-1100', 0x60518573)
        self.assertEqual(result['raw_mentions'], 6)  # the E-P7 file is another coordinate system
        self.assertEqual(len(result['mentions']), 2)
        patch = next(m for m in result['mentions'] if m['path'].endswith('patch.json'))
        self.assertEqual(patch['copies'], 5)

    def test_update_maps_new_mentions_to_functions(self):
        from wb import commands
        entry = {'repo': 'androidfanman/caduceus-om3', 'projects': ['project.caduceus-om3']}
        before = {m for m in commands._mention_set(self.ws, entry['repo']) if 'HOOKS' not in m[1]}
        with mock.patch.object(commands, '_complete', return_value=True):
            added = commands._new_mentions(self.ws, entry, before)
        self.assertEqual(added['count'], 1)
        self.assertEqual(added['items'][0]['functions'], {'om3-1100': '0x60518573'})


class ToolchainTests(unittest.TestCase):
    def test_java_home_resolves_macos_bundle_layout(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {'JAVA_HOME': '/elsewhere'}):
            ws = Workspace(folder)
            local = ws.runtime / toolchain.PINS['jdk_dir']
            local.mkdir(parents=True)
            self.assertEqual(toolchain.java_home(ws), local)  # Linux layout: the directory is the home
            bundle = local / 'Contents' / 'Home'
            (bundle / 'bin').mkdir(parents=True)
            self.assertEqual(toolchain.java_home(ws), local)  # incomplete bundle: no java binary yet
            (bundle / 'bin' / 'java').touch()
            self.assertEqual(toolchain.java_home(ws), bundle)

    def test_manual_install_adds_mn103_without_downloading(self):
        with tempfile.TemporaryDirectory() as folder:
            ghidra, jdk = Path(folder) / 'ghidra', Path(folder) / 'jdk'
            env = {'GHIDRA_HOME': str(ghidra), 'JAVA_HOME': str(jdk)}
            with mock.patch.dict(os.environ, env), mock.patch.object(toolchain.sys, 'platform', 'darwin'), \
                    mock.patch.object(toolchain, '_download') as download, \
                    mock.patch.object(toolchain, '_install_mn103') as install:
                ws = Workspace(Path(folder) / 'ws')
                with self.assertRaisesRegex(WorkbenchError, 'GHIDRA_HOME .* and JAVA_HOME'):
                    toolchain.ensure_ghidra(ws)
                for path in (ghidra / 'support' / 'analyzeHeadless', jdk / 'bin' / 'java'):
                    path.parent.mkdir(parents=True)
                    path.touch()
                props = ghidra / 'Ghidra' / 'application.properties'
                props.parent.mkdir()
                props.write_text('application.version=11.2\n')
                with self.assertRaisesRegex(WorkbenchError, 'Ghidra 11.2'):
                    toolchain.ensure_ghidra(ws)
                props.write_text('application.version=%s\n' % toolchain.PINS['ghidra_version'])
                install.assert_not_called()

                def fake_install(ws, home):
                    languages = home / 'Ghidra/Processors/MN103/data/languages'
                    languages.mkdir(parents=True)
                    (languages / 'mn103.sla').touch()
                install.side_effect = fake_install
                self.assertEqual(toolchain.ensure_ghidra(ws)['mn103_commit'], toolchain.PINS['mn103_commit'])
                download.assert_not_called()
                install.assert_called_once_with(ws, ghidra)
                self.assertEqual(json.loads((ghidra / 'om-workbench-toolchain.json').read_text())['source'], 'manual')

    def test_mn103_install_refuses_locally_modified_module(self):
        with tempfile.TemporaryDirectory() as folder:
            ws, home = Workspace(Path(folder) / 'ws'), Path(folder) / 'ghidra'
            (ws.runtime / 'ghidra-mn103' / '.git').mkdir(parents=True)
            dirty = subprocess.CompletedProcess([], 0, stdout=' M MN103/data/languages/mn103.sinc\n')
            with mock.patch.object(toolchain, 'run', return_value=dirty):
                with self.assertRaisesRegex(WorkbenchError, 'local changes'):
                    toolchain._install_mn103(ws, home)
            self.assertFalse((home / 'Ghidra/Processors/MN103').exists())


class McpTests(unittest.TestCase):
    def test_initialize_and_list_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            ws = Workspace(folder)
            stdin = io.StringIO('\n'.join(json.dumps(m) for m in (
                {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
                {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                 'params': {'name': 'wb_function', 'arguments': {'fw': 'om5-ii-1100', 'what': 'malloc'}}})) + '\n')
            stdout = io.StringIO()
            mcp.serve(ws, stdin, stdout)
            replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
            self.assertEqual([r['id'] for r in replies], [1, 2, 3])
            self.assertIn('wb_equivalents', {t['name'] for t in replies[1]['result']['tools']})
            self.assertTrue(replies[2]['result']['isError'])  # no index in an empty workspace: an error, not a crash


if __name__ == '__main__':
    unittest.main()
