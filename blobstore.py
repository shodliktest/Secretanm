"""Vercel Blob orqali render qilingan video va audioni ochiq havolaga yuklash.

Tahrir sahifasi (Vercel) videoni URL orqali oladi, shuning uchun fayl ochiq havolada saqlanadi.
Token: Streamlit Secrets'da BLOB_READ_WRITE_TOKEN (Vercel Blob store yaratilganda beriladi).
"""

import json
import urllib.error
import urllib.parse
import urllib.request

BLOB_API = "https://vercel.com/api/blob/"
API_VERSION = "13"
BLOB_HOST_SUFFIX = ".public.blob.vercel-storage.com"
TIMEOUT = 300


def store_id(token: str) -> str:
    # Format: vercel_blob_rw_<storeId>_<secret>
    parts = token.split("_")
    return parts[3] if len(parts) >= 4 else ""


def upload_public(token: str, name: str, data: bytes, content_type: str) -> str:
    """Faylni ochiq havolaga yuklaydi va uning URL'ini qaytaradi."""
    if not token:
        raise RuntimeError("BLOB_READ_WRITE_TOKEN topilmadi.")
    url = BLOB_API + "?" + urllib.parse.urlencode({"pathname": name})
    headers = {
        "authorization": f"Bearer {token}",
        "x-api-version": API_VERSION,
        "x-vercel-blob-store-id": store_id(token),
        "x-vercel-blob-access": "public",
        "x-add-random-suffix": "1",
        "x-content-type": content_type,
        "x-content-length": str(len(data)),
    }
    req = urllib.request.Request(url, data=data, method="PUT", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))["url"]
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Vercel Blob yuklash xatosi ({exc.code}): {detail}") from exc


def is_blob_url(url: str) -> bool:
    """Faqat Vercel Blob havolalarini qabul qilamiz (URL orqali ixtiyoriy manzil yuklanmasin)."""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return parsed.scheme == "https" and (parsed.hostname or "").endswith(BLOB_HOST_SUFFIX)


def fetch_bytes(url: str) -> bytes:
    if not is_blob_url(url):
        raise RuntimeError("Noto'g'ri audio havolasi.")
    with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
        return resp.read()
