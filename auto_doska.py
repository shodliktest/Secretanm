#!/usr/bin/env python3
"""auto_doska.py — Audio fayldan (Groq API yoki 100% oflayn faster-whisper orqali) doska videosi yaratuvchi skript."""
import argparse
import gc
import json
import numpy as np
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / "doskada-qahramon" / "scripts"
DOSKADA_PY = SCRIPTS / "doskada.py"
OUTRO_PY = SCRIPTS / "add_outro_and_avatar.py"
VERIFY_PY = SCRIPTS / "verify_sync.py"

VALID_ICONS = {
    "bank", "coin", "money", "bag", "card", "person", "house", "building",
    "shop", "document", "lock", "clock", "chart", "phone", "idea", "check",
    "cross", "star", "book", "cup", "water", "apple", "car", "calendar", "pen", "friends",
}

ICON_KEYWORDS = [
    ("book", ["kitob", "book", "read", "o'qi", "dars"]),
    ("money", ["pul", "money", "dollar", "narx", "so'm"]),
    ("coin", ["tanga", "coin", "foyda"]),
    ("bank", ["bank", "kredit", "omonat"]),
    ("phone", ["telefon", "phone", "mobil", "ilova", "app"]),
    ("clock", ["vaqt", "soat", "time", "daqiqa", "soniya"]),
    ("calendar", ["kun", "sana", "hafta", "yil", "monday", "calendar"]),
    ("chart", ["o'sish", "grafik", "statistika", "foiz", "daraja", "b1", "b2", "c1", "c2"]),
    ("car", ["mashina", "avto", "car"]),
    ("house", ["uy", "house", "home"]),
    ("friends", ["do'st", "friend", "jamoa"]),
    ("lock", ["xavfsiz", "qulf", "parol", "inkor", "lock"]),
    ("check", ["to'g'ri", "javob", "check", "tayyor", "yaxshi"]),
    ("cross", ["xato", "noto'g'ri", "mumkin emas", "cross"]),
    ("idea", ["savol", "g'oya", "formula", "qoida", "idea", "embedded"]),
]


def get_duration(path: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ], text=True)
    return float(out.strip())


def has_audio_channels(path: str) -> int:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=channels",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ], text=True)
    return int(out.strip() or 1)


def pick_icon(text: str, idx: int) -> str:
    low = text.lower()
    for icon, kws in ICON_KEYWORDS:
        if any(k in low for k in kws):
            return icon
    fallback = ["idea", "book", "chart", "star", "check"]
    return fallback[idx % len(fallback)]


# O'zbek kirill -> lotin (render shriftida kirill/arab harflari yo'q, shuning uchun lotinga o'giramiz)
_CYR_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ҳ": "h", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sh", "ъ": "", "ь": "", "э": "e", "ю": "yu", "я": "ya", "ў": "o'", "қ": "q", "ғ": "g'",
}
_APOSTROPHES = str.maketrans({"ʻ": "'", "ʼ": "'", "’": "'", "‘": "'", "`": "'", "´": "'"})
_ALLOWED_RE = re.compile(r"[^A-Za-z0-9 .,!?;:'\"()\-%/&+^~]")


def _transliterate_cyr(s: str) -> str:
    out = []
    for ch in s:
        low = ch.lower()
        if low in _CYR_TO_LAT:
            rep = _CYR_TO_LAT[low]
            out.append(rep.upper() if ch.isupper() and len(rep) == 1 else (rep[:1].upper() + rep[1:] if ch.isupper() else rep))
        else:
            out.append(ch)
    return "".join(out)


def clean_words(s: str) -> str:
    """Matnni render uchun tayyorlaydi: kirillni lotinga o'giradi, apostrof belgilarini
    oddiy ' ga aylantiradi va shriftda bo'lmagan (arab va boshqa) belgilarni olib tashlaydi."""
    s = _transliterate_cyr(str(s)).translate(_APOSTROPHES)
    s = _ALLOWED_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def split_label_lines(s: str, max_chars: int = 20, max_lines: int = 2):
    words = clean_words(s).split()
    lines, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w[:max_chars]
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines or [""]


def group_raw_segments(raw, total_dur: float):
    if not raw:
        return [{"start": 0.0, "end": total_dur, "text": "Dars"}]
    grouped = []
    cur_start = 0.0
    cur_texts = []
    for i, (st, en, txt) in enumerate(raw):
        cur_texts.append(txt)
        elapsed = en - cur_start
        is_last = (i == len(raw) - 1)
        if is_last:
            grouped.append({"start": cur_start, "end": total_dur, "text": " ".join(cur_texts)})
        elif elapsed >= 7.5:
            next_st = raw[i + 1][0]
            boundary = round((en + next_st) / 2.0, 2)
            grouped.append({"start": cur_start, "end": boundary, "text": " ".join(cur_texts)})
            cur_start = boundary
            cur_texts = []
    return grouped


SUPPORTED_LANGS = {"uz": "O'zbek", "en": "English"}


def transcribe_groq_raw(audio_path: str, api_key: str, language: str = "uz"):
    """Groq Whisper: (segments, words) qaytaradi. Segment va so'z vaqt belgilari — ikkalasi ham."""
    import requests
    with open(audio_path, "rb") as f:
        resp = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data=[
                ("model", "whisper-large-v3-turbo"),
                ("language", language),  # qat'iy til: avto-aniqlash o'rniga
                ("response_format", "verbose_json"),
                ("timestamp_granularities[]", "segment"),
                ("timestamp_granularities[]", "word"),
            ],
            files={"file": (Path(audio_path).name, f)},
            timeout=180,
        )
    resp.raise_for_status()
    data = resp.json()
    segments = [
        (float(s["start"]), float(s["end"]), clean_words(s["text"]))
        for s in data.get("segments", [])
        if clean_words(s.get("text", ""))
    ]
    words = [
        (float(w["start"]), float(w["end"]), str(w.get("word", "")))
        for w in data.get("words", [])
        if clean_words(str(w.get("word", "")))
    ]
    return segments, words


def transcribe_local_raw(audio_path: str, model_size: str = "base", language: str = "uz"):
    """Lokal faster-whisper: (segments, words) qaytaradi."""
    from faster_whisper import WhisperModel
    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8", local_files_only=True)
    except Exception:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")

    # WAV bo'lsa, avval o'zimiz 16 kHz numpy massivga o'tkazamiz (av/ffmpeg dekoderiga bog'liq emas)
    src = _load_wav_16k(audio_path)
    if src is None:
        src = audio_path
    segments, words = [], []
    try:
        seg_iter, _ = model.transcribe(src, beam_size=3, vad_filter=True, language=language, word_timestamps=True)
        for seg in seg_iter:
            if clean_words(seg.text):
                segments.append((float(seg.start), float(seg.end), clean_words(seg.text)))
            for w in (getattr(seg, "words", None) or []):
                if clean_words(w.word):
                    words.append((float(w.start), float(w.end), w.word))
    except Exception as exc:
        raise RuntimeError(
            f"Audioni lokal Whisper o'qiy olmadi ({type(exc).__name__}: {exc}). "
            "Faylni WAV (PCM) formatida yuboring yoki boshqa fayl bilan sinab ko'ring."
        ) from exc
    return segments, words


def _load_wav_16k(path):
    """PCM WAV ni 16 kHz mono float32 massiv qilib o'qiydi. Qo'llab-quvvatlanmasa None."""
    import wave
    try:
        with wave.open(str(path), "rb") as wf:
            ch, sw, sr, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
            raw = wf.readframes(n)
    except Exception:
        return None
    if sw == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif sw == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sw == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    else:
        return None
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != 16000 and x.size:
        t_new = np.linspace(0, x.size - 1, int(x.size * 16000 / sr))
        x = np.interp(t_new, np.arange(x.size), x).astype(np.float32)
    return x


def transcribe_groq(audio_path: str, api_key: str, language: str = "uz"):
    total_dur = round(get_duration(audio_path), 2)
    segments, _ = transcribe_groq_raw(audio_path, api_key, language=language)
    return group_raw_segments(segments, total_dur)


def transcribe_and_group(audio_path: str, model_size: str = "base", language: str = "uz"):
    total_dur = round(get_duration(audio_path), 2)
    segments, _ = transcribe_local_raw(audio_path, model_size=model_size, language=language)
    return group_raw_segments(segments, total_dur)


# ---------- Audio + matn rejimi ----------

def split_script_sentences(text: str, max_words: int = 22):
    """Foydalanuvchi matnini gaplarga bo'ladi. Juda uzun gaplar vergul bo'yicha bo'linadi."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    out = []
    for p in parts:
        words = p.split()
        if len(words) <= max_words:
            out.append(p)
            continue
        chunk = []
        for w in words:
            chunk.append(w)
            if (len(chunk) >= max_words * 0.6 and w.endswith((",", ";", ":"))) or len(chunk) >= max_words:
                out.append(" ".join(chunk))
                chunk = []
        if chunk:
            out.append(" ".join(chunk))
    return out


def _norm_tok(w: str) -> str:
    """Solishtirish uchun token: kichik harf, faqat lotin harf va raqamlar."""
    return re.sub(r"[^a-z0-9]", "", clean_words(w).lower())


def align_script(sentences, words, segments, total_dur: float):
    """Foydalanuvchi gaplariga audiodagi vaqtlarni moslaydi.

    Har bir gapning tugash vaqti Whisper so'zlari bilan difflib orqali solishtirilib olinadi.
    Mos kelmagan so'zlarda vaqt chiziqli interpolyatsiya bilan hisoblanadi.
    Matn o'zgarmaydi — ekranda faqat foydalanuvchi yozgan so'zlar chiqadi.
    """
    from difflib import SequenceMatcher

    flat, bounds, texts = [], [], []
    for s in sentences:
        toks = [t for t in (_norm_tok(w) for w in s.split()) if t]
        if not toks:
            continue
        flat.extend(toks)
        bounds.append(len(flat))
        texts.append(clean_words(s))
    if not flat:
        return [{"start": 0.0, "end": total_dur, "text": clean_words(" ".join(sentences)) or "Dars"}]

    end_time = [None] * len(flat)
    if words:
        wtoks = [_norm_tok(w[2]) for w in words]
        sm = SequenceMatcher(None, flat, wtoks, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    end_time[i1 + k] = words[j1 + k][1]

    known = [i for i, t in enumerate(end_time) if t is not None]
    if not known:
        # So'z vaqtlari yo'q bo'lsa, gaplarni segment vaqtlariga proporsional taqsimlaymiz
        for i in range(len(flat)):
            end_time[i] = total_dur * (i + 1) / len(flat)
    else:
        for i in range(len(flat)):
            if end_time[i] is not None:
                continue
            prev = max((k for k in known if k < i), default=None)
            nxt = min((k for k in known if k > i), default=None)
            t0, i0 = (end_time[prev], prev) if prev is not None else (0.0, -1)
            t1, i1 = (end_time[nxt], nxt) if nxt is not None else (total_dur, len(flat))
            end_time[i] = t0 + (t1 - t0) * (i - i0) / max(i1 - i0, 1)

    grouped, prev_b = [], 0.0
    for k, b_idx in enumerate(bounds):
        b = end_time[b_idx - 1]
        if k == len(bounds) - 1:
            b = total_dur
        b = min(max(b, prev_b + 0.3), total_dur)
        grouped.append({"start": round(prev_b, 2), "end": round(b, 2), "text": texts[k]})
        prev_b = b
    return grouped


def build_scenes_json(grouped, topic: str, total_dur: float):
    scenes = []
    for i, g in enumerate(grouped):
        dur = round(g["end"] - g["start"], 2)
        if dur < 1.5:
            dur = 1.5
        spoken = g["text"]
        words = spoken.split()
        top_words = words[:6] if len(words) > 6 else words
        kw = max(top_words, key=lambda w: len(re.sub(r"[^\w']", "", w))) if top_words else "Dars"
        kw_clean = re.sub(r"[^\w'ʻʼ-]", "", kw) or (top_words[0] if top_words else "Dars")
        top_text = " ".join(
            f"^{w}^" if w == kw and kw_clean else w for w in top_words
        )
        rest = " ".join(words[len(top_words):])
        label_lines = split_label_lines(rest or spoken, max_chars=20, max_lines=2)
        icon = pick_icon(spoken, i)

        drawing = [{"type": "icon", "name": icon, "at": [0.50, 0.30], "size": 0.28, "color": "yellow" if i % 2 == 0 else "blue"}]
        if label_lines and label_lines[0]:
            drawing.append({"type": "label", "text": label_lines[0], "at": [0.50, 0.62], "size": 0.085, "bold": True, "color": "white"})
        if len(label_lines) > 1 and label_lines[1]:
            drawing.append({"type": "label", "text": label_lines[1], "at": [0.50, 0.76], "size": 0.085, "color": "yellow"})

        sc = {
            "duration": dur,
            "text": top_text,
            "highlight": kw_clean,
            "drawing": drawing,
            "voice": spoken,
        }
        if i == 0:
            sc["title"] = True
        scenes.append(sc)

    diff = round(total_dur - sum(s["duration"] for s in scenes), 2)
    scenes[-1]["duration"] = round(max(1.5, scenes[-1]["duration"] + diff), 2)

    return {
        "topic": topic,
        "format": "9:16",
        "duration": total_dur,
        "scenes": scenes,
    }


# Groq chat modellari, ustuvorlik tartibida. llama-3.3-70b-versatile 2026-08-16 da o'chirilgan (404).
# Model topilmasa (404), keyingisi sinaladi.
GROQ_LLM_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]


def enhance_scenes_with_groq(base_spec: dict, api_key: str) -> dict:
    """Groq LLM orqali doskadagi sarlavha, kalit so'z va ikonkalar dizaynini boyitadi."""
    import requests
    prompts = [
        {"idx": i, "voice": sc["voice"]}
        for i, sc in enumerate(base_spec["scenes"])
    ]
    sys_msg = (
        "Siz qora doskada qisqa dars slaydlari tuzuvchi yordamchisiz. "
        "Har bir sahna uchun JSON obyekt qaytaring: {\"scenes\": [{\"idx\": 0, \"text\": \"...\", "
        "\"highlight\": \"...\", \"icon\": \"idea\", \"line1\": \"...\", \"line2\": \"...\"}]}. "
        "Qoidalar: text 3-7 so'zdan oshmasin va highlight so'zi text ichida ^so'z^ ko'rinishida bo'lsin; "
        "line1 va line2 har biri 20 belgidan oshmasin (qisqa misol yoki formula); "
        f"icon faqat quyidagilardan biri bo'lsin: {', '.join(sorted(VALID_ICONS))}."
    )
    resp = None
    for model in GROQ_LLM_MODELS:
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "response_format": {"type": "json_object"},
                "temperature": 0.3,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": json.dumps(prompts, ensure_ascii=False)},
                ],
            },
            timeout=60,
        )
        if resp.status_code == 404:  # model o'chirilgan — keyingisini sinaymiz
            continue
        resp.raise_for_status()
        break
    else:
        resp.raise_for_status()  # barcha modellar 404 bo'lsa, xatoni ko'taramiz
    content = resp.json()["choices"][0]["message"]["content"]
    ai_items = {item["idx"]: item for item in json.loads(content).get("scenes", []) if "idx" in item}

    for i, sc in enumerate(base_spec["scenes"]):
        item = ai_items.get(i)
        if not item:
            continue
        txt = clean_words(str(item.get("text", "")))
        hl = clean_words(str(item.get("highlight", "")))
        if txt and len(txt.split()) <= 10 and hl and hl.lower() in txt.replace("^", "").replace("~", "").lower():
            sc["text"] = txt
            sc["highlight"] = hl
        icon = str(item.get("icon", "")).strip().lower()
        if icon not in VALID_ICONS:
            icon = pick_icon(sc["voice"], i)
        l1 = clean_words(str(item.get("line1", "")))[:20]
        l2 = clean_words(str(item.get("line2", "")))[:20]
        drawing = [{"type": "icon", "name": icon, "at": [0.50, 0.30], "size": 0.28, "color": "yellow" if i % 2 == 0 else "blue"}]
        if l1:
            drawing.append({"type": "label", "text": l1, "at": [0.50, 0.62], "size": 0.085, "bold": True, "color": "white"})
        if l2:
            drawing.append({"type": "label", "text": l2, "at": [0.50, 0.76], "size": 0.085, "color": "yellow"})
        sc["drawing"] = drawing
    return base_spec


def collect_groq_keys(explicit_keys: str = "", extra_dict=None) -> list[str]:
    """GROQ_API_KEY, GROQ_API_1..10, GROQ_API_KEY_1..10 va vergul/yangi qatorli kalitlarni yig'adi."""
    raw_items = []
    if explicit_keys:
        raw_items.extend(re.split(r"[\s,;]+", explicit_keys.strip()))

    sources = [os.environ]
    if extra_dict is not None:
        sources.insert(0, extra_dict)

    names = ["GROQ_API_KEY", "GROQ_API_KEYS"]
    names += [f"GROQ_API_{i}" for i in range(1, 11)]
    names += [f"GROQ_API_KEY_{i}" for i in range(1, 11)]

    for src in sources:
        for name in names:
            try:
                val = src.get(name, "")
            except Exception:
                val = ""
            if val:
                raw_items.extend(re.split(r"[\s,;]+", str(val).strip()))

    keys, seen = [], set()
    for k in raw_items:
        k = k.strip()
        if k and k not in seen:
            seen.add(k)
            keys.append(k)
    return keys


# ---------- O'qituvchi uslubidagi avtomatik ssenariy (audio -> sahna JSON) ----------

TEACHER_SYS = (
    "Siz ingliz tili o'qituvchisi va dars videosi ssenariysi muallifisiz. "
    "Kiritilgan audio transkripsiya segmentlari (i: indeks, start, end, text) asosida ekran uchun sahnalar yozing. "
    "Ekranga FAQAT o'quvchi uchun kerakli narsalarni kiriting: 1) to'g'ri ingliz misollari, "
    "2) grammatik struktura va formulalar, 3) tipik xatolar (X) va to'g'risi (V), 4) mini-test savollari va javoblari. "
    "Umumiy kirish, nazariy izoh, xayrlashuv va takror gaplarni kiritmang — ular o'tkazib yuboriladi (tegilmagan segmentlar). "
    "Transkripsiyadagi noto'g'ri yozilgan so'zlarni kontekstga qarab to'g'rilang (masalan, 'cawablar' -> 'javoblar'). "
    "Faqat lotin harflari va ASCII belgilar ishlating. "
    "Har bir sahna: title (5 so'zgacha), blocks (1 dan 4 tagacha, har biri 60 belgigacha), "
    "color: white (sarlavha), yellow (struktura/qoida), cyan (misol), red (xato), green (to'g'ri javob). "
    "image: sahna sarlavhasi (title) va matniga mos ingliz tilidagi 2-4 so'zli rasm qidiruv iborasi "
    "(quiz/test sarlavhasi bo'lsa 'quiz test', savol bo'lsa 'thinking person question mark') "
    "(sahna matnidagi so'zlarga mos bo'lsin, masalan 'woman running to school', 'stack of books', 'apple on table'). "
    "Olmoshdan (he/she/they) emas, aynan sahnadagi ot yoki fe'ldan yozing. Har sahnada turlicha va takrorlanmasin; "
    "mos bo'lmasa bo'sh qoldiring. "
    "Javobni FAQAT shu JSON ko'rinishida qaytaring: "
    "{\"scenes\": [{\"from\": 0, \"to\": 1, \"title\": \"...\", \"image\": \"...\", \"blocks\": [{\"text\": \"...\", \"color\": \"cyan\"}]}]} "
    "from/to — segment indekslari (to >= from), sahnalar tartib bilan, bir-biriga o'tmasin."
)


def _groq_chat_json(api_key: str, sys_msg: str, user_payload) -> dict:
    """Groq chat: modellar ro'yxati bo'yicha, 404 bo'lsa keyingi modelga o'tadi. JSON obyekt qaytaradi."""
    import requests
    resp = None
    for model in GROQ_LLM_MODELS:
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "response_format": {"type": "json_object"},
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
                ],
            },
            timeout=90,
        )
        if resp.status_code == 404:
            continue
        resp.raise_for_status()
        break
    else:
        resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def _clean_image_query(s) -> str:
    """Rasm qidiruv so'zini tozalaydi: faqat ingliz harflari, 3 so'zgacha, kichik harflarda."""
    s = re.sub(r"[^A-Za-z ]+", " ", str(s or "")).strip()
    return " ".join(s.split()[:3]).lower()


def build_teacher_plan(llm_json: dict, grouped: list, total_dur: float) -> list:
    """LLM javobini tekshirib, plan_to_spec uchun sahnalar ro'yxatini tuzadi.
    Vaqtlar faqat segment chegaralaridan olinadi; noto'g'ri yozuvlar tashlab yuboriladi."""
    colors = {"white", "yellow", "blue", "cyan", "green", "red"}
    raw = llm_json.get("scenes", []) if isinstance(llm_json, dict) else []
    plan = []
    n = len(grouped)
    for sc in raw:
        try:
            i, j = int(sc["from"]), int(sc["to"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= i <= j < n):
            continue
        blocks = []
        for b in (sc.get("blocks") or [])[:4]:
            txt = clean_words(str(b.get("text", "")))[:60]
            col = str(b.get("color", "white")).lower()
            if txt:
                blocks.append({"text": txt, "color": col if col in colors else "white"})
        title = clean_words(str(sc.get("title", "")))
        if not blocks or not title:
            continue
        plan.append({
            "start": float(grouped[i]["start"]),
            "end": float(grouped[j]["end"]),
            "title": " ".join(title.split()[:5]),
            "blocks": blocks,
            "image": _clean_image_query(sc.get("image")),
        })
    plan.sort(key=lambda p: p["start"])
    if not plan:
        return []
    plan[0]["start"] = 0.0
    # Ustma-ust tushgan sahnalarni tuzatish: keyingi sahna oldingisining tugashidan boshlansin
    for k in range(1, len(plan)):
        if plan[k]["start"] < plan[k - 1]["end"]:
            plan[k]["start"] = plan[k - 1]["end"]
    for p in plan:
        p["end"] = min(p["end"], total_dur)
    return [p for p in plan if p["end"] - p["start"] > 0.5]


def generate_teacher_plan(grouped: list, api_key: str, total_dur: float) -> list:
    payload = [{"i": k, "start": g["start"], "end": g["end"], "text": g["text"]} for k, g in enumerate(grouped)]
    llm_json = _groq_chat_json(api_key, TEACHER_SYS, payload)
    plan = build_teacher_plan(llm_json, grouped, total_dur)
    if not plan:
        raise RuntimeError("LLM yaroqli sahna qaytarmadi")
    return plan


def _run_with_key_rotation(keys: list[str], fn, log):
    last_err = None
    for idx, key in enumerate(keys, 1):
        try:
            return fn(key), key
        except Exception as exc:
            last_err = exc
            masked = f"...{key[-4:]}" if len(key) >= 4 else "***"
            log(f"Groq kalit #{idx} ({masked}) ishlamadi ({exc}), keyingisiga o'tilmoqda...")
    raise last_err or RuntimeError("Hech qaysi Groq API kaliti ishlamadi.")


# ---------- O'qituvchi sahna rejasi (scenes_data) ----------

def parse_scene_plan(text: str) -> list:
    """Sahna rejasini o'qiydi: JSON yoki 'scenes_data = [...]' ko'rinishidagi Python ro'yxati.
    Kod bajarilmaydi — faqat ast.literal_eval ishlatiladi."""
    import ast
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Sahna fayli bo'sh")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("["), raw.rfind("]")
        if start < 0 or end <= start:
            raise ValueError("Sahna fayli tushunarsiz: sahnalar ro'yxati ([...]) topilmadi")
        try:
            data = ast.literal_eval(raw[start:end + 1])
        except (ValueError, SyntaxError) as exc:
            raise ValueError(f"Sahna faylida sintaksis xatosi: {exc}")
    if isinstance(data, dict) and "scenes" in data:
        data = data["scenes"]
    if not isinstance(data, list) or not data:
        raise ValueError("Sahnalar ro'yxati bo'sh yoki noto'g'ri")
    for i, p in enumerate(data, 1):
        if not isinstance(p, dict) or "start" not in p or "end" not in p or not p.get("blocks"):
            raise ValueError(f"{i}-sahna noto'g'ri: start, end va blocks bo'lishi kerak")
        if float(p["end"]) <= float(p["start"]):
            raise ValueError(f"{i}-sahna: end start dan katta bo'lishi kerak")
    return data


PLAN_COLORS = {"white", "yellow", "blue", "cyan", "green", "red"}


_CAVEAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "doskada-qahramon", "assets", "fonts", "Caveat-Regular.ttf")
_FONT_CACHE = {}


def _text_px(text, px):
    """Matnning piksel kengligi (renderer bilan bir xil Caveat shrifti)."""
    try:
        from PIL import ImageFont
        key = int(px)
        if key not in _FONT_CACHE:
            _FONT_CACHE[key] = ImageFont.truetype(_CAVEAT, key)
        return _FONT_CACHE[key].getlength(text)
    except Exception:
        return len(text) * 0.36 * px  # shrift yo'q bo'lsa taxminiy hisob


def _split_long(text, maxw, px):
    """Matn berilgan kenglikka sig'masa, so'z chegarasida ikki qatorga bo'ladi.
    Sig'sa — bo'lmaydi."""
    text = text.strip()
    if _text_px(text, px) <= maxw:
        return [text]
    words = text.split(" ")
    cuts = []
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        cuts.append((abs(len(a) - len(b)), a, b, _text_px(a, px) <= maxw and _text_px(b, px) <= maxw))
    ok = [c for c in cuts if c[3]]
    best = min(ok or cuts, key=lambda c: c[0])
    return [best[1], best[2]]


# Kalit so'z -> shakl (ICONS nomi). Birinchi mos kelgani olinadi.
KEYWORD_ICONS = [
    (r"\b(apple|apples|fruit|food|eat|eating|ate)\b", "apple"),
    (r"\b(coffee|tea|cup|drink|drinks|drinking)\b", "cup"),
    (r"\b(money|pay|paid|price|cost|coin|coins|salary|dollar|dollars|cash)\b", "coin"),
    (r"\b(card|cards|credit)\b", "card"),
    (r"\b(bank|deposit|loan)\b", "bank"),
    (r"\b(shop|shops|store|market|shopping)\b", "shop"),
    (r"\b(bag|buy|bought|purchase)\b", "bag"),
    (r"\b(water|rain|raining|river|sea|swim|swimming)\b", "water"),
    (r"\b(car|cars|drive|driving|taxi|bus|train|plane)\b", "car"),
    (r"\b(house|home|room|apartment|rent)\b", "house"),
    (r"\b(building|office|company|school|university|hospital)\b", "building"),
    (r"\b(book|books|read|reading|novel|library)\b", "book"),
    (r"\b(write|wrote|written|letter|letters|pen|note|notes)\b", "pen"),
    (r"\b(exam|test|document|form|paper|report)\b", "document"),
    (r"\b(phone|phones|call|called|calling|text|message)\b", "phone"),
    (r"\b(man|woman|student|students|girl|boy|brother|sister|doctor|teacher|person|who|whom|whose|he|she)\b", "person"),
    (r"\b(friend|friends|people|meet|meeting|team|group|family|together)\b", "friends"),
    (r"\b(calendar|year|years|day|days|date|tomorrow|yesterday|week|weeks|month|months)\b", "calendar"),
    (r"\b(clock|time|hour|hours|minute|minutes|wait|late|o'clock)\b", "clock"),
    (r"\b(lock|locked|key|safe)\b", "lock"),
    (r"\b(star|best|great|famous)\b", "star"),
    (r"\b(happy|smile|sad|love|surprised)\b", "smile"),
    (r"\b(idea|think|rule|learn|learning|know)\b", "idea"),
    (r"\b(chart|graph|grow|growth|increase)\b", "chart"),
]


def keyword_icon(text):
    """Gapdagi birinchi mos keladigan ot/kalit so'zga qarab shakl (gapdagi tartib bo'yicha)."""
    low = text.lower()
    best = None
    for pat, name in KEYWORD_ICONS:
        m = re.search(pat, low)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), name)
    return best[1] if best else None


PIXABAY_URL = "https://pixabay.com/api/"

# Rasm qidiruvi uchun: sahna matnidagi kalit so'z -> Pixabay'da ingliz tilidagi so'z.
# Eng birinchi uchragan so'z tanlanadi (keyword_icon kabi). Mos kelmasa sahnada rasm bo'lmaydi.
IMAGE_KEYWORDS = [
    (r"\b(car|cars|drive|driver|driving)\b", "car"),
    (r"\b(house|home|room|kitchen)\b", "house"),
    (r"\b(book|books|read|reading|study|studying)\b", "book"),
    (r"\b(school|class|lesson|teacher)\b", "school"),
    (r"\b(phone|phones|telephone|mobile|call|calls)\b", "phone"),
    (r"\b(apple|apples|fruit|fruits)\b", "apple"),
    (r"\b(water|juice|drink|drinks)\b", "glass of water"),
    (r"\b(coffee|tea|cup)\b", "coffee cup"),
    (r"\b(money|coin|coins|price|prices|cost|pay|paid)\b", "coins"),
    (r"\b(bank|card|cards)\b", "bank"),
    (r"\b(shop|shops|store|market|buy|bought|shopping)\b", "shopping"),
    (r"\b(dog|dogs|cat|cats|animal|animals|pet|pets)\b", "dog"),
    (r"\b(food|eat|ate|eating|dinner|lunch|breakfast)\b", "food"),
    (r"\b(clock|time|watch)\b", "clock"),
    (r"\b(office|work|job|working)\b", "office"),
    (r"\b(computer|laptop|internet)\b", "laptop"),
    (r"\b(music|song|songs|sing|singing)\b", "music"),
    (r"\b(tree|trees|garden|park)\b", "tree"),
    (r"\b(city|town|street)\b", "city"),
    (r"\b(sun|sunny|weather|rain|rainy)\b", "sun"),
]
# Harakatlar (fe'llar): ot bilan birga qidiruvga qo'shiladi (masalan "boy talking", "walking shopping")
IMAGE_ACTIONS = [
    (r"\b(say|says|said|tell|tells|told|talk|talks|talked|speak|speaks|spoke|ask|asked)\b", "talking"),
    (r"\b(run|runs|running|ran)\b", "running"),
    (r"\b(eat|eats|eating|ate|eaten)\b", "eating"),
    (r"\b(drink|drinks|drinking|drank)\b", "drinking"),
    (r"\b(read|reads|reading)\b", "reading"),
    (r"\b(write|writes|writing|wrote)\b", "writing"),
    (r"\b(study|studies|studying|learn|learns|learning|learned)\b", "studying"),
    (r"\b(go|goes|going|went|walk|walks|walking|walked)\b", "walking"),
    (r"\b(buy|buys|buying|bought|shop|shops|shopping)\b", "shopping"),
    (r"\b(drive|drives|driving|drove)\b", "driving"),
    (r"\b(play|plays|playing|played)\b", "playing"),
    (r"\b(cook|cooks|cooking|cooked)\b", "cooking"),
    (r"\b(sleep|sleeps|sleeping|slept)\b", "sleeping"),
    (r"\b(see|sees|seeing|saw|look|looks|looking|watch|watching)\b", "looking"),
    (r"\b(think|thinks|thinking|thought|know|knows|knew)\b", "thinking"),
    (r"\b(listen|listens|listening|hear|hears|heard)\b", "listening"),
    (r"\b(work|works|working|worked)\b", "working"),
]

# Olmoshlar: faqat otli kalit so'z topilmasa ishlatiladi (masalan "We went to the shop" -> shop, emas we)
IMAGE_PRONOUNS = [
    (r"\b(he|him|his|man|boy|male|father|brother)\b", "boy"),
    (r"\b(she|her|woman|girl|female|mother|sister)\b", "girl"),
    (r"\b(they|we|people|friends|family|team)\b", "friends"),
]


# Sahna SARLAVHASI bo'yicha rasm turi (birinchi o'rinda). Masalan "Quiz" -> test rasmi,
# savol gaplari ("?") -> o'ylayotgan odam, "Qoida" -> qoida kitobi.
TITLE_IMAGES = [
    (r"\b(test|tests|quiz|savol|savollar|mashq|mashqlar|exercise|exercises|question|questions|javob|javoblar|answer|answers)\b",
     "quiz test question"),
    (r"\b(qoida|qoidalar|rule|rules|formula|grammar|struktura|tuzilishi|structure)\b", "grammar rules book"),
    (r"\b(xato|xatolar|mistake|mistakes|wrong|error|errors|noto'g'ri|notogri)\b", "wrong mistake cross"),
    (r"\b(to'g'ri|togri|correct|right|tog'ri)\b", "correct answer check mark"),
    (r"\b(misol|misollar|example|examples|namuna|namunalar)\b", "student writing"),
]


def _first_match(low: str, table):
    best = None
    for pat, name in table:
        m = re.search(pat, low)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), name)
    return best[1] if best else None


def title_image_query(title: str, text: str = ""):
    """Sahna sarlavhasi (yoki matnidagi savol belgisi) bo'yicha rasm turi. Topilmasa None."""
    low_t = (title or "").lower()
    cat = _first_match(low_t, TITLE_IMAGES)
    if cat:
        return cat
    if "?" in (text or ""):
        return "thinking person question mark"
    return _first_match((text or "").lower(), TITLE_IMAGES)


def image_query_for(text: str):
    """Sahna matnidan Pixabay qidiruv iborasi: ot (yoki olmosh-odam) + harakat.
    Masalan: "He said me" -> "boy talking"; "We went to the shop" -> "walking shopping"; "Apples" -> "apple"."""
    low = (text or "").lower()
    noun = _first_match(low, IMAGE_KEYWORDS) or _first_match(low, IMAGE_PRONOUNS)
    action = _first_match(low, IMAGE_ACTIONS)
    if noun and action and action not in noun:
        return f"{noun} {action}"
    return noun or action


def _knock_out_background(im):
    """Rasm chetidagi bir xil rangli fonni shaffof qiladi (doska ustida oq quti chiqmasligi uchun)."""
    from PIL import ImageDraw
    w, h = im.size
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        ImageDraw.floodfill(im, xy, (0, 0, 0, 0), thresh=48)
    return im


def fetch_pixabay_image(query: str, api_key: str, out_dir: Path, log=print, used: set | None = None, index: int = 0):
    """Pixabay'dan 3D/multfilm uslubidagi rasm yuklaydi (fonsiz PNG).
    Tartib: '3d <so'z>' (illustratsiya) -> '<so'z>' (illustratsiya) -> '<so'z>' (foto).
    used: shu videoda ishlatilgan rasm URL'lari — takrorlanmasligi uchun avval ishlatilmaganini tanlaydi.
    Topilmasa yoki xato bo'lsa None (xato sababi log'ga yoziladi)."""
    import io
    import requests
    from PIL import Image
    used = used if used is not None else set()
    try:
        first_url = None
        chosen = None
        for term, itype in ((f"3d {query}", "illustration"), (query, "illustration"), (query, "photo")):
            resp = requests.get(PIXABAY_URL, params={
                "key": api_key, "q": term, "image_type": itype, "safesearch": "true",
                "per_page": 20, "min_width": 300, "order": "popular",
            }, timeout=15)
            resp.raise_for_status()
            urls = [h.get("webformatURL") for h in (resp.json().get("hits") or []) if h.get("webformatURL")]
            if urls and first_url is None:
                first_url = urls[0]
            fresh = [u for u in urls if u not in used]
            if fresh:
                chosen = fresh[0]
                break
        url = chosen or first_url
        if not url:
            return None
        used.add(url)
        img_resp = requests.get(url, timeout=20)
        img_resp.raise_for_status()
        im = _knock_out_background(Image.open(io.BytesIO(img_resp.content)).convert("RGBA"))
        out_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w-]+", "_", query.lower()).strip("_") or "image"
        path = out_dir / f"{index:02d}_{safe}.png"
        im.save(path)
        return path
    except Exception as exc:
        log(f"[2/5] Pixabay '{query}' xatosi: {type(exc).__name__}: {exc}")
        return None


def resolve_images(spec: dict, out_dir: Path, api_key: str, log=print, nvidia_key: str = "", animate: bool = False):
    """Spec'dagi 'image' elementlariga haqiqiy rasm yo'lini (file) qo'yadi.
    Rasm topilmasa element olib tashlanadi; 'fallback' (asl shakl) bo'lsa o'rniga qo'yiladi."""
    used = set()  # bir videoda bir xil rasm ikki marta chiqmasin
    counter = 0
    for sc in spec.get("scenes", []):
        keep = []
        for d in sc.get("drawing", []):
            if d.get("type") != "image":
                keep.append(d)
                continue
            name = str(d.get("name", "")).strip()
            path = None
            if name and nvidia_key:
                from nvidia_images import fetch_nvidia_image
                counter += 1
                path = fetch_nvidia_image(name, nvidia_key, out_dir, log, index=counter, knock_out=_knock_out_background)
            if path is None and api_key and name:
                counter += 1
                path = fetch_pixabay_image(name, api_key, out_dir, log, used=used, index=counter)
            if path is None:
                log(f"[2/5] Rasm topilmadi, o'tkazib yuborildi: {name or '?'}")
                if d.get("fallback"):
                    keep.append(d["fallback"])
                continue
            d["file"] = str(path)
            if animate:
                d["motion"] = True
            keep.append(d)
        sc["drawing"] = keep


def apply_images(spec: dict, enabled: bool):
    """Rasmli rejim: har sahnaga bitta rasm joylaydi. Rasmsiz rejim: barcha rasmlarni olib tashlaydi.
    Rasm nomi: o'qituvchi/JSON bergan 'image' yoki sahna matnidagi kalit so'z.
    Yuqorida shakl (auto rejim) bo'lsa, shakl o'rniga rasm qo'yiladi; shakl fallback sifatida saqlanadi.
    Aks holda rasm sahna matni ostiga joylanadi."""
    for sc in spec.get("scenes", []):
        hint = str(sc.pop("image_hint", "") or "").strip()
        drawing = []
        for d in sc.get("drawing", []):
            if d.get("type") != "image":
                drawing.append(d)
            elif d.get("inline"):
                # misol gapidagi kichik rasm: rasmli rejimda qoladi, rasmsizda asl shakl qaytadi
                if enabled:
                    drawing.append(d)
                elif d.get("fallback"):
                    drawing.append(d["fallback"])
        sc["drawing"] = drawing
        if not enabled:
            continue
        title = re.sub(r"[\^~]", "", str(sc.get("text", "") or ""))  # sarlavha (^ ~ belgilarisiz)
        voice = str(sc.get("voice", "") or "")
        name = title_image_query(title, voice) or hint or image_query_for(voice)
        if not name:
            continue
        top_icon = next(
            (d for d in drawing if d.get("type") == "icon" and float(d.get("at", [0, 1])[1]) < 0.4), None
        )
        if top_icon is not None:
            drawing.remove(top_icon)
            drawing.append({"type": "image", "name": name, "at": list(top_icon["at"]),
                            "h": 0.28, "maxw": 0.6, "fallback": top_icon})
            continue
        ys = [float(d["at"][1]) for d in drawing if d.get("type") == "label" and "at" in d]
        top = (max(ys) + 0.10 if ys else 0.05) + 0.03
        h = max(0.2, min(0.36, 0.97 - top))
        cy = min(top + h / 2, 0.97 - h / 2)
        drawing.append({"type": "image", "name": name, "at": [0.5, round(cy, 3)],
                        "h": round(h, 3), "maxw": 0.5})


def plan_to_spec(plan: list, total_dur: float, topic: str) -> dict:
    """Sahna rejasini renderer spec'iga aylantiradi. Vaqtlar o'qituvchi bergancha olinadi,
    oxirgi sahna audio oxirigacha cho'ziladi. Matn Whisper/LLM'siz, aynan rejadagidek chiqadi."""
    scenes = []
    n = len(plan)
    for i, p in enumerate(plan):
        start = round(float(p["start"]), 2)
        nxt = round(float(plan[i + 1]["start"]), 2) if i + 1 < n else round(total_dur, 2)
        dur = round(nxt - start, 2)
        if dur <= 0:
            raise ValueError(f"{i + 1}-sahna vaqti noto'g'ri (start={start}, keyingi={nxt})")
        blocks = p.get("blocks", [])
        drawing = []
        y_line = 0.03  # ekrandagi qator o'rni (dbox ulushida); har qator uchun pastga
        last_group = None  # "check" (to'g'ri) yoki "cross" (xato) — guruhlarni chiziq bilan ajratamiz
        SIZE = 0.09
        size_px = SIZE * 940  # chizma maydonining qisqa tomoni (renderer bilan bir xil)
        for bi, b in enumerate(blocks[:4]):
            color = b.get("color", "white")
            text_b = str(b.get("text", ""))
            # Boshidagi V/X (yoki ✓/✗) belgisi — gap BOSHIDA chiziladi
            mark, side = None, "end"
            mark_src = None  # "keyword" — misol gapi (bezak kalit so'z bo'yicha); X/V gaplarida bezak yo'q
            mm = re.match(r"^\s*((?:\d+[.)]\s*)?)(V|✓|✔|X|✗|✘)\s+(.*)$", text_b)
            if mm:
                mark = "check" if mm.group(2) in ("V", "✓", "✔") else "cross"
                side = "start"
                text_b = mm.group(1) + mm.group(3)  # "1. " raqami saqlanadi
            elif b.get("icon"):
                mark = str(b["icon"]).strip()  # aniq ko'rsatilgan shakl — gap OXIRIDA
            elif color != "yellow" and not re.search(r"\+|->|=|Qoida|Kim\?", text_b):
                mark = keyword_icon(text_b)  # kalit so'zga qarab shakl — gap OXIRIDA
                mark_src = "keyword" if mark else None
            # Xato/to'g'ri guruhlari orasiga chiziq
            if mark in ("check", "cross"):
                if last_group in ("check", "cross") and mark != last_group and y_line < 0.9:
                    y_line += 0.03
                    drawing.append({"type": "line", "points": [[0.06, round(y_line, 3)], [0.94, round(y_line, 3)]],
                                    "color": "white"})
                    y_line += 0.11  # chiziqdan keyin to'g'ri gap uchun joy
                last_group = mark
            # Matn kengligi: shakl uchun joy qoldiriladi; faqat sig'masa ikkiga bo'linadi
            # Avval bitta qatorga sig'dirishga urinamiz (shrift biroz kichrayadi), sig'masa ikkiga bo'lamiz
            chosen = None
            for cand in (0.09, 0.085, 0.08, 0.075, 0.07):
                cpx = cand * 940
                cmaxw = 880 - (cpx * 1.3 if mark else 0)
                if _text_px(text_b, cpx) <= cmaxw:
                    chosen = (cand, cpx, cmaxw)
                    break
            if chosen is None:
                chosen = (SIZE, size_px, 880 - (size_px * 1.3 if mark else 0))
            blk_size, blk_px, maxw = chosen
            parts = _split_long(text_b, maxw, blk_px)
            for j, part in enumerate(parts):
                # CAPS kalit so'zlar (WHO, WHICH, WAS...) sariq va tagiga chiziq bilan ajratiladi
                part_m = re.sub(r"(?<![\w'ʻʼ])([A-Z]{2,})(?![\w'ʻʼ])", r"^\1^", part)
                item = {
                    "type": "label",
                    "text": part_m,
                    "at": [0.50, round(y_line, 3)],
                    "size": blk_size,
                    "bold": False,
                    "color": color if color in PLAN_COLORS else "white",
                    "src": {"scene": i, "block": bi},
                }
                inline_done = False
                if mark_src == "keyword" and side == "end" and j == len(parts) - 1:
                    inline_q = image_query_for(text_b)
                    if inline_q:
                        # Kichik 3D rasm gap oxirida (ot/fe'l bo'yicha); shakl — rasm yuklanmasa zaxira
                        tw = _text_px(part, blk_px)
                        img_px, gap = 78, 16
                        if 0.5 + (tw / 2 + gap + img_px) / 940 <= 0.98:
                            cx = round(0.5 + (tw / 2 + gap + img_px / 2) / 940, 3)
                            cy = round(y_line + 0.045, 3)
                            img_item = {"type": "image", "name": inline_q, "at": [cx, cy],
                                        "h": round(img_px / 1020, 4), "maxw": round(img_px / 940, 4),
                                        "inline": True}
                            if mark:
                                img_item["fallback"] = {"type": "icon", "name": mark, "at": [cx, cy],
                                                        "size": 0.075,
                                                        "color": color if color in PLAN_COLORS else "white"}
                            drawing.append(item)
                            drawing.append(img_item)
                            inline_done = True
                if not inline_done:
                    if mark and ((side == "start" and j == 0) or (side == "end" and j == len(parts) - 1)):
                        item["mark"] = mark
                    drawing.append(item)
                y_line += 0.10
            y_line += 0.015  # bloklar orasida kichik bo'shliq
        title = str(p.get("title", "")).strip() or f"{i + 1}-sahna"
        # Kalit so'z sarlavhada bo'lishi shart (renderer shu yerdan qidiradi).
        # Berilmagan yoki sarlavhada yo'q bo'lsa — sarlavhadagi eng uzun so'z olinadi.
        hl = str(p.get("highlight", "")).strip()
        if not hl or hl.lower() not in title.lower():
            toks = re.findall(r"[^\W\d_][\w'ʻʼ-]*", title)
            hl = max(toks, key=len) if toks else ""
        img_kw = str(p.get("image", "") or "").strip()  # rasm joylashuvi apply_images() da hal qilinadi
        sc = {
            "duration": dur,
            "text": title,
            "title": True,
            "drawing": drawing,
            "voice": " ".join(str(b.get("text", "")) for b in blocks),
            "image_hint": img_kw,
        }
        if hl:
            sc["highlight"] = hl
        scenes.append(sc)
    return {"topic": topic, "format": "9:16", "duration": round(total_dur, 2), "scenes": scenes}


def cleanup_render_files(work_dir: Path, keep: Path | None = None):
    """Ishchi papkani (kadrlar PNG, sfx WAV, namuna kadrlar, oraliq MP4) o'chiradi.

    `keep` (yakuniy MP4) ishchi papka ichida bo'lmasligi kerak — ikkala chaqiruvchida ham shunday.
    """
    if keep is not None and Path(keep).resolve().is_relative_to(Path(work_dir).resolve()):
        raise ValueError("Yakuniy fayl ishchi papka ichida bo'lmasligi kerak")
    shutil.rmtree(work_dir, ignore_errors=True)
    gc.collect()


def process_audio(
    audio_path: Path,
    work_dir: Path,
    out_mp4: Path,
    cleanup_work: bool = True,
    **kwargs,
):
    """Audio fayldan doska videosini yaratadi. Yakunda (muvaffaqiyatli yoki xato bo'lsa ham)
    ishchi fayllarni o'chiradi — shunda ularning diskda va xotirada to'planib qolishining oldi olinadi.
    Yakuniy video (out_mp4) saqlanadi."""
    try:
        return _process_audio_core(audio_path=audio_path, work_dir=work_dir, out_mp4=out_mp4, **kwargs)
    finally:
        if cleanup_work:
            cleanup_render_files(work_dir, keep=out_mp4)


def _normalize_plan(plan: list, total_dur: float) -> list:
    """Sahnalarni vaqt bo'yicha tartiblaydi, ustma-ust tushganlarini tuzatadi, juda qisqalarini olib tashlaydi."""
    plan.sort(key=lambda p: p["start"])
    if not plan:
        return []
    plan[0]["start"] = 0.0
    for k in range(1, len(plan)):
        if plan[k]["start"] < plan[k - 1]["end"]:
            plan[k]["start"] = plan[k - 1]["end"]
    for p in plan:
        p["end"] = min(p["end"], total_dur)
    return [p for p in plan if p["end"] - p["start"] > 0.5]


def _plan_from_grouped(grouped: list, total_dur: float) -> list:
    """Groq bo'lmaganda: har bir audio segment bitta sahna (sarlavha — birinchi so'zlar, matn — oq rangda)."""
    plan = []
    for g in grouped:
        text = clean_words(str(g.get("text", ""))).strip()
        if not text:
            continue
        plan.append({
            "start": float(g["start"]),
            "end": float(g["end"]),
            "title": " ".join(text.split()[:4]),
            "blocks": [{"text": text, "color": "white"}],
            "image": "",
        })
    return _normalize_plan(plan, total_dur)


def analyze_audio(
    audio_path: Path,
    *,
    model_size: str = "base",
    language: str = "uz",
    groq_api_key: str = "",
    groq_api_keys: list[str] | None = None,
    use_groq_llm: bool = True,
    script_text: str | None = None,
    progress_cb=None,
) -> dict:
    """Audioni tahlil qiladi: lokal Whisper transkripsiyasi, so'ng sahna rejasi (Groq o'qituvchi yoki segmentlar).
    Render qilmaydi — natijani (plan) studio'da tahrirlab, keyin render_plan() bilan render qilish mumkin."""
    def log(msg: str):
        if progress_cb:
            progress_cb(msg)
        else:
            print(msg)

    total_dur = round(get_duration(str(audio_path)), 2)
    keys = list(groq_api_keys or [])
    for k in collect_groq_keys(groq_api_key):
        if k not in keys:
            keys.append(k)

    sentences = split_script_sentences(script_text) if script_text and script_text.strip() else None
    log(f"[1/5] Lokal Whisper ({model_size}) orqali audio tahlil qilinmoqda ({total_dur} s)...")
    segments, words = transcribe_local_raw(str(audio_path), model_size=model_size, language=language)
    if sentences:
        grouped = align_script(sentences, words, segments, total_dur)
        log(f"[1/5] Matn audioga moslandi: {len(grouped)} ta gap, vaqtlari hisoblandi.")
    else:
        grouped = group_raw_segments(segments, total_dur)

    plan, source = None, "segments"
    if keys and use_groq_llm:
        try:
            log("[2/5] Groq o'qituvchi rejimi: audio asosida sahna ssenariysi yozilmoqda...")
            plan, _ = _run_with_key_rotation(keys, lambda k: generate_teacher_plan(grouped, k, total_dur), log)
            source = "llm"
            log(f"[2/5] Ssenariy tayyor: {len(plan)} ta sahna (LLM).")
        except Exception as exc:
            log(f"Avtomatik ssenariy yozilmadi ({exc}), standart ssenariy ishlatiladi.")
            plan = None
    if not plan:
        plan = _plan_from_grouped(grouped, total_dur)
        log(f"[2/5] Segmentlar bo'yicha ssenariy: {len(plan)} ta sahna.")
    return {"plan": plan, "total_dur": total_dur, "source": source}


def render_plan(
    plan: list,
    audio_path: Path,
    work_dir: Path,
    out_mp4: Path,
    *,
    total_dur: float,
    title: str,
    slug: str,
    sfx_volume: float = 0.10,
    crf: int = 26,
    add_outro: bool = True,
    images: bool = True,
    pixabay_key: str = "",
    nvidia_key: str = "",
    animate: bool = False,
    log=print,
):
    """Sahna rejasini (plan) videoga aylantiradi: rasmlar, render, audio aralashtirish, outro."""
    out_dir = work_dir / "natija"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    spec = plan_to_spec(plan, total_dur, title)
    apply_images(spec, enabled=images)
    if images:
        log("[2/5] NVIDIA AI rasm chizmoqda..." if nvidia_key else
            "[2/5] Pixabay'dan rasmlar yuklanmoqda (3D/multfilm uslubi)...")
        resolve_images(spec, work_dir / "images", pixabay_key, log, nvidia_key=nvidia_key, animate=animate)
    else:
        log("[2/5] Rasmsiz rejim: rasmlar chizilmaydi.")
    json_path = work_dir / "sahnalar.json"
    json_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"[2/5] Ssenariy tayyor: {len(spec['scenes'])} sahna.")

    log("[3/5] Doska animatsiyasi render qilinmoqda...")
    render = subprocess.run([
        sys.executable, str(DOSKADA_PY), "render", str(json_path),
        "--out", str(out_dir), "--name", f"{slug}_doska",
        "--sfx-volume", str(sfx_volume)
    ], capture_output=True, text=True)
    if render.returncode != 0:
        # Manfiy kod — jarayon signal bilan o'ldirilgan (masalan, xotira yetmasligi: SIGKILL = -9)
        reason = "xotira yetishmadi yoki jarayon majburan to'xtatildi" if render.returncode < 0 else "render skripti xato qaytardi"
        tail = (render.stderr or render.stdout or "").strip()[-1500:]
        raise RuntimeError(f"Render xatosi (kod {render.returncode}): {reason}.\n{tail}".rstrip())
    if render.stdout:
        log(render.stdout.strip().splitlines()[-1])

    doska_mp4 = out_dir / f"{slug}_doska.mp4"
    ovozli_mp4 = out_dir / f"{slug}_ovozli.mp4"

    log(f"[4/5] 100% diktor ovozi + {int(sfx_volume * 100)}% bo'r tovushi birlashtirilmoqda...")
    ch = has_audio_channels(str(audio_path))
    vo_filter = (
        "[0:a]aresample=44100,pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp[vo];"
        if ch == 1 else
        "[0:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[vo];"
    )
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(audio_path), "-i", str(doska_mp4),
        "-filter_complex",
        vo_filter +
        "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[sfx];"
        "[vo][sfx]amix=inputs=2:duration=shortest:normalize=0[aout]",
        "-map", "1:v", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest",
        str(ovozli_mp4)
    ], check=True)

    if add_outro:
        log("[5/5] @SHodlikai avatari va 5s outro qo'shilmoqda...")
        subprocess.run([
            sys.executable, str(OUTRO_PY),
            "--input", str(ovozli_mp4), "--out", str(out_mp4), "--crf", str(crf)
        ], check=True)
        subprocess.run([
            sys.executable, str(VERIFY_PY),
            "--json", str(json_path), "--video", str(out_mp4),
            "--sample-dir", str(work_dir / "sync_samples")
        ], check=True)
    else:
        log("[5/5] Yakuniy fayl saqlanmoqda...")
        subprocess.run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(ovozli_mp4), "-c:v", "libx264", "-preset", "medium",
            "-crf", str(crf), "-c:a", "copy", str(out_mp4)
        ], check=True)

    # Ishchi papka tozalanadi — tahrir uchun manifest'ni tashqariga nusxalaymiz
    manifest_src = out_dir / f"{slug}_doska_manifest.json"
    if manifest_src.exists():
        shutil.copyfile(manifest_src, out_mp4.parent / f"{out_mp4.stem}_manifest.json")
    spec["_plan"] = plan  # Streamlit: sahna rejasi (tahrir va JSON uchun)
    return out_mp4, json_path, spec


def read_edl(text: str) -> list | None:
    """Tahrir JSON ichidagi 'edl' bo'limini o'qiydi: [{s, e, g}]. Yo'q yoki bo'sh bo'lsa None."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    raw = data.get("edl") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        return None
    out = []
    for seg in raw:
        try:
            s, e = float(seg["s"]), float(seg["e"])
            g = min(3.0, max(0.0, float(seg.get("g", 1.0))))
        except (KeyError, TypeError, ValueError):
            raise ValueError("EDL noto'g'ri: har bir bo'lakda s, e (va g) bo'lishi kerak")
        if e - s > 0.005:
            out.append({"s": s, "e": e, "g": g})
    return out or None


def _process_audio_core(
    audio_path: Path,
    work_dir: Path,
    out_mp4: Path,
    sfx_volume: float = 0.10,
    crf: int = 26,
    model_size: str = "base",
    add_outro: bool = True,
    groq_api_key: str = "",
    groq_api_keys: list[str] | None = None,
    use_groq_llm: bool = True,
    progress_cb=None,
    language: str = "uz",
    script_text: str | None = None,
    scene_plan: list | None = None,
    pixabay_key: str | None = None,
    images: bool = True,
    nvidia_key: str = "",
    animate: bool = False,
):
    """Audio fayldan to'liq doska videosini yaratadi va natija yo'lini qaytaradi.

    images: True bo'lsa sahnalarga Pixabay rasmlari qo'shiladi (kalit kerak); False bo'lsa rasmsiz chiqadi.
    language: Whisper uchun qat'iy til kodi ("uz" yoki "en"). Avto-aniqlash ishlatilmaydi.
    script_text: ixtiyoriy. Berilsa, Whisper matni o'rniga shu matn ishlatiladi.
    scene_plan: tayyor sahna rejasi (berilsa transkripsiya va LLM o'tkazib yuboriladi).
    """
    if language not in SUPPORTED_LANGS:
        raise ValueError(f"Qo'llab-quvvatlanmaydigan til: {language}")
    pixabay_key = pixabay_key or os.environ.get("PIXABAY_API_KEY", "")
    if images and not (pixabay_key or nvidia_key):
        raise RuntimeError(
            "Rasmli video uchun PIXABAY_API_KEY kerak (Streamlit Secrets'ga qo'shing). "
            "Yoki 'Rasmsiz video' tugmasini bosing."
        )

    def log(msg: str):
        if progress_cb:
            progress_cb(msg)
        else:
            print(msg)

    slug = re.sub(r"[^\w-]+", "_", audio_path.stem).strip("_") or "dars"
    total_dur = round(get_duration(str(audio_path)), 2)
    if scene_plan is not None:
        log(f"[1/5] O'qituvchi sahna rejasi ishlatilmoqda ({len(scene_plan)} ta sahna). Whisper va LLM o'tkazib yuborildi.")
        plan = scene_plan
    else:
        plan = analyze_audio(
            audio_path, model_size=model_size, language=language, groq_api_key=groq_api_key,
            groq_api_keys=groq_api_keys, use_groq_llm=use_groq_llm, script_text=script_text,
            progress_cb=progress_cb,
        )["plan"]

    return render_plan(
        plan, audio_path, work_dir, out_mp4, total_dur=total_dur, title=slug.replace("_", " ").title(),
        slug=slug, sfx_volume=sfx_volume, crf=crf, add_outro=add_outro, images=images,
        pixabay_key=pixabay_key, nvidia_key=nvidia_key, animate=animate, log=log,
    )


def read_audio_settings(text: str) -> dict | None:
    """Tahrir JSON ichidagi 'audio' bo'limini o'qiydi: {speed, volume, offset}. Yo'q bo'lsa None."""
    import json as _json
    try:
        data = _json.loads(text)
    except (ValueError, TypeError):
        return None
    cfg = data.get("audio") if isinstance(data, dict) else None
    if not isinstance(cfg, dict):
        return None
    try:
        return {
            "speed": min(2.0, max(0.5, float(cfg.get("speed", 1.0)))),
            "volume": min(3.0, max(0.0, float(cfg.get("volume", 1.0)))),
            "offset": min(30.0, max(0.0, float(cfg.get("offset", 0.0)))),
        }
    except (TypeError, ValueError):
        return None


def apply_audio_settings(audio_path: Path, plan: list, cfg: dict | None, out_path: Path):
    """Audioga tezlik, ovoz va siljishni qo'llaydi. Sahna vaqtlari TAHRIR vaqtida (asl audio bo'yicha) berilgan deb hisoblanadi:
    yangi vaqt = offset + eski_vaqt / speed. Sozlama yo'q bo'lsa audio va reja o'zgarmaydi."""
    if not cfg or (cfg["speed"] == 1.0 and cfg["volume"] == 1.0 and cfg["offset"] == 0.0):
        return audio_path, plan
    speed, volume, offset = cfg["speed"], cfg["volume"], cfg["offset"]
    filters = []
    if speed != 1.0:
        filters.append(f"atempo={speed:.4f}")
    if volume != 1.0:
        filters.append(f"volume={volume:.4f}")
    if offset > 0:
        filters.append(f"adelay={int(round(offset * 1000))}:all=1")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(audio_path),
        "-af", ",".join(filters), "-c:a", "pcm_s16le", str(out_path),
    ], check=True)
    new_plan = []
    for sc in plan:
        s0 = offset + float(sc["start"]) / speed
        s1 = offset + float(sc["end"]) / speed
        new_plan.append({**sc, "start": round(s0, 2), "end": round(s1, 2)})
    return out_path, new_plan


# ---------- Audio tahriri (EDL): kesish, ovoz, ko'chirish ----------
# EDL — chiqish tartibidagi bo'laklar ro'yxati: [{"s": manba_boshi, "e": manba_oxiri, "g": ovoz(0..3)}].
# Vaqtlar manba (tahrirgacha) audio vaqtida. Bo'lak EDL'da bo'lmasa — kesilgan.

def edl_identity(duration: float) -> list:
    return [{"s": 0.0, "e": round(float(duration), 3), "g": 1.0}]


def src_to_out(edl: list, t: float) -> float:
    """Manba vaqtini chiqish vaqtiga aylantiradi. Kesilgan joy bo'lsa, eng yaqin chegaraga tushadi."""
    if not edl:
        return 0.0
    out = 0.0
    best = None
    for seg in edl:
        length = seg["e"] - seg["s"]
        if seg["s"] <= t < seg["e"]:
            return out + (t - seg["s"])
        for b_src, b_out in ((seg["s"], out), (seg["e"], out + length)):
            d = abs(t - b_src)
            if best is None or d < best[0]:
                best = (d, b_out)
        out += length
    return best[1] if best else t


def map_plan_to_out(plan: list, edl: list) -> tuple[list, float]:
    """Sahna rejasini EDL bo'yicha yangi vaqtlarga o'tkazadi. Qaytaradi: (yangi reja, yangi jami davomiylik)."""
    new = []
    for p in plan:
        q = dict(p)
        q["start"] = round(src_to_out(edl, float(p["start"])), 2)
        new.append(q)
    total = round(sum(seg["e"] - seg["s"] for seg in edl), 2)
    return new, total


def apply_edl(audio_in: Path, edl: list, out_path: Path) -> Path:
    """EDL bo'yicha audioni yig'adi: bo'laklarni kesadi, ovozini o'zgartiradi, tartibini qo'yadi (ffmpeg)."""
    segs = [s for s in edl if s["e"] - s["s"] > 0.01]
    if not segs:
        raise ValueError("Audio bo'sh: hamma bo'lak kesib tashlangan.")
    parts = []
    for k, seg in enumerate(segs):
        g = min(3.0, max(0.0, float(seg.get("g", 1.0))))
        parts.append(
            f"[0:a]atrim=start={float(seg['s']):.3f}:end={float(seg['e']):.3f},asetpts=PTS-STARTPTS,"
            f"volume={g:.3f}[a{k}]"
        )
    fc = ";".join(parts) + ";" + "".join(f"[a{k}]" for k in range(len(segs))) + f"concat=n={len(segs)}:v=0:a=1[out]"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(audio_in),
        "-filter_complex", fc, "-map", "[out]", "-c:a", "pcm_s16le", str(out_path),
    ], check=True)
    return out_path


def to_wav_16k(src: Path, dst: Path) -> Path:
    """Istalgan audioni mono 16 kHz PCM WAV ga aylantiradi (studio uchun: vaqt aniq kesiladi)."""
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst),
    ], check=True)
    return dst


def slice_wav(src: Path, start: float, end: float, dst: Path) -> Path:
    """WAV faylning [start, end) oralig'ini yangi WAV fayl qilib saqlaydi."""
    import wave
    with wave.open(str(src), "rb") as wf:
        sr, ch, sw, n = wf.getframerate(), wf.getnchannels(), wf.getsampwidth(), wf.getnframes()
        a = max(0, int(start * sr))
        b = min(n, int(end * sr))
        wf.setpos(a)
        frames = wf.readframes(max(0, b - a))
    with wave.open(str(dst), "wb") as out:
        out.setnchannels(ch)
        out.setsampwidth(sw)
        out.setframerate(sr)
        out.writeframes(frames)
    return dst

def main():
    ap = argparse.ArgumentParser(description="Audio fayldan to'liq doska videosi yasash")
    ap.add_argument("audio", help="Audio fayl yo'li (.wav, .mp3, .m4a, .ogg)")
    ap.add_argument("--sfx-volume", type=float, default=0.10, help="Bo'r tovushi balandligi (standart 0.10 = 10%%)")
    ap.add_argument("--model", default="base", help="Lokal Whisper modeli (tiny, base, small)")
    ap.add_argument("--lang", default="uz", choices=list(SUPPORTED_LANGS), help="Audio tili: uz yoki en")
    ap.add_argument("--groq-key", default="", help="Ixtiyoriy bepul Groq API kaliti")
    ap.add_argument("--keep-work", action="store_true", help="Ishchi fayllarni (kadrlar, oraliq MP4) o'chirmaslik")
    ap.add_argument("--script", default="", help="Ixtiyoriy: dars matni (.txt) — audio shu matnga moslanadi")
    ap.add_argument("--plan", default="", help="Ixtiyoriy: o'qituvchi sahna rejasi (.json yoki .py) — Whisper va LLM o'tkazib yuboriladi")
    args = ap.parse_args()

    audio_path = Path(args.audio).resolve()
    if not audio_path.exists():
        print(f"XATO: Audio fayl topilmadi: {audio_path}", file=sys.stderr)
        sys.exit(1)

    slug = re.sub(r"[^\w-]+", "_", audio_path.stem).strip("_") or "dars"
    work_dir = HERE / "ishlar" / slug
    desktop_mp4 = Path.home() / "Desktop" / f"{slug}_tayyor.mp4"

    out_mp4, _, _ = process_audio(
        audio_path=audio_path,
        work_dir=work_dir,
        out_mp4=desktop_mp4,
        sfx_volume=args.sfx_volume,
        model_size=args.model,
        language=args.lang,
        groq_api_key=args.groq_key,
        cleanup_work=not args.keep_work,
        script_text=(Path(args.script).read_text(encoding="utf-8") if args.script else None),
        scene_plan=(parse_scene_plan(Path(args.plan).read_text(encoding="utf-8")) if args.plan else None),
    )
    print(f"\nTAYYOR! Yakuniy video: {out_mp4}")


if __name__ == "__main__":
    main()
