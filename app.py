import gc
import json
import re
import tempfile
from pathlib import Path

import streamlit as st

from auto_doska import parse_scene_plan, process_audio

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

with st.sidebar:
    st.header("Sozlamalar")
    sfx_percent = st.slider("Doska va boʻr tovushi (%)", min_value=0, max_value=100, value=10, step=5)
    crf = st.slider("Video siqish (CRF)", min_value=20, max_value=30, value=26,
                    help="Kichik raqam = yuqori sifat va kattaroq fayl.")
    add_outro = st.checkbox("@SHodlikai avatari va 5s outro qoʻshish", value=True)

scene_file = st.file_uploader(
    "1) Sahna JSON fayli (ssenariy)",
    type=["json", "py", "txt"],
    help="Har bir sahna: start, end, title, blocks (text va color). Namuna: examples/relative_clauses_sahna.py",
)

scene_code = st.text_area(
    "yoki JSON kodini shu yerga qo'lda kiriting / joylang",
    value="",
    height=220,
    placeholder='{"title": "...", "scenes": [ {"start": 0.0, "end": 10.0, "title": "...", "blocks": [{"text": "...", "color": "white"}]} ]}',
    help="Fayl yuklangan bo'lsa, fayl ishlatiladi. Aks holda shu maydondagi kod.",
)

scene_plan = None
try:
    if scene_file is not None:
        scene_plan = parse_scene_plan(scene_file.getvalue().decode("utf-8"))
    elif scene_code.strip():
        scene_plan = parse_scene_plan(scene_code)
    if scene_plan is not None:
        st.success(f"Ssenariy o'qildi: {len(scene_plan)} ta sahna.")
except (ValueError, UnicodeDecodeError) as exc:
    st.error(f"Ssenariyda xato: {exc}")

uploaded = st.file_uploader(
    "2) Audio fayl (.wav, .mp3, .m4a, .ogg, .flac)",
    type=["wav", "mp3", "m4a", "ogg", "flac"],
)

if uploaded is not None:
    st.audio(uploaded)

ready = uploaded is not None and scene_plan is not None
if uploaded is not None and scene_plan is None:
    st.info("Davom etish uchun sahna JSON faylini yuklang yoki kodini kiriting.")

if ready and st.button("🚀 Video yaratish", type="primary", use_container_width=True):
    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_dir = Path(tmp_str)
        safe_name = re.sub(r"[^\w.-]+", "_", uploaded.name)
        audio_path = tmp_dir / safe_name
        audio_path.write_bytes(uploaded.getbuffer())

        out_mp4 = tmp_dir / f"{audio_path.stem}_tayyor.mp4"
        log_box = st.empty()
        logs = []

        def on_progress(msg: str):
            logs.append(msg)
            log_box.info("\n\n".join(logs))

        try:
            with st.spinner("Video tayyorlanmoqda, biroz kuting..."):
                final_mp4, json_path, spec = process_audio(
                    audio_path=audio_path,
                    work_dir=tmp_dir / "work",
                    out_mp4=out_mp4,
                    sfx_volume=sfx_percent / 100.0,
                    crf=crf,
                    add_outro=add_outro,
                    progress_cb=on_progress,
                    scene_plan=scene_plan,
                )
        except (RuntimeError, ValueError) as exc:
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

        with st.expander("Ishlatilgan ssenariy (sahnalar.json)"):
            st.code(json.dumps(spec, ensure_ascii=False, indent=2), language="json")

        # Video baytlarini va ssenariyni xotiradan bo'shatish
        del video_bytes, spec, final_mp4
        gc.collect()
