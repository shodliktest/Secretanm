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
  // Video tahriri uchun qo'shimcha ma'lumot (bo'lsa): EDL va video ustidagi matn joylari (manifest)
  const edl = data && Array.isArray(data.edl) ? normalizeEdl(data.edl) : null;
  const manifest = data && data.manifest && Array.isArray(data.manifest.items) ? normalizeManifest(data.manifest) : null;
  return { scenes: raw.map(normalizeScene), audio: normalizeAudio(audio), edl, manifest };
}

// Render manifest'i: ixcham [sahna, blok, t0, t1, x0, y0, x1, y1] yoki to'liq obyekt
export function normalizeManifest(m) {
  const items = m.items
    .map((it) => (Array.isArray(it)
      ? { scene: Number(it[0]), block: it[1] === 'title' ? 'title' : Number(it[1]), t0: Number(it[2]), t1: Number(it[3]),
          bbox: [Number(it[4]), Number(it[5]), Number(it[6]), Number(it[7])] }
      : it))
    .filter((it) => Number.isFinite(it.scene) && Array.isArray(it.bbox) && it.bbox.length === 4);
  return { items };
}

export function normalizeEdl(list) {
  return list
    .map((s) => ({ s: Number(s.s) || 0, e: Number(s.e) || 0, g: clamp(Number(s.g ?? 1), 0, 3) }))
    .filter((s) => s.e - s.s > 0.005);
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
export function buildExport(scenes, audio, edl = null) {
  const out = {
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
  if (edl && edl.length) {
    out.edl = edl.map((x) => ({ s: round2(x.s), e: round2(x.e), g: round2(x.g) }));
  }
  return out;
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

// ---------- Audio tahriri (EDL) ----------
// EDL: chiqish tartibidagi bo'laklar [{s, e, g}] — s/e manba (render) audio vaqti, g — ovoz (0..3).
// Bo'lak EDL'da bo'lmasa, u kesilgan. Scene vaqtlari manba vaqtida qoladi; Streamlit chiqishni hisoblaydi.

export const edlDuration = (edl) => edl.reduce((sum, s) => sum + (s.e - s.s), 0);

export function identityEdl(duration) {
  return [{ s: 0, e: round2(duration), g: 1 }];
}

// t nuqtasida bo'lakni ikkiga bo'ladi (agar t bo'lak ichida bo'lsa)
export function splitEdl(edl, t) {
  const out = [];
  for (const seg of edl) {
    if (t > seg.s + 1e-6 && t < seg.e - 1e-6) {
      out.push({ s: seg.s, e: t, g: seg.g }, { s: t, e: seg.e, g: seg.g });
    } else {
      out.push({ ...seg });
    }
  }
  return out;
}

// [a, b] oralig'ini EDL'dan olib tashlaydi (kesish)
export function cutEdl(edl, a, b) {
  let r = splitEdl(splitEdl(edl, a), b);
  r = r.filter((seg) => !(seg.s >= a - 1e-6 && seg.e <= b + 1e-6));
  return r;
}

// [a, b] oralig'idagi bo'laklar ovozini g ga o'zgartiradi
export function gainEdl(edl, a, b, g) {
  const r = splitEdl(splitEdl(edl, a), b);
  return r.map((seg) => (seg.s >= a - 1e-6 && seg.e <= b + 1e-6 ? { ...seg, g } : seg));
}

// [a, b] bo'lagini 'dest' manba vaqti oldiga ko'chiradi (chiqish tartibi o'zgaradi)
export function moveEdl(edl, a, b, dest) {
  let r = splitEdl(splitEdl(splitEdl(edl, a), b), dest);
  const moved = r.filter((seg) => seg.s >= a - 1e-6 && seg.e <= b + 1e-6);
  if (!moved.length) return r;
  const rest = r.filter((seg) => !(seg.s >= a - 1e-6 && seg.e <= b + 1e-6));
  // dest — manba vaqti; shu vaqtdan boshlanadigan (yoki undan keyingi) birinchi bo'lak oldiga qo'yamiz
  const idx = rest.findIndex((seg) => seg.s >= dest - 1e-6);
  if (idx < 0) return [...rest, ...moved];
  return [...rest.slice(0, idx), ...moved, ...rest.slice(idx)];
}

// Manba vaqtini chiqish vaqtiga (EDL bo'yicha) aylantiradi; kesilgan joy bo'lsa eng yaqin chegara
export function srcToOutEdl(edl, t) {
  let out = 0;
  let best = null;
  for (const seg of edl) {
    const len = seg.e - seg.s;
    if (t >= seg.s && t < seg.e) return out + (t - seg.s);
    for (const [bs, bo] of [[seg.s, out], [seg.e, out + len]]) {
      const d = Math.abs(t - bs);
      if (!best || d < best.d) best = { d, o: bo };
    }
    out += len;
  }
  return best ? best.o : t;
}

// Manba vaqtlari bo'yicha yordamchi: bo'lak indeksi (chiqish tartibi) yoki -1
export function segIndexAt(edl, t) {
  return edl.findIndex((seg) => t >= seg.s && t < seg.e);
}
