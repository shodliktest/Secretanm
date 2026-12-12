import {
  COLORS, DEFAULT_AUDIO, activeScene, buildExport, checks, clamp, cutEdl, edlDuration, gainEdl,
  identityEdl, moveEdl, normalizeAudio, normalizeScene, packPlan, parseInput, totalDuration,
  unpackPlan,
} from './lib.js';
import { getParams, isEmbedded, sendValue, setHeight } from './embed.js';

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
  audioDur: 0,        // tahrir audiosining davomiyligi (manba vaqti)
  videoDur: 0,        // yuklangan video davomiyligi
  peaks: null,
  sel: -1,
  t: 0,
  playing: false,
  loop: false,
  px: 60,             // 1 sekund necha piksel
  edl: null,          // audio tahriri (null = o'zgarishsiz)
  manifest: null,     // video ustidagi matn joylari (Streamlit render paytida yozilgan)
  range: null,        // audio ustida tanlangan diapazon {a, b} (manba vaqti)
};

const player = $('player');
const vid = $('vid');
// Parametrlar: URL'dan (oddiy sahifa) yoki Streamlit komponent argumentlaridan (iframe)
const params = await getParams();
const qp = { get: (k) => (params[k] ?? null) };
if (isEmbedded) setHeight(Number(params.frame_height) || 900);
const backUrl = qp.get('back') || '';   // Streamlit manzili (qaytish uchun)
const planToken = qp.get('plan');       // Streamlit'dan kelgan ssenariy
const srcUrl = qp.get('src') || '';     // Streamlit render qilgan video (Vercel Blob havolasi)
const audUrl = qp.get('aud') || '';     // Tahrir uchun audio WAV (Vercel Blob havolasi)
let raf = 0;
let lastTs = 0;
let drag = null;
let selDrag = null;
let shownIdx = -2;

const total = () => totalDuration(st.scenes);
const hasVideo = () => !!vid.getAttribute('src');
const hasAudio = () => st.audioDur > 0 && !!player.getAttribute('src');
const sourceDur = () => Math.max(st.audioDur, st.videoDur, total(), 1);
const timelineLen = () => Math.max(total(), st.audioDur, st.videoDur, 1) + 3;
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
  toastTimer = setTimeout(() => el.classList.remove('show'), 3200);
}

/* ---------- Ssenariy yuklash ---------- */

function loadText(text) {
  try {
    const data = parseInput(text);
    st.scenes = data.scenes;
    st.sel = data.scenes.length ? 0 : -1;
    st.manifest = data.manifest;
    st.edl = data.edl;
    setAudioControls(data.audio);
    $('loadMsg').textContent = `Yuklandi: ${st.scenes.length} ta sahna`
      + (st.manifest ? ' (video ustida tahrir yoqilgan)' : '') + '.';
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

/* ---------- Video (render qilingan .mp4) ---------- */

// Video manbasini ulaydi (fayl yoki URL). peaksBlob berilsa, to'lqin videoning o'z ovozidan olinadi
function showVideo(src, peaksBlob) {
  const old = vid.getAttribute('src');
  if (old && old.startsWith('blob:')) URL.revokeObjectURL(old);
  vid.src = src;
  vid.onloadedmetadata = () => {
    if (Number.isFinite(vid.duration)) st.videoDur = vid.duration;
    vid.hidden = false;
    $('screen').hidden = true;
    renderLanes();
    updateTimeUI();
    renderOverlay();
    if (peaksBlob && !st.peaks) {
      decodePeaks(peaksBlob).then(() => {
        renderLanes();
        updateTimeUI();
      });
    }
    if (!st.manifest) toast("Video yuklandi. Matnni bosib tahrirlash uchun Streamlit'dan qayta yuklab, oynani ochish kerak.");
  };
  vid.ontimeupdate = () => renderOverlay();
  vid.onended = () => pause();
}

$('videoIn').onchange = (e) => {
  const f = e.target.files[0];
  if (!f) return;
  showVideo(URL.createObjectURL(f), f);
  $('loadMsg').textContent = "Video yuklandi: matnni bosib tahrirlashingiz mumkin.";
};

// URL'dan to'lqin: CORS ruxsat bermasa jim o'tadi (video baribir ishlaydi)
function peaksFromUrl(url) {
  return fetch(url)
    .then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    })
    .then((b) => decodePeaks(b))
    .then(() => {
      renderLanes();
      updateTimeUI();
    })
    .catch(() => {});
}

// Video ustidagi matn joylari: hozirgi vaqtda ko'rinib turgan bloklar bosiladigan bo'ladi
function blockLabel(it) {
  const sc = st.scenes[it.scene];
  if (!sc) return '';
  if (it.block === 'title') return sc.title;
  return (sc.blocks[it.block] && sc.blocks[it.block].text) || '';
}

function renderOverlay() {
  const ov = $('overlay');
  if (!hasVideo() || !st.manifest) {
    if (ov.dataset.key) {
      ov.innerHTML = '';
      ov.dataset.key = '';
    }
    return;
  }
  const t = vid.currentTime;
  const items = st.manifest.items.filter((it) => t >= it.t0 && t < it.t1);
  const key = items.map((it) => `${it.scene}:${it.block}`).join('|');
  if (key === ov.dataset.key) return;
  ov.dataset.key = key;
  ov.innerHTML = items.map((it) => {
    const [x0, y0, x1, y1] = it.bbox;
    return `<button class="box" data-scene="${it.scene}" data-block="${it.block}"
      style="left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%"
      title="${esc(blockLabel(it))}"></button>`;
  }).join('');
}

function activateRightTab(name) {
  document.querySelectorAll('.right .tab').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
  document.querySelectorAll('.right > .tabpane').forEach((p) => { p.hidden = p.id !== `pane-${name}`; });
}

// Video ustidagi matnni bosish: sahna o'ng panelda ochiladi va matn maydoni fokusga olinadi
$('overlay').addEventListener('click', (e) => {
  const b = e.target.closest('.box');
  if (!b) return;
  pause();
  const sceneIdx = Number(b.dataset.scene);
  const blk = b.dataset.block;
  if (!st.scenes[sceneIdx]) return;
  st.sel = sceneIdx;
  renderList();
  renderProps();
  renderLanes();
  activateRightTab('sel');
  const input = blk === 'title'
    ? $('propsBody').querySelector('[data-k="title"]')
    : $('propsBody').querySelector(`[data-k="text"][data-j="${blk}"]`);
  if (input) {
    input.focus();
    input.select();
    input.scrollIntoView({ block: 'center' });
  }
  toast("Matnni o'zgartiring, so'ng \"Streamlit'ga qaytarish\" va qayta render.");
});

// Sahnalar yoki bloklar tuzilishi o'zgarsa, video ustidagi joylar to'g'ri bo'lmay qoladi
function structuralChange() {
  if (!st.manifest) return;
  st.manifest = null;
  renderOverlay();
  toast("Sahna/blok tuzilishi o'zgardi: video ustidagi tahrir o'chdi. Yangi render qiling.");
}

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

// Audio manbasini ulaydi (fayl yoki URL). blob berilsa, to'lqin shu audiodan olinadi
async function showAudio(src, blob) {
  const old = player.getAttribute('src');
  if (old && old.startsWith('blob:')) URL.revokeObjectURL(old);
  player.src = src;
  player.playbackRate = st.audio.speed;
  player.onloadedmetadata = () => {
    if (Number.isFinite(player.duration)) st.audioDur = player.duration;
    renderLanes();
    updateTimeUI();
  };
  if (blob) await decodePeaks(blob);
  renderLanes();
  updateTimeUI();
}

$('audioIn').onchange = (e) => {
  const f = e.target.files[0];
  if (!f) return;
  showAudio(URL.createObjectURL(f), f);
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
  structuralChange();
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
    if (t.type === 'number' && e.type === 'change') structuralChange();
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
    structuralChange();
  } else if (act === 'up' && i > 0) {
    [st.scenes[i - 1], st.scenes[i]] = [st.scenes[i], st.scenes[i - 1]];
    st.sel = i - 1;
    structuralChange();
  } else if (act === 'down' && i < n - 1) {
    [st.scenes[i + 1], st.scenes[i]] = [st.scenes[i], st.scenes[i + 1]];
    st.sel = i + 1;
    structuralChange();
  } else if (act === 'addBlock') {
    sc.blocks.push({ text: '', color: 'white' });
    structuralChange();
  } else if (act === 'delBlock') {
    sc.blocks.splice(Number(btn.dataset.j), 1);
    structuralChange();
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

const exportObj = () => buildExport(st.scenes, st.audio, st.edl);

function renderJson() {
  $('jsonOut').textContent = JSON.stringify(exportObj(), null, 2);
}

/* ---------- Audio tahriri: tanlov, kesish, ovoz, ko'chirish (EDL) ---------- */

function ensureEdl() {
  if (!st.edl) st.edl = identityEdl(sourceDur());
  return st.edl;
}

function requireRange() {
  if (!st.range || st.range.b - st.range.a < 0.05) {
    toast("Avval audio ustida (Audio qatorida) diapazonni sichqoncha bilan tanlang.");
    return null;
  }
  return st.range;
}

function afterEdlChange(msg) {
  st.range = null;
  drawSelection();
  renderLanes();
  renderJson();
  toast(`${msg} Chiqish davomiyligi: ${edlDuration(st.edl).toFixed(2)} s. Streamlit'da qayta render qiling.`);
}

$('cutBtn').onclick = () => {
  const r = requireRange();
  if (!r) return;
  st.edl = cutEdl(ensureEdl(), r.a, r.b);
  afterEdlChange("Tanlangan joy kesildi.");
};

$('gainBtn').onclick = () => {
  const r = requireRange();
  if (!r) return;
  const g = clamp(Number($('gainIn').value) || 0, 0, 3);
  st.edl = gainEdl(ensureEdl(), r.a, r.b, g);
  afterEdlChange(`Tanlangan joy ovozi x${g}.`);
};

$('moveBtn').onclick = () => {
  const r = requireRange();
  if (!r) return;
  const dest = clamp(curT(), 0, sourceDur());
  if (dest > r.a - 0.01 && dest < r.b + 0.01) {
    toast("Playhead tanlangan joy ichida: uni tashqariga qo'ying.");
    return;
  }
  st.edl = moveEdl(ensureEdl(), r.a, r.b, dest);
  afterEdlChange(`Tanlangan joy ${dest.toFixed(2)} s oldiga ko'chirildi.`);
};

$('resetEdl').onclick = () => {
  st.edl = null;
  st.range = null;
  drawSelection();
  renderLanes();
  renderJson();
  toast("Audio tahrirlari bekor qilindi.");
};

function drawSelection() {
  const box = $('selBox');
  const info = $('selInfo');
  if (!st.range) {
    box.hidden = true;
    info.textContent = "Tanlov yo'q: audio ustida suring";
    return;
  }
  const { a, b } = st.range;
  box.hidden = false;
  box.style.left = `${LABEL_W + a * st.px}px`;
  box.style.width = `${(b - a) * st.px}px`;
  info.textContent = `Tanlov: ${a.toFixed(2)}–${b.toFixed(2)} s (${(b - a).toFixed(2)} s)`;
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

  $('edlLane').style.width = `${w}px`;
  if (!st.edl) {
    $('edlLane').innerHTML = '<span class="edl-hint">Asl audio (o\'zgarishsiz)</span>';
  } else {
    // Bo'laklar manba vaqtida joylashadi; raqam — chiqish tartibi
    $('edlLane').innerHTML = st.edl.map((s, k) => `
      <div class="edl-seg${s.g === 0 ? ' mute' : ''}" style="left:${s.s * px}px;width:${Math.max((s.e - s.s) * px, 4)}px"
           title="${k + 1}-bo'lak: ${s.s.toFixed(2)}–${s.e.toFixed(2)} s, ovoz x${s.g}"><span>${k + 1}${s.g !== 1 ? ` · x${s.g}` : ''}</span></div>`).join('');
  }

  $('seqLane').style.width = `${w}px`;
  $('seqLane').innerHTML = st.scenes.map((sc, i) => `
    <div class="seq${i === st.sel ? ' on' : ''}" data-i="${i}"
         style="left:${sc.start * px}px;width:${Math.max((sc.end - sc.start) * px, 6)}px"
         title="${esc(sc.title)}"><span>${i + 1}. ${esc(sc.title)}</span></div>`).join('');
  drawSelection();
}

function drawWave(w) {
  const c = $('wave');
  const cw = Math.min(w, 16000);          // brauzer canvas chegarasi
  c.width = cw;
  c.height = 72;
  const g = c.getContext('2d');
  g.clearRect(0, 0, cw, 72);
  if (!st.peaks) return;
  const xEnd = Math.min(cw, Math.round(st.audioDur * st.px));
  const pk = st.peaks;
  g.fillStyle = '#34d399';
  for (let x = 0; x < xEnd; x++) {
    const v = pk[Math.min(pk.length - 1, Math.floor((x / xEnd) * pk.length))];
    const h = Math.max(1, v * 30);
    g.fillRect(x, 36 - h, 1, h * 2);
  }
}

// Sichqoncha: sahna bloki (surish/cho'zish), audio qatori (diapazon tanlash), lineyka/qatorlar (sakrash)
$('tlInner').addEventListener('pointerdown', (e) => {
  const el = e.target.closest('.seq');
  if (el) {
    const i = Number(el.dataset.i);
    const sc = st.scenes[i];
    const rect = el.getBoundingClientRect();
    const edge = e.clientX - rect.left < 8 ? 'start' : rect.right - e.clientX < 8 ? 'end' : 'move';
    drag = { i, edge, x0: e.clientX, s0: sc.start, e0: sc.end, el, key0: sceneKey() };
    st.sel = i;
    for (const child of $('seqLane').children) child.classList.toggle('on', Number(child.dataset.i) === i);
    el.setPointerCapture(e.pointerId);
    renderList();
    e.preventDefault();
    return;
  }
  if (e.target.closest('#audioLane')) {
    const t = xToTime(e.clientX);
    selDrag = { t0: t, x0: e.clientX, moved: false };
    $('tlInner').setPointerCapture(e.pointerId);
    e.preventDefault();
    return;
  }
  if (e.target.closest('.ruler, .lane')) seekTo(xToTime(e.clientX));
});

$('tlInner').addEventListener('pointermove', (e) => {
  if (selDrag) {
    if (Math.abs(e.clientX - selDrag.x0) > 3) selDrag.moved = true;
    if (selDrag.moved) {
      const t = xToTime(e.clientX);
      st.range = { a: Math.min(selDrag.t0, t), b: Math.max(selDrag.t0, t) };
      drawSelection();
    }
    return;
  }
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
  if (selDrag) {
    if (!selDrag.moved) {
      st.range = null;
      seekTo(selDrag.t0);
    }
    selDrag = null;
    drawSelection();
  }
  if (!drag) return;
  const changed = sceneKey() !== drag.key0;
  drag = null;
  if (changed) structuralChange();
  renderAll();
};
$('tlInner').addEventListener('pointerup', endDrag);
$('tlInner').addEventListener('pointercancel', endDrag);

// Sahna vaqtlari o'zgarsa video ustidagi joylar to'g'ri bo'lmay qoladi
const sceneKey = () => st.scenes.map((s) => `${s.start}-${s.end}`).join('|');

$('zoom').addEventListener('input', (e) => {
  st.px = Number(e.target.value);
  renderLanes();
  updateTimeUI();
});

/* ---------- Ijro: playhead, video/audio sinxron ---------- */

// Hozirgi vaqt: video yuklangan bo'lsa undan, aks holda playhead'dan
function curT() {
  return hasVideo() ? vid.currentTime : st.t;
}

function seekTo(t) {
  st.t = clamp(t, 0, sourceDur());
  if (hasVideo()) vid.currentTime = st.t;
  if (hasAudio()) {
    player.currentTime = st.t;
    if (st.playing && !hasVideo()) player.play().catch(() => {});
  }
  updateTimeUI();
  showScreen();
  renderOverlay();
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
  if (!st.scenes.length && !hasAudio() && !hasVideo()) return;
  if (st.t >= sourceDur() - 0.01) seekTo(0);
  st.playing = true;
  lastTs = performance.now();
  if (hasVideo()) {
    vid.currentTime = st.t;
    vid.play().catch(() => {});
  } else if (hasAudio()) {
    player.currentTime = st.t;
    player.play().catch(() => {});
  }
  raf = requestAnimationFrame(tick);
  updateTimeUI();
}

function pause() {
  st.playing = false;
  cancelAnimationFrame(raf);
  if (hasVideo()) vid.pause();
  if (player.getAttribute('src')) player.pause();
  updateTimeUI();
}

function tick(ts) {
  const dt = Math.min(0.1, (ts - lastTs) / 1000);
  lastTs = ts;
  if (hasVideo() && !vid.paused) st.t = vid.currentTime;
  else if (!hasVideo() && hasAudio() && !player.paused) st.t = player.currentTime;
  else st.t += dt;

  const end = hasVideo() ? Math.min(total() || vid.duration, vid.duration) : total();
  if (st.t >= end && !hasVideo()) {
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
  renderOverlay();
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

/* ---------- Preview ekrani (video yo'q bo'lganda) ---------- */

function showScreen(force = false) {
  if (hasVideo()) return;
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
  renderOverlay();
}

function renderAll() {
  renderList();
  renderProps();
  renderLanes();
  renderChecks();
  renderJson();
  updateTimeUI();
  showScreen(true);
  renderOverlay();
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
  // Streamlit ichida: tahrirlangan sozlamalar to'g'ridan-to'g'ri Python'ga qaytadi
  if (isEmbedded) {
    sendValue(exportObj());
    toast("Streamlit'ga yuborildi. Endi Rasmli yoki Rasmsiz video tugmasini bosing.");
    return;
  }
  const token = await packPlan(JSON.stringify(exportObj(), null, 0));
  const url = new URL(backUrl);
  url.searchParams.set('plan', token);
  // Tahrirlangan audio manzili: Streamlit qayta render qilganda shu fayldan foydalanadi
  if (audUrl) url.searchParams.set('aud', audUrl);
  if (url.toString().length > 7000) {
    toast("Ssenariy juda katta: JSON yuklab olib Streamlit'ga yuklang.");
    $('exportBtn').click();
    return;
  }
  location.href = url.toString();
};

/* ---------- Ishga tushirish ---------- */

$('backBtn').hidden = !(backUrl || isEmbedded);
setAudioControls({ ...DEFAULT_AUDIO });
renderAll();

// Streamlit'dan kelgan video va audio (Vercel Blob havolalari)
if (srcUrl) {
  showVideo(srcUrl, null);
  $('loadMsg').textContent = "Video Streamlit'dan yuklandi: matnni bosib tahrirlashingiz mumkin.";
}
if (audUrl) {
  showAudio(audUrl, null);
  peaksFromUrl(audUrl);
} else if (srcUrl) {
  peaksFromUrl(srcUrl);
}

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
