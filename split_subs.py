"""Split-screen doska uchun subtitr quvuri (Streamlit'dan mustaqil, test qilish oson).

Oqim:  video -> audio (mp3) -> Whisper (Groq yoki lokal) -> so'z vaqtlari -> qatorlarga bo'lish
       -> o'zbekcha tarjima + so'z ma'nolari (Groq LLM) -> JSON / SRT.

Element (item) formati split_doskada.py bilan mos:
    {"start": 0.0, "end": 3.4, "en": "I put oil in the pan.", "uz": "...", "gloss": {"oil": "yog'"},
     "words": [{"text": "I", "start": 0.0, "end": 0.2}, ...]}
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

LANGS = {
    "en": "Inglizcha",
    "ru": "Ruscha",
    "tr": "Turkcha",
    "de": "Nemischa",
    "es": "Ispancha",
    "fr": "Fransuzcha",
    "ar": "Arabcha",
    "uz": "O'zbekcha (tarjimasiz)",
}

CHUNK_SECONDS = 600
Progress = Optional[Callable[[float, str], None]]


class SubtitleError(RuntimeError):
    """Foydalanuvchiga ko'rsatish uchun tushunarli xato."""


def _tick(progress: Progress, frac: float, msg: str) -> None:
    if progress:
        progress(max(0.0, min(1.0, frac)), msg)


def strip_punct(word: str) -> str:
    return re.sub(r"^[^\wʻʼ']+|[^\wʻʼ']+$", "", word.lower())


# ───────────────────────────── audio ─────────────────────────────

def extract_audio_chunks(video: str, duration: float, workdir: Path) -> List[Tuple[Path, float]]:
    """Videodan mono 16 kHz mp3 bo'laklari: [(yo'l, siljish_soniya), ...]. Groq fayl hajmi chegarasiga mos."""
    workdir.mkdir(parents=True, exist_ok=True)
    n = max(1, int(-(-duration // CHUNK_SECONDS)))
    chunks: List[Tuple[Path, float]] = []
    for i in range(n):
        off = i * CHUNK_SECONDS
        out = workdir / f"audio_{i:03d}.mp3"
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{off}", "-t", f"{CHUNK_SECONDS}",
               "-i", video, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "40k", str(out)]
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode != 0 or not out.exists() or out.stat().st_size < 200:
            if i == 0:
                raise SubtitleError(
                    "Videodan audio ajratib bo'lmadi. Videoda ovoz yo'q bo'lishi mumkin: "
                    "subtitrlarni qo'lda kiriting yoki JSON/SRT yuklang."
                )
            break
        chunks.append((out, float(off)))
    return chunks


# ───────────────────────────── Whisper ─────────────────────────────

def _groq_transcribe_file(path: Path, key: str, lang: str) -> Tuple[List[dict], List[dict]]:
    import requests

    data = [
        ("model", "whisper-large-v3-turbo"),
        ("response_format", "verbose_json"),
        ("timestamp_granularities[]", "segment"),
        ("timestamp_granularities[]", "word"),
    ]
    if lang and lang != "auto":
        data.append(("language", lang))
    with open(path, "rb") as f:
        resp = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            data=data,
            files={"file": (path.name, f)},
            timeout=300,
        )
    resp.raise_for_status()
    js = resp.json()
    return js.get("segments", []) or [], js.get("words", []) or []


def _http_status(exc: Exception) -> Optional[int]:
    resp = getattr(exc, "response", None)
    return getattr(resp, "status_code", None)


def with_keys(keys: List[str], fn: Callable[[str], object], what: str):
    """Kalitlarni navbat bilan sinaydi (429/401/403/5xx bo'lsa keyingisiga o'tadi)."""
    last: Optional[Exception] = None
    for k in keys:
        try:
            return fn(k)
        except Exception as exc:  # noqa: BLE001
            last = exc
            st = _http_status(exc)
            if st in (401, 403, 429, 500, 502, 503, 504) or st is None:
                if st == 429:
                    time.sleep(1.0)
                continue
            raise
    status = _http_status(last) if last else None
    hint = {
        401: "Groq kaliti yaroqsiz.",
        403: "Groq kaliti ruxsat bermadi.",
        429: "Groq limitiga yetildi: bir necha daqiqadan keyin urining yoki yana kalit qo'shing.",
    }.get(status or 0, "Tarmoq xatosi yoki Groq javob bermadi.")
    raise SubtitleError(f"{what}: {hint} ({type(last).__name__}: {last})") from last


def _load_audio_f32(path: Path):
    """ffmpeg orqali 16 kHz mono float32 massiv (faster-whisper ichidagi PyAV o'rniga)."""
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _local_transcribe_file(path: Path, lang: str, model_size: str) -> Tuple[List[dict], List[dict]]:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SubtitleError("faster-whisper o'rnatilmagan: `pip install faster-whisper`.") from exc
    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8", local_files_only=True)
    except Exception:
        try:
            model = WhisperModel(model_size, device="cpu", compute_type="int8")
        except Exception as exc:  # noqa: BLE001
            raise SubtitleError(
                f"Whisper modelini ('{model_size}') yuklab bo'lmadi (internet kerak): {exc}"
            ) from exc
    audio = _load_audio_f32(path)
    seg_iter, _ = model.transcribe(
        audio, language=None if lang == "auto" else lang, word_timestamps=True, vad_filter=True, beam_size=3
    )
    segs, words = [], []
    for s in seg_iter:
        segs.append({"start": s.start, "end": s.end, "text": s.text, "no_speech_prob": getattr(s, "no_speech_prob", 0.0),
                     "avg_logprob": getattr(s, "avg_logprob", 0.0), "compression_ratio": getattr(s, "compression_ratio", 1.0)})
        for w in (s.words or []):
            words.append({"word": w.word, "start": w.start, "end": w.end})
    return segs, words


_HALLUCINATIONS = re.compile(
    r"^(thanks? for watching|thank you for watching|subtitles? by|subscribe|please subscribe|"
    r"amara\.org|www\.|bye\.?$|you$)", re.I)


def _keep_segment(seg: dict) -> bool:
    text = str(seg.get("text", "")).strip()
    if not text:
        return False
    if float(seg.get("no_speech_prob", 0.0) or 0.0) > 0.6 and float(seg.get("avg_logprob", 0.0) or 0.0) < -0.8:
        return False
    if float(seg.get("compression_ratio", 1.0) or 1.0) > 2.6:
        return False
    if _HALLUCINATIONS.match(text) and float(seg.get("end", 0)) - float(seg.get("start", 0)) < 3.0:
        return False
    return True


def build_items(segments: List[dict], words: List[dict], offset: float = 0.0) -> List[dict]:
    """Whisper segmentlari va so'z vaqtlarini bir xil formatga keltiradi (tinish belgilari saqlanadi)."""
    segs = [s for s in segments if _keep_segment(s)]
    segs.sort(key=lambda s: float(s["start"]))
    items: List[dict] = []
    wi = 0
    words = sorted(words, key=lambda w: float(w["start"]))
    for si, s in enumerate(segs):
        s0, s1 = float(s["start"]), float(s["end"])
        nxt = float(segs[si + 1]["start"]) if si + 1 < len(segs) else 1e9
        mine: List[dict] = []
        while wi < len(words):
            w = words[wi]
            mid = (float(w["start"]) + float(w["end"])) / 2.0
            if mid >= nxt - 1e-3 and si + 1 < len(segs):
                break
            if mid >= s0 - 0.15:
                mine.append(w)
            wi += 1
        text = str(s["text"]).strip()
        tokens = text.split()
        out_words: List[dict] = []
        if mine and len(mine) == len(tokens):
            for tok, w in zip(tokens, mine):
                out_words.append({"text": tok, "start": round(float(w["start"]) + offset, 3),
                                  "end": round(float(w["end"]) + offset, 3)})
        elif mine:
            for w in mine:
                t = str(w.get("word", "")).strip()
                if t:
                    out_words.append({"text": t, "start": round(float(w["start"]) + offset, 3),
                                      "end": round(float(w["end"]) + offset, 3)})
            text = " ".join(w["text"] for w in out_words) or text
        item = {"start": round(s0 + offset, 3), "end": round(max(s1, s0 + 0.2) + offset, 3), "en": text,
                "uz": "", "gloss": {}}
        if out_words:
            item["words"] = out_words
        items.append(item)
    return items


def transcribe_video(
    video: str, duration: float, workdir: Path, keys: List[str], lang: str = "en",
    engine: str = "groq", local_model: str = "base", progress: Progress = None,
) -> List[dict]:
    """Videoni matnga aylantiradi: so'z vaqtlari bilan element ro'yxati."""
    _tick(progress, 0.02, "Audio ajratilmoqda...")
    chunks = extract_audio_chunks(video, duration, Path(workdir))
    items: List[dict] = []
    for ci, (path, off) in enumerate(chunks):
        _tick(progress, 0.05 + 0.9 * ci / len(chunks), f"Nutq matnga o'girilmoqda ({ci + 1}/{len(chunks)})...")
        if engine == "groq":
            if not keys:
                raise SubtitleError("Groq kaliti topilmadi: yon paneldan kalit kiriting yoki lokal Whisper'ni tanlang.")
            segs, words = with_keys(keys, lambda k, p=path: _groq_transcribe_file(p, k, lang), "Groq Whisper")
        else:
            segs, words = _local_transcribe_file(path, lang, local_model)
        items += build_items(segs, words, off)
    _tick(progress, 1.0, "Matn tayyor")
    if not items:
        raise SubtitleError("Videoda nutq topilmadi. JSON/SRT yuklang yoki jadvalga qo'lda kiriting.")
    return items


# ───────────────────────────── SRT / JSON ─────────────────────────────

def _ts(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(items: List[dict], with_uz: bool = True) -> str:
    out = []
    for i, it in enumerate(items, 1):
        text = it["en"] + (f"\n{it['uz']}" if with_uz and it.get("uz") else "")
        out.append(f"{i}\n{_ts(it['start'])} --> {_ts(it['end'])}\n{text}\n")
    return "\n".join(out)


def parse_srt(text: str) -> List[dict]:
    items: List[dict] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    pat = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    for b in blocks:
        lines = [ln for ln in b.split("\n") if ln.strip()]
        for li, ln in enumerate(lines):
            m = pat.search(ln)
            if not m:
                continue
            g = [int(x) for x in m.groups()]
            start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
            end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
            body = lines[li + 1:]
            if body:
                items.append({"start": round(start, 3), "end": round(end, 3), "en": body[0].strip(),
                              "uz": " ".join(x.strip() for x in body[1:]), "gloss": {}})
            break
    return items


def items_from_json(raw: object) -> List[dict]:
    data = raw.get("segments", raw) if isinstance(raw, dict) else raw
    if not isinstance(data, list):
        raise SubtitleError("JSON ichida 'segments' ro'yxati topilmadi.")
    items = []
    for d in data:
        if not isinstance(d, dict) or "start" not in d or "end" not in d or not str(d.get("en", "")).strip():
            continue
        it = {"start": float(d["start"]), "end": float(d["end"]), "en": str(d["en"]).strip(),
              "uz": str(d.get("uz", "") or ""), "gloss": dict(d.get("gloss") or {})}
        if d.get("words"):
            it["words"] = [{"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"])} for w in d["words"]]
        items.append(it)
    if not items:
        raise SubtitleError("JSON'da yaroqli subtitr topilmadi (start, end, en kerak).")
    return items


# ───────────────────────────── tarjima ─────────────────────────────

TRANSLATE_SYS = (
    "Siz professional subtitr tarjimonisiz. Kiritilgan qatorlarni (i, text) O'ZBEK tiliga (lotin yozuvi) tarjima qiling. "
    "Tarjima tabiiy, so'zlashuv uslubida, qisqa va ma'noni aniq bersin; qatorlar bir-biriga bog'liq (bitta gap bir necha "
    "qatorga bo'lingan bo'lishi mumkin) — kontekstni hisobga oling, lekin har qator uchun alohida tarjima yozing. "
    "O'zbekcha harflar: oʻ, gʻ uchun ʻ belgisini (U+02BB), tutuq belgisi uchun ʼ (U+02BC) ishlating. "
    "Ismlar va brendlar o'zgarmaydi. "
    "{gloss_rule}"
    "Javobni FAQAT JSON ko'rinishida qaytaring: "
    "{{\"lines\": [{{\"i\": 0, \"uz\": \"...\", \"gloss\": {{\"word\": \"ma'no\"}}}}]}}. Barcha i qaytsin."
)
GLOSS_ON = (
    "Har qator uchun 0–3 ta eng muhim (o'rganishga arziydigan) so'zni 'gloss' ichida bering: kalit — so'z shu qatordagi "
    "yozilishida (kichik harfda, tinish belgisisiz), qiymat — 1–2 so'zli o'zbekcha ma'no. Oddiy so'zlarni (a, the, is) bermang. "
)
GLOSS_OFF = "'gloss' ni bo'sh obyekt {} qilib qaytaring. "


def _normalize_uz(s: str) -> str:
    s = re.sub(r"([OoGg])['`‘’ʹʼʻ]", r"\1ʻ", s)
    return s.replace("'", "ʼ")


def translate_items(
    items: List[dict], keys: List[str], src_lang: str = "en", with_gloss: bool = True,
    batch: int = 18, progress: Progress = None,
) -> int:
    """items ichidagi 'uz' va 'gloss' ni to'ldiradi (joyida). Qaytaradi: tarjima qilingan qatorlar soni."""
    if not keys:
        raise SubtitleError("Tarjima uchun Groq kaliti kerak.")
    from auto_doska import _groq_chat_json

    sys_msg = TRANSLATE_SYS.format(gloss_rule=GLOSS_ON if with_gloss else GLOSS_OFF)
    done = 0
    total = len(items)
    for b0 in range(0, total, batch):
        part = items[b0:b0 + batch]
        ctx = [it["en"] for it in items[max(0, b0 - 2):b0]]
        payload = {"source_language": src_lang, "context_before": ctx,
                   "lines": [{"i": b0 + j, "text": it["en"]} for j, it in enumerate(part)]}
        _tick(progress, b0 / max(1, total), f"Tarjima qilinmoqda ({min(b0 + batch, total)}/{total})...")
        js = with_keys(keys, lambda k: _groq_chat_json(k, sys_msg, payload), "Groq tarjima")
        by_i = {}
        for ln in (js.get("lines") if isinstance(js, dict) else None) or []:
            try:
                by_i[int(ln.get("i"))] = ln
            except Exception:
                continue
        for j, it in enumerate(part):
            ln = by_i.get(b0 + j)
            if not ln:
                continue
            uz = _normalize_uz(str(ln.get("uz", "") or "").strip())
            if uz:
                it["uz"] = uz
                done += 1
            if with_gloss:
                toks = {strip_punct(t) for t in it["en"].split()}
                gl = {}
                for k, v in (ln.get("gloss") or {}).items():
                    kk = strip_punct(str(k))
                    if kk and kk in toks and v:
                        gl[kk] = _normalize_uz(str(v).strip())
                    if len(gl) >= 3:
                        break
                it["gloss"] = gl
    _tick(progress, 1.0, "Tarjima tayyor")
    return done


# ───────────────────────────── bepul tarjima (kalitsiz) ─────────────────────────────

_STOP = set("""a about above after again all also am an and any are as at be because been before being below between both but by
can could did do does doing down during each few for from further had has have having he her here hers him his how i if in into is
it its just me more most my no nor not now of off on once only or other our out over own same she should so some such than that the
their them then there these they this those through to too under until up very was we were what when where which while who why will
with would you your yours really thing things going gonna want like get got make made put take""".split())


def _pick_gloss_words(text: str, limit: int = 2) -> List[str]:
    seen, out = set(), []
    for tok in text.split():
        w = strip_punct(tok)
        if len(w) >= 5 and w.isalpha() and w not in _STOP and w not in seen:
            seen.add(w)
            out.append(w)
    out.sort(key=len, reverse=True)
    return out[:limit]


def translate_items_free(
    items: List[dict], src_lang: str = "en", with_gloss: bool = True, progress: Progress = None,
) -> int:
    """Kalitsiz bepul tarjima (deep-translator, Google Translate veb-interfeysi). Internet kerak.

    Gloss uchun har qatordan 2 tagacha uzun/muhim so'z alohida tarjima qilinadi (oddiy qoidaga ko'ra).
    """
    try:
        from deep_translator import GoogleTranslator
    except ImportError as exc:
        raise SubtitleError("deep-translator o'rnatilmagan: `pip install deep-translator`.") from exc
    tr = GoogleTranslator(source="auto" if src_lang == "auto" else src_lang, target="uz")
    total = len(items)
    done = 0
    for b0 in range(0, total, 20):
        part = items[b0:b0 + 20]
        _tick(progress, b0 / max(1, total), f"Bepul tarjima ({min(b0 + 20, total)}/{total})...")
        try:
            outs = tr.translate_batch([it["en"] for it in part])
        except Exception as exc:  # noqa: BLE001
            raise SubtitleError(f"Bepul tarjima ishlamadi (internet yoki Google cheklovi): {exc}") from exc
        for it, uz in zip(part, outs):
            if uz and str(uz).strip():
                it["uz"] = _normalize_uz(str(uz).strip())
                done += 1
    if with_gloss:
        words = sorted({w for it in items for w in _pick_gloss_words(it["en"])})
        meaning: Dict[str, str] = {}
        for b0 in range(0, len(words), 40):
            chunk = words[b0:b0 + 40]
            _tick(progress, 0.85 + 0.15 * b0 / max(1, len(words)), "So'z ma'nolari...")
            try:
                res = tr.translate_batch(chunk)
            except Exception:  # noqa: BLE001
                break
            for w, m in zip(chunk, res):
                if m and str(m).strip().lower() != w:
                    meaning[w] = _normalize_uz(str(m).strip().lower())
        for it in items:
            it["gloss"] = {w: meaning[w] for w in _pick_gloss_words(it["en"]) if w in meaning}
    _tick(progress, 1.0, "Tarjima tayyor")
    return done


# ───────────────────────────── jadval <-> element ─────────────────────────────

def gloss_to_str(g: Dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in (g or {}).items())


def gloss_from_str(s: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in re.split(r"[;\n]+", s or ""):
        if "=" in part:
            k, v = part.split("=", 1)
            k, v = strip_punct(k.strip()), v.strip()
            if k and v:
                out[k] = v
    return out


def rows_from_items(items: List[dict]) -> List[dict]:
    return [{"id": i, "start": round(float(it["start"]), 2), "end": round(float(it["end"]), 2),
             "en": it["en"], "uz": it.get("uz", ""), "gloss": gloss_to_str(it.get("gloss") or {})}
            for i, it in enumerate(items)]


def items_from_rows(rows: List[dict], old_items: List[dict]) -> List[dict]:
    """Jadvaldan elementlar. Matn o'zgarmagan bo'lsa so'z vaqtlari saqlanadi (yangi vaqtga moslab cho'ziladi)."""
    out: List[dict] = []
    for r in rows:
        en = str(r.get("en") or "").strip()
        try:
            s, e = float(r.get("start")), float(r.get("end"))
        except (TypeError, ValueError):
            continue
        if not en or e <= s:
            continue
        item = {"start": s, "end": e, "en": en, "uz": str(r.get("uz") or "").strip(),
                "gloss": gloss_from_str(str(r.get("gloss") or ""))}
        rid = r.get("id")
        try:
            old = old_items[int(rid)] if rid is not None and rid == rid else None
        except (TypeError, ValueError, IndexError):
            old = None
        if old and old.get("words") and old["en"].strip() == en:
            o0, o1 = float(old["start"]), float(old["end"])
            span = max(1e-6, o1 - o0)
            k = (e - s) / span
            item["words"] = [{"text": w["text"], "start": round(s + (float(w["start"]) - o0) * k, 3),
                              "end": round(s + (float(w["end"]) - o0) * k, 3)} for w in old["words"]]
        out.append(item)
    out.sort(key=lambda x: x["start"])
    return out


def split_items_for_display(items: List[dict], font, max_w: float, max_lines: int = 2) -> List[dict]:
    """Uzun qatorlarni ekranga sig'adigan bo'laklarga ajratadi (tarjimadan OLDIN chaqiriladi)."""
    import sys
    scripts = str(Path(__file__).resolve().parent / "doskada-qahramon" / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import split_doskada as sd

    segs = sd.segments_from_items(items)
    parts = sd.split_for_display(segs, font, max_w, max_lines=max_lines)
    out = []
    for p in parts:
        it = {"start": round(p.start, 3), "end": round(p.end, 3), "en": p.en, "uz": p.uz, "gloss": {}}
        if p.words:
            it["words"] = [{"text": w.text, "start": round(w.start, 3), "end": round(w.end, 3)} for w in p.words]
        out.append(it)
    return out


def dump_json(items: List[dict], topic: str = "") -> str:
    return json.dumps({"topic": topic, "segments": items}, ensure_ascii=False, indent=2)
