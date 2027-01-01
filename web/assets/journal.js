function setupJournal(panel, api) {
  const find = id => panel.querySelector('#' + id);
  const tabs = [...panel.querySelectorAll('[role="tab"]')];
  const older = find('older-events');
  const feed = find('event-list');
  const icons = {person:'person', warning:'shield', discovery:'eye', gain:'plus', loss:'minus', travel:'pin', world:'spark'};
  let current, selected;

  function updateIndicator() {
    const count = current?.count || 0;
    find('journal-update').textContent = count && (!panel.open || selected !== tabs[0])
      ? count + (count === 1 ? ' event' : ' events') + ' this turn' : '';
  }

  function selectTab(tab) {
    selected = tab;
    for (const item of tabs) {
      const active = item === tab;
      item.setAttribute('aria-selected', String(active));
      item.tabIndex = active ? 0 : -1;
      find(item.getAttribute('aria-controls')).hidden = !active;
    }
    updateIndicator();
  }
  tabs.forEach((tab, index) => {
    tab.onclick = () => selectTab(tab);
    tab.onkeydown = event => {
      const next = {ArrowRight:index + 1, ArrowLeft:index - 1, Home:0, End:tabs.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      selectTab(tabs[(next + tabs.length) % tabs.length]);
      selected.focus();
    };
  });
  selectTab(tabs[0]);
  panel.open = localStorage.getItem('storyteller-journal') !== 'closed';
  panel.ontoggle = () => {
    localStorage.setItem('storyteller-journal', panel.open ? 'open' : 'closed');
    updateIndicator();
  };

  function line(text, icon, kind) {
    const node = document.createElement('li');
    if (icon) {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      const use = document.createElementNS(svg.namespaceURI, 'use');
      svg.setAttribute('aria-hidden', 'true');
      use.setAttribute('href', '#' + icon);
      svg.append(use);
      node.append(svg);
    }
    if (kind) node.dataset.kind = kind;
    const label = document.createElement('span');
    label.textContent = text;
    node.append(label);
    return node;
  }

  function appendTurns(page) {
    for (const group of page.turns) {
      const heading = document.createElement('h3');
      heading.textContent = 'Turn ' + group.turn;
      const entries = document.createElement('ul');
      entries.append(...group.entries.map(e => line(e.text, icons[e.kind], e.kind)));
      feed.append(heading, entries);
      current.before = group.turn;
    }
    older.hidden = !page.more;
  }

  older.onclick = async () => {
    const view = current;
    const body = find('events-panel');
    const position = body.scrollTop;
    older.disabled = true;
    older.textContent = 'Loading…';
    try {
      const page = await api('/api/games/' + encodeURIComponent(view.id) + '/events?before=' + view.before);
      if (view !== current) return;
      appendTurns(page);
      older.textContent = 'Show earlier events';
      body.focus({preventScroll:true});
      body.scrollTop = position;
    } catch {
      if (view === current) older.textContent = 'Couldn’t load events. Retry';
    } finally {
      if (view === current) older.disabled = false;
    }
  };

  return function showJournal(game, world, mark) {
    // Keep expanded history during read-only inspections and failed attempts.
    if (current?.id === game.id && current.revision === game.revision) return;
    const page = game.journal || {turns:[], more:false};
    const latest = page.turns[0];
    if (current && current.id !== game.id) selectTab(tabs[0]);
    current = {id:game.id, revision:game.revision, count:latest?.turn === game.revision ? latest.entries.length : 0};
    feed.replaceChildren();
    find('no-events').hidden = Boolean(latest);
    older.disabled = false;
    older.textContent = 'Show earlier events';
    appendTurns(page);
    find('events-panel').scrollTop = 0;
    updateIndicator();

    const items = game.state.inventory.map(key => game.item_names?.[key] || world.items[key] || key.replaceAll('_', ' '));
    find('inventory').replaceChildren(...items.map(name => line(name, 'bag')));
    find('no-items').hidden = Boolean(items.length);
    const nearby = game.surroundings || [];
    find('zone-actions').replaceChildren(...nearby.map(fact => line(fact)));
    if (mark) {
      for (const li of find('inventory').children) mark(li.lastChild);
      for (const li of find('zone-actions').children) mark(li.lastChild);
    }
    find('no-surroundings').hidden = Boolean(nearby.length);
  };
}
