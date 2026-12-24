"""
fetch_stats.py -- Deus Vult / вкладка «Статистика» (дані Freedom)

Та сама логіка, що й у таблиці «Деус-статистика-4-міс.xlsx» (05.12):

  * джерело -- GET /api/v1/guilds/{id}/stats на freedomwow-logs.com
    (app/guildstats.py): по рядку на (персонаж, рейд, роль, бос/треш) з
    уроном, уроном по самому босу, хілом, отриманим уроном, секундами, боями.
    Роль визначає сам Freedom по кожному бою (хіл-спек / танк / ДД).
  * хто «наш»: персонаж є в EPGP (data/epgp_alts.json, sync_epgp.py)
    АБО найчастіший тег гільдії за арморі -- «Deus Vult».
  * твіни групуються під мейна з EPGP-нотаток; персонажі -- за частотою.
  * рейд = один вечір одного рейду (ЦЛК/РС/інше); рахуються лише бої з
    босами, треш додається до урону/хілу/отриманого, але не до рейдів.
  * решта (не Деус) -- окремий аркуш «Не враховано» по персонажах.

Періоди: 3, 6, 9, 12 місяців до дати збирання і весь час.
Пише data/freedom/stats.json. Якщо сервер не віддав дані -- старий файл
лишається, вихід з кодом 1.

    python fetch_stats.py                 # звичайний запуск (GitHub Actions)
    python fetch_stats.py --file gs.json.gz --end 2026-12-05 --months 4
                                          # звірка зі старою ексселькою
"""

import argparse
import gzip
import json
import logging
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

import requests

from fetch_freedom import cls_name

logger = logging.getLogger(__name__)

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_FILE = os.path.join(BASE, "data", "freedom", "stats.json")
ALTS_FILE = os.path.join(BASE, "data", "epgp_alts.json")

SITE = "https://freedomwow-logs.com"
GUILD_ID = "96c2ad5a-d46d-485a-ac3d-6d9ca9169620"   # Deus Vult
STATS_URL = f"{SITE}/api/v1/guilds/{GUILD_ID}/stats"
HEADERS = {"User-Agent": "DeusVultSite/1.0 (+https://wow-deus-vult.github.io)"}
GUILD_TAG = "Deus Vult"
EXPECTED_SHAPE = 1
TIMEOUT = 120
WAIT_TOTAL = 600          # 202 = сервер ще рахує; чекаємо до 10 хв
PERIODS = (("3m", 3), ("6m", 6), ("9m", 9), ("12m", 12), ("all", None))

# індекси в rows (columns з відповіді сервера)
COLS = ("name", "run", "role", "trash", "damage", "damageToBoss",
        "healing", "taken", "seconds", "fights")


class StatsError(RuntimeError):
    """Дані не прийшли або не схожі на правду."""


def fetch() -> dict:
    deadline = time.monotonic() + WAIT_TOTAL
    attempt = 0
    while True:
        attempt += 1
        try:
            r = requests.get(STATS_URL, headers=HEADERS, timeout=TIMEOUT)
        except requests.RequestException as e:
            if time.monotonic() > deadline or attempt >= 6:
                raise StatsError(f"мережа: {e}") from e
            logger.warning("спроба %d: %s", attempt, e)
            time.sleep(20)
            continue
        if r.status_code == 202:
            if time.monotonic() > deadline:
                raise StatsError("сервер так і не дорахував (202)")
            logger.info("сервер рахує статистику, чекаю...")
            time.sleep(30)
            continue
        if r.status_code != 200:
            if time.monotonic() > deadline or attempt >= 6:
                raise StatsError(f"HTTP {r.status_code}")
            logger.warning("спроба %d: HTTP %d", attempt, r.status_code)
            time.sleep(20)
            continue
        try:
            body = r.json()
        except ValueError as e:
            raise StatsError("відповідь не JSON") from e
        return body.get("data", body) if isinstance(body, dict) else body


def validate(d: dict) -> dict:
    if not isinstance(d, dict) or d.get("shape") != EXPECTED_SHAPE:
        raise StatsError(f"невідома форма: {d.get('shape') if isinstance(d, dict) else type(d)}")
    if list(d.get("columns", []))[:len(COLS)] != list(COLS):
        raise StatsError(f"інші колонки: {d.get('columns')}")
    if len(d.get("rows", [])) < 100 or len(d.get("runs", [])) < 5:
        raise StatsError("підозріло мало даних")
    return d


def load_alts() -> dict:
    try:
        with open(ALTS_FILE, encoding="utf-8") as f:
            return json.load(f).get("members", {})
    except (OSError, ValueError) as e:
        logger.warning("нема EPGP-мапи (%s): мейни лише за тегом гільдії", e)
        return {}


def months_back(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    m += 1
    days = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, days))


def raid_kind(raid: str) -> str:
    return raid if raid in ("icc", "rs") else "other"


class Acc:
    """Сума по ролі: усього / боси / треш / по самому босу / секунди / бої."""
    __slots__ = ("total", "boss", "trash", "pure", "sec", "fights")

    def __init__(self):
        self.total = self.boss = self.trash = self.pure = 0
        self.sec = 0.0
        self.fights = 0

    def add(self, val, pure, trash, sec, fights):
        self.total += val
        if trash:
            self.trash += val
        else:
            self.boss += val
            self.pure += pure
        self.sec += sec
        self.fights += fights


def compute(gs: dict, alts: dict, start, end) -> dict:
    """Аркуші за період [start, end] (дати ISO-рядками або None)."""
    runs = gs["runs"]
    tags = gs.get("tags", {})
    classes = gs.get("classes", {})

    def in_period(idx):
        d = runs[idx][1]
        return (start is None or d >= start) and (end is None or d <= end)

    raids = defaultdict(set)          # персонаж -> {run} (лише боси)
    acc = defaultdict(lambda: {"dps": Acc(), "heal": Acc(), "tank": Acc()})
    for row in gs["rows"]:
        name, run, role, trash, dmg, to_boss, heal, taken, sec, fights = row[:10]
        if not in_period(run):
            continue
        if not trash:
            raids[name].add(run)
        a = acc[name]
        if role == "heal":
            a["heal"].add(heal, 0, trash, sec, fights)
        elif role == "tank":
            a["tank"].add(taken, 0, trash, sec, fights)
        else:
            a["dps"].add(dmg, to_boss, trash, sec, fights)

    def raid_info(run_set):
        kinds = Counter(raid_kind(runs[i][0]) for i in run_set)
        last = max((runs[i][1] for i in run_set), default="")
        return [len(run_set), kinds["icc"], kinds["rs"], kinds["other"], last]

    chars = set(raids) | set(acc)
    is_member = {c: c in alts or tags.get(c) == GUILD_TAG for c in chars}

    groups = defaultdict(list)
    for c in chars:
        if is_member[c]:
            groups[alts.get(c, c)].append(c)

    out = {"raids": [], "dps": [], "heal": [], "tank": [], "outsiders": []}
    for main, members in groups.items():
        run_set = set().union(*(raids[c] for c in members))
        info = raid_info(run_set)
        if not info[0] and not any(acc[c][r].fights for c in members
                                   for r in ("dps", "heal", "tank")):
            continue
        members.sort(key=lambda c: (-len(raids[c]), c.lower()))
        cls = cls_name(classes.get(main) or classes.get(members[0], ""))
        base = [main, cls, members]
        status = "epgp" if main in alts else "noepgp"
        if info[0]:
            out["raids"].append(base + info + [status])
        for role in ("dps", "heal", "tank"):
            s = Acc()
            for c in members:
                x = acc[c][role]
                s.total += x.total
                s.boss += x.boss
                s.trash += x.trash
                s.pure += x.pure
                s.sec += x.sec
                s.fights += x.fights
            if not s.fights:
                continue
            per_sec = round(s.total / s.sec) if s.sec else 0
            if role == "dps":
                out[role].append(base + [s.total, s.boss, s.trash, s.pure,
                                         per_sec, s.fights, info[0]])
            else:
                out[role].append(base + [s.total, s.boss, s.trash,
                                         per_sec, s.fights, info[0]])

    for c in chars:
        if is_member[c]:
            continue
        info = raid_info(raids[c])
        if not info[0]:
            continue
        a = acc[c]
        out["outsiders"].append(
            [c, cls_name(classes.get(c, "")), tags.get(c) or ""] + info
            + [a["dps"].total, a["dps"].boss, a["dps"].trash, a["dps"].pure, a["dps"].fights,
               a["heal"].total, a["heal"].boss, a["heal"].trash, a["heal"].fights,
               a["tank"].total, a["tank"].boss, a["tank"].trash, a["tank"].fights])

    out["raids"].sort(key=lambda r: (-r[3], r[0].lower()))
    for k in ("dps", "heal", "tank"):
        out[k].sort(key=lambda r: (-r[3], r[0].lower()))
    out["outsiders"].sort(key=lambda r: (-r[3], -r[8], r[0].lower()))

    dates = [runs[i][1] for i in range(len(runs)) if in_period(i)]
    out["meta"] = {"from": min(dates, default=start), "to": max(dates, default=end),
                   "runs": len(dates), "mains": len(out["raids"])}
    return out


def build(gs: dict, alts: dict, today: date) -> dict:
    periods = {}
    for key, n in PERIODS:
        start = months_back(today, n).isoformat() if n else None
        periods[key] = compute(gs, alts, start, today.isoformat())
    return {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "freedom",
        "generatedAt": gs.get("generatedAt"),
        "columns": {
            "raids": ["main", "class", "chars", "raids", "icc", "rs", "other", "last", "status"],
            "dps": ["main", "class", "chars", "total", "boss", "trash", "pure", "dps", "fights", "raids"],
            "heal": ["main", "class", "chars", "total", "boss", "trash", "hps", "fights", "raids"],
            "tank": ["main", "class", "chars", "total", "boss", "trash", "dtps", "fights", "raids"],
            "outsiders": ["name", "class", "guild", "raids", "icc", "rs", "other", "last",
                          "dps", "dpsBoss", "dpsTrash", "dpsPure", "dpsFights",
                          "heal", "healBoss", "healTrash", "healFights",
                          "tank", "tankBoss", "tankTrash", "tankFights"],
        },
        "periods": periods,
    }


def write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="локальний json(.gz) замість запиту до сервера")
    ap.add_argument("--end", help="кінцева дата YYYY-MM-DD (звірка)")
    ap.add_argument("--months", type=int, help="лише один період N місяців (звірка, друк)")
    args = ap.parse_args()

    try:
        if args.file:
            opener = gzip.open if args.file.endswith(".gz") else open
            with opener(args.file, "rt", encoding="utf-8") as f:
                raw = json.load(f)
            gs = validate(raw.get("data", raw))
        else:
            gs = validate(fetch())
    except (StatsError, OSError, ValueError) as e:
        logger.error("статистику не отримано: %s -- лишаю старий файл", e)
        return 1

    alts = load_alts()
    today = date.fromisoformat(args.end) if args.end else date.today()

    if args.months:
        res = compute(gs, alts, months_back(today, args.months).isoformat(), today.isoformat())
        for sheet in ("raids", "dps", "heal", "tank", "outsiders"):
            logger.info("== %s: %d", sheet, len(res[sheet]))
            for r in res[sheet][:5]:
                logger.info("   %s", r)
        logger.info("meta %s", res["meta"])
        return 0

    data = build(gs, alts, today)
    write_json(OUT_FILE, data)
    p = data["periods"]
    logger.info("stats.json: %s", ", ".join(
        f"{k} {p[k]['meta']['runs']} рейдів/{p[k]['meta']['mains']} мейнів" for k, _ in PERIODS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
