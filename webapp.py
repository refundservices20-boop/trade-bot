"""HTTP-сервер для Telegram Mini App: отдаёт index.html и JSON API."""
import hashlib
import hmac
import json
import logging
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

from analysis import analyze

STATIC = Path(__file__).parent / "webapp"
TIMEFRAMES = {"15s": 15, "30s": 30, "1m": 60, "3m": 180, "5m": 300}


def check_init_data(init_data: str, bot_token: str) -> int | None:
    """Проверка подписи Telegram initData. Возвращает user_id или None."""
    try:
        data = dict(parse_qsl(init_data, strict_parsing=True))
        received = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, received):
            return None
        if time.time() - int(data.get("auth_date", 0)) > 86400:
            return None
        return int(json.loads(data["user"])["id"])
    except Exception:
        return None


def make_app(source, tracker, pairs, bot_token: str, dev: bool = False) -> web.Application:
    def user_id(req: web.Request) -> int:
        uid = check_init_data(req.headers.get("X-Init-Data", ""), bot_token)
        if uid is None:
            if dev:
                return 0
            raise web.HTTPUnauthorized(text="bad initData")
        return uid

    async def index(_):
        return web.FileResponse(STATIC / "index.html")

    async def api_pairs(_):
        return web.json_response({"pairs": pairs, "timeframes": list(TIMEFRAMES)})

    async def api_signal(req: web.Request):
        uid = user_id(req)
        pair = req.query.get("pair", pairs[0])
        tf = req.query.get("tf", "1m")
        if pair not in pairs or tf not in TIMEFRAMES:
            raise web.HTTPBadRequest(text="bad pair/tf")
        period = TIMEFRAMES[tf]
        try:
            sig = analyze(await source.candles(pair, period, 150))
        except Exception as e:
            logging.exception("analysis failed")
            return web.json_response({"error": str(e)}, status=502)
        if sig.direction != "NEUTRAL" and uid:
            tracker.add(uid, pair, sig.direction, sig.strength, sig.price, period)
        return web.json_response({
            "pair": pair, "tf": tf, "expiry": period,
            "direction": sig.direction, "strength": sig.strength,
            "price": sig.price, "details": sig.details, "readings": sig.readings,
            "time": int(time.time()),
        })

    async def api_stats(req: web.Request):
        return web.json_response(tracker.stats_json(user_id(req)))

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/api/pairs", api_pairs)
    app.router.add_get("/api/signal", api_signal)
    app.router.add_get("/api/stats", api_stats)
    return app
