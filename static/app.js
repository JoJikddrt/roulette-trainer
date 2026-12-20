const ROWS = [
  [3, 6, 9, 12, 15, 18, 21, 24, 27, 30, 33, 36],
  [2, 5, 8, 11, 14, 17, 20, 23, 26, 29, 32, 35],
  [1, 4, 7, 10, 13, 16, 19, 22, 25, 28, 31, 34],
];
const RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);
const COLOR_TITLES = { red: 'Красное', black: 'Чёрное', green: 'Зелёное (0/00)' };
const cells = {};

function colorClass(number) {
  const value = String(number);
  if (value === '0' || value === '00') return 'green';
  return RED.has(Number(value)) ? 'red' : 'black';
}

function makeCell(number) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `cell ${colorClass(number)}`;
  button.textContent = number;
  button.addEventListener('click', () => sendSpin(number));
  cells[String(number)] = button;
  return button;
}

function buildTable() {
  const table = document.getElementById('table');
  const zeros = document.createElement('div');
  zeros.className = 'zeros';
  zeros.append(makeCell('00'), makeCell('0'));
  table.append(zeros);
  for (const row of ROWS) {
    for (const number of row) table.append(makeCell(number));
  }
}

function updateCells(state) {
  for (const [number, button] of Object.entries(cells)) {
    let probabilityElement = button.querySelector('.cell-prob');
    if (!probabilityElement) {
      probabilityElement = document.createElement('span');
      probabilityElement.className = 'cell-prob';
      button.append(probabilityElement);
    }
    const probability = state.number_probabilities
      ? state.number_probabilities[number]
      : null;
    probabilityElement.textContent =
      probability === null || probability === undefined ? '' : formatPercent(probability);
    button.classList.remove('gold', 'silver', 'bronze', 'dim', 'blue-outline');
    if (probability !== null && probability !== undefined) {
      if (probability >= 50) button.classList.add('gold');
      else if (probability >= 25) button.classList.add('silver');
      else if (probability >= 10) button.classList.add('bronze');
      if (probability < 1) button.classList.add('dim');
    }
    const absence = state.absence ? state.absence[number] : 0;
    if (absence > 100) button.classList.add('blue-outline');
  }
}

function setStatus(text) {
  document.getElementById('status').textContent = text;
}

async function post(url, body) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Ошибка запроса');
  return data;
}

async function sendSpin(number) {
  try {
    const state = await post('/api/spin', { number });
    render(state);
    setStatus(`Записано число ${number}`);
  } catch (error) {
    setStatus(error.message);
  }
}

async function sendSkip() {
  const input = document.getElementById('skip-missed');
  const missed = input.value === '' ? null : Number(input.value);
  try {
    const state = await post('/api/skip', missed === null ? {} : { missed });
    render(state);
    input.value = '';
    setStatus(
      missed === null
        ? 'Пропуск записан (количество неизвестно)'
        : `Пропуск записан: ${missed} спинов`
    );
  } catch (error) {
    setStatus(error.message);
  }
}

async function undoLast() {
  try {
    const state = await post('/api/undo');
    render(state);
    setStatus(state.undone ? 'Последнее действие отменено' : 'Нечего отменять');
  } catch (error) {
    setStatus(error.message);
  }
}

async function exportSession() {
  try {
    const data = await post('/api/export');
    if (data.state) render(data.state);
    setStatus(data.path ? `Файл сохранён: ${data.path}` : 'Нет данных для экспорта');
  } catch (error) {
    setStatus(error.message);
  }
}

function numberChip(number, extraClass) {
  const chip = document.createElement('span');
  chip.className = `chip ${colorClass(number)} ${extraClass || ''}`;
  chip.textContent = number;
  return chip;
}

function formatPercent(value) {
  return value === null ? '—' : `${Number(value).toFixed(1)}%`;
}

function renderTop3(top3) {
  const container = document.getElementById('top3');
  container.replaceChildren();
  if (!top3.length) {
    container.textContent = 'Недостаточно данных: отметьте первые спины.';
    document.getElementById('next-prediction').textContent = '';
    return;
  }
  top3.forEach((item, index) => {
    const card = document.createElement('div');
    card.className = 'top-card';
    const place = document.createElement('span');
    place.className = 'top-place';
    place.textContent = `${index + 1}`;
    const probability = document.createElement('span');
    probability.className = 'top-probability';
    probability.textContent = formatPercent(item.probability);
    const count = document.createElement('span');
    count.className = 'top-count';
    count.textContent = `совпадений: ${item.count}`;
    const pattern = document.createElement('span');
    pattern.className = 'top-pattern';
    pattern.textContent = item.pattern || '';
    card.append(place, numberChip(item.number), probability, count, pattern);
    container.append(card);
  });
  const first = top3[0];
  document.getElementById('next-prediction').textContent =
    `Следующий прогноз: число ${first.number} (${formatPercent(first.probability)}) — ${first.pattern}.`;
}

function renderColors(colors) {
  const container = document.getElementById('colors');
  container.replaceChildren();
  if (!colors.length) {
    container.textContent = 'Недостаточно данных.';
    return;
  }
  for (const item of colors) {
    const element = document.createElement('div');
    element.className = `color-prob ${item.color}`;
    const label = document.createElement('span');
    label.textContent = COLOR_TITLES[item.color];
    const value = document.createElement('span');
    value.className = 'color-value';
    value.textContent = formatPercent(item.probability);
    element.append(label, value);
    container.append(element);
  }
}

function renderGroups(groups) {
  const containers = {
    dozens: document.getElementById('dozens'),
    rows: document.getElementById('rows'),
    parity: document.getElementById('parity'),
    halves: document.getElementById('halves'),
  };
  for (const container of Object.values(containers)) container.replaceChildren();
  if (!groups.length) {
    containers.dozens.textContent = 'Недостаточно данных.';
    return;
  }
  for (const group of groups) {
    let container;
    if (group.id.startsWith('dozen')) container = containers.dozens;
    else if (group.id.startsWith('row')) container = containers.rows;
    else if (group.id === 'even' || group.id === 'odd') container = containers.parity;
    else container = containers.halves;
    const element = document.createElement('div');
    element.className = 'group-prob';
    const label = document.createElement('span');
    label.className = 'group-label';
    label.textContent = group.label;
    const value = document.createElement('span');
    value.className = 'group-value';
    value.textContent = formatPercent(group.probability);
    element.append(label, value);
    container.append(element);
  }
}

function renderZeros(state) {
  document.getElementById('zero-prob').textContent = `0 — ${formatPercent(state.zero_probability)}`;
  document.getElementById('double-zero-prob').textContent =
    `00 — ${formatPercent(state.double_zero_probability)}`;
  document.getElementById('pattern-label').textContent = state.top3.length
    ? `Основа прогноза: ${state.pattern}.`
    : '';
}

function renderStats(stats) {
  const container = document.getElementById('stats');
  container.replaceChildren();
  const items = [
    ['Выпало спинов', stats.total_spins],
    ['Пропусков', stats.total_skips],
    ['Прогнозов сделано', stats.predictions],
    ['Точных прогнозов', stats.correct_predictions],
    ['Точность прогнозов', formatPercent(stats.accuracy_percent)],
    ['Попаданий в топ-3', stats.top3_hits],
    ['Доля попаданий в топ-3', formatPercent(stats.top3_rate_percent)],
  ];
  for (const [label, value] of items) {
    const item = document.createElement('div');
    item.className = 'stat-item';
    const labelElement = document.createElement('span');
    labelElement.className = 'stat-label';
    labelElement.textContent = label;
    const valueElement = document.createElement('span');
    valueElement.className = 'stat-value';
    valueElement.textContent = value;
    item.append(labelElement, valueElement);
    container.append(item);
  }
}

function renderFeed(last20) {
  const container = document.getElementById('feed');
  container.replaceChildren();
  if (!last20.length) {
    container.textContent = 'Пока пусто.';
    return;
  }
  for (const number of last20) container.append(numberChip(number));
}

function render(state) {
  renderTop3(state.top3);
  renderColors(state.colors);
  renderGroups(state.groups);
  renderZeros(state);
  renderStats(state.stats);
  renderFeed(state.last20);
  updateCells(state);
}

async function loadState() {
  try {
    const response = await fetch('/api/state');
    render(await response.json());
  } catch (error) {
    setStatus(`Не удалось загрузить состояние: ${error.message}`);
  }
}

buildTable();
document.getElementById('undo-btn').addEventListener('click', undoLast);
document.getElementById('skip-btn').addEventListener('click', sendSkip);
document.getElementById('export-btn').addEventListener('click', exportSession);
loadState();
