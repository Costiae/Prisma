(() => {
  const get = (id) => field(`production-media-${id}`);
  const form = get('form');
  const editNodes = new Set(['portrait-refine', 'portrait-face', 'sprite-assets']);
  const canGenerate = (definition) => editNodes.has(definition) || definition === 'cg-assets';
  const jobs = () => options.jobs.map((job) => ({id: job.id, label: `${job.label} · ${job.state}`}));
  const primary = {
    'portrait-baseline': 'production_portrait_master',
    'portrait-refine': 'production_portrait_review',
    'portrait-face': 'production_portrait_review',
    'sprite-assets': 'production_portrait_review',
    'cg-assets': 'production_cg_take',
    'voice-baseline': 'production_voice_profile',
    'voice-assets': 'production_voice_take',
    'music-assets': 'production_audio_take',
    'sound-assets': 'production_audio_take',
    cues: 'production_bind_asset',
  };
  const blank = {id: '', label: tr('请选择')};
  const audioActions = {music: tr('播放音乐'), sound: tr('播放音效'), voice: tr('播放配音')};
  const portActions = {'background-image': 'background', 'cg-image': 'background', 'character-portrait': 'show',
    'character-sprites': 'show', 'music-assets': 'music', 'sound-assets': 'sound', 'voice-audio': 'voice'};
  let active, options, sequence = 0, key = '', waiting = false;
  let previewRequest = 0, poll;

  new MutationObserver(() => { get('result').hidden = !get('preview').childElementCount; })
    .observe(get('preview'), {childList: true});

  function feedback(message, error = false) {
    get('feedback').textContent = message;
    get('feedback').classList.toggle('error-text', error);
  }

  function node(tag, text) {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    return element;
  }

  function select(name, label, choices, {required = false, placeholder = blank} = {}) {
    const input = node('select');
    input.name = name;
    input.required = required;
    input.replaceChildren(...(placeholder ? [placeholder, ...choices] : choices).map((item) => new Option(item.label, item.id)));
    input.onchange = () => {
      if (name === 'action') setCueAssets();
      const other = {asset_id: 'job_id', job_id: 'asset_id'}[name];
      if (other && input.value && control(other)) control(other).value = '';
      renderPreview();
    };
    return wrap(label, input);
  }

  const pairs = (...items) => items.map(([id, label]) => ({id, label}));
  const control = (name) => form.elements.namedItem(name);
  const value = (name) => control(name)?.value || '';
  const assets = (kind) => options.assets.filter((item) => item.media_type === kind);
  const refs = (port, kind) => (options.ports[port]?.refs || []).filter((item) => !kind || item.kind === kind);
  const lineOptions = (spoken = false) => options.lines.filter((line) => !spoken || line.speaker)
    .map((line) => ({id: line.id, label: `${line.scene} ${line.speaker ? line.speaker + ' · ' : ''}${line.text}`}));

  function input(name, label, settings = {}) {
    const field = node(settings.rows ? 'textarea' : 'input');
    field.name = name;
    Object.assign(field, settings);
    return wrap(label, field);
  }

  function wrap(label, field) {
    const container = node('label', label);
    container.append(field);
    if (field.tagName === 'TEXTAREA') container.className = 'studio-wide';
    return container;
  }

  function setCueAssets(preferred = '') {
    const action = value('action');
    const menu = control('asset_id');
    if (!menu) return;
    const choices = new Map();
    for (const port of Object.values(options.ports)) {
      for (const ref of port.refs) {
        const item = options.assets.find((asset) => asset.id === ref.id);
        const inAssets = port.type === 'media-set' && item?.media_type ===
          (['music', 'sound', 'voice'].includes(action) ? 'audio' : 'image');
        if ((portActions[port.type] === action || inAssets) && ['asset', 'artifact'].includes(ref.kind)) {
          choices.set(ref.id, {...ref, label: item?.label || ref.label});
        }
      }
    }
    menu.replaceChildren(new Option(blank.label, ''), ...[...choices.values()].map((ref) => new Option(ref.label, ref.id)));
    if (choices.has(preferred)) menu.value = preferred;
  }

  function fields(definition) {
    const character = () => select('character_id', tr('已通过的角色'), refs('character-overview', 'character-design'), {required: true});
    const image = (label = tr('已导入的 PNG')) => select('asset_id', label, assets('image'));
    const audio = () => select('asset_id', tr('已导入的音频'), assets('audio'));
    const line = (spoken) => select('line_id', tr('Scenario 台词'), lineOptions(spoken), {required: true});
    const notes = () => input('notes', tr('检查说明'), {rows: 2, maxLength: 600});
    const loop = (initial) => select('loop', tr('循环'), initial
      ? pairs(['true', tr('循环')], ['false', tr('单次播放')])
      : pairs(['false', tr('单次播放')], ['true', tr('循环')]), {placeholder: null});
    if (definition === 'portrait-baseline') return [character(), image(tr('已导入母版（可使用上游候选）')), notes()];
    if (editNodes.has(definition)) {
      return [
        select('base_asset_id', tr('已通过的母版'), refs('portrait-baseline', 'asset')),
        ...(definition === 'sprite-assets' ? [input('variant', tr('表情差分名称'), {required: true, maxLength: 80})] : []),
        image(),
        select('job_id', tr('ComfyUI 候选任务'), jobs()),
        ...(definition !== 'portrait-refine' ? [select('mask_asset_id', tr('生成所用的黑白遮罩 PNG'), assets('image'))] : []),
        input('prompt', tr('本次生成提示词'), {rows: 2, maxLength: 4000}),
        input('seed', 'Seed', {type: 'number', min: 0, max: 2147483647}),
        input('denoise', tr('重绘强度'), {type: 'number', min: .05, max: .95, step: .01}),
        notes(),
      ];
    }
    if (definition === 'cg-assets') return [
      select('design_id', tr('事件 CG 需求'), options.cg_designs, {required: true}), image(tr('已导入的 CG')),
      select('portrait_asset_id', tr('已通过的立绘参考'), refs('portrait', 'asset')),
      select('background_asset_id', tr('已通过的背景参考'), refs('background', 'asset')),
      select('job_id', tr('在线候选任务'), jobs()),
      input('prompt', tr('构图补充（用于在线生成）'), {rows: 2, maxLength: 1000}),
    ];
    if (definition === 'voice-baseline') return [character(),
      select('engine', tr('来源'), pairs(['provider', tr('在线服务商')], ['import', tr('导入音频')]), {placeholder: null}),
      input('voice', tr('音色名称或 ID'), {required: true, maxLength: 100}),
      input('speed', tr('语速'), {type: 'number', min: .25, max: 4, step: .01, value: '1'}),
      select('reference_asset', tr('已通过的人声参考'), refs('voice-reference', 'asset')),
      input('direction', tr('表演方向'), {rows: 2, maxLength: 600}),
    ];
    if (definition === 'voice-assets') return [line(true), select('profile_id', tr('已通过的角色声线'),
      refs('voice-baseline', 'voice-profile')), audio(),
      input('text', tr('日语台词（留空使用 Scenario 台词）'), {rows: 2, maxLength: 4096})];
    if (definition === 'music-assets' || definition === 'sound-assets') return [
      line(), input('name', tr('音频名称'), {maxLength: 100, required: true}),
      select('engine', tr('来源'), pairs(['import', tr('导入音频')], ['elevenlabs', 'ElevenLabs']), {placeholder: null}),
      audio(), loop(definition === 'music-assets'),
      input('seconds', tr('生成时长（秒）'), {type: 'number', min: .5, max: 600, step: .1}),
      input('prompt', tr('生成提示词'), {rows: 3, maxLength: 4000}),
    ];
    if (definition === 'cues') return [
      line(), select('action', tr('动作'), pairs(['background', tr('切换背景或 CG')], ['show', tr('显示立绘或表情')],
        ...Object.entries(audioActions)), {placeholder: null}), select('asset_id', tr('已通过的上游素材'), [], {required: true}),
      input('actor', tr('立绘角色（可由素材或台词获取）'), {maxLength: 100}),
    ];
    return [];
  }

  function readSelection() {
    return Object.fromEntries(new FormData(form).entries());
  }

  const assetPreview = (asset) => `${asset.url || '/api/workspace/assets/' + encodeURIComponent(asset.id)}?preview=1`;

  function showImage(url, label) {
    const image = node('img');
    image.className = 'production-image-preview';
    image.src = url;
    image.alt = label;
    get('preview').replaceChildren(image);
  }

  function audioPreview(asset) {
    const player = node('audio');
    player.controls = true;
    player.preload = 'metadata';
    player.src = assetPreview(asset);
    return player;
  }

  function showPair(base, candidate) {
    const holder = node('div');
    holder.className = 'portrait-comparison';
    const picture = (url, label) => {
      const img = node('img');
      img.alt = label;
      img.src = url;
      return img;
    };
    const original = picture(base, tr('已通过的母版'));
    const layer = picture(candidate, tr('候选叠图'));
    holder.append(original, layer);
    const slider = node('input');
    Object.assign(slider, {type: 'range', min: 0, max: 100, value: 50});
    const update = () => { layer.style.opacity = String(slider.valueAsNumber / 100); };
    update();
    slider.oninput = update;
    const dims = node('p');
    dims.className = 'hint';
    const measure = () => {
      if (!original.naturalWidth || !layer.naturalWidth) return;
      dims.textContent = tr`母版 ${original.naturalWidth}×${original.naturalHeight} · 候选 ${layer.naturalWidth}×${layer.naturalHeight}`;
    };
    original.onload = layer.onload = measure;
    measure();
    get('preview').replaceChildren(holder, wrap(tr('候选不透明度'), slider), dims);
  }

  function renderPreview() {
    const requestId = ++previewRequest;
    clearTimeout(poll);
    const area = get('preview');
    area.replaceChildren();
    if (!options || !active) return;
    const id = value('asset_id');
    const base = value('base_asset_id') || refs('portrait-baseline', 'asset')[0]?.id;
    const candidate = options.assets.find((item) => item.id === id);
    if (candidate?.media_type === 'audio') area.append(audioPreview(candidate));
    if (candidate?.media_type === 'image') {
      if (editNodes.has(active.definition) && base) showPair(assetPreview({id: base}), assetPreview(candidate));
      else showImage(assetPreview(candidate), candidate.label);
    }
    const job = value('job_id');
    if (!job || id) return;
    const readJob = async () => {
      try {
        const response = await fetch(`/api/images/jobs/${encodeURIComponent(job)}`);
        if (!response.ok) throw new Error(tr('候选任务读取失败。'));
        const task = await response.json();
        if (requestId !== previewRequest) return;
        feedback(task.error || task.phase || task.state, task.state === 'failed');
        if (task.state === 'done' && task.images[0]) {
          const sample = task.images[0];
          const url = sample.url || `/api/images/files/${encodeURIComponent(job)}/images/${encodeURIComponent(sample.name)}`;
          if (base) showPair(assetPreview({id: base}), url);
          else showImage(url, sample.label || sample.name);
        }
        if (['running', 'queued', 'cancelling'].includes(task.state)) poll = setTimeout(readJob, 1500);
      } catch (error) {
        if (requestId === previewRequest) feedback(error.message, true);
      }
    };
    readJob();
  }

  async function refresh(force = false, changes = {}) {
    if (!active) return;
    const scope = active;
    const current = JSON.stringify([scope.project_id, scope.node, scope.bindings]);
    if (current === key && !force) return;
    const before = current === key ? readSelection() : {};
    key = current;
    const ticket = ++sequence;
    feedback(tr('正在读取本节点的输入与素材…'));
    try {
      const response = await request('/api/pipeline/media-options', scope);
      const result = await response.json();
      if (ticket !== sequence || scope.project_id !== openProject?.id || active?.node !== scope.node) return;
      options = result;
      get('fields').replaceChildren(...fields(active.definition));
      if (editNodes.has(active.definition) && refs('portrait-baseline', 'asset').length === 1) {
        control('base_asset_id').value = refs('portrait-baseline', 'asset')[0].id;
      }
      const values = {...before, ...changes};
      for (const [name, selected] of Object.entries(values)) {
        const input = control(name);
        if (name !== 'asset_id' && input && (input.tagName !== 'SELECT'
              || [...input.options].some((item) => item.value === selected))) input.value = selected;
      }
      if (active.definition === 'cues') setCueAssets(values.asset_id);
      else if (control('asset_id') && [...control('asset_id').options].some((item) => item.value === values.asset_id)) {
        control('asset_id').value = values.asset_id;
      }
      get('generate').hidden = !canGenerate(active.definition);
      get('save').textContent = ({cues: tr('绑定到台词'), 'voice-baseline': tr('登记声线'), 'voice-assets': tr('生成或登记配音')})[active.definition] || tr('登记候选');
      feedback('');
      renderPreview();
    } catch (error) {
      if (ticket === sequence) { key = ''; feedback(error.message, true); }
    }
  }

  function runArguments(operation) {
    const data = readSelection();
    const cgFields = ['design_id', 'portrait_asset_id', 'background_asset_id'];
    const fieldsByOperation = {
      production_portrait_submit: ['base_asset_id', 'variant', 'mask_asset_id', 'prompt', 'seed', 'denoise'],
      production_portrait_review: ['base_asset_id', 'asset_id', 'job_id', 'variant', 'notes'],
      production_cg_submit: [...cgFields, 'prompt'],
      production_cg_take: [...cgFields, 'asset_id', 'job_id'],
    };
    const selectFields = fieldsByOperation[operation] || Object.keys(data);
    const args = {};
    for (const field of selectFields) {
      const value = data[field];
      if (!value) continue;
      args[field] = ['seconds', 'seed', 'denoise', 'speed'].includes(field) ? Number(value)
        : field === 'loop' ? value === 'true' : value;
    }
    return args;
  }

  async function run(generate) {
    if (!active || waiting || !form.reportValidity()) return;
    const scope = active;
    const operation = generate
      ? (scope.definition === 'cg-assets' ? 'production_cg_submit' : 'production_portrait_submit')
      : primary[scope.definition];
    const params = runArguments(operation);
    waiting = true;
    const button = get(generate ? 'generate' : 'save');
    button.disabled = true;
    button.dataset.busy = 'true';
    feedback(tr('正在运行本节点…'));
    try {
      if (scope.definition === 'cues') {
        await flushProjectWrite();
        params.base_revision = openProject.revision;
      }
      const response = await requestNodeMethod(scope.node, {project_id: scope.project_id, ...params}, operation);
      const result = await response.json();
      if (active?.node !== scope.node || scope.project_id !== openProject?.id) return;
      if (generate) {
        await refresh(true, {job_id: result.id, asset_id: ''});
      } else {
        if (scope.definition === 'cues') await loadProject(scope.project_id, undefined, 'stage-cues');
        const refs = Object.values(result.output_references || {}).flat();
        reportNodeOutput(scope.node, {references: refs, runId: result.workflow_run_id, label: tr('已登记待审核成果')});
        const audio = result.audio;
        if (audio?.url) {
          get('preview').replaceChildren(audioPreview(audio));
        }
        feedback(tr('已登记，请试听或查看候选后通过。'));
      }
    } catch (error) {
      feedback(error.message, true);
    } finally {
      waiting = false;
      delete button.dataset.busy;
      button.disabled = false;
    }
  }

  form.onsubmit = (event) => { event.preventDefault(); run(false); };
  get('generate').onclick = () => run(true);
  get('refresh').onclick = () => refresh(true);
  get('import').onclick = () => field('files').click();
  document.addEventListener('prisma-project-media-import', ({detail}) => {
    if (active?.project_id === detail) refresh(true);
  });
  document.addEventListener('prisma-production-workbench', ({detail}) => {
    if (!primary[detail.definition]) return;
    active = detail;
    refresh();
  });
  document.addEventListener('prisma-before-view-change', ({detail}) => {
    if (active && detail !== active.node) {
      active = null;
      options = null;
      key = '';
      ++sequence;
      ++previewRequest;
      clearTimeout(poll);
    }
  });
})();
