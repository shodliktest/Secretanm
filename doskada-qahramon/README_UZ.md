# Doskada Qahramon Offline Toolkit (v12)

Istalgan videoni **100% internetsiz (offline)** kompyuteringizda qora-yashil doska ramkasiga joylab, pastiga ko'p qatorli inglizcha-o'zbekcha karaoke subtitr, 2.2 s bo'r-chizma intro va `@SHodlikai` obuna outrosi qo'shib beruvchi paket.

## 1. Bir martalik o'rnatish

1. **Python 3** (3.10+) o'rnating.
2. **FFmpeg** o'rnating (Windows: `winget install Gyan.FFmpeg`, macOS: `brew install ffmpeg`, Linux: `sudo apt install ffmpeg`).
3. Kutubxonalarni o'rnating:
   ```bash
   pip install -r requirements.txt
   ```

## 2. Tezkor ishga tushirish

- **Windows:** `run.bat` ni ishga tushiring (yoki `video.mp4` va `subs.json` ni `run.bat` ustiga tashlang).
- **macOS / Linux:**
  ```bash
  chmod +x run.sh
  ./run.sh video.mp4 references/split-subs-misol.json tayyor.mp4
  ```

## 3. O'zingizning videongiz uchun `subs.json` tayyorlash (ixtiyoriy, offline Whisper)

1. Bir marta o'rnating:
   ```bash
   pip install faster-whisper
   ```
2. Videodagi inglizcha gaplarni so'zma-so'z vaqtlari bilan ajratib oling:
   ```bash
   python3 scripts/auto_subs_whisper.py --video video.mp4 --out subs.json --model base
   ```
3. Hosil bo'lgan `subs.json` faylini ochib, har bir `"uz"` maydoniga o'zbekcha tarjimani yozing (va kerak bo'lsa `"gloss"` ga alohida so'z ma'nolarini kiriting).
4. Videoni render qiling:
   ```bash
   python3 scripts/split_doskada.py \
     --video video.mp4 --subs subs.json --out tayyor.mp4 \
     --size 720x1280 --fps 30 --video-margin 36 --intro 2.2 --outro 4.5 --avatar
   ```

## Foydali parametrlar

- `--no-gloss` — inglizcha so'z ostidagi kichik yashil so'z tarjimasini o'chirib, yanada toza ko'rinish beradi.
- `--font-style chalk` — `Inter` o'rniga qo'lyozma `Caveat` shriftini ishlatadi.
- `--intro 0` / `--outro 0` — intro yoki obuna outrosini o'chirish.
- `--size 1080x1920` — Full HD (1080p) chiqish.
- `--preview-time 5.0 --out preview.png` — butun videoni render qilmasdan 1 ta kadrni tezkor ko'rish.

## Yangi parametrlar (v3)

- `--window-height 0.40` — video oynasining maksimal balandligi (ekran ulushi); kichikroq = subtitrga ko'proq joy.
- `--fit fit|cover` — `fit`: video to'liq ko'rinadi (9:16 va 1:1 videolar ham sig'adi); `cover`: oynani to'ldirib chetlarini kesadi.
- `--font-scale 1.1` — matn kattaligi.
- `--title`, `--subtitle` — intro matnlari; `--handle @kanal` — outro'dagi kanal nomi.
- Uzun gaplar avtomatik qatorlarga o'raladi; video ostida progress chizig'i chiqadi; ovozsiz va telefon (rotatsiyali) videolar ishlaydi.

Streamlit ilovasida bu rejim **📺 Video + subtitr doska** bo'limida: video yuklash → avto-subtitr (Whisper + o'zbekcha tarjima) → jadvalda tahrirlash → dizayn va ko'rish → render.
