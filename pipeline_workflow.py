"""Versioned outputs and input gates for a project's production nodes."""

import json

from pipeline_nodes import DEFAULT_NODE_REGISTRY, REFERENCE_KINDS, SNAPSHOT_KINDS
from prisma_toolkit.scenario import parse_scenario
from prisma_toolkit.review import voice_matches
from script_editor import require_project_start
from workflow_graph import WorkflowGraphs
from workflow_groups import members


def short_text(value, limit, name):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f'{name}须为不超过 {limit} 字的文本。')
    return value.strip()


APPROVED_ASSET_TYPES = {
    'source': 'documents', 'scenario': 'documents', 'script': 'documents', 'cues': 'documents', 'chapter-brief': 'documents',
    'revision': 'documents', 'prompt': 'prompts', 'image-preset': 'prompts',
    'character-design': 'designs', 'scene-design': 'designs', 'cg-design': 'designs', 'work-style': 'designs',
    'production-plan': 'designs', 'production-default': 'designs', 'production-checkpoint': 'designs',
    'model': 'models', 'lora': 'loras', 'dataset': 'datasets', 'export': 'exports', 'job': 'jobs',
    'tool': 'tools', 'note': 'notes',
}


def approved_asset_category(kind, metadata):
    if kind == 'artifact':
        if metadata.get('category') == 'images':
            return 'images'
        if metadata.get('category') == 'checkpoints':
            return 'loras'
    media = str(metadata.get('media_type') or '').split('/')[0]
    if kind in ('asset', 'artifact') and media in ('image', 'audio', 'font'):
        return {'image': 'images', 'audio': 'audio', 'font': 'fonts'}[media]
    return APPROVED_ASSET_TYPES.get(kind, 'other')


class PipelineWorkflow:
    def __init__(self, resources, jobs=None, *, registry=DEFAULT_NODE_REGISTRY, plugins=None):
        self.resources = resources
        self.library = resources.library
        self.jobs = jobs
        self.graphs = WorkflowGraphs(resources, registry, plugins)
        self.plugins = plugins

    @property
    def registry(self):
        return self.graphs.legacy

    def registry_for(self, project):
        return self.graphs.for_project(project) if project else self.registry

    def _project(self, project):
        return self.resources.project_record(project)

    def _pipeline_metadata(self, project):
        path = self.resources.record_path('pipeline', project)
        return json.loads(path.read_text(encoding='utf-8'))['metadata'] if path.is_file() else {}

    def _heads(self, project):
        metadata = self._pipeline_metadata(project)
        return metadata.get('current_versions', metadata.get('heads', {}))

    def _published(self, project, heads):
        metadata = self._pipeline_metadata(project)
        if 'published_versions' in metadata:
            return metadata['published_versions']
        return {node: version for node, version in heads.items()
                if self._entry(project, version)['status'] == 'released'}

    def _entries(self, project, versions, registry):
        return {node: self._entry(project, ident) for node, ident in versions.items() if node in registry.nodes}

    def _entry(self, project, ident):
        record = self.library.get(self._version_kind(ident), ident)
        data = record['metadata']
        if data['project_id'] != project:
            raise ValueError('节点版本不属于此项目。')
        return dict(data, id=ident, updated=record['updated'])

    def _version_kind(self, ident):
        try:
            self.library.get('node-version', ident)
            return 'node-version'
        except FileNotFoundError:
            return 'handoff'

    def _incoming(self, registry, project, published, node):
        releases = {}
        for source in registry.upstream[node]:
            if version := published.get(source):
                entry = self._entry(project, version)
                if entry['status'] == 'released':
                    releases[source] = entry
        return releases

    @staticmethod
    def _output(registry, source, entry, output):
        published = entry.get('outputs')
        if published is not None:
            return published.get(output)
        if output == registry.nodes[source].method.returns[0][0]:
            return entry['references']
        return None

    def _resolve(self, registry, node, incoming, previous=None, sources=None):
        previous = previous or {}
        sources = {} if sources is None else sources
        if not isinstance(sources, dict) or set(sources) - {item.id for item in registry.ports[node]}:
            raise ValueError('输入口选择无效。')
        received, bindings, ports = {}, {}, []
        for port in registry.describe_ports(node):
            key = port['id']
            available = {}
            for option, edge in port['options'].items():
                source, output = edge['source'], edge['output']
                if source in incoming and self._output(registry, source, incoming[source], output) is not None:
                    available[option] = incoming[source]['id']
            if key in sources:
                selected = sources[key]
                if not isinstance(selected, str) or selected not in available:
                    raise ValueError(f'{port["title"]}的所选来源尚未放行或不可用。')
            else:
                preferred = previous.get('input_sources', {}).get(key)
                selected = preferred if preferred in available else next(
                    (option for option in available
                     if port['options'][option]['source'] in previous.get('inputs', {})), next(iter(available), None))
            if selected is not None:
                edge = port['options'][selected]
                version = available[selected]
                received[edge['source']] = version
                bindings[key] = dict(edge, version=version)
            ports.append({**port, 'available': available, 'selected': selected})
        return {'received': received, 'bindings': bindings, 'ports': ports,
                'missing': [port['id'] for port in ports if port['required'] and port['selected'] is None]}

    @staticmethod
    def _fresh(entry, inputs):
        previous = entry.get('inputs', {})
        current = inputs['received']
        return (not inputs['missing'] and all(previous.get(source) == version for source, version in current.items())
                and ('input_sources' not in entry or previous == current)
                and ('input_bindings' not in entry or entry['input_bindings'] == inputs['bindings']))

    @staticmethod
    def _require_inputs(inputs):
        if inputs['missing']:
            titles = [port['title'] for port in inputs['ports'] if port['id'] in inputs['missing']]
            raise ValueError(f'等待上游输入：{"、".join(titles)}。')

    def require_ready(self, data):
        project = data.get('project_id')
        with self.resources.lock:
            self._project(project)
            registry = self.registry_for(project)
            node = registry.require_id(data.get('node'))
            if registry.instances.get(node, {}).get('available') is False:
                raise ValueError('请启用或恢复此实例所需的节点类型版本。')
            heads = self._heads(project)
            incoming = self._incoming(registry, project, self._published(project, heads), node)
            inputs = self._resolve(registry, node, incoming, self._current(project, heads, node), data.get('input_sources'))
            self._require_inputs(inputs)
            return {'node': node, **inputs}

    def _statuses(self, registry, project, record, entries, published):
        revision_id = record['metadata']['revision']
        revision = self.library.get('revision', revision_id)['metadata']
        upstream = {node: {source: published[source] for source in sources if source in published}
                    for node, sources in registry.upstream.items()}
        runs = self._run_summaries(project)
        resolved = {}
        for node, incoming in upstream.items():
            entry = entries.get(node, {})
            run = runs.get(node)
            previous = entry
            if run and run['base'] == entry.get('id', '') and run['state'] == 'completed':
                previous = {**entry, 'input_sources': run['sources']}
            resolved[node] = self._resolve(registry, node, incoming, previous)
        fresh = {node for node, entry in entries.items() if self._fresh(entry, resolved[node])}
        activities = self._activities(project)
        result = {}
        for node, definition in registry.nodes.items():
            entry = entries.get(node, {})
            inputs = resolved[node]
            incoming, missing = inputs['received'], inputs['missing']
            job = activities.get(node, {})
            recent = job and job['at'] > entry.get('updated', '')
            saved = self._has_new_snapshot(definition.snapshot, entry, revision_id, revision)
            status = entry.get('status')
            run = runs.get(node)
            operation = definition.method.operation
            generic = operation and ((not definition.panels and not definition.steps) or operation.startswith('production_'))
            info = registry.instances.get(node, {})
            current_run = (run if run and run['base'] == entry.get('id', '') and run['bindings'] == inputs['bindings']
                           and run['defaults'] == info.get('parameters', {})
                           and (not info or run['version'] == info['type_version'])
                           and run['state'] == 'completed' and run.get('job_state') in (None, 'done') else None)
            if job.get('state') in ('running', 'cancelling') or (generic and run and (
                    run['state'] == 'running' or run.get('job_state') in ('queued', 'running', 'cancelling'))):
                value = 'processing'
            elif not missing and ((generic and current_run) or (recent and job['state'] == 'done') or saved or (
                    status == 'pending' and node in fresh and (entry.get('content') or entry.get('references')))):
                value = 'waiting_review'
            elif status == 'released' and node in fresh:
                value = 'released'
            elif registry.forward[node] and all(
                    entries.get(target, {}).get('status') == 'released' and target in fresh
                    and node not in entries[target].get('inputs', {}) for target in registry.forward[node]):
                value = 'skipped'
            elif not missing and (incoming or entry or job):
                value = 'waiting_processing'
            elif missing and (incoming or entry or job):
                value = 'waiting_upstream'
            else:
                value = 'unfinished'
            result[node] = {'state': value, **inputs, 'available': registry.instances.get(node, {}).get('available', True)}
            group = info.get('group')
            if group and not missing and not registry.instances[node].get('parent_group'):
                heads = {ident: item['id'] for ident, item in entries.items()}
                released = {ident: item['id'] for ident, item in published.items()}
                try:
                    publication = self._group_result(registry, project, node, heads, released)
                except ValueError:
                    result[node]['group_ready'] = False
                else:
                    result[node]['group_ready'] = True
                    if status != 'released' or entry.get('member_versions') != publication['member_versions']:
                        result[node]['state'] = 'waiting_review'
            if run:
                result[node]['run'] = {key: run[key] for key in ('id', 'state', 'job_state')}
                if current_run and generic:
                    result[node]['pending_run'] = run['id']
        return result

    def _has_new_snapshot(self, snapshot, entry, revision_id, revision):
        if not snapshot:
            return False
        kind = SNAPSHOT_KINDS[snapshot]
        previous = [ref['id'] for ref in entry.get('references', []) if ref['kind'] == kind]
        if entry.get('status') == 'released' and not previous:
            return False
        if kind != 'revision':
            ident = revision.get(f'{kind}_id')
            return bool(ident and ident not in previous)
        assets = revision.get('assets')
        return bool(assets and revision_id not in previous and not any(
            self.library.get('revision', ident)['metadata'].get('assets') == assets for ident in previous))

    def _activities(self, project):
        with self.library.connection() as db:
            runs = db.execute("""
                SELECT node, state, coalesce(replace(json_extract(events,'$[#-1].at'),'+00:00','Z'),'') AS at
                FROM (SELECT *, row_number() OVER (
                    PARTITION BY node ORDER BY (state='running') DESC, rowid DESC) AS latest
                    FROM generation_runs WHERE project=?) WHERE latest=1
                """, (project,)).fetchall()
            outputs = db.execute("""
                WITH scoped AS (
                    SELECT id, CASE WHEN kind='job' THEN state ELSE 'done' END AS state, updated AS at,
                           CASE kind
                               WHEN 'job' THEN CASE json_extract(metadata,'$.job_kind')
                                   WHEN 'train' THEN 'train'
                                   WHEN 'install' THEN 'models'
                                   WHEN 'generate' THEN coalesce(json_extract(metadata,'$.options.pipeline_node'),
                                       CASE WHEN json_extract(metadata,'$.options.scene_design_id')
                                       THEN 'background-generation' ELSE 'generation' END)
                               END
                               WHEN 'prompt' THEN CASE WHEN json_type(metadata,'$.context.context')='array' THEN 'prompt' END
                               ELSE kind
                           END AS node
                    FROM records WHERE project_id=? AND kind IN ('job', 'prompt', 'dataset', 'script', 'export')
                )
                SELECT id, node, state, at FROM (SELECT *, row_number() OVER (
                    PARTITION BY node ORDER BY at DESC, id DESC) AS latest FROM scoped WHERE node IS NOT NULL)
                WHERE latest=1
                """, (project,)).fetchall()
        result = {row['node']: dict(row) for row in runs}
        active = self.jobs.active if self.jobs is not None else None
        for row in outputs:
            activity = dict(row)
            if activity['state'] in ('running', 'cancelling') and self.jobs is not None:
                if active is None or active.directory.name != activity['id']:
                    activity['state'] = 'interrupted'
            result[row['node']] = activity
        return result

    def _run_summaries(self, project):
        with self.library.connection() as db:
            rows = db.execute("""
                WITH runs AS (
                    SELECT id, json_extract(metadata,'$.instance') AS node,
                           json_extract(metadata,'$.state') AS state,
                           json_extract(metadata,'$.base') AS base,
                           json_extract(metadata,'$.definition_version') AS version,
                           coalesce(json_extract(metadata,'$.defaults'), '{}') AS defaults,
                           json_extract(metadata,'$.input_bindings') AS bindings,
                           json_extract(metadata,'$.input_sources') AS sources,
                           CASE WHEN json_extract(metadata,'$.result.state') IN
                               ('queued','running','cancelling','done','failed','cancelled','interrupted')
                           THEN json_extract(metadata,'$.result.id') END AS job,
                           row_number() OVER (PARTITION BY json_extract(metadata,'$.instance')
                               ORDER BY json_extract(metadata,'$.started_at') DESC, rowid DESC) AS rank
                    FROM records WHERE kind='workflow-run' AND project_id=? AND json_extract(metadata,'$.primary')
                )
                SELECT runs.*, records.state AS job_state FROM runs
                LEFT JOIN records ON records.kind='job' AND records.id=runs.job WHERE rank=1
                """, (project,)).fetchall()
        return {row['node']: dict(row, bindings=json.loads(row['bindings']), sources=json.loads(row['sources']), defaults=json.loads(row['defaults']),
                                  job_state=row['job_state'] or ('queued' if row['job'] else None)) for row in rows}

    def state(self, data):
        project = data.get('project_id')
        with self.resources.lock:
            record = self._project(project)
            registry = self.registry_for(project)
            heads = self._heads(project)
            entries = self._entries(project, heads, registry)
            published = self._entries(project, self._published(project, heads), registry)
            return {'project_id': project, 'roadmap': registry.roadmap,
                    'graph_revision': self.graphs.current(project), 'nodes': entries, 'published': published,
                    'statuses': self._statuses(registry, project, record, entries, published)}

    def inputs(self, data):
        project = data.get('project_id')
        with self.resources.lock:
            record = self._project(project)
            registry = self.registry_for(project)
            node = registry.require_id(data.get('node'))
            heads = self._heads(project)
            published = self._entries(project, self._published(project, heads), registry)
            available = {source: published[source] for source in registry.upstream[node] if source in published}
            entries = self._entries(project, heads, registry)
            status = self._statuses(registry, project, record, entries, published)[node]
            if 'input_sources' in data:
                selection = self._resolve(registry, node, available, entries.get(node), data['input_sources'])
                status = {**status, **selection}
            received = {}
            for binding in status['bindings'].values():
                source = binding['source']
                references = received.setdefault(source, {})
                for ref in self._output(registry, source, available[source], binding['output']):
                    references[ref['kind'], ref['id']] = ref
            incoming = {source: dict(available[source], references=list(refs.values())) for source, refs in received.items()}
            result = {'project_id': project, 'node': node, 'inputs': list(incoming.values()), 'status': status}
            if ('background-assets' in registry.upstream[node] and 'background-assets' not in incoming
                    and (version := heads.get('background-assets'))):
                background = self._entry(project, version)
                if background['status'] in ('pending', 'refine'):
                    refs = [ref for ref in background['references'] if ref['kind'] == 'scene-design']
                    if refs:
                        result['draft_scene_background'] = {'id': version, 'references': refs}
            if node == 'music-assets':
                music_inputs = dict(incoming)
                if draft := result.get('draft_scene_background'):
                    music_inputs['background-assets'] = draft
                result['music_briefs'] = self._music_briefs(music_inputs)
            return result

    def _music_briefs(self, incoming):
        groups = {}
        for source, kind in (('content-overview', 'work-style'), ('background-assets', 'scene-design'),
                             ('character-overview', 'character-design')):
            records = [self.library.get(kind, ref['id'])
                       for ref in incoming.get(source, {}).get('references', []) if ref['kind'] == kind]
            if kind == 'work-style':
                groups[source] = [{'label': row['label'], 'style': row['metadata']['music']} for row in records]
            elif kind == 'scene-design':
                groups[source] = [{'label': row['label'], 'scene': row['metadata']['id'],
                                   'cues': row['metadata'].get('music', [])} for row in records]
            else:
                groups[source] = [{'label': row['label'], 'traits': row['metadata'].get('traits', [])}
                                  for row in records if row['metadata'].get('role') == 'primary']
        return groups

    def approved(self, data, *, include_inactive=False):
        """Read the current passed outputs without copying their resources."""
        project = data.get('project_id')
        with self.resources.lock:
            self._project(project)
            registry = self.registry_for(project)
            heads = self._heads(project)
            known = (self.plugins.available_registry.nodes if self.plugins else {})
            entries = {node: self._entry(project, ident) for node, ident in self._published(project, heads).items()
                       if include_inactive or node in registry.nodes}
            selected = data.get('node')
            if 'node' in data and (not isinstance(selected, str)
                    or (selected not in registry.nodes and selected not in entries)):
                registry.require_id(selected)
            items = []
            for node, entry in entries.items():
                if entry['status'] != 'released' or (selected and node != selected):
                    continue
                active = node in registry.nodes and registry.instances.get(node, {}).get('available', True)
                incoming = {source: entries[source] for source in registry.upstream.get(node, [])
                            if source in entries and entries[source]['status'] == 'released'}
                definition = registry.nodes.get(node) or known.get(node)
                references = {(ref['kind'], ref['id']): ref for ref in entry['references']}
                for ref in entry['references']:
                    if ref['kind'] == 'revision':
                        revision = self.library.get('revision', ref['id'])['metadata']
                        for name, ident in revision.get('assets', {}).items():
                            references.setdefault(('asset', ident), {'kind': 'asset', 'id': ident, 'label': name})
                items.append({**entry, 'title': definition.title if definition else entry.get('title', node), 'active': active,
                              'current_version': heads.get(node, entry['id']),
                              'needs_review': active and not self._fresh(entry, self._resolve(registry, node, incoming, entry)),
                              'references': list(references.values()),
                              'content': entry['content'] if selected or (include_inactive and not references) else entry['content'][:240]})
        items.sort(key=lambda item: (item['updated'], item['node']), reverse=True)
        return {'project_id': project, 'items': items}

    def approved_assets(self, data):
        result = self.approved(data, include_inactive=True)
        assets = {}
        for entry in result['items']:
            origin = {key: entry[key] for key in ('node', 'title', 'active', 'needs_review', 'updated')}
            origin['version'] = entry['id']
            references = entry['references'] or [{'kind': 'note', 'id': entry['id'], 'label': entry['title']}]
            for ref in references:
                key = (ref['kind'], ref['id'])
                if key not in assets:
                    try:
                        record = self.library.get(*key) if ref['kind'] != 'note' else {}
                    except FileNotFoundError:
                        record = {'available': False}
                    label = ref.get('label') or record.get('label') or ref['id']
                    item = {**ref, 'label': label, 'category': approved_asset_category(ref['kind'], record.get('metadata', {})),
                            'available': record.get('available'), 'origins': []}
                    if ref['kind'] == 'note':
                        item['content'] = entry['content']
                    assets[key] = item
                assets[key]['origins'].append(origin)
        return {'project_id': result['project_id'], 'items': list(assets.values())}

    def reusable(self, data):
        project = data.get('project_id')
        registry = self.registry_for(project)
        node = registry.require_id(data.get('node'))
        self._project(project)
        query = short_text(data.get('query', ''), 200, '搜索词')
        items = {}
        definition = registry.nodes[node]
        for kind in definition.reuse:
            owned = self.library.list(kind=kind, project=project, query=query, limit=35)['items']
            shared = self.library.list(kind=kind, shared=True, query=query, limit=20)['items']
            for item in (*owned, *shared):
                if item['available'] is False or item['state'] in ('not_installed', 'running', 'cancelling', 'failed', 'cancelled', 'interrupted'):
                    continue
                if definition.required_output == 'image' and not definition.accepts_reference(self.library.get(kind, item['id'])):
                    continue
                items[kind, item['id']] = {
                    'kind': kind, 'id': item['id'], 'label': item['label'], 'shared': item['project_id'] is None,
                }
        return {'project_id': project, 'node': node, 'items': list(items.values())}

    def _references(self, project, definition, data, *, limit=20):
        references = data.get('references', [])
        if not isinstance(references, list) or len(references) > limit:
            raise ValueError(f'最多选用 {limit} 个关联产物。')
        references = list(references)
        capture = data.get('capture_project', False)
        if type(capture) is not bool:
            raise ValueError('是否关联当前项目版本须为布尔值。')
        result = {}
        has_output = False
        for item in references:
            if (not isinstance(item, dict) or item.get('kind') not in REFERENCE_KINDS
                    or not isinstance(item.get('id'), str) or not 0 < len(item['id']) <= 300):
                raise ValueError('关联产物须包含有效的资源类别和 ID。')
            kind, ident = item['kind'], item['id']
            record = self.library.get(kind, ident)
            if record.get('project_id') not in (None, project):
                raise ValueError('关联产物属于其他项目。')
            if definition.inline_output == 'script' and kind == 'script' and 'managed_assets' in record['metadata']:
                require_project_start(record['metadata'])
            has_output = has_output or definition.accepts_reference(record)
            result[kind, ident] = {'kind': kind, 'id': ident, 'label': record['label']}
        if capture:
            kind = SNAPSHOT_KINDS.get(definition.snapshot)
            if not kind:
                raise ValueError('此节点请直接选择关联产物。')
            version = self._project(project)['metadata']['revision']
            revision = self.library.get('revision', version)['metadata']
            ident = (version if revision.get('assets') else None) if kind == 'revision' else revision.get(f'{kind}_id')
            if not ident:
                raise ValueError('当前项目还没有这个节点的可关联产物。')
            record = self.library.get(kind, ident)
            result = {key: ref for key, ref in result.items() if ref['kind'] != kind}
            result[kind, ident] = {'kind': kind, 'id': ident, 'label': record['label']}
        if definition.required_output == 'image' and not has_output:
            raise ValueError('请选用一张可用的实际图片后再通过。')
        return list(result.values())

    def _append(self, project, heads, definition, event):
        links = [('uses_resource', ref['kind'], ref['id']) for ref in event['references']]
        links.extend(('from_node_version', self._version_kind(ident), ident) for ident in event['inputs'].values())
        if event['previous']:
            links.append(('previous_node_version', self._version_kind(event['previous']), event['previous']))
        links.extend(('from_group_member', self._version_kind(ident), ident)
                     for ident in event.get('member_versions', {}).values())
        if event.get('run_id'):
            links.append(('from_workflow_run', 'workflow-run', event['run_id']))
        if event.get('graph_revision'):
            links.append(('in_workflow_graph', 'workflow-graph', event['graph_revision']))
        ident = self.resources.note('node-version', definition.title, event, links, project=project)
        heads[definition.id] = ident
        return self._entry(project, ident)

    def _save_heads(self, project, heads, published):
        self.resources._save({
            'kind': 'pipeline', 'id': project, 'label': '项目节点状态',
            'metadata': {'project_id': project, 'current_versions': heads, 'published_versions': published},
            'links': [*self.resources.ownership(project),
                      *(('current_node_version', self._version_kind(head), head) for head in heads.values()),
                      *(('published_node_version', self._version_kind(head), head) for head in published.values())],
        })

    def _current(self, project, heads, node):
        if version := heads.get(node):
            return self._entry(project, version)
        return dict(node=node, id='', content='', references=[], inputs={})

    def _output_reference(self, project, definition, output):
        if not isinstance(output, dict):
            raise ValueError('节点产物须为对象。')
        if definition.inline_output == 'prompt':
            text = short_text(output.get('prompt'), 4000, '正面提示词')
            negative = short_text(output.get('negative', ''), 4000, '负面提示词')
            if not text:
                raise ValueError('请先在本节点填写正面提示词。')
            return {'kind': 'prompt', 'id': self.resources.prompt(text, negative, project=project)}
        if definition.inline_output == 'script':
            text = output.get('script')
            if not short_text(text, 1_000_000, 'Ren’Py 脚本'):
                raise ValueError('请先生成脚本预览。')
            ident = self.resources.note('script', definition.title, {'text': text}, project=project)
            return {'kind': 'script', 'id': ident}
        raise ValueError('此节点的产物请通过当前项目版本或资源引用提交。')

    def _check_image_result(self, project, node, definition, references, resolution):
        if definition == 'local-portrait':
            characters = set()
            for ref in references:
                if ref['kind'] != 'asset':
                    raise ValueError('请在本节点选用立绘候选后通过。')
                asset = self.library.get('asset', ref['id'])
                origin = asset['metadata'].get('generation', {})
                if (asset['project_id'] != project or origin.get('pipeline_node') != node
                        or origin.get('inputs') != resolution['received']):
                    raise ValueError('立绘须来自本节点和当前上游版本。请重新合成并生成。')
                character = origin.get('character_id')
                if not character or character in characters:
                    raise ValueError('每个角色请选择一张基准立绘。')
                characters.add(character)
            return
        if definition not in ('generation', 'background-generation'):
            return
        model = resolution['bindings']['model']
        for ref in references:
            kind, ident = ref['kind'], ref['id']
            if kind in ('asset', 'artifact'):
                media = self.library.get(kind, ident)['metadata']
                ident = media.get('job_id') or (media.get('artifact') or {}).get('job_id')
            elif kind != 'job':
                continue
            if not ident:
                continue
            job = self.library.get('job', ident)
            options = job['metadata'].get('options', {})
            if job['project_id'] != project or options.get('pipeline_node') != node or 'pipeline_inputs' not in options:
                continue
            if job['state'] != 'done':
                raise ValueError('请等待图像任务完成后再通过。')
            if options['pipeline_inputs'].get(model['source']) != model['version']:
                raise ValueError('图像任务使用的模型来源或版本与当前输入口不同，请切换回运行时的来源或重新生成。')

    def _review_run(self, project, definition, current, resolution, run_id, registry):
        run = self.graphs.read('workflow-run', run_id)['metadata']
        if (run['project_id'] != project or run['instance'] != definition.id or run['state'] != 'completed'
                or run['operation'] != definition.method.operation):
            raise ValueError('请选择此项目和节点实例已完成的主操作。')
        if run['base'] != current['id'] or run['input_bindings'] != resolution['bindings']:
            raise ValueError('节点或上游版本已变化，请重新运行后再通过。')
        pinned = self.graphs.read('workflow-graph', run['graph_revision'])['metadata']
        old = next(item for item in members(pinned['graph']) if item['id'] == definition.id)
        info = registry.instances.get(definition.id, {})
        if old['parameters'] != info.get('parameters', {}) or (info and run['definition_version'] != info['type_version']):
            raise ValueError('此实例的默认参数或节点类型已变化，请重新运行。')
        result = run['result']
        if result.get('state') in ('queued', 'running', 'cancelling', 'done', 'failed', 'cancelled', 'interrupted') and result.get('id'):
            job = self.library.get('job', result['id'])
            if job['state'] != 'done' or job['project_id'] != project:
                raise ValueError('请等待此项目的后台任务完成后再通过。')
            return result, [{'kind': 'job', 'id': job['id']}]
        return result, []

    @staticmethod
    def _named_outputs(references, requested, definition):
        declared = dict(definition.method.returns)
        if requested is None:
            return {next(iter(declared)): references}
        if (not isinstance(requested, dict) or set(requested) - declared.keys()
                or not all(isinstance(refs, list) for refs in requested.values())):
            raise ValueError('输出须按已声明的端口登记资源列表。')
        known = {(ref['kind'], ref['id']): ref for ref in references}
        result = {}
        for port, refs in requested.items():
            items = {}
            for ref in refs:
                if not isinstance(ref, dict) or not isinstance(ref.get('kind'), str) or not isinstance(ref.get('id'), str):
                    raise ValueError('输出资源须包含类别和 ID。')
                key = (ref['kind'], ref['id'])
                if key not in known:
                    raise ValueError('输出口的资源须包含在本次通过的成果中。')
                items[key] = known[key]
            result[port] = list(items.values())
        return result

    def _member_fresh(self, registry, entry, resolution):
        if not self._fresh(entry, resolution):
            return False
        if not entry.get('run_id'):
            return True
        run = self.graphs.read('workflow-run', entry['run_id'])['metadata']
        info = registry.instances[entry['node']]
        return run['definition_version'] == info['type_version'] and run.get('defaults', {}) == info['parameters']

    def _group_result(self, registry, project, node, heads, published, selected=None):
        group = registry.instances[node]['group']
        member_ids = set(group['members'])
        approved = self._entries(project, published, registry)
        visited = {}

        def released(member):
            if member in visited:
                return approved[member]
            if member not in approved:
                raise ValueError(f'请先通过 Group 内的「{registry.nodes[member].title}」。')
            entry = approved[member]
            incoming = {source: approved[source] for source in registry.upstream[member] if source in approved}
            resolution = self._resolve(registry, member, incoming, entry)
            if not self._member_fresh(registry, entry, resolution):
                raise ValueError(f'「{registry.nodes[member].title}」的输入或参数已经变化，请重新审核。')
            visited[member] = entry['id']
            for port, binding in resolution['bindings'].items():
                source, output = binding['source'], binding['output']
                feedback = any(edge.get('feedback') and edge['source'] == source and edge['output'] == output
                               for edge in registry.port_edges[member][port])
                if source in member_ids and not feedback:
                    released(source)
            return entry

        outputs, values, refs = {}, {}, {}
        for name, mapping in group['outputs'].items():
            node_id, port = mapping['node'], mapping['output']
            entry = released(node_id)
            items = self._output(registry, node_id, entry, port)
            if items is None:
                raise ValueError(f'公开输出「{name}」还没有通过。')
            outputs[name] = items
            refs.update(((ref['kind'], ref['id']), ref) for ref in items)
            if port in entry.get('output_values', {}):
                values[name] = entry['output_values'][port]

        root_incoming = {source: approved[source] for source in registry.upstream[node] if source in approved}
        options = {port['id']: port['options'] for port in registry.describe_ports(node)}
        actual = {}
        for name, targets in group['inputs'].items():
            used = set()
            for target in targets:
                member = target['node']
                if member in visited:
                    binding = approved[member].get('input_bindings', {}).get(target['input'])
                    if binding and binding['source'] not in member_ids:
                        used.add((binding['source'], binding['output']))
            if len(used) > 1:
                raise ValueError(f'Group 公开输入「{name}」的内部步骤使用了不同的来源。')
            if used:
                source, output = next(iter(used))
                option = next((key for key, choice in options[name].items()
                               if choice == {'source': source, 'output': output}), None)
                if option is None or (selected and name in selected and selected[name] != option):
                    raise ValueError(f'Group 公开输入「{name}」和已审核的内部步骤不一致。')
                actual[name] = option
        resolution = self._resolve(registry, node, root_incoming, self._current(project, heads, node),
                                   {**(selected or {}), **actual})
        self._require_inputs(resolution)
        return dict(status='released', content='', references=list(refs.values()), outputs=outputs,
                    output_values=values, member_versions=visited, inputs=resolution['received'],
                    input_bindings=resolution['bindings'],
                    input_sources={port['id']: port['selected'] for port in resolution['ports']},
                    targets=[child for child in registry.downstream[node]
                             if not registry.instances.get(child, {}).get('parent_group')])

    def _sync_group(self, registry, project, parent, decision, member, heads, published, changed):
        group = registry.instances[parent]['group']
        previous = self._current(project, heads, parent)
        released = self._entry(project, published[parent]) if parent in published else {}
        if decision == 'withdraw' and member in released.get('member_versions', {}):
            published.pop(parent)
            event = dict(node=parent, previous=previous['id'], status='refine', decision='withdraw',
                         content='', references=[], inputs={}, targets=[])
        elif decision == 'pass' and group['review'] == 'internal':
            try:
                event = self._group_result(registry, project, parent, heads, published)
            except ValueError:
                return
            if released.get('member_versions') == event['member_versions'] and released.get('input_bindings') == event['input_bindings']:
                return
            event.update(node=parent, previous=previous['id'], decision='pass')
        else:
            return
        event.update(graph_revision=self.graphs.current(project), title=registry.nodes[parent].title)
        changed[parent] = self._append(project, heads, registry.nodes[parent], event)
        if event['status'] == 'released':
            published[parent] = changed[parent]['id']

    def group_next(self, data):
        project, node = data['project_id'], data['node']
        with self.resources.lock:
            self._project(project)
            registry = self.registry_for(project)
            group = registry.instances.get(node, {}).get('group')
            if not group:
                raise ValueError('请选择项目图中的 Group。')
            resolution = self.require_ready(data)
            heads = self._heads(project)
            published = self._published(project, heads)
            record = self._project(project)
            entries = self._entries(project, heads, registry)
            releases = self._entries(project, published, registry)
            statuses = self._statuses(registry, project, record, entries, releases)
            by_member = {member: {} for member in group['members']}
            for port, binding in resolution['bindings'].items():
                for target in group['inputs'][port]:
                    options = next(row['options'] for row in registry.describe_ports(target['node'])
                                   if row['id'] == target['input'])
                    for key, source in options.items():
                        if source['source'] == binding['source'] and source['output'] == binding['output']:
                            by_member[target['node']][target['input']] = key
            for member, sources in by_member.items():
                definition = registry.nodes[member]
                incoming = self._incoming(registry, project, published, member)
                selected = self._resolve(registry, member, incoming, entries.get(member), sources)
                if selected['missing']:
                    continue
                status = statuses[member]
                same = status['bindings'] == selected['bindings']
                if same and status['state'] in ('processing', 'waiting_review'):
                    return {'node': member, 'action': 'review' if status['state'] == 'waiting_review' else 'wait',
                            'input_sources': sources}
                retry = entries.get(member, {}).get('decision') == 'retry'
                if retry or member not in releases or not self._member_fresh(registry, releases[member], selected):
                    return {'node': member, 'action': 'run' if definition.method.operation and status['available']
                            else 'open', 'input_sources': sources}
            return {'node': node, 'action': 'complete'}

    def _retain_production_outputs(self, project, operation, previous, resolution, outputs):
        policies = {
            'production_voice_profile': ('voice', 'voice-profile', ('character_id',)),
            'production_voice_take': ('audio', 'asset', ('line_id',)),
            'production_audio_take': ('audio', 'asset', ('media_role', 'line_id', 'name')),
            'production_portrait_master': ('portrait', 'asset', ('character_id',)),
            'production_portrait_review': ('sprites', 'asset', ('character_id', 'media_role', 'variant')),
            'production_cg_take': ('image', 'asset', ('design_id',)),
        }
        if operation not in policies or not previous:
            return outputs
        lines = None
        if not self._fresh(previous, resolution):
            # A changed Scenario invalidates individual takes, not the entire cast.
            # Never carry approval across a new voice profile or a rewired input.
            if operation != 'production_voice_take' or resolution['missing']:
                return outputs
            bindings = resolution['bindings']
            scenario = bindings.get('scenario')
            prior = previous.get('input_bindings', {})
            if not scenario or 'scenario' not in prior or 'voice-baseline' not in bindings:
                return outputs
            updated = {**prior, 'scenario': {**prior['scenario'], 'version': scenario['version']}}
            if updated != bindings:
                return outputs
            entry = self._entry(project, scenario['version'])
            refs = entry.get('outputs', {}).get(scenario['output'], entry['references'])
            ids = [ref['id'] for ref in refs if ref['kind'] == 'scenario']
            if len(ids) != 1:
                return outputs
            meta = self.library.get('scenario', ids[0])['metadata']
            lines = {line.id: line for scene in parse_scenario(meta.get('scenario', meta.get('text')))
                     for line in scene.lines}
        port, kind, keys = policies[operation]
        if operation == 'production_portrait_review' and 'portrait' in outputs:
            port = 'portrait'
        if port not in outputs:
            return outputs

        def identity(ref):
            metadata = self.library.get(kind, ref['id'])['metadata']
            data = metadata.get('generation', {}) if kind == 'asset' else metadata
            return tuple(data.get(key) for key in keys)

        new = outputs[port]
        replaced = {identity(ref) for ref in new if ref['kind'] == kind}
        old = previous.get('outputs', {}).get(port, previous['references'])
        retained = []
        for ref in old:
            if ref['kind'] != kind or identity(ref) in replaced:
                continue
            if lines is not None:
                take = self.library.get('asset', ref['id'])['metadata'].get('generation', {})
                line = lines.get(take.get('line_id'))
                if (not line or not take.get('source_text') or not take.get('character')
                        or take.get('profile_version') != bindings['voice-baseline']['version']
                        or not voice_matches(take, line.id, line.speaker, line.text)):
                    continue
            retained.append(ref)
        return {**outputs, port: [*retained, *new]}

    def decide(self, data):
        """Apply an explicit decision from a node workspace."""
        project = data.get('project_id')
        decision = data.get('decision')
        if decision not in ('retry', 'pass', 'withdraw'):
            raise ValueError('请选择重试或通过。')
        with self.resources.lock:
            self._project(project)
            registry = self.registry_for(project)
            node = registry.require_id(data.get('node'))
            definition = registry.nodes[node]
            info = registry.instances.get(node, {})
            graph = self.graphs.current(project)
            if 'graph_revision' in data and data['graph_revision'] != (graph or ''):
                raise ValueError('项目工作流已更新，请刷新后再审核。')
            if decision != 'withdraw' and info.get('available') is False:
                raise ValueError('请启用或恢复此实例所需的节点类型版本。')
            heads = self._heads(project)
            current = self._current(project, heads, node)
            if data.get('base', '') != current['id']:
                raise ValueError('节点已有较新的版本，请刷新后再操作。')
            published = self._published(project, heads)
            available = self._incoming(registry, project, published, node)
            selected_sources = data.get('input_sources')
            if selected_sources is None and 'run_id' in data:
                selected_sources = self.graphs.read('workflow-run', data['run_id'])['metadata']['input_sources']
            resolution = self._resolve(registry, node, available, current, selected_sources)
            incoming = resolution['received']
            if decision != 'withdraw':
                self._require_inputs(resolution)
            event = dict(node=node, title=definition.title, previous=current['id'], decision=decision)
            if graph:
                event['graph_revision'] = graph
            if decision == 'pass' and info.get('group'):
                event.update(self._group_result(registry, project, node, heads, published, selected_sources))
            elif decision == 'pass':
                targets = list(registry.downstream[node])
                if (('inputs' in data and data['inputs'] != incoming)
                        or ('input_bindings' in data and data['input_bindings'] != resolution['bindings'])):
                    raise ValueError('上游输入已更新，请刷新并复核本节点产物。')
                new_output = (bool(data.get('capture_project')) or bool(data.get('references')) or bool(data.get('run_id'))
                              or 'output' in data or data.get('content', current['content']) != current['content'])
                if not self._fresh(current, resolution) and current['id'] and not new_output:
                    raise ValueError('上游输入已变化。请重试本节点，或选择新的产物后再通过。')
                content = short_text(data.get('content', current['content']), 12000, '产物说明')
                payload = dict(data)
                run_result, run = {}, {}
                if 'run_id' in data:
                    run_result, run_refs = self._review_run(project, definition, current, resolution, data['run_id'], registry)
                    if 'references' not in payload and run_refs:
                        payload['references'] = run_refs
                    run = self.graphs.read('workflow-run', data['run_id'])['metadata']
                    event.update(run_id=data['run_id'], graph_revision=run['graph_revision'])
                if 'references' not in payload and not data.get('capture_project') and 'output' not in data:
                    payload['references'] = current['references'] if not run_result else []
                run_outputs = run_result.get('output_references', {})
                if run_outputs and node in published:
                    previous = self._entry(project, published[node])
                    run_outputs = self._retain_production_outputs(project, run['operation'], previous, resolution, run_outputs)
                if run_outputs:
                    refs = payload.get('references', [])
                    if not isinstance(refs, list):
                        raise ValueError('关联产物须为列表。')
                    payload['references'] = [*refs, *(ref for items in run_outputs.values() for ref in items)]
                if 'output' in data:
                    refs = payload.get('references', [])
                    if not isinstance(refs, list):
                        raise ValueError('关联产物须为列表。')
                    payload['references'] = [*refs, self._output_reference(project, definition, data['output'])]
                limit = 2000 if run_outputs and run.get('operation', '').startswith('production_') else 20
                references = self._references(project, definition, payload, limit=limit)
                self._check_image_result(project, node, info.get('definition_id', node), references, resolution)
                values = {port: run_result[port] for port, _ in definition.method.returns if port in run_result}
                if not content and not references and not values:
                    raise ValueError('请在本节点制作产物，或选择已有产物后再通过。')
                outputs = self._named_outputs(references, run_outputs or data.get('outputs'), definition)
                for port in values:
                    outputs.setdefault(port, [])
                event.update(status='released', content=content, references=references, inputs=incoming,
                             targets=targets, outputs=outputs, output_values=values,
                             input_bindings=resolution['bindings'],
                             input_sources={port['id']: port['selected'] for port in resolution['ports']})
            else:
                event.update({key: current[key] for key in ('content', 'references', 'inputs')})
                if event['inputs'] != incoming:
                    event.update(content='', references=[])
                event.update(status='refine', targets=[])
            updated = self._append(project, heads, definition, event)
            if decision == 'pass':
                published[node] = updated['id']
            elif decision == 'withdraw':
                published.pop(node, None)
            changed = {node: updated}
            if parent := info.get('parent_group'):
                self._sync_group(registry, project, parent, decision, node, heads, published, changed)
            self._save_heads(project, heads, published)
            return {'node': node, 'changed': changed, 'next': node}
