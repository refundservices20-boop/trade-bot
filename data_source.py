"""Источники свечей.

У Pocket Option нет официального API. Здесь используется неофициальная
библиотека BinaryOptionsToolsV2, которая подключается к их websocket по SSID
из браузера. Её интерфейс меняется от версии к версии — если get_candles
упадёт, смотри README библиотеки и поправь метод candles() ниже.
"""
import math
import random
import time

from analysis import Candle


class DemoSource:
    """Случайное блуждание — только чтобы проверить, что бот запускается.
    Сигналы на этих данных ничего не значат."""

    def __init__(self):
        self._price: dict[str, float] = {}

    async def candles(self, asset: str, period: int, count: int) -> list[Candle]:
        p = self._price.get(asset, 1.1000)
        now = int(time.time()) // period * period
        out = []
        for i in range(count):
            o = p
            c = o * (1 + random.gauss(0, 0.0004))
            h = max(o, c) * (1 + abs(random.gauss(0, 0.0002)))
            l = min(o, c) * (1 - abs(random.gauss(0, 0.0002)))
            out.append(Candle(now - (count - i) * period, o, h, l, c))
            p = c
        self._price[asset] = p
        return out

    async def price(self, asset: str) -> float:
        return (await self.candles(asset, 60, 1))[-1].close


class PocketOptionSource:
    def __init__(self, ssid: str):
        from BinaryOptionsToolsV2.pocketoption import PocketOptionAsync
        self.api = PocketOptionAsync(ssid)

    @staticmethod
    def _norm(raw) -> list[Candle]:
        out = []
        for r in raw:
            g = r.get if isinstance(r, dict) else (lambda k, d=None: getattr(r, k, d))
            t = g("time") or g("timestamp") or 0
            if isinstance(t, str):  # бывает ISO-строка
                from datetime import datetime
                t = datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
            out.append(Candle(int(t), float(g("open")), float(g("high")),
                              float(g("low")), float(g("close"))))
        out.sort(key=lambda c: c.time)
        return out

    async def candles(self, asset: str, period: int, count: int) -> list[Candle]:
        # offset — глубина истории в секундах
        raw = await self.api.get_candles(asset, period, period * count)
        return self._norm(raw)[-count:]

    async def price(self, asset: str) -> float:
        return (await self.candles(asset, 5, 3))[-1].close


def make_source(ssid: str | None):
    return PocketOptionSource(ssid) if ssid else DemoSource()
