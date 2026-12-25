import asyncio, json, os, re, sqlite3
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
                           WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton,
                           LabeledPrice, PreCheckoutQuery)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN = int(os.environ["ADMIN_ID"])
WEBAPP = os.environ["WEBAPP_URL"]          # https manzil (index.html)
CARD = os.environ["CARD"]                  # Stars sotuvi uchun karta (qo'lda)

# Premium: Telegram belgilagan Stars narxlari. Boshqa raqam bo'lsa sovg'a qilinmaydi.
PREMIUM_STARS = {3: 1000, 6: 1500, 12: 2500}
# Stars: bot Stars'ni foydalanuvchiga o'zi bera olmaydi, shuning uchun qo'lda (karta) qoladi.
STAR_PRICE, MIN_STARS, MAX_STARS = 250, 50, 10000

db = sqlite3.connect("orders.db")
db.execute("""CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, user INTEGER,
  item TEXT, target TEXT, price INTEGER, status TEXT)""")
db.execute("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT)")
db.commit()
dp = Dispatcher()

def price_text(n): return f"{n:,}".replace(",", " ") + " so'm"

def remember(u):
    """Foydalanuvchi ID va username sini saqlaydi (sovg'a uchun kerak)."""
    if u.username:
        db.execute("INSERT INTO users(id,username) VALUES(?,?) "
                   "ON CONFLICT(id) DO UPDATE SET username=excluded.username",
                   (u.id, u.username.lower()))
        db.commit()

def user_id_by_username(username):
    row = db.execute("SELECT id FROM users WHERE username=?", (username.lower(),)).fetchone()
    return row[0] if row else None

@dp.message(CommandStart())
async def start(m: Message):
    remember(m.from_user)
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[[
        KeyboardButton(text="🛒 Do'konni ochish", web_app=WebAppInfo(url=WEBAPP))]])
    await m.answer("Premium va Stars do'koniga xush kelibsiz!", reply_markup=kb)

@dp.message(F.web_app_data)
async def order(m: Message, bot: Bot):
    remember(m.from_user)
    try:                                   # narx faqat serverda hisoblanadi
        d = json.loads(m.web_app_data.data)
        target, qty = d["username"].lstrip("@"), int(d["qty"])
        assert re.fullmatch(r"\w{4,32}", target, re.ASCII)
        if d["type"] == "premium":
            assert qty in PREMIUM_STARS
            item, price = f"Premium {qty} oy", PREMIUM_STARS[qty]
        else:
            assert d["type"] == "stars" and MIN_STARS <= qty <= MAX_STARS
            item, price = f"{qty} Stars", qty * STAR_PRICE
    except (ValueError, KeyError, AssertionError, AttributeError, TypeError):
        return await m.answer("Buyurtmada xato bor. Qaytadan urinib ko'ring.")

    if d["type"] == "premium" and user_id_by_username(target) is None:
        return await m.answer(f"@{target} botga hali /start yubormagan. U avval botni ochsin, "
                              "keyin buyurtma bering.")

    cur = db.execute("INSERT INTO orders(user,item,target,price,status) VALUES(?,?,?,?,'new')",
                     (m.from_user.id, item, target, price))
    db.commit()
    oid = cur.lastrowid

    if d["type"] == "premium":
        # Avtomatik yo'l: Stars to'lovi, so'ng pre_checkout va successful_payment
        await bot.send_invoice(
            chat_id=m.chat.id,
            title=item,
            description=f"@{target} uchun Telegram Premium obunasi",
            payload=f"prem:{oid}",
            currency="XTR",
            prices=[LabeledPrice(label=item, amount=price)],
        )
        return

    await m.answer(f"Buyurtma #{oid}: {item} → @{target}\n"
                   f"To'lov: {price_text(price)}\nKarta: {CARD}\n\nTo'lovdan so'ng chek rasmini yuboring.")

@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    try:
        oid = int(q.invoice_payload.split(":")[-1])
    except ValueError:
        return await q.answer(ok=False, error_message="Buyurtma topilmadi.")
    row = db.execute("SELECT status,target,price FROM orders WHERE id=?", (oid,)).fetchone()
    ok = bool(row) and row[0] == "new" and user_id_by_username(row[1]) is not None \
         and q.total_amount == row[2]
    if ok:
        await q.answer(ok=True)
    else:
        await q.answer(ok=False, error_message="Buyurtma eskirgan. Qaytadan buyurtma bering.")

@dp.message(F.successful_payment)
async def paid(m: Message, bot: Bot):
    sp = m.successful_payment
    oid = int(sp.invoice_payload.split(":")[-1])
    row = db.execute("SELECT item,target,price,status FROM orders WHERE id=?", (oid,)).fetchone()
    if not row or row[3] != "new":
        await bot.refund_star_payment(user_id=m.from_user.id,
                                      telegram_payment_charge_id=sp.telegram_payment_charge_id)
        return await m.answer("Buyurtma topilmadi, to'lov qaytarildi.")
    item, target, price, _ = row
    months = int(item.split()[1])
    recipient = user_id_by_username(target)
    try:
        await bot.gift_premium_subscription(user_id=recipient, month_count=months, star_count=price)
    except Exception as e:
        db.execute("UPDATE orders SET status='check' WHERE id=?", (oid,))
        db.commit()
        await bot.refund_star_payment(user_id=m.from_user.id,
                                      telegram_payment_charge_id=sp.telegram_payment_charge_id)
        await bot.send_message(ADMIN, f"⚠️ #{oid} {item} → @{target} berilmadi: {e}. To'lov qaytarildi.")
        return await m.answer("Xatolik yuz berdi, to'lov qaytarildi. Admin bilan bog'laning.")
    db.execute("UPDATE orders SET status='done' WHERE id=?", (oid,))
    db.commit()
    await m.answer(f"Buyurtma #{oid} bajarildi ✅ @{target} ga {item} berildi.")
    await bot.send_message(ADMIN, f"✅ #{oid} {item} → @{target} avtomatik berildi ({price} ⭐).")

@dp.message(F.photo)
async def receipt(m: Message, bot: Bot):
    remember(m.from_user)
    # Faqat qo'lda to'lanadigan Stars buyurtmalari uchun chek qabul qilinadi
    row = db.execute("SELECT id,item,target,price FROM orders WHERE user=? AND status='new' "
                     "AND item LIKE '% Stars' ORDER BY id DESC", (m.from_user.id,)).fetchone()
    if not row:
        return await m.answer("Avval do'kondan buyurtma bering.")
    oid, item, target, price = row
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yuborildi", callback_data=f"done:{oid}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"no:{oid}")]])
    await bot.send_photo(ADMIN, m.photo[-1].file_id, reply_markup=kb,
                         caption=f"#{oid} {item} → @{target}\n{price_text(price)}")
    db.execute("UPDATE orders SET status='check' WHERE id=?", (oid,))
    db.commit()
    await m.answer("Chek qabul qilindi. Admin tekshirmoqda.")

@dp.callback_query(F.data.regexp(r"^(done|no):\d+$"))
async def decide(c: CallbackQuery, bot: Bot):
    if c.from_user.id != ADMIN:
        return await c.answer("Ruxsat yo'q")
    action, oid = c.data.split(":")
    row = db.execute("SELECT user FROM orders WHERE id=? AND status='check'", (oid,)).fetchone()
    if not row:
        return await c.answer("Allaqachon hal qilingan")
    db.execute("UPDATE orders SET status=? WHERE id=?", (action, oid))
    db.commit()
    text = "bajarildi ✅" if action == "done" else "rad etildi ❌ Admin bilan bog'laning: @abdulazizz444"
    await bot.send_message(row[0], f"Buyurtma #{oid} {text}")
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Saqlandi")

async def main():
    await dp.start_polling(Bot(TOKEN))

if __name__ == "__main__":
    asyncio.run(main())
