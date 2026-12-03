"""Compile public Group ports into scoped workflow instances."""

from collections import defaultdict

from pipeline_nodes import MetaNode, NodeInput, NodeMethod, is_slug


def group_type(type_id):
    return type_id.removeprefix('group:') if type_id.startswith('group:') else None


def scoped(parent, member):
    return f'{parent}--{member}'


def members(graph):
    groups = graph.get('groups', {})
    for item in graph['instances']:
        yield item
        if key := group_type(item['type']):
            for child in groups[key]['graph']['instances']:
                yield dict(child, id=scoped(item['id'], child['id']), parent_group=item['id'])


def _port(node, name):
    result = next((port for port in node.input_ports if port.id == name), None)
    if result:
        return result
    for dep in node.depends_on:
        ident = f'feedback-{dep.source}' if dep.feedback else dep.source
        if ident == name:
            return NodeInput(ident, (dep.source,), required=not dep.feedback)
    raise ValueError(f'输入口不存在：{node.id}.{name}。')


def normalize_group(data, normalize):
    if not isinstance(data, dict) or data.keys() - {'title', 'graph', 'inputs', 'outputs', 'review'}:
        raise ValueError('Group 须声明名称、子图和公开端口。')
    title, review = data.get('title'), data.get('review', 'internal')
    if (not isinstance(title, str) or not title.strip() or len(title) > 128
            or review not in ('internal', 'group')):
        raise ValueError('Group 须填写名称，审核方式可选内部审核或整组审核。')
    graph = normalize(data.get('graph'), allow_groups=False)
    if not graph['instances'] or len(graph['instances']) > 50:
        raise ValueError('一个 Group 须包含 1–50 个直接子节点。')
    ids = {item['id'] for item in graph['instances']}
    inputs, outputs = data.get('inputs', {}), data.get('outputs')
    if (not isinstance(inputs, dict) or not isinstance(outputs, dict) or not outputs
            or not all(is_slug(key) for key in (*inputs, *outputs))):
        raise ValueError('Group 须声明至少一个具名输出。')
    seen = set()
    for targets in inputs.values():
        if not isinstance(targets, list) or not targets:
            raise ValueError('公开输入须映射到至少一个内部输入口。')
        for item in targets:
            if (not isinstance(item, dict) or item.keys() != {'node', 'input'} or not is_slug(item['node'])
                    or item['node'] not in ids or not is_slug(item['input'])):
                raise ValueError('公开输入须指向子图中的实例和具名输入。')
            target = (item['node'], item['input'])
            if target in seen:
                raise ValueError('同一个内部输入只能由一个公开输入映射。')
            seen.add(target)
    for item in outputs.values():
        if (not isinstance(item, dict) or item.keys() != {'node', 'output'} or not is_slug(item['node'])
                or item['node'] not in ids or not is_slug(item['output'])):
            raise ValueError('公开输出须指向子图中的实例和具名输出。')
    return dict(title=title.strip(), graph=graph, inputs=inputs, outputs=outputs, review=review)


def group_contract(data, types):
    nodes = {item['id']: types[item['type']] for item in data['graph']['instances']}
    inputs = []
    for name, targets in data['inputs'].items():
        ports = [_port(nodes[target['node']], target['input']) for target in targets]
        kinds = {port.type for port in ports if port.type}
        if len(kinds) > 1:
            raise ValueError(f'公开输入 {name} 映射到了不兼容的输入类型。')
        inputs.append(NodeInput(name, ('group-input',), title=name,
                                required=any(port.required for port in ports), type=next(iter(kinds), None)))
    outputs = []
    for name, source in data['outputs'].items():
        kind = dict(nodes[source['node']].method.returns).get(source['output'])
        if kind is None:
            raise ValueError(f'公开输出 {name} 指向不存在的端口。')
        outputs.append((name, kind))
    return tuple(inputs), tuple(outputs)


def compile_groups(graph, types):
    declarations = graph.get('groups', {})
    contracts = {key: group_contract(data, types) for key, data in declarations.items()}
    instances = {}
    connections = list(graph['connections'])
    incoming = defaultdict(list)
    for edge in graph['connections']:
        incoming[edge['target']].append(edge)
    expanded = list(members(graph))
    for item in graph['instances']:
        key = group_type(item['type'])
        if key is None:
            continue
        group_id, group = item['id'], declarations[key]
        ports, outputs = contracts[key]
        instances[group_id] = {
            'definition': MetaNode(id=group_id, title=item['title'], input='通过的公开输入',
                                   output='子图审核后发布的公开输出', input_ports=ports,
                                   method=NodeMethod(returns=outputs), reuse=()),
            'review': group['review'],
            'members': [scoped(group_id, child['id']) for child in group['graph']['instances']],
            'inputs': {name: [dict(target, node=scoped(group_id, target['node'])) for target in targets]
                       for name, targets in group['inputs'].items()},
            'outputs': {name: dict(source, node=scoped(group_id, source['node']))
                        for name, source in group['outputs'].items()},
        }
        connections.extend(dict(edge, source=scoped(group_id, edge['source']), target=scoped(group_id, edge['target']))
                           for edge in group['graph']['connections'])
        for edge in incoming[group_id]:
            for target in instances[group_id]['inputs'].get(edge['input'], []):
                connections.append(dict(edge, target=target['node'], input=target['input']))
    if len(expanded) > 500 or len(connections) > 4000:
        raise ValueError('展开 Group 后的项目图最多支持 500 个节点和 4000 条连线。')
    return expanded, connections, instances
