# Sahnalar JSON formati

```json
{
  "topic": "Bank tizimi qanday ishlaydi",
  "format": "16:9",
  "duration": 30,
  "scenes": [
    {
      "title": true,
      "text": "^Bank^ tizimi qanday ishlaydi?",
      "highlight": "Bank",
      "drawing": [ {"type": "icon", "name": "bank", "at": [0.5, 0.5], "size": 0.9} ],
      "voice": "Pulingizni bankka qo'yasiz, lekin bank uni seyfda saqlab o'tirmaydi."
    }
  ]
}
```

| Maydon | Ma'nosi |
|---|---|
| `topic` | Mavzu. Ovoz matni sarlavhasiga chiqadi va doska teksturasi uchun seed bo'ladi. |
| `format` | `"16:9"` (1920×1080) yoki `"9:16"` (1080×1920). |
| `duration` | Umumiy davomiylik (s). Sahnalar shu vaqtga mutanosib cho'ziladi yoki qisqartiriladi. |
| `scenes[].title` | `true` bo'lsa sarlavha sahnasi: matn kattaroq va ekran markazida, chizma uchun joy kamroq. Odatda faqat 1-sahna. |
| `scenes[].text` | Doskadagi matn, ≤12 so'z. `^so'z^` sariq, `~so'z~` och ko'k bo'ladi. Qolgani oq. Urg'u kamdan-kam: sahnaga 1 ta. |
| `scenes[].highlight` | Kalit so'z yoki ibora. U `text` ichida aynan bo'lishi kerak (katta-kichik harf farqi yo'q). Sahna oxirida tagiga sariq chiziq chiziladi. |
| `scenes[].drawing` | Chizma elementlari ro'yxati. Ular shu tartibda chiziladi, shuning uchun hikoya tartibida yoz (chapdan o'ngga, sababdan oqibatga). |
| `scenes[].voice` | Ovoz uchun 1–2 jumla. |
| `scenes[].duration` | (ixtiyoriy) Sahna uzunligi. Odatda berilmaydi: skript ovoz uzunligi va chizma hajmidan o'zi hisoblaydi. |

## Chizma maydoni va koordinatalar

Matn tepada joylashadi, chizmalar uning ostidagi **chizma maydoniga** chiziladi. Koordinatalar shu maydonga nisbatan: `[x, y]`, ikkalasi ham 0..1 oralig'ida; `[0,0]` chap-yuqori, `[1,1]` o'ng-past burchak.

O'lchamlar (`size`, `r`) **maydonning qisqa tomoniga** nisbatan beriladi, shuning uchun doira har doim yumaloq chiqadi.

| Format | Chizma maydoni (px) | Shakli | Joylashtirish |
|---|---|---|---|
| 16:9 oddiy | 1660 × 655 | ~2.5 marta keng | Gorizontal oqim: chapdan o'ngga 3–4 ta "bekat". x bo'yicha 0.1 / 0.5 / 0.9 yoki 0.12 / 0.38 / 0.62 / 0.88. |
| 16:9 sarlavha | 1600 × 450 | keng va past | Markazda bitta ikonka, size 0.8–0.95. |
| 9:16 oddiy | 920 × 940 | deyarli kvadrat | Vertikal oqim: yuqoridan pastga yoki 2×2 to'r. Bitta qatorga ko'pi bilan 2–3 element. |
| 9:16 sarlavha | 900 × 660 | biroz keng | Markazda bitta ikonka. |

Sahnada chizma bo'lmasa, matn kattaroq bo'lib, markazroqqa tushadi.

Amaliy maslahatlar:
- Ikonka `size` 0.3–0.5. Ikonka ostidagi yozuvni `y + size/2 + 0.08` atrofiga qo'y.
- Strelkalar ikonkaga tegmasin: ikonka chetidan 0.03–0.05 bo'shliq qoldir. Aks holda `check` "ustma-ust tushdi" deydi.
- 16:9 da ikonka markazi `x` bo'yicha `0.5 ± size*0.2` qadar keng joy egallaydi, chunki maydon keng. Masalan, `size 0.5` bo'lgan bank `x=0.5` da taxminan 0.4–0.6 oralig'ini egallaydi.
- Strelka ustidagi yozuvni strelkadan 0.12–0.18 yuqoriga qo'y.

## Element turlari

Hamma elementlarda `"color"` ixtiyoriy: `white` (standart), `yellow`, `blue`. Sariq rangni asosiy xulosa uchun saqla.

```json
{"type": "icon",   "name": "bank", "at": [0.5, 0.4], "size": 0.45}
{"type": "label",  "text": "Omonatchi", "at": [0.1, 0.85], "size": 0.13}
{"type": "number", "text": "2×", "at": [0.5, 0.5], "size": 0.3}
{"type": "arrow",  "from": [0.2, 0.4], "to": [0.4, 0.4], "curve": 0.15, "double": false}
{"type": "line",   "points": [[0.1, 0.9], [0.9, 0.9]], "smooth": false}
{"type": "circle", "center": [0.5, 0.5], "r": 0.2}
{"type": "ellipse","center": [0.5, 0.5], "rx": 0.4, "ry": 0.2}
{"type": "rect",   "box": [0.3, 0.2, 0.7, 0.8]}
```

- **label**: kichik qo'lyozma yozuv (standart size 0.13, ingichka). `"bold": true` uni qalinlashtiradi. 3 so'zdan oshmasin.
- **number**: katta qalin raqam yoki belgi (standart size 0.25): "%", "+", "=", "×", "?" va hokazo.
- **arrow**: `curve` musbat bo'lsa strelka yuqoriga egiladi (vertikal strelka chapga), manfiy bo'lsa pastga. 0.1–0.25 chiroyli chiqadi. `double: true` ikki tomonlama strelka. `head` uchining kattaligi (standart 1.0).
- **line**: siniq chiziq; `smooth: true` bo'lsa silliq egri chiziq. Grafik, to'lqin yoki ajratuvchi chiziq uchun ishlatiladi.
- **circle / ellipse**: biror narsani o'rab ko'rsatish uchun. Bo'rda qo'lda chizilgandek biroz ochiq qoladi.
- **rect**: quti yoki blok-sxema elementi. Quti ichidagi yozuvni alohida `label` qilib qo'y.
- Har qanday chiziqli elementda `"weight": 1.3` chiziqni qalinlashtiradi.

## Ikonkalar

Barcha ikonkalar oddiy, umumiy chiziqli rasmlar; ularda brend yoki real shaxs yo'q.

| name | Ko'rinishi |
|---|---|
| `bank` | ustunli bino, uchburchak tom |
| `coin` | tanga (ikki doira) |
| `money` | banknota (to'rtburchak + doira) |
| `bag` | pul xaltasi |
| `card` | plastik karta |
| `person` | tayoqcha odam |
| `house` | uy |
| `building` | ko'p qavatli bino yoki ofis |
| `shop` | do'kon (soyabonli) |
| `document` | hujjat yoki shartnoma |
| `lock` | qulf (xavfsizlik) |
| `clock` | soat (vaqt) |
| `chart` | o'suvchi grafik |
| `phone` | smartfon |
| `idea` | lampochka (g'oya) |
| `check` | ✓ belgisi |
| `cross` | ✗ belgisi |
| `star` | yulduz |

Kerakli ikonka yo'q bo'lsa, uni `line`, `circle` va `rect` lardan yig' (masalan, bulut: bir nechta ustma-ust doira), yoki tushunchani `label`/`number` bilan ber. Murakkab rasm chizishga urinma: doskadagi sodda sxema eng yaxshi o'qiladi.

## Vaqt qanday taqsimlanadi

Skript har sahna uchun quyidagi tartibni tuzadi:
1. latta oldingi sahnani o'chiradi (1 s, 1-sahnada bo'lmaydi);
2. matn qatorma-qator yoziladi (~15 harf/s);
3. chizmalar tartib bilan chiziladi (uzunligiga qarab 0.35–1.6 s);
4. kalit so'z tagiga chiziladi (0.55 s);
5. kamida 0.9 s tinch turadi.

Sahna uzunligi shulardan kelib chiqadi: ovoz uchun kerakli vaqt (so'zlar/2 + 1.2 s) va chizma uchun kerakli vaqtning kattasi olinadi. Keyin hamma sahnalar `duration` ga moslab cho'ziladi yoki qisqartiriladi. `check` "animatsiya siqildi" desa, demak sahnaga sig'maydigan darajada ko'p chizma bor: elementlarni kamaytir yoki sahnalar sonini qisqartir.

| `book` | ochiq kitob |
| `cup` | issiq choy yoki kofe chashkasi |
| `water` | suvli stakan |
| `apple` | olma |
| `car` | avtomobil |
| `calendar` | kalendar (kun va sana) |
| `pen` | ruchka yoki qalam |
| `friends` | ikki do'st |

## Buyumni gapdan keyin vizuallashtirish qoidasi

Matnda yoki misol gapda biror aniq buyum, narsa yoki tushuncha tilga olinsa (masalan: *book*, *tea/coffee*, *water*, *money*, *time*, *friends*, *house*, *phone*, *car*, *Monday/date*), o'sha yozuvning oxiriga (o'ng tomoniga) yoki darhol ostiga shu buyumning `icon` chizmasini qo'shing (`size: 0.14–0.20`), shunda chizma matn bilan birga oson eslab qolinadi.
