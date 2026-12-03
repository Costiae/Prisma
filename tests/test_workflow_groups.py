"""Group, connector and Workshop acceptance tests without models or credentials."""

from base64 import b64decode
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from image_toolkit import ImageToolkit
from prisma_mcp import PrismaMCP


PNG = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aKVoAAAAASUVORK5CYII=')


class WorkflowGroups(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.mcp = self.service(self.root)
        self.project = self.mcp.images.resources.save_project({'title': 'Portraits', 'raw': 'Hello'})['id']

    def service(self, home, manifests=()):
        home.mkdir(parents=True, exist_ok=True)
        images = ImageToolkit(Path(__file__).resolve().parents[1], workspace=home, reference=home / 'reference',
                              use_existing=False)
        return PrismaMCP(images, 'http://localhost:8765', node_manifests=manifests)

    def call(self, tool, **data):
        return self.mcp.invoke(tool, {'project_id': self.project, **data})

    def review(self, node, decision='pass', **data):
        head = self.call('pipeline_state')['nodes'].get(node, {})
        updated = self.call('pipeline_action', node=node, base=head.get('id', ''), decision=decision, **data)
        return updated['changed'][node]

    def wait(self, ident):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = self.mcp.images.jobs.get(ident)
            if job['state'] != 'running':
                self.assertEqual(job['state'], 'done', job)
                return job
            time.sleep(0.02)
        self.fail(f'Job {ident} timed out')

    def prepare_sources(self, review='internal'):
        self.mcp.invoke('plugin_set_enabled', {'id': 'comfyui', 'enabled': True})
        self.mcp.invoke('plugin_save_settings', {'id': 'comfyui', 'values': {'checkpoint': 'fixture.safetensors'}})
        self.mcp.invoke('api_provider_save', {'id': 'fixture', 'name': 'Fixture', 'base_url': 'http://localhost:8800/v1'})
        self.mcp.invoke('api_provider_model_save', {'id': 'fixture', 'model': 'image-fixture', 'kind': 'image'})
        graph = self.call('pipeline_graph', template='portrait-review')['graph']
        graph['groups']['portrait']['review'] = review
        graph['groups']['portrait']['graph']['instances'][0]['parameters'] = {'positive_style': 'clean lines', 'seed': 41}
        self.call('pipeline_graph_save', base='', graph=graph)
        self.review('raw', capture_project=True)
        self.review('scenario', content='Reviewed')
        self.design = self.mcp.images.resources.note(
            'character-design', 'Fixture character', {'prompt': 'green eyes', 'portrait_eligible': True}, project=self.project)
        self.review('character-overview', references=[{'kind': 'character-design', 'id': self.design}])
        self.review('online', references=[{'kind': 'model', 'id': 'fixture:image-fixture'}])
        self.review('portrait-comfy-model', content='Fixture ComfyUI model')
        self.mcp.images.generate = self.mock_online
        self.mcp.portrait_workflow.comfy._request = self.mock_comfy

    def mock_online(self, params):
        self.assertEqual(params['model_override'], {'provider_id': 'fixture', 'model': 'image-fixture'})

        def render(job):
            directory = job.directory / 'images'
            directory.mkdir()
            (directory / 'candidate.png').write_bytes(PNG)
            job.log_event('Online test executor')
            job.update(images=[{'name': 'candidate.png', 'label': 'Fixture'}])

        return self.mcp.images.jobs.start('generate', params, render)

    def mock_comfy(self, base, path, *, data=None, limit=1024):
        if path == '/system_stats':
            value = {'system': {'comfyui_version': 'fixture-1'}}
        elif path == '/prompt':
            workflow = data['prompt']
            self.assertEqual(workflow['1']['inputs']['ckpt_name'], 'fixture.safetensors')
            self.assertEqual(workflow['10']['inputs']['value'], 'green eyes')
            self.assertEqual(workflow['6']['inputs']['seed'], 41)
            self.assertNotIn('2', workflow)
            value = {'prompt_id': 'fixture-job'}
        elif path == '/history/fixture-job':
            value = {'fixture-job': {'outputs': {'8': {'images': [
                {'filename': 'external.png', 'subfolder': 'Prisma', 'type': 'output'}]}}}}
        elif path.startswith('/view?'):
            return PNG
        else:
            raise AssertionError(path)
        return json.dumps(value).encode()

    def run_group(self, node):
        first = self.call('pipeline_group_step', node=node)
        self.assertEqual(first['node'], f'{node}--compose')
        self.review(first['node'], run_id=first['run']['workflow_run_id'])
        second = self.call('pipeline_group_step', node=node)
        self.assertEqual(second['node'], f'{node}--generate')
        job = self.wait(second['run']['id'])
        self.review(second['node'], run_id=second['run']['workflow_run_id'])
        third = self.call('pipeline_group_step', node=node)
        self.assertEqual(third['node'], f'{node}--select')
        self.review(third['node'], run_id=third['run']['workflow_run_id'])
        return job

    def test_dual_portrait_groups_are_isolated_and_recoverable(self):
        self.prepare_sources()
        online = self.run_group('portrait-online')
        comfy = self.run_group('portrait-comfy')
        self.assertNotEqual(online['id'], comfy['id'])
        self.assertEqual(comfy['external']['prompt_id'], 'fixture-job')
        state = self.call('pipeline_state')
        groups = [state['published'][name] for name in ('portrait-online', 'portrait-comfy')]
        self.assertEqual(groups[0]['input_bindings']['model']['source'], 'online')
        self.assertEqual(groups[1]['input_bindings']['model']['source'], 'portrait-comfy-model')
        self.assertNotEqual(groups[0]['outputs']['portrait'], groups[1]['outputs']['portrait'])
        asset = self.mcp.images.library.get('asset', groups[1]['outputs']['portrait'][0]['id'])
        self.assertEqual(asset['metadata']['generation']['character_id'], self.design)
        first = self.call('pipeline_check', node='sprite-assets', input_sources={'portrait-baseline': 'portrait-comfy'})
        self.assertEqual(first['bindings']['portrait-baseline']['version'], groups[1]['id'])
        self.review('portrait-comfy--generate', decision='retry')
        self.mcp.invoke('plugin_set_enabled', {'id': 'comfyui', 'enabled': False})
        state = self.call('pipeline_state')
        self.assertEqual(state['published']['portrait-online']['id'], groups[0]['id'])
        self.assertEqual(state['published']['portrait-comfy']['id'], groups[1]['id'])
        with self.assertRaisesRegex(ValueError, '启用 ComfyUI'):
            self.call('pipeline_group_step', node='portrait-comfy')
        self.mcp.invoke('plugin_set_enabled', {'id': 'comfyui', 'enabled': True})
        retry = self.call('pipeline_group_step', node='portrait-comfy')
        self.assertNotEqual(retry['run']['id'], comfy['id'])
        self.wait(retry['run']['id'])
        self.review(retry['node'], run_id=retry['run']['workflow_run_id'])
        selected = self.call('pipeline_group_step', node='portrait-comfy')
        self.review(selected['node'], run_id=selected['run']['workflow_run_id'])
        self.assertNotEqual(self.call('pipeline_state')['published']['portrait-comfy']['id'], groups[1]['id'])
        self.assertEqual(self.call('pipeline_state')['published']['portrait-online']['id'], groups[0]['id'])

    def test_group_review_waits_for_explicit_release(self):
        self.prepare_sources(review='group')
        self.run_group('portrait-comfy')
        state = self.call('pipeline_state')
        self.assertNotIn('portrait-comfy', state['published'])
        self.assertTrue(state['statuses']['portrait-comfy']['group_ready'])
        publication = self.review('portrait-comfy')
        self.assertIn('portrait-comfy--select', publication['member_versions'])
        self.review('portrait-comfy--select', decision='withdraw')
        self.assertNotIn('portrait-comfy', self.call('pipeline_state')['published'])

    def test_workshop_packs_and_exchanges_template_revisions(self):
        graph = self.call('pipeline_graph', template='empty')['graph']
        graph['instances'] = [
            {'id': 'raw', 'type': 'prisma:raw'},
            {'id': 'script-a', 'type': 'prisma:scenario'},
            {'id': 'script-b', 'type': 'prisma:scenario'},
            {'id': 'chapter-brief', 'type': 'prisma:chapter-brief'},
        ]
        graph['connections'] = [
            dict(source='raw', output='source', target='script-a', input='raw'),
            dict(source='raw', output='source', target='script-b', input='raw'),
            dict(source='script-a', output='scenario', target='chapter-brief', input='scenario'),
        ]
        graph['layout'] = {'script-a': {'x': 150, 'y': 30}, 'script-b': {'x': 240, 'y': 120}}
        pack = self.call('pipeline_group_pack', graph=graph, id='script-group', title='Scripts', nodes=['script-a', 'script-b'])
        wrapped = pack['graph']
        self.assertEqual(wrapped['groups']['script-group']['graph']['layout'], graph['layout'])
        self.assertEqual(wrapped['groups']['script-group']['outputs']['out-1'], {'node':'script-a', 'output':'scenario'})
        self.assertEqual([edge['target'] for edge in wrapped['connections'][:2]], ['script-group', 'script-group'])
        self.assertEqual(wrapped['layout']['script-group'], {'x': 150, 'y': 30})
        template = self.call('pipeline_template_save', graph=wrapped, name='Scripts')
        wire = self.mcp.invoke('pipeline_template_export', {'id': template['id']})
        fresh = self.service(self.root / 'portable')
        imported = fresh.invoke('pipeline_template_import', {'template': wire})
        self.assertEqual(imported['id'], template['id'])
        projects = [fresh.images.resources.save_project({'title': title})['id'] for title in ('A', 'B')]
        revisions = [fresh.invoke('pipeline_graph_save', {'project_id': ident, 'base': '', 'template_id': imported['id']})
                     for ident in projects]
        self.assertEqual(revisions[0]['graph'], wrapped)
        self.assertNotEqual(revisions[0]['id'], revisions[1]['id'])
        changed = json.loads(json.dumps(wrapped))
        changed['groups']['script-group']['graph']['instances'][0]['parameters']['style'] = 'different'
        fresh.invoke('pipeline_graph_save', {'project_id': projects[0], 'base': revisions[0]['id'], 'graph': changed})
        self.assertEqual(fresh.invoke('pipeline_graph', {'project_id': projects[1]})['graph'], wrapped)

    def test_import_reports_missing_plugin_and_restores_when_available(self):
        manifest = self.root / 'fixture.json'
        manifest.write_text(json.dumps({'version': 1, 'extends': 'MetaNode',
            'plugin': {'id': 'fixture', 'title': 'Fixture', 'description': 'Portable executor'},
            'nodes': [{'id': 'fixture-inspect', 'title': 'Inspect', 'input': 'Scenario', 'output': 'Result',
                       'method': {'operation': 'scenario_inspect', 'returns': {'scenario': 'scenario'}}}]}), encoding='utf-8')
        source = self.service(self.root / 'source', [manifest])
        source.invoke('plugin_set_enabled', {'id': 'fixture', 'enabled': True})
        graph = {'instances': [{'id': 'inspect', 'type': 'fixture:fixture-inspect'}], 'connections': []}
        template = source.invoke('pipeline_template_save', {'graph': graph, 'name': 'Inspect'})
        wire = source.invoke('pipeline_template_export', {'id': template['id']})
        imported = self.mcp.invoke('pipeline_template_import', {'template': wire})
        self.call('pipeline_graph_save', base='', template_id=imported['id'])
        validation = self.call('pipeline_workshop_validate', graph=graph)
        self.assertEqual(validation['missing'], ['inspect'])
        with self.assertRaisesRegex(ValueError, '启用或恢复'):
            self.call('pipeline_run', node='inspect')
        self.mcp = self.service(self.root, [manifest])
        self.mcp.invoke('plugin_set_enabled', {'id': 'fixture', 'enabled': True})
        self.assertEqual(self.call('pipeline_workshop_validate', graph=graph)['missing'], [])
        run = self.call('pipeline_run', node='inspect', arguments={'scenario': '# Chapter\n\nHello'})
        self.assertIn('scenario', run)

    def test_scenario_reuses_unchanged_chapters_and_attributes_usage(self):
        resources = self.mcp.images.resources
        self.mcp.invoke('api_provider_save', {'id': 'fixture', 'name': 'Fixture', 'base_url': 'http://localhost:8800/v1'})
        self.mcp.invoke('api_provider_model_save', {'id': 'fixture', 'model': 'text-fixture', 'kind': 'text'})
        model = {'provider_id': 'fixture', 'model': 'text-fixture'}
        raw = '# First\nThe train arrived.\n# Second\nThe platform was empty.'
        resources.save_project(dict(resources.load_project({'id': self.project}), raw=raw))
        self.review('raw', capture_project=True)
        calls = []

        def request(provider, operation, payload, **options):
            sample = json.loads(payload['messages'][-1]['content'])
            line = sample['lines'][0][0]
            calls.append(sample['chapter'])
            options['progress']('stream', usage={'input_tokens': 45, 'output_tokens': 31})
            result = dict(scenes=[{'at': line, 'place': 'station', 'background': 'platform'}],
                          dialogue=[], viewpoint=[], music=[], characters=[], cg=[])
            return 200, {'choices': [{'message': {'content': json.dumps(result)}}]}

        def execute(*, fresh=False):
            run = self.call('pipeline_run', node='scenario', operation='scenario_production_generate',
                            arguments={'chapter_count': 2, 'model_override': model, 'fresh': fresh})
            return self.call('pipeline_usage', run_id=run['workflow_run_id'])['totals']

        with patch('generation_log.api_request', side_effect=request):
            self.assertEqual(execute()['reported_tokens'], {'input_tokens': 90, 'output_tokens': 62})
            unchanged = execute()
            self.assertEqual(unchanged['provider_calls'], 0)
            self.assertEqual(unchanged['cached_batches'], 2)
            resources.save_project(dict(resources.load_project({'id': self.project}),
                                        raw=raw.replace('train arrived', 'train stopped')))
            # Saving an edit leaves the pinned input alone until the raw node passes again.
            self.assertEqual(execute()['provider_calls'], 0)
            self.review('raw', capture_project=True)
            self.assertEqual(execute()['provider_calls'], 1)
            self.assertEqual(calls.count('Second'), 1)
            self.assertEqual(execute(fresh=True)['provider_calls'], 2)

    def test_workshop_rejects_bad_ports_and_unmarked_cycles(self):
        graph = {'instances': [{'id': node, 'type': 'prisma:scenario'} for node in ('first', 'second')],
                 'connections': [{'source': 'first', 'output': 'scenario', 'target': 'second', 'input': 'raw'},
                                 {'source': 'second', 'output': 'scenario', 'target': 'first', 'input': 'raw'}]}
        with self.assertRaisesRegex(ValueError, '存在环'):
            self.call('pipeline_workshop_validate', graph=graph)
        graph['connections'][1]['feedback'] = True
        self.assertEqual(self.call('pipeline_workshop_validate', graph=graph)['missing'], [])
        graph['connections'][1]['output'] = 'no-such-port'
        with self.assertRaisesRegex(ValueError, '端口不存在'):
            self.call('pipeline_workshop_validate', graph=graph)


if __name__ == '__main__':
    unittest.main()
