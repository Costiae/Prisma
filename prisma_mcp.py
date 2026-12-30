"""Prisma tools on the same loopback service as the WebUI."""

import base64
from hashlib import sha256
import inspect as python_inspect
import json
from pathlib import Path
import re
import secrets
import tempfile
from urllib.parse import quote

from image_toolkit import IMAGE_TYPES, ONLINE_SIZES, SAMPLERS
from image_library import KINDS
from lora_export import save_export
from pipeline_plugins import PluginManager
from pipeline_workflow import PipelineWorkflow
from plugins.local_portrait import LocalPortrait, NODE as LOCAL_PORTRAIT
from plugins.portrait_workflow import PortraitWorkflow
from prisma_toolkit.edition import DEFAULT_SPEC, TARGETS, run_edition
from prisma_toolkit.workspace import Work, child
from prisma_workflow import StudioWorkflow, inspect, make_archive
from production_media import ProductionMedia
from production_images import ProductionImages
from scenario_production import ScenarioProduction
from provider_model_info import TEST_OPERATIONS
from script_editor import ScriptEditor
from script_story import inspect_story
from renpy_sdk import RenpySDK
from workflow_runtime import WorkflowRuntime
from workflow_workshop import Workshop
from workflow_usage import WorkflowUsage


VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')


def schema(kind, **fields):
    return {'type': kind, **fields}


TEXT = schema('string')
INT = schema('integer')
BOOL = schema('boolean')
OBJECT = schema('object')
JOB = schema('string', pattern='^[0-9a-f]{16}$')


def row(properties, required, *, extra=False):
    return schema('object', properties=properties, required=list(required), additionalProperties=extra)


PROJECT_CONFIG = schema('object', additionalProperties=True)


def enum(*options):
    return schema('string', enum=options)


DATASET_ITEM = row({'name': TEXT, 'caption': TEXT, 'data': schema('string', description='Optional base64 image. Otherwise read from source.')}, ('name',))
IMAGE_ASSET = row({'job_id': JOB, 'name': TEXT}, ('job_id', 'name'))
SCENARIO = {'type': ['object', 'string'], 'description':
            'Scenario JSON v1: {version:1, chapters:[{id:"1", title, scenes:[{id:"1:1", lines:[{id, speaker, text}]}]}]}. '
            'Use null for a narrator; preserve line IDs on edits. Legacy Markdown text is accepted for import.'}
SCRIPT_INPUT = {'scenario': SCENARIO, 'cues': {'type': ['object', 'string']}, 'font': TEXT,
                    'asset_ids': schema('object', additionalProperties=TEXT), 'project_id': JOB,
                'config': PROJECT_CONFIG, 'project_title': TEXT}


def rpc_error(ident, code, message):
    return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}


def image_input_sources(registry, node, mode, sources):
    if sources is not None and not isinstance(sources, dict):
        raise ValueError('输入来源须为对象。')
    selected = dict(sources or {})
    if mode is None:
        return selected
    if mode not in ('online', 'local'):
        raise ValueError('图像生成方式无效。')
    port = next((port for port in registry.describe_ports(node) if port['id'] == 'model'), None)
    options = port['options'] if port else {}
    candidates = [option for option, edge in options.items()
                  if (registry.instances.get(edge['source'], {}).get('definition_id', edge['source']) == 'models')
                  == (mode == 'local')]
    if not candidates:
        raise ValueError('此节点没有该图像生成方式对应的模型输入。')
    if 'model' in selected and selected['model'] not in candidates:
        raise ValueError('图像生成方式与所选模型输入来源不同。')
    if len(candidates) == 1:
        selected.setdefault('model', candidates[0])
    elif 'model' not in selected:
        raise ValueError('有多个符合的模型输入，请选择来源。')
    return selected


class PrismaMCP:
    def __init__(self, images, base_url, *, node_manifests=()):
        self.images = images
        self.workflow = StudioWorkflow(images.resources)
        self.plugins = PluginManager(images.resources, node_manifests)
        self.pipeline = PipelineWorkflow(images.resources, images.jobs, plugins=self.plugins)
        self.runtime = WorkflowRuntime(self.pipeline)
        self.workshop = Workshop(self.pipeline.graphs)
        self.usage = WorkflowUsage(self.pipeline)
        self.portraits = LocalPortrait(images, self.pipeline)
        self.portrait_workflow = PortraitWorkflow(images, self.pipeline)
        self.script_editor = ScriptEditor(images.resources, self.pipeline)
        self.production = ScenarioProduction(self.workflow, self.script_editor, images.resources)
        self.media = ProductionMedia(images, self.pipeline, self.workflow)
        self.production_images = ProductionImages(self.media, self.portrait_workflow.comfy)
        self.context_methods = {
            'production_portrait_master': self.production_images.master,
            'production_portrait_submit': self.production_images.submit,
            'production_portrait_review': self.production_images.review,
            'production_portrait_compare': self.production_images.compare,
            'production_cg_take': self.production_images.cg,
            'production_cg_submit': self.production_images.cg_submit,
            'production_voice_profile': self.media.voice_profile,
            'production_voice_take': self.media.voice_take,
            'production_audio_take': self.media.audio_take,
            'production_bind_asset': self.media.bind,
            'scenario_chapter_brief': self.production.chapter_brief,
            'portrait_workflow_prepare': self.portrait_workflow.prepare,
            'portrait_workflow_generate': self.portrait_workflow.generate,
            'portrait_workflow_select': self.portrait_workflow.select,
        }
        self.renpy_sdk = RenpySDK(self.script_editor, self.pipeline, images.jobs)
        self.base_url = base_url
        self.exports = images.home / 'exports'
        self.tools = {}
        tool = self.register
        tool('agent_run', 'Initialize Agent storage or start/finish a run in this project. '
             'Start returns isolated directories and environment for external tools.',
             self.agent_run, {'project_id': JOB, 'action': enum('init', 'start', 'finish'), 'run_id': JOB,
                              'inputs': schema('array', items=TEXT), 'failed': BOOL}, ('project_id', 'action'))
        tool('agent_edition', 'Check or build an edition. The portable target includes working assets, decisions, '
             'reviews and tools for a private handoff. Use pack for declared inputs only.',
             self.agent_edition, {'project_id': JOB, 'target': enum(*TARGETS), 'spec': TEXT, 'run_id': JOB,
                                  'voices': TEXT, 'summary': TEXT, 'next': TEXT},
             ('project_id',))
        tool('agent_inspect', 'Show storage use, runs, untracked files or a single Agent run manifest.',
             self.agent_inspect, {'project_id': JOB, 'mode': enum('status', 'runs', 'inspect'), 'run_id': JOB},
             ('project_id',), read_only=True)
        tool('agent_clean', 'Preview disposable Agent files. Only apply with an unchanged preview token.',
             self.agent_clean, {'project_id': JOB, 'apply': TEXT, 'intermediate': BOOL},
             ('project_id',), destructive=True)
        tool('scenario_production_outline', 'List source chapter ranges and accepted production parameters.',
             self.production.outline, {'project_id': JOB}, ('project_id',), read_only=True)
        tool('scenario_chapter_brief', 'Extract scene evidence or save edited summaries against an approved Scenario.',
             self.production.chapter_brief, {'project_id': JOB, 'chapter_id': TEXT, 'summaries': OBJECT},
             ('project_id',))
        tool('scenario_production_generate', 'Generate source-anchored staging, CG declarations and character roles for a chapter range.',
             self.production.generate, {'project_id': JOB, 'chapter_start': INT, 'chapter_count': INT,
                'parameters': OBJECT, 'model_override': OBJECT, 'run_id': TEXT, 'fresh': BOOL}, ('project_id',), open_world=True)
        tool('scenario_production_publish', 'Register project asset briefs and open the production draft in the existing Script IDE.',
             self.production.publish, {'project_id': JOB, 'id': TEXT, 'base': TEXT, 'style': OBJECT,
                 'replace_generated': BOOL}, ('project_id', 'id', 'base'))
        tool('scenario_production_review', 'Correct dialogue and names, set character roles, or replace the CG declarations in a plan.',
             self.production.review, {'project_id': JOB, 'id': TEXT, 'dialogue': OBJECT, 'aliases': OBJECT,
                 'staging_from': TEXT, 'character_roles': OBJECT, 'cg': schema('array', items=OBJECT)}, ('project_id','id'))
        tool('scenario_production_import', 'Import source-anchored editorial annotations as a reviewable production plan.',
             self.production.import_annotations, {'project_id': JOB, 'chapter_start': INT,
                 'annotations': schema('array', items=OBJECT)}, ('project_id','annotations'))
        tool('scenario_production_merge', 'Merge adjacent chapter plans from one original text revision.',
             self.production.merge, {'project_id': JOB, 'ids': schema('array', items=TEXT)}, ('project_id','ids'))
        tool('scenario_production_registry', 'Read project style, characters, scene or CG records. portraits_only lists eligible characters.',
             self.production.registry, {'project_id': JOB, 'kind': enum('work-style','character-design','scene-design','cg-design'),
                                        'portraits_only': BOOL},
             ('project_id','kind'), read_only=True)
        tool('scenario_production_defaults_save', 'Promote the actual parameters from a verified production plan.',
             self.production.save_defaults, {'project_id': JOB, 'id': TEXT}, ('project_id', 'id'))
        tool('scenario_draft', 'Turn raw script text into a Scenario JSON object with stable line IDs and original line references. For a project, use its global text LLM settings unless the Scenario task override is enabled.',
             self.workflow.draft, {'raw': TEXT, 'speakers': OBJECT, 'heading': TEXT, 'line_ids': BOOL,
                                   'previous': schema('object', description='Prior Scenario for matching lines in rules mode.'),
                                  'project_id': JOB, 'config': PROJECT_CONFIG,
                                  'mode': enum('rules', 'openai-compatible'), 'parameters': OBJECT,
                                  'run_id': TEXT,
                                  'model_override': row({'provider_id': TEXT, 'model': TEXT}, ('provider_id', 'model'))}, ('raw',))
        tool('llm_status', 'Read whether this device has a saved API key for the supplied API host without revealing the secret.',
             self.workflow.llm_status, {'base_url': TEXT}, ('base_url',), read_only=True)
        tool('llm_credential', 'Save, clear, or check a machine-local API key. The secret is stored outside project data and never returned.',
             self.workflow.llm_credential, {'base_url': TEXT, 'action': enum('status', 'save', 'clear'), 'api_key': TEXT},
             ('base_url', 'action'))
        tool('llm_models', 'Fetch model IDs and metadata from an OpenAI-compatible API using credentials saved in the local Prisma database.',
             self.workflow.llm_api, {'base_url': TEXT, 'action': enum('models')}, ('base_url',), read_only=True)
        tool('llm_test', 'Test model connectivity with a short chat completion using credentials saved in the local Prisma database.',
             self.workflow.llm_api, {'base_url': TEXT, 'model': TEXT, 'action': enum('test')},
             ('base_url', 'model'))
        tool('api_providers', 'List workspace API provider profiles without revealing credentials.',
             self.workflow.providers.list, {}, read_only=True)
        tool('api_provider_save', 'Create or update a workspace API provider profile and optional local credential.',
             self.provider_save, {'id': TEXT, 'name': TEXT, 'protocol': enum('openai', 'anthropic'),
                                  'kind': TEXT, 'base_url': TEXT, 'api_key': TEXT}, ('name', 'base_url'))
        tool('api_provider_delete', 'Delete a workspace API provider profile.', self.provider_delete,
             {'id': TEXT}, ('id',))
        tool('api_provider_models', 'Fetch model IDs and metadata for a saved API provider.',
             self.provider_models, {'id': TEXT}, ('id',), open_world=True)
        tool('api_provider_test', 'Check a saved provider connection through its non-generation /models endpoint.',
             self.workflow.providers.test, {'id': TEXT}, ('id',), read_only=True, open_world=True)
        tool('api_provider_model_save', 'Declare a model manually or correct the use and metadata of a fetched model.',
             self.provider_model_save, {'id': TEXT, 'model': TEXT, 'name': TEXT,
                 'kind': enum('text', 'image', 'audio', ''), 'metadata': OBJECT, 'capabilities': OBJECT,
                 'probe': enum('', *TEST_OPERATIONS), 'test_voice': TEXT}, ('id', 'model', 'kind'))
        tool('api_provider_model_test', 'Send one small real request to a declared model and save the result. Model tests can use account quota.',
             self.workflow.providers.test_model, {'id': TEXT, 'model': TEXT}, ('id', 'model'), open_world=True)
        tool('api_model_defaults_save', 'Save workspace text, image and audio defaults. Each value is a provider_id/model object or null.',
             self.workflow.providers.save_defaults, {'defaults': OBJECT}, ('defaults',))
        tool('speech_generate', 'Generate Japanese dialogue with an OpenAI compatible speech model and register the audio as a project asset.',
             self.workflow.speech, {'project_id': JOB, 'text': TEXT, 'voice': TEXT, 'speed': schema('number'),
                                  'line_id': TEXT, 'run_id': TEXT, 'model_override': row({'provider_id': TEXT, 'model': TEXT}, ('provider_id', 'model'))},
             ('project_id', 'text', 'voice'), open_world=True)
        tool('production_portrait_master', 'Register a selected PNG and approved character design as a portrait master.',
             self.production_images.master, {'project_id': JOB, 'character_id': TEXT, 'asset_id': TEXT, 'notes': TEXT},
             ('project_id', 'character_id'))
        portrait_edit = {'project_id': JOB, 'base_asset_id': TEXT, 'stage': enum('hires', 'face', 'expression'), 'variant': TEXT}
        tool('production_portrait_submit', 'Render a high-resolution or masked portrait candidate in local ComfyUI.',
             self.production_images.submit, {**portrait_edit, 'mask_asset_id': TEXT, 'prompt': TEXT, 'negative': TEXT,
                 'seed': INT, 'steps': INT, 'cfg': schema('number'), 'weight': schema('number'), 'denoise': schema('number'), 'replay_of': JOB},
             ('project_id', 'prompt'), open_world=True)
        tool('production_portrait_review', 'Register a generated or imported portrait variant with its approved source.',
             self.production_images.review, {**portrait_edit, 'asset_id': TEXT, 'job_id': JOB, 'filename': TEXT,
                 'notes': TEXT}, ('project_id',))
        tool('production_portrait_compare', 'Read canvas dimensions for an approved portrait source and a PNG candidate.',
             self.production_images.compare, {'project_id': JOB, 'base_asset_id': TEXT, 'asset_id': TEXT},
             ('project_id', 'asset_id'), read_only=True)
        cg_args = {'project_id': JOB, 'design_id': TEXT, 'portrait_asset_id': TEXT, 'background_asset_id': TEXT}
        tool('production_cg_submit', 'Start online event CG rendering from an approved Scenario and design prompt.',
             self.production_images.cg_submit, {**cg_args, 'prompt': TEXT, 'size': TEXT, 'quality': TEXT,
                 'model_override': OBJECT, 'replay_of': JOB}, ('project_id', 'design_id'), open_world=True)
        tool('production_cg_take', 'Register an event CG candidate against its approved Scenario and optional reference images.',
             self.production_images.cg, {**cg_args, 'asset_id': TEXT, 'job_id': JOB, 'filename': TEXT},
             ('project_id', 'design_id'))
        tool('production_voice_profile', 'Prepare a reusable voice for an approved character.',
             self.media.voice_profile, {'project_id': JOB, 'character_id': TEXT, 'voice': TEXT, 'engine': enum('provider', 'import'),
                 'speed': schema('number'), 'direction': TEXT, 'model_override': OBJECT, 'reference_asset': TEXT},
             ('project_id', 'character_id', 'voice'))
        tool('production_voice_take', 'Generate or register a take for an approved dialogue line with its approved voice.',
             self.media.voice_take, {'project_id': JOB, 'line_id': TEXT, 'profile_id': TEXT, 'text': TEXT,
                                     'asset_id': TEXT, 'run_id': TEXT}, ('project_id', 'line_id'), open_world=True)
        tool('production_audio_take', 'Generate or register BGM or a sound effect for a specific approved Scenario line.',
             self.media.audio_take, {'project_id': JOB, 'line_id': TEXT, 'engine': enum('import', 'elevenlabs'),
                 'asset_id': TEXT, 'name': TEXT, 'prompt': TEXT, 'seconds': schema('number'), 'loop': BOOL},
             ('project_id', 'line_id', 'name'), open_world=True)
        tool('production_media_options', 'Read the approved inputs, dialogue and owned media for a production workbench.',
             self.media.options, {'project_id': JOB, 'node': TEXT, 'input_sources': OBJECT, 'query': TEXT},
             ('project_id', 'node'), read_only=True)
        tool('production_bind_asset', 'Bind an approved project asset to a stable dialogue or narration line.',
             self.media.bind, {'project_id': JOB, 'line_id': TEXT, 'asset_id': TEXT,
                 'action': enum('background', 'show', 'music', 'sound', 'voice'), 'actor': TEXT, 'loop': BOOL,
                 'base_revision': TEXT}, ('project_id', 'line_id', 'asset_id', 'action'))
        tool('generation_log', 'Read Scenario or speech run history, request phases, token usage and optional failure evidence.',
             self.workflow.generation_log, {'project_id': JOB, 'node': enum('scenario', 'voice-assets'),
                                            'run_id': TEXT, 'request_id': TEXT, 'include_response': BOOL,
                                            'include_history': BOOL}, ('node',), read_only=True)
        tool('scenario_inspect', 'Return normalized Scenario JSON and list scenes, speakers, and stable text item IDs.', inspect,
             {'scenario': SCENARIO}, ('scenario',), read_only=True)
        tool('scenario_save', 'Register edited source, Scenario and cues without changing their content.',
             self.workflow.save_documents, {'raw': TEXT, 'scenario': SCENARIO, 'cues': {'type': ['object', 'string']},
                                            'project_id': JOB})
        tool('scenario_anchor', 'Add stable IDs to text items, convert cues to by_line_id, and register both revisions.',
             self.workflow.anchor, {'scenario': SCENARIO, 'cues': {'type': ['object', 'string']}, 'project_id': JOB}, ('scenario',))
        tool('scenario_asset_prompt', 'Register a background, sprite or CG prompt with the nearby Scenario lines for review.', self.workflow.asset_prompt,
             {'scenario': SCENARIO, 'scene': TEXT, 'kind': enum('background', 'sprite', 'cg'), 'line': INT,
              'brief': TEXT, 'trigger': TEXT, 'actor': TEXT, 'project_id': JOB, 'config': PROJECT_CONFIG},
             ('scenario', 'scene', 'kind'))
        tool('scenario_background_prompt', 'Prepare an image prompt from a project scene background design.',
             self.workflow.background_prompt, {'project_id': JOB, 'id': TEXT}, ('project_id', 'id'))
        tool('script_preview', 'Compile Ren’Py in memory with scene, dialogue and asset mappings.',
             self.workflow.preview_script, SCRIPT_INPUT, ('scenario',), read_only=True)
        tool('script_review', 'Inspect the linear stage timeline and stale voices. Supply project_id or scenario. '
             'Compare with before_revision or a full prior review. Use changes_only for a compact diff.',
             self.workflow.review_script, {**SCRIPT_INPUT, 'before_revision': TEXT, 'before': OBJECT,
                                           'changes_only': BOOL}, read_only=True)
        tool('script_bind', 'Insert or replace one cue on a specific line and return the regenerated Ren’Py script.',
             self.workflow.bind_script, {**SCRIPT_INPUT, 'scene': TEXT, 'index': INT, 'line_id': TEXT,
                                         'cue': OBJECT, 'replace': INT}, ('scenario', 'scene', 'index', 'cue'))
        tool('script_editor_open', 'Read the latest editable Ren’Py draft or a prior revision in this project.',
             self.script_editor.open, {'project_id': JOB, 'revision': TEXT}, ('project_id',), read_only=True)
        project_sources = {key: schema('object', additionalProperties=TEXT)
                           for key in ('files', 'managed_assets', 'project_assets')}
        tool('script_editor_save', 'Save a Ren’Py project revision. files maps game-relative paths to text, project_assets maps paths to asset IDs. Legacy text updates script.rpy.',
             self.script_editor.save, {'project_id': JOB, 'base': TEXT, 'text': TEXT, **project_sources},
             ('project_id', 'base'))
        tool('script_editor_check', 'Check the project manifest, managed assets, entry label and duplicate labels across files.',
             self.script_editor.check, {'project_id': JOB, **project_sources}, ('project_id', 'files'), read_only=True)
        tool('script_editor_starter', 'Create a minimal runnable Ren’Py game manifest in memory.',
             self.script_editor.starter, {}, read_only=True)
        tool('script_editor_story', 'Inspect the scene list, characters and static branches across Ren’Py project files.',
             self.script_editor.story, {'files': project_sources['files'], 'file': TEXT, 'scene': TEXT}, ('files',), read_only=True)
        tool('script_editor_screens', 'Read or compile the visual screen model into portable Ren’Py screen source.',
             self.script_editor.screens, {'text': TEXT, 'screens': OBJECT}, read_only=True)
        tool('script_editor_variables', 'Read or compile default variables for visual widgets and Ren’Py source.',
             self.script_editor.variables, {'text': TEXT, 'variables': OBJECT}, read_only=True)
        tool('script_editor_history', 'List saved revisions in a project, newest first. Pass next as cursor to continue.',
             self.script_editor.history, {'project_id': JOB, 'cursor': TEXT}, ('project_id',), read_only=True)
        tool('script_editor_diff', 'Compare saved files and assets against a revision or its predecessor. Pass file to read its patch.',
             self.script_editor.diff, {'project_id': JOB, 'revision': TEXT, 'base': TEXT, 'file': TEXT},
             ('project_id', 'revision'), read_only=True)
        tool('script_editor_merge', 'Three-way merge a draft against the current saved revision without writing. Resolve reported keys with draft or latest.',
             self.script_editor.merge, {'project_id': JOB, 'base': TEXT, 'expected_head': TEXT,
                                        'resolutions': schema('object', additionalProperties=enum('draft', 'latest')),
                                        **project_sources}, ('project_id', 'base', 'files'), read_only=True)
        tool('script_editor_variants', 'Read or serialize named Ren’Py release variants. Each variant may cut at a scene and exclude specified project paths.',
             self.script_editor.variants, {'text': TEXT, 'variants': OBJECT, 'project_id': JOB, 'revision': TEXT}, read_only=True)
        tool('renpy_sdk_status', 'Check the local Ren’Py SDK and available build targets or project signing configuration.',
             self.renpy_sdk.status, {'project_id': JOB}, read_only=True)
        tool('renpy_sdk_start', 'Run native lint, play, build, or translation generation for trusted Ren’Py source. Build takes package; translate takes language. Read status and logs with image_job.',
             self.renpy_sdk.start, {'project_id': JOB, 'revision': TEXT, 'mode': enum('lint', 'run', 'build', 'translate'),
                                   'package': enum('win', 'linux', 'mac', 'web'), 'language': TEXT, 'variant': TEXT, 'updates': BOOL},
             ('project_id', 'revision', 'mode'))
        tool('renpy_sdk_translations', 'Read translation source files from a completed SDK job for script_editor_save.',
             self.renpy_sdk.translations, {'project_id': JOB, 'job_id': JOB}, ('project_id', 'job_id'), read_only=True)
        tool('renpy_sdk_builds', 'List recent project builds and artifacts with their local download URLs.',
             self.sdk_builds, {'project_id': JOB}, ('project_id',), read_only=True)
        tool('script_editor_asset', 'Return a portable path and a Ren’Py snippet for a current approved asset.',
             self.script_editor.prepare_asset, {'project_id': JOB, 'asset_id': TEXT,
                'action': enum('path', 'background', 'portrait', 'music', 'sound', 'voice')},
             ('project_id', 'asset_id', 'action'), read_only=True)
        tool('script_editor_localized_asset', 'Return the Ren’Py language-specific override path for an asset within this project.',
             self.script_editor.localized_asset, {'project_id': JOB, 'asset_id': TEXT, 'path': TEXT, 'language': TEXT},
             ('project_id', 'asset_id', 'path', 'language'), read_only=True)
        tool('script_story_inspect', 'Read the label outline, characters, and editable rows of one scene in a Ren’Py script.',
             inspect_story, {'text': TEXT, 'scene': TEXT}, ('text',), read_only=True)
        tool('script_story_edit', 'Apply a scene or row edit to Ren’Py text, preserving source outside the edited row. Use files and file for cross-file targets.',
             self.script_editor.edit_story, {'text': TEXT, 'scene': TEXT, 'project_id': JOB, 'line': INT, 'row': OBJECT,
                                             'files': project_sources['files'], 'file': TEXT,
                                             'operation': enum('add_scene', 'add_character', 'insert', 'replace', 'delete', 'move_up', 'move_down')},
             ('scene', 'operation'))
        tool('image_catalog', 'List online readiness, local installation, reference sources, LoRAs, and recent jobs.',
             lambda data: images.catalog(data.get('project_id')), {'project_id': JOB}, read_only=True)
        tool('image_api_credential', 'Save, clear, or check the OpenAI image API key in the local Prisma database; never returns the key.',
             images.image_api_credential,
             {'action': enum('status', 'save', 'clear'), 'api_key': TEXT}, ('action',))
        tool('image_api_models', 'Fetch available image-generation model IDs and metadata from OpenAI /v1/models, then cache them locally.',
             images.image_api_models, {}, read_only=True)
        tool('image_api_test', 'Test OpenAI image API connectivity using the non-billable /v1/models endpoint.',
             lambda _data: images.image_api_models({'action': 'test'}), {}, read_only=True)
        tool('library_list', 'Search the workspace catalog by category, label, ID, path, or recorded options. Returns paginated records.',
             images.library_list, {'kind': enum(*KINDS), 'query': TEXT, 'limit': INT, 'offset': INT,
                                   'project_id': JOB, 'shared': BOOL}, read_only=True)
        tool('library_item', 'Read a catalog record with metadata and related records, including source jobs, models, datasets, LoRAs, and exports.',
             images.library_item, {'kind': enum(*KINDS), 'id': TEXT}, ('kind', 'id'), read_only=True)
        tool('library_refresh', 'Reconcile the SQLite catalog with existing Prisma task manifests, datasets, model files, and exports.',
             images.refresh_library, {})
        tool('project_save', 'Save a new project or a new revision. Updating a project requires the latest revision ID.',
             images.resources.save_project, {'id': JOB, 'revision': TEXT, 'title': TEXT, 'raw': TEXT,
                'scenario': SCENARIO, 'cues': OBJECT, 'assets': schema('object', additionalProperties=TEXT),
                'font': TEXT, 'heading': TEXT, 'speakers': OBJECT, 'config': PROJECT_CONFIG}, ('title',))
        tool('project_open', 'Load a project and its current or requested revision. Includes Scenario, cues and reusable asset IDs.',
             self.open_project, {'id': JOB, 'revision': TEXT}, ('id',), read_only=True)
        tool('project_history', 'List the current project revision and its previous versions.',
             images.resources.project_history, {'id': JOB}, ('id',), read_only=True)
        tool('project_undo', 'Restore the previous project revision by writing it as a new revision.',
             images.resources.undo_project, {'id': JOB}, ('id',))
        tool('project_restore', 'Restore a selected historical project revision by writing it as a new revision.',
             images.resources.restore_project_revision, {'id': JOB, 'revision': TEXT}, ('id', 'revision'))
        tool('project_list', 'List active projects or projects in the trash.',
             images.resources.list_projects, {'trash': BOOL, 'offset': INT}, read_only=True)
        tool('project_delete', 'Move the project to the trash. Its revisions and files are retained.',
             lambda data: images.resources.set_project_trash(data, trash=True), {'id': JOB}, ('id',), destructive=True)
        tool('project_restore_deleted', 'Restore a project from the trash with its revisions and files.',
             lambda data: images.resources.set_project_trash(data, trash=False), {'id': JOB}, ('id',))
        stage = {'project_id': JOB, 'node': TEXT}
        tool('plugin_list', 'List workspace node plugins, their enabled state, and active nodes.',
             self.plugins.list, {}, read_only=True)
        tool('plugin_set_enabled', 'Enable or disable a registered workspace node plugin and refresh the active graph.',
             self.plugins.set_enabled, {'id': TEXT, 'enabled': BOOL}, ('id', 'enabled'))
        tool('plugin_settings', 'Read the editable workspace settings for a registered plugin.',
             self.plugins.get_settings, {'id': TEXT}, ('id',), read_only=True)
        tool('plugin_save_settings', 'Save plugin settings. Local image runtime paths take effect after the service restarts.',
             self.plugins.save_settings, {'id': TEXT, 'values': OBJECT}, ('id', 'values'))
        tool('plugin_delete', 'Remove a plugin from this workspace and hide its nodes. Keep project results and installed files.',
             self.plugins.remove, {'id': TEXT}, ('id',), destructive=True)
        tool('plugin_restore', 'Restore a removed plugin to this workspace in the disabled state.',
             self.plugins.restore, {'id': TEXT}, ('id',))
        tool('image_preset_save', 'Save an immutable local generation preset. Omit project_id for a workspace-shared preset.',
             self.portraits.save_preset, {'name': TEXT, 'project_id': JOB, 'base_model': enum('sd1', 'sdxl', 'anima'),
                 'positive': TEXT, 'negative': TEXT, 'lora': TEXT, 'width': INT, 'height': INT, 'steps': INT,
                 'cfg': schema('number'), 'weight': schema('number'), 'sampler': enum(*SAMPLERS), 'source': TEXT}, ('name',))
        tool('image_portrait_options', 'List passed character inputs, local presets, and visible LoRAs for a project.',
             self.portraits.options, {'project_id': JOB}, ('project_id',), read_only=True)
        tool('image_portrait_prepare', 'Combine the passed character prompt and local style preset. Save the exact recipe for review.',
             self.portraits.prepare, {'project_id': JOB, 'character_id': TEXT, 'preset_id': TEXT,
                                      'seed': schema(['integer', 'null']), 'count': INT}, ('project_id', 'character_id', 'preset_id'))
        tool('image_portrait_generate', 'Queue a portrait using an immutable prepared prompt and its recorded settings.',
             self.portraits.generate, {'project_id': JOB, 'plan_id': TEXT}, ('project_id', 'plan_id'))
        tool('image_portrait_select', 'Register a portrait candidate as durable media for the parent node review.',
             self.portraits.select, {'project_id': JOB, 'job_id': JOB, 'name': TEXT}, ('project_id', 'job_id', 'name'))
        tool('portrait_workflow_prepare', 'Prepare a portrait plan from approved workflow port bindings.',
             self.portrait_workflow.prepare, {'project_id': JOB, 'character_id': TEXT, 'positive_style': TEXT,
                 'negative_style': TEXT, 'count': INT, 'seed': schema(['integer', 'null']), 'size': TEXT,
                 'quality': TEXT, 'width': INT, 'height': INT, 'steps': INT, 'cfg': schema('number'),
                 'weight': schema('number')}, ('project_id',))
        tool('portrait_workflow_generate', 'Generate portrait candidates from the approved plan bound to this workflow instance.',
             self.portrait_workflow.generate, {'project_id': JOB}, ('project_id',), open_world=True)
        tool('portrait_workflow_select', 'Register a selected candidate from the approved job bound to this workflow instance.',
             self.portrait_workflow.select, {'project_id': JOB, 'name': TEXT}, ('project_id',))
        tool('pipeline_group_next', 'Read the next action in a Group using the chosen public input sources.',
             self.pipeline.group_next, {**stage, 'input_sources': OBJECT}, ('project_id', 'node'), read_only=True)
        tool('pipeline_group_step', 'Advance one ready operation in a Group. Generated results still need review.',
             self.group_step, {**stage, 'input_sources': OBJECT, 'arguments': OBJECT}, ('project_id', 'node'), open_world=True)
        tool('pipeline_state', 'Read the project graph, current result versions, and node lifecycle states with received input versions and missing inputs.',
             self.pipeline.state, {'project_id': JOB}, ('project_id',), read_only=True)
        tool('pipeline_inputs', 'Read passed upstream versions and available scene background drafts separately.',
             self.pipeline.inputs, {**stage, 'input_sources': OBJECT}, ('project_id', 'node'), read_only=True)
        tool('pipeline_check', 'Check all required node input ports before executing a node. Optionally select an approved source per port.',
             self.pipeline.require_ready, {**stage, 'input_sources': OBJECT}, ('project_id', 'node'), read_only=True)
        tool('pipeline_describe', 'Read the node method, workflow parameter types, declared outputs and accepted tool arguments.',
             self.describe_node, stage, ('node',), read_only=True)
        tool('pipeline_run', 'Run the declared method of a project node once its inputs are ready. Results still require approval.',
             self.run_node, {**stage, 'operation': TEXT, 'arguments': OBJECT, 'input_sources': OBJECT},
             ('project_id', 'node'), open_world=True)
        tool('pipeline_graph', 'Read a project workflow or preview a built-in template.',
             self.pipeline.graphs.describe, {'project_id': JOB, 'template': enum('visual-novel', 'empty', 'portrait-review'),
                                              'revision': TEXT}, ('project_id',), read_only=True)
        tool('pipeline_graph_save', 'Save a project workflow graph, adopt a built-in template, or restore a prior graph revision.',
             self.pipeline.graphs.save, {'project_id': JOB, 'base': TEXT, 'graph': OBJECT,
                                        'template': enum('visual-novel', 'empty', 'portrait-review'), 'template_id': TEXT, 'source_template': TEXT, 'revision': TEXT}, ('project_id', 'base'))
        workshop = {'project_id': JOB, 'graph': OBJECT, 'template_id': TEXT}
        tool('pipeline_workshop_validate', 'Validate a draft with the runtime compiler and list node port signatures.',
             self.workshop.validate, workshop, read_only=True)
        tool('pipeline_group_pack', 'Encapsulate selected instances and map all boundary edges to public ports.',
             self.workshop.pack, {**workshop, 'id': TEXT, 'title': TEXT, 'review': enum('internal', 'group'),
                                  'nodes': schema('array', items=TEXT)}, ('graph', 'id', 'nodes'))
        tool('pipeline_template_save', 'Save a versioned template from a validated graph.',
             self.workshop.save_template, {**workshop, 'name': TEXT}, ('graph', 'name'))
        tool('pipeline_templates', 'List saved workflow templates.', self.workshop.list_templates, {}, read_only=True)
        tool('pipeline_template_export', 'Export a portable graph and node signatures.',
             self.workshop.export_template, {'id': TEXT}, ('id',), read_only=True)
        tool('pipeline_template_import', 'Import and validate a portable Prisma workflow template.',
             self.workshop.import_template, {'template': OBJECT}, ('template',))
        tool('pipeline_usage', 'Read reported provider usage, coarse estimates, cache hits, media units, and approved output references.',
             self.usage.read, {**stage, 'run_id': JOB}, ('project_id',), read_only=True)
        tool('pipeline_run_read', 'Read the locked inputs, parameters and result of a node instance run.',
             self.runtime.read, {'project_id': JOB, 'run_id': JOB}, ('project_id', 'run_id'), read_only=True)
        tool('pipeline_approved', 'List current approved project outputs and their resource IDs. Specify a node to read its full output notes. needs_review indicates changed upstream versions.',
             self.pipeline.approved, stage, ('project_id',), read_only=True)
        tool('pipeline_approved_assets', 'List approved project assets with type categories and every source node version.',
             self.pipeline.approved_assets, {'project_id': JOB}, ('project_id',), read_only=True)
        tool('pipeline_reusable', 'Find available project and shared artifacts that the node can reuse.',
             self.pipeline.reusable, {**stage, 'query': TEXT}, ('project_id', 'node'), read_only=True)
        tool('pipeline_action', 'Record a node result version, retry a node, or pass its current output to every direct downstream node. Node versions belong to a single project.',
             self.pipeline.decide, {**stage, 'decision': enum('retry', 'pass', 'withdraw'), 'base': TEXT,
                 'content': TEXT,
                 'references': schema('array', items=OBJECT), 'capture_project': BOOL,
                 'output': OBJECT, 'outputs': OBJECT, 'inputs': OBJECT, 'input_sources': OBJECT,
                 'input_bindings': OBJECT, 'run_id': JOB, 'graph_revision': TEXT}, ('project_id', 'node', 'decision', 'base'))
        tool('asset_import', 'Register media from base64, reuse an existing asset by library ID, or reuse a generated image.',
             images.import_workspace_asset, {'name': TEXT, 'data': TEXT, 'artifact': IMAGE_ASSET, 'library_id': TEXT,
                                              'project_id': JOB})
        tool('image_install', 'Download and validate missing local components. Inference installs the Windows Vulkan engine and SD 1.x base; training installs the CUDA or Apple MPS environment and selected SD 1.x or Animagine XL 4.0 anime SDXL base. On Apple Silicon, iris3b or anima installs MFlux and Apple MLX with the selected model snapshot for local LoRA training. Anima Base is anime-specific; its model and derivatives are limited to non-commercial use.',
             images.provision, {'target': enum('inference', 'training', 'upscale'), 'base_model': enum('sd1', 'sdxl', 'iris3b', 'anima'),
                                'project_id': JOB},
             ('target',), open_world=True)
        tool('dataset_source', 'List reference images and existing captions. Use source reference for the directory configured at startup.',
             self.dataset_source, {'source': TEXT}, ('source',), read_only=True)
        tool('dataset_image', 'Inspect a reference or saved training image for selection and captioning. Returns image content and its download URL.',
             self.dataset_image, {'source': TEXT, 'name': TEXT}, ('source', 'name'), read_only=True)
        tool('dataset_save', 'Save selected reference files and captions, or import PNG/JPEG/WebP as base64. Returns a new dataset ID and ZIP link.',
             self.save_dataset, {'name': TEXT, 'source': TEXT, 'trigger': TEXT, 'project_id': JOB,
                                 'items': schema('array', items=DATASET_ITEM, minItems=1, maxItems=150)},
             ('name', 'items'))
        tool('dataset_export', 'Export or reuse the dataset ZIP. Returns the manifest, local directory, and download URL.',
             self.dataset_export, {'id': JOB}, ('id',))
        tool('dataset_restore', 'Restore an exported dataset with the same ID, names and hashes. Supply its ZIP as base64 or omit data to read the extracted snapshot from the configured reference directory.',
             images.restore_dataset, {'data': TEXT, 'project_id': JOB})
        tool('lora_import', 'Import an existing safetensors LoRA as base64 (up to 45 MiB). Specify the matching base family.',
             images.import_lora, {'name': TEXT, 'data': TEXT, 'family': enum('sd1', 'sdxl', 'anima'), 'project_id': JOB}, ('name', 'data'))
        tool('lora_prepare', 'Select an existing LoRA for local generation and report whether its runtime is ready. Returns image_generate parameters.',
             images.prepare_lora, {'id': TEXT, 'project_id': JOB}, ('id',), read_only=True)
        tool('lora_export', 'Export selected LoRA IDs and their saved training datasets and records as a portable Prisma workspace ZIP. Base model dependencies are recorded in the manifest.',
             self.lora_export, {'loras': schema('array', items=TEXT, minItems=1), 'project_id': JOB}, ('loras',))
        tool('lora_train', 'Train an SD 1.x, SDXL, Apple Silicon Iris-3B, or anime-specific Anima Base LoRA on a saved dataset. On Windows CUDA, Anima uses the installed RTX-compatible TrainFlow and accepts resolution_max_side 320, 512, or 768; on Apple Silicon, it uses MFlux/MLX. Set parent_lora to continue a compatible SD 1.x or SDXL LoRA. Anima and its derivatives are limited to non-commercial use. Check image_job for checkpoints and provenance.',
             images.train, {'dataset': JOB, 'name': TEXT, 'base_model': enum('sd1', 'sdxl', 'iris3b', 'anima'),
                            'steps': INT, 'save_every': INT, 'rank': INT,
                            'lr': schema('number'), 'repeats': INT, 'seed': INT,
                            'resolution_max_side': INT,
                            'parent_lora': TEXT, 'project_id': JOB}, ('dataset', 'name'))
        tool('image_generate', 'Queue local inference or an online API call. Online sends the prompt and uses account quota. Locally, use base_model anima, sdxl, or sd1 to choose a base without a LoRA; use [""] for the selected base or two compatible LoRA IDs for matched seeds. Anima runs with Apple MLX or Windows TrainFlow; Windows TrainFlow accepts weights for a same-seed Anima LoRA comparison.',
             images.generate, {'mode': enum('local', 'online'), 'prompt': TEXT, 'count': INT,
                               'size': enum(*ONLINE_SIZES),
                               'model_override': row({'provider_id': TEXT, 'model': TEXT}, ('provider_id', 'model')),
                               'quality': enum('low', 'medium', 'high'), 'negative': TEXT,
                               'loras': schema('array', items=TEXT, minItems=1, maxItems=2),
                               'base_model': enum('sd1', 'sdxl', 'anima'), 'width': INT,
                               'height': INT, 'steps': INT, 'cfg': schema('number'), 'sampler': enum(*SAMPLERS),
                               'hires': schema('boolean', description='Windows Anima ER-SDE only. Refine at 1.5x for 8 extra steps. Base dimensions must be multiples of 32.'),
                               'hires_sigma': schema('number', minimum=0.01, maximum=1, description='Initial noise for the second pass only. Requires hires. Default 0.4.'),
                               'pose_source': JOB, 'keep_top': schema('integer', description='Keep the first N rows of a single-image pose_source job. Windows Anima ER-SDE only, same canvas.'),
                               'detail_boxes': schema('array', items=schema('array', items=INT, minItems=4, maxItems=4), minItems=1, maxItems=4, description='With pose_source instead of keep_top: feathered ellipses [x,y,width,height] in output pixels, top left origin, minimum 16 per side.'),
                               'detail_sigma': schema('number', minimum=0.01, maximum=1, description='Initial noise for detail_boxes. Default 0.32.'),
                               'reference_job': schema('string', pattern='^[0-9a-f]{16}$', description='Windows Anima ER-SDE experimental left reference panel. Use one RGB PNG job in this project. Only the new right panel is saved. Try 448x640 or 896x480.'),
                               'reference_mode': enum('panel', 'attention'),
                               'reference_strength': schema('number', minimum=0, maximum=1, description='Attention output blend. 0 disables sharing, 1 uses joint attention.'),
                               'reference_layers': enum('wide', 'middle'),
                               'reference_start': schema('number', minimum=0, maximum=0.8, description='Only with reference_mode=attention. Fraction of denoising steps to skip before sharing features of the single reference_job. Same full output budget as text-only.'),
                               'second_reference_job': schema('string', pattern='^[0-9a-f]{16}$', description='Optional different single RGB PNG job in the same project. Stacked below reference_job within the same Windows Anima panel.'),
                               'weights': schema('array', items=schema('number'), minItems=1, maxItems=6),
                               'weight': schema('number'), 'seed': schema(['integer', 'null']), 'prompt_id': TEXT,
                               'project_id': JOB, 'pipeline_node': TEXT},
             ('prompt',), open_world=True)
        tool('image_job', 'Read a job state, parameters, input hashes, log tail, and artifact links by job ID.',
             self.job, {'id': JOB}, ('id',), read_only=True)
        tool('image_recover_training', 'Recover and register a saved final LoRA from a completed Anima or Iris-3B training run; for recovered Anima jobs, remove only tensor-identical intermediate copies.',
             self.recover_training, {'id': JOB}, ('id',))
        tool('image_cancel', 'Cancel a queued or running local image job using its ID. A submitted online request may already be billed.',
             lambda args: images.jobs.cancel(args['id']), {'id': JOB}, ('id',), destructive=True)
        tool('image_upscale', 'Upscale an existing generated image locally on Windows Vulkan. Use image_install target upscale first. AnimeVideoV3 is 2x and x4plus-anime is 4x.',
             images.upscale, {'source_job': JOB, 'source_name': TEXT, 'project_id': JOB, 'gpu': INT,
                              'model': enum('realesrgan-x4plus-anime', 'realesr-animevideov3')},
             ('source_job', 'source_name', 'model'))
        point = schema('array', items=INT, minItems=2, maxItems=2)
        tool('image_palette_match', 'Local cel fill correction. Match the RGB median of two 3x3 samples within a source box [x,y,w,h]. Coordinates use top-left origin. Single-image RGB PNG jobs in the same project.',
             images.palette_match, {'source_job': JOB, 'palette_job': JOB, 'project_id': JOB,
                                    'source_point': point, 'palette_point': point, 'tolerance': INT,
                                    'box': schema('array', items=INT, minItems=4, maxItems=4)},
             ('source_job', 'palette_job', 'source_point', 'palette_point', 'box'))
        tool('image_cel_pass', 'Apply ordered local cel operations on one RGB PNG. Each operation is an ink fill {seeds:[[x,y,"#rrggbb"],...],threshold:integer}, vertical offset {box:[x,y,w,h],dy:integer,feather:integer}, white-background proportion alignment {axis:[sourceX,targetX],levels:[[sourceY,targetY,widthPermille],...]} from [0,0,...] through [height,height,...], or masked fill {polygon:[[x,y],...],color:"#rrggbb",sample:[x,y],tolerance:integer}. Coordinates in source pixels. See docs/reproducible-workflow.md.',
             images.cel_pass, {'source_job': JOB, 'project_id': JOB,
                               'operations': schema('array', items=OBJECT, minItems=1, maxItems=64)},
             ('source_job', 'operations'))
        tool('image_replay', 'Re-run an install, generation, upscale, palette correction, cel pass or training job. Recorded local inputs are checked before GPU work. Online replay makes a new paid request.',
             lambda args: images.replay(args['id']), {'id': JOB}, ('id',), open_world=True)
        tool('image_artifact', 'Get a candidate image or checkpoint path and URL. Set preview true to include the candidate image in the MCP result.',
             self.artifact, {'id': JOB, 'category': enum('images', 'checkpoints'), 'name': TEXT, 'preview': BOOL},
             ('id', 'category', 'name'), read_only=True)
        tool('renpy_export', 'Build a Ren’Py ZIP. Bind generated images by job ID and filename using image_assets. Ordinary files can be supplied as base64.',
             self.export, {'scenario': SCENARIO, 'cues': {'type': ['object', 'string']}, 'font': TEXT,
                           'image_assets': schema('object', additionalProperties=IMAGE_ASSET),
                           'files': schema('object', additionalProperties=TEXT), 'config': PROJECT_CONFIG,
                           'project_title': TEXT, 'script_id': TEXT,
                           'asset_ids': schema('object', additionalProperties=TEXT), 'project_id': JOB})
        for node in self.plugins.types.values():
            missing = set(node.method.operations) - self.tools.keys()
            if missing:
                raise ValueError(f'{node.id} 声明了未注册的方法：{", ".join(sorted(missing))}。')
            if node.method.bindings:
                properties = self.tools[node.method.operation][1]['inputSchema']['properties']
                if unknown := {arg for arg, *_ in node.method.bindings} - properties.keys():
                    raise ValueError(f'{node.id} 绑定了方法未声明的参数：{", ".join(sorted(unknown))}。')

    def provider_save(self, data):
        result = self.workflow.providers.save(data)
        self.images.index_models()
        return result

    def provider_delete(self, data):
        result = self.workflow.providers.delete(data)
        self.images.index_models()
        return result

    def provider_models(self, data):
        result = self.workflow.providers.models(data)
        self.images.index_models()
        return result

    def provider_model_save(self, data):
        result = self.workflow.providers.update_model(data)
        self.images.index_models()
        return result

    def register(self, name, description, handler, fields, required=(), *, read_only=False, destructive=False, open_world=False):
        self.tools[name] = (handler, dict(name=name, description=description, inputSchema=row(fields, required),
                                         annotations=dict(readOnlyHint=read_only, destructiveHint=destructive,
                                                          openWorldHint=open_world)))

    def _agent_work(self, data, *, create=False):
        # Remote callers may only select a known Studio project, never an arbitrary local path.
        project = data['project_id']
        self.images.resources.project_record(project)
        root = child(self.images.home, f'agent-projects/{project}')
        if create and not root.exists():
            return Work.init(root, project_id=project)
        work = Work(root)
        if work.project['id'] != project:
            raise ValueError('Agent 工作目录不属于当前项目。')
        return work

    def agent_run(self, data):
        action = data['action']
        work = self._agent_work(data, create=action in ('init', 'start'))
        if action == 'init':
            return work.inspect()
        if action == 'start':
            inputs = data.get('inputs', [])
            if not all(isinstance(name, str) for name in inputs):
                raise ValueError('输入引用须为项目内相对路径。')
            return work.start(inputs)
        return work.finish(data.get('run_id'), failed=data.get('failed', False))

    def agent_edition(self, data):
        return run_edition(self._agent_work(data), data.get('target', 'check'),
                           data.get('spec', DEFAULT_SPEC), data.get('run_id'), voices=data.get('voices'),
                           summary=data.get('summary'), next_action=data.get('next'))

    def agent_inspect(self, data):
        return self._agent_work(data).inspect(data.get('mode', 'status'), data.get('run_id'))

    def agent_clean(self, data):
        return self._agent_work(data).clean(data.get('apply'), intermediate=data.get('intermediate', False))

    def describe_node(self, data):
        registry = self.pipeline.registry_for(data.get('project_id'))
        node = registry.nodes[registry.require_id(data.get('node'))]
        description = registry.describe_node(node)
        description['method']['arguments'] = {name: self.tools[name][1]['inputSchema']
                                              for name in node.method.operations if name in self.tools}
        return description

    def run_node(self, data):
        return self.runtime.run(data, self.invoke_node, self.select_node_inputs, self.executor_identity)

    def group_step(self, data):
        result = self.pipeline.group_next(data)
        if result['action'] == 'run':
            run = self.run_node({'project_id': data['project_id'], 'node': result['node'],
                                 'input_sources': result['input_sources'], 'arguments': data.get('arguments', {})})
            result['run'] = run
        return result

    def executor_identity(self, operation):
        handler, _ = self.tools[operation]
        result = {'module': handler.__module__, 'name': handler.__qualname__}
        try:
            source = python_inspect.getsourcefile(handler)
            if source:
                result['sha256'] = sha256(Path(source).read_bytes()).hexdigest()
        except (OSError, TypeError):
            pass
        return result

    @staticmethod
    def select_node_inputs(registry, node, operation, arguments, sources):
        if operation == 'image_generate':
            return image_input_sources(registry, node, arguments.get('mode'), sources)
        return sources

    def invoke_node(self, operation, project, args, node, sources, bindings, graph):
        arguments = dict(args)
        if 'project_id' in self.tools[operation][1]['inputSchema']['properties']:
            arguments['project_id'] = project
        return self.invoke(operation, arguments, node=node, input_sources=sources,
                           expected_bindings=bindings, graph=graph, project=project)

    def run_operation(self, name, args, handler, *, node=None, input_sources=None, expected_bindings=None,
                      graph=None, project=None):
        project = project or args.get('project_id')
        registry = self.pipeline.registry_for(project)
        declared = self.plugins.available_registry.operations.get(name, ())

        def ready(node, sources):
            with self.images.resources.lock:
                result = self.pipeline.require_ready({'project_id': project, 'node': node, 'input_sources': sources})
                if expected_bindings is not None and (result['bindings'] != expected_bindings
                        or self.pipeline.graphs.current(project) != graph):
                    raise ValueError('工作流或上游输入版本已变化，请刷新后重新运行。')
                return result

        if name in self.context_methods:
            if not node or node not in registry.operations.get(name, ()):
                raise ValueError('请通过 pipeline_run 指定声明了此方法的节点实例。')
            resolution = ready(node, input_sources)
            return handler(args, {**resolution, 'registry': registry, 'graph_revision': graph, 'pipeline': self.pipeline})

        if name == 'image_replay':
            original = self.images.jobs.get(args['id'])
            options = original['options']
            if cg := options.get('cg_context'):
                fields = {f'{port}_asset_id': ident for port, ident in cg['references'].items()}
                return self.run_node(dict(project_id=options['project_id'], node=options['pipeline_node'],
                                          operation='production_cg_submit', input_sources=options['pipeline_input_sources'],
                                          arguments=dict(design_id=cg['design_id'], replay_of=args['id'], **fields)))
            if options.get('mode') == 'comfyui' and options.get('base_asset_id'):
                fields = {key: options[key] for key in ('base_asset_id', 'variant', 'negative',
                          'seed', 'steps', 'cfg', 'weight', 'denoise')}
                if mask := options.get('mask_asset_id'):
                    fields['mask_asset_id'] = mask
                return self.run_node(dict(project_id=options['project_id'], node=options['pipeline_node'],
                                          operation='production_portrait_submit', input_sources=options['pipeline_input_sources'],
                                          arguments=dict(prompt=options['positive_character'], replay_of=args['id'], **fields)))
            if original['kind'] == 'generate' and options.get('pipeline_node') == LOCAL_PORTRAIT:
                project, plan = options['project_id'], options['prompt_id']
                self.portraits.plan(project, plan)
                return self.run_operation('image_portrait_generate', {'project_id': project, 'plan_id': plan},
                                          lambda _: handler(args), node=LOCAL_PORTRAIT)
            operation = {'generate': 'image_generate', 'train': 'lora_train', 'install': 'image_install',
                         'upscale': 'image_upscale', 'palette_match': 'image_palette_match',
                         'cel_pass': 'image_cel_pass'}.get(original['kind'])
            if operation:
                return self.run_operation(operation, original['options'], lambda _: handler(args))
        if name == 'image_generate':
            mode = args.get('mode')
            if mode not in (None, 'local', 'online'):
                raise ValueError('图像生成方式无效。')
            if mode == 'local' and not self.plugins.type_enabled('local-image:models'):
                raise ValueError('请先在插件管理中启用「本地图像与 LoRA」。')
            args = dict(args)
            if project:
                context = {}
                if args.get('prompt_id'):
                    prompt = self.images.library.get('prompt', args['prompt_id'])
                    if prompt['project_id'] == project:
                        context = prompt['metadata'].get('context', {})
                scene = context.get('scene_design_id') or args.get('scene_design_id')
                if node and args.get('pipeline_node') not in (None, node):
                    raise ValueError('方法参数指定的图像生成节点与调用节点不同。')
                node = node or args.get('pipeline_node') or ('background-generation' if scene else 'generation')
                if node not in registry.operations.get(name, ()):
                    raise ValueError('图像生成节点无效。')
                resolution = ready(node, image_input_sources(registry, node, mode, input_sources))
                definition = registry.instances.get(node, {}).get('definition_id', node)
                if definition == 'background-generation':
                    background_version = resolution['bindings']['background-assets']['version']
                    background = self.pipeline.inputs({'project_id': project, 'node': node,
                                                       'input_sources': input_sources or {}})['inputs']
                    if not any(entry['id'] == background_version and any(
                            ref['kind'] == 'scene-design' and ref['id'] == scene for ref in entry['references'])
                               for entry in background):
                        raise ValueError('请选用上游已放行的场景背景，再载入提示词。')
                source = resolution['bindings']['model']['source']
                model = registry.instances.get(source, {}).get('definition_id', source)
                args['mode'] = 'local' if model == 'models' else 'online'
                if mode and args['mode'] != mode:
                    raise ValueError('图像生成方式与所选模型输入来源不同。')
                args['pipeline_inputs'] = resolution['received']
                args['pipeline_node'] = node
            else:
                args['mode'] = mode or 'online'
            return handler(args)
        if declared:
            active = registry.operations.get(name, ())
            if not active:
                raise ValueError('请先在插件管理中启用此操作所属的插件。')
            if node is None:
                original = [ident for ident in active if ident in declared]
                if len(original) == 1:
                    node = original[0]
                elif len(active) == 1:
                    node = active[0]
            if node not in active:
                raise ValueError('此操作须指定一个已启用且声明了该方法的节点。')
        if node and project:
            resolution = ready(node, input_sources)
            if name == 'scenario_production_generate':
                source = resolution['bindings'].get('raw')
                entry = self.pipeline._entry(project, source['version']) if source else {}
                refs = self.pipeline._output(registry, source['source'], entry, source['output']) if source else []
                ref = next((ref for ref in refs if ref['kind'] == 'source'), None)
                if not ref:
                    raise ValueError('请先通过本次制作所用的原文版本。')
                document = self.images.library.get('source', ref['id'])['metadata']
                args = dict(args, _approved_raw=document['text'])
        return handler(args)

    def save_dataset(self, args):
        saved = self.images.save_dataset(args)
        saved['download'] = f'{self.base_url}/api/images/dataset/{saved["id"]}.zip'
        return saved

    def sdk_builds(self, args):
        result = self.renpy_sdk.builds(args)
        for item in result['items']:
            if item['state'] != 'done':
                continue
            for index, package in enumerate(item['packages']):
                package['url'] = f'{self.base_url}/api/script/sdk/files/{item["id"]}/{index}?project_id={args["project_id"]}'
        return result

    def dataset_source(self, args):
        source = self.images.list_source(args['source'])
        for item in source['items']:
            item['url'] = self.base_url + item['url']
        if 'download' in source:
            source['download'] = self.base_url + source['download']
        return source

    def dataset_image(self, args):
        path = self.images.source_image(args['source'], args['name'])
        url = f'{self.base_url}/api/images/source/{quote(args["source"])}/{quote(path.name)}'
        return {'name': path.name, 'url': url}, self.preview(path)

    def dataset_export(self, args):
        ident = args['id']
        manifest = self.images.dataset_manifest(ident, verify=True)
        archive = self.images.dataset_export_path(ident, manifest=manifest)
        return {'manifest': manifest, 'path': str(self.images.dataset_root / ident), 'archive': str(archive),
                'download': f'{self.base_url}/api/images/dataset/{ident}.zip'}

    def open_project(self, args):
        self.images.ensure_library()
        return self.images.resources.load_project(args)

    def lora_export(self, args):
        result = save_export(self.images, args)
        return dict(result, url=f'{self.base_url}{result["url"]}')

    def job(self, args):
        record = self.images.jobs.get(args['id'], details=True)
        for category in ('images', 'checkpoints'):
            for artifact in record[category]:
                artifact['url'] = self.artifact_url(record['id'], category, artifact['name'])
        return record

    def recover_training(self, args):
        record = self.images.recover_training(args['id'])
        for category in ('images', 'checkpoints'):
            for artifact in record[category]:
                artifact['url'] = self.artifact_url(record['id'], category, artifact['name'])
        return record

    def artifact_url(self, job, category, name):
        return f'{self.base_url}/api/images/files/{job}/{category}/{quote(name)}'

    def artifact(self, args):
        ident, category, name = args['id'], args['category'], args['name']
        path = self.images.artifact(ident, category, name)
        result = {**self.images.identity(path), 'path': str(path), 'url': self.artifact_url(ident, category, name)}
        return result, self.preview(path) if args.get('preview') and category == 'images' else []

    @staticmethod
    def preview(path):
        if path.stat().st_size > 12 * 1024 * 1024:
            raise ValueError('预览超过 12 MiB，请使用下载链接。')
        return [{'type': 'image', 'mimeType': IMAGE_TYPES[path.suffix.lower()],
                 'data': base64.b64encode(path.read_bytes()).decode('ascii')}]

    def export(self, args):
        ident = secrets.token_hex(8)
        links = []
        approved_script = None
        if project := args.get('project_id'):
            links.append(('for_project', 'project', project))
            settings = self.images.resources.load_project({'id': project})
            args.setdefault('config', settings.get('config'))
            args.setdefault('project_title', settings['title'])
        if script_id := args.get('script_id'):
            accepted = self.pipeline.inputs({'project_id': project, 'node': 'export'})['inputs']
            if not any(ref['kind'] == 'script' and ref['id'] == script_id
                       for entry in accepted for ref in entry['references']):
                raise ValueError('请先从「脚本生成」通过当前版本，再导出工程。')
            approved_script = self.images.library.get('script', script_id)['metadata']
            links.append(('from_script', 'script', script_id))
        self.exports.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='export-', dir=self.exports) as temporary:
            stage = Path(temporary)
            if approved_script is not None and 'managed_assets' in approved_script:
                archive = self.script_editor.make_archive(project, stage, approved_script)
                assets = set(approved_script['managed_assets'].values()) | set(approved_script.get('project_assets', {}).values())
                links.extend(('uses_asset', 'asset', ident) for ident in sorted(assets))
            else:
                if approved_script is not None and args.get('scenario') is None:
                    args.update(scenario=settings['scenario'], cues=settings['cues'],
                                font=settings['font'], asset_ids=settings['assets'])
                archive = make_archive(args, stage, self.images.artifact, resources=self.images.resources,
                                       links=links, approved_script=approved_script and approved_script['text'])
            out = stage / ident
            out.mkdir()
            archive.rename(out / archive.name)
            out.rename(self.exports / ident)
        path = self.exports / ident / 'prisma-renpy.zip'
        self.images.record_export(ident, path, 'renpy', links=links)
        return {'id': ident, 'path': str(path),
                'url': f'{self.base_url}/api/exports/{ident}/prisma-renpy.zip'}

    def invoke(self, name, args, *, node=None, input_sources=None, expected_bindings=None, graph=None, project=None):
        if not isinstance(name, str) or name not in self.tools or not isinstance(args, dict):
            raise ValueError('未知工具或参数对象无效。')
        handler, tool = self.tools[name]
        spec = tool['inputSchema']
        missing = set(spec['required']) - args.keys()
        extra = args.keys() - spec['properties'].keys()
        if missing or extra:
            raise ValueError(f'缺少参数：{sorted(missing)}；未知参数：{sorted(extra)}。')
        for field, value in args.items():
            validate_input(value, spec['properties'][field], field)
        if args.get('project_id'):
            self.images.resources.project_record(args['project_id'])
        return self.run_operation(name, args, handler, node=node, input_sources=input_sources,
                                  expected_bindings=expected_bindings, graph=graph, project=project)

    def call(self, params):
        try:
            output = self.invoke(params.get('name'), params.get('arguments', {}))
        except (OSError, ValueError) as error:
            return {'isError': True, 'content': [{'type': 'text', 'text': str(error)}]}
        data, blocks = output if isinstance(output, tuple) else (output, [])
        return {'structuredContent': data, 'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False)}, *blocks]}

    def handle(self, message):
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
            return rpc_error(None, -32600, 'Invalid Request')
        ident = message.get('id')
        if 'id' not in message:
            return None
        if type(ident) not in (int, str):
            return rpc_error(None, -32600, 'Invalid request ID')
        method = message['method']
        params = message.get('params', {})
        if not isinstance(params, dict):
            return rpc_error(ident, -32602, 'Invalid params')
        try:
            if method == 'initialize':
                version = params.get('protocolVersion')
                result = {'protocolVersion': version if version in VERSIONS else VERSIONS[0],
                          'capabilities': {'tools': {'listChanged': False}},
                          'serverInfo': {'name': 'prisma', 'version': '1.0.0'},
                          'instructions': 'Use scenario_inspect for text and script_review for stage state and changes. '
                                          'Use image_catalog for image tools and image_job to poll jobs.'}
            elif method == 'tools/list':
                result = {'tools': [entry for _, entry in self.tools.values()]}
            elif method == 'tools/call':
                result = self.call(params)
            elif method == 'ping':
                result = {}
            else:
                return rpc_error(ident, -32601, 'Method not found')
        except ValueError as error:
            return rpc_error(ident, -32602, str(error))
        return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def validate_input(value, spec, field):
    types = {'string': (str,), 'boolean': (bool,), 'object': (dict,),
             'integer': (int,), 'number': (int, float), 'array': (list,), 'null': (type(None),)}
    kinds = spec['type'] if isinstance(spec['type'], list) else [spec['type']]
    allowed = tuple(item for kind in kinds for item in types[kind])
    if type(value) not in allowed or ('enum' in spec and value not in spec['enum']):
        raise ValueError(f'参数 {field} 的类型或值无效。')
    if 'pattern' in spec:
        if not re.fullmatch(spec['pattern'], value):
            raise ValueError(f'参数 {field} 的格式无效。')
