import {
  COLORS, DEFAULT_AUDIO, activeScene, buildExport, checks, clamp, normalizeAudio,
  normalizeScene, packPlan, parseInput, totalDuration, unpackPlan,
} from './lib.js';

const LABEL_W = 120;        // track-label ustuni (style.css: --label-w)
const FPS = 30;
// doskada.py COLORS bilan bir xil (bo'r ranglari)
const CSS_COLOR = { white: '#eef0e8', yellow: '#fadc5c', blue: '#8cccfa', cyan: '#78e6f0', green: '#78f582', red: '#ff695f' };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const r1 = (v) => Math.round(v * 10) / 10;

const st = {
  scenes: [],
  audio: { ...DEFAULT_AUDIO },
  audioDur: 0,
  peaks: null,
  sel: -1,
  t: 0,
  playing: false,
  loop: false,
  px: 60,            // 1 sekund necha piksel
};

const player = $('player');
const qp = new URLSearchParams(location.search);
const backUrl = qp.get('back') || '';   // Streamlit manzili (qaytish uchun)
const planToken = qp.get('plan');       // Streamlit'dan kelgan ssenariy
let raf = 0;
let lastTs = 0;
let drag = null;
let shownIdx = -2;

const total = () => totalDuration(st.scenes);
const timelineLen = () => Math.max(total(), st.audioDur, 1) + 3;
const hasAudio = () => st.audioDur > 0 && !!player.getAttribute('src');
const xToTime = (clientX) => {
  const rect = $('tlInner').getBoundingClientRect();
  return clamp((clientX - rect.left - LABEL_W) / st.px, 0, timelineLen());
};

function fmt(s) {
  const m = Math.floor(s / 60);
  const sec = s - m * 60;
  return `${String(m).padStart(2, '0')}:${sec.toFixed(2).padStart(5, '0')}`;
}

let toastTimer = 0;
function toast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2800);
}

/* ---------- Ssenariy yuklash ---------- */

function loadText(text) {
  try {
    const data = parseInput(text);
    st.scenes = data.scenes;
    st.sel = data.scenes.length ? 0 : -1;
    setAudioControls(data.audio);
    $('loadMsg').textContent = `Yuklandi: ${st.scenes.length} ta sahna.`;
    seekTo(0);
    renderAll();
  } catch (err) {
    $('loadMsg').textContent = `Xato: ${err.message}`;
  }
}

$('loadBtn').onclick = () => loadText($('pasteIn').value);
$('fileIn').onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  const text = await f.text();
  $('pasteIn').value = text;
  loadText(text);
};

/* ---------- Audio sozlamalari ---------- */

function setAudioControls(a) {
  $('speed').value = a.speed;
  $('volume').value = a.volume;
  $('offset').value = a.offset;
  syncAudio();
}

function syncAudio() {
  st.audio = normalizeAudio({ speed: $('speed').value, volume: $('volume').value, offset: $('offset').value });
  $('speedOut').textContent = st.audio.speed.toFixed(2);
  $('volOut').textContent = st.audio.volume.toFixed(2);
  $('offOut').textContent = st.audio.offset.toFixed(1);
  player.playbackRate = st.audio.speed;
  player.volume = Math.min(1, st.audio.volume);
  renderJson();
}
['speed', 'volume', 'offset'].forEach((id) => $(id).addEventListener('input', syncAudio));

$('audioIn').onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  if (player.getAttribute('src')) URL.revokeObjectURL(player.getAttribute('src'));
  player.src = URL.createObjectURL(f);
  player.playbackRate = st.audio.speed;
  player.onloadedmetadata = () => {
    if (Number.isFinite(player.duration)) st.audioDur = player.duration;
    renderLanes();
    updateTimeUI();
  };
  await decodePeaks(f);
  renderLanes();
  updateTimeUI();
};

// To'lqin shakli uchun audio ma'lumotini bir marta o'qiydi
async function decodePeaks(file) {
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    const ctx = new AC();
    const buf = await ctx.decodeAudioData(await file.arrayBuffer());
    ctx.close();
    const ch = buf.getChannelData(0);
    const N = 2400;
    const step = Math.max(1, Math.floor(ch.length / N));
    const peaks = new Float32Array(N);
    let mx = 0;
    for (let i = 0; i < N; i++) {
      let m = 0;
      const s = i * step;
      for (let j = 0; j < step && s + j < ch.length; j++) {
        const v = Math.abs(ch[s + j]);
        if (v > m) m = v;
      }
      peaks[i] = m;
      if (m > mx) mx = m;
    }
    if (mx > 0) for (let i = 0; i < N; i++) peaks[i] /= mx;
    st.peaks = peaks;
    st.audioDur = buf.duration;
  } catch (err) {
    st.peaks = null;
    toast("Audio to'lqini o'qib bo'lmadi (tinglash ishlaydi).");
  }
}

/* ---------- Sahnalar ro'yxati (chap) ---------- */

function renderList() {
  const q = $('search').value.trim().toLowerCase();
  const ul = $('sceneList');
  if (!st.scenes.length) {
    ul.innerHTML = '<li class="empty">Sahnalar yo\'q. "Ssenariy" bo\'limidan yuklang yoki "+" bosing.</li>';
    return;
  }
  ul.innerHTML = st.scenes
    .map((sc, i) => (q && !sc.title.toLowerCase().includes(q) ? '' : `
      <li class="${i === st.sel ? 'on' : ''}" data-i="${i}">
        <span class="idx">${i + 1}</span>
        <span class="ttl">${esc(sc.title || '(sarlavhasiz)')}</span>
        <span class="rng">${sc.start.toFixed(1)}–${sc.end.toFixed(1)} s</span>
      </li>`))
    .join('');
}

$('sceneList').addEventListener('click', (e) => {
  const li = e.target.closest('li[data-i]');
  if (!li) return;
  const i = Number(li.dataset.i);
  st.sel = i;
  seekTo(st.scenes[i].start);
  renderList();
  renderProps();
  renderLanes();
});

$('search').addEventListener('input', renderList);

$('addScene').onclick = () => {
  const last = total();
  st.scenes.push(normalizeScene({ start: last, end: last + 5, title: 'Yangi sahna', blocks: [{ text: '', color: 'white' }] }));
  st.sel = st.scenes.length - 1;
  renderAll();
};

/* ---------- Sahna xususiyatlari (o'ng) ---------- */

function renderProps() {
  const body = $('propsBody');
  const sc = st.scenes[st.sel];
  if (!sc) {
    body.innerHTML = '<p class="msg">Sahna tanlanmagan.</p>';
    return;
  }
  body.innerHTML = `
    <div class="field"><label>Sarlavha</label>
      <input type="text" data-k="title" value="${esc(sc.title)}"></div>
    <div class="field2">
      <div><label>Boshlanish (s)</label><input type="number" step="0.1" min="0" data-k="start" value="${sc.start}"></div>
      <div><label>Tugash (s)</label><input type="number" step="0.1" min="0" data-k="end" value="${sc.end}"></div>
    </div>
    <div class="field"><label>Rasm qidiruv so'zi (ingliz)</label>
      <input type="text" data-k="image" value="${esc(sc.image)}"></div>
    <div class="field">
      <div class="blocks-head"><label>Matn bloklari</label>
        <button class="btn small" data-act="addBlock">+ blok</button></div>
      ${sc.blocks.map((b, j) => `
        <div class="block">
          <span class="swatch" style="background:${CSS_COLOR[b.color] || '#f5f5f5'}"></span>
          <input type="text" data-k="text" data-j="${j}" value="${esc(b.text)}" placeholder="Matn">
          <select data-k="color" data-j="${j}">${COLORS.map((c) => `<option ${c === b.color ? 'selected' : ''}>${c}</option>`).join('')}</select>
          <button class="icon" data-act="delBlock" data-j="${j}" title="O'chirish">✕</button>
        </div>`).join('')}
    </div>
    <div class="sel-actions">
      <button class="btn small" data-act="up">↑ Yuqoriga</button>
      <button class="btn small" data-act="down">↓ Pastga</button>
      <button class="btn small danger" data-act="del">O'chirish</button>
    </div>`;
}

function onPropEdit(e) {
  const t = e.target;
  const k = t.dataset.k;
  const sc = st.scenes[st.sel];
  if (!k || !sc) return;
  if (k === 'text' || k === 'color') {
    const b = sc.blocks[Number(t.dataset.j)];
    if (!b) return;
    b[k] = t.value;
    if (k === 'color') t.closest('.block').querySelector('.swatch').style.background = CSS_COLOR[t.value] || '#f5f5f5';
  } else if (k === 'start' || k === 'end') {
    sc[k] = Number(t.value) || 0;
  } else {
    sc[k] = t.value;
  }
  touched();
}
$('propsBody').addEventListener('input', onPropEdit);
$('propsBody').addEventListener('change', onPropEdit);

$('propsBody').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;
  const i = st.sel;
  const sc = st.scenes[i];
  if (!sc) return;
  const n = st.scenes.length;
  if (act === 'del') {
    st.scenes.splice(i, 1);
    st.sel = Math.min(i, st.scenes.length - 1);
  } else if (act === 'up' && i > 0) {
    [st.scenes[i - 1], st.scenes[i]] = [st.scenes[i], st.scenes[i - 1]];
    st.sel = i - 1;
  } else if (act === 'down' && i < n - 1) {
    [st.scenes[i + 1], st.scenes[i]] = [st.scenes[i], st.scenes[i + 1]];
    st.sel = i + 1;
  } else if (act === 'addBlock') {
    sc.blocks.push({ text: '', color: 'white' });
  } else if (act === 'delBlock') {
    sc.blocks.splice(Number(btn.dataset.j), 1);
  }
  renderAll();
});

/* ---------- Tekshiruv, JSON ---------- */

function renderChecks() {
  const list = checks(st.scenes, total());
  $('checks').innerHTML = list.map(([lvl, msg]) => `<li class="${lvl}">${esc(msg)}</li>`).join('');
  const bad = list.filter(([lvl]) => lvl !== 'info').length;
  $('checkCount').textContent = bad ? String(bad) : '';
}

function renderJson() {
  $('jsonOut').textContent = JSON.stringify(buildExport(st.scenes, st.audio), null, 2);
}

/* ---------- Vaqt jadvali (pastki) ---------- */

function renderLanes() {
  const px = st.px;
  const len = timelineLen();
  const w = Math.ceil(len * px);
  $('tlInner').style.setProperty('--w', `${w}px`);

  // Lineyka: zoom'ga qarab qadam
  const step = px >= 90 ? 0.5 : px >= 30 ? 1 : 5;
  let ticks = '';
  for (let s = 0; s <= len + 1e-9; s += step) {
    const major = Number.isInteger(s);
    ticks += `<span class="tick${major ? ' major' : ''}" style="left:${s * px}px">${major ? s + 's' : ''}</span>`;
  }
  $('ruler').style.width = `${w}px`;
  $('ruler').innerHTML = ticks;

  $('bgLane').style.width = `${w}px`;
  $('bgLane').innerHTML = `<div class="bgbar" style="width:${Math.max(total(), 1) * px}px">Doska fon</div>`;

  $('audioLane').style.width = `${w}px`;
  drawWave(w);

  $('seqLane').style.width = `${w}px`;
  $('seqLane').innerHTML = st.scenes.map((sc, i) => `
    <div class="seq${i === st.sel ? ' on' : ''}" data-i="${i}"
         style="left:${sc.start * px}px;width:${Math.max((sc.end - sc.start) * px, 6)}px"
         title="${esc(sc.title)}"><span>${i + 1}. ${esc(sc.title)}</span></div>`).join('');
}

function drawWave(w) {
  const c = $('wave');
  const cw = Math.min(w, 16000);          // brauzer canvas chegarasi
  c.width = cw;
  c.height = 72;
  const g = c.getContext('2d');
  g.clearRect(0, 0, cw, 72);
  if (!st.peaks || !hasAudio()) return;
  const xEnd = Math.min(cw, Math.round(st.audioDur * st.px));
  const pk = st.peaks;
  g.fillStyle = '#34d399';
  for (let x = 0; x < xEnd; x++) {
    const v = pk[Math.min(pk.length - 1, Math.floor((x / xEnd) * pk.length))];
    const h = Math.max(1, v * 30);
    g.fillRect(x, 36 - h, 1, h * 2);
  }
}

// Sahna blokini sichqoncha bilan surish (butun blok) yoki chetidan cho'zish
$('tlInner').addEventListener('pointerdown', (e) => {
  const el = e.target.closest('.seq');
  if (el) {
    const i = Number(el.dataset.i);
    const sc = st.scenes[i];
    const rect = el.getBoundingClientRect();
    const edge = e.clientX - rect.left < 8 ? 'start' : rect.right - e.clientX < 8 ? 'end' : 'move';
    drag = { i, edge, x0: e.clientX, s0: sc.start, e0: sc.end, el };
    st.sel = i;
    for (const child of $('seqLane').children) child.classList.toggle('on', Number(child.dataset.i) === i);
    el.setPointerCapture(e.pointerId);
    renderList();
    e.preventDefault();
    return;
  }
  if (e.target.closest('.ruler, .lane')) seekTo(xToTime(e.clientX));
});

$('tlInner').addEventListener('pointermove', (e) => {
  if (!drag) return;
  const sc = st.scenes[drag.i];
  const d = (e.clientX - drag.x0) / st.px;
  if (drag.edge === 'move') {
    sc.start = Math.max(0, r1(drag.s0 + d));
    sc.end = r1(sc.start + (drag.e0 - drag.s0));
  } else if (drag.edge === 'start') {
    sc.start = clamp(r1(drag.s0 + d), 0, sc.end - 0.2);
  } else {
    sc.end = Math.max(r1(drag.e0 + d), sc.start + 0.2);
  }
  // Faqat o'zgargan elementlarni yangilaymiz (pointer capture buzilmasin)
  drag.el.style.left = `${sc.start * st.px}px`;
  drag.el.style.width = `${Math.max((sc.end - sc.start) * st.px, 6)}px`;
  const startIn = $('propsBody').querySelector('[data-k="start"]');
  const endIn = $('propsBody').querySelector('[data-k="end"]');
  if (startIn) startIn.value = sc.start;
  if (endIn) endIn.value = sc.end;
  renderList();
});

const endDrag = () => {
  if (!drag) return;
  drag = null;
  renderAll();
};
$('tlInner').addEventListener('pointerup', endDrag);
$('tlInner').addEventListener('pointercancel', endDrag);

$('zoom').addEventListener('input', (e) => {
  st.px = Number(e.target.value);
  renderLanes();
  updateTimeUI();
});

/* ---------- Ijro: playhead, audio sinxron ---------- */

function seekTo(t) {
  st.t = clamp(t, 0, total());
  if (hasAudio()) {
    player.currentTime = st.t;
    if (st.playing) player.play().catch(() => {});
  }
  updateTimeUI();
  showScreen();
}

function updateTimeUI() {
  $('timeOut').textContent = fmt(st.t);
  $('frameOut').textContent = `kadr ${Math.round(st.t * FPS)}`;
  $('totOut').textContent = fmt(total());
  $('cfgDur').textContent = fmt(total());
  $('playhead').style.left = `${LABEL_W + st.t * st.px}px`;
  $('play').textContent = st.playing ? '❚❚' : '▶';
}

function togglePlay() {
  if (st.playing) pause();
  else play();
}

function play() {
  if (!st.scenes.length && !hasAudio()) return;
  if (st.t >= total() - 0.01) seekTo(0);
  st.playing = true;
  lastTs = performance.now();
  if (hasAudio()) {
    player.currentTime = st.t;
    player.play().catch(() => {});
  }
  raf = requestAnimationFrame(tick);
  updateTimeUI();
}

function pause() {
  st.playing = false;
  cancelAnimationFrame(raf);
  if (player.getAttribute('src')) player.pause();
  updateTimeUI();
}

function tick(ts) {
  const dt = Math.min(0.1, (ts - lastTs) / 1000);
  lastTs = ts;
  if (hasAudio() && !player.paused) st.t = player.currentTime;
  else st.t += dt;

  const end = total();
  if (st.t >= end) {
    if (st.loop) {
      seekTo(0);
    } else {
      st.t = end;
      pause();
      showScreen();
      return;
    }
  }
  if (st.playing) autoScroll();
  updateTimeUI();
  showScreen();
  raf = requestAnimationFrame(tick);
}

function autoScroll() {
  const sc = $('tlScroll');
  const x = LABEL_W + st.t * st.px;
  if (x > sc.scrollLeft + sc.clientWidth - 40 || x < sc.scrollLeft + LABEL_W) {
    sc.scrollLeft = Math.max(0, x - sc.clientWidth * 0.3);
  }
}

$('play').onclick = togglePlay;
$('toStart').onclick = () => seekTo(0);
$('toEnd').onclick = () => seekTo(total());
$('prevScene').onclick = () => {
  const starts = st.scenes.map((s) => s.start).filter((x) => x < st.t - 0.05);
  seekTo(starts.length ? Math.max(...starts) : 0);
};
$('nextScene').onclick = () => {
  const starts = st.scenes.map((s) => s.start).filter((x) => x > st.t + 0.05);
  if (starts.length) seekTo(Math.min(...starts));
};
$('loopBtn').onclick = () => {
  st.loop = !st.loop;
  $('loopBtn').classList.toggle('on', st.loop);
};

document.addEventListener('keydown', (e) => {
  if (/INPUT|TEXTAREA|SELECT|BUTTON/.test(e.target.tagName)) return;
  if (e.code === 'Space') {
    e.preventDefault();
    togglePlay();
  } else if (e.code === 'ArrowLeft') {
    seekTo(st.t - (e.shiftKey ? 1 : 0.1));
  } else if (e.code === 'ArrowRight') {
    seekTo(st.t + (e.shiftKey ? 1 : 0.1));
  }
});

/* ---------- Preview ekrani ---------- */

function showScreen(force = false) {
  const idx = activeScene(st.scenes, st.t);
  if (force || idx !== shownIdx) {
    shownIdx = idx;
    const sc = idx >= 0 ? st.scenes[idx] : null;
    let html;
    if (!st.scenes.length) {
      html = '<div class="empty">Ssenariy yuklanmagan.<br>"Ssenariy" bo\'limidan kiriting.</div>';
    } else if (sc) {
      html = `<div class="scene-no">Sahna ${idx + 1} / ${st.scenes.length}</div>
        <div class="board-t"><span class="t">${esc(sc.title)}</span></div>
        <div class="board-b">${sc.blocks.filter((b) => b.text.trim())
          .map((b) => `<div class="b" style="color:${CSS_COLOR[b.color] || '#eef0e8'}">${esc(b.text)}</div>`).join('')}</div>`;
    } else {
      html = '<div class="empty">Bu vaqtda sahna yo\'q</div>';
    }
    $('screen').innerHTML = html;
  }
  if (idx >= 0) updateReveal(idx);
}

// Bo'r bilan yozilgandek: sarlavha, so'ng har bir blok chapdan o'ngga ochiladi (renderer bilan bir xil)
function updateReveal(idx) {
  const sc = st.scenes[idx];
  const t = st.t - sc.start;
  const title = $('screen').querySelector('.t');
  if (title) title.style.setProperty('--p', clamp(t / 0.6, 0, 1).toFixed(3));
  $('screen').querySelectorAll('.b').forEach((el, j) => {
    el.style.setProperty('--p', clamp((t - 0.6 - j * 0.7) / 0.8, 0, 1).toFixed(3));
  });
}

/* ---------- Umumiy yangilash ---------- */

function touched() {
  renderList();
  renderLanes();
  renderChecks();
  renderJson();
  updateTimeUI();
  showScreen(true);
}

function renderAll() {
  renderList();
  renderProps();
  renderLanes();
  renderChecks();
  renderJson();
  updateTimeUI();
  showScreen(true);
}

/* ---------- Tab'lar ---------- */

document.querySelectorAll('.tab').forEach((btn) => {
  btn.addEventListener('click', () => {
    const group = btn.closest('.tabs');
    group.querySelectorAll('.tab').forEach((b) => b.classList.toggle('on', b === btn));
    const container = group.parentElement;
    container.querySelectorAll(':scope > .tabpane').forEach((p) => {
      p.hidden = p.id !== `pane-${btn.dataset.tab}`;
    });
  });
});

/* ---------- Eksport va Streamlit'ga qaytarish ---------- */

const exportObj = () => buildExport(st.scenes, st.audio);

$('exportBtn').onclick = () => {
  const blob = new Blob([JSON.stringify(exportObj(), null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'tahrir_reja.json';
  a.click();
  toast('JSON yuklab olindi.');
};

$('copyBtn').onclick = async () => {
  try {
    await navigator.clipboard.writeText(JSON.stringify(exportObj(), null, 2));
    toast('Nusxalandi.');
  } catch (err) {
    toast("Nusxalab bo'lmadi: JSON yuklab oling.");
  }
};

$('backBtn').onclick = async () => {
  const token = await packPlan(JSON.stringify(exportObj(), null, 0));
  const url = new URL(backUrl);
  url.searchParams.set('plan', token);
  if (url.toString().length > 7000) {
    toast("Ssenariy juda katta: JSON yuklab olib Streamlit'ga yuklang.");
    $('exportBtn').click();
    return;
  }
  location.href = url.toString();
};

/* ---------- Ishga tushirish ---------- */

$('backBtn').hidden = !backUrl;
setAudioControls({ ...DEFAULT_AUDIO });
renderAll();

if (planToken) {
  unpackPlan(planToken)
    .then((text) => {
      $('pasteIn').value = text;
      loadText(text);
    })
    .catch((err) => {
      $('loadMsg').textContent = `Streamlit'dan ssenariy o'qilmadi: ${err.message}`;
    });
}
