scenes_data = [
    # 1. Kirish: "Ingliz tilida clauses... B1 dan C2 gacha o'rganamiz." (0.0 - 15.8s)
    {
        "start": 0.0,
        "end": 15.8,
        "pose": "pose_teach.jpg",
        "title": "CLAUSES: 1-QISM (B1 -> C2)",
        "blocks": [
            {"text": "Ergash gaplar va Relative Clauses", "color": "white"},
            {"text": "B1 dan C2 darajagacha barcha qoidalar", "color": "yellow"},
        ],
    },
    # 2. B1 xatosi: "Eng keng tarqalgan B1 xatosidan boshlaymiz... which is on the table." (15.8 - 34.4s)
    {
        "start": 15.8,
        "end": 34.4,
        "pose": "pose_point.jpg",
        "title": "B1: ENG KENG TARQALGAN XATO",
        "blocks": [
            {"text": "X The man which called you / The book who...", "color": "red"},
            {"text": "V Odamlar -> WHO | Narsa/hayvon -> WHICH / THAT", "color": "cyan"},
            {"text": "V The man who called you.", "color": "green"},
            {"text": "V The book which is on the table.", "color": "green"},
        ],
    },
    # 3. Asosiy formula: "Asosiy formula oddiy... because it was raining." (34.4 - 50.6s)
    {
        "start": 34.4,
        "end": 50.6,
        "pose": "pose_teach.jpg",
        "title": "B1: ASOSIY FORMULA (CLAUSE NIMA?)",
        "blocks": [
            {"text": "Clause = Ega + Kesim (gap bo'lagi)", "color": "yellow"},
            {"text": "Mustaqil (Independent): I stayed home.", "color": "green"},
            {"text": "Ergash (Dependent): ...because it was raining.", "color": "cyan"},
        ],
    },
    # 4. B2 darajasi: "Endi B2 darajasiga o'tamiz... rang apologized." (50.6 - 83.2s)
    {
        "start": 50.6,
        "end": 83.2,
        "pose": "pose_point.jpg",
        "title": "B2: DEFINING VA NON-DEFINING",
        "blocks": [
            {"text": "Defining (vergulsiz): The student who studies hard...", "color": "green"},
            {"text": "Non-defining (vergul bilan, THAT mumkin emas):", "color": "red"},
            {"text": "My brother, who lives in London, is a doctor.", "color": "white"},
            {"text": "Egalik (WHOSE): The girl whose phone rang apologized.", "color": "yellow"},
        ],
    },
    # 5. C1 predlog va qisqartmalar: "C1 darajasida predlogli... yesterday was sent." (83.2 - 110.2s)
    {
        "start": 83.2,
        "end": 110.2,
        "pose": "pose_think.jpg",
        "title": "C1: PREDLOG VA SIFATDOSH QISQARTMA",
        "blocks": [
            {"text": "Predlog oldinda: The company for which he works...", "color": "yellow"},
            {"text": "X 'for who' emas -> V 'for whom'", "color": "red"},
            {"text": "Aniq nisbat (V-ing): The man standing at the door...", "color": "green"},
            {"text": "Majhul nisbat (V3): The letter written yesterday...", "color": "cyan"},
        ],
    },
    # 6. C2 akademik daraja: "C2 akademik darajada esa... tushirib bo'lmaydi." (110.2 - 134.8s)
    {
        "start": 110.2,
        "end": 134.8,
        "pose": "pose_point.jpg",
        "title": "C2: BUTUN GAPGA IZOH VA OMISSION",
        "blocks": [
            {"text": "1. Butun fikrga izoh (, which):", "color": "yellow"},
            {"text": "He failed the exam, which surprised everyone.", "color": "green"},
            {"text": "2. To'ldiruvchi olmosh tushib qolishi:", "color": "cyan"},
            {"text": "The movie (that) we watched -> The movie we watched", "color": "white"},
        ],
    },
    # 7. Mini-test savollari: "Endi mini-test!... who mi yoki whom mi?" (134.8 - 149.4s)
    {
        "start": 134.8,
        "end": 149.4,
        "pose": "pose_think.jpg",
        "title": "MINI-TEST!",
        "blocks": [
            {"text": "1. My car, ___ I bought last year, is very fast.", "color": "yellow"},
            {"text": "   A) that   B) which", "color": "white"},
            {"text": "2. The person to ___ I spoke was very polite.", "color": "yellow"},
            {"text": "   A) who   B) whom", "color": "white"},
        ],
    },
    # 8. To'g'ri javoblar: "To'g'ri javoblar... faqat whom keladi." (149.4 - 162.5s)
    {
        "start": 149.4,
        "end": 162.5,
        "pose": "pose_teach.jpg",
        "title": "TO'G'RI JAVOBLAR!",
        "blocks": [
            {"text": "1. V which (Verguldan keyin 'that' ishlatilmaydi)", "color": "green"},
            {"text": "2. V whom ('to' predlogidan keyin 'whom' keladi)", "color": "green"},
            {"text": "@Shodlikai — 2-qism uchun obuna bo'ling!", "color": "cyan"},
        ],
    },
]
