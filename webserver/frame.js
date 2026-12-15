'use strict';

(() => {
  const byId = id => document.getElementById(id);
  const text = (selector, value) => { document.querySelector(selector).textContent = value; };
  let running = true, showing = true, imageHash = null;
  let groups = null, people = null;
  let loadingTimer, imageLoading = false;
  const arraysEqual = (a, b) => a !== null && a.length === b.length && a.every((v, i) => v === b[i]);

  async function request(url, options) {
    const response = await fetch(url, {cache: 'no-store', ...options});
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    return response.json();
  }

  function renderChoices(container, values, name, type) {
    byId(container).replaceChildren(...values.map((value, i) => {
      const row = document.createElement('div');
      const input = document.createElement('input');
      input.type = type;
      input.name = name;
      input.id = `${container}-${i}`;
      input.value = value;
      const label = document.createElement('label');
      label.htmlFor = input.id;
      label.textContent = value;
      row.append(input, label);
      return row;
    }));
  }

  function loading(visible) {
    byId('loading').style.display = visible ? 'block' : 'none';
    clearTimeout(loadingTimer);
    if (visible) loadingTimer = setTimeout(() => loading(false), 10000);
    else imageLoading = false;
  }

  function updateChoices(container, previous, values, name, type) {
    if (!arraysEqual(previous, values)) renderChoices(container, values, name, type);
    return values;
  }

  function applyState(state) {
    groups = updateChoices('groups', groups, state.groups, 'group', 'radio');
    people = updateChoices('people', people, state.people, 'people', 'checkbox');
    document.querySelectorAll('input[name=group]').forEach(input => {
      input.checked = input.value === state.selectedGroup;
    });
    document.querySelectorAll('input[name=people]').forEach(input => {
      input.checked = state.selectedPeople.includes(input.value);
    });
    running = state.running;
    showing = state.show;
    text('#play span', running ? '⏸' : '▶');
    text('#show span', showing ? '🚫' : '👁');
    byId('remainingSecs').disabled = running;
    const locked = running || state.remainingSecs < 0;
    text('#remainingSecs', locked ? '⏱' : `${state.remainingSecs}s`);
    for (const id of ['r90', 'rm90', 'r180', 'show']) byId(id).disabled = locked;
    document.body.style.backgroundColor = locked ? '#cce6ff' : '#e6ffe6';
    text('#uptime', state.upTime);
    text('#index', state.index);
    text('#length', state.length);
    text('.bottom-left', `${state.imageWidth}X${state.imageHeight}`);
    text('.bottom-right', state.imageFileSize);
    if (state.imageHash !== imageHash) {
      imageHash = state.imageHash;
      const match = /^\([^,]+, [^,]+, [^,]+, [^,]+, ([^,]+), '([\s\S]*)'\)(?:;manual=[01])?$/.exec(imageHash);
      text('.top-right', match ? match[2] : '');
      text('.top-left', match ? `${match[1]}°` : '');
      imageLoading = true;
      loading(true);
      byId('image').src = `curImage?t=${Date.now()}`;
    }
  }

  // Serialize polling and commands so older responses cannot overwrite newer ones.
  let pending = Promise.resolve();
  function enqueue(url, spinner = false, options = {method: 'POST', headers: {'X-Frame-Command': '1'}}) {
    pending = pending.then(async () => {
      if (spinner) loading(true);
      try {
        applyState(await request(url, options));
        if (spinner && !imageLoading) loading(false);
      }
      catch (error) { loading(false); console.error(error); }
    });
    return pending;
  }
  async function poll() {
    await enqueue('/curHash', false, {method: 'GET'});
    setTimeout(poll, 2000);
  }
  byId('names').addEventListener('change', event => {
    const input = event.target;
    if (input.name === 'group') enqueue('/selectGroup?group=' + encodeURIComponent(input.value));
    if (input.name === 'people') enqueue('/selectPerson?person=' + encodeURIComponent(input.value));
  });
  byId('play').addEventListener('click', () => enqueue(running ? '/stop' : '/start'));
  byId('show').addEventListener('click', () => enqueue(showing ? '/doNotShow' : '/show', true));
  for (const id of ['first', 'previous', 'next', 'last', 'r90', 'rm90', 'r180']) {
    byId(id).addEventListener('click', () => enqueue('/' + id, true));
  }
  for (const [id, url] of [['review', '/review'], ['restart', '/restart'], ['remainingSecs', '/noop']]) {
    byId(id).addEventListener('click', () => enqueue(url));
  }
  for (const id of ['reboot', 'shutdown']) {
    byId(id).addEventListener('click', () => {
      if (window.confirm(`${id === 'reboot' ? 'Reboot' : 'Shut down'} the picture-frame computer?`)) {
        enqueue('/' + id, false, {method: 'POST', headers: {'X-Frame-Command': '1', 'X-Frame-Power': 'confirmed'}});
      }
    });
  }
  for (const event of ['load', 'error']) {
    byId('image').addEventListener(event, () => loading(false));
  }
  byId('log').addEventListener('click', () => window.location.assign('/log'));
  poll();
})();
