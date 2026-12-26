import base64
import gc
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import blobstore
import handoff
import shodlik_intro
from auto_doska import (
    apply_audio_settings,
    apply_edl,
    collect_groq_keys,
    map_plan_to_out,
    parse_scene_plan,
    process_audio,
    read_audio_settings,
    read_edl,
)

st.set_page_config(
    page_title="Doskada Qahramon — Audio dan Video",
    page_icon="🎬",
    layout="wide",
)

# Tahrir oynasi: editor/ papkasidagi HTML/JS/CSS Streamlit komponenti sifatida ishlaydi
doska_editor = components.declare_component("doska_editor", path=str(Path(__file__).resolve().parent / "editor"))


def _data_url(data: bytes, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def embedded_editor(res):
    """Render natijasini Streamlit ichidagi tahrir oynasida ochadi.
    "Streamlit'ga qaytarish" bosilganda sozlamalar shu yerda qabul qilinadi."""
    st.caption("Tahrir oynasi Streamlit ichida ochiladi. Tahrirdan so'ng \"↩ Streamlit'ga qaytarish\" bosing.")
    value = doska_editor(
        plan=handoff.pack_plan(json.dumps({"scenes": res["plan"], "manifest": res.get("manifest")},
                                          ensure_ascii=False)),
        src=_data_url(res["video"], "video/mp4"),
        aud=_data_url(res["audio"], "audio/wav"),
        frame_height=960,
        key="doska_editor_" + str(res.get("id", "x")),
        default=None,
    )
    if value and value != st.session_state.get("_editor_last"):
        st.session_state["_editor_last"] = value
        st.session_state["pending_scene_code"] = json.dumps(value, ensure_ascii=False)
        st.session_state["returned_scene"] = json.dumps(value, ensure_ascii=False)
        st.session_state["returned_skip_file"] = scene_file.file_id if scene_file is not None else None
        st.session_state["return_audio"] = ("tahrir_audio.wav", res["audio"])
        st.session_state["handoff_msg"] = ("Tahrirlangan sozlamalar Streamlit'ga qaytdi. "
                                           "\"Rasmli\" yoki \"Rasmsiz video\" tugmasini bosing.")
        st.rerun()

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
incoming_aud = st.query_params.get("aud")
if incoming and st.session_state.get("_plan_token") != incoming:
    st.session_state["_plan_token"] = incoming
    st.session_state.pop("return_audio", None)
    try:
        incoming_text = handoff.unpack_plan(incoming)
        json.loads(incoming_text)
        st.session_state["scene_code"] = incoming_text
        st.session_state["mode"] = "🎬 Video yaratish"
        msg = "Tahrir sahifasidan ssenariy avtomatik yuklandi."
        if incoming_aud:
            # Tahrirlangan audio ham keldi: qayta render uchun fayl yuklash shart emas
            st.session_state["return_audio"] = ("tahrir_audio.wav", blobstore.fetch_bytes(incoming_aud))
            msg += " Tahrirlangan audio ham yuklandi."
        st.session_state["handoff_msg"] = msg + " \"Rasmli\" yoki \"Rasmsiz video\" tugmasini bosing."
    except Exception as exc:
        st.session_state["handoff_msg"] = f"Tahrir sahifasidan ssenariyni o'qib bo'lmadi: {exc}"
    st.query_params.clear()

if "pending_scene_code" in st.session_state:
    st.session_state["scene_code"] = st.session_state.pop("pending_scene_code")

mode = st.radio("Rejim", ["🎬 Video yaratish", "🛠️ Studio (render oldidan tahrir)", "📺 Video + subtitr doska"],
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

nvidia_secret = ""
try:
    nvidia_secret = str(st.secrets.get("NVIDIA_API_KEY", "") or "")
except Exception:
    nvidia_secret = ""
nvidia_secret = nvidia_secret or os.environ.get("NVIDIA_API_KEY", "")

with st.sidebar:
    st.header("Sozlamalar")
    if pixabay_key:
        st.success("Pixabay kaliti topildi: 'Rasmli video' tugmasi ishlaydi.")
    else:
        st.info("Pixabay kaliti yo'q (Secrets'ga PIXABAY_API_KEY qo'shing).")
    nvidia_key = ""
    if nvidia_secret:
        src = st.radio("Rasm manbasi", ["NVIDIA AI (sinov)", "Pixabay"], key="img_src")
        nvidia_key = nvidia_secret if src.startswith("NVIDIA") else ""
    else:
        st.caption("AI rasm uchun Secrets'ga NVIDIA_API_KEY qo'shing.")
    animate = st.checkbox("Rasm harakatlansin", value=True, key="img_anim")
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

if mode.startswith("📺"):
    import split_studio
    split_studio.render(all_keys=all_keys, crf=crf)
    st.stop()

if mode.startswith("🛠️"):
    import studio
    studio.render(all_keys=all_keys, pixabay_key=pixabay_key, sfx_percent=sfx_percent, crf=crf,
                  add_outro=add_outro, nvidia_key=nvidia_key, animate=animate)
    st.stop()

def render_plan_out(spec, render_plan, scene_plan):
    """Tahrir uchun sahna rejasi: render qilingan vaqtlar bo'yicha (audio bilan bir xil koordinatada)."""
    plan = spec.get("_plan") or render_plan or scene_plan
    return [dict(p) for p in plan] if plan else None


def _blob_token() -> str:
    """Vercel Blob tokeni: Streamlit Secrets yoki muhit o'zgaruvchisi."""
    try:
        token = str(st.secrets.get("BLOB_READ_WRITE_TOKEN", "") or "")
    except Exception:
        token = ""
    return token or os.environ.get("BLOB_READ_WRITE_TOKEN", "")


def intro_section():
    """Istalgan tayyor videoga @SHodlik_SHorts intro va burchak logosini qo'shish."""
    st.divider()
    st.subheader("🏷️ Logo va intro qo'shish (istalgan video)")
    st.caption("Tayyor videoni yuklang: boshida aylanuvchi logo chiqadi, keyin account nomi bilan burchakka joylashadi.")
    vid = st.file_uploader("Video (.mp4, .mov, .m4v)", type=["mp4", "mov", "m4v"], key="intro_in")
    c1, c2 = st.columns(2)
    handle = c1.text_input("Account / kanal nomi", value="@SHodlik_SHorts", key="intro_handle")
    corner = c2.selectbox("Burchak", ["top-left", "top-right"],
                          format_func=lambda c: "Chap yuqori" if c == "top-left" else "O'ng yuqori",
                          key="intro_corner")
    if vid is None:
        return
    if st.button("🏷️ Logo qo'shish", type="primary", use_container_width=True, key="intro_btn"):
        if not shutil.which("ffmpeg"):
            st.error("ffmpeg topilmadi: packages.txt da ffmpeg borligini tekshiring.")
            return
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_dir = Path(tmp_str)
            src_path = tmp_dir / f"in{Path(vid.name).suffix.lower() or '.mp4'}"
            src_path.write_bytes(vid.getbuffer())
            out_path = tmp_dir / "branded.mp4"
            try:
                with st.spinner("Logo qo'shilmoqda. Uzun video uchun bir necha daqiqa kerak bo'lishi mumkin..."):
                    shodlik_intro.apply_intro_to_video(
                        str(src_path), str(out_path),
                        handle=(handle or "").strip() or "@SHodlik_SHorts", corner=corner,
                    )
                st.session_state["branded"] = {
                    "src": vid.name,
                    "data": out_path.read_bytes(),
                    "name": f"{Path(vid.name).stem}_logo.mp4",
                }
            except Exception as exc:
                st.session_state.pop("branded", None)
                st.error(f"Logo qo'shib bo'lmadi: {exc}")
    branded = st.session_state.get("branded")
    if branded and branded.get("src") == vid.name:
        st.success("Logo qo'shildi.")
        st.video(branded["data"])
        st.download_button(
            label="⬇️ Logo qo'shilgan videoni yuklab olish (.mp4)",
            data=branded["data"],
            file_name=branded["name"],
            mime="video/mp4",
            use_container_width=True,
            key="dl_branded",
        )


def show_result(res):
    st.success(f"Video tayyor! ({res['scenes']} sahna, {res['duration']} s)")
    st.video(res["video"])
    st.download_button(
        label="⬇️ Tayyor videoni yuklab olish (.mp4)",
        data=res["video"],
        file_name=res["video_name"],
        mime="video/mp4",
        use_container_width=True,
        key="dl_video",
    )
    if not res.get("plan"):
        return
    st.divider()
    st.subheader("✏️ Videoni tahrirlash")
    embedded_editor(res)
    st.caption(
        "Tahrir oynasida: video ustidagi matnni bosib o'zgartiring; audioda bo'lak tanlab kesing, "
        "ovozini o'zgartiring yoki boshqa joyga ko'chiring. So'ng Streamlit'ga qaytarib qayta render qiling."
    )
    st.download_button(
        label="🎵 Tahrir uchun audio (qayta render uchun ham shu fayl kerak)",
        data=res["audio"],
        file_name=res["audio_name"],
        use_container_width=True,
        key="dl_audio",
    )
    payload = {"title": "", "scenes": res["plan"]}
    if res.get("manifest"):
        payload["manifest"] = res["manifest"]
    plan_json = json.dumps(payload, ensure_ascii=False)
    blob_token = _blob_token()
    if blob_token:
        if st.button("🎬 Versalda tahrirlash (video va audio Versalga yuboriladi)",
                     type="primary", use_container_width=True, key="send_editor"):
            if not res.get("blob"):
                with st.spinner("Video va audio Versalga yuklanmoqda..."):
                    try:
                        res["blob"] = {
                            "video": blobstore.upload_public(blob_token, "doskada/video.mp4",
                                                             res["video"], "video/mp4"),
                            "audio": blobstore.upload_public(blob_token, "doskada/tahrir_audio.wav",
                                                             res["audio"], "audio/wav"),
                        }
                    except Exception as exc:
                        st.error(f"Versalga yuklab bo'lmadi: {exc}")
        if res.get("blob"):
            href = handoff.editor_link(res["plan"], None, back=APP_URL, manifest=res.get("manifest"),
                                       src=res["blob"]["video"], aud=res["blob"]["audio"])
            if href:
                st.link_button("✏️ Tahrir oynasini ochish", href, use_container_width=True)
                st.caption("Havola bo'yicha kirgan har kim videoni tahrirlaydi. Tahrirdan so'ng "
                           "\"Streamlit'ga qaytarish\" bosilsa, shu sozlamalar bilan qayta render bo'ladi.")
            else:
                st.caption("Havola juda uzun: quyidagi JSON faylni tahrir sahifasida \"Yuklash\" orqali oching.")
    else:
        st.info("Videoni Versalga yuborish uchun Streamlit Secrets'ga BLOB_READ_WRITE_TOKEN qo'shing.")
        editor_href = handoff.editor_link(res["plan"], None, back=APP_URL, manifest=res.get("manifest"))
        if editor_href:
            st.link_button("✏️ Tahrir oynasini ochish (video ustida matn va audio)", editor_href,
                           use_container_width=True)
        else:
            st.caption("Tahrir havolasi juda uzun: quyidagi JSON faylni tahrir sahifasida \"Yuklash\" orqali oching.")
    st.download_button(
        label="📝 Ssenariy + video joylari (JSON, tahrir sahifasiga yuklash uchun)",
        data=plan_json.encode("utf-8"),
        file_name="sahna_reja.json",
        mime="application/json",
        use_container_width=True,
        key="dl_plan",
    )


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
    # Tahrir oynasidan qaytgan sozlamalar (EDL va boshqalar) keyingi renderda ustun turadi.
    # Shu paytda yuklangan sahna fayli ularni bekor qilmaydi; yangi fayl yuklansa u ishlatiladi.
    returned = st.session_state.get("returned_scene")
    file_is_stale = scene_file is not None and scene_file.file_id == st.session_state.get("returned_skip_file")
    if returned and (scene_file is None or file_is_stale):
        scene_text = returned
    elif scene_file is not None:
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
edl = None
if scene_plan is not None:
    try:
        edl = read_edl(scene_text)
    except ValueError as exc:
        st.error(str(exc))
if edl:
    st.info("Tahrir oynasidagi audio tahriri (kesish/ovoz/ko'chirish) qayta renderda qo'llanadi. "
            "Audio sifatida Streamlit'da yuklab olingan \"Tahrir uchun audio\" faylini yuklang.")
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

# Audio manbasi: yuklangan fayl yoki Versaldan qaytgan tahrirlangan audio
ready = uploaded is not None or "return_audio" in st.session_state
if uploaded is None and ready:
    st.info("Versaldan qaytgan tahrirlangan audio ishlatiladi. Boshqa audio yuklasangiz, u ishlatiladi.")
if uploaded is not None and scene_plan is None:
    if all_keys:
        st.info("JSON berilmadi: audio lokal Whisper (base) bilan tahlil qilinadi va ssenariy avtomatik yoziladi.")
    else:
        st.warning("JSON berilmagan. Ssenariyni AI yozishi uchun Groq API kalitini kiriting (chap panel); kalitsiz audio faqat matnga aylantiriladi.")

col_img, col_plain = st.columns(2)
with col_img:
    btn_img = st.button("🖼️ Rasmli video (3D)", type="primary",
                        use_container_width=True, disabled=not ready)
with col_plain:
    btn_plain = st.button("✏️ Rasmsiz video", use_container_width=True, disabled=not ready)

if ready and (btn_img or btn_plain):
    use_images = bool(btn_img)
    if use_images and not (pixabay_key or nvidia_key):
        st.error("Rasmli video uchun Pixabay kaliti kerak: Streamlit Secrets'ga PIXABAY_API_KEY qo'shing. "
                 "Hozircha 'Rasmsiz video' tugmasidan foydalaning.")
        st.stop()
    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_dir = Path(tmp_str)
        if uploaded is not None:
            src_name, src_bytes = uploaded.name, uploaded.getvalue()
        else:
            src_name, src_bytes = st.session_state["return_audio"]
        safe_name = re.sub(r"[^\w.-]+", "_", src_name)
        audio_path = tmp_dir / safe_name
        audio_path.write_bytes(src_bytes)
        render_audio, render_plan = audio_path, scene_plan

        out_mp4 = tmp_dir / f"{audio_path.stem}_tayyor.mp4"
        log_box = st.empty()
        logs = []

        def on_progress(msg: str):
            logs.append(msg)
            log_box.info("\n\n".join(logs))

        try:
            with st.spinner("Video tayyorlanmoqda, biroz kuting..."):
                if scene_plan is not None and edl:
                    # Tahrir oynasidan: audio EDL bo'yicha yig'iladi, sahna vaqtlari shu audioga moslanadi
                    render_audio = apply_edl(audio_path, edl, tmp_dir / "edl_audio.wav")
                    render_plan, _ = map_plan_to_out(scene_plan, edl)
                elif scene_plan is not None and audio_cfg:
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
                    nvidia_key=nvidia_key,
                    animate=animate,
                    images=use_images,
                )
        except (RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
            # Streamlit Cloud oddiy xato matnini yashiradi — aniq sababni shu yerda ko'rsatamiz
            st.error(str(exc))
            st.stop()

        # Natijani sessiyaga saqlaymiz: yuklab olish tugmalari bosilganda ham ko'rinib tursin
        mf = out_mp4.parent / f"{out_mp4.stem}_manifest.json"
        manifest_obj = None
        if mf.exists():
            try:
                manifest_obj = json.loads(mf.read_text(encoding="utf-8"))
            except ValueError:
                manifest_obj = None
        st.session_state.pop("returned_scene", None)
        st.session_state.pop("returned_skip_file", None)
        st.session_state["result"] = {
            "id": uuid.uuid4().hex,
            "video": final_mp4.read_bytes(),
            "video_name": final_mp4.name,
            "scenes": len(spec["scenes"]),
            "duration": spec["duration"],
            "plan": render_plan_out(spec, render_plan, scene_plan),
            "manifest": manifest_obj,
            "audio": Path(render_audio).read_bytes(),
            "audio_name": f"tahrir_audio{Path(render_audio).suffix or '.wav'}",
        }
        del spec, final_mp4
        gc.collect()


if st.session_state.get("result"):
    show_result(st.session_state["result"])

intro_section()
