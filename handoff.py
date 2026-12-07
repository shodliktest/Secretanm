"""Streamlit <-> tahrir sahifasi (Vercel) o'rtasida ssenariyni URL orqali uzatish.

Ma'lumot URL'da siqilgan holda (gzip + base64url) yuboriladi — saqlash joyi yoki kalit kerak emas.
  Streamlit -> tahrir:  EDITOR_URL?plan=<token>&back=<APP_URL>
  tahrir -> Streamlit:  APP_URL?plan=<token>
Tahrir sahifasi (editor/lib.js) ham xuddi shu formatda siqadi/ochadi.
"""

import base64
import gzip
import json
from urllib.parse import quote

EDITOR_URL = "https://doskada-editor.vercel.app/"
DEFAULT_APP_URL = "https://videoanmy.streamlit.app/"
MAX_URL = 7000  # brauzer va Streamlit uchun xavfsiz URL uzunligi


def pack_plan(text: str) -> str:
    raw = gzip.compress(text.encode("utf-8"), mtime=0)
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def unpack_plan(token: str) -> str:
    padded = token + "=" * (-len(token) % 4)
    return gzip.decompress(base64.urlsafe_b64decode(padded.encode("ascii"))).decode("utf-8")


def app_url(secrets_value: str = "") -> str:
    return (secrets_value or DEFAULT_APP_URL).rstrip("/") + "/"


def editor_link(scenes: list, audio: dict | None = None, back: str = DEFAULT_APP_URL,
                manifest: dict | None = None, src: str | None = None, aud: str | None = None) -> str | None:
    """Tahrir sahifasiga havola.
    manifest — render qilingan video ustidagi matn joylari (ixtiyoriy).
    src — render qilingan video havolasi, aud — tahrir uchun audio havolasi (Vercel Blob).
    URL juda uzun bo'lsa None (JSON fayl orqali ishlatiladi)."""
    payload = {"scenes": scenes or [], "audio": audio or {"speed": 1.0, "volume": 1.0, "offset": 0.0}}
    if manifest:
        payload["manifest"] = manifest
    token = pack_plan(json.dumps(payload, ensure_ascii=False))
    url = f"{EDITOR_URL}?plan={token}&back={quote(back, safe='')}"
    if src:
        url += f"&src={quote(src, safe='')}"
    if aud:
        url += f"&aud={quote(aud, safe='')}"
    return url if len(url) <= MAX_URL else None
