# Doskada Qahramon — Streamlit

Audio fayldan avtomatik ravishda 9:16 formatda boʻr animatsiyali dars videosi yasaydigan Streamlit ilovasi.

## Bepul Groq API ulash va avto-rotatsiya (`GROQ_API_1` .. `GROQ_API_10`)
1. [console.groq.com](https://console.groq.com) dan bepul API kalit(lar) oling.
2. Streamlit Cloud da **App settings → Secrets** (TOML) boʻlimiga 1 tadan 10 tagacha kalit qoʻshishingiz mumkin — birortasi limitga urilsa, tizim avtomatik keyingisiga oʻtadi:
   ```toml
   GROQ_API_1 = "gsk_..."
   GROQ_API_2 = "gsk_..."
   # ... GROQ_API_10 gacha
   ```

## Streamlit Community Cloud ga ulash
1. Ushbu papkadagi barcha fayllarni GitHub repozitoriyangiz ildiziga yuklang.
2. [share.streamlit.io](https://share.streamlit.io) da **New app** → repozitoriy va branch ni tanlab, **Main file path** ga `app.py` kiriting va **Deploy** qiling.
