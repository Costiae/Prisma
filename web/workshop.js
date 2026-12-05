(() => {
  const editor = field('workflow-graph');
  const canvas = field('workshop-canvas');
  const inspector = field('workshop-inspector');
  const validation = field('workshop-validation');
  let project = '', graph = null, scope = '', wire = null, serial = 0;
  let catalog = new Map(), chosen = new Set(), gesture;
  const boxes = new Map();
  const nodeWidth = 190;
  const element = (tag, text, className) => {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  };
  const svgElement = (tag) => document.createElementNS('http://www.w3.org/2000/svg', tag);
  const current = () => scope ? graph.groups[scope].graph : graph;
  const groupOf = (node) => node?.type.startsWith('group:') ? node.type.slice(6) : '';
  const input = (name) => field(`workshop-${name}`);
  const projectData = () => ({project_id: project, template_id: editor.dataset.templateId || undefined});
  const call = async (route, data) => (await request(`/api/pipeline/${route}`, data)).json();

  function notice(message, error = false) {
    validation.textContent = message;
    validation.classList.toggle('error-text', error);
  }

  function signature(node) {
    const key = groupOf(node);
    if (!key) return catalog.get(node.type) || {inputs: [], outputs: {}, available: false};
    const group = graph.groups?.[key];
    if (!group) return {inputs: [], outputs: {}, available: false};
    const children = new Map(group.graph.instances.map((item) => [item.id, catalog.get(item.type)]));
    return {
      available: [...children.values()].every((item) => item?.available),
      inputs: Object.entries(group.inputs).map(([id, targets]) => {
        const ports = targets.map(({node, input}) => children.get(node)?.inputs.find((item) => item.id === input));
        return {id, type: ports.find((port) => port?.type)?.type, required: ports.some((port) => port?.required)};
      }),
      outputs: Object.fromEntries(Object.entries(group.outputs).map(([name, link]) =>
        [name, children.get(link.node)?.outputs[link.output] || null])),
    };
  }

  function setPositions() {
    boxes.clear();
    const draft = current();
    const fallback = new Map();
    try {
      const lookup = new Set(draft.instances.map((item) => item.id));
      const edges = draft.connections.filter((edge) => lookup.has(edge.source) && lookup.has(edge.target));
      const rows = layoutRoadmap({nodes: draft.instances, edges}).boxes;
      for (const [id, box] of rows) fallback.set(id, {x: box.x * 1.55, y: box.y * 2});
    } catch {}
    draft.instances.forEach((node, index) => {
      const pos = draft.layout?.[node.id] || fallback.get(node.id) ||
        {x: 24 + index % 4 * 235, y: 24 + Math.floor(index / 4) * 180};
      const ports = signature(node);
      const height = 65 + 25 * Math.max(ports.inputs.length, Object.keys(ports.outputs).length);
      boxes.set(node.id, {x: Math.max(0, pos.x), y: Math.max(0, pos.y), height});
    });
  }

  function drawWires() {
    const svg = canvas.querySelector('svg.workshop-edges');
    if (!svg) return;
    const links = current().connections.flatMap((edge) => {
      const from = boxes.get(edge.source), to = boxes.get(edge.target);
      if (!from || !to) return [];
      const path = svgElement('path');
      const source = current().instances.find((item) => item.id === edge.source);
      const target = current().instances.find((item) => item.id === edge.target);
      const a = Math.max(0, Object.keys(signature(source).outputs).indexOf(edge.output));
      const b = Math.max(0, signature(target).inputs.findIndex((port) => port.id === edge.input));
      const startX = from.x + nodeWidth, endX = to.x, startY = from.y + 57 + a * 25, endY = to.y + 57 + b * 25;
      const spread = Math.max(Math.abs(endX - startX) * 0.45, 36);
      path.setAttribute('d', `M${startX},${startY} C${startX + spread},${startY} ${endX - spread},${endY} ${endX},${endY}`);
      if (edge.feedback) path.dataset.feedback = 'true';
      return [path];
    });
    svg.replaceChildren(...links);
  }

  function render() {
    if (!graph || !current()) return;
    const draft = current();
    setPositions();
    canvas.style.width = `${Math.max(620, ...[...boxes.values()].map(({x}) => x + nodeWidth + 90))}px`;
    canvas.style.height = `${Math.max(360, ...[...boxes.values()].map(({y, height}) => y + height + 60))}px`;
    const svg = svgElement('svg');
    svg.classList.add('workshop-edges');
    svg.setAttribute('aria-hidden', 'true');
    canvas.replaceChildren(svg);
    if (!draft.instances.length) canvas.append(element('p', tr('从节点类型添加第一个节点。'), 'workshop-empty'));
    for (const node of draft.instances) {
      const card = element('section', '', 'workshop-node');
      const ports = signature(node);
      const pos = boxes.get(node.id);
      card.dataset.workshopNode = node.id;
      card.toggleAttribute('data-selected', chosen.has(node.id));
      card.style.left = `${pos.x}px`;
      card.style.top = `${pos.y}px`;
      const heading = element('button', workflowNodeTitle(node.id, node.title || catalog.get(node.type)?.title), 'workshop-node-title');
      heading.title = heading.textContent;
      heading.type = 'button';
      heading.setAttribute('aria-pressed', String(chosen.has(node.id)));
      heading.onclick = (event) => { if (event.detail === 0) select(node.id, event.shiftKey); };
      heading.onpointerdown = (event) => startMove(event, node.id);
      const status = element('small', ports.available ? node.id : tr('需要插件或节点类型版本'));
      const columns = element('div', '', 'workshop-ports');
      const left = element('div'), right = element('div');
      for (const {id, type} of ports.inputs) left.append(portButton(node.id, id, type, 'input'));
      for (const [id, type] of Object.entries(ports.outputs)) right.append(portButton(node.id, id, type, 'output'));
      columns.append(left, right);
      card.append(heading, status, columns);
      canvas.append(card);
    }
    input('root').hidden = !scope;
    input('root').textContent = scope ? tr`返回父图 · ${localizePrisma(graph.groups[scope].title)}` : tr('返回父图');
    drawWires();
    drawInspector();
  }

  function portButton(node, port, type, direction) {
    const button = element('button', port, 'workshop-port');
    button.type = 'button';
    button.dataset.direction = direction;
    button.title = `${direction === 'input' ? tr('输入') : tr('输出')} ${port}${type ? ` · ${type}` : ''}`;
    if (direction === 'output') {
      button.setAttribute('aria-pressed', String(wire?.node === node && wire?.port === port));
      button.onclick = () => {
        wire = wire?.node === node && wire?.port === port ? null : {node, port, type};
        render();
      };
    } else button.onclick = () => {
      if (!wire) return notice(tr('先选择来源输出口。'));
      if (wire.node === node || (type && wire.type && type !== wire.type)) return notice(tr('节点不能直接连到自身，且端口类型须兼容。'), true);
      const edge = {source: wire.node, output: wire.port, target: node, input: port, feedback: false};
      const draft = current();
      if (draft.connections.some((item) => sameWire(item, edge))) return notice(tr('这两个端口已经连线。'));
      draft.connections.push(edge);
      wire = null;
      update();
    };
    return button;
  }

  function sameWire(a, b) {
    return ['source', 'target', 'output', 'input'].every((key) => a[key] === b[key]);
  }

  function drawInspector() {
    const draft = current();
    const node = chosen.size === 1 ? draft.instances.find((item) => chosen.has(item.id)) : null;
    const group = groupOf(node);
    inspector.hidden = !node;
    input('copy').disabled = !node;
    input('pack').disabled = scope || !chosen.size || draft.instances.some((item) => chosen.has(item.id) && groupOf(item));
    input('remove').disabled = !chosen.size;
    if (!node) return;
    input('node-title').value = node.title || catalog.get(node.type)?.title || node.id;
    input('params-row').hidden = Boolean(group);
    input('node-params').value = JSON.stringify(node.parameters || {}, null, 2);
    input('group-inspector').hidden = !group;
    if (group && graph.groups[group]) {
      const groupData = graph.groups[group];
      input('group-review').value = groupData.review;
      input('group-ports').textContent = JSON.stringify({inputs: groupData.inputs, outputs: groupData.outputs}, null, 2);
    }
    input('wires').replaceChildren(...draft.connections.filter((edge) => edge.source === node.id || edge.target === node.id)
      .map((edge) => {
        const row = element('div', '', 'workshop-wire');
        const label = element('span', `${edge.source}.${edge.output} → ${edge.target}.${edge.input}`);
        const loop = element('input');
        loop.type = 'checkbox';
        loop.checked = Boolean(edge.feedback);
        const loopLabel = element('label', tr('回流'));
        loopLabel.prepend(loop);
        loop.onchange = () => { edge.feedback = loop.checked; update(); };
        const remove = element('button', tr('断开'));
        remove.type = 'button';
        remove.onclick = () => { draft.connections = draft.connections.filter((item) => item !== edge); update(); };
        row.append(label, loopLabel, remove);
        return row;
      }));
  }

  function select(id, multi) {
    if (!multi) chosen.clear();
    if (multi && chosen.has(id)) chosen.delete(id);
    else chosen.add(id);
    render();
  }

  function changeSelection() {
    for (const card of canvas.querySelectorAll('[data-workshop-node]')) {
      const selected = chosen.has(card.dataset.workshopNode);
      card.toggleAttribute('data-selected', selected);
      card.querySelector('button').setAttribute('aria-pressed', String(selected));
    }
    drawInspector();
  }

  function startMove(event, id) {
    if (event.button !== 0) return;
    if (event.shiftKey) { select(id, true); return; }
    if (!chosen.has(id)) { chosen = new Set([id]); changeSelection(); }
    const card = event.currentTarget.closest('[data-workshop-node]');
    gesture = {id, card, x: event.clientX, y: event.clientY, original: {...boxes.get(id)}, pointer: event.pointerId};
    canvas.setPointerCapture(event.pointerId);
  }

  function point(event) {
    const rect = canvas.getBoundingClientRect();
    return {x: event.clientX - rect.left, y: event.clientY - rect.top};
  }

  canvas.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || event.target !== canvas || event.pointerType === 'touch') return;
    const shape = element('div', '', 'workshop-marquee');
    canvas.append(shape);
    gesture = {shape, start: point(event), pointer: event.pointerId};
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener('pointermove', (event) => {
    if (event.pointerId !== gesture?.pointer) return;
    if (gesture.shape) {
      const end = point(event);
      const start = gesture.start;
      const x = Math.min(start.x, end.x), y = Math.min(start.y, end.y);
      const width = Math.abs(end.x - start.x), height = Math.abs(end.y - start.y);
      Object.assign(gesture.shape.style, {left: `${x}px`, top: `${y}px`, width: `${width}px`, height: `${height}px`});
      gesture.box = {x, y, width, height};
      return;
    }
    const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
    if (!gesture.moved && Math.hypot(dx, dy) < 3) return;
    gesture.moved = true;
    const pos = boxes.get(gesture.id);
    pos.x = Math.round(Math.max(0, gesture.original.x + dx));
    pos.y = Math.round(Math.max(0, gesture.original.y + dy));
    gesture.card.style.left = `${pos.x}px`;
    gesture.card.style.top = `${pos.y}px`;
    drawWires();
  });
  canvas.addEventListener('pointerup', (event) => {
    if (event.pointerId !== gesture?.pointer) return;
    const done = gesture;
    gesture = undefined;
    if (done.shape) {
      chosen.clear();
      if (done.box) {
        const region = done.box;
        for (const [id, box] of boxes) {
          if (box.x < region.x + region.width && box.x + nodeWidth > region.x
            && box.y < region.y + region.height && box.y + box.height > region.y) chosen.add(id);
        }
      }
      done.shape.remove();
      changeSelection();
    } else if (done.moved) {
      const draft = current();
      draft.layout ||= {};
      for (const [id, {x, y}] of boxes) draft.layout[id] = {x, y};
      update();
    }
  });
  canvas.addEventListener('pointercancel', () => { gesture = undefined; render(); });

  function nextId(stem) {
    const reserved = new Set(current().instances.map((item) => item.id));
    let id = stem;
    let i = 1;
    while (reserved.has(id)) id = `${stem}-${++i}`;
    return id;
  }

  function useGraph(value) {
    graph = value;
    if (scope && !graph.groups?.[scope]) scope = '';
    chosen.clear();
    wire = null;
    update();
  }

  function update() {
    editor.value = JSON.stringify(graph, null, 2);
    render();
    validate();
  }

  async function validate() {
    const sequence = ++serial;
    const apply = field('workflow-form').querySelector('button[type=submit]');
    apply.disabled = true;
    try {
      const draft = mapping(editor.value, tr('工作流图'));
      const result = await call('workshop', {...projectData(), graph: draft});
      if (sequence !== serial) return;
      catalog = new Map(result.types.map((item) => [item.type, item]));
      graph = result.graph;
      const select = input('types');
      const previous = select.value;
      const types = [...catalog.values()].map((item) => new Option(localizePrisma(item.title), item.type));
      if (!scope) for (const [key, group] of Object.entries(graph.groups || {})) {
        types.push(new Option(localizePrisma(group.title), `group:${key}`));
      }
      select.replaceChildren(...types);
      if (types.some((item) => item.value === previous)) select.value = previous;
      const missing = result.missing.length ? tr`需要插件或类型版本：${result.missing.join('、')}` : '';
      notice(missing);
      render();
      apply.disabled = false;
    } catch (error) {
      if (sequence === serial) notice(error.message, true);
    }
  }

  input('add').onclick = () => {
    const type = input('types').value;
    if (!graph || !type) return;
    const key = type.split(':')[1];
    const draft = current();
    const id = nextId(`${key}-instance`);
    draft.instances.push({id, type});
    chosen = new Set([id]);
    update();
  };
  input('copy').onclick = () => {
    const draft = current();
    const source = draft.instances.find((item) => chosen.has(item.id));
    if (!source || chosen.size !== 1) return;
    const id = nextId(`${source.id}-copy`.slice(0, 70));
    const node = structuredClone(source);
    node.id = id;
    draft.instances.push(node);
    const pos = boxes.get(source.id);
    draft.layout ||= {};
    draft.layout[id] = {x: pos.x + 35, y: pos.y + pos.height + 18};
    chosen = new Set([id]);
    update();
  };
  input('remove').onclick = () => {
    const draft = current();
    draft.instances = draft.instances.filter((item) => !chosen.has(item.id));
    draft.connections = draft.connections.filter(({source, target}) => !chosen.has(source) && !chosen.has(target));
    for (const id of chosen) delete draft.layout?.[id];
    if (scope) {
      const group = graph.groups[scope];
      for (const [port, links] of Object.entries(group.inputs)) {
        group.inputs[port] = links.filter((item) => !chosen.has(item.node));
        if (!group.inputs[port].length) delete group.inputs[port];
      }
      for (const [port, link] of Object.entries(group.outputs)) if (chosen.has(link.node)) delete group.outputs[port];
      const ids = new Set(graph.instances.filter((item) => groupOf(item) === scope).map((item) => item.id));
      graph.connections = graph.connections.filter(({source, output, target, input}) =>
        (!ids.has(source) || group.outputs[output]) && (!ids.has(target) || group.inputs[input]));
    }
    chosen.clear();
    update();
  };
  input('pack').onclick = async () => {
    const id = nextId(`group-${Object.keys(graph.groups || {}).length + 1}`);
    try {
      const result = await call('group-pack', {...projectData(), graph, id, title: 'Group', nodes: [...chosen]});
      useGraph(result.graph);
      chosen.add(id);
      changeSelection();
    } catch (error) { notice(error.message, true); }
  };
  input('group-open').onclick = () => {
    const node = current().instances.find((item) => chosen.has(item.id));
    scope = groupOf(node);
    chosen.clear();
    wire = null;
    validate();
  };
  input('root').onclick = () => {
    scope = '';
    chosen.clear();
    wire = null;
    validate();
  };
  input('group-review').onchange = (event) => {
    const node = current().instances.find((item) => chosen.has(item.id));
    graph.groups[groupOf(node)].review = event.target.value;
    update();
  };
  input('node-title').onchange = (event) => {
    const node = current().instances.find((item) => chosen.has(item.id));
    if (node) { node.title = event.target.value.trim(); update(); }
  };
  input('node-params').onchange = (event) => {
    const node = current().instances.find((item) => chosen.has(item.id));
    if (!node) return;
    try {
      node.parameters = mapping(event.target.value, tr('默认参数'));
      update();
    } catch (error) { notice(error.message, true); }
  };

  async function templates(id) {
    const result = await call('templates', {});
    input('templates').replaceChildren(new Option(tr('选择模板'), ''), ...result.items.map(({id, name}) => new Option(name, id)));
    if (id) input('templates').value = id;
  }
  async function restoreTemplate(id) {
    if (!id) return;
    const result = await call('template-export', {id});
    editor.dataset.templateId = id;
    input('template-name').value = result.name;
    scope = '';
    useGraph(result.graph);
  }
  input('template-load').onclick = () => restoreTemplate(input('templates').value).catch((error) => notice(error.message, true));
  input('template-save').onclick = async () => {
    try {
      const result = await call('template-save', {...projectData(), graph: mapping(editor.value, tr('工作流图')),
        name: input('template-name').value});
      await templates(result.id);
      notice(tr`已保存模板版本 ${result.id.slice(0, 12)}。`);
    } catch (error) { notice(error.message, true); }
  };
  input('template-export').onclick = async () => {
    const id = input('templates').value;
    if (!id) return;
    try {
      const result = await call('template-export', {id});
      const link = element('a');
      link.href = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type: 'application/json'}));
      link.download = `prisma-workflow-${id.slice(0, 12)}.json`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch (error) { notice(error.message, true); }
  };
  input('template-import').onchange = async (event) => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    try {
      if (file.size > 4 * 1024 * 1024) throw new Error(tr('模板文件不可超过 4 MiB。'));
      const result = await call('template-import', {template: mapping(await file.text(), tr('模板'))});
      await templates(result.id);
      await restoreTemplate(result.id);
    } catch (error) { notice(error.message, true); }
  };
  editor.addEventListener('input', validate);
  document.addEventListener('prisma-workshop-graph', ({detail}) => {
    project = detail.project_id;
    scope = '';
    chosen.clear();
    wire = null;
    validate();
    templates().catch((error) => notice(error.message, true));
  });
})();
