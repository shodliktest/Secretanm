---
name: doskada-qahramon
description: 3D qahramon (bola o'qituvchi) burchakda kichik avatar va ostida @SHodlikai yozuvi bilan turadigan, oxirida esa markazga chiqib obuna bo'lishni eslatadigan, to'liq ekranli qora doskada bo'r animatsiyasi va realistik buyumlar vizuallari bilan dars tushuntiradigan 9:16 formatdagi qisqa video (MP4, 30 fps) yasaydi. ElevenLabs uchun timelinesiz toza o'zbekcha matn hamda YouTube, Instagram va TikTok uchun bir bosishda nusxalanadigan sarlavha va heshteglar ham beriladi.
---

# Doskada Qahramon — bo'r animatsiyasi, buyumlar vizuali va @SHodlikai outrosi

Natija: to'liq ekranli qora-yashil doskada bo'r bilan yozib-chiziladigan, pastki chap burchagida `@SHodlikai` yozuvli kichik avatar turadigan, **video oxirida esa doska o'chirilgach bola markazga chiqib, ostida `@SHodlikai`, obuna eslatmasi va `◉‿◉` smayliki ko'rinadigan** 9:16 formatdagi YouTube Shorts / Reels / TikTok videosi (30 fps, MP4).

## Tarkib

- `scripts/doskada.py` — bo'r yozuvi, chizmalar, realistik buyum ikonkalari (`book`, `cup`, `water`, `apple`, `car`, `phone`, `calendar`, `pen`, `friends`, `smile` va b.), latta bilan o'chirish va tovush effektlarini yaratadi.
- `scripts/add_outro_and_avatar.py` — videoning burchagiga `assets/avatar_badge.png` ni qo'yadi va oxiriga bo'r bilan chiziladigan `@SHodlikai` obuna outrosi (`◉‿◉`) qo'shadi.
- `assets/avatar_badge.png` — pastki chap burchak uchun tayyor yumaloq avatar + `@SHodlikai` yozuvi.
- `assets/poses/` — qahramon rasmlari.
- `assets/fonts/` — `Caveat-Regular.ttf` va `Caveat-Bold.ttf` qo'lyozma shriftlari.
- `references/sahna-formati.md` — sahnalar JSON tuzilishi, koordinatalar va barcha ikonkalar ro'yxati.

## Muhim qoidalar

1. **Buyumlarni vizuallashtirish.** Doskada biror buyum yoki tushuncha (masalan: *many books*, *much water*, *make tea*, *a lot of money*, *on Monday*, *friends*, *car*, *phone*) haqida gap ketganda, o'sha gap yoki iboraning oxiriga (yoki darhol yoniga/ostiga) shu buyumning bo'r ikonkasini chizib ko'rsating.
2. **Burchak avatari va markaziy outro.** Video davomida pastki chap burchakda `assets/avatar_badge.png` turadi; oxirida `add_outro_and_avatar.py` orqali bola markazga chiqib, `@SHodlikai`, obuna eslatmasi va `◉‿◉` smayliki bo'r bilan chiziladi.
3. **ElevenLabs uchun toza matn.** Diktor matnida vaqt belgilari (`0:00`) yoki sahna raqamlari bo'lmasin — 3 daqiqalik video uchun ~410–440 so'zlik ravon matn berilsin.
4. **Ijtimoiy tarmoqlar uchun bir bosishda nusxalanadigan matnlar.** Har bir video topshirilganda, mavzuga mos **YouTube Shorts**, **Instagram Reels** va **TikTok** uchun sarlavha, video nomi, qisqa tavsif va heshteglar albatta alohida ` ```text ` kod bloklarida berilsin (foydalanuvchi bir bosishda nusxalab olishi uchun).

## Ishlash tartibi

1. **Ssenariy tuzish.** Foydalanuvchi mavzusini mantiqiy sahnalarga bo'ling (9:16 format). Har bir misol gapdan keyin mos buyum ikonkasini (`drawing`) belgilang.
2. **Doska videosini yasash:**
   ```bash
   python3 scripts/doskada.py check sahnalar.json
   python3 scripts/doskada.py render sahnalar.json --out natija --name dars_doska
   ```
3. **Avatar va markaziy obuna outrosi qo'shish:**
   ```bash
   python3 scripts/add_outro_and_avatar.py --input natija/dars_doska.mp4 --out natija/dars_tayyor.mp4 --crf 25
   ```
4. **Topshirish.** Yakuniy MP4 video (7 MB dan kichik), Drive havolasi hamda quyidagi 4 ta alohida ` ```text ` kod blokini taqdim eting:
   - ElevenLabs uchun timelinesiz toza matn;
   - **YouTube Shorts** (sarlavha, tavsif va heshteglar);
   - **Instagram Reels** (sarlavha/tavsif va heshteglar);
   - **TikTok** (sarlavha/tavsif va heshteglar).

5. **Ikki bosqichli sinxronlik tekshiruvi (majburiy):**
   ```bash
   python3 scripts/verify_sync.py --json sahnalar.json --video natija/dars_tayyor.mp4
   ```
   Bu skript 1-bosqichda video/audio oqimlarining davomiyligi (≤ 180 s), ovoz balandligi (`mean >= -22.5 dB`) va sahnalar yig'indisini tekshiradi; 2-bosqichda esa har bir sahna vaqt oralig'idan namuna kadrlar olib, doska va diktor ovozi aynan bir xil ketayotganini tasdiqlaydi.
