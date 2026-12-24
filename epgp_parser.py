"""
epgp_parser.py — спільний парсер EPGP.lua для всіх fetch-скриптів Deus Vult.

ПРОБЛЕМА, яку вирішує:
  EPGP-аддон зберігає ростери КІЛЬКОХ гільдій у profiles:
    - "Deus Vult"  — наша
    - "Deus VuIt"  — наш двійник (велика латинська I замість малої l)
    - "Blue Oyster Bar", "End point", ... — ЧУЖІ гільдії
  Старий парсер брав один снапшот за max(time) і ловив лише блоки,
  де ["time"] стоїть перед ["roster_info"]. Це давало два роди помилок:
    1) зникали наші гравці з блоку-двійника "Deus VuIt" (Cutecut, Palm, Magnum...);
    2) у деяких випадках підхоплювалися ЧУЖІ гравці (Limko, Konstan з "End point"),
       бо прив'язка снапшоту до гільдії плуталась.

РІШЕННЯ:
  Прив'язуємося не до time, а до НАЗВИ ГІЛЬДІЇ-ПРОФІЛЮ.
  Беремо гравців ТІЛЬКИ з блоків нашої гільдії (Deus Vult / Deus VuIt),
  об'єднуємо їх. Чужі профілі ігноруються повністю.

Структура EPGP (важливі відступи):
  <4 таби>["Назва гільдії"] = {
      ["log"] = { ... },
      ["snapshot"] = {
          ["time"] = ...,
          <6 табів>["roster_info"] = {
              { "Ім'я", -- [1]
                "CLASS", -- [2]
                "", -- [3]
              }, ...
"""

import re

KNOWN_CLASSES = {
    "DEATHKNIGHT", "DRUID", "HUNTER", "MAGE", "PALADIN",
    "PRIEST", "ROGUE", "SHAMAN", "WARLOCK", "WARRIOR",
}

# Назви профілів НАШОЇ гільдії (обидва написання: l та латинська I).
OUR_GUILD_NAMES = {"Deus Vult", "Deus VuIt"}

# Гравці яких немає в EPGP але вони рейдять з нами (тріали, гості тощо).
# Додавай вручну: "Ім'яГравця",
EXTRA_MEMBERS = {
     "Пак'тайтус",
     "Sanya",
     "Palpatine",
     "Slicendice",
     "Rambo",
     "Ramboss",
     "Капуста",
     "Зорекрила",
}


def _resolve_epgp_path():
    """Найсвіжіший epgp.lua з WoW-інсталяцій; фолбек — копія в репо.

    Живі файли лежать у SavedVariables акаунтів і оновлюються самі при
    виході з гри — копію в репо більше не треба оновлювати руками."""
    import glob as _glob
    import os as _os
    candidates = _glob.glob(
        r"D:\world of warcraft*\WTF\Account\*\SavedVariables\epgp.lua")
    candidates = [p for p in candidates if "копія" not in p.lower()]
    repo_copy = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "EPGP.lua")
    if _os.path.exists(repo_copy):
        candidates.append(repo_copy)
    if not candidates:
        return "EPGP.lua"
    return max(candidates, key=_os.path.getmtime)


ALTS_FILE = "data/epgp_alts.json"


def _alts_members(verbose):
    """Персонажі з data/epgp_alts.json -- свіжа мапа, яку щотижня пушить
    sync_epgp.py з живого EPGP. На GitHub Actions гри нема, тож без неї
    збирачі брали б лише копію EPGP.lua в репо (застиглу на 26.06)."""
    import json as _json
    import os as _os
    path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ALTS_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            names = set(_json.load(f).get("members", {}))
    except (OSError, ValueError) as e:
        if verbose:
            print(f"   {ALTS_FILE} не прочитано ({e})")
        return set()
    if verbose:
        print(f"   {ALTS_FILE}: {len(names)} гравців")
    return names


def parse_epgp_members(path=None, our_guilds=OUR_GUILD_NAMES, verbose=True):
    """
    Повертає set імен гравців з ростерів нашої гільдії (обидва написання).
    Чужі гільдії (Blue Oyster Bar, End point тощо) ігноруються.
    path=None → найсвіжіший epgp.lua з інсталяцій (див. _resolve_epgp_path)
    плюс свіжа мапа data/epgp_alts.json; явний path -- лише цей файл.
    """
    fresh = set()
    if path is None:
        fresh = _alts_members(verbose)
        path = _resolve_epgp_path()
    if verbose:
        print(f"   EPGP файл: {path}")
    with open(path, encoding="utf-8", errors="replace") as f:
        content = f.read()

    # профілі гільдій — рівно 4 таби на початку рядка: ^\t\t\t\t["Назва"] = {
    profile_marks = [
        (m.start(), m.group(1))
        for m in re.finditer(r'(?m)^\t{4}\["([^"]+)"\]\s*=\s*\{', content)
    ]
    roster_starts = [m.start() for m in re.finditer(r'\["roster_info"\]\s*=\s*\{', content)]

    pat_player = re.compile(
        r'"([^"]+)",\s*--\s*\[1\]\s*\r?\n\s*"([A-Z ]+)",\s*--\s*\[2\]'
    )

    def guild_of(roster_pos):
        """Назва гільдії-профілю, що стоїть найближче ПЕРЕД цим roster_info."""
        g = None
        for pos, name in profile_marks:
            if pos < roster_pos:
                g = name
            else:
                break
        return g

    names = set()
    taken_blocks = 0
    for i, rs in enumerate(roster_starts):
        rend = roster_starts[i + 1] if i + 1 < len(roster_starts) else len(content)
        if guild_of(rs) not in our_guilds:
            continue
        taken_blocks += 1
        segment = content[rs:rend]
        for pm in pat_player.finditer(segment):
            cls = pm.group(2).strip().replace(" ", "")
            if cls in KNOWN_CLASSES:
                names.add(pm.group(1))

    # Свіжий ростер (з тижневої мапи) + ручний список
    names.update(fresh)
    names.update(EXTRA_MEMBERS)

    if verbose:
        extra = len(EXTRA_MEMBERS)
        print(f"   EPGP: {len(names)} гравців (з {taken_blocks} ростер-блоків нашої гільдії{f' + {extra} вручну' if extra else ''})")
    return names


if __name__ == "__main__":
    members = parse_epgp_members()
    print(f"\nУсього: {len(members)}")
    for who in ("Мараксус", "Cutecut", "Palm", "Magnum", "Limko", "Konstan"):
        print(f"  {who}: {who in members}")
