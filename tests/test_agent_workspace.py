"""Agent-owned files are isolated from published assets and the tool repository."""

import json
import os
import subprocess
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from image_toolkit import ImageToolkit
from prisma_mcp import PrismaMCP
from prisma_toolkit.workspace import Work, child

REPO = Path(__file__).resolve().parents[1]


class AgentWorkspace(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / 'work'
        self.work = Work.init(self.root)

    def cli(self, *args, fail=False):
        env = {k: v for k, v in os.environ.items() if k not in ('PRISMA_PROJECT', 'PRISMA_RUN')}
        result = subprocess.run([sys.executable, '-B', '-S', '-X', 'utf8', '-m', 'prisma_toolkit',
                                 '--project', self.root, *args], cwd=REPO, capture_output=True,
                                env=env, encoding='utf-8')
        self.assertEqual(result.returncode, 2 if fail else 0, result.stderr)
        return result.stderr if fail else json.loads(result.stdout)

    def test_real_managed_commands_and_external_process(self):
        run = self.cli('start')
        session = ['--run', run['id']]
        source = REPO / 'examples/crossing'
        draft = self.cli(*session, 'draft', source / 'raw.md', '--speakers', source / 'speakers.json')
        report = self.cli(*session, 'review', draft['output'])
        built = self.cli(*session, 'build', draft['output'])
        self.assertTrue((Path(built['output']) / 'game/script.rpy').is_file())
        self.assertEqual(json.loads(Path(report['output']).read_text(encoding='utf-8'))['lines'], 5)
        subprocess.run([sys.executable, '-B', '-c',
                        'import tempfile; from pathlib import Path; '
                        'Path("scratch").touch(); Path(tempfile.gettempdir(), "tool.tmp").touch()'],
                       env={**os.environ, **run['env']}, cwd=run['cwd'], check=True)
        self.assertTrue((Path(run['directory']) / 'tmp/tool.tmp').exists())
        self.assertTrue((Path(run['directory']) / 'intermediate/scratch').exists())
        self.cli('finish', run['id'])
        manifest = self.cli('inspect', run['id'])
        self.assertEqual([s['operation'] for s in manifest['steps']], ['draft', 'review', 'build'])
        self.assertEqual(manifest['steps'][1]['inputs']['scenario']['sha256'],
                         manifest['files']['candidates/scenario.json']['sha256'])
        self.assertEqual(self.cli('inspect', '--untracked')['untracked'], [])
        self.assertEqual(self.cli('status')['active'], [])
        self.assertIn('already closed', self.cli(*session, 'build', draft['output'], fail=True))

    def test_failed_command_and_path_escape(self):
        self.cli('draft', REPO / 'examples/crossing/raw.md', '../../escape', fail=True)
        self.assertEqual(self.cli('runs')['items'][0]['state'], 'failed')
        self.assertEqual(self.cli('status')['active'], [])
        self.assertFalse(list(self.root.rglob('escape')))
        for value in ('../source', 'a/../../file', '/absolute', 'C:foo', 'a:stream', '.. '):
            with self.assertRaises(ValueError):
                child(self.root, value)
        with self.assertRaises(ValueError):
            Work.init(self.root)
        with self.assertRaises(ValueError):
            self.work.finish('..')

    def test_clean_requires_closed_unchanged_unreferenced_files(self):
        r = self.work.start()
        base = Path(r['directory'])
        files = ['tmp/used', 'tmp/stale', 'tmp/removable', 'cache/reusable', 'intermediate/mid',
                 'candidates/keep', 'review/results', 'scripts/repro.py', 'logs/run.log']
        for name in files:
            (base / name).write_text(name)
        (self.root / 'assets/keep').touch()
        (self.root / 'stray.txt').touch()
        with self.assertRaisesRegex(ValueError, 'active'):
            self.work.clean()
        end = self.work.finish(r['id'])
        self.assertEqual(end['outside_run'], {'stray.txt': 'added', 'assets/keep': 'added'})
        preview = self.work.clean()
        self.assertTrue(preview['dry_run'])
        self.assertEqual(len(preview['files']), 4)
        (base / 'tmp/stale').write_text('new bytes')
        (base / 'tmp/unknown').touch()
        use = self.work.start([(base / 'tmp/used').relative_to(self.root).as_posix()])
        self.work.finish(use['id'])
        with self.assertRaisesRegex(ValueError, 'preview again'):
            self.work.clean(preview['token'])
        plan = self.work.clean()
        self.assertEqual({item['reason'] for item in plan['kept']}, {'changed', 'referenced', 'unregistered'})
        result = self.work.clean(plan['token'])
        self.assertEqual(len(result['files']), 2)
        self.assertTrue((self.root / '.prisma/history' / ('cleanup-' + result['receipt'] + '.json')).is_file())
        self.assertEqual(self.work.clean()['files'], [])
        self.assertEqual(len(self.work.clean(intermediate=True)['files']), 1)
        self.assertEqual(len(self.work.inspect('inspect')['untracked']), 2)
        for name in files + ['tmp/unknown']:
            self.assertEqual((base / name).exists(), name not in ('cache/reusable', 'tmp/removable'))
        self.assertTrue((self.root / 'assets/keep').exists())
        self.assertEqual(len(self.work.inspect('inspect')['modified_after_finish']), 1)
        (base / 'tmp/removable').write_text('tmp/removable')
        self.assertEqual(self.work.clean()['files'], [])
        self.assertEqual(self.work.inspect()['untracked_count'], 3)

    def test_links_never_followed(self):
        run = self.work.start()
        base = Path(run['directory'])
        target = self.home / 'keep'
        target.write_text('do not touch')
        link = base / 'tmp/alias'
        try:
            os.link(target, link)
            context = nullcontext()
        except PermissionError:
            # Some Windows sandboxes prohibit hard-link creation even in a private temp folder.
            link.write_bytes(target.read_bytes())
            original = Path.lstat
            def linked_info(path):
                info = original(path)
                if path != link:
                    return info
                values = list(info)
                values[3] = 2  # st_nlink
                return os.stat_result(values)
            context = patch.object(Path, 'lstat', linked_info)
        with context:
            self.work.finish(run['id'])
            self.assertEqual(self.work.clean()['files'], [])
            self.assertTrue(self.work.inspect()['linked'])
            with self.assertRaises(ValueError):
                child(base, 'tmp/alias')
            self.assertEqual(target.read_text(), 'do not touch')

    def test_mcp_scoped_to_project_and_shared_with_cli(self):
        images = ImageToolkit(REPO, workspace=self.home / 'studio',
                              reference=self.home / 'ref', use_existing=False)
        mcp = PrismaMCP(images, 'http://localhost')
        project = images.resources.save_project({'title': 'Agent'})['id']
        def call(tool, **args):
            return mcp.invoke(tool, {'project_id': project, **args})
        r = call('agent_run', action='start')
        self.assertEqual(r['project_id'], project)
        scratch = Path(r['directory']) / 'tmp/test'
        scratch.write_text('unused')
        self.root = Path(r['env']['PRISMA_PROJECT'])
        self.assertEqual(self.cli('runs')['active'], [r['id']])
        call('agent_run', action='finish', run_id=r['id'])
        (self.root / 'scenario/text.json').write_text(json.dumps({
            'version': 1, 'chapters': [{'id': '1', 'title': 'Test', 'scenes': [
                {'id': '1:1', 'lines': [{'id': 'test', 'text': 'Test'}]}]}]}), encoding='utf8')
        (self.root / 'direction/edition.json').write_text(
            json.dumps({'version': 1, 'scenario': 'scenario/text.json'}), encoding='utf8')
        web = call('agent_edition', target='web')
        self.assertTrue((Path(web['output']) / 'index.html').is_file())
        self.assertEqual(self.cli('edition', 'check')['lines'], web['lines'])
        portable = call('agent_edition', target='portable', next='Review chapter 1')
        self.assertTrue(Path(portable['output']).is_file())
        session = self.cli('start')['id']
        packed = self.cli('--run', session, 'edition', 'portable', '--next', 'Review chapter 2')
        self.assertEqual(packed['run_id'], session)
        self.assertTrue(Path(packed['output']).is_file())
        self.cli('finish', session)
        with self.assertRaises(ValueError):
            call('agent_edition', spec='../other/entry.json')
        plan = call('agent_clean')
        self.assertEqual(self.cli('clean', '--dry-run')['token'], plan['token'])
        call('agent_clean', apply=plan['token'])
        self.assertFalse(scratch.exists())
        self.assertEqual(call('agent_inspect')['untracked_count'], 0)
        with self.assertRaises(ValueError):
            call('agent_run', action='start', inputs=['../outside'])
        with self.assertRaises(ValueError):
            call('agent_clean', root=str(self.home))
