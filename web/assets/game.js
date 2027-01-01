let world, game, pending = false, submission = null;
const el = id => document.getElementById(id);
const header = document.querySelector('header');
function measureHeader() {
  document.documentElement.style.setProperty('--header-height', header.offsetHeight + 'px');
}
new ResizeObserver(measureHeader).observe(header);
const testingKey = 'storyteller-testing';
function setTesting(enabled) {
  document.body.classList.toggle('testing', enabled);
  measureHeader();
  el('testing').setAttribute('aria-checked', String(enabled));
  if (!enabled) {
    el('intent').value = 'story';
    el('intent').dispatchEvent(new Event('change'));
  }
  if (enabled && game) showDiagnostics();
}
el('testing').onclick = () => {
  const enabled = !document.body.classList.contains('testing');
  setTesting(enabled);
  localStorage.setItem(testingKey, String(enabled));
};
const humanize = text => text.replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase());
const signed = number => number > 0 ? `+${number}` : `−${Math.abs(number)}`;
async function api(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail));
  return data;
}
const showJournal = setupJournal(el('journal'), api);
const actions = setupActions();
function saveStatus(text, kind) { el('save-status').textContent = text; el('save-status').dataset.kind = kind; }
function busy(value) {
  pending = value;
  actions.lock(value);
  document.querySelectorAll('button:not(#testing, #journal button), #action, #intent').forEach(control => { control.disabled = value; });
  el('turn').setAttribute('aria-busy', String(value));
  if (value) saveStatus('Working…', 'busy');
  el('send').firstChild.nodeValue = value ? 'Wait…' : 'Act';
}
function effectsFor(changes) {
  const effects = [];
  for (const [field, unit] of [['health', 'health'], ['silver', 'silver']]) {
    if (changes[field]) {
      const {before, after} = changes[field];
      effects.push({text: `${signed(after - before)} ${unit} · ${before} → ${after}`, kind: after > before ? 'gain' : 'loss'});
    }
  }
  for (const item of changes.added_items || []) effects.push({text: `${game.item_names?.[item] || world.items[item] || humanize(item)} added`, kind: 'gain'});
  for (const item of changes.removed_items || []) effects.push({text: `${game.item_names?.[item] || world.items[item] || humanize(item)} removed`, kind: 'loss'});
  if (changes.location) effects.push({text: `Location: ${world.locations[changes.location.after]?.name || changes.location.after}`, kind: ''});
  for (const {after} of Object.values(changes.objects || {})) {
    if (!after) continue;
    effects.push({text: `${after.name} · ${humanize(after.condition)}`, kind: after.condition === 'broken' ? 'loss' : ''});
  }
  for (const [flag, value] of Object.entries(changes.flags || {})) effects.push({text: `${humanize(flag)}: ${value.after ? 'Yes' : 'No'}`, kind: ''});
  for (const [item, value] of Object.entries(changes.item_owners || {})) effects.push({text: `${game.item_names?.[item] || world.items[item] || humanize(item)}: ${humanize(value.before || 'unknown')} → ${humanize(value.after)}`, kind: ''});
  return effects;
}
function showLog() {
  el('change-log').replaceChildren();
  const records = (game.change_log || []).filter(record => Object.keys(record.changes).length > 0 || (record.outcomes || []).some(o => o.status === 'blocked'));
  el('log-empty').hidden = records.length > 0;
  el('log-count').textContent = records.length ? `${records.length} ${records.length === 1 ? 'entry' : 'entries'}` : '';
  for (const record of [...records].reverse()) {
    const entry = document.createElement('li'); entry.className = 'log-entry'; entry.dataset.turn = record.revision;
    const link = document.createElement('a'); link.href = `#turn-${record.revision}`; link.textContent = `Turn ${record.revision}`;
    const action = document.createElement('p'); action.className = 'log-action'; action.textContent = record.action; action.title = record.action;
    const effects = document.createElement('ul'); effects.className = 'log-effects';
    for (const effect of effectsFor(record.changes)) { const line = document.createElement('li'); line.textContent = effect.text; line.className = effect.kind; effects.append(line); }
    for (const outcome of record.outcomes || []) { if (outcome.status === 'blocked' && !outcome.evidence) { const line = document.createElement('li'); line.textContent = outcome.message; line.className = 'loss'; effects.append(line); } }
    entry.append(link, action, effects); el('change-log').append(entry);
  }
}
function showPending() {
  const proposal = game.pending_action;
  el('pending-panel').hidden = !proposal;
  if (!proposal) return;
  el('pending-title').textContent = proposal.status === 'needs_clarification' ? 'What did you mean?' : proposal.status === 'processing' ? 'Resolving your move…' : 'Is this your next move?';
  el('pending-question').textContent = proposal.question || 'No effects have been applied. Are these the actions you want to attempt?';
  const requests = el('pending-requests');
  requests.replaceChildren();
  const labels = proposal.request_labels || [];
  requests.hidden = !labels.length || labels.every(label => proposal.question?.includes(label));
  if (!requests.hidden) {
    for (const label of labels) {
      const line = document.createElement('li');
      line.textContent = label;
      requests.append(line);
    }
  }
  const preview = effectsFor(proposal.preview_changes || {}).map(effect => effect.text).join('; ');
  el('pending-effects').textContent = preview ? `Preview only, if confirmed and valid: ${preview}. Nothing has been saved yet.` : 'No game values have changed. Revise the input if the proposed request is incomplete.';
  el('confirm-pending').hidden = proposal.status !== 'awaiting_confirmation';
}
function renderRequestTree(nodes) {
  const group = document.createElement('div');
  group.style.cssText = 'margin:6px 0 6px 8px;padding-left:12px;border-left:1px solid var(--line)';
  for (const node of nodes) {
    const branch = document.createElement(node.children.length ? 'details' : 'div');
    const label = document.createElement(node.children.length ? 'summary' : 'div');
    label.textContent = `${node.id}. ${humanize(node.request.type)} · ${node.message || node.status}`;
    for (const [key, value] of Object.entries(node.outputs || {})) label.textContent += ` · ${humanize(key)} ${value}`;
    for (const [key, entry] of Object.entries(node.inherited || {})) label.textContent += ` · ${humanize(key)} ${entry.value} from #${entry.source}`;
    if (node.status === 'blocked') label.className = 'loss';
    branch.append(label);
    if (node.children.length) {
      branch.open = true;
      branch.append(renderRequestTree(node.children));
    }
    group.append(branch);
  }
  return group;
}
function showBacklog() {
  el('process-backlog').replaceChildren();
  const labels = {committed:'Saved',awaiting_confirmation:'Awaiting your confirmation',needs_clarification:'Needs clarification',cancelled:'Cancelled',superseded:'Replaced by revised input',confirmed:'Proposal approved',inspection_complete:'Read-only stats answer',model_error:'Model error',validation_error:'Request rejected',conflict:'State changed',stale:'Stale proposal',pending:'Processing'};
  const entries = [...(game.backlog || [])].reverse();
  if (!entries.length) { const empty = document.createElement('p'); empty.className = 'empty'; empty.textContent = 'Submit an action to see its interpretation and backend results here.'; el('process-backlog').append(empty); }
  entries.forEach((entry, index) => {
    const box = document.createElement('details'); box.className = 'process-entry'; box.dataset.attempt = entry.id; box.open = index === 0;
    const heading = document.createElement('summary'); heading.textContent = `${entry.turn ? `For turn ${entry.turn}` : 'Stats question'} · ${labels[entry.status] || entry.status} · ${entry.action}`;
    box.append(heading);
    for (const step of entry.stages) {
      const section = document.createElement('section'); section.className = 'process-stage'; section.dataset.status = step.status || 'complete';
      const title = document.createElement('h3'); title.textContent = step.title;
      const summary = document.createElement('p'); summary.textContent = step.summary;
      section.append(title, summary);
      if (step.tree) section.append(renderRequestTree(step.tree));
      if (step.items?.length) { const items = document.createElement('ul'); for (const text of step.items) { const item = document.createElement('li'); item.textContent = text; items.append(item); } section.append(items); }
      if (step.data !== undefined) { const details = document.createElement('details'); details.className = 'process-data'; const label = document.createElement('summary'); label.textContent = 'View structured data'; const data = document.createElement('pre'); data.textContent = JSON.stringify(step.data, null, 2); details.append(label, data); section.append(details); }
      box.append(section);
    }
    el('process-backlog').append(box);
  });
}
function showDiagnostics() {
  el('state').textContent = JSON.stringify(game.state, null, 2);
  el('changes').textContent = game.last_changes ? JSON.stringify(game.last_changes, null, 2) : 'No changes recorded yet.';
  el('memory').textContent = game.summary || 'No turns yet.';
  const outcomes = game.last_changes?.outcomes || [];
  el('mechanics-feedback').hidden = outcomes.length === 0 || outcomes.some(o => ['narrative_only','sensory'].includes(o.status) || (o.status === 'blocked' && o.evidence)) || Boolean(game.inspection_reply);
  el('mechanics-feedback').textContent = outcomes.map(o => o.message).join(' ');
  el('app-version').textContent = `App ${game.app_version || 'unknown'}`;
  showLog();
  showBacklog();
}
function show() {
  actions.update(game);
  el('history-log').hidden = !game.has_older_history;
  el('history').hidden = game.messages[0]?.role !== 'user';
  el('story').replaceChildren();
  let turn = game.has_older_history ? Math.max(0, game.revision - game.messages.filter(m => m.role === 'user').length) : 0;
  const records = new Map(game.change_log.map(record => [record.revision, record]));
  for (const message of game.messages) {
    const user = message.role === 'user'; if (user) turn += 1;
    const passage = document.createElement('article'); passage.className = 'passage' + (user ? ' player-action' : '');
    if (!user) passage.id = `turn-${turn}`;
    const label = document.createElement('div'); label.className = 'passage-label'; label.textContent = turn === 0 ? 'Opening scene' : `${user ? 'You' : 'Storyteller'} · Turn ${turn}`;
    const text = document.createElement('div');
    text.className = 'passage-text';
    const directed = user && /^\/reaction [1-3]$/i.test(message.content);
    if (directed) label.textContent = 'Direction · Turn ' + turn;
    const interactive = !user && turn >= game.action_book.first_turn;
    if (interactive) text.classList.add('interactive');
    renderPassage(text, directed ? 'You chose how the scene continues.' : message.content,
      interactive ? actions.mark : null);
    passage.append(label, text);
    if (interactive) actions.discoveries(passage, message.content, records.get(turn)?.outcomes);
    el('story').append(passage);
  }
  const {health, max_health: maximum} = game.state;
  el('health-value').textContent = `${health} / ${maximum}`;
  el('health-bar').max = maximum; el('health-bar').value = health;
  el('health-bar').dataset.level = health / maximum <= .4 ? 'low' : 'normal';
  el('health-value').title = health === 0 ? 'Down' : health / maximum <= .4 ? 'Critical' : health / maximum < .75 ? 'Hurt' : 'Steady';
  el('silver-value').textContent = game.state.silver;
  el('location-value').textContent = world.locations[game.state.location]?.name || game.state.location;
  el('turn-value').textContent = game.revision;
  showJournal(game, world, actions.mark);
  if (document.body.classList.contains('testing')) showDiagnostics();
  el('inspection').hidden = !game.inspection_reply;
  el('inspection-text').textContent = game.inspection_reply || '';
  const location = world.locations[game.state.location];
  el('title').textContent = location.title;
  el('mode').textContent = (game.mode === 'demo' ? 'Scripted demo' : 'Live Groq') + ' - ' + location.name;
  el('inn-actions').hidden = game.state.location !== 'inn';
  el('resume').hidden = !localStorage.getItem('storyteller-before-test');
  el('reactions').hidden = !game.reactions?.length || el('intent').value !== 'story';
  el('reaction-buttons').replaceChildren(...(game.reactions || []).map((line, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = line;
    button.onclick = () => submitTurn('/reaction ' + (index + 1), true);
    return button;
  }));
  el('shortcuts').replaceChildren(...(game.shortcuts || []).map(shortcut => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = shortcut.label;
    button.title = shortcut.action;
    button.onclick = () => {
      if (pending) return;
      el('intent').value = 'story';
      el('action').value = shortcut.action;
      el('turn').requestSubmit();
    };
    return button;
  }));
  el('cell-actions').hidden = game.state.location !== 'cell';
  showPending(); saveStatus(game.pending_action ? 'Awaiting decision' : 'Saved', game.pending_action ? 'busy' : 'saved');
  el('status').textContent = game.inspection_reply ? 'No turn used.' : '';
}
function latestPassage() {
  const newest = el('story').lastElementChild;
  if (game.pending_action) {
    el('pending-panel').scrollIntoView({block:'center'});
  } else if (newest && game.revision > 0) {
    // Short turns fit beside the composer. Start a longer reply at its first line.
    const viewport = window.innerHeight - header.offsetHeight - 40;
    const fits = el('turn').getBoundingClientRect().bottom - newest.getBoundingClientRect().top < viewport;
    (fits ? el('turn') : newest).scrollIntoView({block:fits ? 'end' : 'start'});
  }
}
async function newGame(test = false) {
  submission = null;
  if (!world) world = await api('/api/world');
  const previous = game?.id;
  game = await api(test ? '/api/games?start=devoted' : '/api/games', {method: 'POST'});
  if (test && previous && !localStorage.getItem('storyteller-before-test')) {
    localStorage.setItem('storyteller-before-test', previous);
  }
  el('action').value = '';
  localStorage.setItem('storyteller-game', game.id);
  el('title').textContent = world.title; show(); window.scrollTo(0, 0);
}
el('resume').onclick = async () => {
  const id = localStorage.getItem('storyteller-before-test');
  if (pending || !id) return;
  busy(true); el('error').textContent = '';
  try {
    game = await api('/api/games/' + encodeURIComponent(id) + '?recent=true');
    submission = null;
    el('action').value = '';
    localStorage.setItem('storyteller-game', game.id);
    localStorage.removeItem('storyteller-before-test');
    show(); latestPassage();
  } catch (error) { el('error').textContent = error.message; }
  finally { busy(false); }
};
el('devoted').onclick = el('new').onclick = async event => {
  if (pending) return;
  busy(true); el('error').textContent = '';
  try { await newGame(event.currentTarget.id === "devoted"); } catch (error) { el('error').textContent = error.message; saveStatus('Could not load', 'error'); } finally { busy(false); }
};
for (const [action, label] of [
  ['/buy meal', 'Meal · 2 silver'], ['/buy beer 2', 'Two beers · 2 silver'],
  ['/give longsword senna', 'Give sword to Senna'], ['/return longsword senna', 'Ask for sword back'],
  ['/take letter', 'Take letter'], ['/accept challenge', 'Accept challenge'],
  ['/injury stub_toe', 'Stub toe · −1 HP'], ['/injury paper_cut', 'Paper cut · −1 HP'],
  ['/injury hot_kettle', 'Hot kettle · −5 HP'], ['/heal leaf', "Elara's leaf · +2 HP, single-use"],
  ['/rest', 'Rest · up to +5 HP'], ['/wait', 'Wait']
]) {
  const button = document.createElement('button');
  button.type = 'button';
  button.dataset.action = action;
  button.textContent = label;
  el('inn-commands').append(button);
}
el('speak').onclick = () => {
  const input = el('action');
  const start = input.selectionStart, end = input.selectionEnd;
  if (input.value.length + 2 <= input.maxLength) {
    input.setRangeText('“' + input.value.slice(start, end) + '”', start, end);
    input.setSelectionRange(start + 1, end + 1);
  }
  input.focus();
};
el('action').addEventListener('keydown', event => {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing) {
    event.preventDefault();
    el('turn').requestSubmit();
  }
});
document.querySelectorAll('[data-action]').forEach(button => { button.onclick = () => { if (!pending) { el('action').value = button.dataset.action; el('action').focus(); } }; });
el('export-report').onclick = async () => {
  if (pending || !game) return;
  busy(true); el('error').textContent = '';
  try {
    const response = await fetch(`/api/games/${game.id}/debug-report`);
    if (!response.ok) throw new Error('Could not export the report. Try again after reloading.');
    const report = await response.blob();
    const url = URL.createObjectURL(report);
    const link = document.createElement('a');
    link.href = url; link.download = `storyteller-debug-${game.id.slice(0, 8)}-turn-${game.revision}.json`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    saveStatus('Saved', 'saved'); el('status').textContent = 'Debug report downloaded. Attach the JSON file when reporting a problem.';
  } catch (error) { el('error').textContent = error.message; saveStatus('Export failed', 'error'); }
  finally { busy(false); }
};
el('history').onclick = el('history-log').onclick = async event => {
  if (pending || !game) return;
  const anchor = event.currentTarget.id === 'history-log' ? 'process-backlog' : 'story';
  busy(true); el('error').textContent = '';
  try {
    const full = await api(`/api/games/${game.id}`);
    if (full.revision === game.revision && game.inspection_reply) full.inspection_reply = game.inspection_reply;
    game = full;
    show();
    el(anchor).scrollIntoView({block: 'start'});
  } catch (error) { el('error').textContent = error.message; saveStatus('Could not load history', 'error'); }
  finally { busy(false); }
};
async function pendingDecision(decision) {
  if (pending || !game?.pending_action) return;
  const proposal = game.pending_action;
  busy(true); el('error').textContent = '';
  try {
    game = await api(`/api/games/${game.id}/pending/${proposal.id}?recent=true`, {method:'POST', body:JSON.stringify({decision})});
    submission = null; show(); latestPassage();
    el('action').value = '';
  } catch (error) {
    try { game = await api(`/api/games/${game.id}?recent=true`); show(); } catch {}
    el('error').textContent = error.message; saveStatus('Not saved', 'error');
  } finally { busy(false); }
}
el('confirm-pending').onclick = () => pendingDecision('confirm');
el('cancel-pending').onclick = () => pendingDecision('cancel');
el('revise-pending').onclick = () => {
  if (pending || !game?.pending_action) return;
  // Editing asks for a new interpretation, even if the wording stays the same.
  submission = null;
  el('action').value = game.pending_action.source_input;
  el('status').textContent = 'Edit your action and submit it again.';
  el('action').focus();
};
el('export-backlog').onclick = async () => {
  if (pending || !game) return;
  busy(true);
  try {
    const response = await fetch(`/api/games/${game.id}/backlog.txt`);
    if (!response.ok) throw new Error('Could not export the readable log.');
    const url = URL.createObjectURL(await response.blob()); const link = document.createElement('a');
    link.href = url; link.download = `storyteller-process-${game.id.slice(0,8)}.txt`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    el('status').textContent = 'Readable process log downloaded.';
  } catch (error) { el('error').textContent = error.message; }
  finally { busy(false); saveStatus(game.pending_action ? 'Awaiting decision' : 'Saved', game.pending_action ? 'busy' : 'saved'); }
};
el('intent').addEventListener('change', () => {
  el('reactions').hidden = !game?.reactions?.length || el('intent').value !== 'story';
});
el('turn').onsubmit = event => {
  event.preventDefault();
  submitTurn(el('action').value.trim());
};
async function submitTurn(action, reaction = false) {
  const queue = actions.items();
  if (pending || (!action && !queue.length) || !game) return;
  if (queue.length && (reaction || actions.problem())) {
    el('error').textContent = reaction ? 'Finish the queued actions first.' : actions.problem();
    return;
  }
  const intent = queue.length ? 'story' : el('intent').value || 'story';
  const move = {revision: game.revision, action, intent, queue};
  const signature = JSON.stringify({game: game.id, ...move});
  if (!submission || submission.signature !== signature) submission = {signature, id: crypto.randomUUID()};
  busy(true); el('error').textContent = ''; el('status').textContent = intent === 'inspect' ? 'Reading saved stats…' : 'Writing the next passage…';
  try {
    game = await api(`/api/games/${game.id}/turn?recent=true`, {method: 'POST', body: JSON.stringify({...move, request_id: submission.id})});
    if (!game.pending_action || game.inspection_reply) { submission = null; if (!reaction) el('action').value = ''; }
    show();
    if (game.inspection_reply) el('inspection').scrollIntoView({block:'nearest'});
    else latestPassage();
  } catch (error) { try { game = await api(`/api/games/${game.id}?recent=true`); show(); } catch {} el('error').textContent = error.message; el('status').textContent = document.body.classList.contains('testing') ? 'See the process backlog for details.' : ''; el('error').scrollIntoView({block:'nearest'}); saveStatus('Turn not saved', 'error'); }
  finally { busy(false); if (!game.pending_action && !matchMedia('(pointer: coarse)').matches) el('action').focus({preventScroll:true}); }
};
(async () => {
  setTesting(localStorage.getItem(testingKey) === 'true');
  busy(true);
  try {
    world = await api('/api/world'); el('title').textContent = world.title;
    const url = new URL(location.href);
    const previous = localStorage.getItem('storyteller-game');
    const id = url.searchParams.get('save') || previous;
    if (id) {
      game = await api('/api/games/' + encodeURIComponent(id) + '?recent=true');
      if (url.searchParams.has('save')) {
        if (previous && previous !== game.id) localStorage.setItem('storyteller-before-test', previous);
        localStorage.setItem('storyteller-game', game.id);
        url.searchParams.delete('save');
        history.replaceState(null, '', url);
      }
      show(); latestPassage();
    } else await newGame();
  } catch (error) { el('error').textContent = error.message + ' Use New game if the old save no longer exists.'; saveStatus('Could not load', 'error'); }
  finally { busy(false); }
})();
