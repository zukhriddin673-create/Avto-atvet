import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    KeyboardButton as KB,
    Message,
    ReplyKeyboardMarkup as RKM,
)
from aiohttp import web

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

TOKEN = os.getenv("BOT_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "10000"))
ADMIN_CONTACT = "@coalfmcrwwqxcrr"
STATS_FILE = Path(os.getenv("STATS_FILE", "bot_stats.json"))


def parse_admin_ids() -> set[int]:
    ids: set[int] = set()
    for part in os.getenv("ADMIN_IDS", "").replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


ADMIN_IDS: set[int] = parse_admin_ids()

START_TEXT = (
    "👋 Сәлеметсіз бе!\n\n"
    "Біз тапсырыспен Telegram-бот ашып береміз. Сізге сату боты, клиентке жауап беретін бот, "
    "өтінім қабылдайтын бот, админ-таратуы бар бот немесе жеке идеяңызға сай бот керек болса — "
    "жинаймыз, қосамыз, тапсырамыз.\n\n"
    "Төмендегі батырмадан таңдаңыз:"
)

ORDER_TEXT = (
    "🤖 Сәлеметсіз бе! Мен сізге әртүрлі Telegram-бот ашып беремін.\n\n"
    "Бағасы (шамамен):\n"
    "• Қарапайым бот (мәзір, сұрақ-жауап) — 5 000–10 000 ₸\n"
    "• Клиент + өтінім + админ тарату — 10 000–25 000 ₸\n"
    "• Күрделі / жеке тапсырыс — келісім бойынша\n\n"
    "1/3: Атыңызды жазыңыз (тоқтату: «❌ Болдырмау»):"
)

PRICES_TEXT = (
    "📋 Бот түрлері мен бағасы:\n\n"
    "1. Визитка / FAQ бот — 5 000–10 000 ₸\n"
    "2. Клиентке жауап беретін + өтінім + тарату бот — 10 000–25 000 ₸\n"
    "3. Арнайы / интеграциясы бар бот — жеке есеп\n\n"
    "Нақты баға функциясы мен мәтініне қарай айтылады."
)

FAQ_TEXT = (
    "❓ Жиі сұрақтар:\n\n"
    "• Төлем: келіскеннен кейін (Kaspi / аударым).\n"
    "• Мерзім: қарапайымы тез, күрделісі бөлек айтылады.\n"
    "• Өтінім: «🤖 Маған да бот ашып бер» арқылы жіберсеңіз, админ жекесіне түседі."
)

HELP_TEXT = (
    "ℹ️ Көмек:\n"
    "• «🤖 Маған да бот ашып бер» — баға көру және тапсырыс беру.\n"
    "• «📋 Бот түрлері мен баға» — тарифтер.\n"
    "• «❓ Сұрақ-жауап» — шарттар.\n"
    f"Ақау болса: {ADMIN_CONTACT}\n"
    "Командалар: /start, /help, /admin"
)

STATS_LOCK = asyncio.Lock()
BROADCAST_WAITING: set[int] = set()
TICKET_STATE: dict[int, dict[str, str]] = {}


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def load_stats() -> dict:
    default = {"users": {}, "total_tickets": 0, "total_broadcasts": 0}
    if not STATS_FILE.exists():
        return default
    try:
        data = json.loads(STATS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("users", {})
            data.setdefault("total_tickets", 0)
            data.setdefault("total_broadcasts", 0)
            return data
    except Exception:
        logging.exception("STATS_LOAD_FAILED")
    return default


STATS: dict = load_stats()


def save_stats() -> None:
    try:
        tmp = STATS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(STATS, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STATS_FILE)
    except Exception:
        logging.exception("STATS_SAVE_FAILED")


async def record_user(user_id: int, username: str | None = None) -> None:
    async with STATS_LOCK:
        uid = str(user_id)
        now = datetime.now(timezone.utc).isoformat()
        entry = STATS["users"].get(uid, {})
        entry.setdefault("first_seen", now)
        entry["last_seen"] = now
        if username:
            entry["username"] = username
        STATS["users"][uid] = entry
        save_stats()


async def record_ticket() -> None:
    async with STATS_LOCK:
        STATS["total_tickets"] = int(STATS.get("total_tickets", 0)) + 1
        save_stats()


async def record_broadcast() -> None:
    async with STATS_LOCK:
        STATS["total_broadcasts"] = int(STATS.get("total_broadcasts", 0)) + 1
        save_stats()


def is_admin(user_id: int | None) -> bool:
    return bool(user_id and user_id in ADMIN_IDS)


def main_menu() -> RKM:
    return RKM(
        keyboard=[
            [KB(text="🤖 Маған да бот ашып бер")],
            [KB(text="📋 Бот түрлері мен баға"), KB(text="❓ Сұрақ-жауап")],
        ],
        resize_keyboard=True,
    )


def admin_menu() -> RKM:
    return RKM(
        keyboard=[
            [KB(text="📢 Барлығына хабарлама жіберу")],
            [KB(text="🏠 Басты мәзір")],
        ],
        resize_keyboard=True,
    )


def cancel_menu(text: str = "❌ Болдырмау") -> RKM:
    return RKM(keyboard=[[KB(text=text)]], resize_keyboard=True)


dp = Dispatcher()


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    uid = message.from_user.id
    TICKET_STATE.pop(uid, None)
    BROADCAST_WAITING.discard(uid)
    await record_user(uid, message.from_user.username)
    await message.answer(START_TEXT, reply_markup=main_menu())


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    await message.answer(HELP_TEXT, reply_markup=main_menu())


@dp.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    user = message.from_user
    await record_user(user.id, user.username)
    if not is_admin(user.id):
        await message.answer(f"Тек админге. Байланыс: {ADMIN_CONTACT}", reply_markup=main_menu())
        return
    today = _today_key()
    today_users = sum(1 for u in STATS["users"].values() if str(u.get("last_seen", "")).startswith(today))
    await message.answer(
        f"📊 Админ панель\n"
        f"• Қолданушылар: {len(STATS['users'])}\n"
        f"• Бүгін белсенді: {today_users}\n"
        f"• Өтінімдер: {STATS['total_tickets']}\n"
        f"• Таратулар: {STATS['total_broadcasts']}",
        reply_markup=admin_menu(),
    )


@dp.message(F.text == "🏠 Басты мәзір")
async def go_home(message: Message) -> None:
    uid = message.from_user.id
    TICKET_STATE.pop(uid, None)
    BROADCAST_WAITING.discard(uid)
    await message.answer("Басты мәзір:", reply_markup=main_menu())


@dp.message(F.text == "📋 Бот түрлері мен баға")
async def show_prices(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    await message.answer(PRICES_TEXT, reply_markup=main_menu())


@dp.message(F.text == "❓ Сұрақ-жауап")
async def show_faq(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    await message.answer(FAQ_TEXT, reply_markup=main_menu())


@dp.message(F.text == "🤖 Маған да бот ашып бер")
async def start_order(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    TICKET_STATE[message.from_user.id] = {"step": "name"}
    await message.answer(ORDER_TEXT, reply_markup=cancel_menu())


@dp.message(F.text == "❌ Болдырмау")
async def cancel_all(message: Message) -> None:
    uid = message.from_user.id
    TICKET_STATE.pop(uid, None)
    BROADCAST_WAITING.discard(uid)
    await message.answer("Тоқтатылды.", reply_markup=main_menu())


@dp.message(F.text == "📢 Барлығына хабарлама жіберу")
async def start_broadcast(message: Message) -> None:
    if not is_admin(message.from_user.id):
        await message.answer(f"Рұқсат жоқ. Админ: {ADMIN_CONTACT}", reply_markup=main_menu())
        return
    BROADCAST_WAITING.add(message.from_user.id)
    await message.answer("Тарататын мәтінді жаз:", reply_markup=cancel_menu("❌ Таратуды тоқтату"))


@dp.message(F.text == "❌ Таратуды тоқтату")
async def stop_broadcast(message: Message) -> None:
    BROADCAST_WAITING.discard(message.from_user.id)
    await message.answer("Тарату тоқтатылды.", reply_markup=admin_menu())


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return

    user = message.from_user
    uid = user.id
    await record_user(uid, user.username)

    if uid in BROADCAST_WAITING and is_admin(uid):
        BROADCAST_WAITING.discard(uid)
        sent = failed = 0
        status = await message.answer("📤 Тарату басталды...")
        for target_id in [int(k) for k in STATS["users"].keys()]:
            try:
                await message.bot.send_message(target_id, text)
                sent += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.05)
        await record_broadcast()
        await status.edit_text(f"✅ Бітті. Жетті: {sent}, қате: {failed}")
        await message.answer("Админ панель:", reply_markup=admin_menu())
        return

    ticket = TICKET_STATE.get(uid)
    if ticket:
        step = ticket["step"]
        if step == "name":
            ticket["name"] = text
            ticket["step"] = "phone"
            await message.answer("2/3: Телефон нөміріңізді немесе @username жазыңыз:", reply_markup=cancel_menu())
            return
        if step == "phone":
            ticket["phone"] = text
            ticket["step"] = "desc"
            await message.answer("3/3: Қандай бот керек екенін жазыңыз:", reply_markup=cancel_menu())
            return
        if step == "desc":
            TICKET_STATE.pop(uid, None)
            await record_ticket()
            uname = f"@{user.username}" if user.username else "жоқ"
            report = (
                "🆕 Жаңа бот тапсырысы!\n"
                f"Аты: {ticket['name']}\n"
                f"Байланыс: {ticket['phone']}\n"
                f"ID: {uid} ({uname})\n"
                f"Тапсырыс: {text}"
            )
            for admin_id in ADMIN_IDS:
                try:
                    await message.bot.send_message(admin_id, report)
                except Exception:
                    logging.exception("ADMIN_NOTIFY_FAILED id=%s", admin_id)
            await message.answer("✅ Өтінім қабылданды! Жақында хабарласамыз.", reply_markup=main_menu())
            return

    await message.answer("Бот аштыру үшін «🤖 Маған да бот ашып бер» батырмасын басыңыз.", reply_markup=main_menu())


async def health_check(request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def main() -> None:
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN missing")
    bot = Bot(token=TOKEN)
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
