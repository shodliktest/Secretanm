"""Instagram posti: sarlavha + tabiiy matn (emojilar bilan) + hashteglar. Streamlit'ga bog'liq emas.

Matn video subtitrlari mazmunidan yoziladi: Groq kaliti bo'lsa LLM bilan, bo'lmasa (yoki xato bo'lsa)
subtitrlardan qoidaga asoslangan oddiy zaxira matn.
"""
from __future__ import annotations

import re
from typing import List, Optional

DEFAULT_HASHTAGS = (
    "#Shodlikai #englishgrammar #Lesson3 #everyday #LearningTime #LearnEnglish #EnglishForBeginners "
    "#EnglishA1 #AmIsAre #EnglishGrammar #LearnEnglishDaily #InglizTili #InglizTiliniOrganamiz "
    "#InglizTiliDarslari #InglizTiliOnline #EnglishLessons #ReelsUzbekistan #YouTubeShorts #Shorts"
)
HANDLE = "@SHodlikai"
MAX_CAPTION = 2200  # Instagram chegarasi (hashteglar bilan birga)

CAPTION_SYS = """Sen o'zbek tilidagi Instagram Reels/Shorts uchun ingliz tili darslari kanali (@SHodlikai) \
kontent menejerisan. Senga video subtitrlari beriladi (inglizcha va o'zbekcha tarjima). Videoning \
MAZMUNIDAN kelib chiqib post matnini yoz.

Qoidalar:
- Til: o'zbek (lotin), jonli va tabiiy, do'stona. Tarjima bo'lib eshitilmasin.
- "title": 1 qator jalb qiluvchi sarlavha (hook), 1-2 mos emoji bilan, 90 belgidan oshmasin.
- "body": 3-5 qisqa abzats (bo'sh qator bilan ajrat). Tarkibi: videoda nima o'rganilishi, 1-2 ta \
muhim ibora yoki misol (inglizcha so'z + o'zbekcha ma'nosi), keyin chaqiriq (saqlab qo'ying, do'stlaringizga \
yuboring, izoh qoldiring) va oxirida "{handle}" ni kuzatishga taklif.
- Emojilar o'rinli bo'lsin (har abzatsda 1-3 ta), ortiqcha emas.
- Hashteg YOZMA. Havola YOZMA. Videoda yo'q narsani to'qima.
- Hajmi: body 700 belgidan oshmasin.
Faqat JSON qaytar: {{"title": "...", "body": "..."}}"""


def normalize_hashtags(text: str) -> str:
    """Bo'sh joy/qator tashlashlarini bitta bo'sh joyga keltiradi, aynan bir xil takrorlarni olib tashlaydi."""
    tags: List[str] = []
    seen = set()
    for tok in re.split(r"[\s,;]+", text or ""):
        tok = tok.strip()
        if not tok:
            continue
        if not tok.startswith("#"):
            tok = "#" + tok
        if len(tok) < 2:
            continue
        if tok in seen:  # faqat aynan bir xil takrorlar olib tashlanadi (#A va #a alohida qoladi)
            continue
        seen.add(tok)
        tags.append(tok)
    return " ".join(tags)


def _transcript(items: List[dict], limit: int = 3500) -> str:
    lines = []
    for it in items:
        en = str(it.get("en") or "").strip()
        uz = str(it.get("uz") or "").strip()
        if en and uz:
            lines.append(f"{en} | {uz}")
        elif en or uz:
            lines.append(en or uz)
    return "\n".join(lines)[:limit]


def _fallback(items: List[dict], handle: str = HANDLE) -> dict:
    """Kalitsiz zaxira: birinchi gap + eng uzun 3 so'z ma'nosi + chaqiriq."""
    first = ""
    for it in items:
        first = str(it.get("uz") or it.get("en") or "").strip()
        if first:
            break
    first = re.sub(r"\s+", " ", first)
    if len(first) > 110:
        first = first[:107].rsplit(" ", 1)[0] + "..."
    words: List[str] = []
    for it in items:
        for k, v in (it.get("gloss") or {}).items():
            if k and v and len(words) < 3 and not any(k.lower() in w.lower() for w in words):
                words.append(f"{k} — {v}")
    parts = [f"📚 Bugungi mini-dars! {first}".strip()]
    if words:
        parts.append("✨ Videoda uchraydigan so'zlar:\n" + "\n".join(f"• {w}" for w in words))
    parts.append("💾 Saqlab qo'ying, keyin takrorlab olasiz!\n📩 Do'stingizga yuboring, birga o'rganinglar 🤝")
    parts.append(f"👉 Yangi darslar uchun {handle} ni kuzatib boring 🚀")
    return {"title": "🎬 Inglizcha mini-dars: bir daqiqada yangi narsa o'rganing!", "body": "\n\n".join(parts),
            "source": "template"}


def generate_caption(items: List[dict], keys: Optional[List[str]] = None, handle: str = HANDLE) -> dict:
    """{'title','body','source'} qaytaradi. Groq xato bersa yoki kalit bo'lmasa zaxira matn ishlatiladi."""
    text = _transcript(items)
    if not text:
        return _fallback(items, handle)
    if keys:
        try:
            from auto_doska import _groq_chat_json
            from split_subs import with_keys

            js = with_keys(list(keys), lambda k: _groq_chat_json(
                k, CAPTION_SYS.format(handle=handle), {"subtitrlar": text}), "Groq post matni")
            title = str(js.get("title") or "").strip()
            body = str(js.get("body") or "").strip()
            if title and body:
                return {"title": title, "body": body, "source": "groq"}
        except Exception:  # noqa: BLE001
            pass
    return _fallback(items, handle)


def build_post(title: str, body: str, hashtags: str) -> str:
    parts = [p.strip() for p in (title, body, normalize_hashtags(hashtags)) if p and p.strip()]
    return "\n\n".join(parts)
