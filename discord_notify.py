"""
discord_notify.py -- сповіщення в Discord.

Основний шлях -- вебхук каналу #deus-vult (DISCORD_WEBHOOK_URL: секрет
GitHub Actions або рядок у .env). Так усі алерти збирачів ідуть з сервера
в канал, а не в особисті повідомлення з локального ПК.

Запасний шлях (лише локально) -- DM через бота (DISCORD_BOT_TOKEN у .env),
як було раніше.

Свій User-Agent обов'язковий: перед Discord стоїть Cloudflare, і дефолтний
заголовок бібліотеки він буває відбиває 403 (виміряно на freedom-logs 22.10).

Помилка відправки ніколи не ламає збирач, але й не зникає мовчки --
причина йде в лог.
"""

import logging
import os

import requests

logger = logging.getLogger(__name__)

_USER_ID = "421251618412036106"
_UA = "DeusVultSite/1.0 (+https://wow-deus-vult.github.io)"
_LIMIT = 1900          # Discord: 2000 символів на повідомлення


def _env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip()
    return ""


def _chunks(text: str):
    """Ріже довгий текст по рядках, щоб не впертись у ліміт Discord."""
    buf = ""
    for line in text.splitlines(keepends=True):
        while len(line) > _LIMIT:
            if buf:
                yield buf
                buf = ""
            yield line[:_LIMIT]
            line = line[_LIMIT:]
        if len(buf) + len(line) > _LIMIT:
            yield buf
            buf = ""
        buf += line
    if buf.strip():
        yield buf


def send_webhook(message: str) -> bool:
    url = _env("DISCORD_WEBHOOK_URL")
    if not url:
        return False
    ok = True
    for part in _chunks(message):
        try:
            r = requests.post(url, json={"content": part,
                                         "allowed_mentions": {"parse": []}},
                              headers={"User-Agent": _UA}, timeout=10)
            if r.status_code not in (200, 204):
                logger.warning("[discord] вебхук: %s %s", r.status_code, r.text[:200])
                ok = False
        except requests.RequestException as e:
            logger.warning("[discord] вебхук не доставлено: %s: %s", type(e).__name__, e)
            ok = False
    if ok:
        logger.info("[discord] надіслано в канал")
    return ok


def _send_bot_dm(message: str) -> bool:
    token = _env("DISCORD_BOT_TOKEN")
    if not token:
        logger.info("[discord] ні вебхука, ні токена бота -- сповіщення лише в лог")
        return False
    headers = {"Authorization": f"Bot {token}", "Content-Type": "application/json",
               "User-Agent": _UA}
    try:
        r = requests.post("https://discord.com/api/v10/users/@me/channels",
                          headers=headers, json={"recipient_id": _USER_ID}, timeout=10)
        if r.status_code != 200:
            logger.warning("[discord] не вдалось відкрити DM: %s %s", r.status_code, r.text[:200])
            return False
        channel_id = r.json()["id"]
        for part in _chunks(message):
            r2 = requests.post(f"https://discord.com/api/v10/channels/{channel_id}/messages",
                               headers=headers, json={"content": part}, timeout=10)
            if r2.status_code != 200:
                logger.warning("[discord] DM: %s %s", r2.status_code, r2.text[:200])
                return False
        return True
    except (requests.RequestException, KeyError, ValueError) as e:
        logger.warning("[discord] DM не доставлено: %s: %s", type(e).__name__, e)
        return False


def send(message: str) -> bool:
    """Канал #deus-vult, а якщо вебхука нема -- DM (локальний запуск)."""
    logger.info("[alert] %s", message.replace("\n", " | ")[:500])
    if send_webhook(message):
        return True
    return _send_bot_dm(message)


def send_dm(message: str) -> bool:
    """Стара назва -- її викликають усі збирачі. Тепер іде через send()."""
    return send(message)
