"""📺 Video + subtitr doska: istalgan videoni yuqorida qoldirib, pastga doskada karaoke subtitr qo'shadi.

Oqim: 1) video yuklash  2) subtitr (avto: Whisper + o'zbekcha tarjima, yoki JSON/SRT)  3) dizayn va ko'rish  4) render.
Render va subtitr mantiqi: doskada-qahramon/scripts/split_doskada.py va split_subs.py.
"""
from __future__ import annotations

import base64
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import social_caption as sc
import split_subs as ss

_SCRIPTS = Path(__file__).resolve().parent / "doskada-qahramon" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
import split_doskada as sd  # noqa: E402

KEY = "split_studio"
_PICKER = components.declare_component("crop_picker", path=str(Path(__file__).resolve().parent / "crop_picker"))
RATIOS = {"Erkin": None, "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5), "16:9": (16, 9), "3:4": (3, 4)}
SIZES = {"720x1280 — tez": "720x1280", "1080x1920 — Full HD": "1080x1920"}
STYLES = {"Aniq (Inter)": "sans", "Qo'lyozma (doska)": "chalk"}
FITS = {
    "Xira fon bilan (balandlik aniq)": "blur",
    "Sig'dirish (tor ramka)": "fit",
    "To'ldirish (chetlari kesiladi)": "cover",
}
VIDEO_TYPES = ["mp4", "mov", "m4v", "webm", "mkv"]

CSS = """
<style>
.sp-hero{padding:18px 22px;border-radius:18px;margin:4px 0 14px;
 background:linear-gradient(135deg,#143325 0%,#1d4a35 55%,#26573f 100%);border:1px solid rgba(182,255,110,.28)}
.sp-hero h2{margin:0 0 4px;font-size:1.35rem;color:#f4f7f1}
.sp-hero p{margin:0;color:#b6dcc8;font-size:.93rem}
.sp-chip{display:inline-block;padding:3px 11px;margin:0 6px 6px 0;border-radius:999px;font-size:.8rem;
 background:rgba(182,255,110,.12);border:1px solid rgba(182,255,110,.35);color:#d7ffb0}
</style>
"""


def _state() -> dict:
    if KEY not in st.session_state:
        st.session_state[KEY] = {
            "work": None, "video": None, "sig": None, "info": None, "name": "",
            "base": [], "cur": [], "ver": 0, "rend": None, "rend_sig": None, "result": None,
            "crop": None, "crop_rev": 0, "crop_ratio": "Erkin", "src_t": None,
        }
    return st.session_state[KEY]


def _fmt_time(sec: float) -> str:
    m, s = divmod(int(round(sec)), 60)
    return f"{m}:{s:02d}"


def _reset_work(s: dict) -> Path:
    if s["work"]:
        shutil.rmtree(s["work"], ignore_errors=True)
    s["work"] = tempfile.mkdtemp(prefix="split_")
    return Path(s["work"])


def _load_video(upload, s: dict) -> None:
    sig = (upload.name, upload.size)
    if s["sig"] == sig and s["video"] and Path(s["video"]).exists():
        return
    work = _reset_work(s)
    ext = Path(upload.name).suffix.lower() or ".mp4"
    dst = work / f"input{ext}"
    dst.write_bytes(upload.getvalue())
    try:
        info = sd.ffprobe_info(str(dst))
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(work, ignore_errors=True)
        s["work"] = None
        st.error(f"Videoni o'qib bo'lmadi: {exc}")
        st.stop()
    s.update(sig=sig, video=str(dst), info=info, name=Path(upload.name).stem, base=[], cur=[],
             ver=s["ver"] + 1, rend=None, rend_sig=None, result=None,
             crop=None, crop_rev=s["crop_rev"] + 1, crop_ratio="Erkin", src_t=None)
    st.session_state["sp_cratio"] = "Erkin"
    for k in ("sp_ptitle", "sp_pbody"):
        st.session_state.pop(k, None)


# ───────────────────────────── 1-qadam: subtitrlar ─────────────────────────────

def _design_params() -> dict:
    ss_ = st.session_state
    return {
        "size": SIZES.get(ss_.get("sp_size", "720x1280 — tez"), "720x1280"),
        "style": STYLES.get(ss_.get("sp_style", "Aniq (Inter)"), "sans"),
        "fscale": float(ss_.get("sp_fscale", 1.0)),
    }


def _apply_items(s: dict, items: list) -> None:
    s["base"] = items
    s["cur"] = items
    s["ver"] += 1
    s["rend"] = s["rend_sig"] = None
    s["result"] = None


def _translate(items: list, method: str, keys: list, lang: str, gloss: bool, progress) -> None:
    """Tanlangan usul bilan items ichidagi uz/gloss ni to'ldiradi (joyida)."""
    if method == "groq":
        if not keys:
            raise ss.SubtitleError("Groq kaliti yo'q: yon paneldan kiriting yoki «Bepul» usulni tanlang.")
        ss.translate_items(items, keys, lang, gloss, progress=progress)
    else:
        ss.translate_items_free(items, lang, gloss, progress=progress)


def _tab_subs(s: dict, all_keys: list) -> None:
    has_keys = bool(all_keys)
    c1, c2, c3 = st.columns([1, 1.2, 1.4])
    lang = c1.selectbox("Videodagi til", list(ss.LANGS), format_func=lambda k: ss.LANGS[k], key="sp_lang")
    engine_lbl = c2.radio(
        "Nutqni matnga o'girish",
        ["Groq (tez, kalit kerak)", "Lokal Whisper (kalitsiz, sekinroq)"],
        index=0 if has_keys else 1, key="sp_engine",
    )
    engine = "groq" if engine_lbl.startswith("Groq") else "local"
    translate = c3.checkbox("O'zbekchaga tarjima", value=lang != "uz", key="sp_translate",
                            disabled=(lang == "uz"), help="Tarjima jadvalda tahrirlanadi.")
    tmethod_lbl = c3.radio("Tarjima usuli", ["Groq AI (sifatli, kalit kerak)", "Bepul (Google, kalitsiz)"],
                           index=0 if has_keys else 1, key="sp_tmethod", disabled=not translate or lang == "uz")
    tmethod = "groq" if tmethod_lbl.startswith("Groq") else "free"
    gloss = c3.checkbox("Muhim so'zlar ma'nosi (gloss)", value=True, key="sp_gloss_gen", disabled=not translate)
    local_model = "base"
    if engine == "local":
        local_model = st.selectbox("Whisper modeli", ["tiny", "base", "small"], index=1, key="sp_local_model",
                                   help="Katta model aniqroq, lekin sekinroq. Birinchi marta internetdan yuklanadi.")
    if engine == "groq" and not has_keys:
        st.warning("Groq kaliti yo'q: yon paneldagi maydonga kiriting yoki Secrets'ga qo'shing.")

    if st.button("🎙️ Avto-subtitr yaratish", type="primary", use_container_width=True, key="sp_auto"):
        bar = st.progress(0.0, text="Boshlanmoqda...")

        def cb(frac, msg):
            bar.progress(frac, text=msg)

        try:
            work = Path(s["work"])
            raw = ss.transcribe_video(s["video"], float(s["info"]["duration"]), work / "audio", all_keys, lang,
                                      engine, local_model, lambda f, m: cb(f * 0.6, m))
            d = _design_params()
            font, max_w = sd.display_metrics(d["size"], d["style"], d["fscale"])
            items = ss.split_items_for_display(raw, font, max_w)
            if translate and lang != "uz":
                try:
                    _translate(items, tmethod, all_keys, lang, gloss, lambda f, m: cb(0.6 + f * 0.4, m))
                except ss.SubtitleError as exc:
                    st.warning(f"Tarjima bajarilmadi, matn saqlandi: {exc}")
            _apply_items(s, items)
            bar.progress(1.0, text=f"Tayyor: {len(items)} ta qator")
        except ss.SubtitleError as exc:
            bar.empty()
            st.error(str(exc))
        except Exception as exc:  # noqa: BLE001
            bar.empty()
            st.error(f"Kutilmagan xato: {type(exc).__name__}: {exc}")

    with st.expander("📂 Tayyor subtitr yuklash (JSON yoki SRT)"):
        up = st.file_uploader("subs.json yoki .srt", type=["json", "srt"], key=f"sp_subs_up_{s['ver']}")
        if up is not None and st.button("Yuklash", key="sp_subs_load"):
            try:
                text = up.getvalue().decode("utf-8-sig")
                items = ss.parse_srt(text) if up.name.lower().endswith(".srt") else ss.items_from_json(json.loads(text))
                if not items:
                    raise ss.SubtitleError("Faylda subtitr topilmadi.")
                _apply_items(s, items)
                st.rerun()
            except (ss.SubtitleError, ValueError) as exc:
                st.error(f"Faylni o'qib bo'lmadi: {exc}")

    if not s["base"]:
        st.info("Subtitrlar hali yo'q. «Avto-subtitr» tugmasini bosing, fayl yuklang yoki jadvalga qator qo'shing.")
        with st.expander("➕ Bo'sh jadval yaratish"):
            if st.button("Bitta qator bilan boshlash", key="sp_blank"):
                _apply_items(s, [{"start": 0.0, "end": min(3.0, float(s["info"]["duration"])), "en": "Hello!",
                                  "uz": "Salom!", "gloss": {}}])
                st.rerun()
        s["cur"] = []
        return

    st.caption("Jadvalda matn, vaqt va tarjimani tahrirlang. Qator qo'shish: pastdagi bo'sh qator. "
               "So'z ma'nolari: `put=solmoq; oil=yog'`.")
    edited = st.data_editor(
        ss.rows_from_items(s["base"]), num_rows="dynamic", use_container_width=True, hide_index=True,
        key=f"sp_table_{s['ver']}", height=min(520, 60 + 36 * max(4, len(s["base"]))),
        column_config={
            "id": None,
            "start": st.column_config.NumberColumn("Boshi (s)", min_value=0.0, step=0.05, format="%.2f", width="small"),
            "end": st.column_config.NumberColumn("Oxiri (s)", min_value=0.0, step=0.05, format="%.2f", width="small"),
            "en": st.column_config.TextColumn("Matn", width="large"),
            "uz": st.column_config.TextColumn("O'zbekcha tarjima", width="large"),
            "gloss": st.column_config.TextColumn("So'z ma'nolari", width="medium"),
        },
    )
    records = edited.to_dict("records") if hasattr(edited, "to_dict") else list(edited)
    s["cur"] = ss.items_from_rows(records, s["base"])
    n_missing = sum(1 for it in s["cur"] if not it["uz"])
    bits = [f"{len(s['cur'])} ta qator"]
    if n_missing and lang != "uz":
        bits.append(f"{n_missing} tasida tarjima yo'q")
    st.caption(" · ".join(bits))
    if lang != "uz" and st.button("🌐 Tarjimani yangidan yaratish (jadvaldagi hamma qator)", key="sp_retr",
                                  use_container_width=True):
        bar = st.progress(0.0, text="Tarjima...")
        try:
            items = [dict(it) for it in s["cur"]]
            _translate(items, tmethod, all_keys, lang, gloss, lambda f, m: bar.progress(f, text=m))
            _apply_items(s, items)
            st.rerun()
        except ss.SubtitleError as exc:
            bar.empty()
            st.error(str(exc))
    d1, d2 = st.columns(2)
    d1.download_button("⬇️ subs.json", ss.dump_json(s["cur"], s["name"]).encode("utf-8"),
                       file_name=f"{s['name']}_subs.json", mime="application/json", use_container_width=True)
    d2.download_button("⬇️ .srt", ss.to_srt(s["cur"]).encode("utf-8"), file_name=f"{s['name']}.srt",
                       mime="application/x-subrip", use_container_width=True)


# ───────────────────────────── 2-qadam: dizayn va ko'rish ─────────────────────────────

def _design_controls() -> dict:
    c1, c2 = st.columns(2)
    size_lbl = c1.selectbox("Chiqish o'lchami", list(SIZES), key="sp_size")
    style_lbl = c2.selectbox("Shrift uslubi", list(STYLES), key="sp_style")
    fscale = st.slider("Matn kattaligi", 0.8, 1.4, 1.0, 0.05, key="sp_fscale")
    c3, c4 = st.columns(2)
    wframe = c3.slider("Video ekranning necha foizini egallasin", 15, 75, 40, 1, key="sp_wframe",
                       help="Video oynasi balandligi (ekran balandligiga nisbatan). Kichik = pastda subtitrga "
                            "ko'proq joy; katta = video yirik. 75% dan oshsa subtitr sig'maydi.")
    fit_lbl = c4.selectbox("Videoni joylash", list(FITS), key="sp_fit")
    if FITS[fit_lbl] == "fit":
        st.caption("«Sig'dirish» rejimida oyna videoning o'zidan katta bo'lmaydi: 16:9 video eni to'lgach "
                   "kattalashmaydi. Kattaroq oyna uchun «Xira fon» yoki «To'ldirish»ni tanlang.")
    c5, c6, c7 = st.columns(3)
    gloss = c5.checkbox("So'z ma'nolari", value=True, key="sp_gloss")
    avatar = c6.checkbox("Avatar belgisi", value=True, key="sp_avatar")
    fps = c7.selectbox("FPS", [30, 24], key="sp_fps")
    with st.expander("🎬 Intro va outro", expanded=False):
        i1, i2 = st.columns(2)
        intro = i1.slider("Intro (s)", 0.0, 4.0, 2.2, 0.1, key="sp_intro")
        outro = i2.slider("Outro (s)", 0.0, 8.0, 4.5, 0.5, key="sp_outro")
        title = st.text_input("Intro sarlavhasi", "Ingliz tilini o‘rganamiz!", key="sp_title")
        sub = st.text_input("Intro izohi", "Video + oʻzbekcha karaoke subtitrlar", key="sp_sub")
        handle = st.text_input("Outro'dagi kanal nomi", "@SHodlikai", key="sp_handle")
    return {
        "size": SIZES[size_lbl], "style": STYLES[style_lbl], "fscale": fscale, "wframe": wframe / 100.0,
        "fit": FITS[fit_lbl], "gloss": gloss, "avatar": avatar, "fps": int(fps), "intro": float(intro),
        "outro": float(outro), "title": title, "sub": sub, "handle": handle.strip() or "@SHodlikai",
    }


def _ratio_box(ratio, sw: int, sh: int, base):
    """Joriy ramka markazida, nisbatga mos eng katta ramka (ulushlarda)."""
    bx, by, bw, bh = base or (0.0, 0.0, 1.0, 1.0)
    a, b = ratio
    k = (a / b) * (sh / sw)  # fw / fh
    w, h = (bh * k, bh) if bh * k <= bw else (bw, bw / k)
    return (bx + (bw - w) / 2, by + (bh - h) / 2, w, h)


def _crop_stage(s: dict) -> None:
    """Manba kadrda surib/o'lchamini o'zgartirib kesiladigan qismni belgilash."""
    info = s["info"]
    sw, sh = int(info["width"]), int(info["height"])
    c1, c2 = st.columns([1, 1])
    ratio_lbl = c1.selectbox("Nisbat", list(RATIOS), key="sp_cratio", help="Erkin = istalgan shakl; qolganlarida nisbat saqlanadi.")
    if c2.button("↺ To'liq kadr", key="sp_creset", use_container_width=True):
        s["crop"], s["crop_rev"] = None, s["crop_rev"] + 1
        st.rerun()
    if ratio_lbl != s["crop_ratio"]:
        s["crop_ratio"] = ratio_lbl
        if RATIOS[ratio_lbl]:
            s["crop"] = _ratio_box(RATIOS[ratio_lbl], sw, sh, s["crop"])
        s["crop_rev"] += 1
        st.rerun()
    dur = float(info["duration"])
    t = st.slider("Manba kadr vaqti (s)", 0.0, max(0.2, dur), min(dur, 1.0), 0.1, key="sp_srct")
    if s.get("src_t") != (s["video"], round(t, 1)):
        try:
            frame = sd.source_frame(s["video"], t)
            frame.thumbnail((960, 960))
            buf = io.BytesIO()
            frame.save(buf, "JPEG", quality=82)
            s["src_img"] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
            s["src_t"] = (s["video"], round(t, 1))
        except Exception as exc:  # noqa: BLE001
            st.error(f"Manba kadrni o'qib bo'lmadi: {exc}")
            return
    ratio = RATIOS[ratio_lbl]
    k = (ratio[0] / ratio[1]) * (sh / sw) if ratio else 0
    box = list(s["crop"]) if s["crop"] else [0.0, 0.0, 1.0, 1.0]
    val = _PICKER(img=s["src_img"], box=box, ratio=k, rev=s["crop_rev"], sw=sw, sh=sh, key="sp_picker", default=None)
    if isinstance(val, dict) and val.get("rev") == s["crop_rev"]:
        new = (float(val["x"]), float(val["y"]), float(val["w"]), float(val["h"]))
        full = new[0] < 0.003 and new[1] < 0.003 and new[2] > 0.994 and new[3] > 0.994
        new = None if full else new
        if new != s["crop"]:
            s["crop"] = new
    x, y, w, h = sd.crop_box(sw, sh, s["crop"])
    st.caption(f"Kesiladi: **{w}×{h} px** (nisbat {w / h:.2f}). Ramkani suring, burchaklardan tortib o'lchamini o'zgartiring. "
               "Natijani «Asosiy» kadrda ko'rasiz.")


def _get_renderer(s: dict, p: dict):
    sig = json.dumps([s["video"], s["cur"], {k: p[k] for k in
                      ("size", "style", "fscale", "wframe", "fit", "gloss", "avatar", "title", "sub", "handle", "crop")}],
                     sort_keys=True, ensure_ascii=False, default=str)
    if s["rend"] is not None and s["rend_sig"] == sig:
        return s["rend"], s["info"]
    segs = sd.segments_from_items(s["cur"])
    if not segs:
        return None, None
    rend, info = sd.prepare(s["video"], segs, p["size"], p["style"], p["gloss"], p["avatar"], 34, p["wframe"],
                            p["fit"], p["fscale"], p["title"], p["sub"], p["handle"], p.get("crop"))
    s["rend"], s["rend_sig"] = rend, sig
    return rend, info


def _tab_design(s: dict) -> dict:
    left, right = st.columns([1, 1.05], gap="large")
    with left:
        p = _design_controls()
    with right:
        phase_lbl = st.radio("Kadr", ["Asosiy", "Intro", "Outro", "✂️ Kesish"], horizontal=True, key="sp_phase",
                             label_visibility="collapsed")
        if phase_lbl.startswith("✂️"):
            _crop_stage(s)
        elif not s["cur"]:
            st.info("Ko'rish uchun avval «Subtitrlar» bo'limida kamida bitta qator kiriting.")
        else:
            dur = float(s["info"]["duration"])
            t = 0.0
            if phase_lbl == "Asosiy":
                first = float(s["cur"][0]["start"])
                t = st.slider("Vaqt (s)", 0.0, max(0.2, dur), min(dur, first + 0.5), 0.1, key="sp_t")
            p["crop"] = s["crop"]
            try:
                rend, info = _get_renderer(s, p)
                if rend is None:
                    st.info("Yaroqli subtitr qatori yo'q.")
                else:
                    img = sd.render_preview(s["video"], rend, t,
                                            {"Asosiy": "main", "Intro": "intro", "Outro": "outro"}[phase_lbl])
                    st.image(img, use_container_width=True)
            except Exception as exc:  # noqa: BLE001
                st.error(f"Ko'rishda xato: {type(exc).__name__}: {exc}")
    p["crop"] = s["crop"]
    return p


# ───────────────────────────── 3-qadam: render ─────────────────────────────

def _tab_render(s: dict, p: dict, crf: int, all_keys: list) -> None:
    if not s["cur"]:
        st.info("Render uchun subtitr kerak.")
        return
    dur = float(s["info"]["duration"])
    total = p["intro"] + dur + p["outro"]
    w, h = sd.parse_size(p["size"])
    st.markdown(
        f"<span class='sp-chip'>{w}×{h}</span><span class='sp-chip'>{p['fps']} fps</span>"
        f"<span class='sp-chip'>jami ≈ {_fmt_time(total)}</span><span class='sp-chip'>{len(s['cur'])} qator</span>"
        f"<span class='sp-chip'>CRF {crf}</span>", unsafe_allow_html=True)
    if dur > 600:
        st.warning("Video 10 daqiqadan uzun: render bir necha daqiqa olishi mumkin, sahifani yopmang.")
    brand = st.checkbox("🏷️ Oxirida @SHodlik_SHorts logo-introsini ham qo'shish", value=False, key="sp_brand",
                        help="Burchakda aylanuvchi logo belgisi. Render vaqti ikki barobar ortadi.")
    if st.button("🎬 Videoni render qilish", type="primary", use_container_width=True, key="sp_render"):
        bar = st.progress(0.0, text="Tayyorlanmoqda...")
        try:
            rend, info = _get_renderer(s, p)
            out = Path(s["work"]) / "natija.mp4"
            sd.render_video(s["video"], rend, info, str(out), p["fps"], p["intro"], p["outro"], crf, "fast",
                            lambda f, m: bar.progress(min(1.0, f * (0.6 if brand else 1.0)), text=m))
            final = out
            if brand:
                import shodlik_intro

                bar.progress(0.65, text="Logo-intro qo'shilmoqda...")
                final = Path(s["work"]) / "natija_logo.mp4"
                shodlik_intro.apply_intro_to_video(str(out), str(final))
            data = final.read_bytes()
            s["result"] = {"data": data, "name": f"{s['name']}_doska.mp4"}
            bar.progress(1.0, text="Post matni yozilmoqda...")
            _make_post(s, all_keys)
            bar.progress(1.0, text="Tayyor")
        except Exception as exc:  # noqa: BLE001
            bar.empty()
            st.error(f"Render xatosi: {type(exc).__name__}: {exc}")
    res = s.get("result")
    if res:
        st.video(res["data"])
        st.download_button(f"⬇️ MP4 yuklab olish ({len(res['data']) / 1e6:.1f} MB)", res["data"],
                           file_name=res["name"], mime="video/mp4", type="primary", use_container_width=True,
                           key="sp_dl")
        _post_box(s, all_keys)


# ───────────────────────────── Instagram post matni ─────────────────────────────

def _make_post(s: dict, keys: list) -> None:
    """Video mazmunidan sarlavha + matn yozadi va maydonlarga joylaydi (tahrirlarni almashtiradi)."""
    res = sc.generate_caption(s["cur"], keys)
    st.session_state["sp_ptitle"] = res["title"]
    st.session_state["sp_pbody"] = res["body"]
    st.session_state.setdefault("sp_ptags", sc.DEFAULT_HASHTAGS)
    s["post_src"] = res["source"]


def _copy_buttons(text_all: str, text_body: str, tags: str) -> None:
    def js(x: str) -> str:
        return json.dumps(x, ensure_ascii=False).replace("</", "<\\/")

    html = """
<style>
 body{margin:0;font-family:Inter,system-ui,sans-serif}
 .row{display:flex;gap:8px;flex-wrap:wrap}
 button{cursor:pointer;border:0;border-radius:10px;padding:12px 16px;font-size:15px;font-weight:600;flex:1 1 140px}
 .main{background:#f7ce12;color:#1b1b1b;flex:2 1 240px;font-size:16px}
 .sec{background:#2a3b33;color:#e8f1ec;border:1px solid #3d5448}
 button:active{transform:scale(.98)}
</style>
<div class="row">
 <button class="main" id="a">📋 Hammasini nusxalash</button>
 <button class="sec" id="b">📝 Faqat matn</button>
 <button class="sec" id="c">#️⃣ Faqat hashteglar</button>
</div>
<script>
const T={a:__ALL__,b:__BODY__,c:__TAGS__};
function cp(t){
  if(navigator.clipboard&&window.isSecureContext){return navigator.clipboard.writeText(t).catch(()=>fb(t));}
  return Promise.resolve(fb(t));
}
function fb(t){const x=document.createElement('textarea');x.value=t;x.style.position='fixed';x.style.opacity='0';
  document.body.appendChild(x);x.focus();x.select();let ok=false;try{ok=document.execCommand('copy');}catch(e){}
  document.body.removeChild(x);if(!ok)throw new Error('copy');}
for(const id of ['a','b','c']){const el=document.getElementById(id);const orig=el.textContent;
  el.onclick=async()=>{try{await cp(T[id]);el.textContent='✅ Nusxalandi';}catch(e){el.textContent='❌ Nusxa olinmadi';}
    setTimeout(()=>el.textContent=orig,1600);};}
</script>
""".replace("__ALL__", js(text_all)).replace("__BODY__", js(text_body)).replace("__TAGS__", js(tags))
    components.html(html, height=64)


def _post_box(s: dict, keys: list) -> None:
    st.markdown("#### 📲 Instagram uchun post")
    if "sp_ptitle" not in st.session_state:
        _make_post(s, keys)
    src = s.get("post_src")
    st.caption("Matn video mazmunidan Groq bilan yozildi. Tahrirlashingiz mumkin." if src == "groq" else
               "Groq kaliti yo'q yoki javob bermadi: oddiy shablon matn qo'yildi. Tahrirlang yoki «Qayta yozish»ni bosing.")
    title = st.text_input("Sarlavha", key="sp_ptitle")
    body = st.text_area("Post matni", key="sp_pbody", height=230)
    st.text_area("Hashteglar", key="sp_ptags", height=110,
                 help="Bo'sh joy bilan ajratilgan. Takrorlar va qator tashlashlar nusxalashda tozalanadi.")
    tags = sc.normalize_hashtags(st.session_state.get("sp_ptags", ""))
    full = sc.build_post(title, body, tags)
    _copy_buttons(full, sc.build_post("", body, ""), tags)
    n = len(full)
    st.caption(f"Jami {n} belgi, {len(tags.split())} ta hashteg." + (" ⚠️ Instagram chegarasi 2200 belgi." if n > sc.MAX_CAPTION else ""))

    def _regen() -> None:
        _make_post(s, keys)

    c1, c2 = st.columns(2)
    c1.button("🔄 Qayta yozish", on_click=_regen, use_container_width=True, key="sp_regen")
    c2.button("↺ Hashteglarni asl holiga", use_container_width=True, key="sp_tagreset",
              on_click=lambda: st.session_state.__setitem__("sp_ptags", sc.DEFAULT_HASHTAGS))
    with st.expander("Ko'rinishi (preview)"):
        st.code(full, language=None)


# ───────────────────────────── kirish nuqtasi ─────────────────────────────

def render(all_keys: list, crf: int = 25) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        "<div class='sp-hero'><h2>📺 Video + subtitr doska</h2>"
        "<p>Istalgan videoni yuklang: yuqorida video, pastda doskada karaoke subtitr va o'zbekcha tarjima. "
        "Intro va obuna outrosi bilan.</p></div>", unsafe_allow_html=True)
    s = _state()
    up = st.file_uploader("1 · Videoni yuklang", type=VIDEO_TYPES, key="sp_upload")
    if up is None:
        st.info("MP4, MOV, M4V, WEBM yoki MKV yuklang (200 MB gacha).")
        return
    _load_video(up, s)
    info = s["info"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Davomiyligi", _fmt_time(info["duration"]))
    m2.metric("O'lchami", f"{info['width']}×{info['height']}")
    m3.metric("Ovoz", "bor" if info["has_audio"] else "yo'q")
    m4.metric("Hajmi", f"{up.size / 1e6:.1f} MB")
    t1, t2, t3 = st.tabs(["2 · Subtitrlar", "3 · Dizayn va ko'rish", "4 · Render"])
    with t1:
        _tab_subs(s, all_keys)
    with t2:
        p = _tab_design(s)
    with t3:
        _tab_render(s, p, crf, all_keys)
