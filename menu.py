"""Меню старосты /menu как у Ghostlink: rich-карточка — баннер в <figure>, кнопки <tg-button-row> без align
(тогда Telegram растягивает их ровно), подписи жирные. MENU_STYLE=photo — баннер + обычная клавиатура под ним.
Режимы rich и photo оставляют отдельную клавиатуру под rich-сообщением или фото."""
import asyncio
import html
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNotFound
from aiogram.methods import EditMessageText
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaAnimation,
                           InputMediaPhoto,
                           InputRichMessage, InputRichMessageMedia, Message)

log = logging.getLogger("ultron.menu")
router = Router()
C = None  # модуль бота, задаётся в register()
PENDING: dict[int, tuple[str, int]] = {}  # user_id -> (что ждём, id)
ACTIVE: dict[int, int] = {}  # личный чат старосты -> message_id последнего меню
BANNERS = Path(__file__).resolve().parent / "assets" / "banners"
RICH = {"ok": True}  # при отказе Telegram отключаем rich до перезапуска
esc = html.escape

# премиум-эмодзи ProtectStatus (как в Ghostlink) — в тексте rich-сообщения рендерятся
E = {
    "shield": ("5902016123972358349", "🛡"), "device": ("5895652322469482989", "📱"),
    "check": ("5895514131896733546", "✅"), "cross": ("5893163582194978381", "❌"),
    "clock": ("5902050947567194830", "⏰"), "rocket": ("6041705726206808304", "🚀"),
    "stats": ("5895444149699612825", "📊"), "info": ("5893290369629556374", "💡"),
    "sparkle": ("5893321843149902412", "✨"), "star": ("5893494861612455015", "⭐️"),
    "warning": ("5904692292324692386", "⚠️"), "profile": ("5902335789798265487", "👤"),
    "link": ("5902449142575141204", "🔗"), "trophy": ("5893376775781617954", "🏆"),
}


def em(name: str) -> str:
    i, fb = E[name]
    return f'<tg-emoji emoji-id="{i}">{fb}</tg-emoji>'


RICH_ICONS = {i: em(name) for name, (i, _) in E.items()}
ICON = {"access": "shield", "roll": "check", "who": "profile", "chat": "device", "rules": "warning", "report": "rocket", "persona": "sparkle",
        "notes": "info", "rem": "clock", "people": "profile", "stats": "stats", "sync": "shield", "pick": "device"}


def b(text: str, data: str, style: str | None = None) -> InlineKeyboardButton:
    """Кнопка как у Ghostlink: чистый текст без эмодзи, иконка — премиум-эмодзи ProtectStatus (если боту доступно)."""
    text = re.sub(r"^[^\w«(+\-]+\s*", "", text) or text
    icon = ICON.get(data.split(":")[1] if ":" in data else "")
    return InlineKeyboardButton(text=text, callback_data=data, style=style, icon_custom_emoji_id=E[icon][0] if icon else None)


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


BACK = lambda data="m:home": b("◀️ Назад", data)


def rich_buttons(k: InlineKeyboardMarkup) -> str:
    """Сохраняем раскладку клавиатуры и встраиваем кнопки в Rich HTML."""
    rows = []
    for row in k.inline_keyboard:
        buttons = []
        for btn in row:
            style = f' style="{esc(btn.style)}"' if btn.style else ""
            if btn.callback_data is not None:
                if not 1 <= len(btn.callback_data.encode("utf-8")) <= 64:
                    raise ValueError("callback_data должна занимать от 1 до 64 байт")
                attrs = f'type="callback_data"{style} data="{esc(btn.callback_data)}"'
            elif btn.url:
                attrs = f'type="url"{style} url="{esc(btn.url)}"'
            else:
                continue
            icon = RICH_ICONS.get(btn.icon_custom_emoji_id)
            label = (icon + " " if icon else "") + f"<b>{esc(btn.text)}</b>"  # как в Ghostlink/Hermes: жирная подпись
            buttons.append(f"<tg-button {attrs}>{label}</tg-button>")
        for i in range(0, len(buttons), 8):
            rows.append("<tg-button-row>" + "".join(buttons[i:i + 8]) + "</tg-button-row>")  # без align — кнопки растягиваются ровно
    return "".join(rows)


# ---------- отправка ----------
_HASH: dict[str, str] = {}


ANIM = {"ok": os.getenv("MENU_ANIM", "0") == "1"}  # живые баннеры (mp4) в rich-карточке; откат на png, если Telegram не принял


def anim_on(key: str) -> bool:
    return ANIM["ok"] and (BANNERS / f"{key}.mp4").exists()


def bkey(key: str, ext: str = "png") -> str:
    """Ключ кеша file_id: меняется, когда баннер перерисован."""
    if (key, ext) not in _HASH:
        import hashlib
        _HASH[(key, ext)] = hashlib.md5((BANNERS / f"{key}.{ext}").read_bytes()).hexdigest()[:10]
    bot_id = C.ME.get("id") or 0  # file_id привязан к боту: у нового бота старые номера не работают
    return f"banner:{bot_id}:{key}:{ext}:{_HASH[(key, ext)]}"


def photo(key: str):
    return C.setting(0, bkey(key)) or FSInputFile(BANNERS / f"{key}.png")


def video(key: str):
    return C.setting(0, bkey(key, "mp4")) or FSInputFile(BANNERS / f"{key}.mp4", filename=f"{key}.mp4")


def _file_id(obj, mime: str | None) -> str | None:
    """file_id нужного файла из ответа Telegram (для видео — не превью-картинка)."""
    if isinstance(obj, dict):
        if "file_id" in obj and (mime is None or obj.get("mime_type") == mime):
            return obj["file_id"]
        for v in obj.values():
            if (r := _file_id(v, mime)):
                return r
    elif isinstance(obj, list):
        for v in reversed(obj):  # у фото последний — самый большой размер
            if (r := _file_id(v, mime)):
                return r
    return None


def cache_photo(key: str, sent, ext: str = "png") -> None:
    """Запомнить file_id баннера из ответа Telegram, чтобы не грузить файл каждый раз."""
    if C.setting(0, bkey(key, ext)) or not isinstance(sent, Message):
        return
    fid = _file_id(sent.model_dump(exclude_none=True), "video/mp4" if ext == "mp4" else None)
    if fid:
        C.set_setting(0, bkey(key, ext), fid)


def classic(h: str) -> str:
    """Rich-HTML → подпись к фото (если rich недоступен)."""
    h = re.sub(r"<h\d>(.*?)</h\d>", r"<b>\1</b>\n", h)
    h = re.sub(r"</tr>", "\n", h)
    h = re.sub(r"</t[dh]>", " · ", h)
    h = re.sub(r"<br\s*/?>|</p>|<hr\s*/?>|</summary>|</footer>|</blockquote>", "\n", h)
    h = re.sub(r"<(?!/?(b|i|u|s|code|a|tg-emoji)\b)[^>]+>", "", h)
    h = re.sub(r"\n{3,}", "\n\n", h).strip()
    if len(h) > 1024:  # подпись не больше 1024 — режем уже без тегов, чтобы не разорвать HTML
        h = html.escape(re.sub(r"<[^>]+>", "", h))[:1000].rsplit("\n", 1)[0] + "\n…"
    return h


def rich_card(key: str, body: str, k: InlineKeyboardMarkup, style: str) -> InputRichMessage | None:
    if (key != "roll" and not RICH["ok"]) or style not in ("richbuttons", "rich"):
        return None
    anim = anim_on(key)
    content = (f'<figure><video src="tg://video?id={key}"/></figure>' if anim
               else f'<figure><img src="tg://photo?id={key}"/></figure>') + body
    if style == "richbuttons":
        content += rich_buttons(k)
    # Лимиты относятся к тексту и блокам, включая строки таблиц. Для длинного экрана
    # используем фото локально, остальные разделы по-прежнему открываются в rich.
    blocks = re.findall(r"<(?:img|video|p|h[1-6]|table|tr|details|blockquote|footer|tg-button-row)\b", content)
    if len(blocks) > 500 or len(html.unescape(re.sub(r"<[^>]+>", "", content))) > 32768:
        return None
    return InputRichMessage(html=content, skip_entity_detection=True,
                            media=[InputRichMessageMedia(id=key, media=InputMediaAnimation(media=video(key)) if anim
                                                         else InputMediaPhoto(media=photo(key)))])


def forget_banner(key: str):
    """Telegram не принял сохранённый file_id — забываем, следующая отправка загрузит файл заново."""
    for ext in ("png", "mp4"):
        if (BANNERS / f"{key}.{ext}").exists():
            C.set_setting(0, bkey(key, ext), None)


async def attendance_card(uid: int, day: str, status: str | None = None, message: Message | None = None):
    """Отдельная карточка в личке. Не заменяет открытое меню старосты."""
    if uid <= 0 or message and message.chat.id != uid:
        raise ValueError("Для переклички нужна личка участника")

    def option(key, label, style=None):
        return InlineKeyboardButton(text=("✓ " if status == key else "") + label,
                                    callback_data=f"att:{key}:{day}", style=style)

    buttons = kb([option("yes", "Буду", "success"), option("online", "Онлайн", "primary")],
                 [option("late", "Опоздаю"), option("no", "Не буду", "danger")])
    date = datetime.strptime(day, "%Y-%m-%d").strftime("%d.%m")
    answer = f"Твой ответ — {C.ATT[status]}. Можно изменить." if status else "Ответ увидят староста и те, кому он дал доступ."
    body = f"<p><b>{date}</b> · {answer}</p>"
    caption = f"Будешь сегодня на парах ({date})?\n{answer}"
    if message:
        ref = dict(chat_id=uid, message_id=message.message_id)
        if message.photo:
            return await C.bot.edit_message_caption(**ref, caption=caption, reply_markup=buttons)
        if message.text:  # карточка прежней версии
            return await C.bot.edit_message_text(**ref, text=caption, reply_markup=buttons)
    for attempt in range(2):
        try:
            rich = rich_card("roll", body, buttons, "richbuttons")
            if message:
                return await C.bot(EditMessageText(**ref, rich_message=rich, parse_mode=None))
            sent = await C.bot.send_rich_message(chat_id=uid, rich_message=rich, protect_content=True)
            cache_photo("roll", sent)
            return sent
        except (TelegramBadRequest, TelegramNotFound) as exc:
            if "not modified" in exc.message.lower():
                return
            if not attempt and C.setting(0, bkey("roll")) and re.search(r"file|identifier|media|photo", exc.message, re.I):
                forget_banner("roll")
                continue
            if message:
                raise
            break
    # Старые версии Bot API могут не поддерживать rich. Кнопки остаются под баннером.
    try:
        sent = await C.bot.send_photo(uid, photo("roll"), caption=caption, reply_markup=buttons, protect_content=True)
        cache_photo("roll", sent)
        return sent
    except TelegramBadRequest:
        forget_banner("roll")
        return await C.bot.send_message(uid, caption, reply_markup=buttons, protect_content=True)


async def show(chat_id: int, key: str, body: str, k: InlineKeyboardMarkup, message_id: int | None = None,
               _retry: bool = True):
    try:
        await _show(chat_id, key, body, k, message_id)
    except TelegramBadRequest as e:
        if _retry and re.search(r"file|identifier|media|photo", str(e), re.I):
            log.warning("баннер %s не принят (%s) — гружу файл заново", key, e)
            forget_banner(key)
            await show(chat_id, key, body, k, message_id, _retry=False)
        else:
            raise


async def _show(chat_id: int, key: str, body: str, k: InlineKeyboardMarkup, message_id: int | None = None):
    style = os.getenv("MENU_STYLE", "richbuttons")  # .env загружается после импорта menu
    rich = rich_card(key, body, k, style)
    if rich is not None:
        markup = {"reply_markup": k} if style == "rich" else {}
        try:
            if message_id:
                sent = await C.bot(EditMessageText(chat_id=chat_id, message_id=message_id, rich_message=rich,
                                                   parse_mode=None, **markup))
            else:
                sent = await C.bot.send_rich_message(chat_id=chat_id, rich_message=rich, **markup)
                ACTIVE[chat_id] = sent.message_id
        except TelegramBadRequest as e:
            text = e.message.lower()
            if "not modified" in text:
                return
            if anim_on(key) and re.search(r"video|animation|media|document|file", text):
                log.warning("живой баннер не принят (%s) — дальше картинки", e)
                ANIM["ok"] = False
                await show(chat_id, key, body, k, message_id)
                return
            no_method = "unknown method" in text or "method not found" in text
            no_rich = "rich" in text and (style == "rich" or "unsupported" in text or "not supported" in text)
            bad_buttons = style == "richbuttons" and ("button" in text or re.search(r"(unknown|unsupported) (start )?tag", text))
            if no_method or no_rich or bad_buttons:
                log.warning("Telegram не поддерживает rich-меню, переключаюсь на фото: %s", e)
                RICH["ok"] = False
            elif message_id:
                log.info("rich-меню не отредактировал (%s) — шлю заново", e)
                await show(chat_id, key, body, k)
                try:
                    await C.bot.delete_message(chat_id, message_id)
                except TelegramBadRequest:
                    pass
                return
            else:
                raise
        else:
            cache_photo(key, sent, "mp4" if anim_on(key) else "png")
            return
    # как у Ghostlink: фото + подпись (на главной — только баннер, без текста)
    cap = None if key == "home" else (classic(body) or None)
    if message_id:
        try:
            await C.bot.edit_message_media(chat_id=chat_id, message_id=message_id, reply_markup=k,
                                           media=InputMediaPhoto(media=photo(key), caption=cap, parse_mode="HTML"))
            return
        except TelegramBadRequest as e:
            if "not modified" in str(e).lower():
                return
    sent = await C.bot.send_photo(chat_id, photo(key), caption=cap, reply_markup=k, parse_mode="HTML")
    ACTIVE[chat_id] = sent.message_id
    cache_photo(key, sent)


# ---------- данные ----------
def chats() -> list[tuple[int, str]]:
    return C.db.execute("SELECT chat_id,title FROM chats ORDER BY title").fetchall()


def cur_chat() -> int | None:
    ids = [c for c, _ in chats()]
    cid = C.setting(0, "menu_chat")
    return cid if cid in ids else (ids[0] if ids else None)


def title(cid: int | None) -> str:
    row = C.db.execute("SELECT title FROM chats WHERE chat_id=?", (cid,)).fetchone() if cid else None
    return row[0] if row else str(cid or "—")


def when(ts) -> str:
    return datetime.fromtimestamp(ts).strftime("%d.%m %H:%M") if ts else "ещё не было"


def pct(v: float) -> str:
    return f"{round(v * 100)}%"


def count(sql: str, *args) -> int:
    return C.db.execute(sql, args).fetchone()[0]


def chat_head(cid: int) -> str:
    active = C.setting(cid, "active", True)
    copy = C.setting(cid, "mode", {}).get("mode") == "copy"
    return (f"<p>{em('device')} <b>{esc(title(cid))}</b><br>"
            f"{em('check') if active else em('cross')} Сама влезает · <b>{pct(C.chance(cid)) if active else 'выкл'}</b><br>"
            f"{em('sparkle')} Режим · <b>{'копирование' if copy else 'обычный'}</b></p>")


# ---------- экраны: (баннер, rich-HTML, кнопки) ----------
def scr_home():
    cid = cur_chat()
    if cid:
        body = chat_head(cid) + (
            "<table bordered striped><tr><th>Сообщений</th><th>Людей</th><th>Правил</th><th>Напоминаний</th></tr>"
            f"<tr><td>{count('SELECT count(*) FROM messages WHERE chat_id=?', cid)}</td>"
            f"<td>{count('SELECT count(*) FROM people WHERE user_id!=?', C.ME['id'])}</td>"
            f"<td>{len(C.rules(cid))}</td>"
            f"<td>{count('SELECT count(*) FROM reminders WHERE chat_id=? AND done=0', cid)}</td></tr></table>")
    else:
        body = f"<p>{em('info')} Добавь меня в группу и напиши там что-нибудь — тут появится чат.</p>"
    body = ""  # главная как у Ghostlink: только баннер и кнопки
    k = kb([b("📋 Перекличка", "m:roll"), b("👀 Кто сегодня", "m:who", "success")],
           [b("Отчёт", "m:report"), b("Доступ к сводке", "m:access")],
           [b("⚙️ Настройки", "m:chat"), b("⚡ Правила", "m:rules")],
           [b("😈 Характер", "m:persona", "primary"), b("📌 Заметки", "m:notes")],
           [b("⏰ Напоминания", "m:rem"), b("👥 Люди", "m:people")],
           [b(f"💬 Чат: {title(cid)[:24]}", "m:pick")] if len(chats()) > 1 else None,
           [b("📊 Статистика", "m:stats")],
           [b("☁️ Сохранить в GitHub", "m:sync", "success")])
    return "home", body, k


def scr_pick():
    cur = cur_chat()
    return "chat", f"<p>{em('device')} <b>Какой чат настраиваем?</b></p>", kb(
        *[[b(("✅ " if c == cur else "💬 ") + (t or str(c))[:30], f"m:setchat:{c}", "success" if c == cur else None)]
          for c, t in chats()], [BACK()])


def scr_chat(cid: int):
    active = C.setting(cid, "active", True)
    copy = C.setting(cid, "mode", {}).get("mode") == "copy"
    ch = C.chance(cid)
    body = chat_head(cid) + (
        f"<details><summary>{em('info')} <b>Что это значит</b></summary>"
        "<p>Шанс — как часто Вега сама вставляет реплику, реакцию или стикер, когда к ней не обращались.<br>"
        "Копирование — Вега пишет манерой старосты: его словечки, опечатки, без запятых.</p></details>")
    k = kb([b("✅ Сама влезает: вкл" if active else "⛔ Сама влезает: выкл", "m:act", "success" if active else "danger")],
           [b(("• " if abs(ch - v) < 0.001 else "") + pct(v), f"m:ch:{v}") for v in (0.05, 0.1, 0.2, 0.35, 0.5)],
           [b("🪞 Режим: копирование" if copy else "🗣 Режим: обычный", "m:mode", "primary")],
           [BACK()])
    return "chat", body, k


def scr_list(cid: int, what: str):
    items = C.rules(cid) if what == "rules" else C.notes(cid)
    hint = ("Выполняются всегда. Можно давать прямо в чате: «вега новое правило: …»" if what == "rules"
            else "Факты о группе: пары, дедлайны, кто за что отвечает")
    rows = "".join(f"<tr><td>{n}</td><td>{esc(t)}</td></tr>" for n, (_, t) in enumerate(items, 1))
    body = (f"<p>{em('device')} <b>{esc(title(cid))}</b></p>"
            + (f"<table bordered striped>{rows}</table>" if rows else f"<p>{em('info')} Пока пусто</p>")
            + f"<footer>{em('warning' if what == 'rules' else 'info')} {esc(hint)}</footer>")
    dels = [b(f"🗑 {n}", f"m:del{what}:{i}", "danger") for n, (i, _) in enumerate(items, 1)]
    return what, body, kb(*[dels[i:i + 4] for i in range(0, len(dels), 4)],
                          [b("➕ Добавить", f"m:add{what}", "success")], [BACK()])


def scr_rem(cid: int):
    rows = C.db.execute("SELECT id,at,text FROM reminders WHERE chat_id=? AND done=0 ORDER BY at", (cid,)).fetchall()
    table = "".join(f"<tr><td>{n}</td><td>{when(at)}</td><td>{esc(t)}</td></tr>" for n, (_, at, t) in enumerate(rows, 1))
    body = (f"<p>{em('device')} <b>{esc(title(cid))}</b></p>"
            + (f"<table bordered striped><tr><th>#</th><th>Когда</th><th>Что</th></tr>{table}</table>" if table
               else f"<p>{em('clock')} Нет запланированных</p>")
            + f"<footer>{em('info')} Новые ставятся в чате: «вега напомни завтра в 8:30 …»</footer>")
    dels = [b(f"🗑 {n}", f"m:delrem:{i}", "danger") for n, (i, _, _) in enumerate(rows, 1)]
    return "rem", body, kb(*[dels[i:i + 4] for i in range(0, len(dels), 4)], [BACK()])


def scr_persona():
    p = C.persona()
    body = (f"<p>{em('sparkle')} <b>Базовый характер</b> — Вега: острая на язык, сильно подкалывает, без мата, отвечает "
            "коротко как живой человек, держит позицию в споре, за старосту горой.</p>"
            f"<blockquote>{esc(p) if p else 'Своих указаний пока нет'}</blockquote>"
            f"<footer>{em('info')} Свои указания поверх базового, для всех чатов: «подкалывай мягче», «называй меня шеф»</footer>")
    return "persona", body, kb([b("✏️ Изменить", "m:setpersona", "success"), b("🗑 Сбросить", "m:resetpersona", "danger")],
                               [BACK()])


def scr_people(page: int = 0):
    rows = C.db.execute("SELECT user_id,name,facts,msg_count FROM people WHERE user_id!=? ORDER BY msg_count DESC",
                        (C.ME["id"],)).fetchall()
    per = 10
    part = rows[page * per:(page + 1) * per]
    table = "".join(f"<tr><td>{esc(n)}</td><td>{c}</td><td>{len(json.loads(f or '[]'))}</td></tr>" for _, n, f, c in part)
    body = (f"<p>{em('profile')} Всего <b>{len(rows)}</b></p>"
            + (f"<table bordered striped><tr><th>Кто</th><th>Сообщений</th><th>Фактов</th></tr>{table}</table>" if table
               else f"<p>{em('info')} Пока никого</p>"))
    btns = [b(f"👤 {n[:18]}", f"m:person:{i}") for i, n, *_ in part]
    nav = ([b("◀️", f"m:people:{page - 1}")] if page > 0 else []) + \
          ([b("▶️", f"m:people:{page + 1}")] if (page + 1) * per < len(rows) else [])
    return "people", body, kb(*[btns[i:i + 2] for i in range(0, len(btns), 2)], nav or None, [BACK()])


def scr_person(uid: int):
    row = C.db.execute("SELECT name,username,facts,msg_count,last_seen FROM people WHERE user_id=?", (uid,)).fetchone()
    if not row:
        return scr_people()
    n, u, f, c, ls = row
    facts = json.loads(f or "[]")
    body = (f"<h4>{em('profile')} {esc(n)}</h4>"
            f"<p>{'@' + esc(u) + '<br>' if u else ''}<code>{uid}</code> · {c} сообщ. · был {when(ls)}</p>"
            f"<details open><summary>{em('info')} <b>Что Вега о нём знает</b></summary>"
            + ("".join(f"<p>{k}. {esc(x)}</p>" for k, x in enumerate(facts, 1)) or "<p>ничего</p>") + "</details>")
    dels = [b(f"🗑 {k}", f"m:delfact:{uid}:{k - 1}", "danger") for k in range(1, len(facts) + 1)]
    return "people", body, kb(*[dels[i:i + 4] for i in range(0, len(dels), 4)],
                              [b("➕ Добавить факт", f"m:addfact:{uid}", "success")], [BACK("m:people")])


def scr_stats():
    cid = cur_chat() or 0
    day = int(datetime.now().timestamp()) - 86400
    top = C.db.execute("SELECT name,count(*) FROM messages WHERE chat_id=? AND user_id!=? GROUP BY user_id "
                       "ORDER BY 2 DESC LIMIT 5", (cid, C.ME["id"])).fetchall()
    medals = ["🥇", "🥈", "🥉", "4", "5"]
    body = (f"<p>{em('device')} <b>{esc(title(cid))}</b></p>"
            "<table bordered striped>"
            f"<tr><td>Сообщений за сутки</td><td>{count('SELECT count(*) FROM messages WHERE chat_id=? AND date>=?', cid, day)}</td></tr>"
            f"<tr><td>Всего сообщений</td><td>{count('SELECT count(*) FROM messages')}</td></tr>"
            f"<tr><td>Вега написала</td><td>{count('SELECT count(*) FROM messages WHERE user_id=?', C.ME['id'])}</td></tr>"
            f"<tr><td>Стикеров знает</td><td>{count('SELECT count(*) FROM stickers')}</td></tr>"
            f"<tr><td>GitHub</td><td>{when(C.setting(0, 'last_sync'))}</td></tr></table>"
            f"<h4>{em('trophy')} Самые болтливые</h4>"
            + ("<table bordered striped>" + "".join(f"<tr><td>{medals[i]}</td><td>{esc(n)}</td><td>{c}</td></tr>"
                                                     for i, (n, c) in enumerate(top)) + "</table>" if top
               else "<p>пока никого</p>"))
    return "stats", body, kb([BACK()])


PROMPTS = {
    "rules": "Напиши правило одним сообщением. Например: «если много пишут — пиши: пишите суть чуть тише»",
    "notes": "Напиши заметку одним сообщением. Например: «лаба 3 по базам до пятницы»",
    "persona": "Напиши, каким должен быть характер (дополнение к базовому)",
    "fact": "Напиши факт об этом человеке",
}


# ---------- обработчики ----------
def is_owner(uid: int | None) -> bool:
    return bool(uid) and uid in C.OWNER_IDS


async def open_menu(m: Message) -> None:
    if not is_owner(m.from_user and m.from_user.id):
        return
    if m.chat.type == "private":
        await show(m.chat.id, *scr_home())
        return
    C.set_setting(0, "menu_chat", m.chat.id)
    try:
        await show(m.from_user.id, *scr_home())
        await m.reply("меню скинула в личку")
    except (TelegramForbiddenError, TelegramBadRequest):
        await m.reply("нажми Start у меня в личке, потом /menu")


async def on_private(m: Message) -> bool:
    """Ввод текста для меню. True — сообщение обработано."""
    uid = m.from_user.id if m.from_user else 0
    if not is_owner(uid) or uid not in PENDING or not m.text:
        return False
    what, target = PENDING.pop(uid)
    text = m.text.strip()[:800]
    if text.lower() in ("отмена", "/cancel"):
        await m.answer("ок, отменил")
        return True
    db, now = C.db, int(datetime.now().timestamp())
    if what in ("rules", "notes"):
        db.execute(f"INSERT INTO {what}(chat_id,text,date) VALUES(?,?,?)", (target, text, now))
        scr = scr_list(target, what)
    elif what == "persona":
        C.set_setting(0, "persona", text)
        scr = scr_persona()
    else:
        row = db.execute("SELECT facts FROM people WHERE user_id=?", (target,)).fetchone()
        if row:
            facts = json.loads(row[0] or "[]") + [text]
            db.execute("UPDATE people SET facts=? WHERE user_id=?", (json.dumps(facts[-30:], ensure_ascii=False), target))
        scr = scr_person(target)
    db.commit()
    C.dirty["v"] = True
    await show(m.chat.id, *scr)
    return True


@router.callback_query(F.data.startswith("m:"))
async def on_cb(cb: CallbackQuery):
    if not is_owner(cb.from_user.id):
        await cb.answer("это меню старосты")
        return
    if not isinstance(cb.message, Message) or cb.message.chat.id != cb.from_user.id:
        await cb.answer("это меню устарело, открой /menu")
        return
    known = ACTIVE.setdefault(cb.from_user.id, cb.message.message_id)  # после перезапуска бота память пустая — меню живое
    if cb.message.message_id != known:
        await cb.answer("это меню устарело, открой /menu")
        return
    parts = cb.data.split(":")
    act, args = parts[1], parts[2:]
    db = C.db
    cid = cur_chat()
    toast = None
    if act in ("chat", "act", "ch", "mode", "rules", "notes", "delrules", "delnotes", "addrules", "addnotes", "rem", "delrem") \
            and not cid:
        await cb.answer("сначала добавь меня в группу и напиши там что-нибудь", show_alert=True)
        return
    if act == "pick":
        scr = scr_pick()
    elif act == "setchat":
        C.set_setting(0, "menu_chat", int(args[0]))
        scr = scr_home()
    elif act == "chat":
        scr = scr_chat(cid)
    elif act == "act":
        C.set_setting(cid, "active", not C.setting(cid, "active", True))
        scr = scr_chat(cid)
    elif act == "ch":
        C.set_setting(cid, "chance", float(args[0]))
        scr, toast = scr_chat(cid), f"шанс {pct(float(args[0]))}"
    elif act == "mode":
        copy = C.setting(cid, "mode", {}).get("mode") == "copy"
        C.set_setting(cid, "mode", {"mode": "normal"} if copy else {"mode": "copy", "user_id": cb.from_user.id})
        scr = scr_chat(cid)
    elif act in ("rules", "notes"):
        scr = scr_list(cid, act)
    elif act in ("delrules", "delnotes"):
        table = act[3:]
        db.execute(f"DELETE FROM {table} WHERE chat_id=? AND id=?", (cid, int(args[0])))
        db.commit()
        C.dirty["v"] = True
        scr, toast = scr_list(cid, table), "удалила"
    elif act in ("addrules", "addnotes", "setpersona", "addfact"):
        what = {"addrules": "rules", "addnotes": "notes", "setpersona": "persona", "addfact": "fact"}[act]
        PENDING[cb.from_user.id] = (what, int(args[0]) if act == "addfact" else cid or 0)
        await cb.answer()
        await cb.message.answer(PROMPTS[what] + "\n\n(или «отмена»)")
        return
    elif act == "rem":
        scr = scr_rem(cid)
    elif act == "delrem":
        db.execute("DELETE FROM reminders WHERE chat_id=? AND id=?", (cid, int(args[0])))
        db.commit()
        scr, toast = scr_rem(cid), "удалила"
    elif act == "persona":
        scr = scr_persona()
    elif act == "resetpersona":
        C.set_setting(0, "persona", "")
        scr, toast = scr_persona(), "сбросила"
    elif act == "people":
        scr = scr_people(int(args[0]) if args else 0)
    elif act == "person":
        scr = scr_person(int(args[0]))
    elif act == "delfact":
        uid, idx = int(args[0]), int(args[1])
        row = db.execute("SELECT facts FROM people WHERE user_id=?", (uid,)).fetchone()
        if row:
            facts = json.loads(row[0] or "[]")
            if 0 <= idx < len(facts):
                facts.pop(idx)
            db.execute("UPDATE people SET facts=? WHERE user_id=?", (json.dumps(facts, ensure_ascii=False), uid))
            db.commit()
            C.dirty["v"] = True
        scr, toast = scr_person(uid), "удалила"
    elif act == "stats":
        scr = scr_stats()
    elif act == "roll":
        if C.busy.locked():
            await cb.answer("уже спрашиваю")
            return
        await cb.answer("спрашиваю всех…")
        async with C.busy:
            sent, missing = await C.roll_call()
        await C.att_private(cb.from_user.id, C.roll_text(sent, missing))
        return
    elif act == "who":
        await cb.answer()
        await C.att_private(cb.from_user.id, C.att_summary())
        return
    elif act == "report":
        await cb.answer()
        await C.att_private(cb.from_user.id, C.absence_report())
        return
    elif act == "access":
        await cb.answer()
        await C.att_private(cb.from_user.id, await C.edit_access(""))
        return
    elif act == "sync":
        await cb.answer("сохраняю…")
        await asyncio.to_thread(C.export_memory)
        await cb.message.answer("☁️ сохранила в GitHub")
        return
    else:
        scr = scr_home()
    await cb.answer(toast)
    await show(cb.message.chat.id, *scr, message_id=cb.message.message_id)


def register(dp, core):
    global C
    C = core
    dp.include_router(router)
