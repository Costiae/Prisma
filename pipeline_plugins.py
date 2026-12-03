"""Workspace plugin configuration for declarative MetaNode manifests."""

import json

from image_jobs import write_json
from pipeline_nodes import BUILTIN_NODES, LOCAL_IMAGE_MANIFEST, NodeRegistry, read_manifest_details
from plugins.local_image import LocalImagePaths, PATH_DEFAULTS, PATH_FIELDS


class PluginManager:
    def __init__(self, resources, manifests=()):
        self.lock = resources.lock
        self.workspace = resources.home
        self.settings = self.workspace / 'node-plugins.json'
        self.base_nodes = list(BUILTIN_NODES)
        self.plugins = {}
        for path in (LOCAL_IMAGE_MANIFEST, *manifests):
            nodes, plugin = read_manifest_details(path)
            if plugin is None:
                self.base_nodes.extend(nodes)
                continue
            if plugin['id'] in self.plugins or not nodes:
                raise ValueError(f'插件 ID 重复或无节点：{plugin["id"]}。')
            self.plugins[plugin['id']] = (plugin, nodes)
        self.available_registry = self._registry(set(self.plugins))
        stored = {'enabled': [], 'removed': []}
        if self.settings.is_file():
            stored = json.loads(self.settings.read_text(encoding='utf-8'))
            if isinstance(stored, list):
                stored = {'enabled': stored, 'removed': []}
        if (not isinstance(stored, dict) or stored.keys() != {'enabled', 'removed'} or any(
                not isinstance(ids, list) or any(not isinstance(item, str) for item in ids) for ids in stored.values())):
            raise ValueError('插件状态须记录已启用和已移除的 ID 列表。')
        self.removed = set(stored['removed'])
        self.enabled = set(stored['enabled']) - self.removed
        self.registry = self._registry(self.enabled)

    def _registry(self, enabled):
        active = list(self.base_nodes)
        inactive = []
        for ident, (_, nodes) in self.plugins.items():
            if ident in enabled:
                active.extend(nodes)
            else:
                inactive.extend(node.id for node in nodes)
        return NodeRegistry(active, inactive=inactive)

    def list(self, data=None):
        with self.lock:
            return {'plugins': [{**plugin, 'enabled': ident in self.enabled,
                                 'nodes': [{'id': node.id, 'title': node.title} for node in nodes]}
                                for ident, (plugin, nodes) in self.plugins.items() if ident not in self.removed],
                    'removed': [plugin for ident, (plugin, _) in self.plugins.items() if ident in self.removed],
                    'nodes': [{'id': node.id, 'title': node.title} for node in self.registry.nodes.values()]}

    def _require(self, ident, *, removed_ok=False):
        if not isinstance(ident, str) or ident not in self.plugins or (not removed_ok and ident in self.removed):
            raise ValueError('请选择已注册的工作区插件。')
        return ident

    def _save(self, enabled, removed):
        if enabled != self.enabled or removed != self.removed:
            registry = self._registry(enabled)
            write_json(self.settings, {'enabled': sorted(enabled), 'removed': sorted(removed)})
            self.enabled, self.removed, self.registry = enabled, removed, registry
        return self.list()

    def set_enabled(self, data):
        enabled = data.get('enabled')
        if type(enabled) is not bool:
            raise ValueError('插件启用状态须为布尔值。')
        with self.lock:
            ident = self._require(data.get('id'))
            selected = self.enabled | {ident} if enabled else self.enabled - {ident}
            return self._save(selected, self.removed)

    def remove(self, data):
        with self.lock:
            ident = self._require(data.get('id'), removed_ok=True)
            return self._save(self.enabled - {ident}, self.removed | {ident})

    def restore(self, data):
        with self.lock:
            ident = self._require(data.get('id'), removed_ok=True)
            return self._save(self.enabled, self.removed - {ident})

    def get_settings(self, data):
        with self.lock:
            ident = self._require(data.get('id'))
            if ident != 'local-image':
                return {'id': ident, 'fields': [], 'values': {}}
            stored = LocalImagePaths.read_settings(self.workspace)
            return {'id': ident, 'fields': list(PATH_FIELDS), 'values': {**PATH_DEFAULTS, **stored}}

    def save_settings(self, data):
        with self.lock:
            ident = self._require(data.get('id'))
            if ident != 'local-image' or not isinstance(data.get('values'), dict):
                raise ValueError('此插件需要有效的路径设置。')
            settings = dict(data['values'])
            for key, value in settings.items():
                if isinstance(value, str):
                    settings[key] = value.strip()
            settings = {key: value for key, value in settings.items() if value != '' or key not in PATH_FIELDS}
            LocalImagePaths.resolve_settings(self.workspace, settings)
            path = self.workspace / 'local-image.json'
            if settings != LocalImagePaths.read_settings(self.workspace):
                write_json(path, settings)
            return {**self.get_settings(data), 'restart_required': True}
