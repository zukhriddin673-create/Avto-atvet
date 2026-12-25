import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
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
    "👋 Сәлеметсіз бе! Бот ашу бағасы 5 000 ₸-ден басталады.\n"
    "Здравствуйте! Создать бот — цена от 5 000 ₸.\n\n"
    "Мысалдар / Примеры:\n"
    "• Клиентке жауап беретін бот — 5 000–7 000 ₸\n"
    "  Бот для ответов клиентам — 5 000–7 000 ₸\n"
    "• Өтінім қабылдайтын бот — 7 000–12 000 ₸\n"
    "  Бот для приёма заявок — 7 000–12 000 ₸\n\n"
    "  Немесе өзіңізге керек боты жазыңыз:"
)

ORDER_TEXT = (
    "🤖 Бот ашу бағасы 5 000 ₸-ден басталады\n"
    "Создать бот — цена от 5 000 ₸\n\n"
    "1/3: Атыңызды жазыңыз\n"
    "Напишите ваше имя:"
)

PRICES_TEXT = (
    "📋 Бот мысалдары мен бағасы / Примеры ботов и цены:\n\n"
    "1. Клиентке жауап беретін бот — 5 000–7 000 ₸\n"
    "   Бот для ответов клиентам — 5 000–7 000 ₸\n\n"
    "2. Өтінім қабылдайтын бот — 7 000–12 000 ₸\n"
    "   Бот для приёма заявок — 7 000–12 000 ₸\n\n"
    "3. Тауар / қызмет көрсететін бот — 12 000–20 000 ₸\n"
    "   Бот-каталог товаров или услуг — 12 000–20 000 ₸\n\n"
    "4. Немесе өздеріңізге унайтын бот айтыңыздар қандай бот юолсажа стей береміз қыйындығына байланысты ақщасын аламыз \n\n"
)

FAQ_TEXT = (
    "❓ Жиі сұрақтар / Частые вопросы:\n\n"
    "• Төлем: Kaspi немесе аударым.\n"
    "  Оплата: Kaspi или перевод.\n"
    "• Ботты өзіңіздің атыңызға және мәтініңізге жасап береміз.\n"
    "  Сделаем бота под ваш бизнес и ваши тексты."
)

HELP_TEXT = (
    "ℹ️ Көмек / Помощь:\n"
    "• Бот аштыру үшін төмендегі батырманы басыңыз.\n"
    "  Чтобы заказать бота, нажмите кнопку ниже.\n"
    f"Байланыс / Связь: {ADMIN_CONTACT}"
)

BTN_ORDER = "🤖 Бот ашу (5 000 ₸) / Создать бот (5 000 ₸)"
BTN_PRICES = "📋 Бот мысалдары / Примеры"
BTN_FAQ = "❓ Сұрақ-жауап / FAQ"
BTN_CANCEL = "❌ Болдырмау / Отмена"
BTN_HOME = "🏠 Басты мәзір / Меню"
BTN_BROADCAST = "📢 Тарату / Рассылка"
BTN_STOP_BROADCAST = "❌ Таратуды тоқтату / Стоп"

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
            [KB(text=BTN_ORDER)],
            [KB(text=BTN_PRICES), KB(text=BTN_FAQ)],
        ],
        resize_keyboard=True,
    )


def admin_menu() -> RKM:
    return RKM(
        keyboard=[
            [KB(text=BTN_BROADCAST)],
            [KB(text=BTN_HOME)],
        ],
        resize_keyboard=True,
    )


def cancel_menu(text: str = BTN_CANCEL) -> RKM:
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
        await message.answer(
            f"Тек админге / Только для админа: {ADMIN_CONTACT}",
            reply_markup=main_menu(),
        )
        return
    today = _today_key()
    today_users = sum(1 for u in STATS["users"].values() if str(u.get("last_seen", "")).startswith(today))
    await message.answer(
        "📊 Админ панель / Админ-панель\n"
        f"• Қолданушылар / Пользователи: {len(STATS['users'])}\n"
        f"• Бүгін белсенді / Сегодня: {today_users}\n"
        f"• Өтінімдер / Заявки: {STATS['total_tickets']}\n"
        f"• Таратулар / Рассылки: {STATS['total_broadcasts']}",
        reply_markup=admin_menu(),
    )


@dp.message(F.text == BTN_HOME)
async def go_home(message: Message) -> None:
    uid = message.from_user.id
    TICKET_STATE.pop(uid, None)
    BROADCAST_WAITING.discard(uid)
    await message.answer("Басты мәзір / Главное меню:", reply_markup=main_menu())


@dp.message(F.text == BTN_PRICES)
async def show_prices(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    await message.answer(PRICES_TEXT, reply_markup=main_menu())


@dp.message(F.text == BTN_FAQ)
async def show_faq(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    await message.answer(FAQ_TEXT, reply_markup=main_menu())


@dp.message(F.text == BTN_ORDER)
async def start_order(message: Message) -> None:
    await record_user(message.from_user.id, message.from_user.username)
    TICKET_STATE[message.from_user.id] = {"step": "name"}
    await message.answer(ORDER_TEXT, reply_markup=cancel_menu())


@dp.message(F.text == BTN_CANCEL)
async def cancel_all(message: Message) -> None:
    uid = message.from_user.id
    TICKET_STATE.pop(uid, None)
    BROADCAST_WAITING.discard(uid)
    await message.answer("Тоқтатылды / Отменено.", reply_markup=main_menu())


@dp.message(F.text == BTN_BROADCAST)
async def start_broadcast(message: Message) -> None:
    if not is_admin(message.from_user.id):
        await message.answer(f"Рұқсат жоқ / Нет доступа: {ADMIN_CONTACT}", reply_markup=main_menu())
        return
    BROADCAST_WAITING.add(message.from_user.id)
    await message.answer(
        "Тарататын мәтінді жаз / Напишите текст рассылки:",
        reply_markup=cancel_menu(BTN_STOP_BROADCAST),
    )


@dp.message(F.text == BTN_STOP_BROADCAST)
async def stop_broadcast(message: Message) -> None:
    BROADCAST_WAITING.discard(message.from_user.id)
    await message.answer("Тарату тоқтатылды / Рассылка отменена.", reply_markup=admin_menu())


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
        status = await message.answer("📤 Тарату басталды / Рассылка запущена...")
        for target_id in [int(k) for k in STATS["users"].keys()]:
            try:
                await message.bot.send_message(target_id, text)
                sent += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.05)
        await record_broadcast()
        await status.edit_text(f"✅ Дайын / Готово. Жетті: {sent}, қате: {failed}")
        await message.answer("Админ панель / Админ-панель:", reply_markup=admin_menu())
        return

    ticket = TICKET_STATE.get(uid)
    if ticket:
        step = ticket["step"]
        if step == "name":
            ticket["name"] = text
            ticket["step"] = "phone"
            await message.answer(
                "2/3: Телефон немесе @username\nТелефон или @username:",
                reply_markup=cancel_menu(),
            )
            return
        if step == "phone":
            ticket["phone"] = text
            ticket["step"] = "desc"
            await message.answer(
                "3/3: Мысалы: «Клиентке жауап беретін бот (5 000–7 000 ₸)» "
                "немесе өзің қалаған ботты жаз\n"
                "Например: «Бот для ответов клиентам» или напишите бота, который хотите сами:",
                reply_markup=cancel_menu(),
            )
            return
        if step == "desc":
            TICKET_STATE.pop(uid, None)
            await record_ticket()
            uname = f"@{user.username}" if user.username else "жоқ"
            report = (
                "🆕 Жаңа бот тапсырысы / Новая заявка!\n"
                f"Аты / Имя: {ticket['name']}\n"
                f"Байланыс / Контакт: {ticket['phone']}\n"
                f"ID: {uid} ({uname})\n"
                f"Тапсырыс / Заказ: {text}"
            )
            for admin_id in ADMIN_IDS:
                try:
                    await message.bot.send_message(admin_id, report)
                except Exception:
                    logging.exception("ADMIN_NOTIFY_FAILED id=%s", admin_id)
            await message.answer(
                "✅ Өтінім қабылданды! Жақында хабарласамыз.\n"
                "Заявка принята! Скоро свяжемся.",
                reply_markup=main_menu(),
            )
            return

    await message.answer(
        "«🤖 Бот ашу (5 000 ₸) / Создать бот (5 000 ₸)» батырмасын басыңыз.",
        reply_markup=main_menu(),
    )


async def health_check(request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def main() -> None:
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN missing")
    bot = Bot(token=TOKEN)
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Басты мәзір / Меню"),
            BotCommand(command="help", description="Көмек / Помощь"),
        ]
    )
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
