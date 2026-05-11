import asyncio
import logging
import sqlite3
import random
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)
 
# ==================== НАСТРОЙКИ ====================
BOT_TOKEN = "8761949663:AAHBFzRG2u_hxVdSU5cpZShpgyUaybNzo3U"
ADMIN_ID = 5782652474
SUPPORT_USERNAME = "@fatless_ru"
VPN_LINK = "https://sub.epsiquad.com/scX2Yw-8mEnk7QfwwGQsZc6vVeJHnpZZ"
PROXY_LINK = "tg://proxy?server=193.222.99.58&port=443&secret=7i-PgW2qjdsQNiof9t_yVwZoZHJlemthLmZhoZHJlemthLmZhoZHJlemthLmZhoZHJlemthLmZhbi5mYXRueg=="
SBP_PHONE = "+7 916 957 69 48"
SBP_BANK = "Озон Банк"
VPN_SBP_AMOUNT = "156 рублей"
PROXY_SBP_AMOUNT = "20 рублей"
CRYPTO_WALLET = "TJEn1zvNDSsPF9f9uFEoDuRZHxYLVSWZNq"
VPN_CRYPTO_AMOUNT = "2 USDT (TRC-20)"
PROXY_CRYPTO_AMOUNT = "0.2 USDT (TRC-20)"
MENU_PHOTO_URL = "https://images.unsplash.com/photo-1555066931-4365d14bab8c?w=800&q=80"
HAPP_URL = "https://apps.apple.com/app/happ-proxy-utility/id6504287215"
STREISAND_URL = "https://apps.apple.com/app/streisand/id6450534064"
SPIN_LIMIT = 4
 
# Состояния ConversationHandler (только для сценариев с фото/скрином)
WAIT_PROOF     = 1
WAIT_BROADCAST = 2
WAIT_GIVE_VPN  = 3
WAIT_REVOKE    = 4
 
# Состояние "написать юзеру" — через user_data, не ConversationHandler
# admin_state: None | "write_id" | "write_msg"
 
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)
 
 
# ==================== БД (один коннект, WAL) ====================
_db: sqlite3.Connection | None = None
 
def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = sqlite3.connect("subscriptions.db", check_same_thread=False)
        _db.execute("PRAGMA journal_mode=WAL")
        _db.execute("PRAGMA synchronous=NORMAL")
    return _db
 
 
def init_db():
    db().executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id   INTEGER PRIMARY KEY,
            username  TEXT DEFAULT '',
            full_name TEXT DEFAULT '',
            joined_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS subscriptions (
            user_id       INTEGER PRIMARY KEY,
            vpn_until     TEXT,
            proxy_forever INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS spin_attempts (
            user_id INTEGER PRIMARY KEY,
            date    TEXT,
            count   INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS vpn_access_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER,
            username    TEXT DEFAULT '',
            full_name   TEXT DEFAULT '',
            accessed_at TEXT
        );
    """)
    db().commit()
 
 
# ---------- пользователи ----------
def is_new_user(uid: int) -> bool:
    return db().execute("SELECT 1 FROM users WHERE user_id=?", (uid,)).fetchone() is None
 
def register_user(uid: int, username: str, full_name: str):
    db().execute(
        "INSERT OR IGNORE INTO users VALUES (?,?,?,?)",
        (uid, username or "", full_name or "", datetime.now().strftime("%Y-%m-%d"))
    )
    db().commit()
 
def get_all_users() -> list[int]:
    return [r[0] for r in db().execute("SELECT user_id FROM users").fetchall()]
 
 
# ---------- подписки ----------
def get_sub(uid: int):
    return db().execute(
        "SELECT vpn_until, proxy_forever FROM subscriptions WHERE user_id=?", (uid,)
    ).fetchone()
 
def has_active_vpn(uid: int) -> bool:
    sub = get_sub(uid)
    if not sub or not sub[0]:
        return False
    return datetime.strptime(sub[0], "%Y-%m-%d") >= datetime.now()
 
def set_vpn(uid: int) -> str:
    until = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
    db().execute(
        "INSERT INTO subscriptions(user_id,vpn_until) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET vpn_until=excluded.vpn_until",
        (uid, until)
    )
    db().commit()
    return until
 
def set_proxy(uid: int):
    db().execute(
        "INSERT INTO subscriptions(user_id,proxy_forever) VALUES(?,1) "
        "ON CONFLICT(user_id) DO UPDATE SET proxy_forever=1",
        (uid,)
    )
    db().commit()
 
def revoke_vpn(uid: int):
    db().execute("UPDATE subscriptions SET vpn_until=NULL WHERE user_id=?", (uid,))
    db().commit()
 
def revoke_proxy(uid: int):
    db().execute("UPDATE subscriptions SET proxy_forever=0 WHERE user_id=?", (uid,))
    db().commit()
 
def get_active_vpn_subs():
    today = datetime.now().strftime("%Y-%m-%d")
    return db().execute(
        "SELECT s.user_id, s.vpn_until, u.username, u.full_name "
        "FROM subscriptions s LEFT JOIN users u ON s.user_id=u.user_id "
        "WHERE s.vpn_until >= ? ORDER BY s.vpn_until ASC",
        (today,)
    ).fetchall()
 
 
# ---------- лог VPN ----------
def log_vpn(uid: int, username: str, full_name: str):
    db().execute(
        "INSERT INTO vpn_access_log(user_id,username,full_name,accessed_at) VALUES(?,?,?,?)",
        (uid, username or "", full_name or "", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    )
    db().commit()
 
def get_vpn_log(limit=20):
    return db().execute(
        "SELECT user_id,username,full_name,accessed_at FROM vpn_access_log "
        "ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
 
 
# ---------- спин ----------
def spins_today(uid: int) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    row = db().execute("SELECT date,count FROM spin_attempts WHERE user_id=?", (uid,)).fetchone()
    return 0 if (not row or row[0] != today) else row[1]
 
def inc_spin(uid: int):
    today = datetime.now().strftime("%Y-%m-%d")
    row = db().execute("SELECT date FROM spin_attempts WHERE user_id=?", (uid,)).fetchone()
    if not row or row[0] != today:
        db().execute("INSERT OR REPLACE INTO spin_attempts VALUES(?,?,1)", (uid, today))
    else:
        db().execute("UPDATE spin_attempts SET count=count+1 WHERE user_id=?", (uid,))
    db().commit()
 
 
# ==================== UI-ХЕЛПЕРЫ ====================
def mk(rows): return InlineKeyboardMarkup(rows)
def btn(text, cb=None, url=None):
    return InlineKeyboardButton(text, callback_data=cb, url=url)
 
BACK_BTN   = btn("🏠 Главное меню", cb="back_start")
PANEL_BTN  = btn("◀️ В панель", cb="dev_panel")
CANCEL_BTN = btn("❌ Отмена", cb="dev_panel")
 
 
def vpn_key_text(until_fmt=None, days_left=None) -> str:
    header = f"✅ Активна до: {until_fmt} (осталось {days_left} дн.)\n\n" if until_fmt else ""
    return (
        f"{header}"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🔑 Ваш VPN-ключ:\n\n"
        f"`{VPN_LINK}`\n\n"
        "👆 Нажмите на ключ чтобы скопировать\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "📲 Как подключиться:\n"
        "1️⃣ Скачайте приложение\n"
        "2️⃣ Скопируйте ключ\n"
        "3️⃣ Вставьте в приложение и нажмите «Подключить» ✅"
    )
 
def vpn_apps_kb() -> InlineKeyboardMarkup:
    return mk([
        [btn("📱 Happ (рекомендуем)", url=HAPP_URL)],
        [btn("📱 Streisand", url=STREISAND_URL)],
        [btn(f"🆘 Поддержка {SUPPORT_USERNAME}", url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}")],
        [BACK_BTN],
    ])
 
def main_kb(uid=None) -> InlineKeyboardMarkup:
    rows = [
        [btn("🔌 Подключить VPN", cb="connect_vpn")],
        [btn("🔒 Прокси Telegram", cb="connect_proxy")],
        [btn("🎰 Выбить скидку", cb="spin_discount")],
        [btn("🔄 Перезапустить", cb="restart_bot")],
    ]
    if uid == ADMIN_ID:
        rows.append([btn("⚙️ Панель админа", cb="dev_panel")])
    return mk(rows)
 
def main_text() -> str:
    return (
        "👋 Добро пожаловать!\n"
        "Обеспечьте себе безопасный интернет\n\n"
        "⚡️ Локации VPN:\n"
        "🇩🇪 Германия — 5 Гбит/с\n"
        "🇷🇺 Москва — 1 Гбит/с\n"
        "🇫🇮 Финляндия — 5 Гбит/с\n"
        "🇳🇱 Нидерланды — 5 Гбит/с\n"
        "🇺🇸 США — 5 Гбит/с\n"
        "🇸🇪 Швеция — 1 Гбит/с"
    )
 
 
async def edit_or_send(query, text: str, keyboard, parse_mode="Markdown"):
    """Редактирует сообщение (caption или text) без лишних исключений."""
    try:
        await query.edit_message_caption(caption=text, reply_markup=keyboard, parse_mode=parse_mode)
        return
    except Exception:
        pass
    try:
        await query.edit_message_text(text, reply_markup=keyboard, parse_mode=parse_mode)
    except Exception:
        pass
 
 
async def send_menu(target, context, is_query=True, uid=None):
    text = main_text()
    kb = main_kb(uid)
    if is_query:
        try:
            await target.edit_message_caption(caption=text, reply_markup=kb)
            return
        except Exception:
            pass
        try:
            await target.edit_message_text(text, reply_markup=kb)
            return
        except Exception:
            pass
        try:
            await target.message.delete()
        except Exception:
            pass
        try:
            await target.message.chat.send_photo(photo=MENU_PHOTO_URL, caption=text, reply_markup=kb)
        except Exception:
            await target.message.chat.send_message(text, reply_markup=kb)
    else:
        try:
            await target.reply_photo(photo=MENU_PHOTO_URL, caption=text, reply_markup=kb)
        except Exception:
            await target.reply_text(text, reply_markup=kb)
 
 
# ==================== /start ====================
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    new = is_new_user(user.id)
    register_user(user.id, user.username, user.full_name)
    if new:
        try:
            await ctx.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"👤 *Новый пользователь!*\n\nИмя: {user.full_name}\n"
                     f"Username: @{user.username or 'нет'}\nID: `{user.id}`",
                parse_mode="Markdown"
            )
        except Exception:
            pass
    await send_menu(update.message, ctx, is_query=False, uid=user.id)
 
 
async def restart_bot(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer("🔄")
    uid = update.effective_user.id
    try:
        await q.message.delete()
    except Exception:
        pass
    try:
        await ctx.bot.send_photo(chat_id=uid, photo=MENU_PHOTO_URL,
                                 caption=main_text(), reply_markup=main_kb(uid))
    except Exception:
        await ctx.bot.send_message(chat_id=uid, text=main_text(), reply_markup=main_kb(uid))
    return ConversationHandler.END
 
 
async def back_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    # Сбрасываем любой admin-стейт
    ctx.user_data.pop("admin_state", None)
    ctx.user_data.pop("write_target_id", None)
    await send_menu(q, ctx, is_query=True, uid=update.effective_user.id)
    return ConversationHandler.END
 
 
# ==================== VPN ====================
async def connect_vpn(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    user = update.effective_user
 
    if has_active_vpn(user.id):
        sub = get_sub(user.id)
        until_dt = datetime.strptime(sub[0], "%Y-%m-%d")
        days_left = (until_dt - datetime.now()).days
        until_fmt = until_dt.strftime("%d.%m.%Y")
        log_vpn(user.id, user.username, user.full_name)
        text = "🔌 *Ваш VPN*\n\n" + vpn_key_text(until_fmt, days_left)
        await edit_or_send(q, text, vpn_apps_kb())
        return
 
    ctx.user_data["product"] = "vpn"
    await edit_or_send(q,
        "🔌 *Подключить VPN*\n\n"
        "⚡️ Высокоскоростной VPN с серверами в 6 странах\n"
        "📅 Срок подписки: *30 дней*\n\n"
        "Выберите способ оплаты:",
        mk([
            [btn("💳 СБП", cb="pay_sbp")],
            [btn("₿ Крипта", cb="pay_crypto")],
            [BACK_BTN],
        ])
    )
 
 
# ==================== ПРОКСИ ====================
async def connect_proxy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    sub = get_sub(update.effective_user.id)
 
    if sub and sub[1]:
        await edit_or_send(q,
            "✅ *У вас активный прокси Telegram!*\n♾ Срок: *Бессрочно*\n\nНажмите для подключения:",
            mk([[btn("🔒 Подключить прокси", url=PROXY_LINK)], [BACK_BTN]])
        )
        return
 
    ctx.user_data["product"] = "proxy"
    await edit_or_send(q,
        "🔒 *Прокси Telegram*\n\nСтабильный прокси\n📅 Срок: *Бессрочно* ♾\n\nВыберите способ оплаты:",
        mk([
            [btn("💳 СБП", cb="pay_sbp")],
            [btn("₿ Крипта", cb="pay_crypto")],
            [BACK_BTN],
        ])
    )
 
 
# ==================== ОПЛАТА ====================
async def pay_sbp(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    product = ctx.user_data.get("product", "vpn")
    amount = ctx.user_data.pop("discount_sbp_amount", None) or (VPN_SBP_AMOUNT if product == "vpn" else PROXY_SBP_AMOUNT)
    ctx.user_data.pop("discount_crypto_amount", None)
    await edit_or_send(q,
        f"💳 *Оплата по СБП*\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 *Номер:*\n`{SBP_PHONE}`\n"
        f"🏦 *Банк:* {SBP_BANK}\n"
        f"💵 *Сумма:* {amount}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"После оплаты нажмите «Оплатил» и пришлите скриншот",
        mk([
            [btn("✅ Оплатил — отправить чек", cb="paid")],
            [btn("◀️ Назад", cb=f"connect_{product}")],
            [BACK_BTN],
        ])
    )
 
 
async def pay_crypto(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    product = ctx.user_data.get("product", "vpn")
    amount = ctx.user_data.pop("discount_crypto_amount", None) or (VPN_CRYPTO_AMOUNT if product == "vpn" else PROXY_CRYPTO_AMOUNT)
    ctx.user_data.pop("discount_sbp_amount", None)
    await edit_or_send(q,
        f"₿ *Оплата криптовалютой*\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👛 *Адрес:*\n`{CRYPTO_WALLET}`\n\n"
        f"💵 *Сумма:* {amount}\n"
        f"🔗 *Сеть:* USDT TRC-20\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"После оплаты нажмите «Оплатил» и пришлите скриншот",
        mk([
            [btn("✅ Оплатил — отправить чек", cb="paid")],
            [btn("◀️ Назад", cb=f"connect_{product}")],
            [BACK_BTN],
        ])
    )
 
 
# ==================== ЧЕК ====================
async def paid(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await edit_or_send(q,
        "📸 *Отправьте скриншот* подтверждения оплаты\n\nОбычно активируем за несколько минут.",
        mk([[btn("❌ Отмена", cb="cancel_proof")]])
    )
    return WAIT_PROOF
 
 
async def cancel_proof(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await send_menu(q, ctx, is_query=True, uid=update.effective_user.id)
    return ConversationHandler.END
 
 
async def receive_proof(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    photo = update.message.photo
    if not photo:
        await update.message.reply_text("❗ Пришлите именно фотографию (скриншот).")
        return WAIT_PROOF
 
    product = ctx.user_data.get("product", "vpn")
    label = "VPN (156₽/мес)" if product == "vpn" else "Прокси (20₽/бессрочно)"
    caption = (
        f"💰 Новая оплата!\n\n📦 {label}\n"
        f"👤 {user.full_name}\n🆔 {user.id}\n📛 @{user.username or 'нет'}"
    )
    kb = mk([[
        btn("✅ Подтвердить", cb=f"approve_{product}_{user.id}"),
        btn("❌ Отклонить",  cb=f"reject_{product}_{user.id}"),
    ]])
    try:
        await ctx.bot.send_photo(chat_id=ADMIN_ID, photo=photo[-1].file_id,
                                 caption=caption, reply_markup=kb)
    except Exception as e:
        logger.error(f"Ошибка отправки чека: {e}")
 
    await update.message.reply_text(
        "✅ Скриншот получен! Ожидайте подтверждения.",
        reply_markup=mk([[BACK_BTN]])
    )
    return ConversationHandler.END
 
 
# ==================== РЕШЕНИЕ АДМИНА ====================
async def admin_decision(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    await q.answer("Обрабатываю...")
 
    parts = q.data.split("_", 2)
    if len(parts) < 3:
        return
    action, product, uid = parts[0], parts[1], int(parts[2])
 
    if action == "approve":
        if product == "vpn":
            until = set_vpn(uid)
            until_dt = datetime.strptime(until, "%Y-%m-%d")
            until_fmt = until_dt.strftime("%d.%m.%Y")
            days_left = (until_dt - datetime.now()).days
            vpn_text = (
                "🎉 *Спасибо за покупку VPN!*\n\n"
                + vpn_key_text(until_fmt, days_left)
                + "\n\n📲 *Приложения:* Happ или Streisand"
            )
            try:
                await ctx.bot.send_photo(chat_id=uid, photo=MENU_PHOTO_URL,
                                         caption=vpn_text, reply_markup=vpn_apps_kb(), parse_mode="Markdown")
            except Exception:
                await ctx.bot.send_message(chat_id=uid, text=vpn_text,
                                           reply_markup=vpn_apps_kb(), parse_mode="Markdown")
            new_cap = (q.message.caption or "") + f"\n\n✅ VPN до {until_fmt}"
        else:
            set_proxy(uid)
            proxy_kb = mk([
                [btn("🔒 Подключить прокси", url=PROXY_LINK)],
                [btn(f"🆘 {SUPPORT_USERNAME}", url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}")],
                [BACK_BTN],
            ])
            try:
                await ctx.bot.send_photo(chat_id=uid, photo=MENU_PHOTO_URL,
                                         caption="🎉 *Спасибо за покупку прокси!*\n\n♾ Срок: *Бессрочно*\n\nПодключайтесь:",
                                         reply_markup=proxy_kb, parse_mode="Markdown")
            except Exception:
                await ctx.bot.send_message(chat_id=uid,
                                           text="🎉 Прокси активирован! Нажмите кнопку для подключения.",
                                           reply_markup=proxy_kb)
            new_cap = (q.message.caption or "") + "\n\n✅ Прокси (бессрочно)"
 
        try:
            await q.edit_message_caption(caption=new_cap)
        except Exception:
            pass
 
    elif action == "reject":
        await ctx.bot.send_message(
            chat_id=uid,
            text=f"❌ Оплата не подтверждена.\n\nПроверьте данные и попробуйте снова.\nВопросы: {SUPPORT_USERNAME}",
            reply_markup=mk([[btn("🔄 Попробовать снова", cb=f"connect_{product}")], [BACK_BTN]])
        )
        try:
            await q.edit_message_caption(caption=(q.message.caption or "") + "\n\n❌ Отклонено")
        except Exception:
            pass
 
 
# ==================== АННУЛИРОВАНИЕ ИЗ СПИСКА ====================
async def cb_revoke_vpn(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    uid = int(q.data.split("_")[2])
    revoke_vpn(uid)
    await q.answer("✅ VPN аннулирован", show_alert=True)
    try:
        await ctx.bot.send_message(
            chat_id=uid,
            text=f"⚠️ Ваша VPN-подписка аннулирована.\n\nВопросы: {SUPPORT_USERNAME}",
            reply_markup=mk([[btn(f"🆘 {SUPPORT_USERNAME}", url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}")]]),
        )
    except Exception:
        pass
    try:
        orig = q.message.text or q.message.caption or ""
        try:
            await q.edit_message_caption(caption=orig + "\n\n🚫 [АННУЛИРОВАНО]")
        except Exception:
            await q.edit_message_text(orig + "\n\n🚫 [АННУЛИРОВАНО]")
    except Exception:
        pass
 
 
# ==================== СПИН ====================
async def spin_discount(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = update.effective_user.id
    is_admin = uid == ADMIN_ID
    attempts = spins_today(uid)
 
    if not is_admin and attempts >= SPIN_LIMIT:
        await q.answer(f"❌ Лимит {SPIN_LIMIT} попыток в день. Возвращайся завтра!", show_alert=True)
        return
 
    await q.answer()
    inc_spin(uid)
    remaining = "∞" if is_admin else max(0, SPIN_LIMIT - attempts - 1)
 
    frames = [random.randint(1, 20) for _ in range(12)]
    discount = random.randint(1, 20)
    ctx.user_data["discount"] = discount
 
    spin_kb = mk([[btn("⏳ Крутится...", cb="noop")]])
    for val in frames:
        txt = (
            f"🎰 *Крутим барабан...*\n\n"
            f"┌─────────────┐\n│    *{val:>2}%*        │\n└─────────────┘\n\n"
            f"Осталось попыток: {remaining}"
        )
        try:
            await q.edit_message_caption(caption=txt, reply_markup=spin_kb, parse_mode="Markdown")
        except Exception:
            try:
                await q.edit_message_text(txt, reply_markup=spin_kb, parse_mode="Markdown")
            except Exception:
                pass
        await asyncio.sleep(0.17)
 
    vpn_price   = round(156 * (1 - discount / 100))
    proxy_price = round(20  * (1 - discount / 100))
    result = (
        f"🎉 *Вы выбили скидку {discount}%!*\n\n"
        f"┌──────────────────┐\n│  🏆  *{discount}% СКИДКА*  🏆  │\n└──────────────────┘\n\n"
        f"💰 Цены со скидкой:\n"
        f"🔌 VPN — *{vpn_price} руб/мес*\n"
        f"🔒 Прокси — *{proxy_price} руб*\n\n"
        f"🎯 Осталось попыток: *{remaining}*"
    )
    rows = [
        [btn(f"🔌 VPN за {vpn_price} руб", cb="discount_buy_vpn")],
        [btn(f"🔒 Прокси за {proxy_price} руб", cb="discount_buy_proxy")],
    ]
    if is_admin or (isinstance(remaining, int) and remaining > 0):
        rows.append([btn("🎰 Крутить ещё", cb="spin_discount")])
    rows.append([BACK_BTN])
    try:
        await q.edit_message_caption(caption=result, reply_markup=mk(rows), parse_mode="Markdown")
    except Exception:
        await q.edit_message_text(result, reply_markup=mk(rows), parse_mode="Markdown")
 
 
async def discount_buy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    product = "vpn" if "vpn" in q.data else "proxy"
    ctx.user_data["product"] = product
    discount = ctx.user_data.get("discount", 0)
 
    if product == "vpn":
        sbp_price = round(156 * (1 - discount / 100))
        crypto_price = round(2 * (1 - discount / 100) * 100) / 100
    else:
        sbp_price = round(20 * (1 - discount / 100))
        crypto_price = round(0.2 * (1 - discount / 100) * 100) / 100
 
    ctx.user_data["discount_sbp_amount"] = f"{sbp_price} рублей (скидка {discount}%)"
    ctx.user_data["discount_crypto_amount"] = f"{crypto_price} USDT TRC-20 (скидка {discount}%)"
 
    label = "VPN" if product == "vpn" else "прокси"
    try:
        await q.edit_message_caption(
            caption=f"🎉 *Покупка {label} со скидкой {discount}%*\n\n"
                    f"💳 СБП: *{sbp_price} руб*\n₿ Крипта: *{crypto_price} USDT*\n\nВыберите способ:",
            reply_markup=mk([[btn("💳 СБП", cb="pay_sbp")], [btn("₿ Крипта", cb="pay_crypto")], [BACK_BTN]]),
            parse_mode="Markdown"
        )
    except Exception:
        await q.edit_message_text(
            f"🎉 *Покупка {label} со скидкой {discount}%*\n\n"
            f"💳 СБП: *{sbp_price} руб*\n₿ Крипта: *{crypto_price} USDT*\n\nВыберите способ:",
            reply_markup=mk([[btn("💳 СБП", cb="pay_sbp")], [btn("₿ Крипта", cb="pay_crypto")], [BACK_BTN]]),
            parse_mode="Markdown"
        )
 
 
# ==================== ПАНЕЛЬ АДМИНИСТРАТОРА ====================
def panel_text_kb():
    subs = get_active_vpn_subs()
    all_u = get_all_users()
    proxy_cnt = db().execute("SELECT COUNT(*) FROM subscriptions WHERE proxy_forever=1").fetchone()[0]
    soon = sum(
        1 for _, vu, _, _ in subs
        if (datetime.strptime(vu, "%Y-%m-%d") - datetime.now()).days <= 7
    )
    conv = round(len(subs) / len(all_u) * 100, 1) if all_u else 0
    revenue = len(subs) * 156 + proxy_cnt * 20
 
    text = (
        "🛠 *ПАНЕЛЬ АДМИНИСТРАТОРА*\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👥 Пользователей: *{len(all_u)}*\n"
        f"🔌 Активных VPN: *{len(subs)}*  ⚠️ истекают: *{soon}*\n"
        f"🔒 Прокси: *{proxy_cnt}*\n"
        f"📈 Конверсия: *{conv}%*\n"
        f"💰 Доход: *~{revenue} ₽/мес*\n\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )
    kb = mk([
        [btn("📢 Рассылка всем",         cb="admin_broadcast")],
        [btn("✉️ Написать пользователю", cb="admin_write_user")],
        [btn("🎁 Выдать VPN бесплатно",  cb="admin_give_vpn")],
        [btn("🚫 Аннулировать подписку", cb="admin_revoke_start")],
        [btn("📋 Активные VPN",          cb="dev_list_vpn")],
        [btn("👁 Лог входов VPN",        cb="admin_vpn_log")],
        [BACK_BTN],
    ])
    return text, kb
 
 
async def dev_panel_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    await q.answer()
    # Сбрасываем любой стейт написания
    ctx.user_data.pop("admin_state", None)
    ctx.user_data.pop("write_target_id", None)
    text, kb = panel_text_kb()
    try:
        await q.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
    except Exception:
        try:
            await q.edit_message_caption(caption=text, reply_markup=kb, parse_mode="Markdown")
        except Exception:
            await q.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")
 
 
async def dev_panel_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    ctx.user_data.pop("admin_state", None)
    ctx.user_data.pop("write_target_id", None)
    text, kb = panel_text_kb()
    await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")
 
 
# ==================== СПИСОК АКТИВНЫХ VPN ====================
async def dev_list_vpn(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    await q.answer()
 
    subs = get_active_vpn_subs()
    if not subs:
        try:
            await q.message.delete()
        except Exception:
            pass
        await q.message.chat.send_message(
            "📋 Активных VPN нет.",
            reply_markup=mk([[PANEL_BTN]])
        )
        return
 
    PAGE = 10
    page = ctx.user_data.get("vpn_page", 0)
    total = max(1, (len(subs) + PAGE - 1) // PAGE)
    page = max(0, min(page, total - 1))
    chunk = subs[page * PAGE:(page + 1) * PAGE]
 
    text = f"📋 Активные VPN (стр. {page+1}/{total}):\n\n"
    rows = []
    for uid, vu, username, full_name in chunk:
        ref = f"@{username}" if username else (full_name or str(uid))
        text += f"👤 {ref} (`{uid}`)\n⏳ До: {vu}\n\n"
        rows.append([btn(f"🚫 {ref[:22]}", cb=f"revoke_vpn_{uid}")])
 
    nav = []
    if page > 0:          nav.append(btn("◀️", cb="vpn_prev"))
    if page < total - 1:  nav.append(btn("▶️", cb="vpn_next"))
    if nav: rows.append(nav)
    rows.append([PANEL_BTN])
 
    try:
        await q.message.delete()
    except Exception:
        pass
    await q.message.chat.send_message(text, reply_markup=mk(rows), parse_mode="Markdown")
 
 
async def vpn_page(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    await q.answer()
    p = ctx.user_data.get("vpn_page", 0)
    ctx.user_data["vpn_page"] = p + 1 if q.data == "vpn_next" else max(0, p - 1)
    await dev_list_vpn(update, ctx)
 
 
# ==================== ЛОГ ВХОДОВ VPN ====================
async def admin_vpn_log(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    await q.answer()
 
    logs = get_vpn_log(20)
    if not logs:
        text = "👁 *Лог входов VPN*\n\nПока никто не открывал VPN."
    else:
        text = "👁 *Последние 20 входов в VPN:*\n\n"
        for uid, username, full_name, accessed_at in logs:
            ref = f"@{username}" if username else (full_name or str(uid))
            text += f"👤 {ref} (`{uid}`)\n🕐 {accessed_at}\n\n"
 
    try:
        await q.message.delete()
    except Exception:
        pass
    await q.message.chat.send_message(text, reply_markup=mk([[PANEL_BTN]]), parse_mode="Markdown")
 
 
# ==================== НАПИСАТЬ ПОЛЬЗОВАТЕЛЮ (простая стейт-машина) ====================
# Используем ctx.user_data["admin_state"] вместо ConversationHandler
# Это надёжнее — нет конфликтов с другими хэндлерами
 
async def admin_write_user_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Нажата кнопка «Написать пользователю»."""
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return
    await q.answer()
    ctx.user_data["admin_state"] = "write_id"
    ctx.user_data.pop("write_target_id", None)
    await edit_or_send(q,
        "✉️ *Написать пользователю*\n\n"
        "Пришлите *ID* пользователя (только цифры):\n\n"
        "Для отмены — /admin",
        mk([[CANCEL_BTN]])
    )
 
 
async def admin_give_vpn_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Нажата кнопка «Выдать VPN»."""
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return ConversationHandler.END
    await q.answer()
    await edit_or_send(q,
        "🎁 *Выдать VPN бесплатно*\n\nПришлите ID пользователя:",
        mk([[CANCEL_BTN]])
    )
    return WAIT_GIVE_VPN
 
 
async def admin_give_vpn_msg(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return ConversationHandler.END
    kb = mk([[PANEL_BTN]])
    try:
        uid = int(update.message.text.strip())
        until = set_vpn(uid)
        until_dt = datetime.strptime(until, "%Y-%m-%d")
        days_left = (until_dt - datetime.now()).days
        until_fmt = until_dt.strftime("%d.%m.%Y")
        try:
            await ctx.bot.send_message(
                chat_id=uid,
                text="🎁 *Вам выдан бесплатный VPN!*\n\n" + vpn_key_text(until_fmt, days_left),
                reply_markup=vpn_apps_kb(), parse_mode="Markdown"
            )
            notif = "✅ Пользователь уведомлён."
        except Exception:
            notif = "⚠️ Не удалось уведомить пользователя."
        await update.message.reply_text(
            f"✅ VPN выдан `{uid}` до {until_fmt}\n{notif}", reply_markup=kb, parse_mode="Markdown"
        )
    except ValueError:
        await update.message.reply_text("❌ Неверный ID. Пришлите только цифры.", reply_markup=kb)
    return ConversationHandler.END
 
 
async def admin_revoke_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Нажата кнопка «Аннулировать подписку»."""
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return ConversationHandler.END
    await q.answer()
    await edit_or_send(q,
        "🚫 *Аннулировать подписку*\n\n"
        "Пришлите ID и тип:\n`123456789 vpn` или `123456789 proxy`",
        mk([[CANCEL_BTN]])
    )
    return WAIT_REVOKE
 
 
async def admin_revoke_msg(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return ConversationHandler.END
    kb = mk([[PANEL_BTN]])
    try:
        parts = update.message.text.strip().split()
        uid = int(parts[0])
        sub_type = parts[1].lower() if len(parts) > 1 else "vpn"
        if sub_type == "proxy":
            revoke_proxy(uid)
            label = "прокси"
        else:
            revoke_vpn(uid)
            label = "VPN"
        try:
            await ctx.bot.send_message(
                chat_id=uid,
                text=f"⚠️ Ваша подписка *{label}* аннулирована.\n\nВопросы: {SUPPORT_USERNAME}",
                parse_mode="Markdown"
            )
        except Exception:
            pass
        await update.message.reply_text(
            f"✅ Подписка {label} `{uid}` аннулирована.", reply_markup=kb, parse_mode="Markdown"
        )
    except (ValueError, IndexError):
        await update.message.reply_text(
            "❌ Формат: `123456789 vpn` или `123456789 proxy`", reply_markup=kb, parse_mode="Markdown"
        )
    return ConversationHandler.END
 
 
# ==================== РАССЫЛКА ====================
async def admin_broadcast_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if update.effective_user.id != ADMIN_ID:
        await q.answer("⛔", show_alert=True)
        return ConversationHandler.END
    await q.answer()
    try:
        await q.edit_message_text(
            "📢 *Рассылка*\n\nОтправьте текст, фото или видео — разошлём всем.\n\n/admin для отмены",
            reply_markup=mk([[btn("❌ Отмена", cb="back_start")]]),
            parse_mode="Markdown"
        )
    except Exception:
        try:
            await q.edit_message_caption(
                caption="📢 *Рассылка*\n\nОтправьте текст, фото или видео — разошлём всем.\n\n/admin для отмены",
                reply_markup=mk([[btn("❌ Отмена", cb="back_start")]]),
                parse_mode="Markdown"
            )
        except Exception:
            await q.message.reply_text("📢 Отправьте сообщение для рассылки:")
    return WAIT_BROADCAST
 
 
async def admin_broadcast_msg(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return ConversationHandler.END
    users = get_all_users()
    sent = fail = 0
    msg = update.message
    HEADER = "📢 *Сообщение от разработчика:*\n\n"
    await msg.reply_text(f"⏳ Рассылка для {len(users)} пользователей...")
 
    for uid in users:
        try:
            if msg.photo:
                await ctx.bot.send_photo(chat_id=uid, photo=msg.photo[-1].file_id,
                                         caption=HEADER + (msg.caption or ""), parse_mode="Markdown")
            elif msg.video:
                await ctx.bot.send_video(chat_id=uid, video=msg.video.file_id,
                                         caption=HEADER + (msg.caption or ""), parse_mode="Markdown")
            elif msg.sticker:
                await ctx.bot.send_message(chat_id=uid, text=HEADER.strip(), parse_mode="Markdown")
                await ctx.bot.send_sticker(chat_id=uid, sticker=msg.sticker.file_id)
            elif msg.animation:
                await ctx.bot.send_animation(chat_id=uid, animation=msg.animation.file_id,
                                             caption=HEADER + (msg.caption or ""), parse_mode="Markdown")
            elif msg.voice:
                await ctx.bot.send_message(chat_id=uid, text=HEADER.strip(), parse_mode="Markdown")
                await ctx.bot.send_voice(chat_id=uid, voice=msg.voice.file_id)
            elif msg.document:
                await ctx.bot.send_document(chat_id=uid, document=msg.document.file_id,
                                            caption=HEADER + (msg.caption or ""), parse_mode="Markdown")
            else:
                await ctx.bot.send_message(chat_id=uid, text=HEADER + (msg.text or ""),
                                           parse_mode="Markdown")
            sent += 1
        except Exception as e:
            fail += 1
            logger.warning(f"Рассылка {uid}: {e}")
 
    await msg.reply_text(
        f"✅ Готово!\n📤 Доставлено: {sent}\n❌ Не доставлено: {fail}",
        reply_markup=mk([[PANEL_BTN]])
    )
    return ConversationHandler.END
 
 
# ==================== ЕДИНЫЙ MessageHandler ДЛЯ НАПИСАНИЯ ====================
async def admin_message_router(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """
    Перехватывает сообщения администратора вне ConversationHandler.
    Обрабатывает 2-шаговую логику «написать пользователю».
    """
    if update.effective_user.id != ADMIN_ID:
        return
    state = ctx.user_data.get("admin_state")
    if not state:
        return
 
    msg = update.message
    kb = mk([[PANEL_BTN]])
 
    if state == "write_id":
        try:
            target_id = int(msg.text.strip())
            ctx.user_data["write_target_id"] = target_id
            ctx.user_data["admin_state"] = "write_msg"
            await msg.reply_text(
                f"✅ ID `{target_id}` принят.\n\nТеперь отправьте сообщение (текст, фото, видео, стикер — что угодно):\n\n/admin для отмены",
                parse_mode="Markdown",
                reply_markup=mk([[CANCEL_BTN]])
            )
        except ValueError:
            await msg.reply_text("❌ Это не ID. Пришлите только числовой ID пользователя.")
 
    elif state == "write_msg":
        target_id = ctx.user_data.get("write_target_id")
        if not target_id:
            ctx.user_data.pop("admin_state", None)
            await msg.reply_text("❌ Ошибка: ID не найден. Начните заново.", reply_markup=kb)
            return
 
        try:
            if msg.photo:
                await ctx.bot.send_photo(chat_id=target_id, photo=msg.photo[-1].file_id,
                                         caption=msg.caption or "")
            elif msg.video:
                await ctx.bot.send_video(chat_id=target_id, video=msg.video.file_id,
                                         caption=msg.caption or "")
            elif msg.sticker:
                await ctx.bot.send_sticker(chat_id=target_id, sticker=msg.sticker.file_id)
            elif msg.voice:
                await ctx.bot.send_voice(chat_id=target_id, voice=msg.voice.file_id)
            elif msg.document:
                await ctx.bot.send_document(chat_id=target_id, document=msg.document.file_id,
                                            caption=msg.caption or "")
            elif msg.animation:
                await ctx.bot.send_animation(chat_id=target_id, animation=msg.animation.file_id,
                                             caption=msg.caption or "")
            else:
                await ctx.bot.send_message(chat_id=target_id, text=msg.text or "")
 
            await msg.reply_text(
                f"✅ Сообщение доставлено пользователю `{target_id}`",
                reply_markup=kb, parse_mode="Markdown"
            )
        except Exception as e:
            await msg.reply_text(f"❌ Не удалось доставить: {e}", reply_markup=kb)
 
        ctx.user_data.pop("admin_state", None)
        ctx.user_data.pop("write_target_id", None)
 
 
# ==================== ЗАПУСК ====================
def main():
    init_db()
 
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(True)
        .build()
    )
 
    # ConversationHandler только там, где нужно ждать сообщение с медиа (чек, рассылка, выдача, аннулирование)
    conv_proof = ConversationHandler(
        entry_points=[CallbackQueryHandler(paid, pattern="^paid$")],
        states={WAIT_PROOF: [MessageHandler(filters.ALL & ~filters.COMMAND, receive_proof)]},
        fallbacks=[CallbackQueryHandler(cancel_proof, pattern="^cancel_proof$")],
        per_message=False,
    )
    conv_broadcast = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_broadcast_cb, pattern="^admin_broadcast$")],
        states={WAIT_BROADCAST: [MessageHandler(filters.ALL & ~filters.COMMAND, admin_broadcast_msg)]},
        fallbacks=[
            CallbackQueryHandler(back_start, pattern="^back_start$"),
            CommandHandler("admin", dev_panel_cmd),
        ],
        per_message=False,
    )
    conv_give_vpn = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_give_vpn_cb, pattern="^admin_give_vpn$")],
        states={WAIT_GIVE_VPN: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_give_vpn_msg)]},
        fallbacks=[
            CallbackQueryHandler(dev_panel_cb, pattern="^dev_panel$"),
            CommandHandler("admin", dev_panel_cmd),
        ],
        per_message=False,
    )
    conv_revoke = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_revoke_cb, pattern="^admin_revoke_start$")],
        states={WAIT_REVOKE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_revoke_msg)]},
        fallbacks=[
            CallbackQueryHandler(dev_panel_cb, pattern="^dev_panel$"),
            CommandHandler("admin", dev_panel_cmd),
        ],
        per_message=False,
    )
 
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", dev_panel_cmd))
 
    # ConversationHandler-ы первыми
    app.add_handler(conv_proof)
    app.add_handler(conv_broadcast)
    app.add_handler(conv_give_vpn)
    app.add_handler(conv_revoke)
 
    # Callback-хэндлеры
    app.add_handler(CallbackQueryHandler(connect_vpn,      pattern="^connect_vpn$"))
    app.add_handler(CallbackQueryHandler(connect_proxy,    pattern="^connect_proxy$"))
    app.add_handler(CallbackQueryHandler(pay_sbp,          pattern="^pay_sbp$"))
    app.add_handler(CallbackQueryHandler(pay_crypto,       pattern="^pay_crypto$"))
    app.add_handler(CallbackQueryHandler(restart_bot,      pattern="^restart_bot$"))
    app.add_handler(CallbackQueryHandler(back_start,       pattern="^back_start$"))
    app.add_handler(CallbackQueryHandler(spin_discount,    pattern="^spin_discount$"))
    app.add_handler(CallbackQueryHandler(discount_buy,     pattern="^discount_buy_"))
    app.add_handler(CallbackQueryHandler(lambda u,c: u.callback_query.answer(), pattern="^noop$"))
 
    app.add_handler(CallbackQueryHandler(dev_panel_cb,     pattern="^dev_panel$"))
    app.add_handler(CallbackQueryHandler(dev_list_vpn,     pattern="^dev_list_vpn$"))
    app.add_handler(CallbackQueryHandler(vpn_page,         pattern="^vpn_(prev|next)$"))
    app.add_handler(CallbackQueryHandler(admin_vpn_log,    pattern="^admin_vpn_log$"))
 
    # Написать пользователю — через callback, затем обычный MessageHandler
    app.add_handler(CallbackQueryHandler(admin_write_user_cb, pattern="^admin_write_user$"))
 
    app.add_handler(CallbackQueryHandler(admin_decision,   pattern="^(approve|reject)_"))
    app.add_handler(CallbackQueryHandler(cb_revoke_vpn,    pattern="^revoke_vpn_"))
 
    # Роутер сообщений администратора (написать пользователю) — последним среди MessageHandler
    app.add_handler(MessageHandler(
        filters.Chat(ADMIN_ID) & ~filters.COMMAND,
        admin_message_router
    ))
 
    logger.info("Бот запущен...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
 
 
if __name__ == "__main__":
    main()
