"""Execute a node instance and persist the inputs and result of each invocation."""

import secrets

from image_jobs import JOB_ID
from pipeline_nodes import definition_version
from workflow_graph import utc_now, without_credentials


JOURNALED_OPERATIONS = {'scenario_draft', 'scenario_production_generate', 'speech_generate', 'production_voice_take'}


class WorkflowRuntime:
    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.resources = pipeline.resources

    def recover_interrupted(self):
        with self.resources.lock:
            directory = self.resources.record_directory('workflow-run')
            for path in directory.glob('*.json'):
                try:
                    record = self.pipeline.graphs.read('workflow-run', path.stem)
                    metadata = record['metadata']
                except (OSError, ValueError, KeyError):
                    continue
                if metadata['state'] == 'running':
                    self.resources._save(dict(record, metadata=dict(
                        metadata, state='interrupted', finished_at=utc_now())))

    def read(self, data):
        project = data['project_id']
        self.resources.project_record(project)
        record = self.pipeline.graphs.read('workflow-run', data['run_id'])
        if record['metadata']['project_id'] != project:
            raise ValueError('工作流运行不属于此项目。')
        return dict(id=record['id'], **record['metadata'])

    def run(self, data, invoke, select_inputs, executor_identity):
        project = data['project_id']
        with self.resources.lock:
            self.resources.project_record(project)
            registry = self.pipeline.registry_for(project)
            node = registry.nodes[registry.require_id(data.get('node'))]
            info = registry.instances.get(node.id, {})
            operation = data.get('operation') or node.method.operation
            if operation not in node.method.operations or operation in ('pipeline_run', 'pipeline_action'):
                raise ValueError('此节点没有该运行方法。手动成果通过节点审核提交。')
            supplied = data.get('arguments', {})
            if not isinstance(supplied, dict):
                raise ValueError('方法参数须为对象。')
            defaults = info.get('parameters', {}) if operation == node.method.operation else {}
            arguments = {**defaults, **supplied}
            input_sources = select_inputs(registry, node.id, operation, arguments, data.get('input_sources'))
            request = dict(data, input_sources=input_sources or {})
            resolution = self.pipeline.require_ready(request)
            binding_options = {port['id']: port['selected'] for port in resolution['ports'] if port['selected']}
            heads = self.pipeline._heads(project)
            if operation == node.method.operation:
                for arg, port, kind, field in node.method.bindings:
                    if arg in arguments or port not in resolution['bindings']:
                        continue
                    source = resolution['bindings'][port]
                    entry = self.pipeline._entry(project, source['version'])
                    if kind is None:
                        values = entry.get('output_values', {})
                        if source['output'] in values:
                            arguments[arg] = values[source['output']]
                        continue
                    references = self.pipeline._output(registry, source['source'], entry, source['output'])
                    ref = next((ref for ref in references if ref['kind'] == kind), None)
                    if ref:
                        metadata = self.resources.library.get(kind, ref['id'])['metadata']
                        if field in metadata:
                            arguments[arg] = metadata[field]
            provider_run = None
            if operation in JOURNALED_OPERATIONS:
                provider_run = arguments.setdefault('run_id', secrets.token_hex(16))
            version = info.get('type_version') or definition_version(node)
            active_graph = self.pipeline.graphs.current(project)
            graph = self.pipeline.graphs.pin(project)
            run_id = secrets.token_hex(8)
            started = utc_now()
            metadata = dict(project_id=project, graph_revision=graph, instance=node.id,
                            node_type=info.get('type') or self.pipeline.graphs.type_ids[node.id],
                            definition_version=version, operation=operation,
                            primary=operation == node.method.operation, executor=executor_identity(operation),
                            arguments=without_credentials(arguments), defaults=defaults,
                            input_bindings=resolution['bindings'],
                            input_sources=binding_options, base=heads.get(node.id, ''),
                            state='running', started_at=started)
            if isinstance(provider_run, str):
                metadata['provider_run_id'] = provider_run
            links = [*self.resources.ownership(project), ('in_workflow_graph', 'workflow-graph', graph)]
            links.extend(('from_node_version', self.pipeline._version_kind(ident), ident)
                         for ident in resolution['received'].values())
            record = dict(kind='workflow-run', schema_version=1, id=run_id, label=node.title,
                          created_at=started, metadata=metadata, links=links)
            self.resources._save(record)

        try:
            result = invoke(operation, project, arguments, node.id, binding_options,
                            resolution['bindings'], active_graph)
        except Exception:
            with self.resources.lock:
                self.resources._save(dict(record, metadata=dict(metadata, state='failed', finished_at=utc_now())))
            raise
        response, blocks = result if isinstance(result, tuple) else (result, None)
        result_fields = response if isinstance(response, dict) else {'result': response}
        with self.resources.lock:
            metadata = dict(metadata, state='completed', finished_at=utc_now(),
                            result=without_credentials(result_fields))
            job_id = result_fields.get('id')
            if (isinstance(job_id, str) and JOB_ID.fullmatch(job_id) and result_fields.get('state') in
                    ('queued', 'running', 'cancelling', 'done', 'failed', 'cancelled', 'interrupted')):
                metadata['job_id'] = job_id
                links = [*links, ('produced_job', 'job', job_id)]
            self.resources._save(dict(record, metadata=metadata, links=links))
        response = dict(result_fields, workflow_run_id=run_id)
        response.setdefault('run_id', run_id)
        return (response, blocks) if blocks is not None else response
