"""
fetch_freedom.py -- Deus Vult / freedomwow-logs.com

Тягне ОДИН експорт гільдії з freedomwow-logs.com
(GET /api/v1/guilds/{id}/export, див. app/guildexport.py у freedom-logs)
і розкладає його у файли тих самих форматів, що й збирачі uwu-logs:

    data/freedom/guild-data.json    -- Рейтинг DPS (бал і місце -- з Freedom)
    data/freedom/guild-heal.json    -- Рейтинг Heal
    data/freedom/guild-tank.json    -- Рейтинг Tank (Damage Taken)
    data/freedom/total-damage.json  -- Total Damage по сезонах (seasons.json) + All Time
    data/freedom/guild-stats.json   -- рейди ЦЛК / РС, кіли Ліча
    data/freedom/raid-stats.json    -- логи, години, Saurfang DPS
    data/freedom/potion-stats.json  -- зілля

Сторінки сайту перемикаються між data/ (uwu) і data/freedom/ (Freedom),
тож форма файлів мусить збігатись. Сезони Total Damage і середній Saurfang --
за seasons.json гільдії, як і для uwu: один перемикач, одні межі.

Захист: якщо експорт не прийшов або підозріло порожній -- НІЧОГО не
переписуємо (старі файли лишаються) і виходимо з кодом 1.
"""

import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import date, datetime, timezone

import requests

logger = logging.getLogger(__name__)

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "data", "freedom")
SEASONS_FILE = os.path.join(BASE, "seasons.json")

SITE = "https://freedomwow-logs.com"
GUILD_ID = "96c2ad5a-d46d-485a-ac3d-6d9ca9169620"   # Deus Vult
EXPORT_URL = f"{SITE}/api/v1/guilds/{GUILD_ID}/export"
HEADERS = {"User-Agent": "DeusVultSite/1.0 (+https://wow-deus-vult.github.io)"}
TIMEOUT = 120
RETRIES = 3
SERVER = "FreedomUA"
EXPECTED_SHAPE = 1

CLASS_NAMES = {
    "deathknight": "Death Knight", "druid": "Druid", "hunter": "Hunter",
    "mage": "Mage", "paladin": "Paladin", "priest": "Priest", "rogue": "Rogue",
    "shaman": "Shaman", "warlock": "Warlock", "warrior": "Warrior",
}
SPEC_NAMES = {
    "blood": "Blood", "blood_dps": "Blood", "frost": "Frost", "unholy": "Unholy",
    "balance": "Balance", "feral": "Feral Combat", "restoration": "Restoration",
    "beast_mastery": "Beast Mastery", "marksmanship": "Marksmanship",
    "survival": "Survival", "arcane": "Arcane", "fire": "Fire", "holy": "Holy",
    "protection": "Protection", "retribution": "Retribution",
    "discipline": "Discipline", "shadow": "Shadow",
    "assassination": "Assassination", "combat": "Combat", "subtlety": "Subtlety",
    "elemental": "Elemental", "enhancement": "Enhancement",
    "affliction": "Affliction", "demonology": "Demonology",
    "destruction": "Destruction", "arms": "Arms", "fury": "Fury",
}
POTION_KEYS = ("potionOfSpeed", "potionOfWildMagic", "insaneStrength",
               "flameCap", "indestructiblePotion")


class ExportError(RuntimeError):
    """Експорт не прийшов або не схожий на правду."""


def cls_name(c):
    return CLASS_NAMES.get(c or "", (c or "").title())


def spec_name(s):
    return SPEC_NAMES.get(s or "", (s or "").replace("_", " ").title())


# ─── завантаження ────────────────────────────────────────────────────────────

def fetch_export() -> dict:
    last_err = None
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(EXPORT_URL, headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            body = r.json()
            return validate(body.get("data") or {})
        except (requests.RequestException, json.JSONDecodeError, ExportError) as e:
            last_err = e
            logger.warning("спроба %d/%d: %s: %s", attempt, RETRIES,
                           type(e).__name__, e)
            if attempt < RETRIES:
                time.sleep(15 * attempt)
    raise ExportError(f"експорт недоступний: {type(last_err).__name__}: {last_err}")


def validate(d: dict) -> dict:
    if d.get("shape") != EXPECTED_SHAPE:
        raise ExportError(f"невідома форма експорту: {d.get('shape')!r}")
    for key in ("ranking", "tanks", "damageByDay", "nights", "potions", "roster"):
        if key not in d:
            raise ExportError(f"в експорті немає '{key}'")
    if not d["ranking"].get("current", {}).get("dps"):
        raise ExportError("порожній рейтинг DPS -- не переписуємо старі дані")
    if not d["nights"]:
        raise ExportError("жодного рейду -- не переписуємо старі дані")
    return d


# ─── побудова файлів ─────────────────────────────────────────────────────────

def load_seasons() -> list:
    with open(SEASONS_FILE, encoding="utf-8") as f:
        return json.load(f)["seasons"]


def current_season(seasons, today):
    for s in seasons:
        if s["start"] <= today.isoformat() <= s["end"]:
            return s
    return None


def build_dps(exp: dict, updated: str) -> dict:
    rows = []
    for r in exp["ranking"]["current"]["dps"]:
        if not r["bosses"] and not r["score"]:
            continue
        rows.append({
            "name": r["name"], "server": SERVER,
            "class": cls_name(r["class"]), "spec": spec_name(r["spec"]),
            "overallRank": r["serverRank"], "specRank": r.get("specRank"),
            "overallScore": r["score"], "lastLogDate": r["lastDate"],
            "bosses": r["bosses"],
        })
    rows.sort(key=lambda x: -(x["overallScore"] or 0))
    specs = {}
    for r in rows:
        specs.setdefault(r["class"], set()).add(r["spec"])
    return {
        "source": "freedom", "lastUpdated": updated,
        "season": exp.get("currentSeason"),
        "totalRows": len(rows),
        "classes": sorted(specs),
        "specsByClass": {c: sorted(s) for c, s in sorted(specs.items())},
        "rows": rows,
    }


def build_heal(exp: dict, updated: str) -> dict:
    rows = []
    for r in exp["ranking"]["current"]["hps"]:
        vals = [v for v in r["bosses"].values() if v]
        if not vals:
            continue
        rows.append({
            "name": r["name"], "server": SERVER,
            "class": cls_name(r["class"]), "spec": spec_name(r["spec"]),
            "avgHps": round(sum(vals) / len(vals), 1), "bossCount": len(vals),
            "bosses": r["bosses"], "score": r["score"],
            "serverRank": r["serverRank"], "lastLogDate": r["lastDate"],
        })
    rows.sort(key=lambda x: (-(x["score"] or 0), -x["avgHps"]))
    for i, r in enumerate(rows):
        r["guildRank"] = i + 1
    return {"source": "freedom", "lastUpdated": updated,
            "totalHealers": len(rows), "rows": rows}


def build_tank(exp: dict, updated: str) -> dict:
    rows = []
    for t in exp["tanks"]:
        rows.append({
            "name": t["name"], "server": SERVER,
            "class": cls_name(t["class"]), "spec": spec_name(t["spec"]),
            "totalTaken": t["totalTaken"], "lichTaken": t["lichTaken"],
            "halionTaken": t["halionTaken"], "raidCount": t["raidCount"],
            "lastLogDate": t.get("lastDate"),
        })
    rows.sort(key=lambda x: -x["totalTaken"])
    for i, r in enumerate(rows):
        r["guildRank"] = i + 1
    return {"source": "freedom", "lastUpdated": updated,
            "totalTanks": len(rows), "rows": rows}


def _main_spec(exp: dict) -> dict:
    return {r["name"]: (cls_name(r["class"]), spec_name(r["spec"]))
            for r in exp["roster"]}


def build_total_damage(exp: dict, updated: str, seasons: list, today) -> dict:
    roster = _main_spec(exp)
    nights = exp["nights"]

    def window(start, end):
        totals = Counter()
        for name, days in exp["damageByDay"].items():
            if name not in roster:
                continue                          # лише ростер гільдії
            for d, dmg in days.items():
                if start <= d <= end:
                    totals[name] += dmg
        raids = {(n["logNum"], n["date"]) for n in nights
                 if start <= n["date"] <= end}
        rows = [{"name": n, "server": SERVER, "class": roster[n][0],
                 "spec": roster[n][1], "totalDamage": int(v)}
                for n, v in totals.most_common() if v > 0]
        return rows, len(raids)

    out_seasons = []
    for s in seasons:
        if s["start"] > today.isoformat():
            continue                                  # сезон ще не почався
        rows, raids = window(s["start"], s["end"])
        out_seasons.append({**s, "raidsCount": raids, "rows": rows})
    all_rows, all_raids = window("0000-00-00", "9999-99-99")
    cur = current_season(seasons, today)
    return {
        "source": "freedom", "lastUpdated": updated,
        "currentSeasonId": cur["id"] if cur else None,
        "seasons": out_seasons,
        "allTime": {"raidsCount": all_raids, "rows": all_rows},
    }


def build_guild_stats(exp: dict, today) -> dict:
    nights = exp["nights"]
    lk = Counter()
    for n in nights:
        if n["lichKing"]:
            for p in n["players"]:
                lk[p] += 1
    roster = _main_spec(exp)
    return {
        "source": "freedom",
        "icc_raids": sum(1 for n in nights if n["raid"] == "icc"),
        "rs_raids": sum(1 for n in nights if n["raid"] == "rs"),
        "lich_king_kills": sum(1 for n in nights if n["lichKing"]),
        "lich_kills_per_player": {p: c for p, c in lk.most_common() if p in roster},
        "updated": today.isoformat(),
    }


def build_raid_stats(exp: dict, seasons: list, today) -> dict:
    nights = exp["nights"]
    total = sum(n["durationSec"] for n in nights)
    kills = sorted(({"logNum": n["logNum"], "date": n["date"],
                     "dps": n["saurfangDps"]}
                    for n in nights if n["saurfangDps"]),
                   key=lambda k: k["date"])
    cur = current_season(seasons, today)
    in_season = [k["dps"] for k in kills
                 if cur and cur["start"] <= k["date"] <= cur["end"]]
    return {
        "source": "freedom", "updated": today.isoformat(),
        "totalRaids": len({(n["logNum"], n["date"]) for n in nights}),
        "totalTimeSeconds": round(total),
        "totalTimeHours": round(total / 3600, 1),
        "totalTimeDays": round(total / 86400, 1),
        "maxSaurfangDps": max((k["dps"] for k in kills), default=0),
        "avgSaurfangDpsCurrentSeason": (round(sum(in_season) / len(in_season), 1)
                                        if in_season else 0),
        "saurfangKills": kills,
    }


def build_potions(exp: dict, updated: str) -> dict:
    roster = _main_spec(exp)
    raids = []
    for p in exp["potions"]:
        players = []
        for name, rec in p["players"].items():
            if name not in roster:
                continue
            row = {"name": name, **{k: int(rec.get(k, 0)) for k in POTION_KEYS}}
            row["total"] = sum(row[k] for k in POTION_KEYS)
            if row["total"]:
                players.append(row)
        if players:
            url = f"{SITE}/logs/{p['logNum']}" if p.get("logNum") else SITE
            raids.append({"raidUrl": url, "consumablesUrl": url,
                          "date": p["date"], "uploader": "", "players": players})
    stats = {}
    for raid in raids:
        for pl in raid["players"]:
            s = stats.setdefault(pl["name"], {"name": pl["name"], "raids": 0,
                                              "totalPotions": 0,
                                              **{k: 0 for k in POTION_KEYS}})
            s["raids"] += 1
            s["totalPotions"] += pl["total"]
            for k in POTION_KEYS:
                s[k] += pl[k]
    board = list(stats.values())
    for s in board:
        s["avgPerRaid"] = round(s["totalPotions"] / s["raids"], 2) if s["raids"] else 0
    board.sort(key=lambda s: -s["avgPerRaid"])
    return {"source": "freedom", "generated": updated,
            "totalRaids": len(raids), "raids": raids, "honorBoard": board}


# ─── запис ───────────────────────────────────────────────────────────────────

def write_json(name: str, data: dict) -> None:
    path = os.path.join(OUT_DIR, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        # компактно: файли вантажить браузер, кожен кілобайт -- це швидкість
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)          # атомарно: сайт не побачить півфайлу


def main() -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    today = date.today()
    try:
        exp = fetch_export()
    except ExportError as e:
        logger.error("%s -- старі файли Freedom лишаються без змін", e)
        return 1
    try:
        seasons = load_seasons()
    except (OSError, json.JSONDecodeError, KeyError) as e:
        logger.error("seasons.json не читається: %s", e)
        return 1

    updated = exp.get("generatedAt") or datetime.now(timezone.utc).isoformat()
    os.makedirs(OUT_DIR, exist_ok=True)
    files = {
        "guild-data.json": build_dps(exp, updated),
        "guild-heal.json": build_heal(exp, updated),
        "guild-tank.json": build_tank(exp, updated),
        "total-damage.json": build_total_damage(exp, updated, seasons, today),
        "guild-stats.json": build_guild_stats(exp, today),
        "raid-stats.json": build_raid_stats(exp, seasons, today),
        "potion-stats.json": build_potions(exp, updated),
    }
    for name, data in files.items():
        write_json(name, data)
    logger.info("Freedom: DPS %d, Heal %d, Tank %d, рейдів %d, логів із зіллям %d",
                len(files["guild-data.json"]["rows"]),
                len(files["guild-heal.json"]["rows"]),
                len(files["guild-tank.json"]["rows"]),
                files["raid-stats.json"]["totalRaids"],
                files["potion-stats.json"]["totalRaids"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
