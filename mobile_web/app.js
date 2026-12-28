const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const native = window.Capacitor?.isNativePlatform() === true;
const categories = [
  ['🎧', '蓝牙耳机', '耳机'], ['💳', '校园卡'], ['🔑', '钥匙'], ['📱', '手机'],
  ['☂️', '雨伞'], ['🥤', '水杯'], ['🔋', '充电宝'], ['🖱️', '鼠标'],
];
// Local-network HTTP pages support getRandomValues but may lack randomUUID.
function randomId() {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

const state = {
  base: native ? localStorage.getItem('shijian-server') || '' : location.origin,
  owner: localStorage.getItem('shijian-owner'),
  direction: '', query: '', days: '7', mine: false, listRequest: 0, matchRequest: 0,
  publishRequest: randomId(),
};
if (!state.owner) {
  state.owner = randomId();
  localStorage.setItem('shijian-owner', state.owner);
}

function escapeHtml(value) {
  const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(value ?? '').replace(/[&<>"']/g, (character) => entities[character]);
}

async function api(path, options = {}) {
  if (!state.base) throw new Error('请先填写电脑服务地址。');
  let response;
  try {
    response = await fetch(state.base + '/api' + path, {
      ...options,
      headers: { 'X-Owner-Id': state.owner, ...options.headers },
    });
  } catch {
    throw new Error('连接不到电脑服务。请确认电脑已启动拾见，并与手机连到同一 Wi-Fi。');
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error ?? '服务暂时不可用。');
  return data;
}

function send(path, method, body) {
  return api(path, { method, body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });
}

function imageMarkup(record, className = '') {
  const path = String(record.image_path ?? '').replaceAll('\\', '/');
  if (!path.startsWith('data/uploads/')) return '';
  return `<img class="${className}" src="${escapeHtml(state.base)}/${encodeURI(path)}" alt="物品照片" loading="lazy">`;
}

function recordCard(record) {
  const direction = record.direction === 'lost' ? '寻物' : '拾获';
  const finish = record.direction === 'lost' ? '标记已找回' : '标记已认领';
  const image = imageMarkup(record) || '<span class="record-placeholder" aria-hidden="true">◈</span>';
  const open = record.status === 'open';
  return `<article class="record-entry"><button class="record-card" data-match="${record.id}">
    ${image}<span><strong>${escapeHtml(record.title)}</strong>
    <span class="record-meta">${escapeHtml(record.campus)} · ${escapeHtml(record.location || '具体地点未提供')}<br>
    ${escapeHtml(record.happened_at.replace('T', ' '))}</span>
    <span class="record-tag ${record.direction}">${direction}${open ? '' : ' · 已结束'}</span></span>
  </button>${state.mine && open ? `<button class="text-button finish-record" data-finish="${record.id}">${finish}</button>` : ''}</article>`;
}

function note(target, message) {
  target.innerHTML = '';
  const line = document.createElement('p');
  line.className = 'loading-line';
  line.setAttribute('role', 'status');
  line.textContent = message;
  target.append(line);
}

async function loadRecords() {
  const request = ++state.listRequest;
  const list = $('#recordList');
  $('#recordsHeading').textContent = state.mine ? '我的记录' : '最近线索';
  $('.filter-row').hidden = state.mine;
  $('#directionFilter').hidden = state.mine;
  note(list, state.base ? '正在读取记录…' : '连接电脑后即可查看记录。');
  if (!state.base) return;
  try {
    const query = new URLSearchParams({ q: state.query, direction: state.direction, days: state.days });
    const { records } = await api(state.mine ? '/me/records' : `/records?${query}`);
    if (request !== state.listRequest) return;
    if (!records.length) {
      note(list, state.mine ? '你还没有在这个应用里发布记录。' : '没有符合条件的记录。');
      return;
    }
    list.innerHTML = records.map(recordCard).join('');
  } catch (error) {
    if (request === state.listRequest) note(list, error.message);
  }
}

function percent(score) {
  return score == null ? '—' : `${Math.round(score * 100)}%`;
}

function matchCard(result, index, canConfirm) {
  const record = result.record;
  const conflicts = [...new Set(result.conflicts)];
  const missing = ['具体地点未提供', '显著特征未提供'].filter((value) => conflicts.includes(value));
  const other = conflicts.filter((value) => !missing.includes(value));
  const warnings = [missing.join('，'), ...other].filter(Boolean);
  const actions = canConfirm && !result.confirmed
    ? `<div class="match-actions">
        ${result.feedback === 'match' ? '' : `<button data-verdict="match" data-candidate="${record.id}">确认可能匹配</button>`}
        <button data-verdict="not_match" data-candidate="${record.id}">不匹配</button></div>`
    : '';
  const feedback = result.confirmed ? '双方均已确认'
    : result.feedback === 'match' ? '你已确认，对方联系方式已显示，等待对方确认'
    : result.reverse_confirmed ? '对方已确认，等待你核实' : '';
  const review = result.review;
  const warningsToShow = review ? [...new Set(review.conflicts || [])] : warnings;
  return `<article class="match-card">
    <div class="match-score">${Math.round((result.score == null ? result.base_score : result.score) * 100)}<small>${result.review_state === 'completed' ? '最终分' : '初排分'}</small></div>
    ${imageMarkup(record, 'match-image') || '<span class="match-image empty" aria-hidden="true"></span>'}
    <div class="match-body"><strong>候选 ${index + 1} · ${escapeHtml(record.title)}</strong>
      ${result.status === '匹配证据较弱' ? '<div class="weak-evidence">匹配证据较弱</div>' : ''}
      <p>${escapeHtml(record.description)}</p>
      <p>${escapeHtml(record.campus)} · ${escapeHtml(record.location || '具体地点未提供')}</p>
      <p>图片 ${percent(result.image_score)} · 文字 ${percent(result.text_score)} · 颜色 ${percent(result.color_score ?? result.attribute_score)} · 时空 ${percent(result.context_score)}</p>
      ${warningsToShow.length ? `<p class="conflict">${review ? 'AI 需要核对' : '需要核对'}：${escapeHtml(warningsToShow.join('、'))}</p>` : ''}
      ${review ? `
        ${review.agreements?.length ? `<div class="ai-box ai-agreement"><strong>AI 相符证据</strong><p>${escapeHtml(review.agreements.join('、'))}</p></div>` : ''}
        ${review.unknowns?.length ? `<div class="ai-box ai-unknown"><strong>AI 无法判断</strong><p>${escapeHtml(review.unknowns.join('、'))}</p></div>` : ''}
        ${review.summary ? `<div class="ai-box ai-opinion"><strong>AI 复核意见</strong><p>${escapeHtml(review.summary)}</p></div>` : ''}` : ''}
      ${result.review_state === 'pending' || result.review_state === 'running' ? '<p>正在进行 AI 复核，请稍候刷新。</p>' : ''}
      ${result.review_state !== 'completed' && result.review_state !== 'not_selected' ? `<p>${escapeHtml(result.uncertainty_reason)}</p>` : ''}
      ${actions}${feedback && (canConfirm || record.contact) ? `<p>${feedback}</p>` : ''}
      ${record.contact ? `<p class="contact">联系方式：${escapeHtml(record.contact)}</p>` : ''}</div>
  </article>`;
}

async function loadMatches(id, scroll = true) {
  const request = ++state.matchRequest;
  if (Number(id) !== state.sourceId) state.batchId = null;
  state.sourceId = Number(id);
  $('#matchPanel').hidden = false;
  $('#matchTitle').textContent = '智能匹配';
  $('#matchStatus').textContent = '';
  const list = $('#matchList');
  note(list, '正在比较照片、文字和时空信息…');
  if (scroll) $('#matchPanel').scrollIntoView({ behavior: 'smooth' });
  try {
    const data = state.batchId && !scroll
      ? await api(`/reviews/${state.batchId}`)
      : await api(`/records/${id}/matches`);
    if (request !== state.matchRequest) return;
    $('#matchTitle').textContent = `${data.source.title} · 候选`;
    state.batchId = data.batch_id;
    if (!data.results.length) {
      note(list, data.source.status === 'open' ? '暂未找到可靠候选。' : '这条记录已结束。');
      return;
    }
    if (!data.can_confirm) $('#matchStatus').textContent = '从“我的”打开自己发布的记录，即可提交匹配确认。';
    list.innerHTML = data.results.map((result, index) => matchCard(result, index, data.can_confirm)).join('');
    if (data.batch_state === 'pending' || data.batch_state === 'partial') {
      window.clearTimeout(state.reviewTimer);
      state.reviewTimer = window.setTimeout(() => loadMatches(id, false), 2200);
    }
  } catch (error) {
    if (request === state.matchRequest) note(list, error.message);
  }
}

function openPublish(direction = 'lost') {
  const form = $('#publishForm');
  form.elements.direction.value = direction;
  if (!form.elements.happened_at.value) {
    const today = new Date();
    today.setMinutes(today.getMinutes() - today.getTimezoneOffset());
    form.elements.happened_at.value = today.toISOString().slice(0, 16);
  }
  $('#publishHeading').textContent = direction === 'found' ? '发布拾获记录' : '发布寻物记录';
  $('#publishPanel').hidden = false;
  $('#publishPanel').scrollIntoView({ behavior: 'smooth' });
}

function selectedPhoto() {
  const camera = $('#publishForm').elements.camera;
  const image = $('#publishForm').elements.image;
  return camera.files[0] || image.files[0] || null;
}

$('#categoryGrid').innerHTML = categories.map(([icon, name, keyword]) =>
  `<button class="category-chip" data-query="${keyword || name}"><span>${icon}</span><strong>${name}</strong></button>`).join('');
$('#categoryGrid').onclick = (event) => {
  const category = event.target.closest('[data-query]');
  if (!category) return;
  state.mine = false;
  state.query = $('#searchInput').value = category.dataset.query;
  loadRecords();
  $('.records-section').scrollIntoView({ behavior: 'smooth' });
};
$('#clearFilter').onclick = () => {
  state.query = $('#searchInput').value = '';
  state.direction = '';
  state.days = $('#daysFilter').value = '7';
  state.mine = false;
  $$('#directionFilter button').forEach((button) => button.classList.toggle('active', !button.dataset.direction));
  loadRecords();
};
$('#searchInput').oninput = (event) => {
  state.query = event.target.value;
  loadRecords();
};
$('#daysFilter').onchange = (event) => {
  state.days = event.target.value;
  loadRecords();
};
$$('#directionFilter button').forEach((button) => {
  button.onclick = () => {
    state.direction = button.dataset.direction;
    $$('#directionFilter button').forEach((item) => item.classList.toggle('active', item === button));
    loadRecords();
  };
});
$('#recordList').onclick = async (event) => {
  const button = event.target.closest('button');
  if (button?.dataset.match) loadMatches(button.dataset.match);
  if (!button?.dataset.finish || !confirm('确认结束这条记录？')) return;
  button.disabled = true;
  try {
    await send(`/records/${button.dataset.finish}/status`, 'PATCH', { status: 'closed' });
    if (state.sourceId === Number(button.dataset.finish)) $('#matchPanel').hidden = true;
    await loadRecords();
  } catch (error) {
    alert(error.message);
    button.disabled = false;
  }
};
$('#matchList').onclick = async (event) => {
  const button = event.target.closest('[data-verdict]');
  if (!button) return;
  button.disabled = true;
  const source = state.sourceId;
  try {
    await send('/feedback', 'POST', { source_id: source, candidate_id: Number(button.dataset.candidate), verdict: button.dataset.verdict });
    if (source === state.sourceId && !$('#matchPanel').hidden) await loadMatches(source, false);
  } catch (error) {
    $('#matchStatus').textContent = error.message;
    button.disabled = false;
  }
};
$('#publishForm').onsubmit = async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector('[type=submit]');
  const message = $('#formMessage');
  button.disabled = true;
  message.textContent = '正在发布…';
  try {
    const body = new FormData(form);
    body.set('request_id', state.publishRequest);
    const capture = body.get('camera');
    if (capture?.size) body.set('image', capture);
    body.delete('camera');
    const { record } = await api('/records', { method: 'POST', body });
    state.publishRequest = randomId();
    form.reset();
    message.textContent = '';
    $('#publishPanel').hidden = true;
    loadRecords();
    loadMatches(record.id);
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
$('#extractButton').onclick = async () => {
  const photo = selectedPhoto();
  const message = $('#extractMessage');
  if (!photo) {
    message.textContent = '请先选择或拍摄一张照片。';
    return;
  }
  const button = $('#extractButton');
  button.disabled = true;
  message.textContent = '正在识别物品特征…';
  try {
    const body = new FormData();
    body.set('image', photo);
    const result = await api('/ai/extract', { method: 'POST', body });
    const values = result.suggestions || {};
    const form = $('#publishForm');
    for (const field of ['title', 'color', 'distinctive', 'description']) {
      if (!form.elements[field].value.trim() && values[field]) form.elements[field].value = values[field];
    }
    form.elements.extraction_id.value = result.extraction_id;
    message.textContent = '识别结果已填入，请检查并修改后发布。';
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
const photoInputs = ['image', 'camera'].map((name) => $('#publishForm').elements[name]);
photoInputs.forEach((input) => {
  input.onchange = () => {
    if (input.files.length) photoInputs.find((other) => other !== input).value = '';
    $('#publishForm').elements.extraction_id.value = '';
    $('#extractMessage').textContent = '';
  };
});
$$('[data-action]').forEach((button) => {
  button.onclick = () => openPublish(button.dataset.action === 'publish-found' ? 'found' : 'lost');
});
$('#closePublish').onclick = () => { $('#publishPanel').hidden = true; };
$('#closeMatches').onclick = () => { $('#matchPanel').hidden = true; };
$('.bottom-nav').onclick = (event) => {
  const button = event.target.closest('[data-tab]');
  if (!button) return;
  $$('.bottom-nav button').forEach((item) => item.classList.toggle('active', item === button));
  if (button.dataset.tab === 'publish') {
    openPublish();
    return;
  }
  state.mine = button.dataset.tab === 'mine';
  loadRecords();
  if (button.dataset.tab === 'home') window.scrollTo({ top: 0, behavior: 'smooth' });
  else if (button.dataset.tab === 'records' && state.sourceId) loadMatches(state.sourceId);
  else $('.records-section').scrollIntoView({ behavior: 'smooth' });
};
$('#refreshButton').onclick = () => {
  if (native) $('#serverForm').hidden = !$('#serverForm').hidden;
  loadRecords();
  if (!$('#matchPanel').hidden && state.sourceId) loadMatches(state.sourceId, false);
};

if (native) {
  $('#serverForm').hidden = Boolean(state.base);
  $('#serverInput').value = state.base;
  $('#refreshButton').setAttribute('aria-label', '连接设置及刷新');
  $('#serverForm').onsubmit = async (event) => {
    event.preventDefault();
    const message = $('#connectionMessage');
    try {
      const raw = $('#serverInput').value.trim();
      const url = new URL(raw.includes('://') ? raw : `http://${raw}`);
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw new Error();
      message.textContent = '正在连接…';
      const response = await fetch(url.origin + '/api/health', { signal: AbortSignal.timeout(5000) });
      if (!response.ok || !(await response.json()).ok) throw new Error();
      state.base = url.origin;
      localStorage.setItem('shijian-server', state.base);
      $('#serverInput').value = state.base;
      $('#matchPanel').hidden = true;
      state.sourceId = null;
      message.textContent = '已连接电脑服务。';
      $('#serverForm').hidden = true;
      loadRecords();
    } catch {
      message.textContent = '连接失败，请检查同一 Wi-Fi 和电脑窗口显示的地址。';
    }
  };
}
loadRecords();
