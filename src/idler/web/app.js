const API = new URL('..', location.href).pathname.replace(/\/$/, '');
const KEY = 'idler.key';
const REFRESH = 3000;

const app = document.getElementById('app');
const MODE = 'idler.view';
const asked = new URLSearchParams(location.search).get('view');
const view = {
  mode: ['live', 'list'].includes(asked) ? asked : localStorage.getItem(MODE) || 'live',
  window: 'today',
  filter: 'all',
  data: null,
  error: null,
  timer: null,
  drawn: null,
};

class SignedOut extends Error {}

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name === 'class') el.className = value;
    else if (name.startsWith('on')) el.addEventListener(name.slice(2), value);
    else if (name.startsWith('data-') || name.startsWith('aria-')) el.setAttribute(name, value);
    else el[name] = value;
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return el;
}

async function call(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const key = localStorage.getItem(KEY);
  if (key) headers.Authorization = `Bearer ${key}`;
  let response;
  try {
    response = await fetch(API + path, { ...options, headers });
  } catch {
    throw new Error('idler cannot be reached');
  }
  if (response.status === 401) throw new SignedOut();
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `request failed (${response.status})`);
  return body;
}

function toast(text, tone) {
  document.querySelector('.toast')?.remove();
  const el = h('div', { class: 'toast', 'data-tone': tone, role: 'status' }, text);
  document.body.append(el);
  setTimeout(() => el.remove(), tone === 'bad' ? 8000 : 4000);
}

function span(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

const NODE_WORDS = {
  online: 'Awake',
  in_use: 'In use',
  waking: 'Waking',
  going_to_sleep: 'Going to sleep',
  no_endpoint: 'No model server',
  unreachable: 'Did not wake',
  offline: 'Asleep',
};
const STATE_TONES = { queued: 'warn', running: 'busy', done: 'good', failed: 'bad', cancelled: null };
const STATE_WORDS = { queued: 'Queued', running: 'Running', done: 'Done', failed: 'Failed', cancelled: 'Cancelled' };

function hero(data) {
  const c = data.counts;
  let tone, mark, head, sub;
  if (c.running) {
    const job = data.running[0];
    tone = 'busy';
    mark = c.running;
    head = `Running ${plural(c.running, 'job')}`;
    sub = `${job.node} · ${job.model}` + (c.queued ? ` · ${c.queued} waiting` : '');
  } else if (c.queued) {
    tone = 'warn';
    mark = c.queued;
    head = `${plural(c.queued, 'job')} waiting`;
    sub = data.queued[0].waiting_on;
  } else {
    tone = c.failed ? 'bad' : 'good';
    mark = c.failed ? '!' : '✓';
    head = 'Nothing waiting';
    sub = `${c.done} done ${scope()}` + (c.failed ? ` · ${c.failed} failed` : '');
  }
  return h('section', { class: 'hero', 'data-tone': tone },
    h('div', { class: 'hero-mark num' }, mark),
    h('div', {}, h('div', { class: 'hero-head' }, head), h('div', { class: 'hero-sub' }, sub)));
}

const scope = () => (view.window === 'today' ? 'today' : 'in 24 hours');

function cards(data) {
  const c = data.counts;
  const card = (label, value, tone) =>
    h('div', { class: 'card', 'data-tone': value ? tone : null }, h('div', { class: 'label' }, label), h('div', { class: 'big' }, value));
  const when = view.window === 'today' ? 'today' : '24 h';
  return h('section', { class: 'cards', 'aria-label': 'Counts' },
    card('Queued', c.queued, 'warn'),
    card('Running', c.running, 'busy'),
    card(`Done ${when}`, c.done, 'good'),
    card(`Failed ${when}`, c.failed, 'bad'),
    card(`Cancelled ${when}`, c.cancelled, null));
}

function nodes(data) {
  const tile = (node) => {
    const agent = node.agent
      ? (node.agent.busy ? `Someone is using it (${node.agent.reasons.join(', ') || 'busy'})` : 'Nobody is using it')
      : 'No agent';
    return h('div', { class: 'node', 'data-state': node.status },
      h('div', { class: 'node-head' },
        h('span', { class: 'lamp' }),
        h('span', { class: 'node-name' }, node.name),
        h('span', { class: 'node-word' }, NODE_WORDS[node.status] || node.status)),
      h('div', { class: 'node-line num' }, `${node.running}/${node.concurrency} jobs · ${agent}`),
      h('div', { class: 'node-line' }, node.sleeps_when_idle ? 'Sleeps when idle' : 'Stays on'),
      (node.can_wake || node.can_sleep) && h('div', { class: 'node-actions' },
        node.can_wake && h('button', { class: 'small', onclick: () => power(node.name, 'wake') }, 'Wake'),
        node.can_sleep && h('button', { class: 'small', onclick: () => power(node.name, 'sleep') }, 'Sleep')));
  };
  return h('section', { class: 'lane', 'aria-label': 'Machines' },
    h('div', { class: 'lane-label' }, 'Machines'),
    data.nodes.length ? h('div', { class: 'rail' }, data.nodes.map(tile)) : h('div', { class: 'muted' }, 'No nodes'));
}

const SCREENS = {
  online: ['ready', 'Awake', 'good'],
  in_use: ['in use', 'Someone is using it', 'warn'],
  waking: ['z z z', 'Waking', 'warn'],
  going_to_sleep: ['z z z', 'Going to sleep', 'muted'],
  no_endpoint: ['no model server', 'On, but not answering', 'bad'],
  unreachable: ['z z z', 'Did not wake', 'bad'],
  offline: ['z z z', 'Asleep', 'muted'],
};
const SHOWN = 4;

function lane(node, waiting, running, done) {
  let [screen, word, tone] = SCREENS[node.status] || [node.status, node.status, 'muted'];
  let flow = 'none';
  let wire = '';
  if (running.length) {
    [word, tone, flow, wire] = ['Working', 'busy', 'run', 'running'];
  } else if (node.status === 'waking') {
    [flow, wire] = ['wake', 'wake'];
  } else if (waiting.length) {
    [flow, wire] = ['hold', node.status === 'in_use' ? 'waiting for them to finish' : 'waiting'];
  }
  const ticket = (job) => h('button', { class: 'ticket', title: job.waiting_on, onclick: () => openJob(job.id) },
    h('span', { class: 'dot' }),
    h('span', { class: 'ticket-title' }, job.client && h('span', { class: 'badge from' }, job.client), job.title));
  const working = running.map((job) => h('button', { class: 'screen-job', onclick: () => openJob(job.id) }, job.title));
  return h('section', { class: 'flow', 'data-tone': tone, 'data-flow': flow, 'aria-label': node.name },
    h('div', { class: 'flow-queue' },
      h('div', { class: 'lane-label' }, 'Queue'),
      waiting.length ? waiting.slice(0, SHOWN).map(ticket) : h('div', { class: 'ticket ghost' }, 'Nothing waiting'),
      waiting.length > SHOWN && h('div', { class: 'muted more' }, `+ ${waiting.length - SHOWN} more`)),
    h('div', { class: 'wire' }, h('div', { class: 'wire-label' }, wire), h('div', { class: 'wire-line' })),
    h('div', { class: 'machine' },
      h('div', { class: 'lane-label' }, node.name),
      h('div', { class: 'monitor' },
        h('div', { class: 'screen', 'data-lit': String(node.status === 'online' || node.status === 'in_use') },
          running.length ? [working, h('div', { class: 'working' })] : h('div', { class: 'screen-word' }, screen))),
      h('div', { class: 'stand' }),
      h('div', { class: 'machine-word' }, word),
      h('div', { class: 'muted num' }, `done ${done} ${scope()}`),
      (node.can_wake || node.can_sleep) && h('div', { class: 'node-actions' },
        node.can_wake && h('button', { class: 'small', onclick: () => power(node.name, 'wake') }, 'Wake'),
        node.can_sleep && h('button', { class: 'small', onclick: () => power(node.name, 'sleep') }, 'Sleep'))));
}

function live(data) {
  const lanes = data.nodes.map((node) => lane(node,
    data.queued.filter((job) => job.waiting_node === node.name),
    data.running.filter((job) => job.node === node.name),
    data.finished.filter((job) => job.node === node.name && job.state === 'done').length));
  const lost = data.queued.filter((job) => !job.waiting_node);
  return [
    lanes.length ? lanes : h('div', { class: 'empty' }, 'No nodes'),
    lost.length > 0 && panel('No machine', lost.length, lost.map((job) => jobRow(job, job.waiting_on, '')), ''),
  ];
}

function signature(data) {
  return JSON.stringify([
    view.mode, view.window, view.error, data.counts,
    data.nodes.map((n) => [n.name, n.status, n.running, n.agent && n.agent.busy]),
    data.queued.map((j) => [j.id, j.waiting_node]),
    data.running.map((j) => j.id),
  ]);
}

function setMode(mode) {
  view.mode = mode;
  localStorage.setItem(MODE, mode);
  history.replaceState(null, '', location.pathname);
  render();
}

function jobRow(job, where, when) {
  return h('button', { class: 'job', onclick: () => openJob(job.id) },
    h('span', {}, h('span', { class: 'badge', 'data-tone': STATE_TONES[job.state] }, STATE_WORDS[job.state])),
    h('span', { class: 'job-title' }, job.client && h('span', { class: 'badge from' }, job.client), job.title),
    h('span', { class: 'job-where' }, where),
    h('span', { class: 'job-when' }, when),
    h('span', { class: 'mono muted' }, job.id.slice(0, 6)));
}

function panel(title, count, rows, empty, extra) {
  return h('section', { class: 'panel' },
    h('div', { class: 'panel-head' }, h('h2', {}, title), h('span', { class: 'badge num' }, count), h('span', { class: 'spacer' }), extra),
    rows.length ? rows : h('div', { class: 'empty' }, empty));
}

function finished(data) {
  const chip = (value, label, group, current) =>
    h('button', {
      class: 'chip',
      'aria-pressed': String(current === value),
      onclick: () => {
        view[group] = value;
        if (group === 'window') refresh(); else render();
      },
    }, label);
  const shown = data.finished.filter((job) => view.filter === 'all' || job.state === view.filter);
  const controls = h('div', { class: 'chips' },
    chip('all', 'All', 'filter', view.filter),
    chip('done', 'Done', 'filter', view.filter),
    chip('failed', 'Failed', 'filter', view.filter),
    chip('cancelled', 'Cancelled', 'filter', view.filter),
    h('span', { class: 'muted' }, '·'),
    chip('today', 'Today', 'window', view.window),
    chip('24h', '24 hours', 'window', view.window));
  const rows = shown.map((job) => jobRow(job,
    job.state === 'failed' ? job.error : [job.node, job.model].filter(Boolean).join(' · '),
    job.started_at ? `${clock(job.finished_at)} · ${span(job.finished_at - job.started_at)}` : clock(job.finished_at)));
  return panel('Finished', shown.length, rows, 'Nothing yet.', controls);
}

function schedules(data) {
  if (!data.schedules.length) return null;
  const rows = data.schedules.map((s) => h('div', { class: 'job' },
    h('span', { class: 'mono' }, s.cron),
    h('span', { class: 'job-title' }, s.job.prompt || s.job.route || s.job.kind || 'job'),
    h('span', { class: 'job-where' }, s.source),
    h('span', { class: 'job-when' }, `in ${span(s.next_run - data.now)}`),
    h('span', { class: 'mono muted' }, s.id.slice(0, 6))));
  return panel('Schedules', data.schedules.length, rows, '');
}

function header(data) {
  const badges = [];
  if (view.error) badges.push(h('span', { class: 'badge', 'data-tone': 'bad' }, view.error));
  if (data) {
    const asleep = data.nodes.filter((n) => n.status === 'offline').length;
    const used = data.nodes.filter((n) => n.status === 'in_use').length;
    if (used) badges.push(h('span', { class: 'badge', 'data-tone': 'warn' }, `${plural(used, 'machine')} in use`));
    if (asleep) badges.push(h('span', { class: 'badge' }, `${plural(asleep, 'machine')} asleep`));
  }
  return h('header', { class: 'top' },
    h('a', { class: 'brand', href: './' }, h('img', { src: 'icon.svg', alt: '' }), 'idler'),
    data && h('div', { class: 'chips switch', role: 'group', 'aria-label': 'View' },
      ['live', 'list'].map((mode) => h('button', {
        class: 'chip',
        'aria-pressed': String(view.mode === mode),
        onclick: () => setMode(mode),
      }, mode === 'live' ? 'Live' : 'List'))),
    h('span', { class: 'status' }, badges),
    data && h('span', { class: 'who num' }, `v${data.version}`),
    localStorage.getItem(KEY) && h('button', { class: 'quiet', onclick: signOut }, 'Sign out'));
}

function render() {
  if (document.querySelector('dialog[open]')) return;
  const data = view.data;
  if (!data) {
    view.drawn = null;
    app.replaceChildren(header(null), h('main', {},
      h('section', { class: 'hero', 'data-tone': 'bad' },
        h('div', { class: 'hero-mark' }, '!'),
        h('div', {}, h('div', { class: 'hero-head' }, view.error || 'Loading…'),
          h('button', { onclick: refresh }, 'Try again')))));
    return;
  }
  const now = data.now;
  if (view.mode === 'live') {
    const drawn = signature(data);
    if (drawn === view.drawn) return;
    view.drawn = drawn;
    app.replaceChildren(header(data), h('main', {}, hero(data), live(data)));
    return;
  }
  view.drawn = null;
  app.replaceChildren(header(data), h('main', {},
    hero(data),
    cards(data),
    nodes(data),
    panel('Running', data.running.length,
      data.running.map((job) => jobRow(job, `${job.node} · ${job.model}`, span(now - job.started_at))),
      'Nothing running.'),
    panel('Queued', data.queued.length,
      data.queued.map((job) => jobRow(job, job.waiting_on, `${span(now - job.created_at)} ago`)),
      'Nothing waiting.'),
    finished(data),
    schedules(data)));
}

async function refresh() {
  try {
    view.data = await call(`/summary?window=${view.window}`);
    view.error = null;
  } catch (error) {
    if (error instanceof SignedOut) return login();
    view.error = error.message;
  }
  render();
}

function start() {
  clearInterval(view.timer);
  view.timer = setInterval(() => { if (!document.hidden) refresh(); }, REFRESH);
  refresh();
}

function login() {
  clearInterval(view.timer);
  const field = h('input', { type: 'password', autocomplete: 'current-password', placeholder: 'API key', required: true });
  const wrong = Boolean(localStorage.getItem(KEY));
  localStorage.removeItem(KEY);
  app.replaceChildren(h('form', {
    class: 'login',
    onsubmit: (event) => {
      event.preventDefault();
      localStorage.setItem(KEY, field.value.trim());
      start();
    },
  },
    h('a', { class: 'brand', href: './' }, h('img', { src: 'icon.svg', alt: '' }), 'idler'),
    h('div', { class: wrong ? 'badge' : 'muted', 'data-tone': wrong ? 'bad' : null },
      wrong ? 'That key was not accepted' : 'This hub needs its API key.'),
    field,
    h('button', { class: 'primary', type: 'submit' }, 'Sign in')));
  field.focus();
}

function signOut() {
  localStorage.removeItem(KEY);
  location.reload();
}

async function power(name, action) {
  try {
    await call(`/nodes/${encodeURIComponent(name)}/${action}`, { method: 'POST' });
    toast(`${action === 'wake' ? 'Wake' : 'Sleep'} sent to ${name}`);
    refresh();
  } catch (error) {
    toast(error.message, 'bad');
  }
}

async function openJob(id) {
  let job;
  try {
    job = await call(`/jobs/${id}`);
  } catch (error) {
    return toast(error.message, 'bad');
  }
  const fact = (label, value) => value !== null && value !== undefined && value !== '' &&
    h('div', {}, h('div', { class: 'label' }, label), h('div', {}, value));
  const block = (label, text) => text && h('div', {}, h('div', { class: 'label' }, label), h('pre', {}, text));
  const spec = job.spec || {};
  const close = () => { dialog.close(); dialog.remove(); refresh(); };
  const live = job.state === 'queued' || job.state === 'running';
  const dialog = h('dialog', { onclose: () => { dialog.remove(); render(); } },
    h('div', { class: 'dialog-head' },
      h('span', { class: 'badge', 'data-tone': STATE_TONES[job.state] }, STATE_WORDS[job.state]),
      h('h2', { class: 'mono' }, job.id)),
    h('div', { class: 'dialog-body' },
      h('div', { class: 'facts' },
        fact('Kind', spec.kind || 'chat'),
        fact('Node', job.node),
        fact('Model', job.model || spec.model),
        fact('Route', spec.route),
        fact('Priority', job.priority),
        fact('Attempts', job.attempts),
        fact('Submitted', new Date(job.created_at * 1000).toLocaleString()),
        fact('Took', job.started_at && job.finished_at ? span(job.finished_at - job.started_at) : null),
        fact('Client', job.client),
        fact('From', job.source)),
      block('Prompt', spec.prompt || (spec.messages ? JSON.stringify(spec.messages, null, 2) : null)),
      block('Input', typeof spec.input === 'string' ? spec.input : spec.input && JSON.stringify(spec.input, null, 2)),
      block('Audio', spec.audio_url),
      block('Result', job.result),
      block('Error', job.error)),
    h('div', { class: 'dialog-foot' },
      live && h('button', {
        class: 'danger',
        onclick: async () => {
          try {
            await call(`/jobs/${id}`, { method: 'DELETE' });
            toast('Job cancelled');
          } catch (error) {
            toast(error.message, 'bad');
          }
          close();
        },
      }, 'Cancel job'),
      h('button', { onclick: close }, 'Close')));
  document.body.append(dialog);
  dialog.showModal();
}

document.addEventListener('visibilitychange', () => { if (!document.hidden && view.data) refresh(); });
start();
