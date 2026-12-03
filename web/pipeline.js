const requestNodeMethod = (() => {
  const kinds = {live: '已接通', partial: '手动处理', plan: '尚未接入', reference: '参考输入'};
  const nodeStateLabels = {unfinished: '未完成', waiting_upstream: '等待上游', waiting_processing: '等待处理',
    processing: '处理中', waiting_review: '等待审核', released: '已通过', skipped: '被跳过'};
  const resourceNames = {source: '原文', scenario: '剧本', cues: '演出', prompt: '提示词',
    asset: '素材', job: '任务', artifact: '产物', model: '模型', lora: 'LoRA',
    dataset: '数据集', revision: '项目版本', export: '导出', tool: '工具', script: '脚本',
    'work-style': '作品风格', 'scene-design': '场景背景', 'character-design': '角色', 'chapter-brief': '章节梗概'};
  let state;
  let catalog = [];
  let catalogKey = '';
  let catalogRequest = 0;
  let searchTimer;
  let requestNumber = 0;
  let busy = false;
  let showingRoadmap = false;
  let selectedNode = '';
  let mountedRoadmap = '';
  let nodesById = new Map();
  let mapEdges = [];
  let hoveredNode = '';
  let focusedNode = '';
  let activeStage = '';
  let mountedStage = '';
  let mountedPanels = [];
  const previewRequests = new WeakMap();
  let previewSequence = 0;
  const drafts = new Map();
  const outputs = new Map();
  const inputChoices = new Map();
  const graph = pipeline.querySelector('.flow-graph');
  const viewport = graph.parentElement;
  const stageView = field('pipeline-stage');
  const tools = field('stage-tools');
  const resultPanels = field('stage-result-panels');
  const runtimeForm = field('stage-runtime-form');
  const workflowDialog = field('workflow-dialog');
  let runtimeFormKey = '';
  let runtimeDetailKey = '';
  let candidateKey = '';
  let groupStepBusy = false;
  let workflowProject, workflowVersion, workflowPreview;
  let workflowRequest = 0;
  const hasGenericMethod = (definition) => definition?.method?.operation
    && !definition.panels?.length && !definition.steps?.length;
  let startNode = '';
  let locateOnEntry = true;
  const zoomLevels = [0.75, 0.9, 1, 1.15, 1.3, 1.5];
  let zoomIndex = 2;
  let mapProject;
  const mapViews = new Map();
  let neighborhoodKey = '';
  let previewKey = '';
  let renderedVersionKey = '';
  const compactTask = matchMedia('(max-width: 1199px)');

  const selected = () => selectedNode;
  const head = (node) => state?.nodes[node];
  const published = (node) => state?.published?.[node];
  const stageTitle = (node) => ({raw: '原文', scenario: '剧本 Scenario'})[node] || nodesById.get(node)?.title || node;
  const draftKey = () => `${openProject?.id}/${selected()}`;
  const incoming = (node) => state?.roadmap.edges.filter((edge) => edge.target === node) || [];
  const outgoing = (node) => (state?.roadmap.edges.filter((edge) => edge.source === node) || [])
    .filter((edge) => nodesById.get(node)?.parent_group || !nodesById.get(edge.target)?.parent_group);
  const release = (edge) => {
    const item = published(edge.source);
    return item?.status === 'released' && selectedInputs(edge.target).received[edge.source] === item.id ? item : null;
  };

  function selectedInputs(node) {
    const status = state?.statuses?.[node];
    const choices = inputChoices.get(`${openProject?.id}/${node}`) || {};
    const ports = (status?.ports || []).map((port) => ({
      ...port, selected: Object.hasOwn(port.available, choices[port.id] || '') ? choices[port.id] : port.selected,
    }));
    const received = Object.fromEntries(incoming(node).filter((edge) => edge.feedback && status?.received[edge.source])
      .map((edge) => [edge.source, status.received[edge.source]]));
    const bindings = {};
    for (const port of ports) {
      const option = port.options?.[port.selected];
      if (option) {
        const version = port.available[port.selected];
        received[option.source] = version;
        bindings[port.id] = {...option, version};
      }
    }
    return {ports, received, bindings, missing: ports.filter((port) => port.required && !port.selected)};
  }

  function inputVersionsChanged(node, item = head(node)) {
    if (!item) return false;
    const {received, bindings} = selectedInputs(node);
    const previous = item.inputs || {};
    return Object.keys(previous).length !== Object.keys(received).length
      || Object.entries(received).some(([source, id]) => previous[source] !== id)
      || (item.input_bindings && !sameBindings(item.input_bindings, bindings));
  }

  function sameBindings(left, right) {
    return Object.keys(left).length === Object.keys(right).length && Object.entries(right).every(([port, binding]) =>
      left[port]?.source === binding.source && left[port]?.output === binding.output && left[port]?.version === binding.version);
  }

  function nodeStatus(node) {
    const stored = state?.statuses?.[node]?.state || 'unfinished';
    const observed = currentOutput(node);
    const local = observed?.fromJob ? null : observed;
    const nodeToolsBusy = node === activeStage && field(nodesById.get(node)?.retry_control)?.dataset.busy === 'true';
    if (stored === 'processing' || local?.pending || nodeToolsBusy || requestLogWatchers.get(node)?.submitting) {
      return 'processing';
    }
    if (state?.statuses?.[node]?.missing.length) return stored;
    const version = head(node);
    const resource = node === activeStage && pickedResource();
    const selectedDraft = node === activeStage && (
      (resource && !version?.references.some((ref) => resourceKey(ref) === resourceKey(resource)))
      || (draft().content.trim() && draft().content.trim() !== (version?.content || ''))
      || (node === 'prompt' && field('image-prompt').value.trim() && version?.status !== 'released'));
    if (local?.reference || local?.references?.length || local?.captureProject || local?.output || selectedDraft
        || (!head(node) && readySnapshot(node))) return 'waiting_review';
    if (stored === 'released' && inputChoices.has(`${openProject?.id}/${node}`) && inputVersionsChanged(node)) {
      return 'waiting_processing';
    }
    return stored;
  }

  function element(tag, text, className) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function showMessage(text, error = false) {
    const message = field('stage-message');
    message.hidden = !text;
    message.textContent = text;
    message.classList.toggle('error-text', error);
  }

  function stageLink(node) {
    const link = element('a', stageTitle(node));
    link.href = `#stage-${node}`;
    return link;
  }

  function resourceList(refs, panel = field('stage-resource-preview')) {
    return refs.map((resource) => {
      const row = element('li');
      const link = element('a', `${resourceNames[resource.kind] || resource.kind} · ${resource.label}`);
      link.href = `#${panel.id}`;
      link.addEventListener('click', (event) => {
        event.preventDefault();
        previewResource(resource, panel);
      });
      row.append(link);
      return row;
    });
  }

  function scenarioPreview(panel, story, editable = false) {
    if (!Array.isArray(story?.chapters)) return false;
    const chapters = story.chapters;
    const scenes = chapters.flatMap((chapter) => chapter.scenes);
    panel.append(element('p', `${chapters.length} 章 · ${scenes.length} 场`, 'hint'));
    const append = (parent, chapter, lines) => {
      if (!lines.length) return;
      parent.append(element('h4', chapter.title || `第 ${chapter.id} 章`));
      for (const line of lines) parent.append(element('p', line.speaker ? `${line.speaker}：${line.text}` : line.text));
    };
    let remaining = 12;
    for (const chapter of chapters) {
      const lines = chapter.scenes.flatMap((scene) => scene.lines);
      append(panel, chapter, lines.slice(0, remaining));
      remaining -= Math.min(remaining, lines.length);
      if (remaining <= 0) break;
    }
    if (editable) {
      const full = element('a', '打开完整剧本');
      full.href = '#scene-panel';
      panel.append(full);
    } else if (scenes.reduce((count, scene) => count + scene.lines.length, 0) > 12) {
      const details = element('details');
      details.append(element('summary', '展开完整剧本'));
      details.addEventListener('toggle', () => {
        if (!details.open || details.childElementCount > 1) return;
        for (const chapter of chapters) append(details, chapter, chapter.scenes.flatMap((scene) => scene.lines));
      });
      panel.append(details);
    }
    return true;
  }

  async function previewResource(resource, panel = field('stage-resource-preview'), scroll = true) {
    const sequence = ++previewSequence;
    previewRequests.set(panel, sequence);
    const project = openProject?.id;
    panel.hidden = false;
    panel.replaceChildren(element('p', '正在读取产物…'));
    try {
      const response = await request('/api/images/library/item', {kind: resource.kind, id: resource.id});
      const item = await response.json();
      if (sequence !== previewRequests.get(panel) || project !== openProject?.id || !panel.isConnected) return;
      const meta = item.metadata;
      panel.replaceChildren(element('strong', item.label));
      const content = meta.text ?? meta.prompt ?? meta.scenario ?? meta.cues;
      const url = meta.url;
      if (typeof url === 'string' && url.startsWith('/api/')) {
        if (meta.category === 'images' || imageExtensions.test(meta.name || item.label)) {
          const image = element('img');
          image.src = url;
          image.alt = item.label;
          panel.append(image);
        } else if (audioExtensions.test(meta.name || item.label)) {
          const player = element('audio');
          player.src = url;
          player.controls = true;
          player.setAttribute('aria-label', item.label);
          panel.append(player);
        }
        const link = element('a', '打开文件');
        link.href = url;
        panel.append(link);
      }
      if (content != null && !(resource.kind === 'scenario' && scenarioPreview(panel, content))) panel.append(element('pre',
        typeof content === 'string' ? content : JSON.stringify(content, null, 2), 'stage-version-content'));
      if (meta.family) panel.append(element('p', `底模系列 · ${meta.family}`, 'hint'));
      if (scroll) panel.scrollIntoView({block: 'nearest'});
    } catch (error) {
      if (sequence === previewRequests.get(panel) && project === openProject?.id) {
        panel.replaceChildren(element('p', error.message, 'error-text'));
      }
    }
  }

  function renderVersion(item) {
    const block = document.createDocumentFragment();
    const version = element('p', `版本 ${item.id.slice(0, 10)} `, 'stage-version-id');
    version.title = item.id;
    const copy = element('button', '复制版本 ID', 'text-button');
    copy.type = 'button';
    copy.onclick = async () => {
      try { await navigator.clipboard.writeText(item.id); showMessage('已复制版本 ID。'); }
      catch (error) { showMessage(error.message, true); }
    };
    version.append(copy);
    block.append(version);
    if (inputVersionsChanged(selected(), item)) {
      block.append(element('p', '待复核 · 上游已提供新版本。', 'stage-changed-input'));
    }
    const recordedInputs = item.inputs || {};
    const currentInputs = selectedInputs(selected()).received;
    const sources = new Set([...Object.keys(recordedInputs), ...Object.keys(currentInputs)]);
    if (sources.size) {
      const details = element('details');
      details.append(element('summary', '对照输入版本'));
      const list = element('ul', '', 'stage-reference-list');
      const shortId = (id) => {
        const short = element('code', id ? id.slice(0, 10) : '无');
        if (id) short.title = id;
        return short;
      };
      for (const source of sources) {
        const row = element('li');
        const versions = element('span', '审核时 ');
        versions.append(shortId(recordedInputs[source]), ' · 当前 ', shortId(currentInputs[source]));
        row.append(stageLink(source), versions);
        list.append(row);
      }
      details.append(list);
      block.append(details);
    }
    if (item.content) block.append(element('pre', item.content, 'stage-version-content'));
    if (item.references.length) {
      const list = element('ul', '', 'stage-reference-list');
      list.append(...resourceList(item.references));
      block.append(list);
    }
    return block;
  }

  const approvedView = field('approved-assets');
  const approvedFilter = field('approved-filter');
  const approvedQuery = field('approved-query');
  const approvedList = field('approved-list');
  const approvedDetail = field('approved-detail');
  const approvedStatus = field('approved-status');
  let approvedItems = [];
  let approvedSelection = '';
  let approvedRequest = 0;
  let approvedDetailRequest = 0;
  const compactAssets = matchMedia('(max-width: 767px)');

  function approvedListView() {
    approvedView.removeAttribute('data-detail');
    ([...approvedList.querySelectorAll('button')].find((button) => button.dataset.version === approvedSelection)
      || approvedQuery).focus({preventScroll: true});
  }

  function approvedBack() {
    const button = element('button', '返回资产列表', 'text-button approved-back');
    button.type = 'button';
    button.onclick = approvedListView;
    return button;
  }

  async function showApproved(item, force = false) {
    const selection = item?.id || '';
    for (const button of approvedList.querySelectorAll('button')) {
      button.setAttribute('aria-pressed', String(button.dataset.version === selection));
    }
    if (!force && approvedSelection === selection && !approvedDetail.hidden) return;
    approvedSelection = selection;
    const sequence = ++approvedDetailRequest;
    approvedDetail.hidden = !item;
    approvedDetail.replaceChildren();
    if (!item) return;
    approvedDetail.append(approvedBack(), element('p', '正在读取成果…', 'hint'));
    const project = openProject.id;
    try {
      const response = await request('/api/pipeline/approved', {project_id: project, node: item.node});
      const result = await response.json();
      if (sequence !== approvedDetailRequest || project !== openProject?.id) return;
      const entry = result.items[0];
      if (entry?.id !== item.id) {
        approvedDetail.replaceChildren(approvedBack(), element('p', '成果版本已变更，请刷新列表。', 'hint'));
        return;
      }
      const heading = element('div', '', 'approved-detail-heading');
      heading.append(element('h2', entry.title), element('span', entry.needs_review ? '待复核' : '已通过',
        entry.needs_review ? 'approved-review' : 'approved-passed'));
      const actions = element('div', '', 'approved-actions');
      const open = element('a', '打开节点');
      open.href = `#stage-${entry.node}`;
      const retry = element('button', '退回修改');
      retry.type = 'button';
      retry.addEventListener('click', async () => {
        if (project !== openProject?.id || !confirm(`将「${entry.title}」退回修改？当前结果会停止向下游传递。`)) return;
        retry.disabled = true;
        try {
          await request('/api/pipeline/action', {project_id: project, node: entry.node, decision: 'withdraw', base: entry.current_version || entry.id});
          if (project === openProject?.id) {
            await refreshApproved();
            refresh();
          }
        } catch (error) {
          if (project === openProject?.id) approvedStatus.textContent = error.message;
        } finally {
          retry.disabled = false;
        }
      });
      actions.append(open, retry);
      const version = element('p', `版本 ${entry.id.slice(0, 10)} · ${new Date(entry.updated).toLocaleString('zh-CN')}`,
        'stage-version-id');
      version.title = entry.id;
      approvedDetail.replaceChildren(approvedBack(), heading, version, actions);
      if (entry.needs_review) approvedDetail.append(element('p', '直接上游的通过版本已变化。', 'hint'));
      if (entry.content) approvedDetail.append(element('pre', entry.content, 'stage-version-content'));
      if (entry.references.length) {
        const preview = element('div', '', 'stage-resource-preview approved-preview');
        preview.id = 'approved-preview';
        preview.hidden = true;
        const list = element('ul', '', 'stage-reference-list');
        list.append(...resourceList(entry.references, preview));
        approvedDetail.append(element('h3', '关联资源'), list, preview);
        const lead = entry.references.find(({kind}) => ['asset', 'artifact', 'source', 'scenario', 'prompt'].includes(kind));
        if (lead) previewResource(lead, preview, false);
      }
    } catch (error) {
      if (sequence === approvedDetailRequest && project === openProject?.id) {
        approvedDetail.replaceChildren(approvedBack(), element('p', error.message, 'error-text'));
      }
    }
  }

  function renderApproved(force = false) {
    const query = approvedQuery.value.trim().toLocaleLowerCase();
    const matches = approvedItems.filter((item) => (!approvedFilter.value || approvedFilter.value === item.node)
      && (!query || [item.title, item.id, item.content, ...item.references.flatMap((ref) => [ref.label, ref.id])]
        .some((value) => value.toLocaleLowerCase().includes(query))));
    approvedList.replaceChildren(...matches.map((item) => {
      const row = element('li');
      const button = element('button', '', 'approved-row');
      button.type = 'button';
      button.dataset.version = item.id;
      const heading = element('span', '', 'approved-row-heading');
      heading.append(element('strong', item.title));
      if (item.needs_review) heading.append(element('span', '待复核', 'approved-review'));
      const lead = item.references.find((ref) => ref.kind === 'asset') || item.references[0];
      const summary = lead?.label || item.content || `版本 ${item.id.slice(0, 10)}`;
      const more = item.references.length > 1 ? ` · 另有 ${item.references.length - 1} 项资源` : '';
      button.append(heading, element('span', summary + more, 'approved-row-summary'));
      button.addEventListener('click', () => {
        approvedView.dataset.detail = '';
        showApproved(item);
        if (compactAssets.matches) approvedDetail.focus({preventScroll: true});
      });
      row.append(button);
      return row;
    }));
    const empty = field('approved-empty');
    empty.hidden = matches.length > 0;
    field('approved-clear').hidden = !approvedItems.length || (!query && !approvedFilter.value);
    if (!matches.length) approvedView.removeAttribute('data-detail');
    empty.textContent = approvedItems.length ? '没有符合筛选条件的成果。' : '在任一制作节点点击「通过」，成果就会出现在这里。';
    approvedStatus.textContent = `${matches.length} 项成果`;
    const selected = matches.find((item) => item.id === approvedSelection) || matches[0];
    showApproved(selected, force);
  }

  async function refreshApproved() {
    const project = openProject?.id;
    if (!project || approvedView.hidden) return;
    const sequence = ++approvedRequest;
    field('approved-refresh').disabled = true;
    approvedStatus.textContent = '正在读取已通过成果…';
    field('approved-empty').hidden = true;
    try {
      const response = await request('/api/pipeline/approved', {project_id: project});
      const result = await response.json();
      if (sequence !== approvedRequest || project !== openProject?.id) return;
      approvedItems = result.items;
      const filter = approvedFilter.value;
      approvedFilter.replaceChildren(new Option('全部节点', ''),
        ...approvedItems.map((item) => new Option(item.title, item.node)));
      if (approvedItems.some((item) => item.node === filter)) approvedFilter.value = filter;
      renderApproved(true);
    } catch (error) {
      if (sequence === approvedRequest) approvedStatus.textContent = `无法读取成果。${error.message}`;
    } finally {
      if (sequence === approvedRequest) field('approved-refresh').disabled = false;
    }
  }

  field('approved-refresh').addEventListener('click', refreshApproved);
  approvedQuery.addEventListener('input', () => renderApproved());
  approvedFilter.addEventListener('change', () => renderApproved());
  field('approved-clear').onclick = () => {
    approvedQuery.value = approvedFilter.value = '';
    renderApproved();
    approvedQuery.focus();
  };

  function stageButton(node, className) {
    const button = element('button', '', `flow-node is-${node.kind || 'live'} ${className}`);
    button.type = 'button';
    button.dataset.node = node.id;
    button.title = stageTitle(node.id);
    const title = element('span', '', 'node-title');
    title.append(element('span', stageTitle(node.id)), element('span', '', 'stage-status'));
    button.append(title);
    return button;
  }

  function mountRoadmap() {
    const signature = JSON.stringify(state.roadmap);
    if (signature === mountedRoadmap) return;
    const nodes = state.roadmap.nodes.filter((item) => !item.parent_group);
    const roots = new Set(nodes.map((item) => item.id));
    const edges = state.roadmap.edges.filter((edge) => roots.has(edge.source) && roots.has(edge.target));
    field('flow-empty').hidden = Boolean(nodes.length);
    pipeline.querySelector('.flow-workbench').hidden = !nodes.length;
    for (const id of ['flow-list-toggle', 'flow-locate', 'flow-zoom-out', 'flow-zoom-in']) field(id).disabled = !nodes.length;
    syncNodeNavigation(nodes);
    const layout = layoutRoadmap({nodes, edges});
    nodesById = new Map(state.roadmap.nodes.map((node) => [node.id, node]));
    startNode = nodesById.has('raw') ? 'raw'
      : nodes.find(({id}) => !edges.some((edge) => edge.target === id && !edge.feedback))?.id || '';
    const svg = pipeline.querySelector('.flow-edges');
    graph.style.width = `${layout.width}px`;
    graph.style.height = `${layout.height}px`;
    svg.setAttribute('viewBox', `0 0 ${layout.width} ${layout.height}`);
    for (const path of mapEdges) path.remove();
    for (const button of graph.querySelectorAll('.graph-node')) button.remove();
    mapEdges = layout.paths.map(({source, target, feedback, path}) => {
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      line.classList.add('pipeline-edge');
      if (feedback) line.classList.add('is-feedback');
      line.dataset.from = source;
      line.dataset.to = target;
      line.setAttribute('d', path);
      svg.append(line);
      return line;
    });
    for (const node of nodes) {
      const box = layout.boxes.get(node.id);
      const button = stageButton(node, 'graph-node');
      Object.assign(button.style, {left: `${box.x}px`, top: `${box.y}px`,
        width: `${box.width}px`, height: `${box.height}px`});
      graph.append(button);
    }

    const table = field('flow-ledger-body');
    table.replaceChildren();
    const links = (neighbors, fallback) => {
      const list = element('p', '', 'stage-table-links');
      list.append(...(neighbors.length ? neighbors.map(stageLink) : [document.createTextNode(fallback)]));
      return list;
    };
    for (const node of nodes) {
      const row = table.insertRow();
      const heading = element('th');
      heading.scope = 'row';
      heading.append(stageButton(node, 'flow-table-node'));
      row.append(heading);
      row.insertCell().append(links(incoming(node.id).map((edge) => edge.source), '由作者提供'),
        document.createTextNode(node.input));
      row.insertCell().textContent = node.output;
      row.insertCell().append(links(outgoing(node.id).map((edge) => edge.target), '在此归档'));
    }
    mountedRoadmap = signature;
  }

  function locateNode(node, focus = false) {
    const button = graph.querySelector(`[data-node="${CSS.escape(node)}"]`);
    if (!button || !viewport.clientWidth) return false;
    const pad = 16;
    const scale = zoomLevels[zoomIndex];
    const left = Math.max(0, button.offsetLeft * scale - pad);
    const top = Math.max(0, button.offsetTop * scale - pad);
    viewport.scrollTo({left, top, behavior: 'instant'});
    if (focus) button.focus({preventScroll: true});
    return true;
  }

  function locateStart() {
    if (locateOnEntry && startNode && !field('projects').hidden && locateNode(startNode)) locateOnEntry = false;
  }

  function setMapZoom(index) {
    zoomIndex = index;
    graph.style.zoom = zoomLevels[index];
    field('flow-zoom-level').textContent = `${Math.round(zoomLevels[index] * 100)}%`;
    field('flow-zoom-out').disabled = index === 0;
    field('flow-zoom-in').disabled = index === zoomLevels.length - 1;
  }

  function changeMapZoom(step) {
    const index = Math.min(zoomLevels.length - 1, Math.max(0, zoomIndex + step));
    const ratio = zoomLevels[index] / zoomLevels[zoomIndex];
    const left = viewport.scrollLeft * ratio;
    const top = viewport.scrollTop * ratio;
    setMapZoom(index);
    viewport.scrollTo(left, top);
  }

  field('flow-zoom-out').onclick = () => changeMapZoom(-1);
  field('flow-zoom-in').onclick = () => changeMapZoom(1);
  field('flow-locate').onclick = () => locateNode(nodesById.has(selected()) ? selected() : startNode, true);
  field('flow-list-toggle').onclick = (event) => {
    const list = field('flow-list');
    list.hidden = !list.hidden;
    event.currentTarget.setAttribute('aria-expanded', String(!list.hidden));
    if (!list.hidden) list.querySelector('button')?.focus();
  };
  field('flow-list').addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    field('flow-list-toggle').click();
    field('flow-list-toggle').focus();
  });
  new ResizeObserver(locateStart).observe(viewport);

  function updateMap() {
    for (const line of mapEdges) {
      line.classList.toggle('is-released', Boolean(release({source: line.dataset.from, target: line.dataset.to})));
      line.classList.toggle('is-related', [line.dataset.from, line.dataset.to].includes(selected()));
    }
    if (state) {
      const start = field('flow-start');
      start.hidden = !startNode;
      start.href = `#stage-${startNode}`;
      start.textContent = startNode === 'raw' ? raw.value.trim() ? '审核原文' : '录入原文' : `打开${stageTitle(startNode)}`;
      const shortcuts = field('flow-shortcuts');
      const targets = state.roadmap.nodes.filter((node) => !node.parent_group && node.id !== startNode && node.kind !== 'plan'
        && (node.panels?.length || node.steps?.length || hasGenericMethod(node))
        && ['waiting_review', 'waiting_processing'].includes(nodeStatus(node.id)));
      const signature = targets.map((node) => node.id).join(',');
      if (shortcuts.dataset.targets !== signature) {
        shortcuts.dataset.targets = signature;
        shortcuts.replaceChildren(...targets.map((node) => {
          const link = stageLink(node.id);
          link.className = 'route-step';
          return link;
        }));
      }
      shortcuts.parentElement.hidden = !targets.length;
      locateStart();
    }
    for (const button of pipeline.querySelectorAll('.flow-node')) {
      renderNodeStatus(button.querySelector('.stage-status'), button.dataset.node);
      button.setAttribute('aria-pressed', String(button.dataset.node === selected()));
    }
    updateNeighborhood();
  }

  function readySnapshot(node) {
    const snapshot = nodesById.get(node)?.snapshot;
    return Boolean(state && snapshot && pipelineAvailableSnapshots[snapshot]);
  }

  function currentOutput(node) {
    const item = outputs.get(node);
    return item?.fingerprint && item.fingerprint !== editorFingerprint() ? null : item;
  }

  function renderNodeStatus(badge, node) {
    const status = nodeStatus(node);
    const value = nodeStateLabels[status];
    badge.textContent = value;
    badge.dataset.status = status;
    const button = badge.closest('.flow-node');
    if (button) {
      button.dataset.flowStatus = status;
      button.title = `${stageTitle(node)} · ${value}`;
      if (button.classList.contains('stage-mini-node')) {
        button.setAttribute('aria-label', button.title + (button.dataset.neighbor === 'focus' ? ' · 当前节点' : ''));
      }
    }
  }

  function updateNeighborhood() {
    const id = hoveredNode || focusedNode;
    const active = Boolean(state && nodesById.has(id));
    const upstream = new Set();
    const downstream = new Set();
    for (const line of mapEdges) {
      const {from, to} = line.dataset;
      const enters = active && to === id;
      const leaves = active && from === id;
      line.classList.toggle('is-neighbor', enters || leaves);
      line.classList.toggle('is-upstream', enters);
      line.classList.toggle('is-downstream', leaves);
      if (enters) upstream.add(from);
      if (leaves) downstream.add(to);
    }
    graph.classList.toggle('has-neighborhood', active);
    field('flow-neighborhood-legend').hidden = !active;
    field('flow-neighborhood-both').hidden = ![...upstream].some((node) => downstream.has(node));
    for (const button of graph.querySelectorAll('.graph-node')) {
      const node = button.dataset.node;
      const before = upstream.has(node);
      const after = downstream.has(node);
      if (active && node === id) button.dataset.neighbor = 'focus';
      else if (before && after) button.dataset.neighbor = 'both';
      else if (before) button.dataset.neighbor = 'upstream';
      else if (after) button.dataset.neighbor = 'downstream';
      else delete button.dataset.neighbor;
    }
  }

  function graphNode(target) {
    return target instanceof Element ? target.closest('.graph-node') : null;
  }

  graph.addEventListener('pointerover', (event) => {
    if (event.pointerType === 'touch') return;
    const node = graphNode(event.target);
    if (!node || node.dataset.node === hoveredNode) return;
    hoveredNode = node.dataset.node;
    updateNeighborhood();
  });
  graph.addEventListener('pointerout', (event) => {
    const node = graphNode(event.target);
    if (!node || node.dataset.node !== hoveredNode) return;
    const next = graphNode(event.relatedTarget);
    if (next === node) return;
    hoveredNode = next?.dataset.node || '';
    updateNeighborhood();
  });
  graph.addEventListener('focusin', (event) => {
    const node = graphNode(event.target);
    if (!node?.matches(':focus-visible')) return;
    focusedNode = node.dataset.node;
    updateNeighborhood();
  });
  graph.addEventListener('focusout', (event) => {
    if (graphNode(event.target)?.dataset.node !== focusedNode) return;
    focusedNode = '';
    updateNeighborhood();
  });

  function updateActivity() {
    const node = nodesById.get(selected());
    if (!node || !state || !activeStage) return;
    const summary = pipelineSummaries[node.activity || node.snapshot] || kinds[node.kind || 'live'];
    const snapshot = {source: '原文', scenario: '剧本', assets: '项目素材', cues: '演出绑定'}[node.snapshot];
    const status = nodeStatus(node.id);
    const inputs = selectedInputs(node.id);
    const missing = inputs.missing.map((port) => port.title);
    const blocked = field('stage-blocked');
    const unavailable = node.available === false;
    const blockedKey = [node.id, unavailable, missing, inputs.missing.flatMap((port) => port.sources)].join(':');
    blocked.hidden = !missing.length && !unavailable;
    if (blocked.dataset.key !== blockedKey) {
      blocked.dataset.key = blockedKey;
      const title = unavailable ? '所需的节点类型版本不可用。请在插件管理中启用或恢复对应版本。'
        : node.id === 'scenario' ? '先通过原文，才能生成或导入剧本。'
        : `还需要${missing.join('、')}。`;
      const links = element('div', '', 'stage-table-links');
      for (const source of new Set(inputs.missing.flatMap((port) =>
        port.sources.map((option) => port.options?.[option]?.source || option)))) {
        const link = stageLink(source);
        link.textContent = `去${stageTitle(source)}节点`;
        links.append(link);
      }
      blocked.replaceChildren(element('p', title), links);
    }
    field('flow-detail-state').textContent = summary;
    const targets = outgoing(node.id).map((edge) => edge.target);
    const retryTool = field(node.retry_control);
    const retryHint = node.id === 'scenario' ? '重试会使用本页参数重新生成剧本。'
      : retryTool && !retryTool.disabled ? `重试会再次执行「${retryTool.textContent.trim()}」。`
      : snapshot && readySnapshot(node.id) ? `重试会重新载入项目中的${snapshot}。`
      : '重试后可调整本页的内容或产物。';
    const delivery = targets.length === 1 ? `通过后发送到${stageTitle(targets[0])}。`
      : targets.length ? `通过后发送到 ${targets.length} 个直接下游。` : '通过后归档此成果。';
    const guidance = {
      unfinished: '请先准备可审核的成果。',
      waiting_upstream: `补齐${missing.join('、')}后可继续。`,
      waiting_processing: '完成制作后可以审核成果。',
      processing: '任务处理中，完成后可以审核成果。',
      waiting_review: delivery,
      released: `版本 ${head(node.id)?.id.slice(0, 10) || ''} 已通过。`,
      skipped: '直接下游已使用其他输入完成，本节点暂无需提供产物。',
    };
    const passable = !missing.length && !busy && status !== 'processing' && Object.keys(passPayload()).length > 0;
    field('stage-next-step').textContent = missing.length ? guidance.waiting_upstream
      : status === 'waiting_review' && !passable ? '请先选用或生成可审核的成果。' : guidance[status];
    field('stage-retry-hint').textContent = retryHint;
    const links = field('stage-delivery-links');
    const delivered = head(node.id)?.status === 'released' ? [...new Set(targets)] : [];
    const deliveryKey = `${node.id}:${head(node.id)?.id || ''}:${delivered.join(',')}`;
    if (links.dataset.key !== deliveryKey) {
      links.dataset.key = deliveryKey;
      links.replaceChildren(...delivered.map(stageLink));
    }
    stageView.dataset.taskState = status;
    field('stage-task-tools').hidden = unavailable || Boolean(missing.length);
    field('stage-task-output').hidden = Boolean(missing.length && !head(node.id));
    field('stage-pass').classList.toggle('primary', status === 'waiting_review' && passable);
    if (node.id === 'scenario') {
      const review = ['waiting_review', 'released'].includes(status);
      const parameters = field('scenario-tool-parameters');
      if (parameters.dataset.review !== String(review)) {
        parameters.dataset.review = String(review);
        parameters.open = !review;
        field('scenario-panel').open = !review;
        field('scene-panel').open = false;
      }
      field('draft').classList.toggle('primary', !missing.length && !review);
      field('stage-output-heading').textContent = scenario.value || head(node.id)?.references.some(({kind}) => kind === 'scenario')
        ? '剧本预览' : '本节点成果';
    } else field('stage-output-heading').textContent = '本节点成果';
    arrangeTask();
  }

  function arrangeTask() {
    const task = stageView.querySelector('.node-task');
    const output = field('stage-task-output');
    const review = ['waiting_review', 'released'].includes(stageView.dataset.taskState);
    const previewFirst = review && compactTask.matches && selected() !== 'raw';
    if ((task.firstElementChild === output) !== previewFirst) {
      task.prepend(previewFirst ? output : field('stage-task-tools'));
    }
  }

  compactTask.addEventListener('change', arrangeTask);

  function svgElement(tag, attrs = {}, content = '') {
    const item = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [name, value] of Object.entries(attrs)) item.setAttribute(name, value);
    if (content) item.textContent = content;
    return item;
  }

  function renderNeighborhood(node) {
    const inputs = selectedInputs(node);
    const upstream = incoming(node);
    const downstream = outgoing(node);
    const missingSources = inputs.missing.flatMap((port) => port.sources);
    const upstreamEdge = upstream.find(({source}) => missingSources.includes(source))
      || upstream.find(({source}) => inputs.received[source]) || upstream[0];
    const downstreamEdge = downstream[0];
    const lineup = [
      ...(upstreamEdge ? [[upstreamEdge.source, 'upstream']] : []),
      [node, 'focus'],
      ...(downstreamEdge ? [[downstreamEdge.target, 'downstream']] : []),
    ];
    const key = JSON.stringify([node, upstream, downstream, lineup, inputs.received,
      [...upstream, ...downstream].map((edge) => Boolean(release(edge)))]);
    if (key === neighborhoodKey) return;
    neighborhoodKey = key;
    const boxWidth = 148;
    const boxHeight = 60;
    const gap = 40;
    const pad = 4;
    const height = boxHeight + 2 * pad;
    const mid = height / 2;
    const width = lineup.length * boxWidth + (lineup.length - 1) * gap + 2 * pad;
    const container = field('stage-neighborhood');
    container.style.width = `${width}px`;
    container.style.height = `${height}px`;
    container.setAttribute('aria-label', `直接上游 ${upstream.length} 个，当前节点 ${stageTitle(node)}，直接下游 ${downstream.length} 个`);
    container.replaceChildren();
    const svg = svgElement('svg', {class: 'flow-edges stage-mini-edges',
      viewBox: `0 0 ${width} ${height}`, 'aria-hidden': 'true'});
    const defs = svgElement('defs');
    for (const [id, style] of [['stage-arrow-live', 'edge-arrow-released'], ['stage-arrow-plan', 'edge-arrow-pending']]) {
      const marker = svgElement('marker', {id, markerUnits: 'userSpaceOnUse', markerWidth: 10, markerHeight: 10,
        refX: 9, refY: 5, orient: 'auto'});
      marker.append(svgElement('path', {class: style, d: 'M0 0 L10 5 L0 10 Z'}));
      defs.append(marker);
    }
    svg.append(defs);
    container.append(svg);

    const addNode = (id, x, y, relation) => {
      const button = stageButton(nodesById.get(id), 'graph-node stage-mini-node');
      Object.assign(button.style, {left: `${x}px`, top: `${y - boxHeight / 2}px`,
        width: `${boxWidth}px`, height: `${boxHeight}px`});
      button.dataset.neighbor = relation;
      button.setAttribute('aria-pressed', String(relation === 'focus'));
      renderNodeStatus(button.querySelector('.stage-status'), id);
      container.append(button);
    };

    for (const [index, [id, relation]] of lineup.entries()) {
      const x = pad + index * (boxWidth + gap);
      if (index) {
        const edge = relation === 'focus' ? upstreamEdge : downstreamEdge;
        svg.append(svgElement('path', {d: `M${x - gap} ${mid} H${x - 1}`,
          class: `pipeline-edge stage-mini-edge${release(edge) ? ' is-released' : ''}`}));
      }
      addNode(id, x, mid, relation);
    }
    const reveal = container.querySelector('[data-neighbor="focus"]');
    const scroll = container.parentElement;
    if (reveal && scroll.clientWidth) {
      if (missingSources.length && upstreamEdge) scroll.scrollLeft = 0;
      else if (reveal.offsetLeft + boxWidth > scroll.clientWidth + scroll.scrollLeft
          || reveal.offsetLeft < scroll.scrollLeft) {
        scroll.scrollLeft = reveal.offsetLeft - pad;
      }
    }
    const toggle = field('stage-neighbors-toggle');
    toggle.hidden = !upstream.length && !downstream.length;
    toggle.dataset.label = downstream.length > 1 ? `其余 ${downstream.length - 1} 个下游` : '查看关系';
    if (toggle.getAttribute('aria-expanded') !== 'true') toggle.textContent = toggle.dataset.label;
    const links = field('stage-neighbor-links');
    links.replaceChildren();
    for (const [label, edges, idKey] of [['上游', upstream, 'source'], ['下游', downstream, 'target']]) {
      if (!edges.length) continue;
      const group = element('div', '', 'stage-neighbor-group');
      group.append(element('strong', label), ...[...new Set(edges.map((edge) => edge[idKey]))].map(stageLink));
      links.append(group);
    }
  }

  function showNeighborhoodDetails(open) {
    const toggle = field('stage-neighbors-toggle');
    toggle.setAttribute('aria-expanded', String(open));
    toggle.textContent = open ? '收起关系' : toggle.dataset.label || '查看关系';
    field('stage-neighbor-details').hidden = !open;
    field('stage-tools-link').hidden = !open;
  }

  field('stage-neighbors-toggle').onclick = () => showNeighborhoodDetails(field('stage-neighbor-details').hidden);
  field('stage-tools-link').onclick = () => {
    showNeighborhoodDetails(false);
    const target = field('stage-task-tools').hidden
      ? field('stage-blocked').querySelector('a') : field('stage-tools-heading');
    target?.focus({preventScroll: true});
    target?.scrollIntoView({block: 'nearest'});
  };

  function renderInputs(node) {
    const inputs = selectedInputs(node);
    nodeInputs = [...new Map(Object.values(inputs.bindings).flatMap(({source, output}) => {
      const item = published(source);
      const refs = item?.outputs ? item.outputs[output] : item?.references;
      return (refs || []).map((ref) => [resourceKey(ref), ref]);
    })).values()];
    const list = field('stage-input-ports');
    list.hidden = !inputs.ports.length;
    const focused = document.activeElement?.dataset.inputPort;
    list.replaceChildren(...inputs.ports.map((port) => {
      const row = element('li');
      const label = element('strong', port.title);
      row.append(label);
      const ready = Object.keys(port.available);
      const sourceLabel = (option) => {
        const edge = port.options?.[option];
        return edge ? `${stageTitle(edge.source)} · ${edge.output}` : stageTitle(option);
      };
      if (ready.length > 1) {
        const select = element('select');
        select.dataset.inputPort = port.id;
        select.setAttribute('aria-label', `${port.title}来源`);
        select.append(...ready.map((source) => new Option(
          `${sourceLabel(source)} · ${port.available[source].slice(0, 10)}`, source)));
        select.value = port.selected;
        select.addEventListener('change', () => {
          inputChoices.set(draftKey(), {...inputChoices.get(draftKey()), [port.id]: select.value});
          renderInputs(node);
          if (nodesById.get(node)?.panels?.includes('production-media-tools')) {
            document.dispatchEvent(new CustomEvent('prisma-production-workbench', {detail: {node, project_id: openProject.id,
              definition: nodesById.get(node).definition_id || node,
              input_sources: inputSourceChoices(node), bindings: selectedInputs(node).bindings}}));
          }
          updateNodeStatuses();
        });
        row.append(select);
      } else {
        const source = ready[0];
        const note = source ? `已收到 ${sourceLabel(source)} · ${port.available[source].slice(0, 10)}`
          : port.required ? `等待 ${port.sources.map(sourceLabel).join(' 或 ') || '可用来源'}` : '可选';
        row.append(element('span', note, 'stage-version-id'));
      }
      return row;
    }));
    if (focused) list.querySelector(`[data-input-port="${CSS.escape(focused)}"]`)?.focus();
    document.dispatchEvent(new CustomEvent('prisma-node-inputs', {detail: {node, ports: inputs.ports}}));
    if (node === 'export') updateWorkspaceStatus();
    renderNeighborhood(node);
  }

  document.addEventListener('prisma-select-input', ({detail}) => {
    const key = `${openProject?.id}/${detail.node}`;
    inputChoices.set(key, {...inputChoices.get(key), [detail.port]: detail.source});
    if (activeStage === detail.node) {
      renderInputs(detail.node);
      updateNodeStatuses();
    }
  });

  function draft() {
    const key = draftKey();
    if (!drafts.has(key)) {
      const item = head(selected());
      drafts.set(key, {content: item?.content || ''});
    }
    return drafts.get(key);
  }

  function passPayload() {
    const node = selected();
    const live = currentOutput(node);
    const previous = head(node);
    const inputsChanged = inputVersionsChanged(node, previous);
    const content = draft().content.trim();
    const payload = content ? {content} : {};
    const status = state?.statuses[node];
    if (nodesById.get(node)?.group) return status?.group_ready ? {references: []} : {};
    if (live?.runId) payload.run_id = live.runId;
    if (status?.pending_run && sameBindings(status.bindings, selectedInputs(node).bindings)) {
      payload.run_id = status.pending_run;
    }
    const resource = pickedResource();
    if (nodesById.get(node)?.required_output === 'image' && !resource && !live?.reference && !live?.references?.length && !payload.run_id
        && previous?.status !== 'released') return {};
    if (resource) payload.references = [{kind: resource.kind, id: resource.id}];
    else if (node === 'scenario' && live?.reference) payload.references = [live.reference];
    else if (live?.captureProject || (readySnapshot(node) && !inputsChanged)) payload.capture_project = true;
    else if (node === 'prompt' && field('image-prompt').value.trim()) {
      payload.output = {prompt: field('image-prompt').value, negative: field('image-negative').value};
    } else if (node === 'online') {
      const ref = providerCatalog.defaults.image;
      if (ref) payload.references = [{kind: 'model', id: `${ref.provider_id}:${ref.model}`}];
    } else if (live?.references?.length) payload.references = live.references;
    else if (live?.reference) payload.references = [live.reference];
    else if (live?.output) payload.output = live.output;
    else if (head(node)?.status === 'pending' && head(node).references.length) {
      payload.references = head(node).references;
    }
    if (previous && inputsChanged && !live && !resource && !payload.run_id
        && draft().content === previous.content) return {};
    return payload;
  }

  function updateButtons() {
    if (!state || !activeStage || !nodesById.has(selected())) return;
    const resource = pickedResource();
    const status = nodeStatus(selected());
    const running = status === 'processing' || stageView.querySelector('[data-busy=true]');
    const blocked = selectedInputs(selected()).missing.length > 0 || nodesById.get(selected())?.available === false;
    field('stage-runtime-start').disabled = busy || blocked || Boolean(running);
    tools.inert = blocked;
    resultPanels.inert = blocked;
    for (const choice of field('stage-input-ports').querySelectorAll('select')) choice.disabled = busy || Boolean(running);
    field('stage-retry').disabled = busy || Boolean(running) || blocked;
    field('stage-pass').disabled = busy || Boolean(running) || blocked || status === 'released'
      || !Object.keys(passPayload()).length;
    field('stage-view-resource').disabled = !resource;
    field('stage-use-lora').hidden = resource?.kind !== 'lora';
    field('stage-use-lora').disabled = busy;
  }

  function resourceKey({kind, id}) {
    return `${kind}:${id}`;
  }

  function pickedResource() {
    const key = field('stage-resource').value;
    return catalog.find((item) => resourceKey(item) === key);
  }

  async function loadResources() {
    if (!state || !activeStage || !nodesById.has(selected()) || !openProject) return;
    const node = selected();
    const query = field('stage-resource-query').value.trim();
    const key = `${draftKey()}|${query}`;
    if (key === catalogKey) return;
    catalogKey = key;
    const sequence = ++catalogRequest;
    const select = field('stage-resource');
    const old = select.value;
    const status = field('stage-resource-status');
    catalog = [];
    select.replaceChildren(new Option('正在查找资源…', ''));
    status.textContent = '';
    updateButtons();
    try {
      const response = await request('/api/pipeline/reusable', {...projectScope(), node, query});
      const result = await response.json();
      if (sequence !== catalogRequest || key !== catalogKey || node !== selected()) return;
      catalog = result.items;
      select.replaceChildren(new Option(catalog.length ? '请选择产物' : '没有匹配的产物', ''),
        ...catalog.map((item) => new Option(`${resourceNames[item.kind] || item.kind} · ${item.label}${item.shared ? ' · 共享' : ''}`,
          resourceKey(item))));
      if (catalog.some((item) => resourceKey(item) === old)) select.value = old;
      updateButtons();
      updateNodeStatuses();
    } catch (error) {
      if (sequence !== catalogRequest) return;
      select.replaceChildren(new Option('资源列表读取失败', ''));
      status.textContent = error.message;
      catalogKey = '';
    }
  }

  function restorePanels() {
    for (const {panel, marker, wasOpen} of mountedPanels) {
      marker.replaceWith(panel);
      if (panel instanceof HTMLDetailsElement) panel.open = wasOpen;
    }
    mountedPanels = [];
    mountedStage = '';
    nodeInputs = [];
  }

  function mountPanels(definition) {
    if (mountedStage === definition.id) return false;
    restorePanels();
    const panels = [...(definition.steps || []).map((step) => step.panel), ...(definition.panels || [])];
    for (const id of panels) {
      const panel = field(id);
      if (!panel) continue;
      const marker = document.createComment(`位置 · ${id}`);
      panel.before(marker);
      mountedPanels.push({panel, marker, wasOpen: panel.open});
      const area = definition.panel_areas?.[id];
      (area === 'results' ? resultPanels : tools).append(panel);
      panel.classList.toggle('stage-wide-panel', area === 'wide');
      if (panel instanceof HTMLDetailsElement) panel.open = true;
    }
    mountedStage = definition.id;
    stageView.dataset.node = definition.id;
    field('stage-manual').hidden = Boolean(mountedPanels.length || hasGenericMethod(definition) || definition.group);
    return true;
  }

  function inputSourceChoices(node) {
    return Object.fromEntries(selectedInputs(node).ports.filter((port) => port.selected)
      .map((port) => [port.id, port.selected]));
  }

  function renderGroup(definition) {
    const group = definition.group;
    const panel = field('stage-group-view');
    const parent = field('stage-group-parent');
    parent.hidden = !definition.parent_group;
    parent.replaceChildren(...(definition.parent_group ? [stageLink(definition.parent_group)] : []));
    panel.hidden = !group;
    if (!group) return;
    const members = group.members.map((id) => {
      const item = element('li');
      const badge = element('span', '', 'stage-status');
      renderNodeStatus(badge, id);
      item.append(stageLink(id), badge);
      return item;
    });
    field('stage-group-members').replaceChildren(...members);
    const disabled = groupStepBusy || selectedInputs(definition.id).missing.length > 0;
    field('stage-group-next').disabled = disabled;
    field('stage-group-run').disabled = disabled;
  }

  async function groupStep(run) {
    const node = selected();
    const project = openProject.id;
    if (groupStepBusy || !nodesById.get(node)?.group) return;
    groupStepBusy = true;
    renderGroup(nodesById.get(node));
    try {
      const path = run ? 'group-step' : 'group-next';
      const response = await request(`/api/pipeline/${path}`, {project_id: project, node,
        input_sources: inputSourceChoices(node)});
      const result = await response.json();
      if (openProject?.id !== project || activeStage !== node) return;
      if (result.node !== node) {
        inputChoices.set(`${project}/${result.node}`, result.input_sources || {});
        location.hash = `stage-${result.node}`;
        await refresh();
      } else {
        showMessage('内部步骤已完成，可查看公开输出。');
      }
    } catch (error) {
      if (openProject?.id === project && activeStage === node) showMessage(error.message, true);
    } finally {
      groupStepBusy = false;
      if (nodesById.has(activeStage)) renderGroup(nodesById.get(activeStage));
    }
  }
  field('stage-group-next').onclick = () => groupStep(false);
  field('stage-group-run').onclick = () => groupStep(true);

  function previewJob(id, container, stillCurrent, onPick) {
    return fetch(`/api/images/jobs/${encodeURIComponent(id)}`)
      .then((response) => {
        if (!response.ok) throw new Error('无法读取立绘任务。');
        return response.json();
      }).then((job) => {
        if (!stillCurrent()) return;
        container.replaceChildren(...(job.images || []).map((item) => {
          const figure = element('figure');
          const image = element('img');
          image.src = item.url || `/api/images/files/${encodeURIComponent(id)}/images/${encodeURIComponent(item.name)}`;
          image.alt = item.label || item.name;
          const caption = element('figcaption', item.label || item.name);
          figure.append(image, caption);
          if (onPick) {
            const button = element('button', '选用候选');
            button.type = 'button';
            button.onclick = () => onPick(item.name);
            caption.append(button);
          }
          return figure;
        }));
        return job;
      }).catch((error) => { if (stillCurrent()) container.textContent = error.message; });
  }

  function renderPortraitChoices(definition) {
    const character = field('stage-runtime-character');
    const kind = definition.definition_id;
    field('stage-runtime-character-field').hidden = kind !== 'portrait-compose';
    if (kind === 'portrait-compose') {
      const binding = selectedInputs(definition.id).bindings.characters;
      const item = binding && published(binding.source);
      const refs = item && (item.outputs?.[binding.output] || item.references);
      const key = JSON.stringify([runtimeFormKey, binding?.version]);
      if (key !== character.dataset.key) {
        character.dataset.key = key;
        character.replaceChildren(new Option('选择角色', ''), ...(refs || [])
          .filter((ref) => ref.kind === 'character-design').map((ref) => new Option(ref.label, ref.id)));
        if (character.options.length === 2) character.selectedIndex = 1;
      }
    }
    const gallery = field('stage-runtime-picks');
    gallery.hidden = kind !== 'portrait-select';
    if (gallery.hidden) { candidateKey = ''; return; }
    const binding = selectedInputs(definition.id).bindings.candidates;
    const id = binding && published(binding.source)?.output_values?.[binding.output]?.job_id;
    const key = JSON.stringify([runtimeFormKey, id]);
    if (candidateKey === key) return;
    candidateKey = key;
    gallery.replaceChildren();
    if (id) previewJob(id, gallery, () => candidateKey === key, (name) => {
      const args = field('stage-runtime-arguments');
      try {
        args.value = JSON.stringify({...mapping(args.value, '运行参数'), name}, null, 2);
        runtimeForm.requestSubmit();
      } catch (error) {
        showMessage(error.message, true);
      }
    });
  }

  function renderRuntime(definition) {
    const generic = hasGenericMethod(definition);
    runtimeForm.hidden = !generic;
    const formKey = [state.project_id, definition.id, state.graph_revision].join('/');
    if (generic && formKey !== runtimeFormKey) {
      runtimeFormKey = formKey;
      field('stage-runtime-arguments').value = JSON.stringify(definition.parameters || {}, null, 2);
      const schema = field('stage-runtime-schema');
      schema.textContent = '';
      request('/api/pipeline/describe', {project_id: state.project_id, node: definition.id})
        .then((response) => response.json())
        .then((data) => {
          if (runtimeFormKey !== formKey) return;
          const spec = data.method.arguments[definition.method.operation];
          if (spec) {
            const {project_id, ...properties} = spec.properties;
            schema.textContent = JSON.stringify({...spec, properties,
              required: spec.required.filter((name) => name !== 'project_id')}, null, 2);
          }
        }).catch((error) => {
          if (runtimeFormKey === formKey) schema.textContent = error.message;
        });
    }
    renderPortraitChoices(definition);
    const run = state.statuses[definition.id]?.run;
    const details = field('stage-runtime-details');
    details.hidden = !generic || !run;
    if (details.hidden) { runtimeDetailKey = ''; return; }
    const key = [formKey, run.id, run.state, run.job_state].join('/');
    if (runtimeDetailKey === key) return;
    runtimeDetailKey = key;
    details.open = true;
    const labels = {running: '运行中', completed: '已完成', interrupted: '已中断', failed: '失败',
      queued: '任务排队中', cancelling: '正在取消', done: '已完成', cancelled: '已取消'};
    field('stage-runtime-status').textContent = `${run.id} · ${labels[run.job_state || run.state]}`;
    const output = field('stage-runtime-result');
    const jobGallery = field('stage-runtime-gallery');
    const log = field('stage-runtime-log');
    output.textContent = '';
    jobGallery.replaceChildren();
    log.hidden = true;
    if (run.state !== 'completed') return;
    request('/api/pipeline/run-read', {project_id: state.project_id, run_id: run.id})
      .then((response) => response.json())
      .then((data) => {
        if (runtimeDetailKey !== key) return;
        output.textContent = JSON.stringify(data.result, null, 2);
        if (data.job_id) previewJob(data.job_id, jobGallery, () => runtimeDetailKey === key).then((job) => {
          if (!job || runtimeDetailKey !== key) return;
          log.hidden = !job.log;
          log.querySelector('pre').textContent = job.log || '';
          if (job.error) field('stage-runtime-status').textContent = job.error;
        });
      }).catch((error) => {
        if (runtimeDetailKey === key) output.textContent = error.message;
      });
  }

  runtimeForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const node = selected();
    const project = openProject?.id;
    const button = field('stage-runtime-start');
    if (!project || button.disabled || !hasGenericMethod(nodesById.get(node))) return;
    button.dataset.busy = 'true';
    updateButtons();
    showMessage('正在运行节点…');
    try {
      const args = mapping(field('stage-runtime-arguments').value, '运行参数');
      const character = field('stage-runtime-character');
      if (nodesById.get(node)?.definition_id === 'portrait-compose' && character.value) args.character_id = character.value;
      await requestNodeMethod(node, {...args, project_id: project});
      await refresh();
      if (activeStage === node && openProject?.id === project) showMessage('运行已登记，可在成果区查看。');
    } catch (error) {
      if (activeStage === node && openProject?.id === project) showMessage(error.message, true);
    } finally {
      delete button.dataset.busy;
      updateButtons();
    }
  });

  function updateWorkflowDialog(result, preview = '') {
    workflowVersion = result.active || '';
    workflowPreview = preview;
    const text = JSON.stringify(result.graph, null, 2);
    const editor = field('workflow-graph');
    editor.value = text;
    editor.dataset.preview = text;
    delete editor.dataset.templateId;
    document.dispatchEvent(new CustomEvent('prisma-workshop-graph', {detail: {project_id: workflowProject}}));
    const restore = field('workflow-restore');
    restore.hidden = !result.previous;
    restore.dataset.revision = result.previous || '';
    field('workflow-status').textContent = preview ? '模板已载入编辑器，保存后应用。'
      : result.active ? `当前版本 ${result.active.slice(0, 12)}` : '当前使用内建视觉小说工作流。';
  }

  async function readWorkflow(template = '') {
    const sequence = ++workflowRequest;
    const project = workflowProject;
    const form = field('workflow-form');
    form.inert = true;
    field('workflow-status').textContent = '正在读取工作流…';
    try {
      const response = await request('/api/pipeline/graph', {project_id: project, template: template || undefined});
      const result = await response.json();
      if (sequence === workflowRequest && project === openProject?.id) updateWorkflowDialog(result, template);
    } catch (error) {
      if (sequence === workflowRequest) field('workflow-status').textContent = error.message;
    } finally {
      if (sequence === workflowRequest) form.inert = false;
    }
  }

  async function saveWorkflow(revision) {
    if (workflowProject !== openProject?.id) return;
    const form = field('workflow-form');
    if (form.inert) return;
    form.inert = true;
    try {
      const editor = field('workflow-graph');
      const imported = editor.dataset.templateId;
      const selection = revision ? {revision}
        : imported ? {graph: mapping(editor.value, '工作流图'), source_template: imported}
          : workflowPreview && editor.value === editor.dataset.preview ? {template: workflowPreview}
            : {graph: mapping(editor.value, '工作流图')};
      const result = await (await request('/api/pipeline/graph-save', {project_id: workflowProject,
        base: workflowVersion, ...selection})).json();
      updateWorkflowDialog(result);
      await refresh();
    } catch (error) {
      field('workflow-status').textContent = error.message;
    } finally {
      form.inert = false;
    }
  }

  field('workflow-usage-open').onclick = async () => {
    const project = openProject?.id;
    if (!project) return;
    const dialog = field('workflow-usage-dialog');
    const summary = field('workflow-usage-summary');
    const rows = field('workflow-usage-rows');
    dialog.showModal();
    rows.replaceChildren();
    summary.textContent = '正在读取运行用量…';
    try {
      const response = await request('/api/pipeline/usage', {project_id: project});
      const result = await response.json();
      if (project !== openProject?.id || !dialog.open) return;
      const totals = result.totals;
      summary.textContent = result.rows.length
        ? `最近 ${result.rows.length} 次运行，${totals.provider_calls} 次服务商调用，复用 ${totals.cached_batches} 批`
        : '这个项目还没有可追溯的运行用量。';
      for (const item of result.rows) {
        const row = rows.insertRow();
        const identity = row.insertCell();
        identity.append(stageLink(item.node), element('small', item.id));
        row.insertCell().textContent = `${item.provider_calls} · 重试 ${item.retries} · 复用 ${item.cached_batches}`;
        const counted = item.reported_tokens;
        const reported = counted.total_tokens ?? ((counted.input_tokens ?? counted.prompt_tokens ?? 0)
          + (counted.output_tokens ?? counted.completion_tokens ?? 0));
        row.insertCell().textContent = `实报 ${reported} · 估算输入 ${item.estimated_input_tokens} · 未知 ${item.unknown_usage_calls}`;
        const audioSeconds = (item.audio_requested_seconds || item.audio_imported_seconds)
          ? ` · 音频生成 ${item.audio_requested_seconds} 秒、导入 ${item.audio_imported_seconds} 秒` : '';
        row.insertCell().textContent = `图像 ${item.images_written}/${item.images_requested} · 配音 ${item.speech_characters} 字符${audioSeconds}`;
        row.insertCell().textContent = String(new Set(item.approved.map((ref) => `${ref.kind}/${ref.id}`)).size);
      }
    } catch (error) { summary.textContent = error.message; }
  };

  field('workflow-open').addEventListener('click', () => {
    if (!openProject) return;
    workflowProject = openProject.id;
    workflowDialog.showModal();
    readWorkflow();
  });
  field('workflow-visual').onclick = () => readWorkflow('visual-novel');
  field('workflow-empty').onclick = () => readWorkflow('empty');
  field('workflow-portrait').onclick = () => readWorkflow('portrait-review');
  field('workflow-form').addEventListener('submit', (event) => { event.preventDefault(); saveWorkflow(); });
  field('workflow-restore').onclick = () => saveWorkflow(field('workflow-restore').dataset.revision);

  function renderOutputs() {
    const definition = nodesById.get(selected());
    const live = currentOutput(selected());
    const slot = field('stage-updated-output');
    slot.replaceChildren();
    if (live?.reference?.kind === 'export') {
      const link = element('a', '下载当前 Ren’Py ZIP');
      link.href = `/api/exports/${encodeURIComponent(live.reference.id)}/prisma-renpy.zip`;
      link.download = 'prisma-renpy.zip';
      slot.append(link);
    }
    if (definition?.id === 'prompt' && field('image-prompt').value.trim()) {
      slot.append(element('p', '通过后可把提示词传给下游图像生成。', 'hint'));
    }
    if (definition?.required_output === 'image' && !live?.reference && !live?.references?.length
        && head(definition.id)?.status !== 'released') {
      slot.append(element('p', '选用一张实际图片后即可通过。', 'hint'));
    }
    const preview = field('stage-live-preview');
    const ref = pickedResource() || live?.reference || live?.references?.[0] || head(selected())?.references.find(({kind}) =>
      ['asset', 'artifact', 'scenario', 'prompt', 'source'].includes(kind));
    const text = definition?.id === 'scenario' && !pickedResource() ? scenario.value : '';
    field('flow-detail-output').hidden = Boolean(text || ref);
    const key = JSON.stringify([openProject?.id, selected(), ref?.id, ref?.kind, text]);
    if (key === previewKey) return;
    previewKey = key;
    previewRequests.delete(preview);
    preview.replaceChildren();
    preview.hidden = true;
    if (text) {
      preview.hidden = false;
      scenarioPreview(preview, scenarioData(), true);
    } else if (ref && definition?.id !== 'raw' && ['asset', 'artifact', 'scenario', 'prompt', 'source'].includes(ref.kind)) {
      previewResource(ref, preview, false);
    }
  }

  function render() {
    updateMap();
    const node = selected();
    const definition = nodesById.get(node);
    field('stage-controls').hidden = !activeStage || !state || !definition;
    if (!activeStage) return;
    renderNodeStatus(field('stage-node-state'), node);
    if (!state || !definition) {
      stageView.dataset.workspaceView = state ? '未找到该节点' : '节点工作台';
      updateWorkspaceTitle(stageView);
      field('flow-detail-state').textContent = '';
      return;
    }
    field('stage-load-status').hidden = true;
    const newTools = mountPanels(definition);
    stageView.dataset.workspaceView = stageTitle(node);
    updateWorkspaceTitle(stageView);
    const item = head(node);
    field('flow-detail-input').textContent = definition.input;
    field('flow-detail-output').textContent = definition.output;
    renderInputs(node);
    if (newTools) {
      if (node === 'scenario') refreshProjectLlmStatus();
      document.dispatchEvent(new CustomEvent('prisma-node-tools', {detail: node}));
    }
    field('stage-version-details').hidden = !item;
    const versionKey = JSON.stringify([draftKey(), item, selectedInputs(node).received]);
    if (versionKey !== renderedVersionKey) {
      renderedVersionKey = versionKey;
      field('stage-version').replaceChildren(...(item ? [renderVersion(item)] : []));
    }
    field('stage-content').value = draft().content;
    renderRuntime(definition);
    renderGroup(definition);
    if (definition.panels?.includes('production-media-tools')) {
      document.dispatchEvent(new CustomEvent('prisma-production-workbench', {detail: {
        node, definition: definition.definition_id || node, project_id: openProject.id, input_sources: inputSourceChoices(node),
        bindings: selectedInputs(node).bindings,
      }}));
    }
    updateActivity();
    renderOutputs();
    updateButtons();
    loadResources();
  }

  async function refresh() {
    const scope = openProject?.id;
    const sequence = ++requestNumber;
    if (!scope) {
      state = null;
      catalog = [];
      render();
      return;
    }
    const loading = field('stage-load-status');
    loading.hidden = Boolean(state);
    loading.textContent = '正在读取项目节点…';
    try {
      const response = await request('/api/pipeline/state', {project_id: scope});
      const result = await response.json();
      if (sequence !== requestNumber || scope !== openProject?.id) return;
      state = result;
      mountRoadmap();
      if (!nodesById.has(selected()) && !activeStage) selectedNode = startNode;
      if (activeStage && !nodesById.has(activeStage)) throw new Error('该节点已不在当前路线图中。');
      catalogKey = '';
      loading.hidden = true;
      render();
      if ((showingRoadmap && Object.values(state.statuses).some(({state}) => state === 'processing'))
          || (activeStage && state.statuses[activeStage]?.state === 'processing')) {
        queueStatusRefresh(2500);
      }
    } catch (error) {
      if (sequence !== requestNumber) return;
      loading.hidden = false;
      loading.textContent = `无法读取项目节点：${error.message}`;
    }
  }

  async function decide(decision) {
    if (busy || !state || !activeStage) return;
    const project = openProject.id;
    const node = selected();
    const payload = {project_id: project, node, base: head(node)?.id || '', decision,
      graph_revision: state.graph_revision || ''};
    const chosen = selectedInputs(node);
    payload.input_sources = Object.fromEntries(chosen.ports.filter((port) => port.selected)
      .map((port) => [port.id, port.selected]));
    if (decision === 'pass') {
      Object.assign(payload, passPayload(), {inputs: chosen.received, input_bindings: chosen.bindings});
    }
    busy = true;
    updateButtons();
    showMessage(decision === 'pass' ? '正在传递节点结果…' : '正在重新开始本节点…');
    try {
      if (payload.capture_project || (decision === 'pass' && node === 'scenario' && !pickedResource()
          && currentOutput(node)?.reference)) await flushProjectWrite();
      if (project !== openProject?.id) return;
      const response = await request('/api/pipeline/action', payload);
      const result = await response.json();
      if (project !== openProject?.id || !state) return;
      ++requestNumber;
      Object.assign(state.nodes, result.changed);
      if (decision === 'pass') {
        outputs.delete(node);
        drafts.delete(`${project}/${node}`);
      }
      await refresh();
      if (project !== openProject?.id) return;
      if (activeStage !== node) return updateMap();
      render();
      if (decision === 'pass') {
        showMessage('已通过。');
      } else {
        const retry = field(nodesById.get(node).retry_control);
        if (retry && tools.contains(retry) && !retry.disabled) {
          showMessage('正在用本页参数重新运行。');
          retry.dataset.stageRetry = 'true';
          retry.click();
          delete retry.dataset.stageRetry;
        } else if (hasGenericMethod(nodesById.get(node))) {
          busy = false;
          updateButtons();
          runtimeForm.requestSubmit();
        } else if (readySnapshot(node)) {
          reportNodeOutput(node, {captureProject: true, label: '当前项目版本', fingerprint: editorFingerprint()});
          showMessage('当前项目内容已载入本节点。');
        } else {
          showMessage('调整本节点设置或成果后即可继续。');
          (tools.querySelector('textarea') || tools.querySelector('select, input:not([type=hidden], [type=file])')
            || field('stage-content')).focus({preventScroll: true});
        }
      }
    } catch (error) {
      if (project === openProject?.id && activeStage === node) showMessage(error.message, true);
    } finally {
      busy = false;
      updateButtons();
    }
  }

  field('stage-content').addEventListener('input', (event) => {
    draft().content = event.target.value;
    updateButtons();
    updateNodeStatuses();
  });
  field('stage-resource').addEventListener('change', () => { updateButtons(); updateNodeStatuses(); renderOutputs(); });
  field('stage-resource-query').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadResources, 250);
  });
  field('stage-view-resource').onclick = () => {
    const resource = pickedResource();
    if (resource) previewResource(resource);
  };
  field('stage-use-lora').onclick = () => {
    const resource = pickedResource();
    if (resource?.kind === 'lora') {
      document.dispatchEvent(new CustomEvent('prisma-use-lora', {detail: {id: resource.id, node: selected()}}));
    }
  };
  field('stage-retry').onclick = () => decide('retry');
  field('stage-pass').onclick = () => decide('pass');
  stageView.addEventListener('click', (event) => {
    const neighbor = event.target.closest('#stage-neighborhood .stage-mini-node');
    if (neighbor) {
      goWorkspace(`stage-${neighbor.dataset.node}`);
      return;
    }
    const link = event.target.closest('a[href^="#"]');
    const target = link && field(link.hash.slice(1));
    if (target && tools.contains(target)) {
      event.preventDefault();
      goWorkspace(target.id);
    }
  });
  field('stage-neighbor-details').addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    showNeighborhoodDetails(false);
    field('stage-neighbors-toggle').focus();
  });
  tools.addEventListener('input', () => { updateButtons(); updateNodeStatuses(); renderOutputs(); });
  tools.addEventListener('change', updateButtons);
  document.addEventListener('prisma-provider-catalog', updateButtons);
  new MutationObserver(() => { updateButtons(); updateNodeStatuses(); })
    .observe(tools, {attributes: true, attributeFilter: ['data-busy'], subtree: true});
  let statusRefreshTimer;
  function queueStatusRefresh(delay = 250) {
    clearTimeout(statusRefreshTimer);
    statusRefreshTimer = setTimeout(refresh, delay);
  }
  document.addEventListener('prisma-node-output', ({detail}) => {
    const old = outputs.get(detail.node);
    if (detail.result) outputs.set(detail.node, detail.result);
    else outputs.delete(detail.node);
    updateNodeStatuses();
    if (old?.pending !== detail.result?.pending || old?.reference?.id !== detail.result?.reference?.id) {
      queueStatusRefresh();
    }
    if (detail.node === activeStage) {
      if (old?.pending && detail.result && !detail.result.pending) {
        catalogKey = '';
        loadResources();
      }
      renderOutputs();
      updateButtons();
    }
  });
  document.addEventListener('prisma-before-view-change', ({detail}) => {
    if (detail === activeStage) return;
    restorePanels();
    activeStage = '';
    const preview = field('stage-resource-preview');
    previewRequests.delete(preview);
    preview.hidden = true;
  });
  document.addEventListener('prisma-stage-change', ({detail}) => {
    const changed = activeStage !== detail;
    activeStage = detail;
    selectedNode = detail;
    if (state && !nodesById.has(detail)) {
      stageView.dataset.workspaceView = '未找到该节点';
      updateWorkspaceTitle(stageView);
      field('stage-controls').hidden = true;
      field('stage-load-status').hidden = false;
      field('stage-load-status').textContent = '该节点已不在当前路线图中。';
      return;
    }
    if (changed) {
      showNeighborhoodDetails(false);
      field('stage-version-details').open = false;
      if (detail === 'scenario') delete field('scenario-tool-parameters').dataset.review;
      field('stage-resource-query').value = '';
      field('stage-compose').open = !nodesById.get(detail)?.panels?.length;
      showMessage('');
    }
    render();
  });
  function updateNodeStatuses() {
    if (!state) return;
    updateMap();
    if (!activeStage) return;
    renderNodeStatus(field('stage-node-state'), selected());
    for (const button of field('stage-neighborhood').querySelectorAll('.stage-mini-node')) {
      renderNodeStatus(button.querySelector('.stage-status'), button.dataset.node);
    }
    updateActivity();
    updateButtons();
  }
  document.addEventListener('prisma-pipeline-activity', updateNodeStatuses);
  document.addEventListener('prisma-pipeline-refresh', () => queueStatusRefresh());
  document.addEventListener('prisma-project-change', () => {
    clearTimeout(statusRefreshTimer);
    ++approvedRequest;
    approvedItems = [];
    approvedView.removeAttribute('data-detail');
    approvedQuery.value = '';
    approvedFilter.replaceChildren(new Option('全部节点', ''));
    approvedList.replaceChildren();
    field('approved-refresh').disabled = false;
    approvedStatus.textContent = '';
    showApproved(null);
    state = null;
    outputs.clear();
    restorePanels();
    activeStage = '';
    catalog = [];
    catalogKey = '';
    ++catalogRequest;
    field('stage-resource-query').value = '';
    hoveredNode = '';
    focusedNode = '';
    selectedNode = startNode;
    mapProject = openProject?.id;
    const previousView = mapViews.get(mapProject);
    setMapZoom(previousView?.zoomIndex ?? 2);
    locateOnEntry = !previousView;
    showMessage('');
    render();
    refresh();
  });
  document.addEventListener('prisma-view-change', (event) => {
    if (event.detail === 'approved-assets') refreshApproved();
    const onRoadmap = ['projects', 'pipeline-stage'].includes(event.detail);
    if (onRoadmap && !showingRoadmap && openProject && state) refresh();
    showingRoadmap = onRoadmap;
    if (event.detail === 'projects') {
      const previousView = mapViews.get(mapProject);
      if (previousView) viewport.scrollTo(previousView.left, previousView.top);
      else locateStart();
    }
  });
  viewport.addEventListener('scroll', () => {
    if (mapProject && !field('projects').hidden && !locateOnEntry) {
      mapViews.set(mapProject, {left: viewport.scrollLeft, top: viewport.scrollTop, zoomIndex});
    }
  });
  window.addEventListener('focus', () => {
    if (showingRoadmap && openProject) queueStatusRefresh();
  });

  return function requestNodeMethod(node, data, operation, fallback) {
    const {project_id, ...args} = data;
    if (!project_id && fallback) return request(fallback, data);
    const choices = state?.project_id === project_id ? inputChoices.get(`${project_id}/${node}`) : undefined;
    return request('/api/pipeline/run', {project_id, node, operation, arguments: args, input_sources: choices});
  };
})();

