---
name: doskada-qahramon
description: 9:16 formatda qora-yashil doskada tushuntiruvchi dars videolari (MP4, 30 fps) yaratadi. Ikki rejimni qo'llab-quvvatlaydi: (1) to'liq ekranli bo'r animatsiyasi, @SHodlikai avatar va obuna outrosi bilan; (2) split-screen doska rejimi — yuqorisida istalgan video, pastki qora doskada esa bir nechta qatorli aylanadigan inglizcha karaoke subtitr, so'zma-so'z sariq-yashil ramka, ixtiyoriy so'z tarjimasi va ostida kichikroq o'zbekcha tarjima.
---

# Doskada Qahramon — bo'r animatsiyasi va split-screen subtitrli doska

Ikki xil 9:16 YouTube Shorts / Reels / TikTok video rejimini bajaradi:

1. **Klassik bo'r dars rejimi** — to'liq ekranli doskada bo'r bilan yozish/chizish, `@SHodlikai` burchak avatari, audio-sinxron oqim (`silencedetect`), 10% bo'r / 100% diktor ovozi va oxirida obuna outrosi (`◉‿◉`).
2. **Split-Screen Video + Subtitrli Doska rejimi** — ekran teng ikkiga bo'linadi: yuqori qismida tayyor video ijro etiladi, pastki qismida esa qora-yashil doska foni davom etib, bir nechta qator inglizcha subtitr silliq aylanib turadi. Faol qator ajratilgan karta ichida, aytilayotgan so'z yashil-sariq ramkada (ostida ixtiyoriy kichik o'zbekcha ma'nosi bilan) va har bir gap ostida kichikroq o'zbekcha tarjimasi ko'rinadi.

## Tarkib

- `scripts/split_doskada.py` — split-screen rejim: yuqorida video, pastda qora-yashil doska teksturasi va ko'p qatorli karaoke subtitrlar (`--preview-time` bilan tezkor PNG kadr ko'rish).
- `scripts/doskada.py` — klassik bo'r yozuvi, chizmalar, 37 ta buyum ikonkasi, 5 ta rang (`white`, `yellow`, `blue`, `red`, `green`), latta va bo'r tovushlari.
- `scripts/add_outro_and_avatar.py` — pastki chap burchakka `assets/avatar_badge.png` ni qo'yadi va oxiriga bo'r animatsiyali `@SHodlikai` obuna outrosi qo'shadi.
- `scripts/verify_sync.py` — 2 bosqichli sinxronlik va ovoz balandligi tekshiruvi.
- `references/sahna-formati.md` — klassik `sahnalar.json` formati va ikonkalar.
- `references/split-subs-misol.json` — split-screen `subs.json` namunasi.
- `assets/` — `avatar_badge.png`, `poses/`, `fonts/` (`Caveat-Regular.ttf`, `Caveat-Bold.ttf`).

## Rejim A: Split-Screen Video + Doskada Subtitr

Qachon ishlatiladi: foydalanuvchi video yuborib, yuqorida video + pastda doskada ko'p qatorli subtitr va o'zbekcha tarjima so'rasa.

### `subs.json` formati

```json
{
  "topic": "Kitchen verbs",
  "segments": [
    {
      "start": 0.0,
      "end": 3.4,
      "en": "I put oil in the pan.",
      "uz": "Men tovaga yog' solaman.",
      "gloss": { "put": "solmoq", "oil": "yog'", "pan": "tova" }
    }
  ]
}
```

- `words` (ixtiyoriy): agar har bir so'z uchun aniq `start`/`end` vaqtlar berilsa, ramka aynan o'sha soniyada sakraydi. Berilmasa, skript so'z uzunligiga qarab avtomatik taqsimlaydi.
- `gloss` (ixtiyoriy): muhim so'zlar ostida kichik o'zbekcha ma'nosi ko'rsatiladi.
- O'zbekcha apostroflar avtomatik `ʻ` va `ʼ` ga o'giriladi.

### Ishga tushirish

1. Avval 1 ta kadrni tekshiring:
   ```bash
   python3 scripts/split_doskada.py \
     --video kirish.mp4 --subs subs.json \
     --out preview.png --preview-time 1.6 \
     --split 0.46 --font-style sans
   ```
2. Kadr toza va o'qilishi qulay bo'lsa, to'liq videoni render qiling:
   ```bash
   python3 scripts/split_doskada.py \
     --video kirish.mp4 --subs subs.json \
     --out natija_split.mp4 \
     --split 0.46 --fps 30 --font-style sans --divider chalk --crf 21
   ```
   Ixtiyoriy parametrlar: `--font-style chalk` (qo'lyozma Caveat shrifti), `--split 0.50` (qat'iy teng 50/50), `--avatar` (`@SHodlikai` badge qo'shish), `--size 720x1280` (yengilroq fayl).

## Rejim B: Klassik Doskada Qahramon darsi

1. **Avval matn, keyin audio yuklanganda render!** Yangi dars so'ralganda darhol MP4 render qilmang — avval ElevenLabs uchun timelinesiz toza o'zbekcha matn (~385-405 so'z, oxirida `@SHodlikai` obuna eslatmasi) hamda `YouTube Shorts`, `Instagram Reels`, `TikTok` uchun alohida matn bloklarini bering.
2. **Ranglar qoidasi:** xato gaplar/`cross` = `red`, to'g'ri gaplar/`check` = `green`, formulalar/kalit so'zlar = `yellow`, yordamchi = `white` yoki `blue`.
3. **Bir qatorli yozuv:** sarlavhalar (<= 24 belgi) va namunaviy gaplar (<= 28 belgi, `bold: true`) qatorga bo'linmaydi; grammatika formulasi kelgan sahnalarda qizil ellips bilan aylantirilishi mumkin.
4. **Audio sinxronizatsiya (`silencedetect`):**
   ```bash
   ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 audio.wav
   ffmpeg -i audio.wav -af "silencedetect=noise=-35dB:d=0.45" -f null - 2>&1 | grep -E "silence_start|silence_end"
   ```
   Agar `audio_duration + 5.0 > 180.0` s bo'lsa, `atempo` qo'llang (natija qat'iy <= 180 s).
5. **Render, outro va birlashtirish (10% doska / 100% diktor):**
   ```bash
   python3 scripts/doskada.py check sahnalar.json
   python3 scripts/doskada.py render sahnalar.json --out natija --name dars_doska
   python3 scripts/add_outro_and_avatar.py --input natija/dars_doska.mp4 --out natija/dars_outro.mp4 --crf 24
   ffmpeg -y -i natija/dars_outro.mp4 -i audio.wav \
     -filter_complex "[0:a]apad,volume=0.10[bg];[1:a]atempo=1.0,apad,volume=1.25[fg];[bg][fg]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[aout]" \
     -map 0:v -map "[aout]" -t JAMI_SONIYA -vf "scale=720:1280" -c:v libx264 -crf 27 -preset medium -pix_fmt yuv420p -c:a aac -b:a 112k \
     tayyor_drive.mp4
   python3 scripts/verify_sync.py --json sahnalar.json --video tayyor_drive.mp4 --sample-dir /tmp/sync_check
   ```

## Eslatmalar

- Split-screen rejimda `inter` (`sans`) shrifti kichik mobil ekranlarda eng tiniq o'qiladi; qo'lyozma ko'rinish kerak bo'lsa `--font-style chalk` tanlang.
- `doskada.py` da musbat/manfiy belgilar uchun `V` va `X` dan foydalaning (`[+]` ishlatmang).
- O'zbekcha-inglizcha darslarda barcha tushuntirish va ovoz matni o'zbek tilida, misol gaplar ingliz tilida yoziladi.
