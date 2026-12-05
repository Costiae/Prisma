(() => {
  const node = 'local-portrait';
  const get = (name) => field(`portrait-${name}`);
  const form = get('preset-form');
  const control = (name) => form.elements.namedItem(name);
  const selected = new Map();
  let project = '', inputKey = '', choices = {characters: [], presets: [], loras: []};
  let plan, revision = 0, loadSequence = 0, jobSequence = 0, submitting = false, active = false;
  const busy = (job) => ['running', 'queued', 'cancelling'].includes(job.state);

  function status(text) { get('status').textContent = text; }
  function enable() {
    get('prepare').disabled = submitting || !get('character').value || !get('preset').value;
    get('run').disabled = submitting || active || !plan;
    if (active && get('run').dataset.busy !== 'true') get('run').dataset.busy = 'true';
    if (!active && get('run').dataset.busy) delete get('run').dataset.busy;
  }

  function setPlan(next) {
    plan = next;
    get('preview').hidden = !next;
    get('positive').value = next?.prompt || '';
    get('negative').value = next?.negative || '';
    const params = next?.context.parameters;
    get('settings').textContent = params ? [
      `${params.base_model.toUpperCase()} · ${params.width}×${params.height}`,
      tr`${params.steps} 步 · ${params.sampler} · CFG ${params.cfg}`,
      params.loras[0] ? `LoRA ${choices.loras.find((item) => item.id === params.loras[0])?.label || params.loras[0]} · ${params.weight}` : tr('底模'),
      `Seed ${params.seed ?? tr('随机')}`,
    ].join(' / ') : tr('先合成提示词。');
    enable();
  }

  function setChoices(select, placeholder, entries, preferred = select.value) {
    select.replaceChildren(new Option(placeholder, ''), ...entries.map(({id, name}) => new Option(name, id)));
    select.value = entries.some((entry) => entry.id === preferred) ? preferred : (entries[0]?.id || '');
  }

  function presetFields(preset) {
    const family = control('base_model');
    if (preset) family.value = preset.base_model;
    const loras = choices.loras.filter((item) => item.family === family.value);
    const lora = control('lora');
    const previous = preset?.loras[0] ?? lora.value;
    lora.replaceChildren(new Option(tr('底模'), ''), ...loras.map((item) => new Option(item.label, item.id)));
    if (loras.some((item) => item.id === previous)) lora.value = previous;
    const sampler = control('sampler');
    const initial = preset?.sampler || sampler.value || 'euler_a';
    const methods = family.value === 'anima' ? ['er_sde', 'euler'] : ['euler_a', 'euler', 'dpm++2m'];
    sampler.replaceChildren(...methods.map((name) => new Option(name, name)));
    if (methods.includes(initial)) sampler.value = initial;
    for (const side of ['width', 'height']) {
      control(side).step = family.value === 'anima' ? 16 : 64;
      control(side).max = family.value === 'sd1' ? 1024 : 1536;
    }
    if (preset) for (const key of ['name', 'positive', 'negative', 'weight', 'width', 'height', 'steps', 'cfg']) {
      control(key).value = preset[key];
    }
  }

  function chooseInputs() {
    revision++;
    setPlan(null);
    get('character-prompt').value = choices.characters.find((row) => row.id === get('character').value)?.prompt || '';
    presetFields(choices.presets.find((row) => row.id === get('preset').value));
  }

  function picks() {
    const items = [...selected.values()];
    get('picked').replaceChildren(...items.map((item) => {
      const row = document.createElement('li');
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = tr('移除');
      remove.setAttribute('aria-label', tr`移除 ${item.name} 的候选`);
      remove.onclick = () => { selected.delete(item.character_id); picks(); };
      row.append(`${item.name} `, remove);
      return row;
    }));
    reportNodeOutput(node, items.length ? {references: items.map(({id}) => ({kind: 'asset', id}))} : null);
  }

  async function method(operation, data) {
    return (await requestNodeMethod(node, {project_id: project, ...data}, operation)).json();
  }

  async function showJob(id) {
    const current = ++jobSequence;
    const gallery = get('gallery');
    gallery.replaceChildren();
    get('log-box').hidden = true;
    get('log').textContent = '';
    active = Boolean(id);
    enable();
    if (!id) {
      get('job-status').textContent = tr('候选完成后可选入本节点的审核。');
      enable();
      return;
    }
    async function update() {
      try {
        const response = await fetch(`/api/images/jobs/${encodeURIComponent(id)}`);
        if (!response.ok) throw new Error(tr('立绘任务读取失败。'));
        const job = await response.json();
        if (current !== jobSequence) return;
        active = busy(job);
        get('job-status').textContent = job.error || (job.state === 'done' ? tr('为这个角色选用一张候选，再用节点底部的「通过」。') : job.phase || job.state);
        get('log').textContent = job.log || '';
        get('log-box').hidden = !job.log;
        gallery.replaceChildren(...(job.state === 'done' ? job.images : []).map((image, index) => {
          const figure = document.createElement('figure');
          const preview = document.createElement('img');
          preview.src = image.url || `/api/images/files/${id}/images/${encodeURIComponent(image.name)}`;
          preview.alt = tr`立绘候选 ${index + 1}`;
          const caption = document.createElement('figcaption');
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = tr`选用候选 ${index + 1}`;
          button.onclick = async () => {
            button.disabled = true;
            try {
              const result = await method('image_portrait_select', {job_id: id, name: image.name});
              if (current !== jobSequence) return;
              selected.set(result.character_id, result);
              picks();
              get('job-status').textContent = tr`已选用 ${result.name} 的立绘。`;
            } catch (error) { get('job-status').textContent = error.message; }
            finally { button.disabled = false; }
          };
          caption.append(button);
          figure.append(preview, caption);
          return figure;
        }));
        enable();
        if (active) setTimeout(update, 1200);
      } catch (error) {
        if (current === jobSequence) {
          active = false;
          get('job-status').textContent = error.message;
          enable();
        }
      }
    }
    await update();
  }

  async function refresh(preferred) {
    const current = ++loadSequence;
    const id = openProject?.id;
    if (!id) return;
    if (project !== id) {
      project = id;
      inputKey = '';
      selected.clear();
      picks();
      for (const name of ['character', 'preset', 'jobs']) get(name).replaceChildren();
      showJob('');
    }
    status(tr('正在读取角色和预设…'));
    try {
      const result = await (await request('/api/images/portraits/options', {project_id: id})).json();
      if (current !== loadSequence || id !== openProject?.id) return;
      const key = JSON.stringify(result.inputs);
      if (inputKey && inputKey !== key) { selected.clear(); picks(); }
      inputKey = key;
      choices = result;
      setChoices(get('character'), tr('选择已通过的角色'), result.characters);
      const presets = result.presets.map((row) => ({...row,
        name: result.presets.some((item) => item.id !== row.id && item.name === row.name)
          ? `${row.name} · ${row.id.slice(0, 8)}` : row.name}));
      setChoices(get('preset'), tr('选择模型预设'), presets, preferred);
      const old = get('jobs').value;
      setChoices(get('jobs'), tr('选择立绘任务'), result.jobs.map((row) => ({id: row.id, name: row.id})), old);
      if (!old && get('jobs').value) showJob(get('jobs').value);
      chooseInputs();
      status(!result.characters.length ? tr('请先在「角色概览」通过带有立绘提示词的角色。')
        : !result.presets.length ? tr('请先保存一个模型预设。') : '');
    } catch (error) { if (current === loadSequence) status(error.message); }
  }

  get('character').onchange = chooseInputs;
  get('preset').onchange = chooseInputs;
  control('base_model').onchange = () => presetFields();
  for (const name of ['count', 'seed']) get(name).oninput = () => { revision++; setPlan(null); };
  get('jobs').onchange = () => showJob(get('jobs').value);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const button = form.querySelector('button');
    button.disabled = true;
    try {
      const data = Object.fromEntries(new FormData(form));
      for (const key of ['weight', 'width', 'height', 'steps', 'cfg']) data[key] = Number(data[key]);
      const preset = await (await request('/api/images/presets', {...data, project_id: project})).json();
      await refresh(preset.id);
      status(tr('已保存预设版本。'));
    } catch (error) { status(error.message); }
    finally { button.disabled = false; }
  };

  get('prepare').onclick = async () => {
    if (!get('count').reportValidity() || !get('seed').reportValidity()) return;
    const current = revision;
    const id = project;
    submitting = true;
    enable();
    try {
      const result = await method('image_portrait_prepare', {character_id: get('character').value,
        preset_id: get('preset').value, count: Number(get('count').value),
        seed: get('seed').value ? Number(get('seed').value) : null});
      if (current === revision && id === openProject?.id) { setPlan(result); status(tr('已合成，确认提示词和参数后生成。')); }
    } catch (error) { status(error.message); }
    finally { submitting = false; enable(); }
  };

  get('run').onclick = async () => {
    const id = project;
    submitting = true;
    enable();
    try {
      const job = await method('image_portrait_generate', {plan_id: plan.id});
      if (project !== id || openProject?.id !== id) return;
      get('jobs').append(new Option(job.id, job.id));
      get('jobs').value = job.id;
      showJob(job.id);
    } catch (error) { status(error.message); }
    finally { submitting = false; enable(); }
  };

  document.addEventListener('prisma-node-tools', ({detail}) => { if (detail === node) refresh(); });
  document.addEventListener('prisma-node-inputs', ({detail}) => {
    if (detail.node !== node || !inputKey || project !== openProject?.id) return;
    const received = Object.fromEntries(detail.ports.filter((port) => port.selected)
      .map((port) => [port.selected, port.available[port.selected]]));
    if (JSON.stringify(received) !== inputKey) {
      inputKey = '';
      selected.clear();
      picks();
      setPlan(null);
      refresh();
    }
  });
})();
