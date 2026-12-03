import gc
import json
import re
import tempfile
from pathlib import Path

import streamlit as st

from auto_doska import collect_groq_keys, parse_scene_plan, process_audio

st.set_page_config(
    page_title="Doskada Qahramon — Audio dan Video",
    page_icon="🎬",
    layout="centered",
)

st.title("🎬 Doskada Qahramon — Audio dan Video")
st.caption("Audio faylni yuklang — Groq Whisper + Llama 3.3 orqali 9:16 formatda boʻr animatsiyali dars videosi tayyorlanadi.")

secret_keys = []
try:
    secret_keys = collect_groq_keys(extra_dict=st.secrets)
except Exception:
    secret_keys = collect_groq_keys()

with st.sidebar:
    st.header("Sozlamalar")
    if secret_keys:
        st.success(f"Secrets / Env dan {len(secret_keys)} ta Groq API kaliti topildi (avto-rotatsiya yoqilgan).")
    groq_input = st.text_area(
        "Qoʻshimcha Groq API kalit(lar)i (ixtiyoriy)",
        value="",
        height=80,
        placeholder="gsk_...\ngsk_...",
        help="Secrets da GROQ_API_1 .. GROQ_API_10 shaklida saqlashingiz yoki bu yerga har qatorga bittadan yozishingiz mumkin.",
    )
    lang_label = st.radio("Audio tili", ["O'zbek (uz)", "English (en)"], index=0, horizontal=True,
                          help="Til qat'iy belgilanadi, avto-aniqlash ishlatilmaydi.")
    language = "en" if lang_label.startswith("English") else "uz"
    use_groq_llm = st.checkbox("Groq AI bilan doska matn/ikonka bezash", value=True)
    sfx_percent = st.slider("Doska va boʻr tovushi (%)", min_value=0, max_value=100, value=10, step=5)
    crf = st.slider("Video siqish (CRF)", min_value=20, max_value=30, value=26, help="Kichik raqam = yuqori sifat va kattaroq fayl.")
    add_outro = st.checkbox("@SHodlikai avatari va 5s outro qoʻshish", value=True)

all_keys = collect_groq_keys(groq_input, extra_dict=st.secrets if secret_keys else None)

plan_file = st.file_uploader(
    "Sahna fayli (ixtiyoriy: .json yoki .py) — bo'lsa, Whisper va LLM o'tkazib yuboriladi",
    type=["json", "py", "txt"],
)

uploaded = st.file_uploader(
    "Audio fayl yuklang (.wav, .mp3, .m4a, .ogg, .flac)",
    type=["wav", "mp3", "m4a", "ogg", "flac"],
)

script_text = st.text_area(
    "Dars matni (ixtiyoriy)",
    value="",
    height=160,
    placeholder="Audioda aytilayotgan matnni shu yerga qo'ying. Bo'sh qoldirsangiz, matn audiodan avtomatik olinadi.",
    help="Matn berilsa, ekrandagi so'zlar faqat shu matndan olinadi va audio vaqtlariga moslanadi.",
)

if uploaded is not None:
    st.audio(uploaded)
    if not all_keys:
        st.warning("Groq API kaliti topilmadi. Chap panelga kiriting yoki Streamlit Secrets (TOML) ga `GROQ_API_1 = \"gsk_...\"` qoʻshing.")
    elif st.button("🚀 Video yaratish", type="primary", use_container_width=True):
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
                scene_plan = parse_scene_plan(plan_file.getvalue().decode("utf-8")) if plan_file is not None else None
                with st.spinner("Video tayyorlanmoqda, biroz kuting..."):
                    final_mp4, json_path, spec = process_audio(
                        audio_path=audio_path,
                        work_dir=tmp_dir / "work",
                        out_mp4=out_mp4,
                        sfx_volume=sfx_percent / 100.0,
                        crf=crf,
                        add_outro=add_outro,
                        groq_api_keys=all_keys,
                        use_groq_llm=use_groq_llm,
                        progress_cb=on_progress,
                        language=language,
                        script_text=script_text.strip() or None,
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

            with st.expander("Yaratilgan ssenariy (sahnalar.json)"):
                st.code(json.dumps(spec, ensure_ascii=False, indent=2), language="json")

            # Video baytlarini va ssenariyni xotiradan bo'shatish (keyingi ishga xalaqit bermasin)
            del video_bytes, spec, final_mp4
            gc.collect()
