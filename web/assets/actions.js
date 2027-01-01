// The server supplies the available verbs, fields and local references. A menu
// prepares an attempt only. Every value is checked again when the turn runs.
function passageMatcher(entities) {
  const terms = new Map();
  for (const [token, entity] of Object.entries(entities)) {
    for (const phrase of entity.terms) {
      const key = phrase.trim().toLowerCase();
      if (!key) continue;
      if (!terms.has(key)) terms.set(key, new Set());
      terms.get(key).add(token);
    }
  }
  const pattern = [...terms.keys()].sort((a, b) => b.length - a.length)
    .map(s => s.replace(/[.*+?^$()|[\]\\]/g, '\\$&')).join('|');
  const names = pattern && new RegExp('(?<![\\p{L}\\p{N}_])(?:' + pattern + ')(?![\\p{L}\\p{N}_])', 'giu');
  return text => names ? [...text.matchAll(names)].map(m => ({
    start: m.index, text: m[0], tokens: [...terms.get(m[0].toLowerCase())]
  })) : [];
}

function availableEntities(book, steps, selection) {
  const entities = {};
  for (const [id, ref] of Object.entries(book.entities)) entities[id] = {...ref, roles: new Set(ref.roles)};
  for (const token of [selection, ...steps.map(s => s.fields.target)]) {
    if (token?.startsWith('text:')) {
      entities[token] = {name: token.slice(5), roles: new Set(['look', 'pickup', 'force'])};
    }
  }
  // Offer earlier pickups to later steps without predicting whether they succeed.
  for (const {type, fields} of steps) {
    if (type === 'pickup' && entities[fields.target]) entities[fields.target].roles.add('held');
    if (['give', 'throw', 'drop'].includes(type)) entities[fields.item]?.roles.delete('held');
    if (type === 'reposition') entities[fields.target]?.roles.delete('held');
  }
  return entities;
}

function queueProblem(book, steps) {
  for (let i = 0; i < steps.length; i++) {
    const {type, fields} = steps[i];
    if (type === 'move' && i < steps.length - 1) return 'Move travel to the end of the queue.';
    const refs = availableEntities(book, steps.slice(0, i), fields.target);
    for (const f of book.actions[type].fields) {
      const token = fields[f.key];
      if (token && f.role && !refs[token]?.roles.has(f.role)) {
        return 'Edit step ' + (i + 1) + ' or put the pickup before the action that needs it.';
      }
    }
  }
  return '';
}

function setupActions() {
  const get = id => document.getElementById(id);
  const dialog = get('action-dialog'), editor = get('action-form'), options = get('action-options');
  const input = get('action'), popup = get('selection-action');
  let book, match, version, proposal, steps = [], busy = true, selectedText = '';
  const node = (tag, text, style) => {
    const result = document.createElement(tag);
    if (text) result.textContent = text;
    if (style) result.className = style;
    return result;
  };
  const button = (text, click, style, label) => {
    const b = node('button', text, style);
    b.type = 'button';
    if (label) { b.setAttribute('aria-label', label); b.title = label; }
    b.onclick = click;
    return b;
  };
  function mark(line) {
    const text = line.textContent;
    const parts = match(text);
    if (!parts.length) return;
    const content = document.createDocumentFragment();
    let offset = 0;
    for (const part of parts) {
      content.append(text.slice(offset, part.start));
      const link = button(part.text, () => {
        if (!window.getSelection()?.toString().trim()) menu(part.tokens, part.text);
      }, 'action-link');
      link.setAttribute('aria-haspopup', 'dialog');
      link.title = 'Actions for ' + part.text;
      content.append(link);
      offset = part.start + part.text.length;
    }
    content.append(text.slice(offset));
    line.replaceChildren(content);
  }
  function update(game) {
    const current = game.id + '/' + game.revision;
    if (current !== version) steps = [];
    version = current;
    book = game.action_book;
    proposal = game.pending_action;
    match = passageMatcher(book.entities);
    popup.hidden = true;
    draw();
  }
  function discoveries(passage, content, outcomes) {
    const found = outcomes?.flatMap(o => o.discoveries || []);
    if (!found?.length) return;
    const named = new Set(match(content).flatMap(hit => hit.tokens));
    const links = node('div', '', 'discoveries');
    for (const key of found) {
      if (named.has(key) || !book.entities[key]) continue;
      const name = titleFor(key);
      links.append(button(name, () => menu([key], name), 'action-link'));
    }
    if (links.children.length) {
      links.prepend(node('span', 'Discovered'));
      passage.append(links);
    }
  }
  function titleFor(token) {
    return book.entities[token]?.name || token?.replace(/^text:/, '');
  }
  function describe({type, fields}) {
    const spec = book.actions[type];
    const label = type === 'apply_force' ? fields.method : spec.name;
    const summary = spec.fields.filter(f => f.role && fields[f.key]).map(f => titleFor(fields[f.key]));
    if (type === 'interact') summary.shift();
    if (fields.effort === 'maximum') summary.push('maximum effort');
    if (fields.focus) summary.push(fields.focus);
    if (fields.material) summary.unshift(fields.material);
    if (type === 'reposition') summary.splice(1, 0, fields.relation);
    if (fields.speech) summary.push('“' + fields.speech + '”');
    if (fields.approach) summary.push(fields.approach);
    return [type === 'interact' ? titleFor(fields.target) : label, summary.join(' · ')];
  }
  function draw() {
    get('queue').hidden = !steps.length;
    get('action-help').hidden = Boolean(steps.length);
    get('add-action').hidden = steps.length >= book.limit;
    get('intent').hidden = Boolean(steps.length);
    input.required = !steps.length;
    input.placeholder = steps.length ? 'Optional dialogue or narration…' : 'What do you do or say?';
    const problem = queueProblem(book, steps);
    get('queue-note').textContent = problem || (proposal ? 'Playing these steps replaces your pending move.' :
      'Select a step to edit it. Your writing adds dialogue and flavour to these actions.');
    get('queue-note').classList.toggle('warning', Boolean(problem));
    get('steps').replaceChildren(...steps.map((entry, i) => {
      const row = node('li');
      const [label, details] = describe(entry);
      const edit = button('', () => editStep(entry.type, entry.fields, i), 'step-edit');
      edit.title = 'Edit action';
      edit.append(node('strong', label), node('span', details));
      row.append(node('span', String(i + 1).padStart(2, '0'), 'step-number'), edit);
      const shift = delta => {
        steps.splice(i + delta, 0, ...steps.splice(i, 1));
        draw();
        get('steps').children[i + delta].querySelector('button').focus();
      };
      if (i > 0) row.append(button('↑', () => shift(-1), 'step-tool', 'Move step ' + (i+1) + ' up'));
      if (i < steps.length-1) row.append(button('↓', () => shift(1), 'step-tool', 'Move step ' + (i+1) + ' down'));
      row.append(button('×', () => { steps.splice(i, 1); draw(); }, 'step-tool', 'Remove step ' + (i+1)));
      return row;
    }));
    get('turn').classList.toggle('has-queue', Boolean(steps.length));
  }
  function open(title, kicker) {
    get('dialog-title').textContent = title;
    get('dialog-kicker').textContent = kicker;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
    dialog.querySelector('form:not([hidden]) :is(select, textarea, input), #action-options button, #queue-action')?.focus();
  }
  function menu(tokens = [], phrase = '') {
    if (busy || !book) return;
    if (steps.length >= book.limit) {
      get('queue-note').textContent = 'The queue is full. Remove an action or play this turn first.';
      get('queue').scrollIntoView({block:'center'});
      return;
    }
    editor.hidden = true;
    options.hidden = false;
    options.replaceChildren();
    const refs = availableEntities(book, steps, tokens[0]);
    const back = () => menu(tokens, phrase);
    const offered = new Set();
    for (const [kind, spec] of Object.entries(book.actions)) {
      const choices = f => Object.keys(refs).filter(key => refs[key].roles.has(f.role));
      if (spec.fields.some(f => f.role && !f.optional && !choices(f).length)) continue;
      function offer(name, fields) {
        if (offered.has(name)) return;
        offered.add(name);
        const choice = button(name, () => editStep(kind, fields, steps.length, back));
        choice.append(node('span', '›'));
        options.append(choice);
      }
      if (!tokens.length) {
        if (kind === 'interact') {
          for (const key of choices(spec.fields[0])) offer(refs[key].name, {target:key});
        } else offer(spec.name, {});
        continue;
      }
      for (const token of tokens) {
        const field = spec.fields.find(f => f.role && f.key !== 'tool' && f.key !== 'destination' &&
          refs[token]?.roles.has(f.role));
        if (!field || field.key === 'container') continue;
        const name = kind === 'interact' ? refs[token].name :
          kind === 'throw' && field.key === 'target' ? 'Throw something at' :
          kind === 'give' && field.key === 'target' ? 'Give something to' : spec.name;
        const shared = tokens.filter(t => refs[t]?.roles.has(field.role)).length > 1;
        offer(shared ? name + ' · ' + refs[token].name : name, {[field.key]:token});
      }
    }
    if (phrase) {
      options.append(button('Add to writing', () => {
        dialog.close();
        input.setRangeText(phrase, input.selectionStart, input.selectionEnd, 'end');
        input.focus();
      }, 'write-selection'));
    }
    open(phrase || 'Add an action', phrase ? 'Interact with' : 'Your next move');
  }
  function editStep(type, initial, index, back) {
    if (busy) return;
    const spec = book.actions[type];
    const entities = availableEntities(book, steps.slice(0, index), initial.target);
    const wrapper = get('action-fields');
    wrapper.replaceChildren();
    options.hidden = true;
    options.replaceChildren();
    editor.hidden = false;
    for (const field of spec.fields) {
      const label = node('label', field.label);
      let control;
      if (field.limit) {
        control = node('textarea');
        control.rows = field.limit > 100 ? 2 : 1;
        control.maxLength = field.limit;
        control.placeholder = field.hint || (field.key === 'approach' ? 'Optional preparation or technique…' : 'Optional');
      } else {
        control = node('select');
        if (field.role) {
          const choices = Object.entries(entities).filter(([, entity]) => entity.roles.has(field.role));
          if (!choices.length && field.optional && field.role === 'held') continue;
          const empty = field.role === 'held' ? 'None' : type === 'throw' ? 'No target' : 'Surroundings';
          control.add(new Option(field.optional ? empty : 'Choose…', ''));
          for (const [id, entity] of choices) control.add(new Option(entity.name, id));
          if (!field.optional && choices.length === 1) control.selectedIndex = 1;
        } else {
          for (const value of field.choices) control.add(new Option(value[0].toUpperCase() + value.slice(1), value));
        }
      }
      control.name = field.key;
      control.required = !field.optional;
      if (initial[field.key]) control.value = initial[field.key];
      label.append(control);
      wrapper.append(label);
    }
    const refreshTool = () => {
      const tool = editor.elements.namedItem('tool');
      if (type === 'interact' && tool) {
        tool.disabled = !entities[editor.elements.namedItem('target').value]?.tool;
        tool.parentElement.hidden = tool.disabled;
      }
    };
    editor.onchange = refreshTool;
    refreshTool();
    get('action-note').textContent = editor.elements.namedItem('approach') ?
      'An approach can affect the outcome. In live play it adds a technique review.' :
      type === 'move' ? 'Travel must be the last action this turn.' :
      type === 'talk' ? 'Start a conversation. Use freeform play to negotiate an exchange.' :
      type === 'wait' ? 'Let a moment pass.' : '';
    get('action-back').textContent = back ? 'Back' : 'Cancel';
    get('action-back').onclick = back || (() => dialog.close());
    get('queue-action').textContent = index < steps.length ? 'Save changes' : 'Queue action';
    editor.onsubmit = event => {
      event.preventDefault();
      if (busy) return;
      const fields = Object.fromEntries([...new FormData(editor)].map(([k,v]) => [k,v.trim()]).filter(([,v]) => v));
      steps[index] = {type, fields};
      get('intent').value = 'story';
      dialog.close();
      draw();
      get('turn').scrollIntoView({block:'nearest'});
      get(steps.length >= book.limit ? 'send' : 'add-action').focus({preventScroll:true});
    };
    open(spec.name, 'Step ' + (index + 1) + ' of ' + book.limit);
  }
  function selectionChanged() {
    popup.hidden = true;
    if (busy || dialog.open) return;
    const selection = window.getSelection();
    const text = selection?.toString().trim();
    if (!text || text.length > 80 || !selection.rangeCount) return;
    const range = selection.getRangeAt(0);
    const ancestor = range.commonAncestorContainer;
    const parent = ancestor.nodeType === 1 ? ancestor : ancestor.parentElement;
    if (!parent?.closest('#story .interactive .story-line')) return;
    selectedText = text;
    const box = range.getBoundingClientRect();
    popup.hidden = false;
    popup.style.left = Math.max(8, Math.min(box.left, innerWidth-popup.offsetWidth-8)) + 'px';
    popup.style.top = (box.top > 62 ? box.top-popup.offsetHeight-6 : box.bottom+6) + 'px';
  }
  document.addEventListener('selectionchange', selectionChanged);
  window.addEventListener('scroll', () => { popup.hidden = true; }, {passive:true});
  popup.onmousedown = e => e.preventDefault();
  popup.onclick = () => {
    popup.hidden = true;
    const hit = match(selectedText).find(m => m.text.length === selectedText.length);
    window.getSelection().removeAllRanges();
    menu(hit?.tokens || ['text:' + selectedText], selectedText);
  };
  get('add-action').onclick = () => menu();
  get('close-action').onclick = () => dialog.close();
  dialog.onclick = event => {
    if (event.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
    }
  };
  return {update, mark, discoveries, items: () => steps, problem: () => queueProblem(book, steps),
    lock(value) { busy = value; if (busy) popup.hidden = true; }};
}
if (typeof module !== 'undefined') module.exports = {passageMatcher, availableEntities, queueProblem};
