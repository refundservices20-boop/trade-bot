"""Технический анализ свечей: индикаторы + итоговый сигнал с силой.

Чистый Python, без внешних зависимостей.
"""
from dataclasses import dataclass


@dataclass
class Candle:
    time: int
    open: float
    high: float
    low: float
    close: float


@dataclass
class Signal:
    direction: str      # "UP" / "DOWN" / "NEUTRAL"
    strength: int       # 0..100
    price: float
    details: list[str]  # пояснения по каждому индикатору
    readings: dict | None = None  # структурированные данные для Mini App


# ---------- индикаторы ----------

def ema(values: list[float], period: int) -> list[float]:
    k = 2 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def sma(values: list[float], period: int) -> float:
    return sum(values[-period:]) / period


def rsi(closes: list[float], period: int = 14) -> float:
    gains, losses = [], []
    for a, b in zip(closes[:-1], closes[1:]):
        d = b - a
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    # сглаживание Уайлдера
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_g = (avg_g * (period - 1) + g) / period
        avg_l = (avg_l * (period - 1) + l) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100 - 100 / (1 + rs)


def macd(closes: list[float]) -> tuple[float, float]:
    fast, slow = ema(closes, 12), ema(closes, 26)
    line = [f - s for f, s in zip(fast, slow)]
    signal = ema(line, 9)
    return line[-1], signal[-1]


def bollinger(closes: list[float], period: int = 20, mult: float = 2.0):
    window = closes[-period:]
    mid = sum(window) / period
    std = (sum((x - mid) ** 2 for x in window) / period) ** 0.5
    return mid - mult * std, mid, mid + mult * std


def stochastic(candles: list[Candle], period: int = 14, smooth: int = 3) -> float:
    ks = []
    for i in range(len(candles) - smooth + 1, len(candles) + 1):
        w = candles[i - period:i]
        hi = max(c.high for c in w)
        lo = min(c.low for c in w)
        ks.append(50.0 if hi == lo else (w[-1].close - lo) / (hi - lo) * 100)
    return sum(ks) / len(ks)


# ---------- итоговый сигнал ----------

MIN_CANDLES = 50


def analyze(candles: list[Candle]) -> Signal:
    if len(candles) < MIN_CANDLES:
        raise ValueError(f"Нужно минимум {MIN_CANDLES} свечей, получено {len(candles)}")

    closes = [c.close for c in candles]
    price = closes[-1]
    votes: list[tuple[float, float]] = []   # (голос -1..+1, вес)
    details: list[str] = []

    # 1. Тренд: EMA 9 / 21
    e9, e21 = ema(closes, 9)[-1], ema(closes, 21)[-1]
    v = 1 if e9 > e21 else -1
    votes.append((v, 1.5))
    details.append(f"EMA9/21: {'вверх ↑' if v > 0 else 'вниз ↓'}")

    # 2. RSI (перекупленность / перепроданность)
    r = rsi(closes)
    if r < 30:
        v = 1
    elif r > 70:
        v = -1
    else:
        v = (50 - r) / 40 * 0.5   # слабый голос в нейтральной зоне
    votes.append((v, 1.0))
    details.append(f"RSI14: {r:.1f}")

    # 3. MACD
    m_line, m_sig = macd(closes)
    v = 1 if m_line > m_sig else -1
    votes.append((v, 1.2))
    details.append(f"MACD: {'бычий' if v > 0 else 'медвежий'}")

    # 4. Bollinger
    lo, mid, hi = bollinger(closes)
    if price <= lo:
        v = 1
    elif price >= hi:
        v = -1
    else:
        v = 0
    votes.append((v, 0.8))
    pos = "у нижней границы" if v > 0 else "у верхней границы" if v < 0 else "внутри канала"
    details.append(f"Bollinger: {pos}")

    # 5. Stochastic
    st = stochastic(candles)
    v = 1 if st < 20 else -1 if st > 80 else 0
    votes.append((v, 0.8))
    details.append(f"Stoch: {st:.1f}")

    # 6. Последние 3 свечи (импульс)
    last = candles[-3:]
    ups = sum(1 for c in last if c.close > c.open)
    v = (ups - 1.5) / 1.5
    votes.append((v, 0.7))
    details.append(f"Свечи: {ups}/3 бычьих")

    total_w = sum(w for _, w in votes)
    score = sum(v * w for v, w in votes) / total_w  # -1..+1
    strength = round(abs(score) * 100)

    if strength < 20:
        direction = "NEUTRAL"
    else:
        direction = "UP" if score > 0 else "DOWN"

    recent = candles[-20:]
    readings = {
        "trend": {"dir": "up" if e9 > e21 else "down",
                  "spark": [round(x, 6) for x in closes[-30:]]},
        "levels": {"support": min(c.low for c in recent),
                   "resistance": max(c.high for c in recent),
                   "price": price},
        "move5": {"pct": (price - closes[-6]) / closes[-6] * 100},
        "momentum": [round((c.close - c.open) / c.open * 1e4, 2) for c in candles[-12:]],
        "rsi": round(r, 1),
        "stoch": round(st, 1),
        "macd": "bull" if m_line > m_sig else "bear",
        "bollinger": "low" if price <= lo else "high" if price >= hi else "mid",
        "score": round(score, 3),
    }
    return Signal(direction=direction, strength=strength, price=price,
                  details=details, readings=readings)
