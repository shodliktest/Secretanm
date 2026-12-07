import gc
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import streamlit as st

import handoff
from auto_doska import (
    apply_audio_settings,
    collect_groq_keys,
    parse_scene_plan,
    process_audio,
    read_audio_settings,
)

st.set_page_config(
    page_title="Doskada Qahramon — Audio dan Video",
    page_icon="🎬",
    layout="centered",
)

st.title("🎬 Doskada Qahramon — Audio dan Video")
st.caption(
    "Audio va sahna JSON faylini yuklang. Video shu ssenariy bo'yicha, "
    "audio vaqtlariga moslab 9:16 formatda boʻr animatsiyali dars sifatida tayyorlanadi."
)
APP_URL = handoff.DEFAULT_APP_URL
try:
    APP_URL = handoff.app_url(str(st.secrets.get("APP_URL", "") or ""))
except Exception:
    pass

# Tahrir sahifasidan qaytgan ssenariy (?plan=...): bir marta qo'llanadi, URL tozalanadi
incoming = st.query_params.get("plan")
if incoming and st.session_state.get("_plan_token") != incoming:
    st.session_state["_plan_token"] = incoming
    try:
        incoming_text = handoff.unpack_plan(incoming)
        json.loads(incoming_text)
        st.session_state["scene_code"] = incoming_text
        st.session_state["mode"] = "🎬 Video yaratish"
        st.session_state["handoff_msg"] = (
            "Tahrir sahifasidan ssenariy avtomatik yuklandi. Audioni yuklab, \"Rasmli\" yoki \"Rasmsiz video\" tugmasini bosing."
        )
    except Exception as exc:
        st.session_state["handoff_msg"] = f"Tahrir sahifasidan ssenariyni o'qib bo'lmadi: {exc}"
    st.query_params.clear()

mode = st.radio("Rejim", ["🎬 Video yaratish", "🛠️ Studio (render oldidan tahrir)"],
                horizontal=True, label_visibility="collapsed", key="mode")
if st.session_state.get("handoff_msg"):
    st.success(st.session_state["handoff_msg"])

secret_keys = []
try:
    secret_keys = collect_groq_keys(extra_dict=st.secrets)
except Exception:
    secret_keys = collect_groq_keys()

pixabay_key = ""
try:
    pixabay_key = str(st.secrets.get("PIXABAY_API_KEY", "") or "")
except Exception:
    pixabay_key = ""
pixabay_key = pixabay_key or os.environ.get("PIXABAY_API_KEY", "")

with st.sidebar:
    st.header("Sozlamalar")
    if pixabay_key:
        st.success("Pixabay kaliti topildi: 'Rasmli video' tugmasi ishlaydi.")
    else:
        st.info("Pixabay kaliti yo'q: faqat 'Rasmsiz video' ishlaydi (Secrets'ga PIXABAY_API_KEY qo'shing).")
    if secret_keys:
        st.success(f"Secrets / Env dan {len(secret_keys)} ta Groq API kaliti topildi.")
    groq_input = st.text_area(
        "Groq API kalit(lar)i (JSON bo'lmasa kerak)",
        value="",
        height=80,
        placeholder="gsk_...\ngsk_...",
        help="JSON berilmasa, audio Groq orqali matnga o'giriladi va ssenariy avtomatik yoziladi.",
    )
    sfx_percent = st.slider("Doska va boʻr tovushi (%)", min_value=0, max_value=100, value=10, step=5)
    crf = st.slider("Video siqish (CRF)", min_value=20, max_value=30, value=26,
                    help="Kichik raqam = yuqori sifat va kattaroq fayl.")
    add_outro = st.checkbox("@SHodlikai avatari va 5s outro qoʻshish", value=True)

all_keys = collect_groq_keys(groq_input, extra_dict=st.secrets if secret_keys else None)

if mode.startswith("🛠️"):
    import studio
    studio.render(all_keys=all_keys, pixabay_key=pixabay_key, sfx_percent=sfx_percent, crf=crf,
                  add_outro=add_outro)
    st.stop()

scene_file = st.file_uploader(
    "1) Sahna JSON fayli (ssenariy)",
    type=["json", "py", "txt"],
    help="Har bir sahna: start, end, title, blocks (text va color). Namuna: examples/relative_clauses_sahna.py",
)

scene_code = st.text_area(
    "yoki JSON kodini shu yerga qo'lda kiriting / joylang",
    height=220,
    key="scene_code",
    placeholder='{"title": "...", "scenes": [ {"start": 0.0, "end": 10.0, "title": "...", "blocks": [{"text": "...", "color": "white"}]} ]}',
    help="Fayl yuklangan bo'lsa, fayl ishlatiladi. Aks holda shu maydondagi kod.",
)

scene_plan = None
scene_text = ""
try:
    if scene_file is not None:
        scene_text = scene_file.getvalue().decode("utf-8")
    elif scene_code.strip():
        scene_text = scene_code
    if scene_text:
        scene_plan = parse_scene_plan(scene_text)
    if scene_plan is not None:
        st.success(f"Ssenariy o'qildi: {len(scene_plan)} ta sahna.")
except (ValueError, UnicodeDecodeError) as exc:
    st.error(f"Ssenariyda xato: {exc}")

# Tahrir sahifasidan kelgan audio sozlamalari (tezlik, ovoz, siljish)
audio_cfg = read_audio_settings(scene_text) if scene_plan is not None else None
if audio_cfg:
    st.info(
        f"Audio sozlamalari: tezlik x{audio_cfg['speed']}, ovoz x{audio_cfg['volume']}, "
        f"siljish {audio_cfg['offset']} s"
    )

editor_href = handoff.editor_link(scene_plan or [], audio_cfg, back=APP_URL)
if editor_href:
    st.link_button("✏️ Versalda tahrirlash (ssenariy avtomatik ketadi)", editor_href)
else:
    st.caption("Ssenariy juda katta: tahrir sahifasida JSON faylni qo'lda yuklang.")

uploaded = st.file_uploader(
    "2) Audio fayl (.wav, .mp3, .m4a, .ogg, .flac)",
    type=["wav", "mp3", "m4a", "ogg", "flac"],
)

if uploaded is not None:
    st.audio(uploaded)

ready = uploaded is not None
if uploaded is not None and scene_plan is None:
    if all_keys:
        st.info("JSON berilmadi: audio lokal Whisper (base) bilan tahlil qilinadi va ssenariy avtomatik yoziladi.")
    else:
        st.warning("JSON berilmagan. Ssenariyni AI yozishi uchun Groq API kalitini kiriting (chap panel); kalitsiz audio faqat matnga aylantiriladi.")

col_img, col_plain = st.columns(2)
with col_img:
    btn_img = st.button("🖼️ Rasmli video (3D, Pixabay)", type="primary",
                        use_container_width=True, disabled=not ready)
with col_plain:
    btn_plain = st.button("✏️ Rasmsiz video", use_container_width=True, disabled=not ready)

if ready and (btn_img or btn_plain):
    use_images = bool(btn_img)
    if use_images and not pixabay_key:
        st.error("Rasmli video uchun Pixabay kaliti kerak: Streamlit Secrets'ga PIXABAY_API_KEY qo'shing. "
                 "Hozircha 'Rasmsiz video' tugmasidan foydalaning.")
        st.stop()
    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_dir = Path(tmp_str)
        safe_name = re.sub(r"[^\w.-]+", "_", uploaded.name)
        audio_path = tmp_dir / safe_name
        audio_path.write_bytes(uploaded.getbuffer())
        render_audio, render_plan = audio_path, scene_plan

        out_mp4 = tmp_dir / f"{audio_path.stem}_tayyor.mp4"
        log_box = st.empty()
        logs = []

        def on_progress(msg: str):
            logs.append(msg)
            log_box.info("\n\n".join(logs))

        try:
            with st.spinner("Video tayyorlanmoqda, biroz kuting..."):
                if scene_plan is not None and audio_cfg:
                    render_audio, render_plan = apply_audio_settings(
                        audio_path, scene_plan, audio_cfg, tmp_dir / "tahrir_audio.wav"
                    )
                final_mp4, json_path, spec = process_audio(
                    audio_path=render_audio,
                    work_dir=tmp_dir / "work",
                    out_mp4=out_mp4,
                    sfx_volume=sfx_percent / 100.0,
                    crf=crf,
                    add_outro=add_outro,
                    progress_cb=on_progress,
                    scene_plan=render_plan,
                    groq_api_keys=all_keys,
                    pixabay_key=pixabay_key,
                    images=use_images,
                )
        except (RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
            # Streamlit Cloud oddiy xato matnini yashiradi — aniq sababni shu yerda ko'rsatamiz
            st.error(str(exc))
            st.stop()

        video_bytes = final_mp4.read_bytes()
        st.success(f"Video tayyor! ({len(spec['scenes'])} sahna, {spec['duration']} s)")
        st.video(video_bytes)

        st.download_button(
            label="⬇️ Tayyor videoni yuklab olish (.mp4)",
            data=video_bytes,
            file_name=final_mp4.name,
            mime="video/mp4",
            use_container_width=True,
        )

        plan_out = spec.get("_plan")
        if plan_out:
            plan_json = json.dumps({"title": spec.get("topic", ""), "scenes": plan_out}, ensure_ascii=False, indent=2)
            st.download_button(
                label="📝 Ssenariyni JSON sifatida yuklab olish (tahrir uchun)",
                data=plan_json.encode("utf-8"),
                file_name="sahna_reja.json",
                mime="application/json",
                use_container_width=True,
            )
            with st.expander("Avtomatik yozilgan ssenariy"):
                st.code(plan_json, language="json")
        with st.expander("Render ssenariysi (sahnalar.json)"):
            st.code(json.dumps({k: v for k, v in spec.items() if k != "_plan"}, ensure_ascii=False, indent=2), language="json")

        # Video baytlarini va ssenariyni xotiradan bo'shatish
        del video_bytes, spec, final_mp4
        gc.collect()
