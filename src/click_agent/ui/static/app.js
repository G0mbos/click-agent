// Demo-Oberfläche des Click Agent. Text wird nur über textContent gesetzt.
import RFB from '/novnc/core/rfb.js';

const SCREEN = { width: 1280, height: 800 };
const $ = (id) => document.getElementById(id);
const STATE_LABELS = {
  running: 'Läuft',
  erfolg: 'Erfolg',
  braucht_input: 'Braucht Eingabe',
  fehlgeschlagen: 'Fehlgeschlagen',
  abgebrochen: 'Abgebrochen',
};
const CAUSE_TEXT = {
  stopped_by_human: 'Vom Menschen gestoppt.',
  budget_steps: 'Schrittlimit erreicht.',
  budget_cost: 'Kostenlimit erreicht.',
  budget_time: 'Zeitlimit erreicht.',
};

let templates = [];
let running = false;
let maxCost = 0;
let lastStep = 0;
let goalDirty = false;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function postJson(url, body) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  return { status: response.status, data };
}

function setBadge(state) {
  const badge = $('state');
  badge.className = 'badge badge-' + (state === 'running' ? 'running' : state);
  badge.textContent = STATE_LABELS[state] || 'Bereit';
}

function setRunning(value) {
  running = value;
  $('start').disabled = value;
  $('stop').disabled = !value;
  $('template').disabled = value;
  $('model').disabled = value;
  $('goal').disabled = value;
  $('budget').disabled = value;
}

function describeAction(action) {
  switch (action.kind) {
    case 'click':
    case 'double_click':
    case 'right_click':
    case 'scroll':
      return `${action.kind} (${action.x}, ${action.y})`;
    case 'drag':
      return `drag (${action.x}, ${action.y}) nach (${action.to_x}, ${action.to_y})`;
    case 'type_text':
      return `Text: "${action.text}"`;
    case 'key':
      return `Taste: ${action.keys.join('+')}`;
    default:
      return action.kind;
  }
}

// --- Overlay: Ringe und Beschriftung über dem Live-Bild --------------------------------------

function pct(value, total) {
  return (value / total) * 100 + '%';
}

function addTemporary(node, ms) {
  $('overlay').appendChild(node);
  setTimeout(() => node.remove(), ms);
}

function showAction(action) {
  const x = action.x;
  const y = action.y;
  if (typeof x === 'number' && typeof y === 'number') {
    const ring = el('div', 'ring');
    ring.style.left = pct(x, SCREEN.width);
    ring.style.top = pct(y, SCREEN.height);
    addTemporary(ring, 700);
    const label = el('div', 'ring-label', action.kind);
    label.style.left = pct(x, SCREEN.width);
    label.style.top = pct(y, SCREEN.height);
    addTemporary(label, 1000);
  }
  if (action.kind === 'drag') {
    const stage = $('overlay').getBoundingClientRect();
    const dx = ((action.to_x - x) / SCREEN.width) * stage.width;
    const dy = ((action.to_y - y) / SCREEN.height) * stage.height;
    const line = el('div', 'drag-line');
    line.style.left = pct(x, SCREEN.width);
    line.style.top = pct(y, SCREEN.height);
    line.style.width = Math.hypot(dx, dy) + 'px';
    line.style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
    addTemporary(line, 1000);
  }
  if (action.kind === 'type_text' || action.kind === 'key') {
    const band = el('div', 'band', describeAction(action));
    addTemporary(band, 1500);
  }
}

// --- Ereignisse -------------------------------------------------------------------------------

function resetRun(event) {
  SCREEN.width = event.screen.width;
  SCREEN.height = event.screen.height;
  maxCost = Number(event.max_cost_usd);
  lastStep = 0;
  $('log').replaceChildren();
  $('log-empty').hidden = true;
  $('end-card').hidden = true;
  $('confirm-box').hidden = true;
  $('input-box').hidden = true;
  $('step').textContent = '0';
  $('tokens').textContent = '0';
  $('cost').textContent = '$0.0000';
  $('meter-fill').style.width = '0%';
  setBadge('running');
  setRunning(true);
}

function addLogEntry(event) {
  const item = el('li', event.type === 'problem' ? 'problem' : '');
  const head = el('div', 'head');
  head.append(el('span', 'num', String(event.step)));
  const what =
    event.type === 'problem' ? `Problem: ${event.event}` : describeAction(event.action);
  head.append(el('span', 'what', what));
  item.append(head);
  const why = event.type === 'problem' ? event.detail : event.rationale;
  if (why) item.append(el('div', 'why', why));
  $('log').prepend(item);
}

function updateTotals(event) {
  const cost = Number(event.cost_usd);
  $('tokens').textContent = String(event.input_tokens + event.output_tokens);
  $('cost').textContent = '$' + cost.toFixed(4);
  const share = maxCost > 0 ? Math.min(100, (cost / maxCost) * 100) : 0;
  const fill = $('meter-fill');
  fill.style.width = share + '%';
  fill.className = 'meter-fill' + (share >= 100 ? ' full' : share >= 75 ? ' hot' : '');
}

function showEnd(event) {
  const card = $('end-card');
  card.className = 'card end state-' + event.state;
  card.hidden = false;
  $('end-title').textContent = STATE_LABELS[event.state] || event.state;
  $('end-cause').textContent = event.cause;
  $('end-reason').textContent = CAUSE_TEXT[event.cause] || event.reason;
  const note = $('end-note');
  note.hidden = !(event.state === 'erfolg' && !event.verified);
  note.textContent = 'Nicht automatisch geprüft: Das Ergebnis beruht auf der Meldung des Modells.';
  $('confirm-box').hidden = true;
  $('input-box').hidden = true;
  $('tokens').textContent = String(event.input_tokens + event.output_tokens);
  $('cost').textContent = '$' + Number(event.cost_usd).toFixed(4);
  setBadge(event.state);
  setRunning(false);
}

let confirmId = null;
let inputId = null;

function handle(event) {
  switch (event.type) {
    case 'run_started':
      resetRun(event);
      break;
    case 'decision':
      lastStep = event.step;
      $('step').textContent = String(event.step);
      addLogEntry(event);
      updateTotals(event);
      showAction(event.action);
      break;
    case 'problem':
      addLogEntry(event);
      break;
    case 'confirm_request':
      confirmId = event.request_id;
      $('confirm-action').textContent = describeAction(event.action);
      $('confirm-reason').textContent = event.reason;
      $('confirm-box').hidden = false;
      break;
    case 'confirm_done':
      if (event.request_id === confirmId) $('confirm-box').hidden = true;
      break;
    case 'input_request':
      inputId = event.request_id;
      $('input-question').textContent = event.question;
      $('input-text').value = '';
      $('input-box').hidden = false;
      $('input-text').focus();
      break;
    case 'input_done':
      if (event.request_id === inputId) $('input-box').hidden = true;
      break;
    case 'end':
      showEnd(event);
      break;
    default:
      break;
  }
}

function connectEvents() {
  const source = new EventSource('/api/events');
  source.onmessage = (message) => {
    try {
      handle(JSON.parse(message.data));
    } catch (error) {
      console.error('Ereignis nicht lesbar', error);
    }
  };
}

// --- Live-Bild über noVNC (nur Ansicht) -------------------------------------------------------

function connectScreen() {
  const status = $('screen-status');
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
  const rfb = new RFB($('screen'), `${scheme}://${location.host}/vnc`);
  rfb.viewOnly = true;
  rfb.scaleViewport = true;
  rfb.resizeSession = false;
  rfb.addEventListener('connect', () => {
    status.textContent = 'Live';
    status.className = 'screen-status live';
  });
  rfb.addEventListener('disconnect', () => {
    status.textContent = 'Verbindung getrennt, neuer Versuch …';
    status.className = 'screen-status';
    setTimeout(connectScreen, 2000);
  });
}

// --- Formular ---------------------------------------------------------------------------------

function currentTemplate() {
  return templates.find((t) => t.name === $('template').value);
}

function updateGoalHint() {
  const template = currentTemplate();
  const goal = $('goal').value.trim();
  $('goal-count').textContent = `${$('goal').value.length} / 500`;
  $('goal-kind').textContent =
    template && goal === template.goal.trim()
      ? 'Vorlage: Das Ergebnis wird automatisch geprüft.'
      : 'Eigene Aufgabe: Das Ergebnis wird nicht automatisch geprüft.';
}

function fillTemplates(list) {
  templates = list;
  const select = $('template');
  select.replaceChildren();
  for (const template of list) {
    const option = el('option', '', template.title);
    option.value = template.name;
    select.append(option);
  }
  if (list.length > 0) {
    $('goal').value = list[0].goal;
    updateGoalHint();
  }
}

async function loadTemplates() {
  const response = await fetch('/api/templates');
  fillTemplates(await response.json());
}

async function loadModels() {
  const response = await fetch('/api/models');
  const models = await response.json();
  const select = $('model');
  select.replaceChildren();
  for (const model of models) {
    const option = el('option', '', model.title);
    option.value = model.name;
    select.append(option);
  }
}

function message(text) {
  $('form-message').textContent = text;
}

async function onStart(event) {
  event.preventDefault();
  message('');
  const body = {
    template: $('template').value,
    model: $('model').value,
    goal: $('goal').value,
    max_cost_usd: Number($('budget').value).toFixed(2),
  };
  const { status, data } = await postJson('/api/start', body);
  if (status === 409) message('Es läuft bereits ein Lauf.');
  else if (status === 400) message(data.error || 'Modell nicht verfügbar.');
  else if (status === 422) message('Eingabe ungültig: ' + (data.fields || []).join(', '));
  else if (status !== 202) message('Start fehlgeschlagen (' + status + ').');
}

async function onStop() {
  await postJson('/api/stop', {});
}

async function answer(approved) {
  if (confirmId === null) return;
  await postJson('/api/confirm', { request_id: confirmId, approved });
}

$('input-form').addEventListener('submit', async (submitEvent) => {
  submitEvent.preventDefault();
  if (inputId === null) return;
  await postJson('/api/answer', { request_id: inputId, text: $('input-text').value });
});
$('start-form').addEventListener('submit', onStart);
$('stop').addEventListener('click', onStop);
$('confirm-yes').addEventListener('click', () => answer(true));
$('confirm-no').addEventListener('click', () => answer(false));
$('template').addEventListener('change', () => {
  const template = currentTemplate();
  if (template) $('goal').value = template.goal;
  goalDirty = false;
  updateGoalHint();
});
$('goal').addEventListener('input', () => {
  goalDirty = true;
  updateGoalHint();
});

Promise.all([loadTemplates(), loadModels()]).then(() => {
  connectEvents();
  connectScreen();
});
