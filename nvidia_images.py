"""NVIDIA (build.nvidia.com) FLUX.1-schnell bilan sahna rasmi yaratish. Kalit: NVIDIA_API_KEY.

Xato bo'lsa None qaytaradi (chaqiruvchi Pixabay'ga o'tadi). Kalit logga yozilmaydi.
"""
from __future__ import annotations

import base64
import io
import re
from pathlib import Path

URL = "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-schnell"
PROMPT = ("cute 3D cartoon illustration of {q}, one subject, centered, fully visible, "
          "plain pure white background, soft studio lighting, bright colors, no text, no letters")


def decode_image(js: dict) -> bytes | None:
    arts = js.get("artifacts") or []
    if arts:
        a = arts[0]
        if str(a.get("finishReason", "SUCCESS")).upper() != "SUCCESS":
            return None
        data = a.get("base64")
    else:
        data = js.get("image")
    if not data:
        return None
    return base64.b64decode(data.split(",", 1)[-1])


def fetch_nvidia_image(query: str, api_key: str, out_dir: Path, log=print, index: int = 0, knock_out=None):
    import requests
    from PIL import Image

    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    body = {"prompt": PROMPT.format(q=query), "width": 1024, "height": 1024, "steps": 4,
            "cfg_scale": 0, "seed": 1000 + index}
    try:
        resp = requests.post(URL, headers=headers, json=body, timeout=90)
        if resp.status_code in (400, 422):  # ba'zi parametrlar qabul qilinmasa, eng kichik so'rov
            resp = requests.post(URL, headers=headers, json={"prompt": body["prompt"]}, timeout=90)
        if resp.status_code != 200:
            log(f"[2/5] NVIDIA '{query}' xatosi: HTTP {resp.status_code} {resp.text[:200]}")
            return None
        raw = decode_image(resp.json())
        if not raw:
            log(f"[2/5] NVIDIA '{query}': rasm qaytmadi (filtr yoki noma'lum javob)")
            return None
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        im.thumbnail((768, 768), Image.LANCZOS)
        if knock_out:
            im = knock_out(im)
        out_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w-]+", "_", query.lower()).strip("_")[:40] or "image"
        path = out_dir / f"{index:02d}_ai_{safe}.png"
        im.save(path)
        return path
    except Exception as exc:  # noqa: BLE001
        log(f"[2/5] NVIDIA '{query}' xatosi: {type(exc).__name__}: {exc}")
        return None
