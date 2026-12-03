"""Versioned templates and per-project workflow graphs."""

from dataclasses import replace
from datetime import datetime, timezone
import json

from pipeline_nodes import MetaNode, NodeRegistry, definition_version, is_slug
from workspace_resources import content_id
from workflow_groups import compile_groups, group_type, members, normalize_group


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def without_credentials(value):
    if isinstance(value, dict):
        private = {'api_key', 'authorization', 'password', 'access_token', 'token', 'secret', 'headers',
                   'credential', 'credentials', 'llm_api_key', 'image_api_key', 'api_token'}
        return {key: without_credentials(item) for key, item in value.items()
                if key.lower().replace('-', '_') not in private}
    if isinstance(value, (list, tuple)):
        return [without_credentials(item) for item in value]
    return value


def definition_manifest(node):
    data = node.describe()
    data['input_ports'] = [
        {key: value for key, value in vars_for_port.items() if value is not None}
        for vars_for_port in (dict(id=port.id, sources=list(port.sources), title=port.title,
                                   required=port.required, type=port.type) for port in node.input_ports)]
    method = dict(actions=list(node.method.actions), returns=dict(node.method.returns),
                  bindings=node.method.describe_bindings())
    if node.method.operation:
        method['operation'] = node.method.operation
    data['method'] = method
    return data


class WorkflowGraphs:
    def __init__(self, resources, registry, plugins):
        self.resources = resources
        self.plugins = plugins
        self.fallback = registry
        self.types = (plugins.types if plugins else {f'prisma:{node.id}': node for node in registry.nodes.values()})
        self.type_ids = {node.id: type_id for type_id, node in self.types.items()}

    @property
    def legacy(self):
        return self.plugins.registry if self.plugins else self.fallback

    def read(self, kind, ident):
        return json.loads(self.resources.record_path(kind, ident).read_text(encoding='utf-8'))

    def current(self, project):
        path = self.resources.record_path('workflow-head', project)
        return json.loads(path.read_text(encoding='utf-8'))['metadata']['revision'] if path.is_file() else None

    def record(self, kind, label, metadata, links):
        ident = content_id([kind, metadata])
        path = self.resources.record_path(kind, ident)
        if not path.is_file():
            self.resources._save(dict(kind=kind, id=ident, label=label, metadata=metadata,
                                      schema_version=1, created_at=utc_now(), links=links))
        return ident

    def built_in(self, template):
        if template not in ('visual-novel', 'empty', 'portrait-review'):
            raise ValueError('请选择视觉小说或空白模板。')
        if template == 'empty':
            return dict(instances=[], connections=[], layout={})
        graph = dict(instances=[dict(id=ident, type=self.type_ids[ident]) for ident in self.legacy.nodes],
                     connections=list(self.legacy.connections), layout={})
        if template == 'portrait-review':
            graph['groups'] = {'portrait': {
                'title': '角色立绘', 'review': 'internal',
                'graph': {'instances': [
                    dict(id=step, type=f'prisma:portrait-{step}') for step in ('compose', 'generate', 'select')],
                    'connections': [
                        dict(source='compose', output='plan', target='generate', input='plan'),
                        dict(source='generate', output='candidates', target='select', input='candidates')]},
                'inputs': {'characters': [{'node': 'compose', 'input': 'characters'}],
                           'model': [{'node': 'compose', 'input': 'model'}]},
                'outputs': {'portrait': {'node': 'select', 'output': 'portrait'}}}}
            graph['instances'].append(dict(id='portrait-comfy-model', type='prisma:portrait-comfy-model'))
            for source, ident, title in (('online', 'portrait-online', '在线角色立绘'),
                                         ('portrait-comfy-model', 'portrait-comfy', 'ComfyUI 角色立绘')):
                graph['instances'].append(dict(id=ident, type='group:portrait', title=title))
                graph['connections'].extend([
                    dict(source='character-overview', output='characters', target=ident, input='characters'),
                    dict(source=source, output='model', target=ident, input='model'),
                    dict(source=ident, output='portrait', target='sprite-assets', input='portrait-baseline'),
                    dict(source=ident, output='portrait', target='portrait-baseline', input='portrait-candidate')])
        return graph

    def definitions(self, graph, previous=None):
        instances = [*graph['instances'], *(child for group in graph.get('groups', {}).values()
                                            for child in group['graph']['instances'])]
        previous = previous or {}
        return {key: previous[key] if key in previous else definition_manifest(self.types[key])
                for key in {item['type'] for item in instances if not group_type(item['type'])}}

    def normalize(self, graph, *, allow_groups=True, definitions=None):
        types = self.types if definitions is None else definitions
        if not isinstance(graph, dict) or graph.keys() - {'instances', 'connections', 'layout', 'groups'}:
            raise ValueError('工作流图须包含实例、连线和可选布局。')
        instances, connections = graph.get('instances'), graph.get('connections')
        layout = graph.get('layout', {})
        if (not isinstance(instances, list) or len(instances) > 250 or not isinstance(connections, list)
                or len(connections) > 2000 or not isinstance(layout, dict)):
            raise ValueError('工作流图最多包含 250 个实例与 2000 条连线，布局须为对象。')
        declarations = graph.get('groups', {})
        if (not isinstance(declarations, dict) or len(declarations) > 50 or not all(is_slug(key) for key in declarations)
                or (declarations and not allow_groups)):
            raise ValueError('一个工作流最多可定义 50 个 Group，子图内支持普通节点。')
        groups = {key: normalize_group(data, lambda child, **kw: self.normalize(child, definitions=types, **kw))
                  for key, data in declarations.items()}
        nodes = {}
        for item in instances:
            if (not isinstance(item, dict) or item.keys() - {'id', 'type', 'title', 'parameters'}
                    or not is_slug(item.get('id')) or len(item['id']) > 80 or not isinstance(item.get('type'), str)
                    or (item['type'] not in types and group_type(item['type']) not in groups)
                    or not isinstance(item.get('parameters', {}), dict)):
                raise ValueError('实例须包含有效 ID、已注册类型和可选参数。')
            ident, type_id = item['id'], item['type']
            if ident in nodes or self.type_ids.get(ident, type_id) != type_id:
                raise ValueError(f'实例 ID 重复或属于其他节点类型：{ident}。')
            key = group_type(type_id)
            title = item.get('title', groups[key]['title'] if key else types[type_id].title)
            if not isinstance(title, str) or not title.strip() or len(title) > 128:
                raise ValueError('节点名称须为 1–128 个字符。')
            parameters = item.get('parameters', {})
            if key and parameters:
                raise ValueError('Group 参数在子图实例上设置。')
            if without_credentials(parameters) != parameters:
                raise ValueError('凭据应保存在本机服务商设置中。')
            nodes[ident] = dict(id=ident, type=type_id, title=title.strip(), parameters=parameters)
        for ident, point in layout.items():
            if (ident not in nodes or not isinstance(point, dict) or point.keys() != {'x', 'y'}
                    or any(type(value) not in (int, float) or not -100_000 <= value <= 100_000
                           for value in point.values())):
                raise ValueError('布局位置须使用现有实例 ID 及有限的 x、y 坐标。')
        edges = []
        ports = {'source', 'output', 'target', 'input'}
        for edge in connections:
            if (not isinstance(edge, dict) or not ports <= edge.keys() or edge.keys() - ports - {'feedback'}
                    or any(not is_slug(edge[key]) for key in ports) or type(edge.get('feedback', False)) is not bool):
                raise ValueError('连线须指定两端实例 ID、具名端口和可选的回流标志。')
            edges.append(dict(edge, feedback=edge.get('feedback', False)))
        result = dict(instances=list(nodes.values()), connections=edges, layout=layout)
        if groups:
            result['groups'] = groups
        return result

    def compile(self, graph, definitions):
        types = {ident: MetaNode.from_manifest(data) for ident, data in definitions.items()}
        nodes, instances = [], {}
        expanded, connections, groups = compile_groups(graph, types)
        for item in expanded:
            ident, type_id = item['id'], item['type']
            if ident in groups:
                group = groups[ident]
                definition = group['definition']
                nodes.append(definition)
                instances[ident] = dict(type=type_id, definition_id=ident, available=True,
                                        group={key: value for key, value in group.items() if key != 'definition'})
                continue
            definition = types[type_id]
            version = definition_version(definition)
            current = self.types.get(type_id)
            enabled = current is not None and (not self.plugins or self.plugins.type_enabled(type_id))
            available = enabled and definition_version(current) == version
            fields = {}
            if ident != definition.id:
                fields.update(panels=(), steps=(), panel_areas=(), workspace=None, retry_control=None,
                              reuse_workspace=None, snapshot=None, activity=None)
            node = replace(definition, id=ident, title=item['title'], **fields)
            nodes.append(node)
            instances[ident] = dict(type=type_id, definition_id=definition.id, type_version=version,
                                    available=available, parameters=item['parameters'])
            if 'parent_group' in item:
                instances[ident]['parent_group'] = item['parent_group']
        return NodeRegistry(nodes, connections=connections, instances=instances)

    def for_project(self, project):
        revision = self.current(project)
        if revision is None:
            return self.legacy
        metadata = self.read('workflow-graph', revision)['metadata']
        return self.compile(metadata['graph'], metadata['definitions'])

    def describe(self, data):
        project = data['project_id']
        with self.resources.lock:
            self.resources.project_record(project)
            active = self.current(project)
            revision = data.get('revision', active)
            if revision and 'template' not in data:
                record = self.read('workflow-graph', revision)
                meta = record['metadata']
                if meta['project_id'] != project:
                    raise ValueError('工作流版本不属于此项目。')
                return dict(id=revision, active=active, **meta)
            template = data.get('template', 'visual-novel')
            graph = self.normalize(self.built_in(template))
            return dict(id=None, active=active, project_id=project, template=template, graph=graph)

    def save(self, data):
        project = data['project_id']
        with self.resources.lock:
            self.resources.project_record(project)
            active = self.current(project)
            if data.get('base', '') != (active or ''):
                raise ValueError('项目工作流已更新，请刷新后再保存。')
            if sum(key in data for key in ('graph', 'template', 'template_id', 'revision')) != 1:
                raise ValueError('请选择图、内建模板或要恢复的项目图版本。')
            if 'revision' in data:
                target = data['revision']
                if not target:
                    raise ValueError('请选择要恢复的项目图版本。')
                metadata = self.describe(data)
                revision = active if target == active else self.revision(
                    project, metadata['graph'], metadata['definitions'], metadata['template'], active,
                    restored_from=target)
            else:
                source = data.get('template', 'visual-novel')
                previous = self.describe({'project_id': project}) if active else {}
                source_template = data.get('template_id')
                if source_template:
                    stored = self.read('workflow-template', source_template)['metadata']
                    graph, definitions = stored['graph'], stored['definitions']
                elif 'graph' in data:
                    origin = data.get('source_template')
                    snapshots = (self.read('workflow-template', origin)['metadata']['definitions'] if origin
                                 else previous.get('definitions', {}))
                    catalog = {**self.types, **{key: MetaNode.from_manifest(item) for key, item in snapshots.items()}}
                    graph = self.normalize(data['graph'], definitions=catalog)
                    definitions = self.definitions(graph, snapshots)
                else:
                    graph = self.normalize(self.built_in(source))
                    definitions = self.definitions(graph)
                self.compile(graph, definitions)
                if (graph == previous.get('graph') and definitions == previous.get('definitions')
                        and (source_template == previous.get('template') or 'graph' in data
                             or ('template' in data and source == previous.get('template_name')))):
                    return previous
                selected_types = {item['id']: item['type'] for item in members(graph)}
                ancestor = previous
                while ancestor:
                    if any(item['id'] in selected_types and selected_types[item['id']] != item['type']
                           for item in members(ancestor['graph'])):
                        raise ValueError('历史中的节点实例 ID 须沿用原有类型。')
                    parent = ancestor.get('previous')
                    ancestor = self.read('workflow-graph', parent)['metadata'] if parent else None
                if source_template or ('graph' in data and data.get('source_template')):
                    template = source_template or data['source_template']
                elif 'graph' in data and active:
                    template = previous['template']
                else:
                    template = self.template(source)
                revision = self.revision(project, graph, definitions, template, active)
            if revision != active:
                self.resources._save(dict(kind='workflow-head', id=project, label='当前工作流',
                                          metadata={'project_id': project, 'revision': revision},
                                          schema_version=1, updated_at=utc_now(),
                                          links=[*self.resources.ownership(project),
                                                 ('current_graph', 'workflow-graph', revision)]))
            return self.describe({'project_id': project})

    def save_template(self, name, graph, definitions):
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise ValueError('模板名称须为 1–128 字。')
        name = name.strip()
        dependencies = sorted({type_id.split(':', 1)[0] for type_id in definitions} - {'prisma'})
        metadata = dict(name=name, graph=graph, definitions=definitions, plugins=dependencies)
        ident = self.record('workflow-template', name, metadata, [])
        return dict(id=ident, **metadata)

    def template(self, name):
        graph = self.normalize(self.built_in(name))
        return self.save_template(name, graph, self.definitions(graph))['id']

    def revision(self, project, graph, definitions, template, previous, *, restored_from=None):
        title = self.read('workflow-template', template)['metadata']['name']
        links = [*self.resources.ownership(project), ('from_template', 'workflow-template', template)]
        if previous:
            links.append(('previous_graph', 'workflow-graph', previous))
        metadata = dict(project_id=project, graph=graph, template=template, template_name=title,
                        previous=previous, definitions=definitions)
        if restored_from:
            metadata['restored_from'] = restored_from
            links.append(('restored_graph', 'workflow-graph', restored_from))
        return self.record('workflow-graph', title, metadata, links)

    def pin(self, project):
        """Record the implicit legacy graph for a run without freezing plugin selection."""
        if revision := self.current(project):
            return revision
        template = self.template('visual-novel')
        metadata = self.read('workflow-template', template)['metadata']
        return self.revision(project, metadata['graph'], metadata['definitions'], template, None)
