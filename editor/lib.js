// Tahrir mantig'i (DOM'siz): JSON o'qish, tekshiruv, eksport. Node bilan ham sinaladi.

export const COLORS = ['white', 'yellow', 'blue', 'cyan', 'green', 'red'];
export const DEFAULT_AUDIO = { speed: 1, volume: 1, offset: 0 };

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
export const round2 = (v) => Math.round(v * 100) / 100;

export function normalizeAudio(a = {}) {
  const num = (v, d) => (Number.isFinite(Number(v)) && v !== '' && v !== null ? Number(v) : d);
  return {
    speed: clamp(num(a.speed, 1), 0.5, 2),
    volume: clamp(num(a.volume, 1), 0, 3),
    offset: clamp(num(a.offset, 0), 0, 30),
  };
}

export function normalizeScene(sc = {}) {
  return {
    start: Number(sc.start ?? 0),
    end: Number(sc.end ?? 0),
    title: String(sc.title ?? ''),
    image: String(sc.image ?? ''),
    blocks: (Array.isArray(sc.blocks) ? sc.blocks : []).map((b) => ({
      text: String(b?.text ?? ''),
      color: COLORS.includes(b?.color) ? b.color : 'white',
    })),
  };
}

// JSON matnini o'qiydi: {scenes: [...], audio: {...}} yoki faqat [...] ro'yxat
export function parseInput(text) {
  const data = JSON.parse(text);
  const raw = Array.isArray(data) ? data : data && Array.isArray(data.scenes) ? data.scenes : null;
  if (!raw) throw new Error("JSON'da 'scenes' ro'yxati topilmadi");
  const audio = !Array.isArray(data) && data && typeof data.audio === 'object' ? data.audio : {};
  return { scenes: raw.map(normalizeScene), audio: normalizeAudio(audio) };
}

// Matn va vaqt tekshiruvi (Python studio bilan bir xil qoidalar)
export function checks(scenes, totalSec = 0) {
  const out = [];
  let prevEnd = 0;
  scenes.forEach((sc, i) => {
    const n = i + 1;
    const dur = sc.end - sc.start;
    if (!sc.title.trim()) out.push(['error', `Sahna ${n}: sarlavha bo'sh.`]);
    if (!sc.blocks.some((b) => b.text.trim())) out.push(['error', `Sahna ${n}: matnli blok yo'q.`]);
    if (dur <= 0) out.push(['error', `Sahna ${n}: tugashi boshlanishidan oldin.`]);
    else if (dur < 2) out.push(['warning', `Sahna ${n}: juda qisqa (${dur.toFixed(1)} s).`]);
    if (sc.start < prevEnd - 1e-6) out.push(['warning', `Sahna ${n}: oldingi sahna bilan ustma-ust tushadi.`]);
    if (totalSec && sc.end > totalSec + 0.05) out.push(['warning', `Sahna ${n}: audio uzunligidan katta.`]);
    sc.blocks.forEach((b, j) => {
      if (b.text.length > 60) out.push(['info', `Sahna ${n}, blok ${j + 1}: ${b.text.length} belgi, ikki qatorga bo'linadi.`]);
    });
    prevEnd = Math.max(prevEnd, sc.end);
  });
  if (!out.length) out.push(['info', "Tekshiruvdan o'tdi: xato yoki ogohlantirish yo'q."]);
  return out;
}

// Streamlit'ga yuboriladigan JSON: bo'sh bloklar olib tashlanadi, vaqtlar yaxlitlanadi
export function buildExport(scenes, audio) {
  return {
    scenes: scenes
      .filter((s) => s.title.trim() && s.blocks.some((b) => b.text.trim()))
      .map((s) => ({
        start: round2(s.start),
        end: round2(s.end),
        title: s.title.trim(),
        image: s.image.trim(),
        blocks: s.blocks.filter((b) => b.text.trim()).map((b) => ({ text: b.text.trim(), color: b.color })),
      })),
    audio: normalizeAudio(audio),
  };
}

// Preview: t soniyadagi faol sahna indeksi (yo'q bo'lsa -1)
export function activeScene(scenes, t) {
  return scenes.findIndex((s) => t >= s.start && t < s.end);
}

export function totalDuration(scenes) {
  return scenes.reduce((m, s) => Math.max(m, s.end), 0);
}

// URL uchun: JSON -> gzip -> base64url (brauzer CompressionStream bilan; Python gzip+base64url bilan mos)
export async function packPlan(text) {
  const stream = new Blob([new TextEncoder().encode(text)]).stream().pipeThrough(new CompressionStream('gzip'));
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export async function unpackPlan(token) {
  let b64 = token.replace(/-/g, '+').replace(/_/g, '/');
  while (b64.length % 4) b64 += '=';
  const bin = atob(b64);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Response(stream).text();
}
