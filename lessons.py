"""Онлайн-уроки в Discord: препод зашёл в голосовой канал урока или включил демонстрацию —
Вега пишет в Telegram онлайн-ученикам (кто сегодня отметился «онлайн» и кто учится онлайн всегда, например Костя).

Нужен Discord-бот на сервере группы (без привилегированных интентов, только guilds + voice_states):
  DISCORD_TOKEN            — токен бота из Discord Developer Portal
  DISCORD_LESSON_CHANNEL   — id голосового канала урока (пусто — любой голосовой канал сервера)
  DISCORD_TEACHERS         — id аккаунтов преподов через запятую (или роль ниже)
  DISCORD_TEACHER_ROLE     — роль преподавателя на сервере, по умолчанию «Преподаватель»
"""
import asyncio
import logging
import os
import re
import time

log = logging.getLogger("ultron.discord")

TOKEN = os.environ.get("DISCORD_TOKEN", "")
CHANNEL = int(os.environ.get("DISCORD_LESSON_CHANNEL", "0") or 0)
TEACHERS = {int(x) for x in re.findall(r"\d+", os.environ.get("DISCORD_TEACHERS", ""))}
TEACHER_ROLE = os.environ.get("DISCORD_TEACHER_ROLE", "Преподаватель").strip().lower()
REPEAT = float(os.environ.get("DISCORD_REPEAT_MINUTES", "40")) * 60  # одна пара — одно уведомление

C = None            # модуль bot.py
last = {"t": 0.0}
client = None


def is_teacher(member) -> bool:
    return member.id in TEACHERS or any(r.name.strip().lower() == TEACHER_ROLE for r in getattr(member, "roles", []))


def started(member, before, after) -> bool:
    """Урок начался: препод вошёл в канал урока или включил там демонстрацию экрана."""
    ch = after.channel
    if not ch or (CHANNEL and ch.id != CHANNEL) or not is_teacher(member):
        return False
    joined = before.channel is None or before.channel.id != ch.id
    stream = bool(after.self_stream) and not bool(before.self_stream)
    return joined or stream


async def on_voice(member, before, after):
    if not started(member, before, after) or time.time() - last["t"] < REPEAT:
        return
    last["t"] = time.time()
    ch = after.channel
    url = f"https://discord.com/channels/{ch.guild.id}/{ch.id}"
    try:
        await C.lesson_started(url, ch.name, member.display_name)
    except Exception as e:
        log.warning("уведомление об уроке не ушло: %s", e)


def start():
    """Поднять Discord-клиента рядом с Telegram-ботом (если задан токен)."""
    global client
    if not TOKEN:
        return None
    import discord
    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = True
    intents.members = False
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready():
        log.info("Discord: вошёл как %s, серверов: %d, канал урока: %s", client.user, len(client.guilds), CHANNEL or "любой")

    @client.event
    async def on_voice_state_update(member, before, after):
        await on_voice(member, before, after)

    async def run():
        try:
            await client.start(TOKEN)
        except Exception as e:  # Discord не должен ронять Telegram-бота
            log.warning("Discord не поднялся: %s", e)

    return asyncio.create_task(run())


def register(core):
    global C
    C = core
