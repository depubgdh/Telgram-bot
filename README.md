# NFT bozori — Telegram bot + Mini App (Termux)

## Termux'da ishga tushirish
1. Play Market'dagi eski Termux emas, **F-Droid** dagi Termux'ni o'rnating.
2. Papkani telefonga ko'chiring (masalan zip'ni Download ga yuklab):
   ```
   termux-setup-storage
   cd ~ && unzip ~/storage/downloads/Telgram-bot-termux.zip && cd Telgram-bot
   ```
3. Bir marta o'rnatish: `bash install.sh` (5–15 daqiqa).
4. Sozlash: `nano .env` → `BOT_TOKEN`, `CARD_NUMBER`, `CARD_OWNER`, `TON_WALLET` ni yozing (Ctrl+O, Enter, Ctrl+X).
5. Ishga tushirish: `./start.sh`
   - Bot va Mini App birga ishlaydi. Mini App uchun Cloudflare tunnel avtomatik ochiladi va botdagi
     «📱 Open App» tugmasi yangi manzilga o'zi ulanadi.
   - Telefon uxlab qolmasligi uchun: Sozlamalar → Ilovalar → Termux → Batareya → «Cheklovsiz».
   - Ma'lumotlar telefondagi `bot.db` faylida saqlanadi — uni o'chirmang.

## Yangi imkoniyatlar
- **To'ldirish — 0% komissiya** (karta, Stars, TON).
- **Yechib olish**: karta va telefon (admin tasdiqlaydi). PUBG UC yechish olib tashlandi.
- **⭐ Stars va 💎 Premium** (Portals kabi): o'ziga yoki @username ga; to'lov TON, so'm yoki ⭐ balans.
  Premium — oluvchi botga kirgan bo'lsa, botning Stars balansidan avtomatik; qolgan buyurtmalar adminga
  keladi (✅ bajarildi / ❌ rad — pul qaytadi). Narxlar: Admin panel → Kurs va komissiyalar.
- **NFT ombori**: foydalanuvchi NFT ni ombor akkauntiga yuboradi → bot 30 soniyada topib, uning
  «Buyumlar» bo'limiga qo'shadi. NFT yo'qolmaydi.
- **NFT sotish — cheklovsiz, 0%**: ariza shart emas. Buyum → «Sotuvga qo'yish» → narx. Sotilganda pul
  darhol sotuvchiga tushadi, NFT xaridorga o'tadi.
- **NFT chiqarib olish — 0.45 TON** (TON yetmasa — so'mdagi ekvivalenti). Ombordagi NFT bot tomonidan
  avtomatik o'tkaziladi; bo'lmasa adminga so'rov keladi (✅ yuborildi / ❌ bekor — komissiya qaytadi).

## NFT qo'shish: ikki yo'l + botga sotish
- **👤 Telegram orqali** — sovg'a ombor akkauntiga yuboriladi (yuqoridagidek).
- **💎 TON hamyon orqali** — foydalanuvchi o'z hamyon manzilini botga yozadi, NFT ni shu hamyondan `TON_WALLET`
  ga yuboradi; bot `tonapi.io` orqali topib, egasiga yozadi (`TONAPI_KEY` ixtiyoriy). Bunday NFT ni chiqarib olish
  adminga so'rov bo'ladi (bot hamyon kalitini saqlamaydi).
- **Oxirgi narx va botga sotish**: `/floor Xmas Stocking 12.5` — kolleksiya narxi (TON), `/floor` — ro'yxat.
  Bot taklifi foizi: `/set buy_offer_pct 70`. «Sotuvga qo'yish» da foydalanuvchi taklifni ko'radi va
  «⚡ Botga hozir sotish» bossa TON balansga darhol tushadi.
- **Ijara (vaqtinchalik)**: Fragment tomonidagi yopiq biriktirish funksiyasi kerak — hozircha qo'shilmagan.

## Valyutani o'chirish va «Texnik ishlar»
- `/cur` — holat, `/cur ton off` — TON ni o'chirish, `/cur ton on` — yoqish (ton | stars | j).
  O'chirilgan valyuta Mini App va botda hech qayerda ko'rinmaydi (balans, narx, to'ldirish, almashtirish,
  NFT xaridi, Premium to'lovi), u bilan to'lov serverda ham rad etiladi.
- Mini App → NFT bo'limi: «Ijara» va «Bo'lib to'lash» (NFT xarid oynasida ham) bosilsa «Texnik ishlar olib
  borilmoqda» oynasi chiqadi, «Orqaga qaytish» oldingi menyuga qaytaradi.

## Kanalga avtomatik e'lon
`/ch kanal @kanal` (bot kanalda admin) → `/ch egasi @username SAVOL BERISH` → `/ch on`. `/ch` — barcha buyruqlar.
Post: sovg'aning o'zi **GIF** (Fragment animatsiyasi), Nomi / Bo'lib to'lashga / Ijaraga olish / Sotib olish /
Egasi qatorlari, SOTIB OLISH | KANAL havolalari va tagida tugmalar (Mini App, Egasi, Kanal). Sotilsa
«❌ SOTILDI». Premium emoji: o'z namuna postingizni (10 ta Premium emoji) botga yuboring — emojilar o'rniga qo'yiladi.

## Mini App menyusi
NFT (birinchi) · Hamyon · Buyumlar · Profil (oxirgi). Tepada chapda so'm balansi, o'ngda bot haqida va bot rasmi.
Profil: do'stlarni taklif etish, supportga yozish, ombor kanal, chatga kirish.
Havolalar: `/links kanal https://t.me/...` va `/links chat https://t.me/...`.
Hamyon: to'ldirish — TON va karta (karta raqami niqoblangan, «Nusxa» to'liq raqamni beradi); yechish — faqat so'm
(karta/telefon) va PUBG UC (UC shu yerdan ochiladi); Stars / Premium; almashtirish. J va Stars valyutalari ko'rinmaydi.

## Profildagi sovg'alarni botga sotish
Mini App → NFT bo'limi tepasida bot foydalanuvchi profilidagi sovg'alarni (`getUserGifts`) ko'radi va
«oxirgi narx»ning `buy_offer_pct` % ini taklif qiladi (narxlar: `/floor Kolleksiya 12.5`). Foydalanuvchi
tanlab «Sotish» bosadi, sovg'alarni ombor akkauntiga yuboradi; bot sovg'a HAQIQATDAN kelganini tekshirib,
kelishilgan so'mni balansga tushiradi va adminga summani yozadi. Yuborilmasa — hech narsa (taklif 72 soat).
Foydalanuvchi pulni «Yechish» orqali kartaga so'raydi yoki boshqa NFT sotib oladi.

## Mini App ko'rinishi
- Orqa fon Telegram uslubida (hamma bo'limda bir xil), panellar shisha ko'rinishida.
- Pastki menyu: NFT · Ijara 🔒 · Hamyon · Buyumlar · Profil. Menyuni bosib turib sudrasangiz lupa bo'lib, bo'limlar almashadi.
- NFT bo'limi: Sotib olish | Bo'lib to'lash 🔒, qidiruv, Katalog/Hammasi. Kartalar kattaligi: `/set nft_cols 3` (2, 3 yoki 4).
- Karta orqali to'ldirishda chek ixtiyoriy.

## NFT omborini ulash (bir marta)
NFT qabul qiladigan akkauntda (admin akkaunti, **Telegram Premium** kerak):
Sozlamalar → Telegram Business → Chatbotlar → bot username'ini yozing → ruxsatlar:
«Sovg'alar va Stars ni ko'rish», «Sovg'alarni o'tkazish», «Stars ni o'tkazish».
Bot «✅ NFT ombori ulandi» deb yozadi. Akkauntda oldindan bor NFT lar hech kimga yozilmaydi.

## Admin buyruqlari
- `/admin` — panel (so'rovlar, kurslar, NFT ombori, statistika...)
- `/vault` — ombordagi NFT lar · `/nftassign SLUG TG_ID` — egasiz NFT ni biriktirish
- `/set star_price ...`, `/credit tg_id TON 5`, `/user tg_id`, `/ban tg_id`, `/stats`

## Telegram cheklovlari (ochiq aytaman)
- **Stars ni** boshqa odamga bot orqali avtomatik yuborib bo'lmaydi — buyurtma adminga keladi, Fragment orqali bajariladi.
- **Premium** avtomatik berilishi uchun botning o'z Stars balansi kerak (3 oy — 1000 ⭐, 6 oy — 1500 ⭐, 1 yil — 2500 ⭐).
- NFT o'tkazishda Telegram ba'zan Stars so'raydi — u ombor akkauntining Stars balansidan olinadi.
- Kimdir NFT ni «ismni yashirib» yuborsa, bot egasini bilmaydi — `/nftassign` bilan biriktirasiz.


## Oxirgi narxni avtomatik olish (Sotish bo'limi)
Telegram sovg'a sahifasidagi «Oxirgi narx» faqat oddiy akkaunt orqali olinadi. Bir marta sozlang:
1. https://my.telegram.org → API development tools → `api_id` va `api_hash`.
2. `python make_session.py` — telefon va kodni kiriting; chiqqan `TG_API_ID`, `TG_API_HASH`, `TG_SESSION` ni Render (yoki Termux) muhit o'zgaruvchilariga qo'ying.
3. Bot narxning `buy_offer_pct` (70%) ini hisoblab, eng yaqin 1000 so'mga yaxlitlaydi (55499→55000, 55500→56000).
Sozlanmasa, `/floor Kolleksiya 7.5` bilan qo'lda kiritilgan narx ishlatiladi.

Bot ichida ham ulash mumkin: admin `/tglogin` (api_id, api_hash, telefon, kod `1-2-3-4-5`, kerak bo'lsa parol). Holat: `/tgstatus`, o'chirish: `/tglogout`.

## AI avto-javob (shaxsiy akkaunt)
`/tglogin` bilan akkaunt ulangach: `/gptkey sk-...`, `/agentkb <botlar haqida matn>`, `/agent on`. Agent faqat shaxsiy chatlarda va faqat botlarga oid savollarga javob beradi (`/id`, `/nft`, `/gift`, `/salom`), qolganiga indamaydi.

Business chatbot rejimi: Telegram → Sozlamalar → Business → Chatbotlar → botni tanlang (xabarlarga javob berish ruxsati). Kerak bo'lsa `/gptkey`, `/agent on` yetarli, Telethon shart emas. Egasi o'zi yozsa, 10 daqiqa yordamchi jim turadi.
