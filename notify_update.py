"""
notify_update.py -- щоденний звіт про оновлення сайту в Discord (#deus-vult).

Запускається в GitHub Actions ПІСЛЯ збирачів і ДО коміту: порівнює свіжі
data/*.json з тими, що лежать у HEAD (тобто з учорашніми), і пише по кожному
джерелу (Uwu Logs і Freedom Logs) що змінилось: нові рейди, кіли Ліча, топ-5
DPS/Heal/Tank, рекорд Саурфанга, черги незібраних логів, впалі кроки.

Звіт іде щодня, навіть коли нічого не змінилось: тоді він -- ще й watchdog
(раніше це робив локальний watchdog.py о 12:00).

Результати кроків передає workflow у змінній STEP_RESULTS:
    "DPS=success;Heal=failure;Freedom=success"
"""

import json
import logging
import os
import subprocess
import sys
from datetime import date

from discord_notify import send

logger = logging.getLogger(__name__)

SITE = "https://wow-deus-vult.github.io"
SOURCES = (("Uwu Logs", "data/"), ("Freedom Logs", "data/freedom/"))
QUEUES = {
    "Total Damage": "data/pending_total_damage.json",
    "Зілля": "data/pending_potion.json",
    "Guild Stats": "data/pending_guild_stats.json",
    "Raid Stats": "data/pending_raid_stats.json",
    "Heal": "data/pending_heal_rating.json",
    "Tank": "data/pending_tank_rating.json",
}


def load_new(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def load_old(path: str):
    """Версія файла з HEAD -- тобто до сьогоднішнього прогону."""
    try:
        out = subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True,
                             check=True, timeout=30)
        return json.loads(out.stdout.decode("utf-8"))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
            json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None


def delta(new, old) -> str:
    if new is None:
        return "—"
    if old is None or new == old:
        return f"{new}"
    d = new - old
    return f"{new} ({'+' if d > 0 else ''}{d})"


def fmt(n) -> str:
    return f"{round(n):,}".replace(",", " ") if n else "—"


def top_names(data, key, n=5, order=None):
    """Топ-n імен: кращий рядок кожного гравця. order -- ключ сортування
    (за замовчуванням -- спадно за key)."""
    if not data:
        return []
    rows = sorted(data.get("rows", []), key=order or (lambda r: -(r.get(key) or 0)))
    out = []
    for r in rows:
        if r["name"] not in out:
            out.append(r["name"])
        if len(out) == n:
            break
    return out


def top_line(label, new, old, key, fmt_val, order=None):
    names = top_names(new, key, order=order)
    if not names:
        return None
    best = {}
    for r in new.get("rows", []):
        best[r["name"]] = max(best.get(r["name"], 0), r.get(key) or 0)
    line = f"{label}: " + ", ".join(f"{n} {fmt_val(best[n])}" for n in names)
    was = top_names(old, key, order=order)
    if was:
        came = [n for n in names if n not in was]
        if came:
            line += f" · нові в топ-5: {', '.join(came)}"
        elif names[0] != was[0]:
            line += f" · новий лідер (був {was[0]})"
    return line


def source_block(title: str, base: str) -> list:
    def pair(name):
        return load_new(base + name), load_old(base + name)

    gs, gs0 = pair("guild-stats.json")
    rs, rs0 = pair("raid-stats.json")
    dps, dps0 = pair("guild-data.json")
    heal, heal0 = pair("guild-heal.json")
    tank, tank0 = pair("guild-tank.json")
    if not any((gs, rs, dps)):
        return [f"**{title}** — даних немає"]

    lines = [f"**{title}**"]
    if rs or gs:
        lines.append(
            "• логів: " + delta((rs or {}).get("totalRaids"), (rs0 or {}).get("totalRaids")) +
            " · ЦЛК " + delta((gs or {}).get("icc_raids"), (gs0 or {}).get("icc_raids")) +
            " · РС " + delta((gs or {}).get("rs_raids"), (gs0 or {}).get("rs_raids")) +
            " · Ліч " + delta((gs or {}).get("lich_king_kills"), (gs0 or {}).get("lich_king_kills")))
    if rs:
        rec = rs.get("maxSaurfangDps") or 0
        was = (rs0 or {}).get("maxSaurfangDps") or 0
        line = (f"• Saurfang DPS: макс {fmt(rec)} · сезон {fmt(rs.get('avgSaurfangDpsCurrentSeason'))}"
                f" · годин у рейді {rs.get('totalTimeHours', '—')}")
        if was and rec > was:
            line += f" · **новий рекорд** (був {fmt(was)})"
        lines.append(line)
    # Heal: у Freedom є бал; на uwu -- порядок сторінки (guildRank)
    heal_scored = bool(heal) and any(r.get("score") is not None for r in heal.get("rows", []))
    by_rank = (lambda r: r.get("guildRank") or 10 ** 6)
    for label, new, old, key, f, order in (
            ("• DPS", dps, dps0, "overallScore", lambda v: f"{v:.1f}", None),
            ("• Heal", heal, heal0, "score" if heal_scored else "avgHps",
             (lambda v: f"{v:.1f}") if heal_scored else fmt,
             None if heal_scored else by_rank),
            ("• Tank", tank, tank0, "totalTaken", lambda v: f"{v / 1e6:.0f}M", None)):
        t = top_line(label, new, old, key, f, order)
        if t:
            lines.append(t)
    return lines


def queue_line() -> str | None:
    parts = []
    for name, path in QUEUES.items():
        q = load_new(path)
        n = len((q or {}).get("pending", []))
        if n:
            parts.append(f"{name} {n}")
    return "• черга uwu (429 / недоступні): " + ", ".join(parts) if parts else None


def step_results() -> tuple[list, list]:
    ok, bad = [], []
    for item in filter(None, os.environ.get("STEP_RESULTS", "").split(";")):
        name, _, res = item.partition("=")
        (ok if res == "success" else bad).append(f"{name} ({res or '?'})" if res != "success" else name)
    return ok, bad


def build_message() -> str:
    ok, bad = step_results()
    head = f"**Deus Vult — оновлення даних {date.today().strftime('%d.%m.%Y')}**"
    if bad:
        head += f" · впали: {', '.join(bad)}"
    lines = [head, ""]
    for title, base in SOURCES:
        lines += source_block(title, base)
        if base == "data/":
            q = queue_line()
            if q:
                lines.append(q)
        lines.append("")
    if ok and not bad:
        lines.append(f"Усі кроки пройшли ({len(ok)}).")
    lines.append(f"<{SITE}>")
    return "\n".join(lines)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    msg = build_message()
    print(msg)
    if "--dry-run" in sys.argv:
        return 0
    if not send(msg):
        logger.warning("звіт не доставлено (немає DISCORD_WEBHOOK_URL?)")
    return 0                       # звіт ніколи не валить прогін


if __name__ == "__main__":
    sys.exit(main())
