"""Minimal stdio MCP server (JSON-RPC 2.0, one message per line) over the workbench queries.

No dependencies, so any MCP client can start it with `python workbench/workbench.py mcp`. Answers carry
the same provenance labels as the CLI. Results include firmware-derived material (names, strings,
pseudocode): run it only for local agents, never as a network service."""
import json
import sys
import traceback

from . import commands, query
from .common import WorkbenchError

FW = {'type': 'string', 'description': 'Atlas firmware id, e.g. om5-ii-1100'}
WHAT = {'type': 'string', 'description': 'address (0x6002...) or function name'}

TOOLS = {
    'wb_function': ('Ghidra facts for one function (callers, callees, strings, Function ID), Atlas records, '
                    'public research mentions and cross-body candidates.',
                    {'fw': FW, 'what': WHAT}, lambda ws, a: query.function(ws, a['fw'], a['what'])),
    'wb_code': ('Ghidra pseudocode of one function (decompiler output: inferred, not source).',
                {'fw': FW, 'what': WHAT}, lambda ws, a: query.pseudocode(ws, a['fw'], a['what'])),
    'wb_equivalents': ('Candidate equivalents of a function in other bodies/firmware (Function ID hashes, '
                       'string anchors). Candidates, not proof.',
                       {'fw': FW, 'what': WHAT}, lambda ws, a: query.equivalents(ws, a['fw'], a['what'])),
    'wb_path': ('Shortest direct-call path between two functions in Ghidra\'s call graph.',
                {'fw': FW, 'what': WHAT, 'to': WHAT},
                lambda ws, a: query.callpath(ws, a['fw'], a['what'], a['to'], int(a.get('depth', 6)))),
    'wb_research': ('Public research files that mention addresses inside a function, for that camera.',
                    {'fw': FW, 'what': WHAT},
                    lambda ws, a: commands.cmd_query(ws, commands._Args(kind='research', fw=a['fw'], what=a['what']))),
    'wb_patches': ('Like wb_research, limited to patch, hook, build and release files.',
                   {'fw': FW, 'what': WHAT},
                   lambda ws, a: commands.cmd_query(ws, commands._Args(kind='patches', fw=a['fw'], what=a['what']))),
    'wb_search': ('Full-text search: scope decomp (pseudocode), strings (firmware strings) or research '
                  '(public repositories and the Atlas). SQLite FTS5 syntax.',
                  {'text': {'type': 'string'}, 'scope': {'type': 'string', 'enum': ['decomp', 'strings', 'research']},
                   'fw': FW},
                  lambda ws, a: query.search(ws, a['text'], a.get('scope', 'decomp'), a.get('fw'))),
    'wb_status': ('Coverage, failures and freshness of the local research environment.', {},
                  lambda ws, a: commands.cmd_status(ws, commands._Args(remote=False))),
}
REQUIRED = {'wb_function': ['fw', 'what'], 'wb_code': ['fw', 'what'], 'wb_equivalents': ['fw', 'what'],
            'wb_path': ['fw', 'what', 'to'], 'wb_research': ['fw', 'what'], 'wb_patches': ['fw', 'what'],
            'wb_search': ['text'], 'wb_status': []}


def handle(ws, message):
    method, ident = message.get('method'), message.get('id')
    if method == 'initialize':
        return {'jsonrpc': '2.0', 'id': ident, 'result': {
            'protocolVersion': message.get('params', {}).get('protocolVersion', '2025-06-18'),
            'capabilities': {'tools': {}}, 'serverInfo': {'name': 'om-firmware-workbench', 'version': '1'}}}
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': ident, 'result': {'tools': [
            {'name': name, 'description': description,
             'inputSchema': {'type': 'object', 'properties': schema, 'required': REQUIRED[name]}}
            for name, (description, schema, _) in TOOLS.items()]}}
    if method == 'tools/call':
        params = message.get('params', {})
        name = params.get('name')
        if name not in TOOLS:
            return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32602, 'message': 'unknown tool ' + str(name)}}
        try:
            value = TOOLS[name][2](ws, params.get('arguments') or {})
            return {'jsonrpc': '2.0', 'id': ident, 'result': {
                'content': [{'type': 'text', 'text': json.dumps(value, indent=1)}], 'isError': False}}
        except (WorkbenchError, KeyError, ValueError) as exc:
            return {'jsonrpc': '2.0', 'id': ident, 'result': {
                'content': [{'type': 'text', 'text': 'error: %s' % exc}], 'isError': True}}
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': ident, 'result': {}}
    if ident is None:
        return None  # a notification
    return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': 'method not found: %s' % method}}


def serve(ws, stdin=sys.stdin, stdout=sys.stdout):
    for line in stdin:
        if not line.strip():
            continue
        try:
            reply = handle(ws, json.loads(line))
        except Exception:  # never let one bad request end the session
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32603, 'message': traceback.format_exc()[-500:]}}
        if reply is not None:
            stdout.write(json.dumps(reply) + '\n')
            stdout.flush()
    return 0
