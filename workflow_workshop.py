"""Validate, package, and exchange the same graph used by the runtime."""

from pipeline_nodes import MetaNode, definition_version, is_slug
from workflow_groups import group_type


FORMAT = 'prisma-workflow-template'


class Workshop:
    def __init__(self, graphs):
        self.graphs = graphs
        self.resources = graphs.resources

    def _base(self, data):
        if data.get('template_id'):
            return self.graphs.read('workflow-template', data['template_id'])['metadata']['definitions']
        if data.get('project_id'):
            return self.graphs.describe({'project_id': data['project_id']}).get('definitions', {})
        return {}

    def validate(self, data):
        with self.resources.lock:
            return self._validate(data)

    def _validate(self, data):
        supplied = self._base(data)
        # Include all registered types for adding nodes and retain saved signatures.
        catalog = {**self.graphs.types, **{key: MetaNode.from_manifest(item) for key, item in supplied.items()}}
        graph = self.graphs.normalize(data.get('graph', {'instances': [], 'connections': []}), definitions=catalog)
        snapshots = self.graphs.definitions(graph, supplied)
        registry = self.graphs.compile(graph, snapshots)
        types = []
        for key, definition in catalog.items():
            ports = [dict(id=port.id, type=port.type, required=port.required) for port in definition.input_ports]
            ports.extend({'id': f'feedback-{dep.source}' if dep.feedback else dep.source,
                          'type': None, 'required': not dep.feedback} for dep in definition.depends_on)
            installed = self.graphs.types.get(key)
            enabled = installed is not None and (not self.graphs.plugins or self.graphs.plugins.type_enabled(key))
            types.append({'type': key, 'title': definition.title, 'inputs': ports, 'outputs': dict(definition.method.returns),
                          'available': enabled and definition_version(definition) == definition_version(installed)})
        return {'graph': graph, 'definitions': snapshots, 'types': types, 'roadmap': registry.roadmap,
                'missing': [item['id'] for item in registry.roadmap['nodes'] if item.get('available') is False]}

    def save_template(self, data):
        with self.resources.lock:
            result = self._validate(data)
            return self.graphs.save_template(data.get('name'), result['graph'], result['definitions'])

    def list_templates(self, data=None):
        rows = self.resources.library.list(kind='workflow-template', limit=100)['items']
        return {'items': [{'id': row['id'], 'name': row['label'], 'updated': row['updated']} for row in rows]}

    def export_template(self, data):
        record = self.graphs.read('workflow-template', data['id'])
        meta = record['metadata']
        return {'format': FORMAT, 'version': 1, **{key: meta[key] for key in ('name', 'graph', 'definitions')}}

    def import_template(self, data):
        template = data.get('template')
        if (not isinstance(template, dict) or template.keys() != {'format', 'version', 'name', 'graph', 'definitions'}
                or template['format'] != FORMAT or type(template['version']) is not int or template['version'] != 1
                or not isinstance(template['definitions'], dict) or len(template['definitions']) > 500):
            raise ValueError('请选择 Prisma 工作流模板 JSON。')
        with self.resources.lock:
            snapshots = template['definitions']
            for key in snapshots:
                if len(key.split(':')) != 2 or not all(is_slug(part) for part in key.split(':')) or group_type(key):
                    raise ValueError('模板中的节点类型须使用命名空间。')
            catalog = {key: MetaNode.from_manifest(item) for key, item in snapshots.items()}
            if any(key.split(':', 1)[1] != definition.id for key, definition in catalog.items()):
                raise ValueError('模板中的类型 ID 与节点定义不一致。')
            graph = self.graphs.normalize(template['graph'], definitions=catalog)
            supplied = self.graphs.definitions(graph, snapshots)
            self.graphs.compile(graph, supplied)
            return self.graphs.save_template(template['name'], graph, supplied)

    def pack(self, data):
        with self.resources.lock:
            result = self._validate(data)
            graph = result['graph']
            group_id, requested = data.get('id'), data.get('nodes')
            definitions = {item['id']: item for item in graph['instances']}
            if (not is_slug(group_id) or group_id in definitions or group_id in graph.get('groups', {})
                    or not isinstance(requested, list) or not requested
                    or any(not is_slug(node) or node not in definitions or group_type(definitions[node]['type'])
                           for node in requested)):
                raise ValueError('请选择普通节点并填写一个未使用的 Group ID。')
            selected = set(requested)
            inner, outer, inputs, outputs = [], [], {}, {}
            input_ports, output_ports = {}, {}

            def public_port(targets, mapping, endpoint, prefix):
                if endpoint not in mapping:
                    name = f'{prefix}-{len(mapping) + 1}'
                    mapping[endpoint] = name
                    targets[name] = [{'node': endpoint[0], 'input': endpoint[1]}] if prefix == 'in' else {
                        'node': endpoint[0], 'output': endpoint[1]}
                return mapping[endpoint]

            for edge in graph['connections']:
                source, target = edge['source'] in selected, edge['target'] in selected
                if source and target:
                    inner.append(edge)
                    continue
                replaced = dict(edge)
                if source:
                    name = public_port(outputs, output_ports, (edge['source'], edge['output']), 'out')
                    replaced.update(source=group_id, output=name)
                if target:
                    name = public_port(inputs, input_ports, (edge['target'], edge['input']), 'in')
                    replaced.update(target=group_id, input=name)
                if replaced not in outer:
                    outer.append(replaced)
            if not outputs:
                producers = {edge['source'] for edge in inner if not edge.get('feedback')}
                roadmap = {item['id']: item for item in result['roadmap']['nodes']}
                for node in (item['id'] for item in graph['instances'] if item['id'] in selected - producers):
                    for port in roadmap[node]['method']['returns']:
                        public_port(outputs, output_ports, (node, port), 'out')
            position = {node: point for node, point in graph['layout'].items() if node in selected}
            layout = {node: point for node, point in graph['layout'].items() if node not in selected}
            if position:
                layout[group_id] = {axis: min(point[axis] for point in position.values()) for axis in ('x', 'y')}
            subgraph = dict(instances=[item for item in graph['instances'] if item['id'] in selected],
                            connections=inner, layout=position)
            group = dict(title=data.get('title', group_id), graph=subgraph, inputs=inputs, outputs=outputs,
                         review=data.get('review', 'internal'))
            instances = [item for item in graph['instances'] if item['id'] not in selected]
            instances.append(dict(id=group_id, type=f'group:{group_id}'))
            return self._validate(dict(data, graph=dict(instances=instances, connections=outer,
                                       layout=layout, groups={**graph.get('groups', {}), group_id: group})))
