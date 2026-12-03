"""Model-free acceptance tests for project workflow instances."""

import base64
from http.client import HTTPResponse
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from image_toolkit import ImageToolkit
from prisma_mcp import PrismaMCP
from webui import Handler


class MemoryConnection:
    """Exercise the real HTTP handler without opening a listener."""

    def __init__(self, request):
        self.request = request
        self.response = bytearray()

    def makefile(self, *_):
        return BytesIO(self.request)

    def sendall(self, data):
        self.response.extend(data)


class QuietHandler(Handler):
    def log_message(self, *args):
        pass


class WorkflowInstances(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.home = Path(workspace.name)
        manifest = self.home / 'fixture.json'
        manifest.write_text(json.dumps({
            'version': 1, 'extends': 'MetaNode',
            'plugin': {'id': 'fixture', 'title': 'Fixture', 'description': 'Deterministic parser'},
            'nodes': [{'id': 'inspect-scenario', 'title': 'Inspect Scenario',
                       'input': 'Scenario', 'output': 'Normalized document and scene list',
                       'method': {'operation': 'scenario_inspect',
                                  'returns': {'scenario': 'scenario', 'scenes': 'scene-list'}}},
                      {'id': 'inspect-linked', 'title': 'Inspect linked Scenario',
                       'input': 'Approved Scenario', 'output': 'Normalized document',
                       'input_ports': [{'id': 'source-doc', 'sources': ['inspect-scenario'], 'type': 'scenario'}],
                       'method': {'operation': 'scenario_inspect', 'returns': {'scenario': 'scenario'},
                                  'bindings': {'scenario': {'port': 'source-doc'}}}}],
        }), encoding='utf-8')
        self.images = ImageToolkit(Path(__file__).resolve().parents[1], workspace=self.home,
                                   reference=self.home / 'reference', use_existing=False)
        self.mcp = PrismaMCP(self.images, 'http://localhost:8765', node_manifests=[manifest])
        self.project = self.images.resources.save_project({'title': 'Fixture', 'raw': 'The platform was empty.'})['id']

    def call(self, name, **data):
        return self.mcp.invoke(name, dict(project_id=self.project, **data))

    def pass_node(self, node, **data):
        return self.call('pipeline_action', node=node, base='', decision='pass', **data)['changed'][node]

    def test_two_generators_keep_independent_runs_and_reviews(self):
        def generate(arguments):
            return {'job': {'prompt': arguments['prompt'], 'seed': arguments['seed'],
                            'instance': arguments['pipeline_node']}}

        _, schema = self.mcp.tools['image_generate']
        self.mcp.tools['image_generate'] = (generate, schema)
        graph = {
            'instances': [{'id': 'online', 'type': 'prisma:online'},
                          {'id': 'prompt', 'type': 'prisma:prompt'},
                          {'id': 'raw', 'type': 'prisma:raw'},
                          {'id': 'scenario', 'type': 'prisma:scenario'},
                          {'id': 'generation-a', 'type': 'prisma:generation',
                           'parameters': {'prompt': 'dawn', 'seed': 17}},
                          {'id': 'generation-b', 'type': 'prisma:generation',
                           'parameters': {'prompt': 'night', 'seed': 28}}],
            'connections': [
                {'source': 'raw', 'output': 'source', 'target': 'scenario', 'input': 'raw'},
                {'source': 'scenario', 'output': 'scenario', 'target': 'prompt', 'input': 'scenario'},
                *[{'source': source, 'output': output, 'target': node, 'input': port}
                  for node in ('generation-a', 'generation-b') for source, output, port in
                  (('online', 'model', 'model'), ('prompt', 'prompt', 'prompt'))],
            ],
        }
        saved = self.call('pipeline_graph_save', base='', graph=graph)
        self.pass_node('raw', capture_project=True)
        self.pass_node('scenario', content='Reviewed script')
        prompt = self.pass_node('prompt', output={'prompt': 'A platform'})
        self.pass_node('online', content='Fixture provider')
        a = self.call('pipeline_run', node='generation-a')
        b = self.call('pipeline_run', node='generation-b', arguments={'seed': 42})
        self.assertNotEqual(a['run_id'], b['run_id'])
        self.assertEqual(a['job'], {'prompt': 'dawn', 'seed': 17, 'instance': 'generation-a'})
        self.assertEqual(b['job']['seed'], 42)
        a_record = self.call('pipeline_run_read', run_id=a['run_id'])
        self.assertEqual(a_record['graph_revision'], saved['id'])
        self.assertEqual(a_record['input_bindings']['prompt'],
                         {'source': 'prompt', 'output': 'prompt', 'version': prompt['id']})
        self.assertEqual(self.call('pipeline_state')['statuses']['generation-a']['pending_run'], a['run_id'])
        with self.assertRaisesRegex(ValueError, '此项目和节点实例'):
            self.pass_node('generation-b', run_id=a['run_id'])
        first = self.pass_node('generation-a', run_id=a['run_id'])
        second = self.pass_node('generation-b', run_id=b['run_id'])
        self.assertEqual(first['output_values']['job'], a['job'])
        self.assertEqual(second['output_values']['job'], b['job'])
        self.call('pipeline_action', node='generation-a', decision='retry', base=first['id'])
        state = self.call('pipeline_state')
        self.assertEqual(state['nodes']['generation-b']['id'], second['id'])
        self.assertEqual(state['published']['generation-a']['id'], first['id'])

    def test_named_outputs_and_plugin_disable_preserve_the_graph(self):
        self.mcp.invoke('plugin_set_enabled', {'id': 'fixture', 'enabled': True})
        graph = {
            'instances': [{'id': 'parse', 'type': 'fixture:inspect-scenario'},
                          {'id': 'chapter-brief', 'type': 'prisma:chapter-brief'},
                          {'id': 'linked', 'type': 'fixture:inspect-linked'}],
            'connections': [
                *[{'source': 'parse', 'output': output, 'target': 'chapter-brief', 'input': 'scenario'}
                  for output in ('scenario', 'scenes')],
                {'source': 'parse', 'output': 'scenario', 'target': 'linked', 'input': 'source-doc'},
            ],
        }
        saved = self.call('pipeline_graph_save', base='', graph=graph)
        args = {'scenario': '# First Chapter\n\nThe platform was empty.'}
        run = self.call('pipeline_run', node='parse', arguments=args)
        passed = self.pass_node('parse', run_id=run['run_id'])
        selected = self.call('pipeline_check', node='chapter-brief', input_sources={'scenario': 'parse.scenes'})
        self.assertEqual(selected['bindings']['scenario'],
                         {'source': 'parse', 'output': 'scenes', 'version': passed['id']})
        linked = self.call('pipeline_run', node='linked')
        self.assertEqual(linked['scenario'], run['scenario'])
        self.mcp.invoke('plugin_set_enabled', {'id': 'fixture', 'enabled': False})
        state = self.call('pipeline_state')
        self.assertEqual(state['graph_revision'], saved['id'])
        self.assertFalse(state['statuses']['parse']['available'])
        self.assertEqual(state['nodes']['parse']['id'], passed['id'])
        with self.assertRaisesRegex(ValueError, '启用或恢复'):
            self.call('pipeline_run', node='parse', arguments=args)

    def test_adopt_and_restore_preserve_existing_approved_assets(self):
        resources = self.images.resources
        loaded = resources.load_project({'id': self.project})
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aKVoAAAAASUVORK5CYII=')
        asset = resources.register_asset('platform.png', blob=png, project=self.project)['id']
        scenario = '# First Chapter\n\nThe platform was empty.'
        cues = {'1:1': {'before': [{'action': 'background', 'asset': 'platform.png'}]}}
        resources.save_project(dict(loaded, scenario=scenario, cues=cues, assets={'platform.png': asset}))
        source = resources.load_project({'id': self.project})['source_id']
        versions = {}
        for node, kind, ident in [('raw', 'source', source), ('external-assets', 'asset', asset)]:
            versions[node] = resources.note('node-version', node, {
                'node': node, 'previous': '', 'status': 'released', 'decision': 'pass',
                'content': '', 'inputs': {}, 'targets': [],
                'references': [{'kind': kind, 'id': ident, 'label': node}],
            }, project=self.project)
        resources._save({'kind': 'pipeline', 'id': self.project, 'label': 'Legacy',
                         'metadata': {'project_id': self.project, 'current_versions': versions}, 'links': []})
        raw = {'id': versions['raw']}
        novel = self.call('pipeline_graph_save', base='', template='visual-novel')
        same = self.call('pipeline_graph_save', base=novel['id'], template='visual-novel')
        self.assertEqual(novel['id'], same['id'])
        self.assertEqual(self.call('pipeline_state')['nodes']['raw']['id'], raw['id'])
        blank = self.call('pipeline_graph_save', base=novel['id'], template='empty')
        self.assertEqual(self.call('pipeline_state')['roadmap']['nodes'], [])
        assets = self.call('pipeline_approved_assets')['items']
        self.assertTrue(any(origin['version'] == raw['id'] for item in assets for origin in item['origins']))
        with self.assertRaisesRegex(ValueError, '已更新'):
            self.call('pipeline_graph_save', base=novel['id'], template='visual-novel')
        restored = self.call('pipeline_graph_save', base=blank['id'], revision=novel['id'])
        self.assertEqual(restored['restored_from'], novel['id'])
        self.assertEqual(restored['previous'], blank['id'])
        self.assertEqual(restored['graph'], novel['graph'])
        self.assertEqual(self.call('pipeline_state')['nodes']['raw']['id'], raw['id'])
        self.assertEqual(self.call('pipeline_state')['published']['external-assets']['id'], versions['external-assets'])
        project = resources.load_project({'id': self.project})
        self.assertEqual(project['cues'], cues)
        self.assertEqual(project['assets'], {'platform.png': asset})

    def test_layout_revision_does_not_invalidate_inflight_run(self):
        self.mcp.invoke('plugin_set_enabled', {'id': 'fixture', 'enabled': True})
        graph = {'instances': [{'id': 'parse', 'type': 'fixture:inspect-scenario'}], 'connections': []}
        original = self.call('pipeline_graph_save', base='', graph=graph)
        run = self.call('pipeline_run', node='parse', arguments={'scenario': '# First Chapter\n\nHello.'})
        graph['layout'] = {'parse': {'x': 100, 'y': 60}}
        moved = self.call('pipeline_graph_save', base=original['id'], graph=graph)
        self.assertNotEqual(moved['id'], original['id'])
        self.assertEqual(self.pass_node('parse', run_id=run['run_id'])['graph_revision'], original['id'])


    def http(self, path, body=None):
        server = SimpleNamespace(mcp=self.mcp, images=self.images, server_port=8765)
        data = json.dumps(body).encode() if body is not None else b''
        verb = 'POST' if body is not None else 'GET'
        headers = (f'{verb} {path} HTTP/1.0\r\nHost: localhost:8765\r\n'
                   f'Content-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n').encode()
        connection = MemoryConnection(headers + data)
        QuietHandler(connection, ('127.0.0.1', 0), server)
        response = HTTPResponse(MemoryConnection(bytes(connection.response)))
        response.begin()
        payload = response.read()
        self.assertEqual(response.status, 200, payload.decode('utf-8', errors='replace'))
        return json.loads(payload) if response.getheader('Content-Type').startswith('application/json') else payload

    def test_webui_and_mcp_share_runs_and_plugin_routes(self):
        page = self.http('/')
        self.assertIn(b'id="plugin-settings-close"', page)
        self.assertIn(b'id="portrait-preset-form"', page)
        self.assertIn(b'/local-portraits.js', page)
        self.assertIn(b'/workshop.js', page)
        self.assertIn(b'id="script-loop"', page)
        self.assertIn(b'/media-production.js', page)
        self.assertIn(b'id="production-media-result"', page)
        self.assertIn(b'production_cg_submit', self.http('/media-production.js'))
        media = self.http('/api/pipeline/media-options', {'project_id': self.project, 'node': 'voice-assets'})
        self.assertEqual(media['lines'], [])
        self.assertEqual(media['assets'], [])
        self.assertIn(b'pipeline/', self.http('/workshop.js'))
        workshop = self.http('/api/pipeline/workshop', {'project_id': self.project,
                             'graph': {'instances': [], 'connections': []}})
        self.assertEqual(workshop['roadmap']['nodes'], [])
        self.assertTrue(any(item['type'] == 'prisma:portrait-select' for item in workshop['types']))

        self.assertIn(b'image_portrait_prepare', self.http('/local-portraits.js'))
        self.http('/api/plugins/set-enabled', {'id': 'local-image', 'enabled': True})
        settings = self.http('/api/plugins/settings', {'id': 'local-image'})
        self.assertIn('models_dir', settings['fields'])
        portrait = self.http('/api/images/portraits/options', {'project_id': self.project})
        self.assertEqual(portrait['characters'], [])

        self.http('/api/plugins/set-enabled', {'id': 'fixture', 'enabled': True})
        graph = {'instances': [{'id': 'parse', 'type': 'fixture:inspect-scenario'}], 'connections': []}
        self.http('/api/pipeline/graph-save', {'project_id': self.project, 'base': '', 'graph': graph})
        run = self.http('/api/pipeline/run', {'project_id': self.project, 'node': 'parse',
                'arguments': {'scenario': '# First Chapter\n\nHello.'}})
        run_id = run['workflow_run_id']
        rpc = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'pipeline_run_read', 'arguments': {'project_id': self.project, 'run_id': run_id}}}
        record = self.http('/mcp', rpc)['result']['structuredContent']
        self.assertEqual(record['id'], run_id)
        self.assertEqual(record['result']['scenario'], run['scenario'])
        approved = self.http('/api/pipeline/action', {'project_id': self.project, 'node': 'parse',
                             'decision': 'pass', 'base': '', 'run_id': run_id})['changed']['parse']
        self.assertEqual(self.call('pipeline_approved', node='parse')['items'][0]['id'], approved['id'])
        with self.images.library.connection() as db:
            db.execute("DELETE FROM records WHERE kind LIKE 'workflow-%'")
        self.assertEqual(self.images.resources.refresh(), 0)
        self.assertEqual(self.call('pipeline_state')['statuses']['parse']['run']['id'], run_id)


if __name__ == '__main__':
    unittest.main()
