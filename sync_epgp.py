"""
sync_epgp.py -- мапа твінів із EPGP-аддона -> data/epgp_alts.json.

Береться epgp.lua АКТИВНОЇ інсталяції (wow_paths: де найсвіжіший GearScore.lua),
профіль «Deus Vult», знімок ростера. Логіка та сама, що в ексельці
«Деус-статистика-4-міс» (05.12.2026):
  - у мейна в офіцерській нотатці стоять EP,GP ("1234,567");
  - у твіна там ім'я мейна; ланцюжки «твін твіна» розв'язуються
    (Synthesis -> Substance, December -> Esquiree).

У репо йде лише мапа «персонаж -> мейн» (без EP/GP і журналу): сайт і
GitHub Actions не мають доступу до клієнта гри, а 9-мегабайтний epgp.lua
їм не потрібен.

Запуск: вручну або з update_guild_data.bat після рейду. Файл комітиться
лише коли мапа змінилась (--push: ще й git commit + push).
"""

import difflib
import glob
import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

from luasv import load
from wow_paths import active_install

logger = logging.getLogger(__name__)

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "data", "epgp_alts.json")
PROFILES = ("Deus Vult", "Deus VuIt")      # наш і двійник з латинською I
POINTS = re.compile(r"^-?\d+,-?\d+")


def find_epgp() -> str:
    hits = glob.glob(os.path.join(active_install(), "WTF", "Account", "*",
                                  "SavedVariables", "epgp.lua"))
    if not hits:
        raise FileNotFoundError("epgp.lua не знайдено в активній інсталяції")
    return max(hits, key=os.path.getmtime)


def roster(path: str) -> dict:
    """ім'я -> (клас, нотатка) з усіх наших профілів."""
    db = load(path)["EPGP_DB"]
    profiles = db["namespaces"]["log"]["profiles"]
    ep = {}
    snap_time = 0
    for prof in PROFILES:
        snap = (profiles.get(prof) or {}).get("snapshot") or {}
        snap_time = max(snap_time, int(snap.get("time") or 0))
        for r in (snap.get("roster_info") or {}).values():
            if isinstance(r, dict) and r.get(1):
                ep[r[1]] = (r.get(2) or "", (r.get(3) or "").strip())
    return ep, snap_time


def _resolve(nxt: str, ep: dict) -> str:
    """Ім'я з нотатки -> персонаж ростера. Офіцери друкують руками: у
    Synthesis записано «Substanse», а мейн -- Substance. Тож якщо такого
    імені нема, беремо найближче наявне (без регістру, схожість >= 0.85)."""
    if nxt in ep:
        return nxt
    low = {n.lower(): n for n in ep}
    if nxt.lower() in low:
        return low[nxt.lower()]
    close = difflib.get_close_matches(nxt.lower(), list(low), n=1, cutoff=0.85)
    if close:
        logger.info("нотатка «%s» -> %s (друкарська помилка)", nxt, low[close[0]])
        return low[close[0]]
    return nxt


def build_map(ep: dict) -> dict:
    def main_of(name):
        seen = set()
        while (name in ep and ep[name][1] and not POINTS.match(ep[name][1])
               and name not in seen):
            seen.add(name)
            nxt = ep[name][1]
            if not re.fullmatch(r"[^\s,]+", nxt):
                break                       # нотатка -- не ім'я, а коментар
            name = _resolve(nxt, ep)
        return name
    return {n: main_of(n) for n in sorted(ep)}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        path = find_epgp()
        ep, snap_time = roster(path)
    except (FileNotFoundError, RuntimeError, OSError, KeyError) as e:
        logger.error("EPGP не прочитано: %s", e)
        return 1
    if len(ep) < 50:
        logger.error("у ростері EPGP лише %d персонажів -- не переписуємо мапу", len(ep))
        return 1
    alts = build_map(ep)
    push = "--push" in sys.argv
    if push:
        # спершу підтягнути свіже: GitHub Actions щодня комітить дані,
        # а в робочій копії можуть бути чужі незакомічені зміни
        try:
            subprocess.run(["git", "pull", "-q", "--rebase", "--autostash", "origin", "master"],
                           cwd=BASE, check=True)
        except (subprocess.CalledProcessError, OSError) as e:
            logger.error("git pull не вдався: %s", e)
            return 1
    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f).get("members")
    if old == alts:
        logger.info("мапа твінів без змін (%d персонажів)", len(alts))
        return 0
    data = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "snapshot": datetime.fromtimestamp(snap_time, timezone.utc).isoformat() if snap_time else None,
        "members": alts,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
    mains = len(set(alts.values()))
    logger.info("мапа твінів: %d персонажів, %d мейнів (знімок %s)",
                len(alts), mains, data["snapshot"])
    if push:
        try:
            subprocess.run(["git", "add", OUT], cwd=BASE, check=True)
            # комітимо лише мапу, хоч би що ще лежало в індексі
            subprocess.run(["git", "commit", "-q", "-m", "EPGP: update alts map", "--", OUT],
                           cwd=BASE, check=True)
            for attempt in range(3):
                if subprocess.run(["git", "push", "-q", "origin", "master"], cwd=BASE).returncode == 0:
                    break
                logger.warning("push відхилено (спроба %d), підтягую і пробую ще", attempt + 1)
                subprocess.run(["git", "pull", "-q", "--rebase", "--autostash", "origin", "master"],
                               cwd=BASE, check=True)
            else:
                raise subprocess.CalledProcessError(1, "git push")
            logger.info("мапу запушено -- сайт підхопить її при наступному оновленні")
        except (subprocess.CalledProcessError, OSError) as e:
            logger.error("git push мапи не вдався: %s", e)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
