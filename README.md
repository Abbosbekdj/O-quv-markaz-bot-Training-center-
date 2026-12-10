# O'quv markazi Telegram boti

Kurslarga ro'yxatdan o'tish, arizalar, guruhlar, to'lovlar, hisobotlar,
bilim testi va ommaviy xabarlar uchun Telegram bot (aiogram 3, SQLAlchemy, SQLite).

## Imkoniyatlar
- Yo'nalishlar va kurslar, ro'yxatdan o'tish, bilim testi
- Admin va yo'nalish menejerlari paneli (arizalar, guruhlar, o'quvchilar, to'lovlar)
- Hisobotlar va Excel eksport, ommaviy xabar
- Kunlik to'lov eslatmalari va bazaning zaxira nusxasi

## O'rnatish
```bash
pipenv install
cp .env.example .env      # va .env ni to'ldiring
pipenv run python bot.py
```

Birinchi ishga tushirishda jadvallar avtomatik yaratiladi. Boshlang'ich IT
kurslari va savollari uchun (ixtiyoriy):
```bash
pipenv run python -m database.seed
pipenv run python -m database.test_seed
```