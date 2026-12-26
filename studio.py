"""Render oldidan sozlash studiosi: audio va sahna rejasini tahrirlash, har sahnani oldindan ko'rish.

Oqim:
1) Audio yuklash -> tahlil (transkripsiya + Groq o'qituvchi yoki segmentlar) yoki tayyor JSON yuklash
2) Har sahnani tahrirlash: sarlavha, vaqt, bloklar (matn va rang), rasm so'zi; sahna audiosini eshitish
3) Matn tekshiruvi (juda qisqa sahna, uzun qator, ustma-ust vaqt va h.k.)
4) Bitta sahnani kichik render bilan ko'rish yoki hammasini render qilish
"""

import copy
import json
import re
import tempfile
from pathlib import Path

import streamlit as st

import handoff
from auto_doska import (
    _normalize_plan,
    analyze_audio,
    get_duration,
    parse_scene_plan,
    process_audio,
    slice_wav,
    to_wav_16k,
)

COLORS = ["white", "yellow", "blue", "cyan", "green", "red"]
STATE_KEY = "studio_state"
LONG_LINE = 60  # belgi; undan uzun blok renderda ikki qatorga bo'linadi


def _state() -> dict:
    if STATE_KEY not in st.session_state:
        st.session_state[STATE_KEY] = {
            "work": None,     # ishchi papka (session ichida)
            "audio": None,    # 16 kHz mono WAV yo'li
            "total": 0.0,     # audio davomiyligi (s)
            "plan": [],       # tahrirlanadigan sahnalar
            "source": "",     # llm | segments | json
            "ver": 0,         # vidjet kalitlari versiyasi (tuzilma o'zgarganda yangilanadi)
            "renders": 0,
        }
    return st.session_state[STATE_KEY]


def _work_dir(state: dict) -> Path:
    if not state["work"]:
        state["work"] = tempfile.mkdtemp(prefix="studio_")
    return Path(state["work"])


def _bump(state: dict):
    state["ver"] += 1


def _prepare_audio(upload, state: dict) -> Path:
    """Yuklangan audioni 16 kHz WAV ga aylantiradi (vaqtlarni aniq kesish uchun)."""
    work = _work_dir(state)
    safe = re.sub(r"[^\w.-]+", "_", upload.name) or "audio"
    raw = work / safe
    raw.write_bytes(upload.getbuffer())
    wav = to_wav_16k(raw, work / "audio16k.wav")
    state["audio"] = str(wav)
    state["total"] = round(get_duration(str(wav)), 2)
    return wav


def _checks(plan: list, total: float) -> list[tuple[str, str]]:
    """Matnlar va vaqtlar bo'yicha tekshiruv: (daraja, xabar). daraja: error | warning | info."""
    out = []
    prev_end = 0.0
    for i, sc in enumerate(plan, 1):
        dur = sc["end"] - sc["start"]
        if not sc.get("title", "").strip():
            out.append(("error", f"Sahna {i}: sarlavha bo'sh."))
        if not any(b.get("text", "").strip() for b in sc.get("blocks", [])):
            out.append(("error", f"Sahna {i}: matnli blok yo'q (sahna renderda bo'sh chiqadi)."))
        if dur < 2.0:
            out.append(("warning", f"Sahna {i}: juda qisqa ({dur:.1f} s), o'qish uchun vaqt kam."))
        if sc["start"] < prev_end - 1e-6:
            out.append(("warning", f"Sahna {i}: oldingi sahna bilan ustma-ust tushadi."))
        if total and sc["end"] > total + 0.05:
            out.append(("warning", f"Sahna {i}: tugashi ({sc['end']:.1f} s) audio uzunligidan ({total:.1f} s) katta."))
        for j, b in enumerate(sc.get("blocks", []), 1):
            n = len(b.get("text", ""))
            if n > LONG_LINE:
                out.append(("info", f"Sahna {i}, blok {j}: {n} belgi, renderda ikki qatorga bo'linadi."))
        prev_end = max(prev_end, sc["end"])
    if not out:
        out.append(("info", "Tekshiruvdan o'tdi: xato yoki ogohlantirish yo'q."))
    return out


def _clean_plan(plan: list, total: float) -> list:
    """Render uchun nusxa: bo'sh bloklarni olib tashlaydi, vaqtlarni tartiblaydi."""
    cleaned = []
    for sc in plan:
        blocks = [
            {"text": b["text"].strip(), "color": b.get("color", "white")}
            for b in sc.get("blocks", []) if b.get("text", "").strip()
        ]
        if not blocks or not sc.get("title", "").strip():
            continue
        cleaned.append({
            "start": float(sc["start"]),
            "end": float(sc["end"]),
            "title": sc["title"].strip(),
            "blocks": blocks,
            "image": (sc.get("image") or "").strip(),
        })
    return _normalize_plan(copy.deepcopy(cleaned), total)


def _show_video(path: Path, label: str, name: str):
    data = path.read_bytes()
    st.video(data)
    st.download_button(label, data=data, file_name=name, mime="video/mp4", use_container_width=True)


def _render_preview(state: dict, idx: int, images: bool, pixabay_key: str, sfx: float, crf: int, nvidia_key: str = "", animate: bool = False):
    """Bitta sahnani o'z audio bo'lagi bilan (outrosiz) render qiladi."""
    sc = state["plan"][idx]
    work = _work_dir(state)
    clip = slice_wav(Path(state["audio"]), sc["start"], sc["end"], work / f"preview_{idx}_audio.wav")
    dur = round(get_duration(str(clip)), 2)
    one = _clean_plan([{**sc, "start": 0.0, "end": dur}], dur)
    if not one:
        st.error("Bu sahnada render qilinadigan matn yo'q.")
        return
    state["renders"] += 1
    run_dir = work / f"preview_{state['renders']}"
    # Chiqish fayli ishchi papkadan tashqarida bo'lishi kerak (tozalash uni o'chirmasligi uchun)
    out_mp4 = work / f"sahna_{idx + 1}_{state['renders']}.mp4"
    try:
        with st.spinner(f"Sahna {idx + 1} render qilinmoqda..."):
            out, _, _ = process_audio(
                audio_path=clip, work_dir=run_dir, out_mp4=out_mp4,
                scene_plan=one, images=images, pixabay_key=pixabay_key, nvidia_key=nvidia_key, animate=animate,
                sfx_volume=sfx, crf=crf, add_outro=False,
            )
    except (RuntimeError, ValueError) as exc:
        st.error(str(exc))
        return
    _show_video(out, "⬇️ Sahna videosini yuklab olish", out.name)


def _render_all(state: dict, images: bool, pixabay_key: str, sfx: float, crf: int, add_outro: bool,
                nvidia_key: str = "", animate: bool = False):
    plan = _clean_plan(state["plan"], state["total"])
    if not plan:
        st.error("Render uchun yaroqli sahna yo'q.")
        return
    state["renders"] += 1
    run_dir = _work_dir(state) / f"render_{state['renders']}"
    logs = []
    log_box = st.empty()

    def on_progress(msg: str):
        logs.append(msg)
        log_box.info("\n\n".join(logs))

    out_mp4 = _work_dir(state) / f"tahrirlangan_{state['renders']}.mp4"  # ishchi papkadan tashqarida
    try:
        with st.spinner("Video tayyorlanmoqda, biroz kuting..."):
            out, json_path, spec = process_audio(
                audio_path=Path(state["audio"]), work_dir=run_dir, out_mp4=out_mp4,
                scene_plan=plan, images=images, pixabay_key=pixabay_key, sfx_volume=sfx, crf=crf,
                nvidia_key=nvidia_key, animate=animate,
                add_outro=add_outro, progress_cb=on_progress,
            )
    except (RuntimeError, ValueError) as exc:
        st.error(str(exc))
        return
    st.success(f"Video tayyor! ({len(spec['scenes'])} sahna, {spec['duration']} s)")
    _show_video(out, "⬇️ Tayyor videoni yuklab olish (.mp4)", out.name)


def render(all_keys: list, pixabay_key: str, sfx_percent: int, crf: int, add_outro: bool,
           nvidia_key: str = "", animate: bool = False):
    """Studio sahifasi. app.py chaqiradi."""
    state = _state()
    sfx = sfx_percent / 100.0

    st.subheader("1) Audio va sahna rejasi")
    upload = st.file_uploader("Audio fayl", type=["wav", "mp3", "m4a", "ogg", "flac"], key="studio_audio")
    script = st.text_area("Dars matni (ixtiyoriy, bo'lsa audio shu matnga moslanadi)", value="", height=90,
                          key="studio_script")
    js_file = st.file_uploader("Yoki tayyor sahna JSON (tahrirlash uchun)", type=["json", "py", "txt"],
                               key="studio_json")

    c1, c2 = st.columns(2)
    if c1.button("🔍 Audioni tahlil qilish", disabled=upload is None, use_container_width=True):
        with st.spinner("Audio tahlil qilinmoqda..."):
            try:
                wav_source = _prepare_audio(upload, state)
                logs = []
                res = analyze_audio(
                    wav_source, groq_api_keys=all_keys, script_text=script or None,
                    progress_cb=logs.append,
                )
                state["plan"] = res["plan"]
                state["source"] = res["source"]
                _bump(state)
                st.info("\n\n".join(logs))
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))
    if c2.button("📥 JSON'dan rejani yuklash", disabled=(upload is None or js_file is None),
                 use_container_width=True):
        try:
            wav_source = _prepare_audio(upload, state)  # noqa: F841 — audio davomiyligi uchun
            state["plan"] = parse_scene_plan(js_file.getvalue().decode("utf-8"))
            state["source"] = "json"
            _bump(state)
        except (ValueError, UnicodeDecodeError, RuntimeError) as exc:
            st.error(f"JSON xatosi: {exc}")

    if not state["plan"] or not state["audio"]:
        st.info("Avval audio yuklang va tahlil qiling (yoki audio + JSON yuklang).")
        return

    plan = state["plan"]
    ver = state["ver"]
    st.caption(f"Manba: {state['source']} · {len(plan)} sahna · audio {state['total']} s")
    link = handoff.editor_link(_clean_plan(plan, state["total"]), None, back=handoff.DEFAULT_APP_URL)
    if link:
        st.link_button("✏️ Versalda tahrirlash (ssenariy avtomatik ketadi)", link)

    st.subheader("2) Sahnalarni tahrirlash")
    for i, sc in enumerate(plan):
        sc.setdefault("image", "")
        sc.setdefault("blocks", [])
        head = (sc.get("title") or "—")[:40]
        with st.expander(f"Sahna {i + 1}: {head}  ({sc['start']:.1f}–{sc['end']:.1f} s)", expanded=(i == 0)):
            cols = st.columns([3, 1, 1])
            sc["title"] = cols[0].text_input("Sarlavha", sc.get("title", ""), key=f"t_{ver}_{i}")
            sc["start"] = cols[1].number_input("Boshlanish (s)", min_value=0.0, max_value=max(state["total"], 0.1),
                                               value=float(sc["start"]), step=0.1, key=f"s_{ver}_{i}")
            sc["end"] = cols[2].number_input("Tugash (s)", min_value=0.0, max_value=max(state["total"], 0.1),
                                             value=float(sc["end"]), step=0.1, key=f"e_{ver}_{i}")
            sc["image"] = st.text_input("Rasm qidiruv so'zi (ingliz, bo'sh bo'lsa avtomatik)", sc.get("image", ""),
                                        key=f"img_{ver}_{i}")

            clip = _work_dir(state) / f"clip_{i}.wav"
            if sc["end"] > sc["start"]:
                slice_wav(Path(state["audio"]), sc["start"], sc["end"], clip)
                st.audio(clip.read_bytes(), format="audio/wav")

            st.markdown("**Matn bloklari**")
            for j, b in enumerate(sc["blocks"]):
                bc = st.columns([5, 2, 1])
                b["text"] = bc[0].text_input(f"Blok {j + 1}", b.get("text", ""), key=f"bt_{ver}_{i}_{j}")
                color = b.get("color", "white")
                b["color"] = bc[1].selectbox(
                    "Rang", COLORS, index=COLORS.index(color) if color in COLORS else 0, key=f"bc_{ver}_{i}_{j}"
                )
                if bc[2].button("🗑", key=f"bd_{ver}_{i}_{j}", help="Blokni o'chirish"):
                    sc["blocks"].pop(j)
                    _bump(state)
                    st.rerun()

            ops = st.columns(3)
            if ops[0].button("+ blok qo'shish", key=f"ba_{ver}_{i}", use_container_width=True):
                sc["blocks"].append({"text": "", "color": "white"})
                _bump(state)
                st.rerun()
            if ops[1].button("🗑 Sahnani o'chirish", key=f"sd_{ver}_{i}", use_container_width=True):
                state["plan"].pop(i)
                _bump(state)
                st.rerun()
            if ops[2].button("👁 Sahnani ko'rish", key=f"pv_{ver}_{i}", use_container_width=True):
                _render_preview(state, i, images=bool(pixabay_key or nvidia_key), pixabay_key=pixabay_key, sfx=sfx, crf=crf,
                                nvidia_key=nvidia_key, animate=animate)

    if st.button("+ yangi sahna qo'shish", key=f"na_{ver}"):
        last_end = plan[-1]["end"] if plan else 0.0
        state["plan"].append({
            "start": round(last_end, 2), "end": round(min(state["total"], last_end + 5.0), 2),
            "title": "Yangi sahna", "blocks": [{"text": "", "color": "white"}], "image": "",
        })
        _bump(state)
        st.rerun()

    st.subheader("3) Matn va vaqt tekshiruvi")
    with st.container(border=True):
        for level, msg in _checks(plan, state["total"]):
            {"error": st.error, "warning": st.warning, "info": st.info}[level](msg)

    st.subheader("4) Render")
    has_img = bool(pixabay_key or nvidia_key)
    images = st.checkbox("Rasmli video", value=has_img, disabled=not has_img,
                         help=None if has_img else "Pixabay yoki NVIDIA kaliti kerak.")
    r1, r2 = st.columns(2)
    if r1.button("🎬 Hammasini render qilish", type="primary", use_container_width=True):
        _render_all(state, images=images, pixabay_key=pixabay_key, sfx=sfx, crf=crf, add_outro=add_outro,
                    nvidia_key=nvidia_key, animate=animate)
    r2.download_button(
        "📝 Tahrirlangan rejani JSON sifatida yuklash",
        data=json.dumps({"scenes": _clean_plan(plan, state["total"])}, ensure_ascii=False, indent=2).encode("utf-8"),
        file_name="sahna_reja_tahrir.json", mime="application/json", use_container_width=True,
    )
