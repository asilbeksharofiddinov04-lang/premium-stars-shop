import asyncio, json, os, re, sqlite3
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
                           WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN = int(os.environ["ADMIN_ID"])
WEBAPP = os.environ["WEBAPP_URL"]          # https manzil (index.html)
CARD = os.environ["CARD"]                  # to'lov qabul qiladigan karta

# Narxlar so'mda. O'zingiznikiga o'zgartiring (index.html dagini ham).
PREMIUM = {3: 170000, 6: 230000, 12: 400000}
STAR_PRICE, MIN_STARS, MAX_STARS = 250, 50, 10000

db = sqlite3.connect("orders.db")
db.execute("""CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, user INTEGER,
  item TEXT, target TEXT, price INTEGER, status TEXT)""")
dp = Dispatcher()

def price_text(n): return f"{n:,}".replace(",", " ") + " so'm"

@dp.message(CommandStart())
async def start(m: Message):
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[[
        KeyboardButton(text="🛒 Do'konni ochish", web_app=WebAppInfo(url=WEBAPP))]])
    await m.answer("Premium va Stars do'koniga xush kelibsiz!", reply_markup=kb)

@dp.message(F.web_app_data)
async def order(m: Message):
    try:                                   # narx faqat serverda hisoblanadi
        d = json.loads(m.web_app_data.data)
        target, qty = d["username"].lstrip("@"), int(d["qty"])
        assert re.fullmatch(r"\w{4,32}", target, re.ASCII)
        if d["type"] == "premium":
            item, price = f"Premium {qty} oy", PREMIUM[qty]
        else:
            assert d["type"] == "stars" and MIN_STARS <= qty <= MAX_STARS
            item, price = f"{qty} Stars", qty * STAR_PRICE
    except (ValueError, KeyError, AssertionError, AttributeError, TypeError):
        return await m.answer("Buyurtmada xato bor. Qaytadan urinib ko'ring.")
    cur = db.execute("INSERT INTO orders(user,item,target,price,status) VALUES(?,?,?,?,'new')",
                     (m.from_user.id, item, target, price))
    db.commit()
    await m.answer(f"Buyurtma #{cur.lastrowid}: {item} → @{target}\n"
                   f"To'lov: {price_text(price)}\nKarta: {CARD}\n\nTo'lovdan so'ng chek rasmini yuboring.")

@dp.message(F.photo)
async def receipt(m: Message, bot: Bot):
    row = db.execute("SELECT id,item,target,price FROM orders WHERE user=? AND status='new' "
                     "ORDER BY id DESC", (m.from_user.id,)).fetchone()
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
    text = "bajarildi ✅" if action == "done" else "rad etildi ❌ Admin bilan bog'laning."
    await bot.send_message(row[0], f"Buyurtma #{oid} {text}")
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Saqlandi")

async def main():
    await dp.start_polling(Bot(TOKEN))

if __name__ == "__main__":
    asyncio.run(main())
