"""Технический анализ свечей: ~30 индикаторов, сгруппированных по типам,
с учётом режима рынка (тренд / флэт по ADX). Чистый Python.

Объёмные индикаторы (OBV, MFI, VWAP) не используются: у OTC-свечей
Pocket Option нет объёма.
"""
from dataclasses import dataclass, field

# ======================================================================
# Модели
# ======================================================================


@dataclass
class Candle:
    time: int
    open: float
    high: float
    low: float
    close: float


@dataclass
class Ind:
    name: str
    group: str      # trend / momentum / osc / vol / pattern
    vote: float     # -1 (вниз) .. +1 (вверх)
    text: str


@dataclass
class Signal:
    direction: str          # UP / DOWN / NEUTRAL
    strength: int           # 0..100
    price: float
    details: list[str]
    readings: dict | None = None
    indicators: list[Ind] = field(default_factory=list)


GROUPS = {
    "trend": "Тренд",
    "momentum": "Импульс",
    "osc": "Осцилляторы",
    "vol": "Волатильность",
    "pattern": "Свечные паттерны",
}

MIN_CANDLES = 60

# ======================================================================
# Базовые ряды
# ======================================================================


def sma_s(v: list[float], p: int) -> list[float | None]:
    out: list[float | None] = [None] * len(v)
    s = 0.0
    for i, x in enumerate(v):
        s += x
        if i >= p:
            s -= v[i - p]
        if i >= p - 1:
            out[i] = s / p
    return out


def ema_s(v: list[float], p: int) -> list[float]:
    k = 2 / (p + 1)
    out = [v[0]]
    for x in v[1:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def rma_s(v: list[float], p: int) -> list[float]:
    """Сглаживание Уайлдера."""
    out = [v[0]]
    for x in v[1:]:
        out.append((out[-1] * (p - 1) + x) / p)
    return out


def true_range(c: list[Candle]) -> list[float]:
    tr = [c[0].high - c[0].low]
    for prev, cur in zip(c[:-1], c[1:]):
        tr.append(max(cur.high - cur.low, abs(cur.high - prev.close),
                      abs(cur.low - prev.close)))
    return tr


def atr_s(c: list[Candle], p: int = 14) -> list[float]:
    return rma_s(true_range(c), p)


def rsi_s(closes: list[float], p: int = 14) -> list[float]:
    g = [0.0] + [max(b - a, 0) for a, b in zip(closes[:-1], closes[1:])]
    l = [0.0] + [max(a - b, 0) for a, b in zip(closes[:-1], closes[1:])]
    ag, al = rma_s(g, p), rma_s(l, p)
    return [100.0 if y == 0 else 100 - 100 / (1 + x / y) for x, y in zip(ag, al)]


def clamp(x: float, lo: float = -1, hi: float = 1) -> float:
    return max(lo, min(hi, x))


def hh(c: list[Candle], p: int) -> float:
    return max(x.high for x in c[-p:])


def ll(c: list[Candle], p: int) -> float:
    return min(x.low for x in c[-p:])


# ======================================================================
# Индикаторы. Каждый возвращает Ind.
# ======================================================================

# ---------- тренд ----------

def ind_ema_cross(c, cl):
    e9, e21 = ema_s(cl, 9)[-1], ema_s(cl, 21)[-1]
    v = 1 if e9 > e21 else -1
    return Ind("EMA 9/21", "trend", v, "быстрая выше" if v > 0 else "быстрая ниже")


def ind_ema50(c, cl):
    e = ema_s(cl, 50)[-1]
    v = 1 if cl[-1] > e else -1
    return Ind("EMA 50", "trend", v, "цена выше" if v > 0 else "цена ниже")


def ind_sma_ribbon(c, cl):
    s = [sma_s(cl, p)[-1] for p in (5, 10, 20, 30)]
    if s == sorted(s, reverse=True):
        return Ind("SMA лента 5-30", "trend", 1, "веер вверх")
    if s == sorted(s):
        return Ind("SMA лента 5-30", "trend", -1, "веер вниз")
    return Ind("SMA лента 5-30", "trend", 0, "перепутаны")


def ind_macd(c, cl):
    line = [a - b for a, b in zip(ema_s(cl, 12), ema_s(cl, 26))]
    sig = ema_s(line, 9)
    h, hp = line[-1] - sig[-1], line[-2] - sig[-2]
    v = (0.6 if h > 0 else -0.6) + (0.4 if h > hp else -0.4)
    return Ind("MACD 12/26/9", "trend", v,
               f"{'над' if h > 0 else 'под'} сигнальной, гистограмма {'растёт' if h > hp else 'падает'}")


def adx_di(c, p=14):
    up = [0.0] + [max(b.high - a.high, 0) if b.high - a.high > a.low - b.low else 0
                  for a, b in zip(c[:-1], c[1:])]
    dn = [0.0] + [max(a.low - b.low, 0) if a.low - b.low > b.high - a.high else 0
                  for a, b in zip(c[:-1], c[1:])]
    tr = rma_s(true_range(c), p)
    pdi = [100 * x / t if t else 0 for x, t in zip(rma_s(up, p), tr)]
    mdi = [100 * x / t if t else 0 for x, t in zip(rma_s(dn, p), tr)]
    dx = [100 * abs(a - b) / (a + b) if a + b else 0 for a, b in zip(pdi, mdi)]
    return rma_s(dx, p)[-1], pdi[-1], mdi[-1]


def ind_adx(c, cl):
    adx, pdi, mdi = adx_di(c)
    w = clamp((adx - 15) / 20, 0, 1)
    v = w if pdi > mdi else -w
    return Ind("ADX / DMI 14", "trend", v,
               f"ADX {adx:.0f}, +DI {pdi:.0f} / −DI {mdi:.0f}")


def ind_psar(c, cl, step=0.02, mx=0.2):
    up = c[1].close > c[0].close
    sar = c[0].low if up else c[0].high
    ep = c[0].high if up else c[0].low
    af = step
    for x in c[1:]:
        sar = sar + af * (ep - sar)
        if up:
            if x.low < sar:
                up, sar, ep, af = False, ep, x.low, step
            elif x.high > ep:
                ep, af = x.high, min(af + step, mx)
        else:
            if x.high > sar:
                up, sar, ep, af = True, ep, x.high, step
            elif x.low < ep:
                ep, af = x.low, min(af + step, mx)
    return Ind("Parabolic SAR", "trend", 1 if up else -1,
               "точки под ценой" if up else "точки над ценой")


def ind_supertrend(c, cl, p=10, m=3.0):
    atr = atr_s(c, p)
    up_trend = True
    fu = fl = None
    for i, x in enumerate(c):
        mid = (x.high + x.low) / 2
        bu, bl = mid + m * atr[i], mid - m * atr[i]
        if fu is None:
            fu, fl = bu, bl
            continue
        prev = c[i - 1].close
        fu = bu if bu < fu or prev > fu else fu
        fl = bl if bl > fl or prev < fl else fl
        if up_trend and x.close < fl:
            up_trend = False
        elif not up_trend and x.close > fu:
            up_trend = True
    return Ind("Supertrend 10/3", "trend", 1 if up_trend else -1,
               "зелёный" if up_trend else "красный")


def ind_ichimoku(c, cl):
    tenkan = (hh(c, 9) + ll(c, 9)) / 2
    kijun = (hh(c, 26) + ll(c, 26)) / 2
    old = c[:-26]
    span_a = ((max(x.high for x in old[-9:]) + min(x.low for x in old[-9:])) / 2 +
              (max(x.high for x in old[-26:]) + min(x.low for x in old[-26:])) / 2) / 2
    span_b = (max(x.high for x in old[-52:]) + min(x.low for x in old[-52:])) / 2 \
        if len(old) >= 52 else span_a
    top, bot = max(span_a, span_b), min(span_a, span_b)
    p = cl[-1]
    v = (0.5 if tenkan > kijun else -0.5) + (0.5 if p > top else -0.5 if p < bot else 0)
    where = "над облаком" if p > top else "под облаком" if p < bot else "в облаке"
    return Ind("Ichimoku", "trend", v,
               f"Тенкан {'выше' if tenkan > kijun else 'ниже'} Киджун, цена {where}")


def ind_aroon(c, cl, p=25):
    w = c[-(p + 1):]
    hi_i = max(range(len(w)), key=lambda i: w[i].high)
    lo_i = min(range(len(w)), key=lambda i: w[i].low)
    up = 100 * hi_i / p
    dn = 100 * lo_i / p
    return Ind("Aroon 25", "trend", clamp((up - dn) / 100),
               f"Up {up:.0f} / Down {dn:.0f}")


def ind_vortex(c, cl, p=14):
    vp = [abs(b.high - a.low) for a, b in zip(c[:-1], c[1:])][-p:]
    vm = [abs(b.low - a.high) for a, b in zip(c[:-1], c[1:])][-p:]
    tr = sum(true_range(c)[-p:]) or 1
    vip, vim = sum(vp) / tr, sum(vm) / tr
    return Ind("Vortex 14", "trend", clamp((vip - vim) * 4),
               f"VI+ {vip:.2f} / VI− {vim:.2f}")


def ind_trix(c, cl, p=15):
    t = ema_s(ema_s(ema_s(cl, p), p), p)
    r = (t[-1] - t[-2]) / t[-2] * 1e4
    rp = (t[-2] - t[-3]) / t[-3] * 1e4
    v = (0.6 if r > 0 else -0.6) + (0.4 if r > rp else -0.4)
    return Ind("TRIX 15", "trend", v, f"{r:+.3f}")


def ind_heikin(c, cl):
    ho, hc = (c[0].open + c[0].close) / 2, None
    colors = []
    for x in c:
        hc = (x.open + x.high + x.low + x.close) / 4
        colors.append(hc > ho)
        ho = (ho + hc) / 2
    last = colors[-3:]
    v = (sum(last) - 1.5) / 1.5
    return Ind("Heikin Ashi", "trend", v, f"{sum(last)}/3 зелёных")


def ind_linreg(c, cl, p=20):
    y = cl[-p:]
    n = len(y)
    mx, my = (n - 1) / 2, sum(y) / n
    slope = sum((i - mx) * (v - my) for i, v in enumerate(y)) / \
        sum((i - mx) ** 2 for i in range(n))
    atr = atr_s(c)[-1] or 1e-9
    v = clamp(slope * p / atr / 2)
    return Ind("Лин. регрессия 20", "trend", v,
               f"наклон {'вверх' if slope > 0 else 'вниз'}")


# ---------- импульс ----------

def ind_roc(c, cl, p=10):
    r = (cl[-1] - cl[-1 - p]) / cl[-1 - p] * 100
    atr_pct = atr_s(c)[-1] / cl[-1] * 100 or 1e-9
    return Ind("ROC 10", "momentum", clamp(r / atr_pct / 2), f"{r:+.3f}%")


def ind_momentum(c, cl, p=10):
    m = cl[-1] - cl[-1 - p]
    mp = cl[-2] - cl[-2 - p]
    v = (0.6 if m > 0 else -0.6) + (0.4 if m > mp else -0.4)
    return Ind("Momentum 10", "momentum", v, "растёт" if m > mp else "слабеет")


def ind_ao(c, cl):
    med = [(x.high + x.low) / 2 for x in c]
    a5, a34 = sma_s(med, 5), sma_s(med, 34)
    ao, aop = a5[-1] - a34[-1], a5[-2] - a34[-2]
    v = (0.5 if ao > 0 else -0.5) + (0.5 if ao > aop else -0.5)
    return Ind("Awesome Osc.", "momentum", v,
               f"{'выше' if ao > 0 else 'ниже'} нуля, {'зелёный' if ao > aop else 'красный'} столбец")


def ind_bulls_bears(c, cl, p=13):
    e = ema_s(cl, p)[-1]
    bull, bear = c[-1].high - e, c[-1].low - e
    power = bull + bear
    atr = atr_s(c)[-1] or 1e-9
    return Ind("Bulls/Bears Power", "momentum", clamp(power / atr),
               "быки сильнее" if power > 0 else "медведи сильнее")


def ind_body_impulse(c, cl):
    last = c[-3:]
    ups = sum(1 for x in last if x.close > x.open)
    return Ind("Импульс 3 свечей", "momentum", (ups - 1.5) / 1.5, f"{ups}/3 бычьих")


# ---------- осцилляторы (разворотные) ----------

def osc_vote(val, lo, hi):
    """Ниже lo — перепродан (+), выше hi — перекуплен (−), середина — слабый голос."""
    if val <= lo:
        return 1.0
    if val >= hi:
        return -1.0
    mid = (lo + hi) / 2
    return clamp((mid - val) / (hi - lo)) * 0.4


def ind_rsi(c, cl):
    r = rsi_s(cl)[-1]
    state = "перепродан" if r < 30 else "перекуплен" if r > 70 else "нейтрально"
    return Ind("RSI 14", "osc", osc_vote(r, 30, 70), f"{r:.1f} — {state}")


def stoch_k(c, p=14, smooth=3):
    ks = []
    for i in range(len(c) - smooth + 1, len(c) + 1):
        w = c[i - p:i]
        h, l = max(x.high for x in w), min(x.low for x in w)
        ks.append(50.0 if h == l else (w[-1].close - l) / (h - l) * 100)
    return sum(ks) / len(ks)


def ind_stoch(c, cl):
    k = stoch_k(c)
    return Ind("Stochastic 14/3", "osc", osc_vote(k, 20, 80), f"%K {k:.1f}")


def ind_stochrsi(c, cl, p=14):
    r = rsi_s(cl)
    vals = []
    for i in range(len(r) - 3, len(r)):
        w = r[i - p + 1:i + 1]
        h, l = max(w), min(w)
        vals.append(50.0 if h == l else (r[i] - l) / (h - l) * 100)
    k = sum(vals) / 3
    return Ind("Stoch RSI", "osc", osc_vote(k, 20, 80), f"{k:.1f}")


def ind_cci(c, cl, p=20):
    tp = [(x.high + x.low + x.close) / 3 for x in c[-p:]]
    m = sum(tp) / p
    md = sum(abs(x - m) for x in tp) / p or 1e-9
    cci = (tp[-1] - m) / (0.015 * md)
    return Ind("CCI 20", "osc", osc_vote(cci, -100, 100), f"{cci:.0f}")


def ind_williams(c, cl, p=14):
    h, l = hh(c, p), ll(c, p)
    w = -50.0 if h == l else (h - cl[-1]) / (h - l) * -100
    return Ind("Williams %R", "osc", osc_vote(w, -80, -20), f"{w:.1f}")


def ind_uo(c, cl):
    bp = [x.close - min(x.low, p.close) for p, x in zip(c[:-1], c[1:])]
    tr = [max(x.high, p.close) - min(x.low, p.close) for p, x in zip(c[:-1], c[1:])]

    def avg(n):
        return sum(bp[-n:]) / (sum(tr[-n:]) or 1e-9)
    uo = 100 * (4 * avg(7) + 2 * avg(14) + avg(28)) / 7
    return Ind("Ultimate Osc.", "osc", osc_vote(uo, 30, 70), f"{uo:.1f}")


def ind_demarker(c, cl, p=14):
    mx = [max(b.high - a.high, 0) for a, b in zip(c[:-1], c[1:])][-p:]
    mn = [max(a.low - b.low, 0) for a, b in zip(c[:-1], c[1:])][-p:]
    d = sum(mx) / ((sum(mx) + sum(mn)) or 1e-9)
    return Ind("DeMarker 14", "osc", osc_vote(d, 0.3, 0.7), f"{d:.2f}")


def ind_rsi_divergence(c, cl, p=14, look=12):
    r = rsi_s(cl, p)
    pw, rw = cl[-look:], r[-look:]
    i_lo = min(range(look - 3), key=lambda i: pw[i])
    i_hi = max(range(look - 3), key=lambda i: pw[i])
    if cl[-1] < pw[i_lo] and r[-1] > rw[i_lo]:
        return Ind("Дивергенция RSI", "osc", 1, "бычья")
    if cl[-1] > pw[i_hi] and r[-1] < rw[i_hi]:
        return Ind("Дивергенция RSI", "osc", -1, "медвежья")
    return Ind("Дивергенция RSI", "osc", 0, "нет")


# ---------- волатильность / каналы ----------

def ind_bollinger(c, cl, p=20, m=2.0):
    w = cl[-p:]
    mid = sum(w) / p
    sd = (sum((x - mid) ** 2 for x in w) / p) ** 0.5 or 1e-9
    pb = (cl[-1] - (mid - m * sd)) / (2 * m * sd)
    v = 1 if pb <= 0 else -1 if pb >= 1 else clamp((0.5 - pb) * 0.6)
    return Ind("Bollinger 20/2", "vol", v, f"%B {pb:.2f}")


def ind_keltner(c, cl, p=20, m=2.0):
    mid = ema_s(cl, p)[-1]
    a = atr_s(c, 10)[-1]
    lo, hi = mid - m * a, mid + m * a
    p_ = cl[-1]
    v = 1 if p_ <= lo else -1 if p_ >= hi else 0
    return Ind("Keltner 20/2", "vol", v,
               "у нижней" if v > 0 else "у верхней" if v < 0 else "внутри канала")


def ind_donchian(c, cl, p=20):
    h, l = hh(c[:-1], p), ll(c[:-1], p)
    p_ = cl[-1]
    if p_ > h:
        return Ind("Donchian 20", "vol", 0.7, "пробой вверх")
    if p_ < l:
        return Ind("Donchian 20", "vol", -0.7, "пробой вниз")
    pos = (p_ - l) / ((h - l) or 1e-9)
    return Ind("Donchian 20", "vol", clamp((0.5 - pos) * 0.6), f"позиция {pos:.0%}")


def ind_squeeze(c, cl, p=20):
    w = cl[-p:]
    mid = sum(w) / p
    sd = (sum((x - mid) ** 2 for x in w) / p) ** 0.5
    a = atr_s(c, p)[-1]
    squeeze = 2 * sd < 1.5 * a
    mom = cl[-1] - (hh(c, p) + ll(c, p) + 2 * mid) / 4
    if squeeze:
        return Ind("Squeeze", "vol", 0, "сжатие, ждём выход")
    return Ind("Squeeze", "vol", 0.6 if mom > 0 else -0.6,
               f"выход {'вверх' if mom > 0 else 'вниз'}")


def ind_pivots(c, cl):
    w = c[-30:-1]
    h, l, cc = max(x.high for x in w), min(x.low for x in w), w[-1].close
    pp = (h + l + cc) / 3
    r1, s1 = 2 * pp - l, 2 * pp - h
    p_ = cl[-1]
    if p_ <= s1:
        return Ind("Pivot Points", "vol", 0.8, "у S1")
    if p_ >= r1:
        return Ind("Pivot Points", "vol", -0.8, "у R1")
    return Ind("Pivot Points", "vol", 0.3 if p_ > pp else -0.3,
               f"{'выше' if p_ > pp else 'ниже'} PP")


# ---------- свечные паттерны ----------

def ind_patterns(c, cl):
    a, b = c[-2], c[-1]
    body = abs(b.close - b.open)
    rng = (b.high - b.low) or 1e-9
    upper = b.high - max(b.open, b.close)
    lower = min(b.open, b.close) - b.low
    found = []
    v = 0.0
    if b.close > b.open and a.close < a.open and b.close >= a.open and b.open <= a.close:
        found.append("бычье поглощение"); v += 1
    if b.close < b.open and a.close > a.open and b.close <= a.open and b.open >= a.close:
        found.append("медвежье поглощение"); v -= 1
    if lower > 2 * body and upper < body:
        found.append("молот / пин-бар вниз"); v += 0.7
    if upper > 2 * body and lower < body:
        found.append("падающая звезда"); v -= 0.7
    if body < rng * 0.1:
        found.append("доджи")
    t = c[-3:]
    if all(x.close > x.open for x in t) and t[0].close < t[1].close < t[2].close:
        found.append("три солдата"); v += 0.8
    if all(x.close < x.open for x in t) and t[0].close > t[1].close > t[2].close:
        found.append("три вороны"); v -= 0.8
    return Ind("Свечные паттерны", "pattern", clamp(v),
               ", ".join(found) if found else "не найдено")


INDICATORS = [
    ind_ema_cross, ind_ema50, ind_sma_ribbon, ind_macd, ind_adx, ind_psar,
    ind_supertrend, ind_ichimoku, ind_aroon, ind_vortex, ind_trix, ind_heikin,
    ind_linreg,
    ind_roc, ind_momentum, ind_ao, ind_bulls_bears, ind_body_impulse,
    ind_rsi, ind_stoch, ind_stochrsi, ind_cci, ind_williams, ind_uo,
    ind_demarker, ind_rsi_divergence,
    ind_bollinger, ind_keltner, ind_donchian, ind_squeeze, ind_pivots,
    ind_patterns,
]

# ======================================================================
# Итоговый сигнал
# ======================================================================


def regime_weights(adx: float) -> tuple[str, dict]:
    """В тренде больше веса трендовым, во флэте — разворотным."""
    if adx >= 25:
        return "тренд", {"trend": 1.4, "momentum": 1.2, "osc": 0.6, "vol": 0.6, "pattern": 0.8}
    if adx < 18:
        return "флэт", {"trend": 0.6, "momentum": 0.8, "osc": 1.4, "vol": 1.3, "pattern": 1.0}
    return "смешанный", {"trend": 1.0, "momentum": 1.0, "osc": 1.0, "vol": 1.0, "pattern": 0.8}


def analyze(candles: list[Candle]) -> Signal:
    if len(candles) < MIN_CANDLES:
        raise ValueError(f"Нужно минимум {MIN_CANDLES} свечей, получено {len(candles)}")
    c = candles
    cl = [x.close for x in c]
    price = cl[-1]

    inds: list[Ind] = []
    for f in INDICATORS:
        try:
            inds.append(f(c, cl))
        except Exception as e:   # один сломанный индикатор не должен ронять анализ
            inds.append(Ind(f.__name__, "pattern", 0, f"ошибка: {e}"))

    adx, _, _ = adx_di(c)
    regime, weights = regime_weights(adx)

    group_avg = {}
    for g in GROUPS:
        vs = [i.vote for i in inds if i.group == g]
        if vs:
            group_avg[g] = sum(vs) / len(vs)
    score = sum(group_avg[g] * weights[g] for g in group_avg) / \
        sum(weights[g] for g in group_avg)

    # согласованность: какая доля индикаторов голосует в сторону итога
    nonzero = [i.vote for i in inds if abs(i.vote) >= 0.2]
    agree = (sum(1 for v in nonzero if v * score > 0) / len(nonzero)) if nonzero else 0
    strength = round(clamp(abs(score) * 1.6, 0, 1) * 70 + agree * 30) if abs(score) > 0.05 else 0
    direction = "NEUTRAL" if strength < 35 else ("UP" if score > 0 else "DOWN")

    buy = sum(1 for i in inds if i.vote >= 0.2)
    sell = sum(1 for i in inds if i.vote <= -0.2)
    neutral = len(inds) - buy - sell

    details = [f"Режим: {regime} (ADX {adx:.0f})",
               f"Индикаторы: {buy}↑ / {sell}↓ / {neutral} нейтр."]
    for g, name in GROUPS.items():
        if g in group_avg:
            a = group_avg[g]
            details.append(f"{name}: {'↑' if a > 0.1 else '↓' if a < -0.1 else '→'} {a:+.2f}")

    # данные для плиток Mini App
    e9, e21 = ema_s(cl, 9)[-1], ema_s(cl, 21)[-1]
    recent = c[-20:]
    rsi_v = rsi_s(cl)[-1]
    line = [a - b for a, b in zip(ema_s(cl, 12), ema_s(cl, 26))]
    w = cl[-20:]
    mid = sum(w) / 20
    sd = (sum((x - mid) ** 2 for x in w) / 20) ** 0.5
    readings = {
        "trend": {"dir": "up" if e9 > e21 else "down",
                  "spark": [round(x, 6) for x in cl[-30:]]},
        "levels": {"support": min(x.low for x in recent),
                   "resistance": max(x.high for x in recent), "price": price},
        "move5": {"pct": (price - cl[-6]) / cl[-6] * 100},
        "momentum": [round((x.close - x.open) / x.open * 1e4, 2) for x in c[-12:]],
        "rsi": round(rsi_v, 1),
        "stoch": round(stoch_k(c), 1),
        "macd": "bull" if line[-1] > ema_s(line, 9)[-1] else "bear",
        "bollinger": "low" if price <= mid - 2 * sd else "high" if price >= mid + 2 * sd else "mid",
        "score": round(score, 3),
        "regime": {"name": regime, "adx": round(adx, 1)},
        "summary": {"buy": buy, "sell": sell, "neutral": neutral},
        "groups": {g: round(v, 2) for g, v in group_avg.items()},
        "group_names": GROUPS,
        "indicators": [{"name": i.name, "group": i.group, "vote": round(i.vote, 2),
                        "text": i.text} for i in inds],
    }
    return Signal(direction, strength, price, details, readings, inds)
