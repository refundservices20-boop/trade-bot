import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

from analysis import analyze
from data_source import make_source
from tracker import Tracker

load_dotenv()
BOT_TOKEN = os.environ["BOT_TOKEN"]
PO_SSID = os.getenv("PO_SSID") or None
WEBAPP_URL = (os.getenv("WEBAPP_URL") or "").strip().rstrip("/") or None  # https-адрес Mini App
if WEBAPP_URL and not WEBAPP_URL.startswith("https://"):
    WEBAPP_URL = "https://" + WEBAPP_URL.removeprefix("http://")
WEB_PORT = int(os.getenv("PORT") or os.getenv("WEB_PORT", "8080"))  # PORT задают хостинги
DEV = os.getenv("DEV") == "1"                  # без проверки initData (для браузера)

PAIRS = ["EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDCAD_otc",
         "EURJPY_otc", "AUDUSD_otc", "USDCHF_otc", "EURGBP_otc"]
TIMEFRAMES = {"15s": 15, "30s": 30, "1m": 60, "3m": 180, "5m": 300}

source = make_source(PO_SSID)
tracker = Tracker(os.getenv("DB_PATH", "signals.db"))
dp = Dispatcher()

ARROWS = {"UP": "🟢 ВВЕРХ", "DOWN": "🔴 ВНИЗ", "NEUTRAL": "⚪️ НЕТ СИГНАЛА"}


def pairs_kb():
    kb = InlineKeyboardBuilder()
    if WEBAPP_URL:
        kb.button(text="📱 Открыть приложение", web_app=WebAppInfo(url=WEBAPP_URL))
    for p in PAIRS:
        kb.button(text=p.replace("_otc", " OTC"), callback_data=f"p:{p}")
    kb.adjust(*([1] if WEBAPP_URL else []), 2)
    return kb.as_markup()


def tf_kb(pair):
    kb = InlineKeyboardBuilder()
    for name in TIMEFRAMES:
        kb.button(text=name, callback_data=f"s:{pair}:{name}")
    kb.button(text="« Пары", callback_data="back")
    kb.adjust(5, 1)
    return kb.as_markup()


def strength_bar(s: int) -> str:
    filled = round(s / 10)
    return "▰" * filled + "▱" * (10 - filled)


@dp.message(Command("start"))
async def start(m: Message):
    mode = "Pocket Option" if PO_SSID else "ДЕМО (случайные данные)"
    await m.answer(
        f"Источник данных: <b>{mode}</b>\n\n"
        "Выбери пару, потом таймфрейм. Каждый сигнал автоматически проверяется "
        "после экспирации, реальная точность — в /stats.\n\n"
        "⚠️ OTC-котировки генерирует сам брокер. Это не прогноз и не совет.",
        reply_markup=pairs_kb())


@dp.message(Command("stats"))
async def stats(m: Message):
    await m.answer(tracker.stats(m.chat.id))


@dp.callback_query(F.data == "back")
async def back(c: CallbackQuery):
    await c.message.edit_text("Выбери пару:", reply_markup=pairs_kb())


@dp.callback_query(F.data.startswith("p:"))
async def pick_pair(c: CallbackQuery):
    pair = c.data[2:]
    await c.message.edit_text(f"{pair}: выбери таймфрейм (он же экспирация)",
                              reply_markup=tf_kb(pair))


@dp.callback_query(F.data.startswith("s:"))
async def do_signal(c: CallbackQuery):
    _, pair, tf = c.data.split(":")
    period = TIMEFRAMES[tf]
    await c.answer("Анализирую…")
    try:
        candles = await source.candles(pair, period, 150)
        sig = analyze(candles)
    except Exception as e:
        logging.exception("analysis failed")
        await c.message.answer(f"Ошибка получения данных: {e}")
        return

    text = (f"<b>{pair}</b> · {tf}\n"
            f"{ARROWS[sig.direction]}\n"
            f"Сила: {strength_bar(sig.strength)} {sig.strength}%\n"
            f"Цена: {sig.price:.5f}\n\n"
            + "\n".join("• " + d for d in sig.details))
    if sig.direction != "NEUTRAL":
        tracker.add(c.message.chat.id, pair, sig.direction, sig.strength,
                    sig.price, period)
        text += f"\n\n⏱ Проверю результат через {tf}."
    await c.message.answer(text, reply_markup=tf_kb(pair))


async def checker(bot: Bot):
    """Раз в секунду проверяет сигналы, у которых вышло время."""
    while True:
        for sig_id, chat_id, asset, direction, strength, entry in tracker.due():
            try:
                exit_price = await source.price(asset)
            except Exception:
                logging.exception("price fetch failed")
                continue
            res = tracker.resolve(sig_id, direction, entry, exit_price)
            icon = {"WIN": "✅", "LOSS": "❌", "DRAW": "➖"}[res]
            await bot.send_message(
                chat_id, f"{icon} {asset} {direction} ({strength}%): "
                         f"{entry:.5f} → {exit_price:.5f} — {res}")
        await asyncio.sleep(1)


async def main():
    logging.basicConfig(level=logging.INFO)
    from aiogram.client.default import DefaultBotProperties
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    asyncio.create_task(checker(bot))

    from aiohttp import web
    from webapp import make_app
    runner = web.AppRunner(make_app(source, tracker, PAIRS, BOT_TOKEN, DEV))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", WEB_PORT).start()
    logging.info("Mini App на http://0.0.0.0:%s", WEB_PORT)

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
