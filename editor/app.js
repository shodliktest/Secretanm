import {
  COLORS, DEFAULT_AUDIO, activeScene, buildExport, checks, normalizeAudio,
  normalizeScene, packPlan, parseInput, totalDuration, unpackPlan,
} from './lib.js';

let scenes = [];
let audio = { ...DEFAULT_AUDIO };
let totalSec = 0;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function setScenes(list) {
  scenes = list;
  totalSec = Math.max(totalDuration(scenes), 1);
  $('scrub').max = String(totalSec + 2);
  renderScenes();
  refresh();
}

function renderScenes() {
  const box = $('scenes');
  box.innerHTML = '';
  scenes.forEach((sc, i) => {
    const el = document.createElement('div');
    el.className = 'scene';
    el.innerHTML = `
      <div class="head"><strong>Sahna ${i + 1}</strong>
        <div class="row">
          <button class="btn" data-act="up" title="Yuqoriga">↑</button>
          <button class="btn" data-act="down" title="Pastga">↓</button>
          <button class="btn danger" data-act="del">O'chirish</button>
        </div></div>
      <div class="grid4">
        <input type="text" data-k="title" placeholder="Sarlavha" value="${esc(sc.title)}">
        <input type="number" step="0.1" min="0" data-k="start" value="${sc.start}" title="Boshlanish (s)">
        <input type="number" step="0.1" min="0" data-k="end" value="${sc.end}" title="Tugash (s)">
      </div>
      <input type="text" data-k="image" placeholder="Rasm qidiruv so'zi (ingliz)" value="${esc(sc.image)}" style="margin-top:6px">
      <div class="blocks"></div>
      <button class="btn" data-act="addBlock">+ blok</button>`;
    const bl = el.querySelector('.blocks');
    sc.blocks.forEach((b, j) => {
      const row = document.createElement('div');
      row.className = 'block';
      row.innerHTML = `
        <input type="text" data-k="text" data-j="${j}" value="${esc(b.text)}" placeholder="Matn">
        <select data-k="color" data-j="${j}">${COLORS.map((c) => `<option ${c === b.color ? 'selected' : ''}>${c}</option>`).join('')}</select>
        <button class="btn danger" data-act="delBlock" data-j="${j}">✕</button>`;
      bl.appendChild(row);
    });
    el.addEventListener('input', (e) => onEdit(e, i));
    el.addEventListener('change', (e) => onEdit(e, i));
    el.addEventListener('click', (e) => onAct(e, i));
    box.appendChild(el);
  });
}

function onEdit(e, i) {
  const t = e.target;
  const k = t.dataset.k;
  if (!k) return;
  const sc = scenes[i];
  if (k === 'text' || k === 'color') {
    const j = Number(t.dataset.j);
    sc.blocks[j][k] = t.value;
  } else if (k === 'start' || k === 'end') {
    sc[k] = Number(t.value) || 0;
  } else {
    sc[k] = t.value;
  }
  totalSec = Math.max(totalDuration(scenes), 1);
  $('scrub').max = String(totalSec + 2);
  refresh();
}

function onAct(e, i) {
  const act = e.target.closest('[data-act]')?.dataset.act;
  if (!act) return;
  if (act === 'del') scenes.splice(i, 1);
  if (act === 'up' && i > 0) [scenes[i - 1], scenes[i]] = [scenes[i], scenes[i - 1]];
  if (act === 'down' && i < scenes.length - 1) [scenes[i + 1], scenes[i]] = [scenes[i], scenes[i + 1]];
  if (act === 'addBlock') scenes[i].blocks.push({ text: '', color: 'white' });
  if (act === 'delBlock') scenes[i].blocks.splice(Number(e.target.closest('[data-act]').dataset.j), 1);
  renderScenes();
  refresh();
}

$('addScene').onclick = () => {
  const last = scenes.length ? scenes[scenes.length - 1].end : 0;
  scenes.push(normalizeScene({ start: last, end: last + 5, title: 'Yangi sahna', blocks: [{ text: '', color: 'white' }] }));
  renderScenes();
  refresh();
};

function refresh() {
  const list = checks(scenes, totalSec);
  $('checks').innerHTML = list.map(([lvl, msg]) => `<li class="${lvl}">${esc(msg)}</li>`).join('');
  showScreen();
}

function showScreen() {
  const t = Number($('scrub').value);
  $('timeOut').textContent = t.toFixed(1);
  $('totOut').textContent = totalSec.toFixed(1);
  const idx = activeScene(scenes, t);
  const sc = idx >= 0 ? scenes[idx] : null;
  $('screen').innerHTML = sc
    ? `<div class="t">${esc(sc.title)}</div>` +
      sc.blocks.filter((b) => b.text.trim()).map((b) => `<div class="b" style="color:${cssColor(b.color)}">${esc(b.text)}</div>`).join('')
    : '';
}

const CSS = { white: '#f5f5f5', yellow: '#ffd54a', blue: '#5aa9ff', cyan: '#38bdf8', green: '#7ee787', red: '#ff6b6b' };
const cssColor = (c) => CSS[c] || '#f5f5f5';

function bindAudio() {
  const sp = $('speed'), vo = $('volume'), of = $('offset');
  const sync = () => {
    audio = normalizeAudio({ speed: sp.value, volume: vo.value, offset: of.value });
    $('speedOut').textContent = audio.speed.toFixed(2);
    $('volOut').textContent = audio.volume.toFixed(2);
    $('offOut').textContent = audio.offset.toFixed(1);
    const p = $('player');
    p.playbackRate = audio.speed;
    p.volume = Math.min(1, audio.volume);
  };
  [sp, vo, of].forEach((el) => el.addEventListener('input', sync));
  sync();
  $('audioIn').onchange = (e) => {
    const f = e.target.files[0];
    if (f) $('player').src = URL.createObjectURL(f);
  };
}

$('loadBtn').onclick = () => loadText($('pasteIn').value);
$('fileIn').onchange = async (e) => {
  const f = e.target.files[0];
  if (f) loadText(await f.text());
};

function loadText(text) {
  try {
    const data = parseInput(text);
    setScenes(data.scenes);
    audio = data.audio;
    $('speed').value = audio.speed;
    $('volume').value = audio.volume;
    $('offset').value = audio.offset;
    bindAudioSync();
    $('loadMsg').textContent = `Yuklandi: ${scenes.length} ta sahna.`;
  } catch (err) {
    $('loadMsg').textContent = `Xato: ${err.message}`;
  }
}

function bindAudioSync() {
  ['speed', 'volume', 'offset'].forEach((id) => $(id).dispatchEvent(new Event('input')));
}

$('scrub').addEventListener('input', showScreen);

function exportObj() {
  return buildExport(scenes, audio);
}

$('exportBtn').onclick = () => {
  const blob = new Blob([JSON.stringify(exportObj(), null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'tahrir_reja.json';
  a.click();
  $('exportMsg').textContent = 'JSON yuklab olindi.';
};

$('copyBtn').onclick = async () => {
  await navigator.clipboard.writeText(JSON.stringify(exportObj(), null, 2));
  $('exportMsg').textContent = 'Nusxalandi.';
};

bindAudio();

// Streamlit'dan kelgan ssenariy (?plan=...) va qaytish manzili (?back=...)
const qp = new URLSearchParams(location.search);
const backUrl = qp.get('back') || '';
const planToken = qp.get('plan');
$('backBtn').hidden = !backUrl;
if (planToken) {
  unpackPlan(planToken)
    .then((text) => { $('pasteIn').value = text; loadText(text); })
    .catch((err) => { $('loadMsg').textContent = `Streamlit'dan ssenariy o'qilmadi: ${err.message}`; });
}

$('backBtn').onclick = async () => {
  const token = await packPlan(JSON.stringify(exportObj(), null, 0));
  const url = new URL(backUrl);
  url.searchParams.set('plan', token);
  if (url.toString().length > 7000) {
    $('exportMsg').textContent = "Ssenariy juda katta, URL orqali yuborib bo'lmadi: JSON yuklab olib Streamlit'ga yuklang.";
    $('exportBtn').click();
    return;
  }
  location.href = url.toString();
};
