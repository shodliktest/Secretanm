# Doskada Qahramon — Streamlit

Audio va o'qituvchi sahna ssenariysi (JSON) asosida 9:16 formatda bo'r animatsiyali dars videosi yasaydigan Streamlit ilovasi.

## Qanday ishlaydi
1. **Sahna JSON** yuklanadi — har bir sahna: `start`, `end`, `title`, `blocks` (`text` va `color`).
2. **Audio** yuklanadi.
3. Dastur sahnalarni audio vaqtlariga qo'yadi, doska animatsiyasini render qiladi, ovozni ustiga qo'shadi va outro qo'shadi.

Ssenariy o'qituvchi tomonidan tayyorlanadi, shuning uchun ekrandagi har bir so'z tekshirilgan bo'ladi. Groq API bu rejimda **talab qilinmaydi**.

## Sahna fayli formati
```json
{
  "title": "Relative Clauses: 1-qism",
  "scenes": [
    {
      "start": 0.0,
      "end": 15.8,
      "title": "CLAUSES: 1-QISM",
      "blocks": [
        {"text": "Ergash gaplar va Relative Clauses", "color": "white"},
        {"text": "B1 dan C2 darajagacha", "color": "yellow"}
      ]
    }
  ]
}
```
- `start`/`end` — sekundda, audio vaqti. Sahnalar bir-biriga tutashishi kerak (keyingi sahna `start` = oldingi `end`).
- `title` — sahna sarlavhasi (katta matn). Kalit so'z sarlavhadan avtomatik tanlanadi.
- `blocks` — 1 dan 4 tagacha qator. `color`: `white`, `yellow`, `blue`, `cyan`, `green`, `red`.
- Namunalar: `examples/relative_clauses_sahna.json` va `examples/relative_clauses_sahna.py`.
- Python ro'yxati (`scenes_data = [...]`) ham qabul qilinadi, lekin kod bajarilmaydi.

## Ishga tushirish (Streamlit)
- `app.py` ni asosiy fayl sifatida tanlang.
- Sahna JSON va audioni yuklang, **Video yaratish** tugmasini bosing.

## CLI
```bash
python auto_doska.py dars.wav --plan examples/relative_clauses_sahna.json
```
Natija foydalanuvchi Desktop papkasiga `<nom>_tayyor.mp4` sifatida yoziladi.

## Ochiq narsalar
- Pose rasmlari (`doskada-qahramon/assets/poses`) hali ulanmagan. Ular `compose_qahramon.py` da alohida bosqich sifatida bor.
- Groq Whisper/LLM ilovadan olib tashlandi, lekin `auto_doska.py` da kod qolgan (CLI'da `--plan` bo'lmasa ishlatilishi mumkin).

## Papkalar
- `app.py` — Streamlit ilovasi
- `auto_doska.py` — ssenariy o'qish, vaqt moslash va render boshqaruvi
- `doskada-qahramon/` — render skriptlari, shriftlar va rasmlar
- `examples/` — namuna ssenariylar

## Rasmlar (Pixabay)
- Ikki tugma: **"Rasmli video (3D, Pixabay)"** va **"Rasmsiz video"**. Rasmli rejimda har sahnaga bitta 3D/multfilm uslubidagi rasm chiqadi (sahna matni ostida; auto rejimda yuqoridagi shakl o'rniga).
- Rasm nomi: Groq o'qituvchi rejasi yozgan `image` (ingliz tilida), yoki JSON'dagi `"image": "apple"`, yoki sahna matnidagi kalit so'z (boy, car, book, shop...).
- Pixabay qidiruvi: avval `3d <so'z>` (illustratsiya), keyin `<so'z>` (illustratsiya), keyin foto. Rasmning chetidagi bir xil rangli fon shaffof qilinadi.
- Streamlit **Secrets**'ga `PIXABAY_API_KEY = "..."` qo'shing (bepul kalit: pixabay.com/api/docs). Kalit yo'q bo'lsa "Rasmli video" xabar beradi; "Rasmsiz video" ishlayveradi.
- Rasm topilmasa, auto rejimda shakl o'z joyida qoladi, boshqa sahnalarda rasm o'tkazib yuboriladi.

## Studio (render oldidan tahrir)
- Ilova tepasidagi **"🛠️ Studio"** rejimi: audioni tahlil qiling (yoki tayyor sahna JSON'ini yuklang), so'ng sahnalarni tahrirlang.
- Har sahnada: sarlavha, boshlanish/tugash vaqti, matn bloklari va ranglari, rasm qidiruv so'zi. Sahna audiosini eshitish mumkin.
- **"👁 Sahnani ko'rish"** — bitta sahnani kichik render bilan oldindan ko'rish. **"🎬 Hammasini render qilish"** — tahrirlangan reja bilan to'liq video.
- Matn va vaqt tekshiruvi: bo'sh sarlavha/blok, juda qisqa sahna, ustma-ust vaqt, uzun qator.
- Tahrirlangan rejani JSON sifatida yuklab olish mumkin (keyingi safar tayyor ssenariy sifatida ishlatish uchun).

## Remotion studio (sahnalarni vizual tahrirlash)
Papka: `remotion-studio/`. Remotion Studio'da sahnalar matni, ranglari, audio tezligi (`playbackRate`), ovozi va siljishi "Default Props" panelidan tahrirlanadi.

1. Sahna rejasini (JSON) va audioni Python bilan tayyorlang:
   `python remotion-studio/export_lesson.py --plan sahna_reja.json --audio dars.wav --topic "Used to" --speed 1.0 --volume 1.0 --offset 0`
2. Studio'ni ishga tushiring (birinchi marta: `npm install`):
   `cd remotion-studio && npm run studio`
3. Tahrirlab bo'lgach, render qiling: `npm run render` yoki `export_lesson.py ... --render out/lesson.mp4`

Eslatma: bu React shablon — doska (bo'r) animatsiyasining o'zi emas, balki matn va audio uchun tayyor kompozitsiya. Doska render dvigateli `doskada.py` bo'lib qoladi.

## Tahrir sahifasi (Vercel) + render (Streamlit)
Papka: `editor/` — freymvorksiz statik sahifa (HTML/CSS/JS, build kerak emas).
- Sahnalar, matn, ranglar, rasm so'zi, audio tezligi/ovozi/siljishini tahrirlang; ko'rinishni vaqt bo'yicha ko'ring.
- "JSON yuklab olish" — `tahrir_reja.json` (sahnalar + `audio` sozlamalari).
- Streamlit ilovasida "🎬 Video yaratish" bo'limidagi JSON maydoniga shu faylni yuklang: audio sozlamalari avtomatik qo'llanadi va render chalk pipeline bilan bajariladi.

Vercel'ga joylash: Vercel'da reponi import qiling, **Root Directory** = `editor`, Framework = Other, Build/Output sozlamasi bo'sh (statik).

