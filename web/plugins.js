(() => {
  const list = field('plugin-list');
  const status = field('plugin-list-status');
  const settings = field('plugin-settings');
  const form = field('plugin-settings-form');
  const settingsStatus = field('plugin-settings-status');
  const removed = field('plugin-removed');
  let sequence = 0;
  let settingsSequence = 0;
  let editing;
  let settingsTrigger;

  const fields = {models_dir: tr('底模目录'), tools_dir: tr('推理与训练工具目录'), downloads_dir: tr('安装包缓存目录'),
    pilot_dir: tr('旧实验目录（可选）'), legacy_media_dir: tr('旧版共享媒体目录（可选）'),
    base_url: tr('本机 ComfyUI 服务地址'), checkpoint: tr('Checkpoint 名称'), lora: tr('LoRA 名称（可选）')};

  function element(tag, text, className) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function action(label, run) {
    const button = element('button', label);
    button.type = 'button';
    button.onclick = run;
    return button;
  }

  async function api(name, body) {
    return (await request(`/api/plugins/${name}`, body)).json();
  }

  function closeSettings(restoreFocus = true) {
    settings.hidden = true;
    editing = null;
    ++settingsSequence;
    settingsTrigger?.setAttribute('aria-expanded', 'false');
    if (restoreFocus) settingsTrigger?.focus();
  }

  async function openSettings(plugin, trigger) {
    if (editing?.id === plugin.id) return closeSettings();
    settingsTrigger?.setAttribute('aria-expanded', 'false');
    editing = plugin;
    settingsTrigger = trigger;
    settingsTrigger.setAttribute('aria-expanded', 'true');
    const current = ++settingsSequence;
    field('plugin-settings-title').textContent = tr`${localizePrisma(plugin.title)} · 设置`;
    settingsStatus.classList.remove('error-text');
    settingsStatus.textContent = tr('正在读取设置…');
    settings.hidden = false;
    form.hidden = true;
    try {
      const result = await api('settings', {id: plugin.id});
      if (current !== settingsSequence) return;
      const inputs = result.fields.map((key) => {
        const label = element('label', fields[key] || key, 'studio-wide');
        const input = element('input');
        input.name = key;
        input.value = result.values[key] || '';
        input.spellcheck = false;
        label.append(input);
        return label;
      });
      field('plugin-settings-fields').replaceChildren(...inputs);
      form.hidden = !inputs.length;
      settingsStatus.textContent = inputs.length ? plugin.id === 'comfyui' ? tr('填写 ComfyUI 模型列表中的名称。保存后立即应用。')
        : tr('支持绝对路径和相对于工作区的路径。保存后重启 Prisma 应用。')
        : tr('此插件没有可编辑的设置。');
      (form.hidden ? field('plugin-settings-close') : form.querySelector('input'))?.focus();
    } catch (error) {
      if (current !== settingsSequence) return;
      settingsStatus.classList.add('error-text');
      settingsStatus.textContent = error.message;
    }
  }

  function display(result) {
    list.replaceChildren(...result.plugins.map((plugin) => {
      const title = localizePrisma(plugin.title);
      const row = element('li');
      row.dataset.plugin = plugin.id;
      const body = element('div');
      body.append(element('h3', title), element('p', localizePrisma(plugin.description)),
        element('p', new Intl.ListFormat(prismaLocale).format(plugin.nodes.map((node) => localizePrisma(node.title))), 'hint'));

      const actions = element('div', '', 'plugin-actions');
      const label = element('label', '', 'plugin-switch');
      const toggle = element('input');
      toggle.type = 'checkbox';
      toggle.setAttribute('role', 'switch');
      toggle.setAttribute('aria-label', tr`启用${title}`);
      toggle.checked = plugin.enabled;
      toggle.onchange = () => {
        const enabled = toggle.checked;
        toggle.checked = plugin.enabled;
        load('set-enabled', {id: plugin.id, enabled}, enabled ? tr('插件已启用。') : tr('插件已停用。'));
      };
      const state = element('span', plugin.enabled ? tr('已启用') : tr('已停用'));
      state.setAttribute('aria-hidden', 'true');
      label.append(toggle, state);
      const configure = action(tr('设置'), () => openSettings(plugin, configure));
      configure.setAttribute('aria-label', tr`设置${title}`);
      configure.setAttribute('aria-controls', 'plugin-settings');
      const expanded = editing?.id === plugin.id;
      configure.setAttribute('aria-expanded', String(expanded));
      if (expanded) settingsTrigger = configure;
      const remove = action(tr('删除'), () => {
        if (confirm(tr`从工作区删除「${title}」？插件节点会从路线图移除。已保存的项目成果和安装文件会保留。`)) {
          load('delete', {id: plugin.id}, tr('插件已删除，可从「已删除的插件」恢复。'));
        }
      });
      remove.className = 'plugin-delete';
      remove.setAttribute('aria-label', tr`删除${title}`);
      actions.append(label, configure, remove);
      row.append(body, actions);
      return row;
    }));
    const deleted = result.removed || [];
    removed.hidden = !deleted.length;
    field('plugin-removed-list').replaceChildren(...deleted.map((plugin) => {
      const row = element('li');
      row.append(element('strong', localizePrisma(plugin.title)),
        action(tr('恢复'), () => load('restore', {id: plugin.id}, tr('插件已恢复。可通过开关启用。'))));
      return row;
    }));
    if (editing && !result.plugins.some((plugin) => plugin.id === editing.id)) closeSettings(false);
    if (!openProject) syncNodeNavigation(result.nodes);
    document.dispatchEvent(new CustomEvent('prisma-plugins-change', {detail: result}));
  }

  async function load(method = 'list', data = {}, success = '') {
    const current = ++sequence;
    const pending = method !== 'list';
    const controls = () => field('plugin-manager').querySelectorAll('.plugin-list :is(button, input)');
    if (pending) for (const control of controls()) control.disabled = true;
    status.textContent = pending ? tr('正在更新插件…') : tr('正在读取插件…');
    status.classList.remove('error-text');
    try {
      const result = await api(method, data);
      if (current !== sequence) return;
      display(result);
      status.textContent = success || (result.plugins.length ? '' : tr('此工作区没有已注册的插件。'));
      if (pending) {
        document.dispatchEvent(new Event('prisma-pipeline-refresh'));
        const row = [...list.children].find((item) => item.dataset.plugin === data.id);
        (row?.querySelector('[role=switch]') || removed.querySelector('summary'))?.focus();
      }
    } catch (error) {
      if (current !== sequence) return;
      status.classList.add('error-text');
      status.textContent = error.message;
      for (const control of controls()) control.disabled = false;
    }
  }

  field('plugin-settings-close').onclick = () => closeSettings();
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (!editing) return;
    const current = settingsSequence;
    const button = form.querySelector('button[type=submit]');
    button.disabled = true;
    settingsStatus.classList.remove('error-text');
    try {
      const result = await api('save-settings', {id: editing.id, values: Object.fromEntries(new FormData(form))});
      if (current !== settingsSequence) return;
      for (const input of form.querySelectorAll('input')) input.value = result.values[input.name] || '';
      settingsStatus.textContent = result.restart_required ? tr('已保存。重启 Prisma 后应用路径。') : tr('已保存并应用。');
    } catch (error) {
      if (current !== settingsSequence) return;
      settingsStatus.classList.add('error-text');
      settingsStatus.textContent = error.message;
    } finally { button.disabled = false; }
  };

  document.addEventListener('prisma-view-change', ({detail}) => {
    if (detail === 'plugin-manager') load();
  });
  load();
})();
