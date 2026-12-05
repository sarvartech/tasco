# TaskCo

IT bo'lim uchun vazifalarni boshqarish tizimi: kim vazifa berdi, ijrochi, qabul qiluvchi, deadline, muhimlik,
Kanban doska, Telegram bildirishnomalari, xodimlar yuklamasi va KPI.

## Imkoniyatlar

- **Bo'limlar:** har bir bo'limda bitta rahbar bor va faqat u o'z bo'limi xodimlariga vazifa beradi. Admin (`is_staff`) har qanday bo'limga vazifa bera oladi.
- **Takliflar:** oddiy xodim vazifa bera olmaydi, lekin taklif yuboradi. Rahbar taklifni bir tugma bilan vazifaga aylantiradi (ijrochi va muddatni belgilaydi) yoki sababini yozib rad etadi. Muallifga Telegram orqali javob boradi.
- **Shablonlar:** har bir bo'lim tez-tez takrorlanadigan vazifalarni shablon qilib saqlaydi. Yangi vazifa formasida «Shablondan to'ldirish» tugmasi nomi, tavsifi, muhimligi va muddatini o'zi qo'yadi.
- **Chat:** hamma uchun umumiy chat va har bir bo'limning o'z chati.
- **Bot sozlamalari:** har bir xodim Profil sahifasida Telegram'ni o'zi ulaydi (havola orqali yoki botdan olingan chat ID'ni kiritib), sinov xabari yuboradi va qaysi xabarlar kelishini tanlaydi: vazifalar, tekshiruv, deadline, takliflar, izohlar, chat.
- **Bildirishnomalar:** hamma xabarlar saytdagi 🔔 bo'limida ham saqlanadi. Telegram xabarlari navbatga yoziladi va bot ularni bir necha soniyada yuboradi.
- **Tillar:** o'zbek, rus va ingliz. Har bir xodim o'z tilini tanlaydi, Telegram xabarlari ham shu tilda keladi.
- **Vazifa jarayoni:** Yangi → Jarayonda → Tekshiruvda → Bajarildi. Qabul qiluvchi ishni qabul qiladi yoki sabab yozib qaytaradi.
- **Rollar:** vazifa beruvchi (tahrirlaydi, bekor qiladi), ijrochi (boshlaydi, topshiradi), qabul qiluvchi (qabul qiladi yoki qaytaradi). Admin (`is_staff`) hamma narsani qila oladi.
- **Kanban doska**, ro'yxat, filtrlar, izohlar, fayllar va har bir vazifa tarixi.
- **Telegram bot:** yangi vazifa, tekshiruvga topshirish, qabul yoki qaytarish, deadline'ga 24 soat qolganda va muddat o'tganda xabar yuboradi. Botdagi buyruqlar: `/tasks`, `/review`.
- **Yuklama:** har bir xodimdagi ochiq vazifalar, muhimlik og'irligi bilan (Past 1, O'rta 2, Yuqori 3, Shoshilinch 5).
- **KPI** (tanlangan davr uchun): bajarilganlar soni, vaqtida bajarilgan %, qaytarilgan %, o'rtacha bajarish vaqti, 0–100 ball.
- Har kuni PostgreSQL zaxira nusxasi `backups/` papkasiga olinadi (14 kun saqlanadi).

## O'rnatish (Ubuntu + Docker)

```bash
git clone https://github.com/sarvartech/tasco.git ~/taskco && cd ~/taskco
cp .env.example .env            # qiymatlarni to'ldiring (pastga qarang)
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

So'ng `http://SERVER_IP/` manzilini oching. Admin panelda (`/admin/`) avval **Bo'limlar**ni yarating va har biriga rahbar tanlang, keyin xodimlarni qo'shib, profilida bo'limini belgilang.

### .env

| O'zgaruvchi | Izoh |
|---|---|
| `DJANGO_SECRET_KEY` | Uzun tasodifiy satr: `python3 -c "import secrets;print(secrets.token_urlsafe(50))"` |
| `DJANGO_ALLOWED_HOSTS` | Server IP yoki domeni, vergul bilan |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `http://IP` yoki `https://domen` |
| `SITE_URL` | Telegram xabarlaridagi havolalar uchun |
| `POSTGRES_PASSWORD` | Ma'lumotlar bazasi paroli |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` | @BotFather'dan olinadi |

### Telegram botni ulash

1. Telegram'da @BotFather → `/newbot` → token oling.
2. Tokenni va bot username'ini `.env` ga yozing, `docker compose up -d` qiling.
3. Har bir xodim saytdagi **Profil** sahifasida «Telegramni ulash» tugmasini bosadi va botda **Start** bosadi.

## Active Directory

`.env` faylida `LDAP_*` qiymatlarini to'ldiring (namunasi `.env.example` da) va `LDAP_ENABLED=true` qiling.

- Xodimlar domen login va paroli bilan kiradi: `ali`, `CORP\ali` yoki `ali@corp.local`. Parol faqat AD'da tekshiriladi.
- Ism, email, lavozim (`title`), bo'lim (`department`) va rasm (`thumbnailPhoto`) AD'dan olinadi. Bo'lim TaskCo'da bo'lmasa, avtomatik yaratiladi (rahbarni admin panelda tayinlaysiz).
- `LDAP_ADMIN_GROUP` guruhi a'zolari TaskCo admini bo'ladi.
- AD'da o'chirilgan yoki yo'qolgan xodimlar TaskCo'da nofaol bo'ladi.
- Sinxronlash har `LDAP_SYNC_HOURS` soatda avtomatik ishlaydi. Qo'lda:

```bash
sudo docker compose exec web python manage.py sync_ad --check   # ulanishni tekshirish
sudo docker compose exec web python manage.py sync_ad           # import
```

Mahalliy admin akkaunti (createsuperuser) AD ishlamay qolsa ham kirishda davom etadi.

## Yangilash

```bash
cd ~/taskco && git pull && docker compose up -d --build
```

## Ishlab chiqish

```bash
python -m venv venv && . venv/bin/activate && pip install -r requirements.txt
DJANGO_DEBUG=true python manage.py migrate && DJANGO_DEBUG=true python manage.py runserver
python manage.py test tasks
```

### Tarjimalar

Matnlar kodda o'zbekcha yoziladi, rus va ingliz tarjimalari `locale/catalog.py` da turadi.

```bash
python scripts/i18n_extract.py   # tarjimasi yo'q matnlarni ko'rsatadi
pip install polib && python scripts/i18n_build.py   # .po/.mo fayllarni yangilaydi
```
