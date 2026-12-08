"""Честная проверка сигналов: после экспирации сверяем с реальной ценой."""
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY,
    chat_id INTEGER, asset TEXT, direction TEXT, strength INTEGER,
    entry_price REAL, entry_time INTEGER, expiry INTEGER,
    exit_price REAL, result TEXT          -- WIN / LOSS / DRAW / NULL (ждёт)
)"""


class Tracker:
    def __init__(self, path: str = "signals.db"):
        self.db = sqlite3.connect(path)
        self.db.execute(SCHEMA)
        self.db.commit()

    def add(self, chat_id, asset, direction, strength, price, expiry_sec):
        self.db.execute(
            "INSERT INTO signals (chat_id, asset, direction, strength, entry_price,"
            " entry_time, expiry) VALUES (?,?,?,?,?,?,?)",
            (chat_id, asset, direction, strength, price, int(time.time()), expiry_sec))
        self.db.commit()

    def due(self):
        now = int(time.time())
        return self.db.execute(
            "SELECT id, chat_id, asset, direction, strength, entry_price FROM signals"
            " WHERE result IS NULL AND entry_time + expiry <= ?", (now,)).fetchall()

    def resolve(self, sig_id, direction, entry, exit_price):
        if exit_price == entry:
            res = "DRAW"
        elif (exit_price > entry) == (direction == "UP"):
            res = "WIN"
        else:
            res = "LOSS"
        self.db.execute("UPDATE signals SET exit_price=?, result=? WHERE id=?",
                        (exit_price, res, sig_id))
        self.db.commit()
        return res

    def stats_json(self, chat_id, limit: int = 8) -> dict:
        rows = self.db.execute(
            "SELECT result FROM signals WHERE chat_id=? AND result IN ('WIN','LOSS')",
            (chat_id,)).fetchall()
        wins = sum(1 for (r,) in rows if r == "WIN")
        recent = self.db.execute(
            "SELECT asset, direction, strength, entry_price, exit_price, result,"
            " entry_time, expiry FROM signals WHERE chat_id=? ORDER BY id DESC LIMIT ?",
            (chat_id, limit)).fetchall()
        keys = ["asset", "direction", "strength", "entry", "exit", "result",
                "time", "expiry"]
        return {"total": len(rows), "wins": wins,
                "winrate": round(wins / len(rows) * 100, 1) if rows else None,
                "recent": [dict(zip(keys, r)) for r in recent]}

    def stats(self, chat_id) -> str:
        rows = self.db.execute(
            "SELECT strength, result FROM signals WHERE chat_id=? AND result IN"
            " ('WIN','LOSS')", (chat_id,)).fetchall()
        if not rows:
            return "Пока нет проверенных сигналов."
        buckets = {"20–39": [0, 0], "40–59": [0, 0], "60–100": [0, 0]}
        for s, r in rows:
            key = "20–39" if s < 40 else "40–59" if s < 60 else "60–100"
            buckets[key][0 if r == "WIN" else 1] += 1
        wins = sum(1 for _, r in rows if r == "WIN")
        lines = [f"📊 Проверено сигналов: {len(rows)}",
                 f"Попаданий: {wins} ({wins / len(rows) * 100:.1f}%)", ""]
        for k, (w, l) in buckets.items():
            if w + l:
                lines.append(f"Сила {k}: {w}/{w + l} = {w / (w + l) * 100:.1f}%")
        lines += ["", "Для прибыли при выплате 80–90% нужно стабильно ~53–56%+",
                  "на сотнях сигналов. Меньше 100 сигналов — это ещё шум."]
        return "\n".join(lines)
